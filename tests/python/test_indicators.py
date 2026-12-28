"""Indicadores contra resultados calculados a mano. Los datos de cada prueba están a la vista."""

import math

import numpy as np
import polars as pl
import pytest

from engine.core.bases import effective_base, publish
from engine.core.rules import Rules
from engine.core.states import NO_ANSWER, NOT_APPLICABLE, NOT_ASKED
from engine.core.waves import compare_questionnaires, period_code, period_title, previous_period, resolve_period
from engine.modules.bht import indicators as bht
from engine.modules.cex import indicators as cex
from engine.techniques import significance as sig

ALL = Rules(min_base=1, warn_base=1)


def frame(column: str, values: list[int], weights: list[float] | None = None) -> pl.DataFrame:
    return pl.DataFrame({column: values, "weight": weights or [1.0] * len(values)})


def test_nps_by_hand():
    # 4 promotores, 3 pasivos y 3 detractores de 10: 40% − 30% = 10
    r = cex.nps(frame("nps", [10, 10, 9, 9, 8, 7, 7, 6, 3, 0]), ALL)
    assert (r["top"], r["bottom"], r["net"]) == pytest.approx((40, 30, 10))


def test_weighted_nps_by_hand():
    # Promotor con peso 3 y detractor con peso 1: 75% − 25% = 50
    assert cex.nps(frame("nps", [10, 0], [3, 1]), ALL)["net"] == pytest.approx(50)


def test_net_satisfaction_uses_low_four_as_dissatisfied():
    # Escala 1 a 7: 6 y 7 satisfechos; 1 a 4 insatisfechos; 5 no suma ni resta. 2/5 − 2/5 = 0
    r = cex.satisfaction(frame("sat", [7, 6, 5, 4, 1]), ALL)
    assert (r["top"], r["bottom"], r["net"], r["mean"]) == pytest.approx((40, 40, 0, 4.6))


@pytest.mark.parametrize("missing", [NO_ANSWER, NOT_APPLICABLE, NOT_ASKED])
def test_special_states_never_enter_the_base(missing):
    r = cex.nps(frame("nps", [10, 0, missing, missing]), ALL)
    assert r["n"] == 2 and r["net"] == pytest.approx(0)


def test_empty_base_is_suppressed_without_error():
    assert cex.nps(frame("nps", [NO_ANSWER, NOT_APPLICABLE]), ALL)["suppressed"] is True


def test_effective_base():
    assert effective_base(np.array([1.0, 1, 1, 1])) == pytest.approx(4)
    assert effective_base(np.array([1.0, 3])) == pytest.approx(16 / 10)
    assert effective_base(np.zeros(3)) == 0


@pytest.mark.parametrize("n,suppressed,low", [(29, True, False), (30, False, True), (49, False, True), (50, False, False)])
def test_minimum_base_limits(n, suppressed, low):
    r = publish(n, Rules(), top=1.0)
    assert (r["suppressed"], r["low_base"], "top" in r) == (suppressed, low, not suppressed)


def test_minimum_base_uses_unweighted_cases():
    r = cex.nps(frame("nps", [10] * 20, [5.0] * 20), Rules())
    assert r["suppressed"] and set(r) == {"n", "suppressed", "low_base"}


def brand(**columns: list[bool]) -> pl.DataFrame:
    n = len(next(iter(columns.values())))
    names = ["tom", "spont", "aided", "consider", "trial", "usage", "pref", "ad_spont", "ad_aided", "attributed"]
    return bht.with_totals(pl.DataFrame({c: columns.get(c, [False] * n) for c in names} | {"weight": [1.0] * n}, schema={**{c: pl.Boolean for c in names}, "weight": pl.Float64}))


def test_awareness_counts_each_person_once():
    t, f = True, False
    r = bht.awareness(brand(tom=[t, f, f, f], spont=[f, t, f, f], aided=[t, t, t, f]), ALL)
    assert (r["tom"], r["spont"], r["aided"], r["aware"]) == pytest.approx((25, 50, 75, 75))


def test_funnel_conversion_and_warning():
    t, f = True, False
    r = bht.funnel(brand(aided=[t] * 4, consider=[t, t, f, f], trial=[t, f, f, f], usage=[t, t, f, f]), ALL)
    assert [s["value"] for s in r["stages"]] == pytest.approx([100, 50, 25, 50, 0])
    assert [s["exceeds"] for s in r["stages"]] == [False, False, False, True, False]


def test_brand_not_asked_is_not_zero():
    r = bht.awareness(brand(tom=[]), ALL)
    assert r["suppressed"] and "tom" not in r


def test_attribution_base_is_recall():
    t, f = True, False
    r = bht.advertising(brand(ad_spont=[t, f, f, f], ad_aided=[f, t, f, f], attributed=[t, f, f, f]), ALL)
    assert r["ad_total"] == pytest.approx(50) and r["attribution"]["value"] == pytest.approx(50) and r["attribution"]["n"] == 2


def test_image_profile_by_hand():
    # Total 100; esperado de la primera celda = 40 × 30 / 100 = 12
    observed = np.array([[10.0, 30], [20, 40]])
    assert bht.image_profile(observed)[0, 0] == pytest.approx(10 - 12)
    assert bht.image_profile(observed).sum() == pytest.approx(0)


def test_proportion_z_by_hand():
    # 60% y 50% con 100 casos: z = 0,10 / √(0,55·0,45·0,02) = 1,4213
    z = 0.10 / math.sqrt(0.55 * 0.45 * 0.02)
    assert sig.proportions(0.6, 100, 0.5, 100) == pytest.approx(math.erfc(z / math.sqrt(2)))
    assert sig.level(sig.proportions(0.6, 100, 0.5, 100)) == 0
    assert sig.level(sig.proportions(0.65, 200, 0.5, 200)) == 95


def test_nps_variance():
    assert sig.net_variance(0.5, 0.2) == pytest.approx(0.7 - 0.09)


def test_periods():
    waves = ["202511", "202512", "202601", "202603", "202604"]
    assert resolve_period(waves, "202604", "ytd") == ["202601", "202603", "202604"]
    assert resolve_period(waves, "202604", "m3") == ["202603", "202604"]  # febrero no existe y no se inventa
    assert resolve_period(waves, "202601", "m3") == ["202511", "202512", "202601"]
    assert resolve_period(waves, "202602", "wave") == []
    # El trimestre fijo es el mismo desde cualquiera de sus olas.
    assert resolve_period(waves, "202601", "q") == resolve_period(waves, "202603", "q") == ["202601", "202603"]


def test_comparison_periods_never_share_waves():
    waves = [f"{y}{m:02}" for y in (2025, 2026) for m in range(1, 13)]
    assert previous_period(waves, "202611", "wave") == ("202610", ["202610"])
    assert previous_period(waves, "202601", "q")[1] == ["202510", "202511", "202512"]
    assert previous_period(waves, "202611", "m3")[1] == ["202606", "202607", "202608"]
    assert previous_period(waves, "202603", "ytd")[1] == ["202501", "202502", "202503"]
    assert previous_period(waves, "202501", "ytd")[1] == [] == previous_period(waves, "202501", "wave")[1]
    for period in ("wave", "q", "m3", "m6", "m12", "ytd"):
        for w in waves:
            assert not set(resolve_period(waves, w, period)) & set(previous_period(waves, w, period)[1])
            assert len(period_code(w, period)) == 6
    assert [period_title("202601", p) for p in ("wave", "q", "m3", "ytd")] == ["ola 2026-01", "T1 2026", "nov 2025–ene 2026", "ene–ene 2026"]


def test_questionnaire_comparison_kinds():
    old = dict(questions={"A": {"text": "x", "scale": "1 a 5"}, "B": {"text": "y"}, "C": {"text": "z"}}, brands={"1": "Uno"})
    new = dict(questions={"A": {"text": "x", "scale": "1 a 7"}, "B2": {"text": "y"}}, brands={"1": "Uno", "2": "Dos"})
    assert {c["kind"] for c in compare_questionnaires(old, new)} == {"scale_changed", "renamed", "question_removed", "brand_added"}
    assert compare_questionnaires(old, old) == []
