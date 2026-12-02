"""Refresh pipeline: fetch -> validate -> merge (incremental) -> persist raw and processed layers.

A failing provider never destroys existing data: the previous raw file is kept and the failure is
recorded in meta/refresh_log.json, so the dashboard can show stale-data warnings.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import pandas as pd

from macrosignal.config import Registry, Settings
from macrosignal.ingestion.providers import (
    FredApiProvider,
    FredCsvProvider,
    Provider,
    ProviderError,
    SyntheticProvider,
    redact,
)
from macrosignal.logging_utils import get_logger, log
from macrosignal.storage import observations_path, read_raw, write_meta, write_raw
from macrosignal.validation.schema import coerce, empty_observations, validate_observations

logger = get_logger(__name__)

REVISION_WINDOW = pd.DateOffset(years=2)  # re-download this much history on incremental refresh


@dataclass
class SeriesResult:
    series_id: str
    status: str  # ok | failed | invalid
    rows: int
    new_rows: int
    message: str = ""


def make_provider(settings: Settings, allow_synthetic: bool = False) -> Provider | None:
    """Pick a provider from the environment (never logs or stores the key)."""
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        vintages = os.environ.get("MACROSIGNAL_VINTAGES", "0") == "1"
        return FredApiProvider(key, settings.refresh, vintages=vintages)
    if os.environ.get("MACROSIGNAL_ALLOW_CSV", "0") == "1":
        return FredCsvProvider(settings.refresh)
    if allow_synthetic:
        return SyntheticProvider()
    return None


def merge_incremental(existing: pd.DataFrame, new: pd.DataFrame, since: pd.Timestamp | None) -> pd.DataFrame:
    """Replace the re-downloaded window with fresh values; keep older history untouched."""
    if existing.empty or since is None:
        return coerce(new)
    keep = existing[existing["observation_date"] < since]
    merged = pd.concat([keep, new], ignore_index=True)
    merged = merged.drop_duplicates(["observation_date", "realtime_start"], keep="last")
    return coerce(merged.sort_values(["observation_date", "realtime_start"]).reset_index(drop=True))


def refresh(
    provider: Provider,
    registry: Registry,
    series: list[str] | None = None,
    incremental: bool = True,
) -> list[SeriesResult]:
    results: list[SeriesResult] = []
    vintage_mode = getattr(provider, "vintages", False)
    for sid in series or list(registry.active_raw_series):
        cfg = registry.raw_series[sid]
        existing = read_raw(sid)
        # switching between synthetic and real data always triggers a full download
        same_kind = existing.empty or bool(existing["is_synthetic"].iloc[0]) == (provider.name == "synthetic")
        since = None
        if incremental and same_kind and not existing.empty and not vintage_mode:
            since = existing["observation_date"].max() - REVISION_WINDOW
        try:
            new = provider.fetch(sid, cfg, since=since)
        except (ProviderError, OSError, ValueError) as exc:
            log(logger, 40, "fetch failed; keeping previous data", series=sid, error=redact(exc))
            results.append(SeriesResult(sid, "failed", len(existing), 0, redact(exc)))
            continue
        merged = merge_incremental(existing if same_kind else existing.iloc[0:0], new, since)
        rep = validate_observations(merged, sid)
        if not rep.ok:
            log(logger, 40, "validation failed; keeping previous data", series=sid, failures=rep.failures)
            results.append(SeriesResult(sid, "invalid", len(existing), 0, "; ".join(rep.failures)))
            continue
        write_raw(sid, merged)
        added = len(merged) - (len(existing) if same_kind else 0)
        log(logger, 20, "series refreshed", series=sid, rows=len(merged), provider=provider.name)
        results.append(SeriesResult(sid, "ok", len(merged), added, "; ".join(rep.warnings)))

    build_processed(registry)
    now = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
    write_meta(
        "refresh_log",
        {
            "refreshed_at": now,
            "provider": provider.name,
            "data_mode": registry.mode,
            "vintages": vintage_mode,
            "is_synthetic": provider.name == "synthetic",
            "series": [r.__dict__ for r in results],
        },
    )
    return results


def build_processed(registry: Registry) -> pd.DataFrame:
    frames = []
    report = []
    # only the current mode's series: restricted files left in data/ from an opt-in run are not published
    for sid in registry.active_raw_series:
        df = read_raw(sid)
        rep = validate_observations(df, sid)
        report.append(rep.as_dict())
        if rep.ok:
            frames.append(df)
    out = coerce(pd.concat(frames, ignore_index=True)) if frames else empty_observations()
    out.to_parquet(observations_path(), index=False)
    write_meta("validation", {"checked_at": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"), "series": report})
    return out
