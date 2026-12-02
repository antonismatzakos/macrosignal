"""Targets, label availability, metrics and walk-forward leakage guards (synthetic data only)."""

import numpy as np
import pandas as pd
import pytest

from macrosignal.backtesting import metrics as M
from macrosignal.backtesting.walkforward import (
    BacktestError,
    _training_rows,
    assign_periods,
    design_matrix,
    run_backtest,
)
from macrosignal.config import load_model_settings
from macrosignal.features.builder import build_features, month_ends
from macrosignal.ingestion.providers import SyntheticProvider
from macrosignal.models.targets import (
    announcement_dates,
    build_targets,
    label_usable,
    onset_months,
)
from macrosignal.scoring.composite import score_panel


def _rec(pattern: str, start="2000-01") -> pd.Series:
    idx = pd.period_range(start, periods=len(pattern), freq="M")
    return pd.Series([int(c) for c in pattern], index=idx)


def test_onsets_and_targets():
    rec = _rec("000011100000")  # recession starts 2000-05
    assert onset_months(rec) == [pd.Period("2000-05", "M")]
    dates = pd.date_range("2000-01-31", periods=12, freq="ME")
    tg = build_targets(dates, rec, [3]).set_index("asof")
    # t=2000-01 -> window Feb..Apr: no onset; t=2000-02 -> Mar..May: onset
    assert tg.loc["2000-01-31", "onset_3"] == 0
    assert tg.loc["2000-02-29", "onset_3"] == 1
    assert tg.loc["2000-04-30", "onset_3"] == 1
    assert bool(tg.loc["2000-05-31", "in_recession"])
    # outcome not observable when t+h runs past the last known month
    assert pd.isna(tg.loc["2000-10-31", "onset_3"])


def test_label_usable_respects_announcement_lag(settings):
    onset = pd.Period("2008-01", "M")  # NBER peak 2007-12 announced 2008-12-01
    ann = announcement_dates([onset], settings, 12)
    assert ann[onset] == pd.Timestamp("2008-12-01")
    t = pd.Timestamp("2007-09-30")
    assert not label_usable(t, 6, 1, onset, pd.Timestamp("2008-06-30"), ann, 12)
    assert label_usable(t, 6, 1, onset, pd.Timestamp("2008-12-31"), ann, 12)
    # a negative label is only trusted 12 months after the horizon has passed
    assert not label_usable(pd.Timestamp("2005-01-31"), 6, 0, None, pd.Timestamp("2006-01-31"), ann, 12)
    assert label_usable(pd.Timestamp("2005-01-31"), 6, 0, None, pd.Timestamp("2006-07-31"), ann, 12)


def test_pre1980_onset_uses_assumed_lag(settings):
    onset = pd.Period("1970-01", "M")
    ann = announcement_dates([onset], settings, 12)
    assert ann[onset] == pd.Timestamp("1970-12-31")


def test_threshold_and_event_metrics():
    y = np.array([0, 0, 1, 1, 0, 0])
    p = np.array([0.1, 0.2, 0.8, 0.7, 0.6, 0.1])
    t = M.best_f1_threshold(y, p)
    assert t == pytest.approx(0.7)
    r = M.threshold(y, p, 0.6)
    assert r["precision"] == pytest.approx(2 / 3) and r["recall"] == 1.0 and r["false_alarm_months"] == 1
    preds = pd.DataFrame({"asof": pd.date_range("2000-01-31", periods=6, freq="ME"), "p": p, "y": y})
    ev = M.events(preds, [pd.Period("2000-05", "M")], 3, 0.6)
    assert ev.iloc[0]["detected"] and ev.iloc[0]["lead_months"] == 2  # first alarm 2000-03
    fa = M.false_alarm_episodes(preds, "y", 0.6)
    assert list(fa["from"]) == ["2000-05"]
    pr = M.probabilistic(y, p, np.full(6, y.mean()))
    assert pr["brier_skill"] > 0 and 0 <= pr["roc_auc"] <= 1


@pytest.fixture(scope="module")
def synthetic_panel(registry, settings):
    end = pd.Timestamp("2012-12-31")
    prov = SyntheticProvider(end=end, start="1960-01-01")
    obs = pd.concat([prov.fetch(s, c) for s, c in registry.raw_series.items()], ignore_index=True)
    feats = build_features(obs, registry, settings, month_ends("1968-01-31", end))
    scores, _ = score_panel(feats, registry, settings)
    return obs, feats, scores


def test_training_rows_never_use_unknown_labels(synthetic_panel, settings):
    obs, feats, _ = synthetic_panel
    ms = load_model_settings().model_copy(update={"eval_start": "1990-01-31", "selection_end": "1999-12-31"})
    from macrosignal.models.targets import recession_months

    rec = recession_months(obs)
    X = design_matrix(feats, ms.features)
    data = X.join(build_targets(X.index, rec, ms.horizons).set_index("asof"))
    data["in_recession"] = data["in_recession"].fillna(False).astype(bool)
    ann = announcement_dates(onset_months(rec), settings, 12)
    T = pd.Timestamp("1995-01-31")
    tr = _training_rows(data, 12, T, ann, ms)
    assert len(tr) > 0
    assert (tr.index < T).all()
    assert not tr["in_recession"].any()
    for t, r in tr.iterrows():
        assert label_usable(t, 12, int(r["onset_12"]), r["onset_month_12"], T, ann, 12)


def test_backtest_is_reproducible_and_flags_synthetic(synthetic_panel, settings):
    obs, feats, scores = synthetic_panel
    ms = load_model_settings().model_copy(
        update={"eval_start": "1985-01-31", "selection_end": "1997-12-31", "min_training_positives": 3}
    )
    a = run_backtest(feats, scores, obs, settings, ms)
    b = run_backtest(feats, scores, obs, settings, ms)
    pd.testing.assert_frame_equal(a.predictions, b.predictions)
    assert a.metrics["protocol"]["synthetic"] is True
    P = a.predictions
    assert set(P["period"]) <= {"selection", "purged", "test", "live"}
    assert ((P["p"] >= 0) & (P["p"] <= 1)).all()
    # every prediction's model was fitted strictly before the forecast date's block and on past rows only
    assert (P["refit"] <= P["asof"]).all()
    for h in ms.horizons:
        ch = a.metrics["horizons"][str(h)]["choices"]
        assert ch["selected_model"] in {"yield_curve_logit", ch["best_logistic"], "lightgbm"}
        assert "passed" in a.metrics["horizons"][str(h)]["acceptance"]


def test_periods_purge_selection_and_confirm_test_labels(settings):
    ms = load_model_settings()
    sel_end, last = pd.Timestamp("1999-12-31"), pd.Timestamp("2026-11-30")
    onset = pd.Period("2001-04", "M")
    ann = {onset: pd.Timestamp("2001-11-26")}
    rows = [
        ("1998-12-31", 12, 0, None),  # horizon ends 1999-12: selection
        ("1999-06-30", 12, 0, None),  # horizon reaches 2000-06: purged (would leak test outcomes)
        ("2000-06-30", 12, 1, onset),  # announced onset: test
        ("2025-06-30", 12, 0, None),  # 2026-06 + 12m confirmation > 2026-11: not yet confirmed -> live
        ("2023-06-30", 12, 0, None),  # 2024-06 + 12 <= 2026-11: test
        ("2026-10-31", 12, None, None),  # outcome unknown: live
    ]
    P = pd.DataFrame(rows, columns=["asof", "horizon", "y", "onset_month"])
    P["asof"] = pd.to_datetime(P["asof"])
    out = assign_periods(P, sel_end, last, ann, ms)
    assert list(out["period"]) == ["selection", "purged", "test", "live", "test", "live"]


def test_each_onset_scored_in_one_period_only(synthetic_panel, settings):
    obs, feats, scores = synthetic_panel
    ms = load_model_settings().model_copy(
        update={"eval_start": "1985-01-31", "selection_end": "1997-12-31", "min_training_positives": 3}
    )
    res = run_backtest(feats, scores, obs, settings, ms)
    for h, H in res.metrics["horizons"].items():
        for m, r in H["models"].items():
            sel = {e["onset"] for e in r.get("selection", {}).get("events", [])}
            test = {e["onset"] for e in r.get("test", {}).get("events", [])}
            assert not sel & test, (h, m, sel & test)
            assert all(pd.Period(o, "M") <= pd.Period(ms.selection_end, "M") for o in sel)
    P = res.predictions
    sel_rows = P[P["period"] == "selection"]
    assert len(sel_rows) and all(
        (a.to_period("M") + int(h)) <= pd.Period(ms.selection_end, "M")
        for a, h in zip(sel_rows["asof"], sel_rows["horizon"], strict=True)
    )


def test_backtest_without_enough_positives_raises_clear_error(synthetic_panel, settings):
    obs, feats, scores = synthetic_panel
    ms = load_model_settings().model_copy(update={"min_training_positives": 10_000})
    with pytest.raises(BacktestError):
        run_backtest(feats, scores, obs, settings, ms)


def test_metrics_json_is_strict(synthetic_panel, settings):
    import json

    from macrosignal.storage import save_model_artifacts

    obs, feats, scores = synthetic_panel
    ms = load_model_settings().model_copy(
        update={"eval_start": "1985-01-31", "selection_end": "1997-12-31", "min_training_positives": 3}
    )
    d = save_model_artifacts(run_backtest(feats, scores, obs, settings, ms))
    text = (d / "metrics.json").read_text(encoding="utf-8")
    json.loads(text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    assert pd.read_parquet(d / "predictions.parquet")["period"].notna().all()


def test_band_validation_ignores_unconfirmed_labels(settings):
    from macrosignal.backtesting.walkforward import band_validation

    ms = load_model_settings().model_copy(update={"horizons": [12]})
    idx = pd.to_datetime(["2020-12-31", "2025-06-30"])
    data = pd.DataFrame(
        {"composite": [50.0, 50.0], "in_recession": [False, False], "onset_12": [0, 0], "onset_month_12": [None, None]},
        index=idx,
    )
    bv = {r["band"]: r for r in band_validation(data, settings, ms, {}, pd.Timestamp("2026-11-30"))}
    elevated = next(r for b, r in bv.items() if r["months"] == 2)
    # 2025-06 + 12m horizon + 12m confirmation runs past 2026-11, so only the 2020 label counts
    assert elevated["onset_months_12m"] == 0 and elevated["onset_rate_12m"] == 0.0
    data.loc["2025-06-30", "onset_12"] = 1  # a provisional positive without an announcement is not counted either
    bv2 = band_validation(data, settings, ms, {}, pd.Timestamp("2026-11-30"))
    assert next(r for r in bv2 if r["months"] == 2)["onset_months_12m"] == 0


def test_model_settings_reject_empty_grids():
    import pydantic

    base = load_model_settings().model_dump()
    for key in ("logistic_C_grid", "horizons", "features"):
        bad = {**base, key: []}
        with pytest.raises(pydantic.ValidationError):
            type(load_model_settings()).model_validate(bad)


def test_model_versions_are_pruned_and_written_atomically(synthetic_panel, settings):
    from macrosignal import storage

    obs, feats, scores = synthetic_panel
    ms = load_model_settings().model_copy(
        update={"eval_start": "1985-01-31", "selection_end": "1997-12-31", "min_training_positives": 3}
    )
    res = run_backtest(feats, scores, obs, settings, ms)
    models = storage.layer("models")
    for i in range(storage.KEEP_MODEL_VERSIONS + 3):
        (models / f"2000{i:04d}-old").mkdir(parents=True, exist_ok=True)
    storage.save_model_artifacts(res)
    dirs = sorted(p.name for p in models.iterdir() if p.is_dir())
    assert len(dirs) == storage.KEEP_MODEL_VERSIONS and res.version in dirs
    assert "20000000-old" not in dirs and f"2000{storage.KEEP_MODEL_VERSIONS + 2:04d}-old" in dirs
    assert not list(models.rglob("*.tmp"))
