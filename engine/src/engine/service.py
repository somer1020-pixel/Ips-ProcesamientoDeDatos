"""Casos de uso del motor. La API y la línea de comandos llaman aquí."""

from functools import lru_cache
from typing import Any, Literal

import numpy as np
import polars as pl
from pydantic import BaseModel, Field

from .coding import groups as coding
from .core import mapping
from .core.bases import effective_base
from .core.rules import Rules
from .core.study import Attribute, Dataset, Variable
from .core.validation import miles, validate
from .core.waves import Period, compare_questionnaires, period_code, period_title, previous_period, resolve_period
from .modules.bht import indicators as bht
from .modules.cex import indicators as cex
from .readers.spss import study as real
from .readers.synthetic import data as syn
from .techniques import drivers, multivariate, tables, weighting


class NotFound(LookupError):
    pass


class WeightChoice(BaseModel):
    """Peso elegido para una ola o un periodo. Sin elección, una ola usa el peso del estudio y un periodo («waves») el de cada ola."""
    method: Literal["none", "existing", "cells", "rim", "waves"] = "rim"
    targets: dict[str, dict[str, float]] | None = None
    rules: Rules = Rules()


class Query(BaseModel):
    """`waves` son las olas que la web autoriza; el motor no agrega otras."""
    study: str
    waves: list[str] = Field(min_length=1)
    wave: str
    period: Period = "wave"
    filters: dict[Literal["sex", "zone", "age", "channel", "reason", "category_user"], str] = {}
    rules: Rules = Rules()
    weights: dict[str, WeightChoice] = {}
    """Por ola (202611) o por periodo (2026T4)."""


class TablesRequest(Query):
    questions: list[str] = Field(min_length=1)
    banners: list[str] = []
    percent: Literal["column", "row", "total"] = "column"
    weighted: bool = True
    show95: bool = True
    show90: bool = True
    correct: bool = False
    reference: str | None = None


class WeightingRequest(WeightChoice):
    study: str
    wave: str
    period: Period = "wave"
    waves: list[str] = []
    weights: dict[str, WeightChoice] = {}


class DriversRequest(Query):
    missing: Literal["listwise", "mean"] = "listwise"
    groups: int = Field(3, ge=2, le=5)
    seed: int = 20261225


LABELS = {**real.LABELS, "category_user": "Categoría"}
MAX_BANNER, MAX_FILTER, MAX_DRIVERS = 20, 12, 14


@lru_cache(maxsize=8)
def _synthetic(key: str) -> Dataset:
    raw = syn.load(key)
    cex_study = raw.spec.module == "CEX"
    options = {"sex": syn.SEX, "age": syn.AGE, "zone": syn.ZONE} | ({"channel": syn.CHANNEL, "reason": syn.REASON} if cex_study else {"category_user": ["Usuario", "No usuario"]})
    return Dataset(key, raw.spec.module, raw.waves, raw.responses, raw.brand, True, options=options, has_text=cex_study,
                   attributes=[Attribute(f"attr{i + 1}", a, f"P4_{i + 1}") for i, a in enumerate(syn.ATTRIBUTES)] if cex_study else [],
                   variables=[Variable(v["name"], v["label"], v["column"], v["kind"]) for v in syn.variables(raw.spec.module)])


def dataset(key: str) -> Dataset:
    if real.is_real(key):
        try:
            return real.load(key)
        except LookupError as e:
            raise NotFound(str(e)) from e
    if key not in syn.SPECS:
        raise NotFound(f"No existe el conjunto de datos «{key}».")
    return _synthetic(key)


def _filter(df: pl.DataFrame, filters: dict[str, str]) -> pl.DataFrame:
    for column, value in filters.items():
        if column not in df.columns:
            raise ValueError(f"El filtro «{column}» no existe en este estudio.")
        df = df.filter(pl.col(column) == value)
    return df


def _periods(q: Query) -> tuple[list[str], list[str], list[str], str]:
    """Olas disponibles, del periodo y del periodo de comparación, y una ola que identifica a este último."""
    available = [w for w in dataset(q.study).waves if w in q.waves]
    current = resolve_period(available, q.wave, q.period)
    if not current:
        raise NotFound("La ola pedida no está disponible.")
    wave, previous = previous_period(available, q.wave, q.period)
    return available, current, previous, wave


def _own_weight(q: Query, wave: str, period: Period) -> WeightChoice | None:
    choice = None if period == "wave" else q.weights.get(period_code(wave, period))
    return None if choice is None or choice.method == "waves" else choice


def period_rows(q: Query, waves: list[str], wave: str, period: Period | None = None) -> pl.DataFrame:
    """Las encuestas del periodo como una sola base. Con peso propio se ponderan juntas; si no, cada una conserva el de su ola."""
    period = period or q.period
    choice = _own_weight(q, wave, period)
    if choice is None:
        return responses(q, waves)
    ds = dataset(q.study)
    df = ds.responses.filter(pl.col("wave").is_in(waves))
    try:
        result, *_ = _weigh(ds, df, choice)
    except ValueError as e:
        raise ValueError(f"El peso de {period_title(wave, period)} no se puede usar: {e} Defínalo de nuevo en Ponderación.") from e
    if not result.converged:
        raise ValueError(f"El peso de {period_title(wave, period)} no converge y no se puede usar. Defínalo de nuevo en Ponderación.")
    return df.with_columns(pl.Series("weight", result.weights))


def overview(study: str) -> dict[str, Any]:
    ds = dataset(study)
    counts = dict(ds.responses.group_by("wave").len().iter_rows())
    eff = {w[0]: effective_base(g["weight"].to_numpy()) for w, g in ds.responses.group_by("wave")}
    return dict(study=study, module=ds.module, waves=[dict(wave=w, cases=counts[w], effective=eff[w]) for w in ds.waves])


def validation(study: str, wave: str, duplicates_resolved: bool) -> dict[str, Any]:
    ds = dataset(study)
    if wave not in ds.waves:
        raise NotFound("La ola pedida no existe.")
    i = ds.waves.index(wave)
    previous = ds.responses.filter(pl.col("wave") == ds.waves[i - 1]).height if i else None
    if not ds.synthetic:
        return real.validation(real.reports(study)[wave], wave, previous, miles)
    return validate(syn.original(study, wave), syn.variables(ds.module), wave, previous, duplicates_resolved)


def variable_list(study: str) -> dict[str, Any]:
    """Solo para los estudios sintéticos: en uno real las variables llegan al leer cada archivo."""
    ds = dataset(study)
    if not ds.synthetic:
        raise ValueError("Las variables de un estudio real se obtienen al cargar su archivo.")
    out = []
    for v in syn.variables(ds.module):
        concept, score = mapping.suggest(ds.module, v["label"])
        out.append(dict(name=v["name"], label=v["label"], concept=concept, confidence=score, approved_in_template=v["template"] and concept is not None,
                        low=v["low"], high=v["high"]))
    return dict(concepts=mapping.concepts_for(ds.module), variables=out)


def wave_changes(study: str) -> dict[str, Any]:
    ds = dataset(study)
    if not ds.synthetic:
        return dict(changes=real.changes(study), presence=[], waves=ds.waves[-2:])
    if ds.brand is None or study != "retail":
        return dict(changes=[], presence=[], waves=ds.waves[-3:])
    last = ds.waves[-3:]
    brand = bht.with_totals(ds.brand)
    presence = []
    for code in ("1000", "1003", "1004", "1005"):
        values = [brand.filter((pl.col("brand") == code) & (pl.col("wave") == w)) for w in last]
        presence.append(dict(name=syn.BRANDS[code], values=[bht.rate(v, "aided") if v.height else None for v in values]))
    return dict(changes=compare_questionnaires(*syn.questionnaires()), presence=presence, waves=last)


def scale_series(study: str, joined: bool) -> dict[str, Any]:
    """Consideración (dos notas más altas) en las últimas olas. El cambio de escala corta la línea salvo que se declare equivalente."""
    ds = dataset(study)
    if ds.brand is None:
        raise ValueError("Este estudio no tiene marcas.")
    points = []
    for w in ds.waves[-7:]:
        d = ds.brand.filter((pl.col("wave") == w) & (pl.col("brand") == "1000"))
        top = d["scale"][0]
        points.append(dict(wave=w, scale=int(top), value=bht.rate(d.with_columns((pl.col("score") >= top - 1).alias("t2")), "t2")))
    breaks = [] if joined else [b["wave"] for a, b in zip(points, points[1:]) if a["scale"] != b["scale"]]
    return dict(name="Marca Demo", points=points, breaks=breaks)


def _targets(ds: Dataset, choice: WeightChoice) -> dict[str, dict[str, float]]:
    if choice.targets:
        return choice.targets
    if not ds.synthetic:
        raise ValueError("Escriba las metas de al menos una variable. Cada una debe sumar 100%.")
    if choice.method == "rim":
        return syn.TARGETS
    # Metas sintéticas por celda, propias del estudio de demostración.
    shares = [16.5, 17.5, 14.0, 18.5, 18.5, 15.0]
    return {"Sexo × Edad": {f"{s} · {a}": v for (s, a), v in zip([(s, a) for s in syn.SEX for a in syn.AGE], shares)}}


def _weigh(ds: Dataset, df: pl.DataFrame, choice: WeightChoice) -> tuple[weighting.WeightResult, dict[str, np.ndarray], dict[str, dict[str, float]]]:
    r = choice.rules
    if choice.method == "none":
        return weighting.WeightResult(np.ones(df.height), 0, True), {}, {}
    if choice.method == "existing":
        if not ds.has_weight:
            raise ValueError("El estudio no tiene un peso asociado. Indique en Mapeo qué variable lo contiene.")
        w = df["weight"].to_numpy()
        shown = syn.TARGETS if ds.synthetic else {}
        return weighting.WeightResult(w, 0, bool(w.min() > 0)), {LABELS[c]: df[c].to_numpy() for c in ("sex", "age", "zone")}, shown
    targets = _targets(ds, choice)
    by_label = {LABELS[c]: c for c in ds.options if c in LABELS}
    variables: dict[str, np.ndarray] = {}
    for name in targets:
        parts = [by_label.get(p) for p in name.split(" × ")]
        if None in parts:
            raise ValueError(f"La meta «{name}» usa una variable que no existe en el estudio.")
        empty = df.filter(pl.any_horizontal(pl.col(p).is_null() for p in parts)).height
        if empty:
            raise ValueError(f"{name}: {miles(empty)} casos no tienen respuesta y no se pueden ponderar. Quite esa variable o corrija el archivo.")
        variables[name] = df.select(pl.concat_str(parts, separator=" · ")).to_series().to_numpy()
    if choice.method == "cells":
        if len(targets) != 1:
            raise ValueError("La ponderación por celdas usa una sola meta combinada.")
        name = next(iter(targets))
        result = weighting.cells(variables[name], targets[name])
        result.converged = bool(result.weights.min() >= r.weight_min and result.weights.max() <= r.weight_max)
        return result, variables, targets
    return weighting.rim(variables, targets, r.weight_min, r.weight_max, r.max_iterations, r.tolerance), variables, targets


def weight_options(study: str, waves: list[str]) -> dict[str, Any]:
    """Categorías que admiten metas, con su distribución sin ponderar. Las metas las escribe la persona."""
    ds = dataset(study)
    df = ds.responses.filter(pl.col("wave").is_in(waves))
    if not df.height:
        raise NotFound("La ola pedida no existe.")
    names = [c for c in ("sex", "age", "zone", "channel") if c in ds.options]

    def rows(columns: list[str]) -> list[dict[str, Any]]:
        x = df.select(pl.concat_str(columns, separator=" · ")).to_series()
        found = {v: 100 * n / df.height for v, n in x.value_counts().iter_rows() if v is not None}
        order = [""]
        for c in columns:
            order = [f"{o} · {v}" if o else v for o in order for v in ds.options[c]]
        return [dict(label=o, unweighted=found[o]) for o in order if o in found]

    out = [dict(name=LABELS[c], method="rim", rows=rows([c])) for c in names]
    if {"sex", "age"} <= set(names):
        out.append(dict(name="Sexo × Edad", method="cells", rows=rows(["sex", "age"])))
    return dict(has_weight=ds.has_weight, synthetic=ds.synthetic, variables=out)


def responses(q: Query, waves: list[str]) -> pl.DataFrame:
    """Respuestas con el peso vigente de cada ola."""
    ds = dataset(q.study)
    df = ds.responses.filter(pl.col("wave").is_in(waves))
    if not df.height or not any(w in q.weights for w in waves):
        return df
    parts = []
    for (wave,), part in df.group_by("wave", maintain_order=True):
        if wave in q.weights:
            result, *_ = _weigh(ds, part, q.weights[wave])
            if not result.converged:
                raise ValueError(f"El peso de la ola {wave} no converge y no se puede usar.")
            part = part.with_columns(pl.Series("weight", result.weights))
        parts.append(part)
    return pl.concat(parts)


def brands(q: Query, waves: list[str], wave: str, period: Period | None = None) -> pl.DataFrame:
    df = dataset(q.study).brand
    if df is None:
        raise ValueError("Este estudio no es BHT.")
    df = df.filter(pl.col("wave").is_in(waves))
    if q.weights:
        df = df.drop("weight").join(period_rows(q, waves, wave, period).select("id", "wave", "weight"), on=["id", "wave"], how="left")
    return bht.with_totals(df)


def weight(req: WeightingRequest) -> dict[str, Any]:
    ds = dataset(req.study)
    waves = resolve_period([w for w in ds.waves if not req.waves or w in req.waves], req.wave, req.period)
    if not waves:
        raise NotFound("La ola pedida no existe.")
    if req.method == "waves":
        if req.period == "wave":
            raise ValueError("«De cada ola» solo sirve para un periodo de varias olas.")
        df = responses(Query(study=req.study, waves=waves, wave=req.wave, weights=req.weights), waves)
        result, variables, targets = weighting.WeightResult(df["weight"].to_numpy(), 0, True), {}, {}
    else:
        df = ds.responses.filter(pl.col("wave").is_in(waves))
        result, variables, targets = _weigh(ds, df, req)
    if float(result.weights.sum()) <= 0:
        raise ValueError("El peso no tiene valores positivos.")
    w, n = result.weights, df.height
    rows = [dict(label=f"{v}: {c}", unweighted=100 * float((variables[v] == c).mean()), target=goal,
                 weighted=100 * float(w[variables[v] == c].sum() / w.sum())) for v, g in targets.items() for c, goal in g.items()]
    low, high = np.floor(w.min() * 10) / 10, np.ceil(w.max() * 10 + 1e-9) / 10
    counts, edges = np.histogram(w, bins=np.linspace(low, high, min(31, max(2, round((high - low) * 10) + 1))))
    return dict(method=req.method, diagnostics=weighting.diagnostics(result), rows=rows, cases=n,
                histogram=[dict(start=round(float(e), 1), cases=int(c)) for e, c in zip(edges, counts)])


def question_catalog(study: str) -> dict[str, Any]:
    ds = dataset(study)
    if not ds.synthetic:
        return _real_catalog(ds)
    if ds.module == "CEX":
        questions = [dict(id="P1", label="P1. Satisfacción general", column="sat", kind="scale", top_label="7 Muy satisfecho", net_label="Satisfacción neta"),
                     dict(id="P2", label="P2. Recomendación", column="nps", kind="nps"),
                     dict(id="P3", label="P3. Facilidad del trámite", column="ces", kind="scale", top_label="7 Muy fácil", net_label="Neto (6-7 menos 1-4)"),
                     *[dict(id=f"P4_{i + 1}", label=f"P4_{i + 1}. {a}", column=f"attr{i + 1}", kind="scale", top_label="7 Muy satisfecho", net_label="Satisfacción neta")
                       for i, a in enumerate(syn.ATTRIBUTES)],
                     dict(id="P5", label="P5. Motivo de la visita", column="reason", kind="cat", options=syn.REASON)]
        banners = ["sex", "age", "channel", "zone"]
    else:
        questions = [dict(id="P1", label="P1. Primera marca mencionada", column="tom", kind="cat", options=[*[syn.BRANDS[b] for b in syn.BRANDS], "Otra o ninguna"]),
                     dict(id="P20", label="P20. Marca preferida", column="preferred", kind="cat", options=[*[syn.BRANDS[b] for b in syn.BRANDS], "Ninguna"])]
        banners = ["sex", "age", "category_user", "zone"]
    return dict(questions=questions, banners=[dict(id=b, label=LABELS[b], column=b, options=ds.options[b]) for b in banners])


def _real_catalog(ds: Dataset) -> dict[str, Any]:
    questions, banners = [], []
    cuts = ds.cuts | {a.column: a.cut for a in ds.attributes}
    for v in ds.variables:
        if v.kind == "text":
            continue
        base = dict(id=v.name, label=f"{v.name}. {v.label}" if v.label != v.name else v.name, column=v.column)
        if v.kind == "num":
            questions.append(base | dict(kind="nps" if v.column == "nps" else "scale", cut=cuts[v.column], net_label="Neto" if v.column == "ces" else "Satisfacción neta"))
            continue
        options = ds.options[v.column]
        questions.append(base | dict(kind="cat", options=options))
        if len(options) <= MAX_BANNER:
            concept = v.column in LABELS
            banners.append(dict(id=v.column if concept else f"v:{v.name}", label=LABELS[v.column] if concept else v.label, column=v.column, options=options))
    order = {c: i for i, c in enumerate(("sex", "age", "channel", "zone", "reason"))}
    return dict(questions=questions, banners=sorted(banners, key=lambda b: order.get(b["id"], 99)))


def filter_options(ds: Dataset, column: str) -> list[str]:
    """Con más categorías el filtro no se ofrece: casi todas quedarían ocultas."""
    options = ds.options.get(column, [])
    return options if len(options) <= MAX_FILTER else []


def banner_tables(req: TablesRequest, on_table=None) -> dict[str, Any]:
    ds = dataset(req.study)
    catalog = question_catalog(req.study)
    by_q = {q["id"]: q for q in catalog["questions"]}
    by_b = {b["id"]: b for b in catalog["banners"]}
    unknown = [x for x in req.questions if x not in by_q] + [x for x in req.banners if x not in by_b]
    if unknown:
        raise ValueError(f"El plan pide elementos que no existen: {', '.join(unknown)}.")
    available, current, previous, before = _periods(req)
    if req.reference and req.period == "wave":
        if req.reference not in available:
            raise NotFound("La ola de referencia no está disponible.")
        before, previous = req.reference, [req.reference]
    now = _filter(period_rows(req, current, req.wave), req.filters)
    ref = _filter(period_rows(req, previous, before), req.filters) if previous else None
    out = []
    for i, q in enumerate(req.questions):
        question = by_q[q]
        if question["kind"] == "cat":  # una marca no preguntada en la ola no se muestra como 0%
            absent = [syn.BRANDS[b] for b in syn.BRANDS if ds.synthetic and ds.module == "BHT" and not any(syn.asked(b, w) for w in current)]
            question = {**question, "options": [o for o in question["options"] if o not in absent]}
        out.append(tables.build(now, ref, question, [by_b[b] for b in req.banners], percent=req.percent, weighted=req.weighted,
                                show95=req.show95, show90=req.show90, correct=req.correct, rules=req.rules))
        if on_table:
            on_table(i + 1, len(req.questions))
    return dict(tables=out, reference=period_code(before, req.period) if previous else None)


def cex_dashboard(q: Query) -> dict[str, Any]:
    ds = dataset(q.study)
    if ds.module != "CEX":
        raise ValueError("Este estudio no es CEX.")
    if not ds.cuts:
        raise ValueError("Falta asociar satisfacción general, recomendación o esfuerzo en Mapeo.")
    available, current, previous, before = _periods(q)
    df = _filter(period_rows(q, current, q.wave), q.filters)
    ref = _filter(period_rows(q, previous, before), q.filters) if previous else None
    trend = []
    # Un punto por ola o, en trimestres fijos, uno por trimestre: cada uno se calcula con sus encuestas juntas.
    points = {period_code(w, "q") if q.period == "q" else w: w for w in available if w <= current[-1]}
    for code, w in list(points.items())[-12:]:
        d = _filter(period_rows(q, resolve_period(available, w, q.period), w), q.filters)
        s = cex.satisfaction(d, q.rules, ds.cuts["sat"]) if "sat" in ds.cuts else {}
        n = cex.nps(d, q.rules, ds.cuts["nps"]) if "nps" in ds.cuts else {}
        trend.append(dict(wave=code, top=s.get("top"), nps=n.get("net")))
    return dict(cases=df.height, effective=effective_base(df["weight"].to_numpy()), waves=current, reference=period_code(before, q.period) if previous else None,
                cards=cex.cards(df, ref, q.rules, ds.cuts), trend=trend, attributes=cex.attributes(df, q.rules, ds.attributes),
                by_channel=cex.journey(df, "channel", ds.options.get("channel", []), q.rules, ds.cuts),
                by_zone=cex.journey(df, "zone", ds.options.get("zone", []), q.rules, ds.cuts), about=about(ds))


def about(ds: Dataset) -> dict[str, Any]:
    """Lo que la pantalla necesita para rotular: escalas, cortes, filtros y si los datos son de ejemplo."""
    cuts = {k: dict(low=c.low, high=c.high, top=c.text(c.top), bottom=c.text(c.bottom), boxes=c.top[1] - c.top[0] + 1) for k, c in ds.cuts.items()}
    scales = {(a.cut.low, a.cut.high, a.cut.top) for a in ds.attributes}
    note = ""
    if len(scales) == 1:
        low, high, top = next(iter(scales))
        note = f"Notas {ds.attributes[0].cut.text(top)} en escala {low} a {high}"
    elif scales:
        note = "Notas favorables de cada escala"
    return dict(synthetic=ds.synthetic, cuts=cuts, attribute_note=note, has_text=ds.has_text, weighted=ds.has_weight,
                filters={c: filter_options(ds, c) for c in ("zone", "age", "channel")})


def cex_combinations(q: Query, channels: list[str | None], zones: list[str | None]):
    """Resumen por canal y zona, sin repetir la carga ni la ponderación."""
    ds = dataset(q.study)
    _, current, *_ = _periods(q)
    rows = period_rows(q, current, q.wave)
    for channel in channels:
        for zone in zones:
            df = _filter(rows, {k: v for k, v in (("channel", channel), ("zone", zone)) if v is not None})
            yield channel, zone, df.height, cex.cards(df, None, q.rules, ds.cuts), cex.attributes(df, q.rules, ds.attributes)


def driver_analysis(q: DriversRequest) -> dict[str, Any]:
    ds = dataset(q.study)
    if ds.module != "CEX":
        raise ValueError("Los drivers se calculan en estudios CEX.")
    _, current, *_ = _periods(q)
    df = _filter(period_rows(q, current, q.wave), q.filters)
    used = [a for a in ds.attributes if df.filter(pl.col(a.column) >= 0).height >= q.rules.min_base]
    if "sat" not in ds.cuts or len(used) < 2:
        raise ValueError("Los drivers necesitan la satisfacción general y al menos dos atributos con base suficiente en este periodo.")
    if len(used) > MAX_DRIVERS:
        raise ValueError(f"El reparto exacto de Shapley admite hasta {MAX_DRIVERS} atributos y el estudio tiene {len(used)}. Deje los demás sin concepto en Mapeo.")
    y, x = cex.driver_matrix(df, used)
    try:
        a = drivers.analyze(y, x, q.missing)
    except np.linalg.LinAlgError as e:
        raise ValueError("Dos o más atributos tienen las mismas respuestas en todos los casos. Rechace uno en Mapeo.") from e
    top = cex.attributes(df, q.rules, used)
    items = [dict(name=t["name"], performance=t.get("top"), **{k: float(a[k][i]) for k in ("shapley", "johnson", "correlation", "beta", "vif")}) for i, t in enumerate(top)]
    complete = ~np.isnan(x).any(axis=1)
    xc, dc = x[complete], df.filter(pl.Series(complete))
    if ds.synthetic:
        shown = [0, 3, 1]
    else:  # los tres atributos con más importancia
        shown = sorted(np.argsort(-a["shapley"])[:3].tolist())
    segments, silhouettes, eigen = [], {}, np.zeros(0)
    if len(xc) >= max(50, 2 * q.rules.min_base) and np.all(xc.std(axis=0) > 0):
        labels, silhouettes = multivariate.kmeans(xc, q.groups, q.seed)
        for k in range(q.groups):
            part = dc.filter(pl.Series(labels == k))
            hidden = part.height < q.rules.min_base
            att = [] if hidden else [cex.attributes(part, q.rules, [used[i]])[0].get("top") for i in shown]
            n = {} if hidden or "nps" not in ds.cuts else cex.nps(part, q.rules, ds.cuts["nps"])
            segments.append(dict(name=f"Segmento {k + 1}", size=100 * part.height / dc.height, n=part.height, suppressed=hidden,
                                 **({} if hidden else dict(scores=att, nps=n.get("net")))))
        eigen = multivariate.principal_components(xc)
    return dict(items=items, used=a["used"], total=a["total"], excluded=a["excluded"], r2=a["r2"], segments=segments, seed=q.seed,
                segment_columns=[used[i].name for i in shown], skipped=[a.name for a in ds.attributes if a not in used],
                silhouettes=[dict(groups=k, value=v) for k, v in silhouettes.items()], eigenvalues=eigen.tolist(),
                explained=(100 * eigen / eigen.sum()).tolist() if len(eigen) else [])


def bht_dashboard(q: Query) -> dict[str, Any]:
    ds = dataset(q.study)
    if ds.brand is None:
        raise ValueError("Este estudio no es BHT.")
    available, current, *_ = _periods(q)
    df = _filter(brands(q, current, q.wave), q.filters)
    main = [(c, syn.BRANDS[c], df.filter(pl.col("brand") == c)) for c in syn.MAIN_BRANDS]
    until = [w for w in available if w <= current[-1]]
    quarters = list({period_code(w, "q"): w for w in until}.items())[-12:]
    # El trimestre se pondera completo, aunque la vista termine antes.
    history = [_filter(brands(q, resolve_period(available, w, "q"), w, "q").filter(pl.col("wave").is_in(until)), q.filters) for _, w in quarters]
    trend = [dict(brand=name, values=[bht.metrics(d.filter(pl.col("brand") == code), ["tom"], q.rules).get("tom") for d in history]) for code, name, _ in main]
    shown = [(n, d) for _, n, d in main if d.height >= q.rules.min_base]
    profile = bht.image_profile(np.array([[bht.rate(d, f"img{i + 1}") for _, d in shown] for i in range(6)])) if shown else np.zeros((6, 0))
    people = _filter(ds.responses.filter(pl.col("wave").is_in(current)), q.filters)
    aware = [dict(brand=n, asked=d.height > 0, **bht.awareness(d, q.rules)) for _, n, d in main]
    visible = [a for a in aware if not a["suppressed"]]
    return dict(cases=people.height, waves=current, quarters=[f"{c[4:]} {c[2:4]}" for c, _ in quarters], trend=trend, awareness=aware,
                category_average={k: float(np.mean([a[k] for a in visible])) for k in ("tom", "spont", "aided", "aware")} if visible else None,
                funnel=[dict(brand=n, asked=d.height > 0, **bht.funnel(d, q.rules)) for _, n, d in main],
                image=dict(brands=[n for n, _ in shown], rows=[dict(name=a, values=profile[i].tolist()) for i, a in enumerate(syn.IMAGE)]),
                advertising=[dict(brand=n, asked=d.height > 0, **bht.advertising(d, q.rules)) for _, n, d in main])


@lru_cache(maxsize=64)
def open_text(study: str, wave: str, mode: str) -> dict[str, Any]:
    ds = dataset(study)
    if ds.module != "CEX" or not ds.has_text:
        raise ValueError("Este estudio no tiene preguntas abiertas asociadas.")
    df = ds.responses.filter(pl.col("wave") == wave)
    if not df.height:
        raise NotFound("La ola pedida no existe.")
    texts = df["verbatim"].to_list()
    question = next((v for v in ds.variables if v.column == "verbatim"), None)
    # El libro de ejemplo y sus sugerencias pertenecen a la demostración. Un estudio real parte solo con los grupos.
    book = coding.CODEBOOK if ds.synthetic else [c for c in coding.CODEBOOK if c["parent"] is None]
    return dict(cases=df.height, answered=sum(bool(t) for t in texts), groups=coding.group(texts, mode, suggest=ds.synthetic),
                title=f"{question.name} «{question.label}»" if question else "Comentario abierto",
                codebook=[{k: c[k] for k in ("code", "label", "parent")} for c in book])
