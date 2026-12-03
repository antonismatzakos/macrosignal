"""Data loading for the dashboard: real data if available, otherwise clearly labelled synthetic demo."""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import streamlit as st

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from macrosignal.backtesting.walkforward import PROTOCOL_REVISION, run_backtest  # noqa: E402
from macrosignal.config import Registry, Settings, load_model_settings, load_registry, load_settings  # noqa: E402
from macrosignal.features.builder import build_features, latest_history  # noqa: E402
from macrosignal.ingestion.pipeline import make_provider, refresh  # noqa: E402
from macrosignal.ingestion.providers import SyntheticProvider  # noqa: E402
from macrosignal.paths import data_dir  # noqa: E402
from macrosignal.reporting.health import series_health  # noqa: E402
from macrosignal.scoring.composite import score_panel  # noqa: E402
from macrosignal.storage import (  # noqa: E402
    frame_mode,
    load_model_artifacts,
    read_frame,
    read_meta,
    read_observations,
    save_model_artifacts,
    stored_modes,
    write_frame,
    write_meta,
)

REFRESH_TTL_HOURS = 12


@dataclass
class AppState:
    registry: Registry
    settings: Settings
    observations: pd.DataFrame
    features: pd.DataFrame
    scores: pd.DataFrame
    contributions: pd.DataFrame
    history: dict[str, pd.DataFrame]
    health: pd.DataFrame
    refresh_log: dict | None
    validation: dict | None
    synthetic: bool
    mode_note: str
    models: tuple[dict, pd.DataFrame, pd.DataFrame] | None = None
    model_note: str = ""


def selection_years(proto: dict) -> tuple[str, str]:
    """('1985-1999', '2000') from the run's own protocol, not hard-coded."""
    return f"{proto['eval_start'][:4]}-{proto['selection_end'][:4]}", str(int(proto["selection_end"][:4]) + 1)


def models_verdict(models: tuple[dict, pd.DataFrame, pd.DataFrame] | None) -> str:
    if models is None:
        return "recession models: no current backtest"
    if models[0]["protocol"].get("synthetic"):
        return "recession models: synthetic demo data, results meaningless"
    passed = [h for h, v in models[0]["horizons"].items() if v["acceptance"]["passed"]]
    if not passed:
        return "recession models experimental (failed pre-registered test)"
    return f"recession models experimental (passed pre-registered test at {', '.join(passed)}m)"


def _secrets_to_env() -> None:
    try:
        for k in (
            "FRED_API_KEY",
            "MACROSIGNAL_ALLOW_CSV",
            "MACROSIGNAL_VINTAGES",
            "MACROSIGNAL_RESTRICTED_SOURCES",
            "MACROSIGNAL_PUBLIC",
        ):
            if k in st.secrets and not os.environ.get(k):
                v = st.secrets[k]
                os.environ[k] = ("1" if v else "0") if isinstance(v, bool) else str(v)  # TOML true -> "1"
    except Exception:  # no secrets file is normal locally
        pass


def _pipeline(registry: Registry, settings: Settings, provider) -> None:
    """Refresh and score; re-run the model backtest only when the stored one is missing or out of date.

    In practice that means once per new month of data (or after a failure/code change), not on every refresh.
    """
    refresh(provider, registry)
    feats = build_features(read_observations(), registry, settings)
    write_frame(feats, "features", "features")
    scores, contribs = score_panel(feats, registry, settings)
    write_frame(scores, "scores", "scores")
    write_frame(contribs, "scores", "contributions")
    if _check_models(scores)[0] is not None:
        return
    try:  # model backtest is optional for the dashboard; failures must not block monitoring
        res = run_backtest(feats, scores, read_observations(), settings, load_model_settings())
        save_model_artifacts(res)
        write_meta("backtest_status", {"at": _now(), "error": None})
    except Exception as exc:  # noqa: BLE001
        write_meta("backtest_status", {"at": _now(), "error": f"{type(exc).__name__}: {exc}"})


def _now() -> str:
    return pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")


def _ts_or_none(x) -> pd.Timestamp | None:
    """Parse a stored timestamp; None if it is missing or unreadable (treated as unknown/old)."""
    if not x:
        return None
    try:
        return _ts(x)
    except (ValueError, TypeError):
        return None


def fmt_utc(x, empty: str = "unknown") -> str:
    """Display a stored run timestamp consistently on every page."""
    if not x:
        return empty
    try:
        return _ts(x).strftime("%d %b %Y %H:%M UTC")
    except (ValueError, TypeError):
        return str(x)


def _ts(x) -> pd.Timestamp:
    """Parse a stored run timestamp as UTC (older files wrote naive UTC-container times)."""
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _check_models(scores: pd.DataFrame | None):
    """(artefacts, "") if the stored model run matches the data being shown, else (None, reason)."""
    try:
        models = load_model_artifacts()
        if models is None:
            return None, ""
        proto = models[0]["protocol"]
        if proto.get("revision") != PROTOCOL_REVISION:
            return None, "Stored model results were made by an older version of the evaluation code and are hidden."
        if proto.get("data_mode", "restricted") != load_model_settings().data_mode:
            return None, "Stored model results were made in the other data mode (restricted vs open) and are hidden."
        last_model = pd.Timestamp(proto["last_asof"]).to_period("M")
    except Exception as exc:  # noqa: BLE001 - a corrupt artefact must never take down monitoring
        return None, f"Stored model results could not be read ({type(exc).__name__}) and are hidden."
    if scores is not None and not scores.empty:
        asof = pd.to_datetime(scores["asof"])
        month_ends = asof[asof.dt.is_month_end]  # models forecast from month-ends only
        if not month_ends.empty and last_model < month_ends.max().to_period("M"):
            return None, (
                f"Stored model results end {last_model} but the data runs to {month_ends.max().to_period('M')}; "
                "they are hidden until the models are re-run (python -m macrosignal backtest)."
            )
    return models, ""


def _current_models(scores: pd.DataFrame | None, refresh_log: dict | None):
    """Model artefacts to show, and a note explaining why they are hidden or how current they are."""
    status = read_meta("backtest_status") or {}
    models, reason = _check_models(scores)
    trained = _ts_or_none(models[0]["protocol"].get("trained_at")) if models is not None else None
    failed_at = _ts_or_none(status.get("at"))
    if status.get("error") and (models is None or trained is None or failed_at is None or failed_at > trained):
        return None, f"The latest model backtest failed ({status['error']}); no model results are shown."
    if models is None:
        return None, reason
    refreshed = _ts_or_none((refresh_log or {}).get("refreshed_at"))
    if refreshed is not None and trained is not None and refreshed > trained:
        return models, (
            f"Models were trained on {trained:%Y-%m-%d}; the data has been refreshed since. The app re-runs the "
            "backtest when a new month of data arrives, so revisions within the month are not yet reflected."
        )
    return models, ""


def _is_old(log: dict | None) -> bool:
    if not log:
        return True
    refreshed = _ts_or_none(log.get("refreshed_at"))
    if refreshed is None:
        return True
    age = pd.Timestamp.now(tz="UTC") - refreshed
    return age > pd.Timedelta(hours=REFRESH_TTL_HOURS)


@st.cache_resource(show_spinner="Loading data and computing point-in-time scores...", ttl=3600)
def load_state() -> AppState:
    _secrets_to_env()
    registry, settings = load_registry(), load_settings()
    note = ""
    log = read_meta("refresh_log")
    mismatch = ""
    stored = read_frame("scores", "scores")
    have_real = stored is not None and log is not None and not log.get("is_synthetic", True)
    provider = make_provider(settings)
    other = {
        k: v for k, v in stored_modes(log, read_frame("features", "features"), stored).items() if v != registry.mode
    }
    if have_real and other:
        # anything built in the other mode (e.g. with restricted sources) must be rebuilt, never shown
        have_real = False
        mismatch = f"Stored {', '.join(other)} were built in another data mode and are hidden in {registry.mode} mode."

    if provider is not None and (not have_real or _is_old(log)):
        try:
            _pipeline(registry, settings, provider)
            have_real = True
            if mismatch:
                note = f"{mismatch} It was rebuilt in {registry.mode} mode."
        except Exception as exc:  # provider outage: fall back to whatever exists
            note = f"Refresh failed ({type(exc).__name__}). " + (
                "Showing previously stored data."
                if have_real
                else " ".join(x for x in (mismatch, "No real data is stored yet, so demo data is shown.") if x)
            )

    synthetic = not have_real
    real_dir = os.environ.get("MACROSIGNAL_DATA_DIR")
    try:
        if synthetic:
            # Never mix demo data into the real data directory.
            demo_dir = Path(tempfile.gettempdir()) / "macrosignal_demo"
            os.environ["MACROSIGNAL_DATA_DIR"] = str(demo_dir)
            demo_scores = read_frame("scores", "scores")
            demo_failed = bool(
                (read_meta("backtest_status") or {}).get("error")
            )  # don't retry a failing demo on every load
            demo_mode_ok = demo_scores is not None and frame_mode(demo_scores) == registry.mode
            if demo_scores is None or not demo_mode_ok or (_check_models(demo_scores)[0] is None and not demo_failed):
                _pipeline(registry, settings, SyntheticProvider())
            note = note or " ".join(
                x for x in (mismatch, "No real data source configured (FRED_API_KEY not set).") if x
            )

        obs = read_observations()
        scores = read_frame("scores", "scores")
        refresh_log = read_meta("refresh_log")
        models, model_note = _current_models(scores, refresh_log)
        return AppState(
            registry=registry,
            settings=settings,
            observations=obs,
            features=read_frame("features", "features"),
            scores=scores,
            contributions=read_frame("scores", "contributions"),
            history=latest_history(obs, registry),
            health=series_health(obs, registry, settings),
            refresh_log=refresh_log,
            validation=read_meta("validation"),
            synthetic=synthetic,
            mode_note=note + f" Data directory: {data_dir()}",
            models=models,
            model_note=model_note,
        )
    finally:
        if synthetic:  # the demo directory is for this load only; never leave the process pointing at it
            if real_dir is None:
                os.environ.pop("MACROSIGNAL_DATA_DIR", None)
            else:
                os.environ["MACROSIGNAL_DATA_DIR"] = real_dir


def recession_periods(state: AppState) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    obs = state.observations
    rec = (
        obs[obs["series_id"] == "USREC"]
        .sort_values("observation_date")
        .drop_duplicates("observation_date", keep="last")
    )
    periods, start = [], None
    for d, v in zip(rec["observation_date"], rec["value"], strict=False):
        if v == 1 and start is None:
            start = d
        elif v != 1 and start is not None:
            periods.append((start, d))
            start = None
    if start is not None:
        periods.append((start, rec["observation_date"].iloc[-1] + pd.offsets.MonthEnd(0)))
    return periods
