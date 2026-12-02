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

from macrosignal.backtesting.walkforward import run_backtest  # noqa: E402
from macrosignal.config import Registry, Settings, load_model_settings, load_registry, load_settings  # noqa: E402
from macrosignal.features.builder import build_features, latest_history  # noqa: E402
from macrosignal.ingestion.pipeline import make_provider, refresh  # noqa: E402
from macrosignal.ingestion.providers import SyntheticProvider  # noqa: E402
from macrosignal.paths import data_dir  # noqa: E402
from macrosignal.reporting.health import series_health  # noqa: E402
from macrosignal.scoring.composite import score_panel  # noqa: E402
from macrosignal.storage import (  # noqa: E402
    load_model_artifacts,
    read_frame,
    read_meta,
    read_observations,
    save_model_artifacts,
    write_frame,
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
    passed = [h for h, v in models[0]["horizons"].items() if v["acceptance"]["passed"]]
    if not passed:
        return "recession models experimental (failed pre-registered test)"
    return f"recession models experimental (passed pre-registered test at {', '.join(passed)}m)"


def _secrets_to_env() -> None:
    try:
        for k in ("FRED_API_KEY", "MACROSIGNAL_ALLOW_CSV", "MACROSIGNAL_VINTAGES"):
            if k in st.secrets and not os.environ.get(k):
                os.environ[k] = str(st.secrets[k])
    except Exception:  # no secrets file is normal locally
        pass


def _pipeline(registry: Registry, settings: Settings, provider) -> str | None:
    """Refresh, score and backtest. Returns the backtest error, if any (monitoring still proceeds)."""
    refresh(provider, registry)
    feats = build_features(read_observations(), registry, settings)
    write_frame(feats, "features", "features")
    scores, contribs = score_panel(feats, registry, settings)
    write_frame(scores, "scores", "scores")
    write_frame(contribs, "scores", "contributions")
    try:  # model backtest is optional for the dashboard; failures must not block monitoring
        res = run_backtest(feats, scores, read_observations(), settings, load_model_settings())
        save_model_artifacts(res)
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"
    return None


def _current_models(backtest_error: str | None, scores: pd.DataFrame | None):
    """Model artefacts only if they belong to the data being shown; otherwise None and a reason."""
    if backtest_error:
        return None, f"The model backtest failed on the latest data ({backtest_error}); no model results are shown."
    models = load_model_artifacts()
    if models is None or scores is None or scores.empty:
        return models, ""
    asof = pd.to_datetime(scores["asof"])
    month_ends = asof[asof.dt.is_month_end]  # models forecast from month-ends only
    if month_ends.empty:
        return models, ""
    last_scores = month_ends.max().to_period("M")
    last_model = pd.Timestamp(models[0]["protocol"]["last_asof"]).to_period("M")
    if last_model < last_scores:
        return None, (
            f"Stored model results end {last_model} but the data runs to {last_scores}; "
            "they are hidden until the models are re-run (python -m macrosignal backtest)."
        )
    return models, ""


def _is_old(log: dict | None) -> bool:
    if not log:
        return True
    age = pd.Timestamp.now(tz=None) - pd.Timestamp(log["refreshed_at"])
    return age > pd.Timedelta(hours=REFRESH_TTL_HOURS)


@st.cache_resource(show_spinner="Loading data and computing point-in-time scores...", ttl=3600)
def load_state() -> AppState:
    _secrets_to_env()
    registry, settings = load_registry(), load_settings()
    note = ""
    log = read_meta("refresh_log")
    have_real = read_frame("scores", "scores") is not None and log is not None and not log.get("is_synthetic", True)

    backtest_error = None
    provider = make_provider(settings)
    if provider is not None and (not have_real or _is_old(log)):
        try:
            backtest_error = _pipeline(registry, settings, provider)
            have_real = True
        except Exception as exc:  # provider outage: fall back to whatever exists
            note = f"Refresh failed ({type(exc).__name__}); showing previously stored data if any."

    synthetic = not have_real
    if synthetic:
        # Never mix demo data into the real data directory.
        demo_dir = Path(tempfile.gettempdir()) / "macrosignal_demo"
        os.environ["MACROSIGNAL_DATA_DIR"] = str(demo_dir)
        if read_frame("scores", "scores") is None:
            backtest_error = _pipeline(registry, settings, SyntheticProvider())
        note = note or "No real data source configured (FRED_API_KEY not set)."

    obs = read_observations()
    scores = read_frame("scores", "scores")
    models, model_note = _current_models(backtest_error, scores)
    return AppState(
        registry=registry,
        settings=settings,
        observations=obs,
        features=read_frame("features", "features"),
        scores=scores,
        contributions=read_frame("scores", "contributions"),
        history=latest_history(obs, registry),
        health=series_health(obs, registry, settings),
        refresh_log=read_meta("refresh_log"),
        validation=read_meta("validation"),
        synthetic=synthetic,
        mode_note=note + f" Data directory: {data_dir()}",
        models=models,
        model_note=model_note,
    )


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
