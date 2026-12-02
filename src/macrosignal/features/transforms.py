"""Pure, trailing-only transformations on monthly series.

All functions use only current and past values (no centred windows, no back-filling).
Input series are indexed by month start, on a complete monthly index with NaN for gaps.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def to_monthly(s: pd.Series) -> pd.Series:
    """Average observations within each calendar month onto a complete month-start index.

    Gaps stay NaN: nothing is forward- or back-filled.
    """
    if s.empty:
        return pd.Series(dtype=float)
    months = s.index.to_numpy().astype("datetime64[M]").astype(np.int64)
    lo = months.min()
    codes = months - lo
    vals = s.to_numpy(dtype=float)
    ok = ~np.isnan(vals)
    n = int(codes.max()) + 1
    sums = np.bincount(codes[ok], weights=vals[ok], minlength=n)
    counts = np.bincount(codes[ok], minlength=n)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
    idx = pd.DatetimeIndex((np.arange(n) + lo).astype("datetime64[M]").astype("datetime64[ns]"))
    return pd.Series(mean, index=idx)


REALISED_VOL_MIN_DAYS = 10  # trading days with a valid daily change needed for a monthly value
REALISED_VOL_MAX_GAP_DAYS = 5  # longest calendar gap still counted as one daily change (long weekends + holiday)


def realised_vol_monthly(s: pd.Series, min_days: int = REALISED_VOL_MIN_DAYS) -> pd.Series:
    """Standard deviation of daily changes within each calendar month, in basis points (input in percent).

    Changes are taken between consecutive valid observations (holidays are skipped, not filled); changes across a
    gap of more than REALISED_VOL_MAX_GAP_DAYS calendar days (missing data) are dropped. A month
    with fewer than `min_days` changes is NaN, so a partial current month is not reported until it has
    enough days. Months are indexed by month start on a complete index, like `to_monthly`.
    """
    s = s.dropna().sort_index()
    if len(s) < 2:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    gap_days = s.index.to_series().diff().dt.days.iloc[1:]
    d = 100.0 * s.diff().iloc[1:]
    d = d[(gap_days <= REALISED_VOL_MAX_GAP_DAYS).to_numpy()]  # a change across a data hole is not a daily move
    if d.empty:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    key = d.index.to_period("M")
    g = d.groupby(key)
    vol = g.std(ddof=1).where(g.count() >= min_days)
    full = pd.period_range(key.min(), key.max(), freq="M")
    vol = vol.reindex(full)
    vol.index = pd.DatetimeIndex(full.to_timestamp(how="start").to_numpy())
    return vol.astype(float)


def construct(kind: str, inputs: list[pd.Series]) -> pd.Series:
    """Build an indicator's monthly series from its (monthly) inputs."""
    if kind == "identity":
        return inputs[0]
    a, b = inputs
    if a.empty or b.empty:
        return pd.Series(dtype=float)
    idx = a.index.union(b.index)
    a, b = a.reindex(idx), b.reindex(idx)
    if kind == "spread":
        return a - b
    if kind == "real_rate":
        return a - pct_change(b, 12)
    raise ValueError(f"unknown construction {kind}")


def change(s: pd.Series, months: int) -> pd.Series:
    return s - s.shift(months)


def pct_change(s: pd.Series, months: int) -> pd.Series:
    prev = s.shift(months)
    return 100.0 * (s / prev - 1.0).where(prev != 0)


def annualised_growth(s: pd.Series, months: int) -> pd.Series:
    prev = s.shift(months)
    return 100.0 * ((s / prev) ** (12.0 / months) - 1.0).where(prev > 0)


def signal_series(s: pd.Series, signal: str) -> pd.Series:
    if signal == "level":
        return s
    if signal == "pct_change_12m":
        return pct_change(s, 12)
    if signal == "ann_growth_3m":
        return annualised_growth(s, 3)
    if signal == "change_12m":
        return change(s, 12)
    if signal == "change_6m":
        return change(s, 6)
    raise ValueError(f"unknown signal {signal}")


def expanding_percentile_last(history: pd.Series) -> float:
    """Mid-rank percentile (0-1) of the last value within all values up to and including it."""
    h = history.dropna().to_numpy()
    if h.size == 0:
        return float("nan")
    x = h[-1]
    return float(((h < x).sum() + 0.5 * (h == x).sum()) / h.size)


def expanding_zscore_last(history: pd.Series) -> float:
    h = history.dropna().to_numpy()
    if h.size < 2:
        return float("nan")
    sd = h.std(ddof=1)
    return float((h[-1] - h.mean()) / sd) if sd > 0 else 0.0


def breach_mask(s: pd.Series, value: float, side: str) -> pd.Series:
    m = s > value if side == "above" else s < value
    return m.where(s.notna())


def consecutive_true(mask: pd.Series) -> int:
    """Length of the current run of True at the end of the series (NaN breaks the run)."""
    run = 0
    for v in mask.to_numpy()[::-1]:
        if v is True or v == 1.0:
            run += 1
        else:
            break
    return run


def risk_from_percentile(p: float, direction: int) -> float:
    """Map a percentile to 0-100 risk; only worse-than-median readings count as risk.

    risk = 100 * max(0, 2q - 1), with q = p if higher is riskier else 1 - p.
    """
    if np.isnan(p):
        return float("nan")
    q = p if direction == 1 else 1.0 - p
    return float(100.0 * max(0.0, 2.0 * q - 1.0))
