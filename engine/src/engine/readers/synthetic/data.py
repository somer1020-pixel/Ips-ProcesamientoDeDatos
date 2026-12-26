"""Estudios sintéticos deterministas. Ninguna cifra proviene de un estudio real ni de los mockups."""

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import numpy as np
import polars as pl

from ...core.states import NO_ANSWER, NOT_APPLICABLE
from ...core.waves import month_index
from ...techniques.weighting import rim

SEX = ["Hombre", "Mujer"]
AGE = ["18 a 34", "35 a 54", "55 o más"]
ZONE = ["Metropolitana", "Norte", "Sur"]
CHANNEL = ["Caja", "Ejecutivo", "Autoservicio", "App"]
REASON = ["Retiró o depositó dinero", "Contrató un producto", "Resolvió un problema"]
ATTRIBUTES = ["Tiempo de espera", "Amabilidad del personal", "Claridad de la información",
              "Resolución en primera visita", "Comodidad del lugar", "Disponibilidad de puntos de atención"]
BRANDS = {"1000": "Marca Demo", "1001": "Marca A", "1002": "Marca B", "1003": "Marca C", "1004": "Marca D", "1005": "Marca E"}
MAIN_BRANDS = ["1000", "1001", "1002", "1003"]
IMAGE = ["Confiable", "Innovadora", "Buen precio", "Cercana", "De calidad", "Para gente como yo"]
TARGETS = {"Sexo": {"Hombre": 48.0, "Mujer": 52.0},
           "Edad": {"18 a 34": 35.0, "35 a 54": 36.0, "55 o más": 29.0},
           "Zona": {"Metropolitana": 42.0, "Norte": 31.0, "Sur": 27.0}}
PII = ["NOMBRE", "TELEFONO", "EMAIL"]


@dataclass(frozen=True)
class StudySpec:
    key: str
    module: str
    seed: int
    waves: tuple[str, ...]
    cases: int
    defects: bool = False


def _months(end: str, count: int, step: int = 1) -> tuple[str, ...]:
    last = month_index(end)
    return tuple(f"{m // 12}{m % 12 + 1:02d}" for m in range(last - step * (count - 1), last + 1, step))


SPECS = {s.key: s for s in [
    StudySpec("banco", "CEX", 11, _months("202611", 24), 1180, defects=True),
    StudySpec("retail", "BHT", 23, _months("202611", 35), 420),
    StudySpec("telco", "CEX", 37, _months("202611", 8, 3), 900),
    StudySpec("bebidas", "BHT", 41, _months("202611", 24), 360),
    StudySpec("autos", "CEX", 53, ("202611",), 610, defects=True),
]}

VERBATIMS: dict[str, list[str]] = {
    "neg": ["Mucho tiempo de espera", "Mucho tiempo de espera!", "mucho tiempo en espera", "Esperé demasiado", "espere demasiado",
            "Pocas cajas abiertas", "pocas cajas abiertas.", "Había pocas cajas", "Tuve que volver al otro día", "tuve que volver otro día",
            "El sistema estaba caído", "sistema caído", "Nadie me dio información", "No me dieron información clara"],
    "pos": ["Muy buena atención", "muy buena atencion", "Buen trato del personal", "buen trato de personal", "Muy amable la ejecutiva",
            "Me resolvieron rápido", "me resolvieron rapido", "Rápido y resuelto", "Lugar cómodo y limpio", "lugar comodo"],
    "neu": ["ok", "Normal", "normal", "Sin comentarios"],
}


@dataclass
class Dataset:
    spec: StudySpec
    responses: pl.DataFrame
    brand: pl.DataFrame | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def waves(self) -> list[str]:
        return list(self.spec.waves)


def _demographics(rng: np.random.Generator, n: int) -> dict[str, np.ndarray]:
    return {"sex": np.array(SEX)[rng.choice(2, n, p=[.45, .55])],
            "age": np.array(AGE)[rng.choice(3, n, p=[.27, .41, .32])],
            "zone": np.array(ZONE)[rng.choice(3, n, p=[.52, .27, .21])]}


def _weights(d: dict[str, np.ndarray]) -> np.ndarray:
    return rim({"Sexo": d["sex"], "Edad": d["age"], "Zona": d["zone"]}, TARGETS).weights


def _scale(x: np.ndarray, top: int = 7) -> np.ndarray:
    return np.clip(np.rint(x), 1, top).astype(int)


def _cex_wave(spec: StudySpec, wave: str, i: int) -> pl.DataFrame:
    rng = np.random.default_rng([spec.seed, int(wave)])
    n = spec.cases + int(rng.integers(0, 40))
    d = _demographics(rng, n)
    channel = rng.choice(4, n, p=[.475, .47, .037, .018])
    reason = rng.choice(3, n, p=[.45, .3, .25])
    latent = rng.normal(0, 1, n) + .012 * (i - 12) + np.array([-.16, .2, -.1, .1])[channel] + .12 * (d["age"] == AGE[2])
    centers = np.array([4.6, 5.9, 5.5, 5.15, 5.6, 4.8]) + rng.normal(0, .04, 6)
    items = np.column_stack([_scale(c + .95 * latent + rng.normal(0, 1.05, n)) for c in centers])
    load = np.array([.27, .15, .14, .25, .08, .13])
    sat = _scale(5.55 + (items - centers) @ load * 1.05 + rng.normal(0, .62, n))
    nps = np.clip(np.rint(8.1 + (sat - 5.5) * 1.25 + rng.normal(0, 1.1, n)), 0, 10).astype(int)
    ces = _scale(5.5 + .8 * latent + rng.normal(0, 1.1, n))
    retention = _scale(4 + .5 * (sat - 5.5) + rng.normal(0, .7, n), 5)
    ces[reason == 0] = np.where(rng.random((reason == 0).sum()) < .35, NOT_APPLICABLE, ces[reason == 0])
    for arr, rate in [(ces, .01), (retention, .02)]:
        arr[(arr >= 0) & (rng.random(n) < rate)] = NO_ANSWER
    for j in range(6):
        items[rng.random(n) < .006, j] = NO_ANSWER
    mood = np.where(sat >= 6, "pos", np.where(sat <= 4, "neg", "neu"))
    text = [VERBATIMS[m][int(rng.integers(len(VERBATIMS[m])))] if rng.random() < .9 else "" for m in mood]
    problems = [np.where(rng.random(n) < p, 1, 0) for p in (.22, .12, .06)]
    days = rng.integers(1, 28, n)
    cols: dict[str, Any] = {
        "id": [f"S-{k + 1:05d}" for k in range(n)], "wave": [wave] * n,
        "date": [f"{wave[:4]}-{wave[4:]}-{x:02d}" for x in days], **d,
        "channel": np.array(CHANNEL)[channel], "reason": np.array(REASON)[reason], "sat": sat, "nps": nps, "ces": ces,
        **{f"attr{j + 1}": items[:, j] for j in range(6)}, "retention": retention,
        **{f"prob{j + 1}": problems[j] for j in range(3)}, "verbatim": text,
        "segment": np.array(["Preferente", "Masivo"])[rng.choice(2, n, p=[.2, .8])], "weight": _weights(d)}
    return pl.DataFrame(cols)


def asked(code: str, wave: str) -> bool:
    if code == "1003":
        return wave >= "202501" and not ("202507" <= wave <= "202512")
    if code == "1004":
        return wave < "202611"
    if code == "1005":
        return wave >= "202611"
    return True


def _bht_wave(spec: StudySpec, wave: str, i: int) -> tuple[pl.DataFrame, pl.DataFrame]:
    rng = np.random.default_rng([spec.seed, int(wave)])
    n = spec.cases + int(rng.integers(0, 20))
    d = _demographics(rng, n)
    category = rng.random(n) < .7
    ids = [f"R-{k + 1:05d}" for k in range(n)]
    codes = [c for c in BRANDS if asked(c, wave)]
    base_tom = {"1000": .29 + .0014 * i, "1001": .31 - .0012 * i, "1002": .12 + .0008 * i, "1003": .045 + .0005 * i, "1004": .03, "1005": .03}
    p = np.array([base_tom[c] for c in codes])
    first = rng.choice(len(codes) + 1, n, p=[*p, 1 - p.sum()])
    preferred = np.full(n, -1)
    long: list[pl.DataFrame] = []
    params = {  # espontáneo, ayudado, consideración, prueba, uso, preferencia, publicidad, atribución
        "1000": (.53, .86, .67, .79, .70, .62, .42, .64), "1001": (.5, .84, .62, .78, .65, .58, .38, .58),
        "1002": (.38, .73, .5, .63, 1.06, .36, .21, .42), "1003": (.2, .56, .35, .62, .6, .35, .1, .34),
        "1004": (.06, .09, .3, .5, .5, .2, .04, .3), "1005": (.05, .11, .3, .5, .5, .2, .05, .3)}
    tilt = np.array([[.04, -.02, 0, -.01], [-.08, .1, -.03, .02], [-.07, -.08, .1, .05],
                     [.06, -.04, 0, -.02], [.05, .03, -.04, -.03], [.01, .01, 0, -.01]])
    top = 7 if wave >= "202611" else 5
    for b, code in enumerate(codes):
        sp, ai, co, tr, us, pr, ad, at = params[code]
        tom = first == b
        spont = tom | (rng.random(n) < sp)
        aided = rng.random(n) < np.where(spont, .93, ai)
        known = spont | aided
        consider = known & (rng.random(n) < co + .06 * category)
        score = np.where(consider, rng.integers(top - 1, top + 1, n), rng.integers(1, top - 1, n))
        trial = consider & (rng.random(n) < tr)
        usage = trial & (rng.random(n) < us) if us <= 1 else (trial & (rng.random(n) < .9)) | (consider & ~trial & (rng.random(n) < .24))
        pref = usage & (preferred < 0) & (rng.random(n) < pr)
        preferred[pref] = b
        ad_sp = known & (rng.random(n) < ad * .42)
        ad_ai = known & (rng.random(n) < np.where(ad_sp, .85, ad))
        recall = ad_sp | ad_ai
        size = .1 + .42 * known.mean()
        image = {f"img{k + 1}": known & (rng.random(n) < size + (tilt[k, b] if b < 4 else 0) + .08 * usage) for k in range(6)}
        long.append(pl.DataFrame({"id": ids, "wave": [wave] * n, "brand": [code] * n, "tom": tom, "spont": spont, "aided": aided,
                                  "consider": consider, "score": score, "scale": [top] * n, "trial": trial, "usage": usage, "pref": pref,
                                  "ad_spont": ad_sp, "ad_aided": ad_ai, "attributed": recall & (rng.random(n) < at), **image}))
    names = [BRANDS[c] for c in codes] + ["Otra o ninguna"]
    demo = long[0]
    resp = pl.DataFrame({"id": ids, "wave": [wave] * n, "date": [f"{wave[:4]}-{wave[4:]}-{x:02d}" for x in rng.integers(1, 28, n)], **d,
                         "category_user": np.where(category, "Usuario", "No usuario"), "tom": np.array(names)[first],
                         "preferred": np.array([*names[:-1], "Ninguna"])[preferred], "known_demo": (demo["spont"] | demo["aided"]).cast(pl.Int64),
                         "usage_demo": demo["usage"].cast(pl.Int64), "weight": _weights(d)})
    return resp, pl.concat(long).join(resp.select("id", "sex", "age", "zone", "category_user", "weight"), on="id", how="left")


@lru_cache(maxsize=8)
def load(key: str) -> Dataset:
    spec = SPECS[key]
    if spec.module == "CEX":
        return Dataset(spec, pl.concat([_cex_wave(spec, w, i) for i, w in enumerate(spec.waves)]))
    parts = [_bht_wave(spec, w, i) for i, w in enumerate(spec.waves)]
    return Dataset(spec, pl.concat([p[0] for p in parts]), pl.concat([p[1] for p in parts]))


# --- Metadatos y archivo «original» con defectos conocidos -------------------------------------------------

def variables(module: str) -> list[dict[str, Any]]:
    """name, label, columna interna, opciones válidas, si venía aprobada en la plantilla."""
    v = lambda name, label, col, lo=None, hi=None, template=False, kind="num": dict(  # noqa: E731
        name=name, label=label, column=col, low=lo, high=hi, template=template, kind=kind)
    demo = [v("D1", "Sexo", "sex", template=True, kind="cat"), v("D2", "Zona geográfica", "zone", template=True, kind="cat"),
            v("D3", "Tramo de edad", "age", template=True, kind="cat")]
    if module == "CEX":
        return [v("P1", "Satisfacción general con el servicio", "sat", 1, 7, True), v("P2", "Probabilidad de recomendar la empresa", "nps", 0, 10, True),
                v("P3", "Facilidad para resolver su trámite", "ces", 1, 7),
                *[v(f"P4_{i + 1}", f"Satisfacción con el aspecto: {a}", f"attr{i + 1}", 1, 7, True) for i, a in enumerate(ATTRIBUTES)],
                v("P5", "Motivo principal de su visita", "reason", kind="cat"), v("P6", "Canal de atención utilizado", "channel", kind="cat"),
                *[v(f"P7_{i + 1}", t, f"prob{i + 1}", 0, 1) for i, t in enumerate(["Problema en la visita: espera", "Problema en la visita: sistema", "Problema en la visita: información"])],
                v("P9", "¿Seguirá siendo cliente en 12 meses?", "retention", 1, 5), v("P14", "Comentario sobre su experiencia", "verbatim", template=True, kind="text"),
                *demo, v("BD_SEGM", "Segmento interno del cliente", "segment", kind="cat")]
    return [v("P1", "Primera marca que menciona", "tom", template=True, kind="cat"), v("P20", "Marca preferida", "preferred", kind="cat"),
            v("P3_1000", "Marca conocida: Marca Demo", "known_demo", 0, 1), v("P11_1000", "Uso actual de la marca: Marca Demo", "usage_demo", 0, 1), *demo,
            v("BD_CAT", "Usuario de la categoría", "category_user", kind="cat")]


def original(key: str, wave: str) -> pl.DataFrame:
    """Archivo tal como llegó. En los estudios con defectos, la última ola trae problemas conocidos."""
    ds = load(key)
    cols = {v["column"]: v["name"] for v in variables(ds.spec.module)}
    df = ds.responses.filter(pl.col("wave") == wave).select("id", "date", *cols).rename({"id": "ID", "date": "FECHA", **cols})
    if ds.spec.module == "CEX":
        df = df.with_columns(pl.lit(None, dtype=pl.String).alias("P22_OTRO"))
    n = pl.int_range(1, df.height + 1).cast(pl.String)
    df = df.with_columns(("Persona sintética " + n).alias("NOMBRE"), ("+56 9 0000 " + n.str.zfill(4)).alias("TELEFONO"),
                         ("persona" + n + "@example.invalid").alias("EMAIL"))
    if ds.spec.defects and wave == ds.waves[-1]:
        row = pl.int_range(0, df.height)
        next_month = f"{(month_index(wave) + 1) // 12}-{(month_index(wave) + 1) % 12 + 1:02d}-01"
        df = df.with_columns(pl.when(row.is_in([40, 91, 300])).then(8).otherwise(pl.col("P7_3")).alias("P7_3"),
                             pl.when(row.is_in([10, 20, 30, 50, 60])).then(pl.lit(next_month)).otherwise(pl.col("FECHA")).alias("FECHA"))
        df = pl.concat([df, df[[17, 233]]])
    return df


def questionnaires() -> tuple[dict[str, Any], dict[str, Any]]:
    yes_no = {"1": "Sí", "2": "No"}
    old = {"brands": {k: v for k, v in BRANDS.items() if k != "1005"}, "questions": {
        "P1": {"text": "Primera marca que menciona"}, "P3": {"text": "¿Qué marcas conoce?"}, "P8": {"text": "Consideración", "scale": "1 a 5"},
        "P12_A": {"text": "Imagen: es confiable", "options": yes_no}, "P15": {"text": "Vio publicidad", "options": yes_no},
        "P21": {"text": "Medio donde vio la publicidad"}}}
    new = {"brands": {k: v for k, v in BRANDS.items() if k != "1004"}, "questions": {
        "P1": {"text": "Primera marca que menciona"}, "P3": {"text": "¿Qué marcas conoce, aunque sea de nombre?"},
        "P8": {"text": "Consideración", "scale": "1 a 7"}, "P12_1": {"text": "Imagen: es confiable", "options": yes_no},
        "P15": {"text": "Vio publicidad", "options": {"1": "No", "2": "Sí"}}}}
    return old, new
