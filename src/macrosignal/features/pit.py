"""Point-in-time store: what was known at a given date.

A snapshot at `asof` keeps only rows with available_date <= asof and, where several vintages of the
same observation were available, the most recently published one. Nothing published after `asof` can enter, so features computed from a snapshot cannot
contain look-ahead information, whatever transformations are applied afterwards (as long as those
transformations only use the snapshot).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


class PointInTimeStore:
    """Vectorised point-in-time lookups.

    A row is visible at `asof` if it had been published (available_date <= asof) and had not yet
    been superseded (realtime_end >= asof). Among visible rows for the same observation date the
    most recently published one wins, which also covers non-vintage data where realtime_end is open.
    """

    def __init__(self, observations: pd.DataFrame):
        cols = ["series_id", "observation_date", "available_date", "realtime_start", "realtime_end", "value"]
        df = observations[cols].dropna(subset=["observation_date", "available_date"])
        df = df.sort_values(["series_id", "available_date", "realtime_start", "observation_date"], kind="stable")
        self._by_series: dict[str, dict[str, np.ndarray]] = {}
        for sid, g in df.groupby("series_id", sort=False):
            end = g["realtime_end"].fillna(pd.Timestamp("2262-01-01"))
            self._by_series[str(sid)] = {
                "avail": g["available_date"].to_numpy("datetime64[ns]"),
                "end": end.to_numpy("datetime64[ns]"),
                "obs": g["observation_date"].to_numpy("datetime64[ns]"),
                "value": g["value"].to_numpy(dtype=float),
            }

    @property
    def series_ids(self) -> list[str]:
        return list(self._by_series)

    def _visible(self, series_id: str, asof: pd.Timestamp) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        a = self._by_series.get(series_id)
        if a is None:
            return None
        t = np.datetime64(pd.Timestamp(asof), "ns")
        n = int(np.searchsorted(a["avail"], t, side="right"))
        if n == 0:
            return None
        keep = np.nonzero(a["end"][:n] >= t)[0]
        if keep.size == 0:
            return None
        obs = a["obs"][keep]
        # last occurrence per observation date = most recently published visible vintage
        rev = obs[::-1]
        _, first_in_rev = np.unique(rev, return_index=True)
        idx = keep[::-1][first_in_rev]  # np.unique sorts by observation date
        return a["obs"][idx], a["value"][idx], a["avail"][idx]

    def series(self, series_id: str, asof: pd.Timestamp) -> pd.Series:
        """Values of one series as known at `asof`, indexed by observation_date (sorted)."""
        v = self._visible(series_id, asof)
        if v is None:
            return pd.Series(dtype=float)
        obs, val, _ = v
        return pd.Series(val, index=pd.DatetimeIndex(obs))

    def availability(self, series_id: str, asof: pd.Timestamp) -> pd.Timestamp | None:
        """Availability date of the vintage of the newest observation visible at `asof`."""
        v = self._visible(series_id, asof)
        if v is None:
            return None
        return pd.Timestamp(v[2][-1])
