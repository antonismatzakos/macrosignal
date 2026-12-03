"""Typed configuration: indicator registry and global settings, validated with Pydantic."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from macrosignal.paths import CONFIG_DIR

Frequency = Literal["D", "W", "M", "Q"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RawSeriesConfig(_Strict):
    provider: Literal["fred"] = "fred"
    frequency: Frequency
    unit: str
    source: str
    licence: str
    lag_days: int = Field(ge=0)
    lag_reference: Literal["period_start", "period_end"] = "period_end"
    revised_history: bool = False
    vintages: bool = True  # request ALFRED vintages in vintage mode (False for unrevised market data)
    label: bool = False
    # Copyrighted series without display permission: used only when restricted sources are switched on.
    restricted: bool = False


RESTRICTED_ENV = "MACROSIGNAL_RESTRICTED_SOURCES"
PUBLIC_ENV = "MACROSIGNAL_PUBLIC"


_FALSE_WORDS = {"", "0", "false", "no", "off"}


def public_deployment() -> bool:
    """MACROSIGNAL_PUBLIC marks a public deployment: restricted sources can then never be switched on.

    Fails closed: any value except unset, empty, 0, false, no or off (any case) counts as public, so a
    "true" or "yes" typed into a host's secrets still protects the deployment.
    """
    return os.environ.get(PUBLIC_ENV, "").strip().lower() not in _FALSE_WORDS


def restricted_enabled() -> bool:
    """Restricted (copyrighted) sources are opt-in: off unless MACROSIGNAL_RESTRICTED_SOURCES=1.

    A public deployment (MACROSIGNAL_PUBLIC=1) ignores the opt-in, so a stray secret cannot publish them.
    """
    if public_deployment():
        return False
    return os.environ.get(RESTRICTED_ENV, "0").strip() == "1"


class CategoryConfig(_Strict):
    name: str
    weight: float = Field(gt=0)
    enabled: bool = True
    disabled_reason: str | None = None


class ThresholdConfig(_Strict):
    value: float
    side: Literal["above", "below"]
    basis: Literal["source_supported", "experimental"]
    label: str
    reference: str | None = None

    def breached(self, x: float) -> bool:
        return x > self.value if self.side == "above" else x < self.value


Signal = Literal["level", "pct_change_12m", "ann_growth_3m", "change_12m", "change_6m"]


class IndicatorConfig(_Strict):
    name: str
    category: str
    inputs: list[str] = Field(min_length=1)
    construction: Literal["identity", "spread", "real_rate", "realised_vol"] = "identity"
    unit: str
    signal: Signal = "level"
    direction: Literal[-1, 1]
    weight: float = Field(default=1.0, gt=0)
    critical: bool = False
    threshold: ThresholdConfig | None = None
    interpretation: str
    # open: public-data mode only; restricted: restricted mode only; both: always.
    variant: Literal["both", "open", "restricted"] = "both"

    @model_validator(mode="after")
    def _check_inputs(self) -> IndicatorConfig:
        expected = {"identity": 1, "spread": 2, "real_rate": 2, "realised_vol": 1}[self.construction]
        if len(self.inputs) != expected:
            raise ValueError(f"construction '{self.construction}' needs {expected} input(s)")
        return self


class SystemicStressConfig(_Strict):
    indicators: list[str]  # open (default) mode
    restricted_indicators: list[str]  # used instead when restricted sources are on


class Registry(_Strict):
    raw_series: dict[str, RawSeriesConfig]
    categories: dict[str, CategoryConfig]
    indicators: dict[str, IndicatorConfig]
    systemic_stress: SystemicStressConfig
    include_restricted: bool = False  # set by load_registry from MACROSIGNAL_RESTRICTED_SOURCES, not from YAML

    @model_validator(mode="after")
    def _cross_check(self) -> Registry:
        for iid, ind in self.indicators.items():
            if ind.category not in self.categories:
                raise ValueError(f"{iid}: unknown category {ind.category}")
            for s in ind.inputs:
                if s not in self.raw_series:
                    raise ValueError(f"{iid}: input {s} not in raw_series")
            uses_restricted = any(self.raw_series[s].restricted for s in ind.inputs)
            if uses_restricted and ind.variant != "restricted":
                raise ValueError(f"{iid}: uses a restricted series, so its variant must be 'restricted'")
        for sid, cfg in self.raw_series.items():
            if cfg.label and cfg.restricted:
                raise ValueError(f"{sid}: the label series cannot be restricted")
        for key, ids, allowed in (
            ("indicators", self.systemic_stress.indicators, {"both", "open"}),
            ("restricted_indicators", self.systemic_stress.restricted_indicators, {"both", "restricted"}),
        ):
            for iid in ids:
                if iid not in self.indicators:
                    raise ValueError(f"systemic_stress.{key}: unknown indicator {iid}")
                if self.indicators[iid].variant not in allowed:
                    raise ValueError(f"systemic_stress.{key}: {iid} is not available in that mode")
        return self

    @property
    def mode(self) -> str:
        return "restricted" if self.include_restricted else "open"

    @property
    def enabled_categories(self) -> dict[str, CategoryConfig]:
        return {k: v for k, v in self.categories.items() if v.enabled}

    @property
    def mode_indicators(self) -> dict[str, IndicatorConfig]:
        """Indicators available in the current data mode (any category)."""
        excluded = "open" if self.include_restricted else "restricted"
        return {k: v for k, v in self.indicators.items() if v.variant != excluded}

    @property
    def active_indicators(self) -> dict[str, IndicatorConfig]:
        enabled = self.enabled_categories
        return {k: v for k, v in self.mode_indicators.items() if v.category in enabled}

    @property
    def active_raw_series(self) -> dict[str, RawSeriesConfig]:
        """Series to download and use: inputs of the mode's indicators plus the label series."""
        used = {s for ind in self.mode_indicators.values() for s in ind.inputs} | set(self.label_series)
        return {k: v for k, v in self.raw_series.items() if k in used}

    @property
    def systemic_ids(self) -> list[str]:
        ss = self.systemic_stress
        return list(ss.restricted_indicators if self.include_restricted else ss.indicators)

    @property
    def label_series(self) -> list[str]:
        return [k for k, v in self.raw_series.items() if v.label]


class Band(_Strict):
    name: str
    lower: float
    upper: float


class ScoringSettings(_Strict):
    bands: list[Band]
    min_category_coverage: int = Field(ge=1)
    min_weight_coverage: float = Field(gt=0, le=1)

    def band_for(self, score: float) -> str:
        for b in self.bands:
            if b.lower <= score < b.upper or (score == b.upper == 100):
                return b.name
        raise ValueError(f"score {score} outside configured bands")


class RefreshSettings(_Strict):
    max_retries: int = 4
    backoff_seconds: float = 2.0
    timeout_seconds: float = 60.0


class NberAnnouncement(_Strict):
    turning_point: str
    type: Literal["peak", "trough"]
    announced: str


class Settings(_Strict):
    start_date: str
    min_history_months: int = Field(ge=12)
    scoring: ScoringSettings
    staleness_days: dict[Frequency, int]
    refresh: RefreshSettings
    nber_announcements: list[NberAnnouncement]


def _load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_registry(path: Path | None = None, include_restricted: bool | None = None) -> Registry:
    """Indicator registry; restricted sources follow MACROSIGNAL_RESTRICTED_SOURCES unless given."""
    flag = restricted_enabled() if include_restricted is None else include_restricted
    return _load_registry(path, flag)


@lru_cache(maxsize=8)
def _load_registry(path: Path | None, include_restricted: bool) -> Registry:
    data = _load_yaml(path or CONFIG_DIR / "indicators.yaml")
    if "include_restricted" in data:
        raise ValueError("include_restricted is set by MACROSIGNAL_RESTRICTED_SOURCES, not in the YAML")
    return Registry.model_validate({**data, "include_restricted": include_restricted})


@lru_cache(maxsize=4)
def load_settings(path: Path | None = None) -> Settings:
    return Settings.model_validate(_load_yaml(path or CONFIG_DIR / "settings.yaml"))


class ModelSettings(_Strict):
    horizons: list[int] = Field(min_length=1)
    features: list[str] = Field(min_length=1)  # open-data feature set (default)
    restricted_features: list[str] = Field(min_length=1)  # used instead when restricted sources are on
    yield_curve_feature: str
    eval_start: str
    selection_end: str
    refit_month: int = Field(ge=1, le=12)
    label_confirmation_months: int = Field(ge=0)
    pre1980_announcement_lag_months: int = Field(ge=0)
    logistic_C_grid: list[float] = Field(min_length=1)
    min_training_positives: int = Field(ge=1)
    lightgbm: dict
    acceptance: dict
    data_mode: Literal["open", "restricted"] = "open"  # set by load_model_settings, not in the YAML


def load_model_settings(path: Path | None = None, include_restricted: bool | None = None) -> ModelSettings:
    """Model settings; `features` is the feature set of the current data mode."""
    flag = restricted_enabled() if include_restricted is None else include_restricted
    return _load_model_settings(path, flag)


@lru_cache(maxsize=8)
def _load_model_settings(path: Path | None, include_restricted: bool) -> ModelSettings:
    data = _load_yaml(path or CONFIG_DIR / "models.yaml")
    if "data_mode" in data:
        raise ValueError("data_mode is set by MACROSIGNAL_RESTRICTED_SOURCES, not in the YAML")
    ms = ModelSettings.model_validate(data)
    if include_restricted:
        return ms.model_copy(update={"features": list(ms.restricted_features), "data_mode": "restricted"})
    return ms
