"""Point-in-time feature construction for every indicator at every forecast date."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrosignal.config import IndicatorConfig, Registry, Settings
from macrosignal.features import transforms as T
from macrosignal.features.pit import PointInTimeStore

FREQ_MONTHS = {"D": 1, "W": 1, "M": 1, "Q": 3}


@dataclass(frozen=True)
class IndicatorSnapshot:
    """An indicator's monthly series and signal as known at `asof`."""

    indicator_id: str
    asof: pd.Timestamp
    series: pd.Series  # monthly constructed values (complete month index, NaN gaps)
    signal: pd.Series  # monthly signal values used for scoring
    last_available: pd.Timestamp | None  # availability date of the newest input observation
    frequency: str


def indicator_snapshot(
    iid: str, ind: IndicatorConfig, registry: Registry, store: PointInTimeStore, asof: pd.Timestamp
) -> IndicatorSnapshot:
    if ind.construction == "realised_vol":
        # needs the daily observations, so it is computed before monthly aggregation
        series = T.realised_vol_monthly(store.series(ind.inputs[0], asof))
        if not series.empty and asof < asof + pd.offsets.MonthEnd(0):
            # the current month is incomplete: a volatility from fewer days is not comparable with full months
            series = series[series.index < asof.to_period("M").to_timestamp()]
    else:
        inputs = [T.to_monthly(store.series(s, asof)) for s in ind.inputs]
        series = T.construct(ind.construction, inputs)
    signal = T.signal_series(series, ind.signal) if not series.empty else series
    avail = [store.availability(s, asof) for s in ind.inputs]
    # an indicator is only as fresh as its stalest input
    last_available = None if any(a is None for a in avail) else min(avail)  # type: ignore[type-var]
    freq = max((registry.raw_series[s].frequency for s in ind.inputs), key=lambda f: FREQ_MONTHS[f])
    return IndicatorSnapshot(iid, asof, series, signal, last_available, freq)


def _last_valid(s: pd.Series) -> tuple[pd.Timestamp | None, float]:
    s = s.dropna()
    if s.empty:
        return None, float("nan")
    return s.index[-1], float(s.iloc[-1])


def features_from_snapshot(snap: IndicatorSnapshot, ind: IndicatorConfig, settings: Settings) -> dict:
    """All features for the latest observation in a snapshot. Uses only snapshot data."""
    s, sig = snap.series, snap.signal
    obs_date, level = _last_valid(s)
    sig_date, sig_last = _last_valid(sig)
    rec: dict = {
        "asof": snap.asof,
        "indicator_id": snap.indicator_id,
        "observation_month": obs_date,
        "last_available": snap.last_available,
        "frequency": snap.frequency,
        "level": level,
        "signal": sig_last,
        "signal_month": sig_date,
    }
    if obs_date is None:
        return rec
    hist = s.loc[:obs_date]
    step = FREQ_MONTHS[snap.frequency]
    for k in (1, 3, 6, 12):
        if k >= step:
            rec[f"change_{k}m"] = float(T.change(hist, k).iloc[-1])
    rec["pct_change_12m"] = float(T.pct_change(hist, 12).iloc[-1])
    rec["ma_3m"] = float(hist.rolling(3, min_periods=3).mean().iloc[-1]) if step == 1 else float("nan")
    rec["ma_12m"] = float(hist.rolling(12, min_periods=12 // step).mean().iloc[-1])
    mom = T.change(hist, 3)
    rec["momentum_3m"] = float(mom.iloc[-1])
    rec["acceleration_3m"] = float((mom - mom.shift(3)).iloc[-1])

    sig_hist = sig.loc[:sig_date] if sig_date is not None else sig.iloc[0:0]
    n_months = (
        (sig_hist.dropna().index[-1] - sig_hist.dropna().index[0]).days / 30.44 if sig_hist.notna().sum() > 1 else 0
    )
    rec["history_months"] = float(n_months)
    rec["percentile"] = T.expanding_percentile_last(sig_hist)
    rec["zscore"] = T.expanding_zscore_last(sig_hist)
    rec["risk"] = T.risk_from_percentile(rec["percentile"], ind.direction)
    if n_months < settings.min_history_months:
        rec["risk"] = float("nan")  # insufficient history for a meaningful percentile

    if ind.threshold is not None:
        th = ind.threshold
        mask = T.breach_mask(sig_hist, th.value, th.side)
        rec["threshold_breached"] = bool(mask.iloc[-1]) if not np.isnan(sig_last) else None
        rec["breach_run_months"] = T.consecutive_true(mask) * step
        last24 = mask.loc[mask.index > sig_date - pd.DateOffset(months=24)] if sig_date is not None else mask
        rec["breach_months_24m"] = int(last24.fillna(False).astype(bool).sum()) * step
        rec["renormalising"] = bool(rec["breach_months_24m"] > 0 and not rec["threshold_breached"])
    return rec


def month_ends(start: str, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(pd.Timestamp(start), end, freq="ME")


def build_features(
    observations: pd.DataFrame,
    registry: Registry,
    settings: Settings,
    asof_dates: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    """Feature panel: one row per (asof, indicator), each computed from that date's snapshot."""
    store = PointInTimeStore(observations)
    if asof_dates is None:
        today = pd.Timestamp.now(tz=None).normalize()
        asof_dates = month_ends(settings.start_date, today)
        if len(asof_dates) == 0 or asof_dates[-1] < today:
            asof_dates = asof_dates.append(pd.DatetimeIndex([today]))
    rows = []
    for asof in asof_dates:
        for iid, ind in registry.active_indicators.items():
            snap = indicator_snapshot(iid, ind, registry, store, asof)
            rows.append({**features_from_snapshot(snap, ind, settings), "data_mode": registry.mode})
    return pd.DataFrame(rows)


def latest_history(
    observations: pd.DataFrame, registry: Registry, asof: pd.Timestamp | None = None
) -> dict[str, pd.DataFrame]:
    """Full monthly history (as known at `asof`, default now) of every indicator, for charts."""
    store = PointInTimeStore(observations)
    asof = asof or pd.Timestamp.now(tz=None)
    out = {}
    for iid, ind in registry.mode_indicators.items():
        snap = indicator_snapshot(iid, ind, registry, store, asof)
        out[iid] = pd.DataFrame({"value": snap.series, "signal": snap.signal})
    return out
