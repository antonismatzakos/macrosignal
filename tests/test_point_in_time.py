"""Point-in-time joins and temporal-leakage prevention."""

import numpy as np
import pandas as pd

from macrosignal.features.builder import build_features
from macrosignal.features.pit import PointInTimeStore
from macrosignal.ingestion.providers import SyntheticProvider
from tests.conftest import make_obs


def test_snapshot_excludes_unpublished_observations():
    df = make_obs("X", ["2024-01-01", "2024-02-01"], [1.0, 2.0])  # available 2024-02-10, 2024-03-10
    store = PointInTimeStore(df)
    assert store.series("X", pd.Timestamp("2024-02-09")).empty
    assert list(store.series("X", pd.Timestamp("2024-02-10"))) == [1.0]
    assert list(store.series("X", pd.Timestamp("2024-03-31"))) == [1.0, 2.0]


def test_revisions_only_visible_after_publication():
    # first release 5.0 on 2024-02-02, revised to 5.4 on 2024-03-08
    df = make_obs(
        "X",
        ["2024-01-01", "2024-01-01"],
        [5.0, 5.4],
        available=["2024-02-02", "2024-03-08"],
        realtime_start=["2024-02-02", "2024-03-08"],
        method="vintage",
    )
    store = PointInTimeStore(df)
    assert store.series("X", pd.Timestamp("2024-02-29")).iloc[-1] == 5.0
    assert store.series("X", pd.Timestamp("2024-03-08")).iloc[-1] == 5.4
    assert store.availability("X", pd.Timestamp("2024-02-29")) == pd.Timestamp("2024-02-02")
    assert store.availability("X", pd.Timestamp("2024-03-31")) == pd.Timestamp("2024-03-08")


def test_alfred_realtime_window_supersedes_old_vintage():
    """A vintage row stops being visible after its realtime_end, even if it was published earlier."""
    df = make_obs(
        "X",
        ["2008-01-01", "2008-01-01"],
        [4.9, 5.0],
        available=["2008-02-01", "2010-01-08"],
        realtime_start=["2008-02-01", "2010-01-08"],
        method="vintage",
    )
    df.loc[0, "realtime_end"] = pd.Timestamp("2010-01-07")
    store = PointInTimeStore(df)
    assert store.series("X", pd.Timestamp("2010-01-07")).iloc[-1] == 4.9
    assert store.series("X", pd.Timestamp("2010-01-08")).iloc[-1] == 5.0
    assert store.series("X", pd.Timestamp("2008-01-31")).empty


def _synthetic_obs(registry, end="2015-12-31"):
    p = SyntheticProvider(end=pd.Timestamp(end))
    return pd.concat([p.fetch(s, c) for s, c in registry.raw_series.items()], ignore_index=True)


def test_future_data_cannot_change_past_features(registry, settings):
    """Corrupt everything published after the as-of date; features at that date must not move."""
    obs = _synthetic_obs(registry)
    asof = pd.DatetimeIndex([pd.Timestamp("2008-06-30")])
    base = build_features(obs, registry, settings, asof)

    tampered = obs.copy()
    future = tampered["available_date"] > asof[0]
    tampered.loc[future, "value"] = tampered.loc[future, "value"] * 1000 + 12345
    # also inject a 'revision' of a past observation published in the future
    extra = tampered[tampered["series_id"] == "INDPRO"].iloc[[100]].copy()
    extra["value"] = 1e9
    extra["available_date"] = pd.Timestamp("2010-01-01")
    extra["realtime_start"] = pd.Timestamp("2010-01-01")
    tampered = pd.concat([tampered, extra], ignore_index=True)

    after = build_features(tampered, registry, settings, asof)
    pd.testing.assert_frame_equal(base, after)


def test_features_are_reproducible(registry, settings):
    obs = _synthetic_obs(registry, end="2005-12-31")
    asof = pd.date_range("2004-01-31", periods=6, freq="ME")
    a = build_features(obs, registry, settings, asof)
    b = build_features(obs.sample(frac=1.0, random_state=3), registry, settings, asof)  # row order must not matter
    pd.testing.assert_frame_equal(a, b)


def test_expanding_percentile_uses_only_past(registry, settings):
    obs = _synthetic_obs(registry, end="2012-12-31")
    f = build_features(obs, registry, settings, pd.DatetimeIndex([pd.Timestamp("2000-12-31")]))
    row = f[f["indicator_id"] == "SAHM"].iloc[0]
    sahm = obs[obs["series_id"] == "SAHMREALTIME"]
    known = sahm[sahm["available_date"] <= pd.Timestamp("2000-12-31")]
    vals = known.set_index("observation_date")["value"].resample("MS").mean().dropna()
    x = vals.iloc[-1]
    expected = ((vals < x).sum() + 0.5 * (vals == x).sum()) / len(vals)
    assert np.isclose(row["percentile"], expected)
    assert row["observation_month"] == vals.index[-1]
