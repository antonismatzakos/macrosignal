"""Point-in-time store: what was known at a given date.

`snapshot(asof)` keeps only rows with available_date <= asof and, where several vintages of the
same observation were available, the most recently published one (max realtime_start among those
available). Nothing published after `asof` can enter, so features computed from a snapshot cannot
contain look-ahead information, whatever transformations are applied afterwards (as long as those
transformations only use the snapshot).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


class PointInTimeStore:
    def __init__(self, observations: pd.DataFrame):
        cols = ["series_id", "observation_date", "available_date", "realtime_start", "value"]
        df = observations[cols].dropna(subset=["observation_date", "available_date"])
        df = df.sort_values(["series_id", "available_date", "realtime_start"])
        self._by_series: dict[str, tuple[np.ndarray, pd.DataFrame]] = {}
        for sid, g in df.groupby("series_id", sort=False):
            g = g.reset_index(drop=True)
            self._by_series[str(sid)] = (g["available_date"].to_numpy(), g)

    @property
    def series_ids(self) -> list[str]:
        return list(self._by_series)

    def series(self, series_id: str, asof: pd.Timestamp) -> pd.Series:
        """Values of one series as known at `asof`, indexed by observation_date (sorted)."""
        if series_id not in self._by_series:
            return pd.Series(dtype=float)
        avail, g = self._by_series[series_id]
        n = int(np.searchsorted(avail, np.datetime64(asof, "ns"), side="right"))
        if n == 0:
            return pd.Series(dtype=float)
        known = g.iloc[:n]
        # latest published vintage per observation date (rows are sorted by availability)
        latest = known.drop_duplicates("observation_date", keep="last")
        s = pd.Series(latest["value"].to_numpy(), index=pd.DatetimeIndex(latest["observation_date"]))
        return s.sort_index()

    def availability(self, series_id: str, asof: pd.Timestamp) -> pd.Timestamp | None:
        """Availability date of the most recent observation known at `asof`."""
        if series_id not in self._by_series:
            return None
        avail, g = self._by_series[series_id]
        n = int(np.searchsorted(avail, np.datetime64(asof, "ns"), side="right"))
        if n == 0:
            return None
        known = g.iloc[:n]
        last_obs = known["observation_date"].max()
        return pd.Timestamp(known.loc[known["observation_date"] == last_obs, "available_date"].min())
