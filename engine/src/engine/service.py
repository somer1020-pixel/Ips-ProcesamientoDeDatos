"""Casos de uso del motor. La API y la línea de comandos llaman aquí."""

from typing import Any, Literal

import numpy as np
import polars as pl
from pydantic import BaseModel, Field

from .coding import groups as coding
from .core import mapping
from .core.bases import effective_base
from .core.rules import Rules
from .core.validation import validate
from .core.waves import Period, compare_questionnaires, resolve_period
from .modules.bht import indicators as bht
from .modules.cex import indicators as cex
from .readers.synthetic import data as syn
from .techniques import drivers, multivariate, tables, weighting


class NotFound(LookupError):
    pass


class WeightChoice(BaseModel):
    """Peso elegido para una ola. Sin elección se usa el rim inicial del estudio."""
    method: Literal["existing", "cells", "rim"] = "rim"
    targets: dict[str, dict[str, float]] | None = None
    rules: Rules = Rules()


class Query(BaseModel):
    """`waves` son las olas que la web autoriza; el motor no agrega otras."""
    study: str
    waves: list[str] = Field(min_length=1)
    wave: str
    period: Period = "wave"
    filters: dict[Literal["sex", "zone", "age", "channel", "category_user"], str] = {}
    rules: Rules = Rules()
    weights: dict[str, WeightChoice] = {}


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


class DriversRequest(Query):
    missing: Literal["listwise", "mean"] = "listwise"
    groups: int = Field(3, ge=2, le=5)
    seed: int = 20261225


LABELS = {"sex": "Sexo", "age": "Edad", "zone": "Zona", "channel": "Canal", "category_user": "Categoría"}
OPTIONS = {"sex": syn.SEX, "age": syn.AGE, "zone": syn.ZONE, "channel": syn.CHANNEL, "category_user": ["Usuario", "No usuario"]}


def dataset(key: str) -> syn.Dataset:
    if key not in syn.SPECS:
        raise NotFound(f"No existe el conjunto de datos «{key}».")
    return syn.load(key)


def _slice(df: pl.DataFrame, waves: list[str], filters: dict[str, str]) -> pl.DataFrame:
    df = df.filter(pl.col("wave").is_in(waves))
    for column, value in filters.items():
        if column not in df.columns:
            raise ValueError(f"El filtro «{column}» no existe en este estudio.")
        df = df.filter(pl.col(column) == value)
    return df


def _periods(q: Query) -> tuple[list[str], list[str], list[str]]:
    """Olas disponibles, del periodo y del periodo de referencia (la ola anterior)."""
    spec = syn.SPECS.get(q.study)
    if spec is None:
        raise NotFound(f"No existe el conjunto de datos «{q.study}».")
    available = [w for w in spec.waves if w in q.waves]
    current = resolve_period(available, q.wave, q.period)
    if not current:
        raise NotFound("La ola pedida no está disponible.")
    i = available.index(q.wave)
    return available, current, resolve_period(available, available[i - 1], q.period) if i else []


def overview(study: str) -> dict[str, Any]:
    ds = dataset(study)
    counts = dict(ds.responses.group_by("wave").len().iter_rows())
    eff = {w[0]: effective_base(g["weight"].to_numpy()) for w, g in ds.responses.group_by("wave")}
    return dict(study=study, module=ds.spec.module, waves=[dict(wave=w, cases=counts[w], effective=eff[w]) for w in ds.waves])


def validation(study: str, wave: str, duplicates_resolved: bool) -> dict[str, Any]:
    ds = dataset(study)
    if wave not in ds.waves:
        raise NotFound("La ola pedida no existe.")
    i = ds.waves.index(wave)
    previous = ds.responses.filter(pl.col("wave") == ds.waves[i - 1]).height if i else None
    return validate(syn.original(study, wave), syn.variables(ds.spec.module), wave, previous, duplicates_resolved)


def variable_list(study: str) -> dict[str, Any]:
    ds = dataset(study)
    out = []
    for v in syn.variables(ds.spec.module):
        concept, score = mapping.suggest(ds.spec.module, v["label"])
        out.append(dict(name=v["name"], label=v["label"], concept=concept, confidence=score, approved_in_template=v["template"] and concept is not None,
                        low=v["low"], high=v["high"]))
    return dict(concepts=mapping.concepts_for(ds.spec.module), variables=out)


def wave_changes(study: str) -> dict[str, Any]:
    ds = dataset(study)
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


def _weigh(df: pl.DataFrame, choice: WeightChoice) -> tuple[weighting.WeightResult, dict[str, np.ndarray], dict[str, dict[str, float]]]:
    targets = choice.targets or syn.TARGETS
    variables = {"Sexo": df["sex"].to_numpy(), "Edad": df["age"].to_numpy(), "Zona": df["zone"].to_numpy()}
    if set(targets) - set(variables):
        raise ValueError("Las metas incluyen una variable que no existe.")
    r = choice.rules
    if choice.method == "existing":
        return weighting.WeightResult(df["weight"].to_numpy(), 0, bool(df["weight"].min() > 0)), variables, targets
    if choice.method == "cells":
        cell = np.array([f"{s} · {a}" for s, a in zip(variables["Sexo"], variables["Edad"])])
        # Metas sintéticas por celda, propias del estudio de demostración.
        shares = [16.5, 17.5, 14.0, 18.5, 18.5, 15.0]
        goal = {f"{s} · {a}": v for (s, a), v in zip([(s, a) for s in syn.SEX for a in syn.AGE], shares)}
        result = weighting.cells(cell, goal)
        result.converged = bool(result.weights.min() >= r.weight_min and result.weights.max() <= r.weight_max)
        return result, {"Sexo × Edad": cell}, {"Sexo × Edad": goal}
    return weighting.rim(variables, targets, r.weight_min, r.weight_max, r.max_iterations, r.tolerance), variables, targets


def responses(q: Query) -> pl.DataFrame:
    """Respuestas con el peso vigente de cada ola."""
    df = dataset(q.study).responses
    if not q.weights:
        return df
    parts = []
    for (wave,), part in df.group_by("wave", maintain_order=True):
        if wave in q.weights:
            result, *_ = _weigh(part, q.weights[wave])
            if not result.converged:
                raise ValueError(f"El peso de la ola {wave} no converge y no se puede usar.")
            part = part.with_columns(pl.Series("weight", result.weights))
        parts.append(part)
    return pl.concat(parts)


def brands(q: Query) -> pl.DataFrame:
    df = dataset(q.study).brand
    if df is None:
        raise ValueError("Este estudio no es BHT.")
    if q.weights:
        df = df.drop("weight").join(responses(q).select("id", "wave", "weight"), on=["id", "wave"], how="left")
    return bht.with_totals(df)


def weight(req: WeightingRequest) -> dict[str, Any]:
    df = dataset(req.study).responses.filter(pl.col("wave") == req.wave)
    if not df.height:
        raise NotFound("La ola pedida no existe.")
    result, variables, targets = _weigh(df, req)
    w, n = result.weights, df.height
    rows = [dict(label=f"{v}: {c}", unweighted=100 * float((variables[v] == c).mean()), target=goal,
                 weighted=100 * float(w[variables[v] == c].sum() / w.sum())) for v, g in targets.items() for c, goal in g.items()]
    low, high = np.floor(w.min() * 10) / 10, np.ceil(w.max() * 10 + 1e-9) / 10
    counts, edges = np.histogram(w, bins=np.linspace(low, high, max(2, round((high - low) * 10) + 1)))
    return dict(method=req.method, diagnostics=weighting.diagnostics(result), rows=rows, cases=n,
                histogram=[dict(start=round(float(e), 1), cases=int(c)) for e, c in zip(edges, counts)])


def question_catalog(study: str) -> dict[str, Any]:
    spec = dataset(study).spec
    if spec.module == "CEX":
        questions = [dict(id="P1", label="P1. Satisfacción general", column="sat", kind="scale7", top_label="7 Muy satisfecho", net_label="Satisfacción neta"),
                     dict(id="P2", label="P2. Recomendación", column="nps", kind="nps"),
                     dict(id="P3", label="P3. Facilidad del trámite", column="ces", kind="scale7", top_label="7 Muy fácil", net_label="Neto (6-7 menos 1-4)"),
                     *[dict(id=f"P4_{i + 1}", label=f"P4_{i + 1}. {a}", column=f"attr{i + 1}", kind="scale7", top_label="7 Muy satisfecho", net_label="Satisfacción neta")
                       for i, a in enumerate(syn.ATTRIBUTES)],
                     dict(id="P5", label="P5. Motivo de la visita", column="reason", kind="cat", options=syn.REASON)]
        banners = ["sex", "age", "channel", "zone"]
    else:
        questions = [dict(id="P1", label="P1. Primera marca mencionada", column="tom", kind="cat", options=[*[syn.BRANDS[b] for b in syn.BRANDS], "Otra o ninguna"]),
                     dict(id="P20", label="P20. Marca preferida", column="preferred", kind="cat", options=[*[syn.BRANDS[b] for b in syn.BRANDS], "Ninguna"])]
        banners = ["sex", "age", "category_user", "zone"]
    return dict(questions=questions, banners=[dict(id=b, label=LABELS[b], column=b, options=OPTIONS[b]) for b in banners])


def banner_tables(req: TablesRequest, on_table=None) -> dict[str, Any]:
    catalog = question_catalog(req.study)
    by_q = {q["id"]: q for q in catalog["questions"]}
    by_b = {b["id"]: b for b in catalog["banners"]}
    unknown = [x for x in req.questions if x not in by_q] + [x for x in req.banners if x not in by_b]
    if unknown:
        raise ValueError(f"El plan pide elementos que no existen: {', '.join(unknown)}.")
    available, current, previous = _periods(req)
    if req.reference:
        if req.reference not in available:
            raise NotFound("La ola de referencia no está disponible.")
        previous = [req.reference]
    df = responses(req)
    now, ref = _slice(df, current, req.filters), _slice(df, previous, req.filters) if previous else None
    out = []
    for i, q in enumerate(req.questions):
        question = by_q[q]
        if question["kind"] == "cat":  # una marca no preguntada en la ola no se muestra como 0%
            absent = [syn.BRANDS[b] for b in syn.BRANDS if req.study in ("retail", "bebidas") and not any(syn.asked(b, w) for w in current)]
            question = {**question, "options": [o for o in question["options"] if o not in absent]}
        out.append(tables.build(now, ref, question, [by_b[b] for b in req.banners], percent=req.percent, weighted=req.weighted,
                                show95=req.show95, show90=req.show90, correct=req.correct, rules=req.rules))
        if on_table:
            on_table(i + 1, len(req.questions))
    return dict(tables=out, reference=previous[-1] if previous else None)


def cex_dashboard(q: Query) -> dict[str, Any]:
    ds = dataset(q.study)
    if ds.spec.module != "CEX":
        raise ValueError("Este estudio no es CEX.")
    available, current, previous = _periods(q)
    all_rows = responses(q)
    df = _slice(all_rows, current, q.filters)
    ref = _slice(all_rows, previous, q.filters) if previous else None
    until = available[: available.index(q.wave) + 1][-12:]
    trend = []
    for w in until:
        d = _slice(all_rows, resolve_period(available, w, q.period), q.filters)
        s, n = cex.satisfaction(d, q.rules), cex.nps(d, q.rules)
        trend.append(dict(wave=w, top=s.get("top"), nps=n.get("net")))
    return dict(cases=df.height, effective=effective_base(df["weight"].to_numpy()), waves=current, reference=previous[-1] if previous else None,
                cards=cex.cards(df, ref, q.rules), trend=trend, attributes=cex.attributes(df, q.rules),
                by_channel=cex.journey(df, "channel", syn.CHANNEL, q.rules), by_zone=cex.journey(df, "zone", syn.ZONE, q.rules))


def driver_analysis(q: DriversRequest) -> dict[str, Any]:
    ds = dataset(q.study)
    if ds.spec.module != "CEX":
        raise ValueError("Los drivers se calculan en estudios CEX.")
    _, current, _ = _periods(q)
    df = _slice(responses(q), current, q.filters)
    y, x = cex.driver_matrix(df)
    a = drivers.analyze(y, x, q.missing)
    top = cex.attributes(df, q.rules)
    items = [dict(name=t["name"], performance=t.get("top"), **{k: float(a[k][i]) for k in ("shapley", "johnson", "correlation", "beta", "vif")}) for i, t in enumerate(top)]
    complete = ~np.isnan(x).any(axis=1)
    xc, dc = x[complete], df.filter(pl.Series(complete))
    labels, silhouettes = multivariate.kmeans(xc, q.groups, q.seed)
    segments = []
    for k in range(q.groups):
        part = dc.filter(pl.Series(labels == k))
        att, n = cex.attributes(part, q.rules), cex.nps(part, q.rules)
        segments.append(dict(name=f"Segmento {k + 1}", size=100 * part.height / dc.height, n=part.height, suppressed=n["suppressed"],
                             **({} if n["suppressed"] else dict(wait=att[0].get("top"), solve=att[3].get("top"), kind=att[1].get("top"), nps=n["net"]))))
    eigen = multivariate.principal_components(xc)
    return dict(items=items, used=a["used"], total=a["total"], excluded=a["excluded"], r2=a["r2"], segments=segments, seed=q.seed,
                silhouettes=[dict(groups=k, value=v) for k, v in silhouettes.items()], eigenvalues=eigen.tolist(), explained=(100 * eigen / eigen.sum()).tolist())


def bht_dashboard(q: Query) -> dict[str, Any]:
    ds = dataset(q.study)
    if ds.brand is None:
        raise ValueError("Este estudio no es BHT.")
    available, current, _ = _periods(q)
    brand = brands(q)
    df = _slice(brand, current, q.filters)
    main = [(c, syn.BRANDS[c], df.filter(pl.col("brand") == c)) for c in syn.MAIN_BRANDS]
    until = [w for w in available if w <= q.wave]
    quarter = lambda w: f"{(int(w[4:]) - 1) // 3 + 1}T{w[2:4]}"  # noqa: E731
    order = list(dict.fromkeys(quarter(w) for w in until))[-12:]
    trend = []
    history = _slice(brand, until, q.filters).with_columns(pl.col("wave").map_elements(quarter, return_dtype=pl.String).alias("quarter"))
    for code, name, _ in main:
        own = history.filter(pl.col("brand") == code)
        trend.append(dict(brand=name, values=[bht.metrics(own.filter(pl.col("quarter") == k), ["tom"], q.rules).get("tom") for k in order]))
    shown = [(n, d) for _, n, d in main if d.height >= q.rules.min_base]
    profile = bht.image_profile(np.array([[bht.rate(d, f"img{i + 1}") for _, d in shown] for i in range(6)])) if shown else np.zeros((6, 0))
    people = _slice(ds.responses, current, q.filters)
    aware = [dict(brand=n, asked=d.height > 0, **bht.awareness(d, q.rules)) for _, n, d in main]
    visible = [a for a in aware if not a["suppressed"]]
    return dict(cases=people.height, waves=current, quarters=order, trend=trend, awareness=aware,
                category_average={k: float(np.mean([a[k] for a in visible])) for k in ("tom", "spont", "aided", "aware")} if visible else None,
                funnel=[dict(brand=n, asked=d.height > 0, **bht.funnel(d, q.rules)) for _, n, d in main],
                image=dict(brands=[n for n, _ in shown], rows=[dict(name=a, values=profile[i].tolist()) for i, a in enumerate(syn.IMAGE)]),
                advertising=[dict(brand=n, asked=d.height > 0, **bht.advertising(d, q.rules)) for _, n, d in main])


def open_text(study: str, wave: str, mode: str) -> dict[str, Any]:
    ds = dataset(study)
    if ds.spec.module != "CEX":
        raise ValueError("Este estudio no tiene preguntas abiertas cargadas.")
    df = ds.responses.filter(pl.col("wave") == wave)
    if not df.height:
        raise NotFound("La ola pedida no existe.")
    texts = df["verbatim"].to_list()
    return dict(cases=df.height, answered=sum(bool(t) for t in texts), groups=coding.group(texts, mode),
                codebook=[{k: c[k] for k in ("code", "label", "parent")} for c in coding.CODEBOOK])



