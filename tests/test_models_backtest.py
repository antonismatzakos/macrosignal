"""Targets, label availability, metrics and walk-forward leakage guards (synthetic data only)."""

import numpy as np
import pandas as pd
import pytest

from macrosignal.backtesting import metrics as M
from macrosignal.backtesting.walkforward import _training_rows, design_matrix, run_backtest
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
    assert set(P["period"]) <= {"selection", "test", "live"}
    assert ((P["p"] >= 0) & (P["p"] <= 1)).all()
    # every prediction's model was fitted strictly before the forecast date's block and on past rows only
    assert (P["refit"] <= P["asof"]).all()
    for h in ms.horizons:
        ch = a.metrics["horizons"][str(h)]["choices"]
        assert ch["selected_model"] in {"yield_curve_logit", ch["best_logistic"], "lightgbm"}
        assert "passed" in a.metrics["horizons"][str(h)]["acceptance"]
