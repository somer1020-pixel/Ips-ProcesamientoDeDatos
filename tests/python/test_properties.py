"""Propiedades que deben cumplirse con cualquier dato."""

import numpy as np
import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.core.rules import Rules
from engine.modules.bht import indicators as bht
from engine.modules.cex import indicators as cex
from engine.techniques import drivers, weighting

ALL = Rules(min_base=1, warn_base=1)
weight = st.floats(0.05, 20)


@given(st.lists(st.tuples(st.integers(-3, 10), weight), min_size=1, max_size=60))
def test_nps_range_and_parts(rows):
    r = cex.nps(pl.DataFrame({"nps": [a for a, _ in rows], "weight": [w for _, w in rows]}), ALL)
    if not r["suppressed"]:
        assert -100 - 1e-9 <= r["net"] <= 100 + 1e-9
        assert r["top"] + r["bottom"] <= 100 + 1e-9
        assert 1 - 1e-9 <= r["effective"] <= r["n"] + 1e-9


@given(st.lists(st.tuples(st.booleans(), st.booleans(), st.booleans(), weight), min_size=1, max_size=60))
def test_awareness_order(rows):
    tom, spont, aided, w = zip(*rows)
    df = pl.DataFrame(dict(tom=tom, spont=spont, aided=aided, ad_spont=tom, ad_aided=aided, weight=w))
    r = bht.awareness(bht.with_totals(df), ALL)
    assert r["aware"] + 1e-9 >= r["spont"] >= r["tom"] - 1e-9 and r["aware"] + 1e-9 >= r["aided"]


@settings(max_examples=40, deadline=None)
@given(st.integers(0, 10_000))
def test_rim_meets_targets_when_it_converges(seed):
    rng = np.random.default_rng(seed)
    variables = {"a": rng.choice(["x", "y"], 400, p=[0.4, 0.6]), "b": rng.choice(["p", "q", "r"], 400)}
    targets = {"a": {"x": 50, "y": 50}, "b": {"p": 30, "q": 30, "r": 40}}
    r = weighting.rim(variables, targets)
    assert r.converged and abs(r.weights.sum() - 400) < 1e-6
    for name, goal in targets.items():
        for category, share in goal.items():
            assert abs(100 * r.weights[variables[name] == category].sum() / 400 - share) < 1e-3


@settings(max_examples=25, deadline=None)
@given(st.integers(0, 10_000))
def test_importance_adds_up(seed):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(200, 4)) + rng.normal(size=(200, 1))
    y = x @ np.array([0.5, 0.3, 0.1, 0.2]) + rng.normal(size=200)
    r = drivers.analyze(y, x)
    assert abs(r["shapley"].sum() - 100) < 1e-6 and abs(r["johnson"].sum() - 100) < 1e-6
    design = np.column_stack([np.ones(200), x])
    residual = y - design @ np.linalg.lstsq(design, y, rcond=None)[0]
    assert abs(r["r2"] - (1 - residual.var() / y.var())) < 1e-9  # comprobado con una regresión independiente
