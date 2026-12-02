import pandas as pd
import pytest
from pydantic import ValidationError

from macrosignal.config import IndicatorConfig, Registry
from macrosignal.validation.schema import validate_observations
from tests.conftest import make_obs


def test_registry_loads_and_has_mvp_scope(registry):
    assert 8 <= len(registry.active_indicators) <= 12
    assert len(registry.enabled_categories) == 5
    assert "structural" not in registry.enabled_categories
    assert registry.label_series == ["USREC"]
    for ind in registry.indicators.values():
        if ind.threshold:
            assert ind.threshold.basis in {"source_supported", "experimental"}


def test_indicator_rejects_wrong_input_count():
    with pytest.raises(ValidationError):
        IndicatorConfig(
            name="x", category="c", inputs=["A"], construction="spread", unit="u", direction=1, interpretation="i"
        )


def test_indicator_rejects_unknown_field():
    with pytest.raises(ValidationError):
        IndicatorConfig(name="x", category="c", inputs=["A"], unit="u", direction=1, interpretation="i", typo=1)


def test_registry_rejects_unknown_category(registry):
    raw = registry.model_dump()
    raw["indicators"]["SAHM"]["category"] = "nope"
    with pytest.raises(ValidationError):
        Registry.model_validate(raw)


def test_bands_cover_0_to_100(settings):
    sc = settings.scoring
    assert sc.band_for(0) == "Low"
    assert sc.band_for(19.999) == "Low"
    assert sc.band_for(20) == "Moderate"
    assert sc.band_for(59.9) == "Elevated"
    assert sc.band_for(80) == "Severe"
    assert sc.band_for(100) == "Severe"
    with pytest.raises(ValueError):
        sc.band_for(101)


def test_valid_series_passes():
    df = make_obs("X", ["2020-01-01", "2020-02-01"], [1.0, 2.0])
    rep = validate_observations(df, "X")
    assert rep.ok, rep.failures


def test_availability_before_observation_fails():
    df = make_obs("X", ["2020-01-01"], [1.0], available=["2019-12-01"])
    rep = validate_observations(df, "X")
    assert not rep.ok
    assert any("available_date" in f for f in rep.failures)


def test_duplicates_fail_and_nan_is_warning_only():
    df = make_obs("X", ["2020-01-01", "2020-01-01", "2020-02-01"], [1.0, 1.0, float("nan")])
    df.loc[1, "realtime_start"] = df.loc[0, "realtime_start"]
    rep = validate_observations(df, "X")
    assert any("duplicate" in f for f in rep.failures)
    assert any("missing values" in w for w in rep.warnings)


def test_missing_column_fails():
    df = make_obs("X", ["2020-01-01"], [1.0]).drop(columns=["available_date"])
    rep = validate_observations(df, "X")
    assert not rep.ok


def test_future_observation_fails():
    df = make_obs("X", ["2020-01-01"], [1.0])
    rep = validate_observations(df, "X", now=pd.Timestamp("2019-06-01"))
    assert any("future" in f for f in rep.failures)
