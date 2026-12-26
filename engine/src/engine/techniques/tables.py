"""Tablas de banner con significancia dentro de cada banner y contra una ola de referencia."""

from string import ascii_uppercase
from typing import Any

import numpy as np
import polars as pl

from ..core.bases import effective_base
from ..core.rules import Rules
from ..core.states import answered
from ..core.study import SCALE7, SCALE_NPS, Cut
from . import significance as sig


def box_label(name: str, pair: tuple[int, int]) -> str:
    return f"{name} {pair[1] - pair[0] + 1} Box ({Cut.text(pair)})"


def groups(cut: Cut) -> tuple[list[int], list[int], list[int]]:
    top, bottom = (list(range(lo, hi + 1)) for lo, hi in (cut.top, cut.bottom))
    return top, [c for c in range(cut.low, cut.high + 1) if c not in top and c not in bottom], bottom


def lines_for(question: dict[str, Any]) -> list[dict[str, Any]]:
    kind = question["kind"]
    code = lambda c, label=None: dict(label=label or str(c), kind="share", codes=[c])  # noqa: E731
    if kind == "scale":
        cut: Cut = question.get("cut", SCALE7)
        top, middle, bottom = groups(cut)
        return [dict(label=box_label("Top", cut.top), kind="share", codes=top, net=True), code(top[-1], question.get("top_label")),
                *[code(c) for c in reversed(middle + top[:-1])],
                dict(label=box_label("Bottom", cut.bottom), kind="share", codes=bottom, net=True),
                dict(label=question["net_label"], kind="net", plus=top, minus=bottom, net=True),
                dict(label="Media", kind="mean"), dict(label="Desviación estándar", kind="sd"), dict(label="Error estándar", kind="se")]
    if kind == "nps":
        cut = question.get("cut", SCALE_NPS)
        top, middle, bottom = groups(cut)
        passive = [dict(label=f"Pasivos ({Cut.text((middle[0], middle[-1]))})", kind="share", codes=middle)] if middle else []
        return [dict(label=f"Promotores ({Cut.text(cut.top)})", kind="share", codes=top), *passive,
                dict(label=f"Detractores ({Cut.text(cut.bottom)})", kind="share", codes=bottom),
                dict(label="NPS", kind="net", plus=top, minus=bottom, net=True)]
    return [code(c) for c in question["options"]]


class Column:
    def __init__(self, df: pl.DataFrame, question: dict[str, Any], weighted: bool):
        x = df[question["column"]].to_numpy()
        w = df["weight"].to_numpy() if weighted else np.ones(df.height)
        keep = answered(x) if question["kind"] != "cat" else df[question["column"]].is_not_null().to_numpy()
        self.x, self.w = x[keep], w[keep]
        self.n, self.total = len(self.x), float(self.w.sum())
        self.eff = effective_base(self.w)
        self.numeric = question["kind"] != "cat"
        if self.numeric and self.n:
            self.mean = float(np.average(self.x, weights=self.w))
            self.variance = float(np.average((self.x - self.mean) ** 2, weights=self.w)) * (self.eff / (self.eff - 1) if self.eff > 1 else 1)

    def amount(self, codes: list) -> float:
        return float(self.w[np.isin(self.x, codes)].sum())

    def share(self, codes: list) -> float:
        return self.amount(codes) / self.total if self.total else 0.0


def _value(line: dict, c: Column, percent: str, row_total: float, grand: float) -> float:
    match line["kind"]:
        case "share":
            base = {"column": c.total, "row": row_total, "total": grand}[percent]
            return 100 * c.amount(line["codes"]) / base if base else 0.0
        case "net":
            return 100 * (c.share(line["plus"]) - c.share(line["minus"]))
        case "mean":
            return c.mean
        case "sd":
            return float(np.sqrt(c.variance))
        case _:
            return float(np.sqrt(c.variance / c.eff))


def _p_value(line: dict, a: Column, b: Column) -> float | None:
    match line["kind"]:
        case "share":
            return sig.proportions(a.share(line["codes"]), a.eff, b.share(line["codes"]), b.eff)
        case "net":
            return sig.nets(a.share(line["plus"]), a.share(line["minus"]), a.eff, b.share(line["plus"]), b.share(line["minus"]), b.eff)
        case "mean":
            return sig.means(a.mean, a.variance, a.eff, b.mean, b.variance, b.eff)
    return None


def build(df: pl.DataFrame, reference: pl.DataFrame | None, question: dict[str, Any], banners: list[dict[str, Any]], *, percent: str = "column",
          weighted: bool = True, show95: bool = True, show90: bool = True, correct: bool = False, rules: Rules = Rules()) -> dict[str, Any]:
    columns: list[tuple[str, str, Column]] = [("Total", "", Column(df, question, weighted))]
    for b in banners:
        columns += [(b["label"], o, Column(df.filter(pl.col(b["column"]) == o), question, weighted)) for o in b["options"]]
    letters = [ascii_uppercase[i] if i < 26 else ascii_uppercase[i // 26 - 1] + ascii_uppercase[i % 26] for i in range(len(columns))]
    ref = Column(reference, question, weighted) if reference is not None and reference.height else None
    hidden = [c.n < rules.min_base for *_, c in columns]
    total = columns[0][2]

    def shown(level: int) -> bool:
        return (level == 95 and show95) or (level == 90 and show90)

    rows = []
    for line in lines_for(question):
        row_total = total.amount(line["codes"]) if line["kind"] == "share" else 0.0
        values = [None if hidden[i] else _value(line, c, percent, row_total, total.total) for i, (*_, c) in enumerate(columns)]
        cells = []
        for i, (group, _, c) in enumerate(columns):
            if hidden[i]:
                cells.append({"suppressed": True})
                continue
            marks, trend = [], ""
            if group == "Total":
                if ref and ref.n >= rules.min_base and percent == "column":
                    p = _p_value(line, c, ref)
                    lv = sig.level(p) if p is not None else 0
                    if shown(lv):
                        arrow = "▲" if values[i] > _value(line, ref, "column", 0, 0) else "▼"
                        trend = arrow if lv == 95 else arrow + "·"
            elif percent == "column":
                peers = [j for j, (g, *_) in enumerate(columns) if g == group and j != i and not hidden[j]]
                size = len(peers) + 1
                for j in peers:
                    p = _p_value(line, c, columns[j][2])
                    if p is None or values[i] <= values[j]:
                        continue
                    lv = sig.level(min(1.0, p * size * (size - 1) / 2) if correct else p)
                    if shown(lv):
                        marks.append(dict(letter=letters[j] if lv == 95 else letters[j].lower(), level=lv))
            cells.append(dict(suppressed=False, value=values[i], marks=marks, trend=trend))
        rows.append(dict(label=line["label"], kind=line["kind"], net=line.get("net", False), cells=cells))
    return dict(id=question["id"], title=question["label"], rows=rows, columns=[
        dict(group=g, label=o, letter=letters[i], n=c.n, weighted=c.total, effective=c.eff, suppressed=hidden[i],
             low_base=not hidden[i] and c.n < rules.warn_base) for i, (g, o, c) in enumerate(columns)])
