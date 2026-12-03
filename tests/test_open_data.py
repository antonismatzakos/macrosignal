"""Open-data default: restricted (copyrighted) series are opt-in and never used or published by default."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrosignal.config import load_model_settings, load_registry
from macrosignal.features.builder import build_features
from macrosignal.features.transforms import realised_vol_monthly
from macrosignal.ingestion.pipeline import refresh
from macrosignal.ingestion.providers import SyntheticProvider
from macrosignal.storage import read_observations

RESTRICTED = {"BAA", "NFCI", "STLFSI4", "VIXCLS"}


def test_default_mode_uses_no_restricted_series(registry, monkeypatch):
    monkeypatch.delenv("MACROSIGNAL_RESTRICTED_SOURCES", raising=False)
    reg = load_registry()
    assert reg.mode == "open" and not reg.include_restricted
    assert {k for k, v in reg.raw_series.items() if v.restricted} == RESTRICTED
    assert not RESTRICTED & set(reg.active_raw_series)
    for ind in reg.active_indicators.values():
        assert not RESTRICTED & set(ind.inputs)
    assert set(reg.systemic_ids) == {"CORP_SPREAD", "FUNDING_SPREAD", "TSY_VOL"}
    ms = load_model_settings()
    assert ms.data_mode == "open"
    used = {f.split(".")[0] for f in ms.features}
    assert not used & {"BAA_SPREAD", "NFCI", "STLFSI4", "VIX"}
    assert used <= set(reg.active_indicators)


def test_restricted_mode_is_the_phase3_configuration(monkeypatch):
    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", "1")
    reg = load_registry()
    assert reg.mode == "restricted"
    assert set(reg.active_indicators) == {
        "YC_10Y3M",
        "REAL_FFR",
        "BAA_SPREAD",
        "NFCI",
        "SLOOS_CI",
        "SAHM",
        "ICSA",
        "PAYEMS",
        "INDPRO",
        "PERMIT",
        "VIX",
        "STLFSI4",
    }
    assert reg.systemic_ids == ["NFCI", "STLFSI4", "BAA_SPREAD", "VIX"]
    ms = load_model_settings()
    assert ms.data_mode == "restricted" and ms.features == ms.restricted_features
    assert "NFCI.signal" in ms.features


@pytest.mark.parametrize("value", ["0", "", "true", "yes"])
def test_only_exact_opt_in_enables_restricted(monkeypatch, value):
    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", value)
    assert load_registry().mode == "open"


def test_registry_rejects_open_indicator_on_restricted_input(registry):
    from macrosignal.config import Registry

    data = registry.model_dump()
    data["indicators"]["BAA_SPREAD"]["variant"] = "both"
    with pytest.raises(ValueError, match="restricted"):
        Registry.model_validate(data)
    data = registry.model_dump()
    data["systemic_stress"]["indicators"] = ["NFCI"]
    with pytest.raises(ValueError, match="not available"):
        Registry.model_validate(data)


def test_open_refresh_neither_fetches_nor_publishes_restricted_files(monkeypatch):
    monkeypatch.delenv("MACROSIGNAL_RESTRICTED_SOURCES", raising=False)
    end = pd.Timestamp("2010-12-31")
    # a restricted file left in data/ by an earlier opt-in run
    restricted_reg = load_registry(include_restricted=True)
    refresh(SyntheticProvider(end=end), restricted_reg, series=["NFCI"])
    reg = load_registry()
    res = refresh(SyntheticProvider(end=end), reg)
    assert {r.series_id for r in res} == set(reg.active_raw_series)
    obs = read_observations()
    assert not RESTRICTED & set(obs["series_id"].unique())
    assert {"HQMCB10YRP", "CPF3M", "DGS10", "USREC"} <= set(obs["series_id"].unique())


def test_realised_vol_matches_hand_computation():
    idx = pd.bdate_range("2021-03-01", "2021-04-30")
    rng = np.random.default_rng(0)
    vals = pd.Series(2.0 + np.cumsum(rng.normal(0, 0.05, len(idx))), index=idx)
    vals.iloc[3] = np.nan  # holiday: skipped, not filled
    vol = realised_vol_monthly(vals)
    clean = vals.dropna()
    d = 100 * clean.diff().iloc[1:]
    march = d[d.index.month == 3].std(ddof=1)
    assert vol.loc["2021-03-01"] == pytest.approx(march)
    assert list(vol.index) == [pd.Timestamp("2021-03-01"), pd.Timestamp("2021-04-01")]


def test_realised_vol_needs_enough_days():
    idx = pd.bdate_range("2021-03-01", "2021-04-07")  # only 5 April days
    vol = realised_vol_monthly(pd.Series(np.linspace(1, 2, len(idx)), index=idx))
    assert np.isnan(vol.loc["2021-04-01"]) and not np.isnan(vol.loc["2021-03-01"])


def test_realised_vol_indicator_is_point_in_time(registry, settings):
    end = pd.Timestamp("2015-12-31")
    obs = SyntheticProvider(end=end).fetch("DGS10", registry.raw_series["DGS10"])
    asof = pd.Timestamp("2015-06-15")
    f = build_features(obs, registry, settings, pd.DatetimeIndex([asof]))
    row = f.set_index("indicator_id").loc["TSY_VOL"]
    # June is incomplete on the 15th, so the latest value is May's, from data known by then
    assert row["observation_month"] == pd.Timestamp("2015-05-01")
    known = obs[obs["available_date"] <= asof].set_index("observation_date")["value"]
    vol = realised_vol_monthly(known)
    expected = vol[vol.index < pd.Timestamp("2015-06-01")].dropna().iloc[-1]
    assert row["level"] == pytest.approx(expected)


def test_realised_vol_ignores_changes_across_data_holes():
    idx = pd.bdate_range("2021-03-01", "2021-05-31")
    vals = pd.Series(2.0 + 0.01 * np.sin(np.arange(len(idx))), index=idx)
    vals.loc["2021-04-01":"2021-04-25"] = np.nan  # three-week hole while yields jump 50bp
    vals.loc["2021-04-26":] += 0.5
    vol = realised_vol_monthly(vals)
    assert np.isnan(vol.loc["2021-04-01"]) or vol.loc["2021-04-01"] < 5
    assert vol.loc["2021-05-01"] < 5


def test_scores_record_the_data_mode(registry, settings):
    from macrosignal.scoring.composite import score_panel

    obs = pd.concat(
        [SyntheticProvider(end=pd.Timestamp("2000-12-31")).fetch(s, c) for s, c in registry.active_raw_series.items()]
    )
    f = build_features(obs, registry, settings, pd.DatetimeIndex([pd.Timestamp("2000-12-31")]))
    scores, _ = score_panel(f, registry, settings)
    assert scores["data_mode"].tolist() == ["open"]


def test_cli_refuses_to_mix_modes(monkeypatch, capsys):
    from macrosignal import cli

    end = pd.Timestamp("2005-12-31")
    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", "1")
    refresh(SyntheticProvider(end=end), load_registry())
    monkeypatch.delenv("MACROSIGNAL_RESTRICTED_SOURCES")
    assert cli.cmd_features() == 2
    assert "restricted mode" in capsys.readouterr().err


def test_backtest_without_scores_is_not_a_mode_mismatch(capsys):
    from macrosignal import cli

    refresh(SyntheticProvider(end=pd.Timestamp("2005-12-31")), load_registry())
    assert cli.cmd_features() == 0
    cli.cmd_backtest()
    assert "mode" not in capsys.readouterr().err


def test_stored_modes_and_health_refuses_other_mode(monkeypatch, capsys):
    from macrosignal import cli
    from macrosignal.storage import frame_mode, stored_modes

    assert frame_mode(None) is None and frame_mode(pd.DataFrame()) is None
    assert frame_mode(pd.DataFrame({"x": [1]})) == "restricted"  # pre-Phase-5 frame
    assert stored_modes({"data_mode": "open"}, None, pd.DataFrame({"data_mode": ["restricted"]})) == {
        "refresh": "open",
        "scores": "restricted",
    }
    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", "1")
    refresh(SyntheticProvider(end=pd.Timestamp("2005-12-31")), load_registry())
    monkeypatch.delenv("MACROSIGNAL_RESTRICTED_SOURCES")
    assert cli.cmd_health(strict=True) == 1
    assert "another data mode" in capsys.readouterr().err
    cli.cmd_health(strict=False)  # non-strict: reports the mismatch but still prints the table
    assert "another data mode" in capsys.readouterr().err


def test_realised_vol_skips_incomplete_current_month(registry, settings):
    obs = SyntheticProvider(end=pd.Timestamp("2015-12-31")).fetch("DGS10", registry.raw_series["DGS10"])
    mid = build_features(obs, registry, settings, pd.DatetimeIndex([pd.Timestamp("2015-06-25")]))
    end = build_features(obs, registry, settings, pd.DatetimeIndex([pd.Timestamp("2015-06-30")]))
    assert mid.set_index("indicator_id").loc["TSY_VOL", "observation_month"] == pd.Timestamp("2015-05-01")
    assert end.set_index("indicator_id").loc["TSY_VOL", "observation_month"] == pd.Timestamp("2015-06-01")


def test_missing_dgs10_does_not_crash_features(registry, settings):
    end = pd.Timestamp("2010-12-31")
    obs = pd.concat(
        [SyntheticProvider(end=end).fetch(s, c) for s, c in registry.active_raw_series.items() if s != "DGS10"]
    )
    f = build_features(
        obs, registry, settings, pd.DatetimeIndex([pd.Timestamp("2010-11-30"), pd.Timestamp("2010-12-02")])
    )
    assert f.set_index("indicator_id").loc["TSY_VOL"]["signal"].isna().all()
    assert realised_vol_monthly(pd.Series(dtype=float)).index.dtype.kind == "M"


@pytest.mark.parametrize("restricted", ["1", " 1 ", "0", ""])
def test_public_deployment_never_uses_restricted_series(restricted, monkeypatch):
    """MACROSIGNAL_PUBLIC=1 overrides a stray MACROSIGNAL_RESTRICTED_SOURCES=1 (e.g. a leftover host secret)."""
    from macrosignal.config import public_deployment, restricted_enabled

    monkeypatch.setenv("MACROSIGNAL_PUBLIC", "1")
    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", restricted)
    assert public_deployment() and not restricted_enabled()
    reg = load_registry()
    assert reg.mode == "open" and not reg.include_restricted
    assert not RESTRICTED & set(reg.active_raw_series)
    assert load_model_settings().data_mode == "open"


@pytest.mark.parametrize("value", ["1", "true", "True", "yes", "on", "anything"])
def test_public_flag_fails_closed(value, monkeypatch):
    """Any value except an explicit off keeps restricted sources off (e.g. "true" typed into host secrets)."""
    from macrosignal.config import public_deployment, restricted_enabled

    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", "1")
    monkeypatch.setenv("MACROSIGNAL_PUBLIC", value)
    assert public_deployment() and not restricted_enabled()


@pytest.mark.parametrize("value", ["0", "", " ", "false", "FALSE", "no", "off"])
def test_public_flag_explicitly_off(value, monkeypatch):
    from macrosignal.config import public_deployment, restricted_enabled

    monkeypatch.setenv("MACROSIGNAL_RESTRICTED_SOURCES", "1")
    monkeypatch.setenv("MACROSIGNAL_PUBLIC", value)
    assert not public_deployment() and restricted_enabled()
