import numpy as np
import pandas as pd
import pytest

from macrosignal.features import transforms as T
from macrosignal.scoring.composite import score_asof


def _m(values, start="2020-01-01"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="MS"), dtype=float)


def test_to_monthly_averages_and_keeps_gaps():
    s = pd.Series([1.0, 3.0, 10.0], index=pd.to_datetime(["2020-01-03", "2020-01-20", "2020-03-05"]))
    m = T.to_monthly(s)
    assert list(m.index) == list(pd.date_range("2020-01-01", periods=3, freq="MS"))
    assert m.iloc[0] == 2.0 and np.isnan(m.iloc[1]) and m.iloc[2] == 10.0


def test_changes_and_growth():
    s = _m([100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 120])
    assert T.change(s, 12).iloc[-1] == 20
    assert np.isclose(T.pct_change(s, 12).iloc[-1], 20.0)
    assert np.isclose(T.annualised_growth(s, 3).iloc[-1], 100 * ((120 / 109) ** 4 - 1))


def test_pct_change_propagates_missing_instead_of_filling():
    s = _m([100] * 12 + [110])
    s.iloc[0] = np.nan
    assert np.isnan(T.pct_change(s, 12).iloc[-1])


def test_real_rate_construction():
    ff = _m([5.0] * 13)
    cpi = _m([100] * 12 + [103])
    rr = T.construct("real_rate", [ff, cpi])
    assert np.isclose(rr.iloc[-1], 2.0)


def test_spread_construction_aligns_on_dates():
    a = _m([5, 6, 7])
    b = _m([1, 1], start="2020-02-01")
    out = T.construct("spread", [a, b])
    assert np.isnan(out.iloc[0]) and out.iloc[1] == 5 and out.iloc[2] == 6


def test_percentile_midrank_and_risk_mapping():
    h = _m([1, 2, 3, 4, 5])
    assert T.expanding_percentile_last(h) == pytest.approx(0.9)
    assert T.risk_from_percentile(0.5, 1) == 0
    assert T.risk_from_percentile(0.3, 1) == 0  # better than median -> no risk
    assert T.risk_from_percentile(1.0, 1) == 100
    assert T.risk_from_percentile(0.0, -1) == 100  # lower is riskier
    assert T.risk_from_percentile(0.75, 1) == pytest.approx(50)


def test_zscore_and_breach_run():
    h = _m([0, 0, 0, 0, 4])
    assert T.expanding_zscore_last(h) > 1.5
    mask = T.breach_mask(_m([1, -1, -1, 1, -1, -1, -1]), 0.0, "below")
    assert T.consecutive_true(mask) == 3


# ---- scoring ----------------------------------------------------------------------------------


def _feats(registry, asof, risk=50.0, overrides=None):
    rows = []
    for iid, ind in registry.active_indicators.items():
        freq = max(
            (registry.raw_series[s].frequency for s in ind.inputs), key=lambda f: {"D": 1, "W": 1, "M": 1, "Q": 3}[f]
        )
        rows.append(
            {
                "asof": asof,
                "indicator_id": iid,
                "observation_month": asof - pd.offsets.MonthBegin(1),
                "signal_month": asof - pd.offsets.MonthBegin(1),
                "last_available": asof - pd.Timedelta(days=3),
                "frequency": freq,
                "signal": 1.0,
                "risk": risk,
                "percentile": 0.75,
            }
        )
    df = pd.DataFrame(rows)
    for iid, kv in (overrides or {}).items():
        for k, v in kv.items():
            df.loc[df["indicator_id"] == iid, k] = v
    return df


@pytest.mark.parametrize("risk", [0.0, 37.5, 100.0])
def test_composite_bounded_and_contributions_sum(registry, settings, risk):
    s, c = score_asof(_feats(registry, pd.Timestamp("2024-06-30"), risk), registry, settings)
    assert 0 <= s["composite"] <= 100
    assert s["composite"] == pytest.approx(risk)
    assert c["contribution"].sum() == pytest.approx(s["composite"])
    assert s["reliable"]


def test_mixed_risks_contributions_sum(registry, settings):
    f = _feats(registry, pd.Timestamp("2024-06-30"))
    f["risk"] = np.linspace(0, 100, len(f))
    s, c = score_asof(f, registry, settings)
    assert c["contribution"].sum() == pytest.approx(s["composite"])
    assert s["band"] == settings.scoring.band_for(s["composite"])


def test_stale_critical_indicator_flags_unreliable(registry, settings):
    asof = pd.Timestamp("2024-06-30")
    f = _feats(registry, asof, overrides={"SAHM": {"last_available": asof - pd.Timedelta(days=400)}})
    s, c = score_asof(f, registry, settings)
    assert c.set_index("indicator_id").loc["SAHM", "status"] == "stale"
    assert not s["reliable"]
    assert "SAHM" in s["reliability_notes"]


def test_missing_data_reduces_coverage(registry, settings):
    asof = pd.Timestamp("2024-06-30")
    drop = ["TSY_VOL", "INDPRO", "PERMIT"]  # two whole categories
    f = _feats(registry, asof, overrides={i: {"signal": np.nan} for i in drop})
    s, c = score_asof(f, registry, settings)
    assert s["categories_used"] == 3
    assert not s["reliable"]
    assert c.loc[c["indicator_id"].isin(drop), "contribution"].eq(0).all()


def test_insufficient_history_is_not_scored(registry, settings):
    asof = pd.Timestamp("2024-06-30")
    f = _feats(registry, asof, overrides={"CORP_SPREAD": {"risk": np.nan}})
    s, c = score_asof(f, registry, settings)
    assert c.set_index("indicator_id").loc["CORP_SPREAD", "status"] == "insufficient_history"
    assert not s["reliable"]  # CORP_SPREAD is critical


def test_lagging_signal_month_is_stale(registry, settings):
    asof = pd.Timestamp("2024-06-30")
    f = _feats(registry, asof, overrides={"PAYEMS": {"signal_month": pd.Timestamp("2023-06-01")}})
    _, c = score_asof(f, registry, settings)
    assert c.set_index("indicator_id").loc["PAYEMS", "status"] == "stale"


def test_health_verdict_fails_on_stale_critical_series_only(registry):
    from macrosignal.reporting.health import critical_series, health_verdict, summary_markdown

    crit = sorted(critical_series(registry))
    assert "GS10" in crit and "DGS10" not in crit
    base = {"age_days": 99, "max_age_days": 75, "synthetic": False, "last_observation": "", "last_available": ""}
    health = pd.DataFrame(
        [
            {"series_id": "DGS10", "status": "stale", **base},
            {"series_id": "PAYEMS", "status": "fresh", **base},
        ]
    )
    scores = pd.DataFrame(
        {"asof": pd.to_datetime(["2026-11-30"]), "composite": [20.0], "band": ["Moderate"], "reliable": [True]}
    )
    v = health_verdict(health, registry, scores)
    assert v["ok"] and v["warnings"] and not v["errors"]
    health.loc[1, ["series_id", "status"]] = ["GS10", "stale"]
    v = health_verdict(health, registry, scores)
    assert not v["ok"] and any("GS10" in e for e in v["errors"])
    assert "FAILED" in summary_markdown(health, v)
    health["status"] = "fresh"
    scores["reliable"] = False
    assert not health_verdict(health, registry, scores)["ok"]
    assert not health_verdict(health.assign(synthetic=True), registry, scores.assign(reliable=True))["ok"]


def test_health_gate_ignores_series_of_disabled_indicators(registry):
    from macrosignal.reporting.health import critical_series, health_verdict, required_series

    assert "USREC" in required_series(registry)  # label series is always required
    off = registry.model_copy(
        update={
            "categories": {k: v.model_copy(update={"enabled": k != "credit"}) for k, v in registry.categories.items()}
        }
    )
    assert "HQMCB10YRP" not in critical_series(off) and "CPF3M" not in required_series(off)
    health = pd.DataFrame(
        [{"series_id": "CPF3M", "status": "missing", "synthetic": False}, {"series_id": "USREC", "status": "fresh"}]
    )
    scores = pd.DataFrame(
        {"asof": pd.to_datetime(["2026-11-30"]), "reliable": [True], "composite": [10.0], "band": ["Low"]}
    )
    v = health_verdict(health, off, scores)
    assert v["ok"] and any("CPF3M" in w for w in v["warnings"])
    assert not health_verdict(health, registry, scores)["ok"]


def test_health_gate_fails_on_refresh_failure_of_used_series(registry):
    from macrosignal.reporting.health import health_verdict

    health = pd.DataFrame([{"series_id": "HQMCB10YRP", "status": "fresh", "synthetic": False}])
    scores = pd.DataFrame(
        {"asof": pd.to_datetime(["2026-11-30"]), "reliable": [True], "composite": [10.0], "band": ["Low"]}
    )
    log = {"series": [{"series_id": "HQMCB10YRP", "status": "failed", "message": "HTTP 400"}]}
    v = health_verdict(health, registry, scores, log)
    assert not v["ok"] and "HTTP 400" in v["errors"][0]
    log["series"][0]["status"] = "ok"
    assert health_verdict(health, registry, scores, log)["ok"]


def test_summary_markdown_blanks_missing_values(registry):
    from macrosignal.reporting.health import health_verdict, summary_markdown

    health = pd.DataFrame(
        [
            {
                "series_id": "HQMCB10YRP",
                "status": "stale",
                "age_days": 25.0,
                "max_age_days": 21.0,
                "synthetic": False,
                "last_observation": "2026-11-01",
                "last_available": "2026-11-05",
            },
            {"series_id": "CPF3M", "status": "missing"},
        ]
    )
    v = health_verdict(health, registry, None)
    md = summary_markdown(health, v)
    assert "nan" not in md and "25.0" not in md and "(25 days old, limit 21)" in " ".join(v["errors"])
