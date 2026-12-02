"""Data providers. Each returns observations in the canonical schema (see validation.schema).

* FredApiProvider  - official FRED/ALFRED API (needs a free key). Production default.
                     With `vintages=True` it downloads the full real-time panel, so each value
                     carries the date it was actually first published (ALFRED realtime_start).
* FredCsvProvider  - keyless fredgraph.csv download of the latest vintage. Development fallback,
                     opt-in only (FRED terms discourage bulk extraction outside the API).
* SyntheticProvider - deterministic fake data for tests and offline demo. Always flagged.
"""

from __future__ import annotations

import io
import os
import re
import time
import zlib
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import requests

from macrosignal.config import RawSeriesConfig, RefreshSettings
from macrosignal.ingestion.availability import lag_rule_available_date
from macrosignal.logging_utils import get_logger, log
from macrosignal.validation.schema import coerce

logger = get_logger(__name__)

FRED_API_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FAR_FUTURE = pd.Timestamp("2262-01-01")  # pandas ns limit stands in for FRED's 9999-12-31


class ProviderError(RuntimeError):
    pass


class ClientError(ProviderError):
    """4xx responses other than 429: not retried (bad key, unknown series)."""


# api_key, a separator (=, %3D, %253D, or a JSON/dict-style colon with optional quotes and escapes), then the
# value up to the next delimiter. Values must be 8+ characters and may not contain "*", so redaction is idempotent.
_SECRET_PARAM = re.compile(
    r"""(api_key(?:=|%(?:25)?3D|\\?["']?\s*[:=]\s*\\?["']?))[^&\s'"\\,}*]{8,}""",
    re.IGNORECASE,
)
_SECRETS: set[str] = set()


def register_secret(value: str | None) -> None:
    """Remember a credential so `redact` masks it wherever it appears, however it is encoded around it."""
    if value and len(value.strip()) >= 8:
        _SECRETS.add(value.strip())


def redact(text: object) -> str:
    """Remove API keys from text that may contain request URLs (exception messages, logs, stored metadata).

    Masks the value of any api_key parameter, plus every registered or configured key wherever it appears.
    """
    if text is None or (isinstance(text, float) and text != text):
        return ""
    out = _SECRET_PARAM.sub(r"\1***", str(text))
    for key in _SECRETS | {os.environ.get("FRED_API_KEY", "").strip()}:
        if len(key) >= 8:
            out = out.replace(key, "***")
    return out


def redact_obj(obj: Any) -> Any:
    """Apply `redact` to every string inside a JSON-like structure."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, dict):
        return {(redact(k) if isinstance(k, str) else k): redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [redact_obj(v) for v in obj]
    return obj


def with_retries(fn: Callable[[], requests.Response], settings: RefreshSettings, what: str) -> requests.Response:
    """Call `fn` with exponential backoff on network errors and 429/5xx responses."""
    last: Exception | None = None
    for attempt in range(1, settings.max_retries + 1):
        try:
            resp = fn()
            if resp.status_code == 429 or resp.status_code >= 500:
                raise ProviderError(f"HTTP {resp.status_code}")
            if resp.status_code >= 400:
                raise ClientError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            return resp
        except (requests.RequestException, ProviderError) as exc:
            last = exc
            log(logger, 30, "request failed", what=what, attempt=attempt, error=redact(exc))
            if isinstance(exc, ClientError) or attempt == settings.max_retries:
                break
            time.sleep(settings.backoff_seconds * 2 ** (attempt - 1))
    raise ProviderError(redact(f"{what}: {last}")) from None


def _frame(
    series_id: str,
    cfg: RawSeriesConfig,
    obs: pd.Series,
    values: pd.Series,
    available: pd.Series,
    rt_start: pd.Series,
    rt_end: pd.Series,
    provider: str,
    method: pd.Series | str,
    retrieved_at: pd.Timestamp,
    synthetic: bool = False,
) -> pd.DataFrame:
    n = len(obs)
    df = pd.DataFrame(
        {
            "series_id": [series_id] * n,
            "observation_date": pd.to_datetime(obs).to_numpy(),
            "value": pd.to_numeric(values, errors="coerce").to_numpy(),
            "available_date": pd.to_datetime(available).to_numpy(),
            "realtime_start": pd.to_datetime(rt_start).to_numpy(),
            "realtime_end": pd.to_datetime(rt_end).to_numpy(),
            "retrieved_at": [retrieved_at] * n,
            "source": [cfg.source] * n,
            "provider": [provider] * n,
            "unit": [cfg.unit] * n,
            "frequency": [cfg.frequency] * n,
            "availability_method": method if isinstance(method, pd.Series) else [method] * n,
            "is_synthetic": [synthetic] * n,
        }
    )
    return coerce(df)


class Provider(ABC):
    name: str

    @abstractmethod
    def fetch(self, series_id: str, cfg: RawSeriesConfig, since: pd.Timestamp | None = None) -> pd.DataFrame:
        """Return observations with observation_date >= since (all if None)."""


class FredApiProvider(Provider):
    name = "fred_api"

    def __init__(
        self, api_key: str, settings: RefreshSettings, vintages: bool = False, session: requests.Session | None = None
    ):
        if not api_key:
            raise ValueError("FRED API key required")
        self._key = api_key
        register_secret(api_key)
        self.settings = settings
        self.vintages = vintages
        self.session = session or requests.Session()

    def _get(self, params: dict) -> dict:
        p = {"api_key": self._key, "file_type": "json", **params}
        resp = with_retries(
            lambda: self.session.get(FRED_API_URL, params=p, timeout=self.settings.timeout_seconds),
            self.settings,
            f"fred_api:{params.get('series_id')}",
        )
        return resp.json()

    def fetch(self, series_id: str, cfg: RawSeriesConfig, since: pd.Timestamp | None = None) -> pd.DataFrame:
        retrieved = pd.Timestamp.now(tz=None).floor("s")
        params: dict = {"series_id": series_id, "limit": 100000, "offset": 0}
        if since is not None:
            params["observation_start"] = since.strftime("%Y-%m-%d")
        use_vintages = self.vintages and cfg.vintages
        if use_vintages:
            params.update(realtime_start="1776-07-04", realtime_end="9999-12-31")
        rows: list[dict] = []
        while True:
            payload = self._get(params)
            batch = payload.get("observations", [])
            rows.extend(batch)
            if len(batch) < params["limit"]:
                break
            params["offset"] += params["limit"]
        if not rows:
            raise ProviderError(f"fred_api:{series_id}: no observations returned")
        raw = pd.DataFrame(rows)
        obs = pd.to_datetime(raw["date"])
        values = raw["value"].replace(".", np.nan)
        rt_start = pd.to_datetime(raw["realtime_start"])
        rt_end = pd.to_datetime(raw["realtime_end"].replace("9999-12-31", FAR_FUTURE.strftime("%Y-%m-%d")))
        lag_rule = lag_rule_available_date(obs, cfg)
        if use_vintages:
            # Observations published before ALFRED's vintage history began all show the first
            # vintage date as realtime_start. For those first-vintage rows, fall back to the lag
            # rule if it is later than the period's plausible release (flagged, never earlier
            # than the observation's own lag-rule date).
            first_vintage = rt_start.min()
            pre = (rt_start == first_vintage) & (lag_rule < first_vintage)
            available = rt_start.where(~pre, lag_rule)
            method = pd.Series(np.where(pre, "lag_rule_previntage", "vintage"))
        else:
            rt_start = pd.Series([retrieved.normalize()] * len(obs))
            rt_end = pd.Series([FAR_FUTURE] * len(obs))
            available = lag_rule
            method = "lag_rule"
        return _frame(series_id, cfg, obs, values, available, rt_start, rt_end, self.name, method, retrieved)


class FredCsvProvider(Provider):
    name = "fred_csv"

    def __init__(self, settings: RefreshSettings, session: requests.Session | None = None):
        self.settings = settings
        self.session = session or requests.Session()

    def fetch(self, series_id: str, cfg: RawSeriesConfig, since: pd.Timestamp | None = None) -> pd.DataFrame:
        retrieved = pd.Timestamp.now(tz=None).floor("s")
        params = {"id": series_id}
        if since is not None:
            params["cosd"] = since.strftime("%Y-%m-%d")
        resp = with_retries(
            lambda: self.session.get(FRED_CSV_URL, params=params, timeout=self.settings.timeout_seconds),
            self.settings,
            f"fred_csv:{series_id}",
        )
        text = resp.text
        if not text.lstrip().lower().startswith("observation_date") and not text.lstrip().upper().startswith("DATE"):
            raise ProviderError(f"fred_csv:{series_id}: unexpected response (not CSV)")
        raw = pd.read_csv(io.StringIO(text), na_values=["."])
        raw.columns = ["date", "value"]
        obs = pd.to_datetime(raw["date"])
        if since is not None:
            keep = obs >= since
            raw, obs = raw[keep.to_numpy()], obs[keep]
        n = len(raw)
        return _frame(
            series_id,
            cfg,
            obs.reset_index(drop=True),
            raw["value"].reset_index(drop=True),
            lag_rule_available_date(obs, cfg).reset_index(drop=True),
            pd.Series([retrieved.normalize()] * n),
            pd.Series([FAR_FUTURE] * n),
            self.name,
            "lag_rule",
            retrieved,
        )


# --------------------------------------------------------------------------------------------
# Synthetic data. Shapes are loosely inspired by business-cycle behaviour but the numbers are
# FAKE and must never be shown without the synthetic-data banner.
# --------------------------------------------------------------------------------------------

_SYNTH_PARAMS: dict[str, tuple[float, float, float]] = {
    # series: (mean level, noise sd, sensitivity to the synthetic "stress" cycle)
    "GS10": (5.5, 0.15, -0.5),
    "TB3MS": (4.5, 0.15, -1.2),
    "FEDFUNDS": (4.8, 0.15, -1.0),
    "BAA": (7.5, 0.15, 0.8),
    "NFCI": (0.0, 0.08, 0.9),
    "STLFSI4": (0.0, 0.15, 1.2),
    "DRTSCILM": (5.0, 4.0, 25.0),
    "SAHMREALTIME": (0.1, 0.03, 0.9),
    "VIXCLS": (19.0, 2.0, 12.0),
    "HQMCB10YRP": (6.5, 0.15, 0.5),
    "CPF3M": (4.7, 0.15, -0.8),
    "DGS10": (5.5, 0.15, -0.5),
    "USREC": (0.0, 0.0, 0.0),
}
_SYNTH_DAILY_NOISE: dict[str, float] = {"DGS10": 0.04}  # daily noise sd (percent) for realised-vol inputs

_SYNTH_GROWTH: dict[str, tuple[float, float, float]] = {
    # index-like series: (start level, monthly drift, stress drag)
    "CPILFESL": (30.0, 0.0030, -0.001),
    "ICSA": (350000.0, 0.0, 0.06),
    "PAYEMS": (55000.0, 0.0014, -0.006),
    "INDPRO": (25.0, 0.0022, -0.012),
    "PERMIT": (1300.0, 0.0, -0.03),
}


class SyntheticProvider(Provider):
    """Deterministic fake data with a few built-in 'stress episodes' (labelled synthetic)."""

    name = "synthetic"

    def __init__(self, seed: int = 7, end: pd.Timestamp | None = None, start: str = "1955-01-01"):
        self.seed = seed
        self.end = (end or pd.Timestamp.now(tz=None)).normalize()
        self.start = pd.Timestamp(start)
        months = pd.date_range(self.start, self.end, freq="MS")
        rng = np.random.default_rng(seed)
        # stress cycle: random recession-like episodes roughly every 6-10 years
        stress = np.zeros(len(months))
        rec = np.zeros(len(months), dtype=int)
        i = 60
        while i < len(months) - 24:
            onset = i + int(rng.integers(50, 110))
            if onset >= len(months) - 12:
                break
            dur = int(rng.integers(6, 18))
            for k in range(-18, dur + 6):
                j = onset + k
                if 0 <= j < len(months):
                    stress[j] = max(stress[j], np.exp(-(((k - 2) / 9.0) ** 2)))
            rec[onset : onset + dur] = 1
            i = onset + dur
        self._months = months
        self._stress = stress
        self._rec = rec

    def _monthly(self, series_id: str) -> pd.Series:
        rng = np.random.default_rng(zlib.crc32(series_id.encode()) + self.seed)
        n = len(self._months)
        if series_id == "USREC":
            return pd.Series(self._rec.astype(float), index=self._months)
        if series_id in _SYNTH_PARAMS:
            mean, sd, sens = _SYNTH_PARAMS[series_id]
            # lead the cycle for financial series: shift stress 6 months earlier
            lead = np.roll(self._stress, -6) if series_id in ("GS10", "TB3MS", "FEDFUNDS") else self._stress
            noise = np.cumsum(rng.normal(0, sd, n)) * 0.2 + rng.normal(0, sd, n)
            return pd.Series(mean + sens * lead + noise, index=self._months)
        start, drift, drag = _SYNTH_GROWTH[series_id]
        steps = drift + drag * self._stress + rng.normal(0, 0.004, n)
        return pd.Series(start * np.exp(np.cumsum(steps)), index=self._months)

    def fetch(self, series_id: str, cfg: RawSeriesConfig, since: pd.Timestamp | None = None) -> pd.DataFrame:
        m = self._monthly(series_id)
        if cfg.frequency == "Q":
            m = m[m.index.month.isin([1, 4, 7, 10])]
        elif cfg.frequency in ("W", "D"):
            freq = "W-FRI" if cfg.frequency == "W" else "B"
            idx = pd.date_range(m.index[0], self.end, freq=freq)
            if series_id in _SYNTH_DAILY_NOISE:
                # interpolate between month starts so month-to-month level steps are not one big daily change
                m = m.reindex(m.index.union(idx)).interpolate(method="time").reindex(idx)
            else:
                m = m.reindex(idx, method="ffill")
            if series_id in _SYNTH_DAILY_NOISE:
                # day-to-day moves (larger in stress) so realised-volatility indicators have something to measure
                rng = np.random.default_rng(zlib.crc32(series_id.encode()) + self.seed + 1)
                stress = pd.Series(self._stress, index=self._months).reindex(idx, method="ffill").to_numpy()
                m = m + rng.normal(0.0, 1.0, len(m)) * _SYNTH_DAILY_NOISE[series_id] * (1.0 + 2.0 * stress)
        if since is not None:
            m = m[m.index >= since]
        obs = pd.Series(m.index)
        available = lag_rule_available_date(obs, cfg)
        keep = (available <= self.end).to_numpy()
        obs, vals, available = obs[keep], pd.Series(m.to_numpy()[keep]), available[keep]
        n = len(obs)
        return _frame(
            series_id,
            cfg,
            obs.reset_index(drop=True),
            vals.reset_index(drop=True),
            available.reset_index(drop=True),
            pd.Series([self.end] * n),
            pd.Series([FAR_FUTURE] * n),
            self.name,
            "synthetic",
            self.end,
            synthetic=True,
        )
