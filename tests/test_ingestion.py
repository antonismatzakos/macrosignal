import pandas as pd
import pytest
import requests

from macrosignal.config import RawSeriesConfig, RefreshSettings
from macrosignal.ingestion.availability import lag_rule_available_date
from macrosignal.ingestion.pipeline import merge_incremental, refresh
from macrosignal.ingestion.providers import (
    ClientError,
    FredApiProvider,
    FredCsvProvider,
    Provider,
    ProviderError,
    SyntheticProvider,
    with_retries,
)
from macrosignal.storage import read_meta, read_observations, read_raw

FAST = RefreshSettings(max_retries=3, backoff_seconds=0.0, timeout_seconds=1)


class FakeResp:
    def __init__(self, status=200, text="", payload=None):
        self.status_code, self.text, self._payload = status, text, payload

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(params)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


# ---- publication lags -------------------------------------------------------------------------


def test_monthly_lag_counts_from_period_end():
    cfg = RawSeriesConfig(frequency="M", unit="u", source="s", licence="l", lag_days=10)
    out = lag_rule_available_date(pd.Series(pd.to_datetime(["2024-01-01", "2024-02-01"])), cfg)
    assert list(out) == [pd.Timestamp("2024-02-10"), pd.Timestamp("2024-03-10")]


def test_quarterly_lag_from_period_start():
    cfg = RawSeriesConfig(frequency="Q", unit="u", source="s", licence="l", lag_days=45, lag_reference="period_start")
    out = lag_rule_available_date(pd.Series(pd.to_datetime(["2024-04-01"])), cfg)
    assert out.iloc[0] == pd.Timestamp("2024-05-16")


def test_quarterly_lag_from_period_end_and_weekly():
    q = RawSeriesConfig(frequency="Q", unit="u", source="s", licence="l", lag_days=30)
    w = RawSeriesConfig(frequency="W", unit="u", source="s", licence="l", lag_days=5)
    assert lag_rule_available_date(pd.Series(pd.to_datetime(["2024-04-01"])), q).iloc[0] == pd.Timestamp("2024-07-30")
    assert lag_rule_available_date(pd.Series(pd.to_datetime(["2024-01-06"])), w).iloc[0] == pd.Timestamp("2024-01-11")


# ---- providers --------------------------------------------------------------------------------

CFG = RawSeriesConfig(frequency="M", unit="Percent", source="BLS", licence="PD", lag_days=10)


def test_csv_provider_parses_missing_values_and_metadata():
    csv = "observation_date,UNRATE\n2024-01-01,3.7\n2024-02-01,.\n2024-03-01,3.9\n"
    p = FredCsvProvider(FAST, session=FakeSession([FakeResp(200, csv)]))
    df = p.fetch("UNRATE", CFG)
    assert len(df) == 3
    assert df["value"].isna().sum() == 1  # "." kept as NaN, not filled
    assert (df["availability_method"] == "lag_rule").all()
    assert df["available_date"].iloc[0] == pd.Timestamp("2024-02-10")
    assert set(["source", "unit", "frequency", "retrieved_at"]).issubset(df.columns)
    assert not df["is_synthetic"].any()


def test_csv_provider_rejects_html():
    p = FredCsvProvider(FAST, session=FakeSession([FakeResp(200, "<html>nope</html>")]))
    with pytest.raises(ProviderError):
        p.fetch("UNRATE", CFG)


def test_api_provider_vintages_use_realtime_start_and_flag_previntage():
    obs = [
        # observation published before vintage history began: first vintage date is 1990-01-01
        {"date": "1980-01-01", "value": "6.0", "realtime_start": "1990-01-01", "realtime_end": "9999-12-31"},
        {"date": "1995-01-01", "value": "5.5", "realtime_start": "1995-02-03", "realtime_end": "1995-03-09"},
        {"date": "1995-01-01", "value": "5.6", "realtime_start": "1995-03-10", "realtime_end": "9999-12-31"},
    ]
    p = FredApiProvider(
        "k" * 32, FAST, vintages=True, session=FakeSession([FakeResp(200, payload={"observations": obs})])
    )
    df = p.fetch("UNRATE", CFG)
    assert list(df["availability_method"]) == ["lag_rule_previntage", "vintage", "vintage"]
    assert df["available_date"].iloc[0] == pd.Timestamp("1980-02-10")
    assert df["available_date"].iloc[2] == pd.Timestamp("1995-03-10")


def test_api_provider_requires_key():
    with pytest.raises(ValueError):
        FredApiProvider("", FAST)


def test_retries_then_succeeds():
    sess = FakeSession([requests.ConnectionError("boom"), FakeResp(503), FakeResp(200, "ok")])
    r = with_retries(lambda: sess.get("u"), FAST, "t")
    assert r.text == "ok" and len(sess.calls) == 3


def test_client_error_not_retried():
    sess = FakeSession([FakeResp(400, "bad key"), FakeResp(200, "ok")])
    with pytest.raises(ProviderError):
        with_retries(lambda: sess.get("u"), FAST, "t")
    assert len(sess.calls) == 1
    assert issubclass(ClientError, ProviderError)


def test_synthetic_is_deterministic_and_flagged(registry):
    end = pd.Timestamp("2020-12-31")
    a = SyntheticProvider(seed=1, end=end).fetch("INDPRO", registry.raw_series["INDPRO"])
    b = SyntheticProvider(seed=1, end=end).fetch("INDPRO", registry.raw_series["INDPRO"])
    pd.testing.assert_frame_equal(a.drop(columns="retrieved_at"), b.drop(columns="retrieved_at"))
    assert a["is_synthetic"].all()
    assert (a["availability_method"] == "synthetic").all()
    assert (a["available_date"] <= end).all()


# ---- pipeline ---------------------------------------------------------------------------------


class FailingProvider(Provider):
    name = "fred_csv"

    def fetch(self, series_id, cfg, since=None):
        raise ProviderError("provider outage")


def test_refresh_writes_layers_and_outage_keeps_previous_data(registry):
    end = pd.Timestamp("2021-06-30")
    res = refresh(SyntheticProvider(end=end), registry, series=["INDPRO", "USREC"])
    assert all(r.status == "ok" for r in res)
    before = read_raw("INDPRO")
    assert len(before) > 100 and not read_observations().empty

    res2 = refresh(FailingProvider(), registry, series=["INDPRO"])
    assert res2[0].status == "failed"
    pd.testing.assert_frame_equal(read_raw("INDPRO"), before)
    log = read_meta("refresh_log")
    assert log["series"][0]["status"] == "failed"


def test_incremental_merge_replaces_revision_window_only():
    from tests.conftest import make_obs

    old = make_obs("X", pd.date_range("2020-01-01", periods=6, freq="MS"), [1, 2, 3, 4, 5, 6])
    new = make_obs("X", pd.date_range("2020-04-01", periods=4, freq="MS"), [40, 50, 60, 70])
    m = merge_incremental(old, new, pd.Timestamp("2020-04-01"))
    assert list(m["value"]) == [1, 2, 3, 40, 50, 60, 70]


def test_provider_errors_never_contain_the_api_key():
    import requests

    from macrosignal.config import load_settings
    from macrosignal.ingestion.providers import ProviderError, redact, with_retries

    secret = "0123456789abcdef0123456789abcdef"
    url = f"https://api.stlouisfed.org/fred/series/observations?series_id=BAA&api_key={secret}&file_type=json"

    def boom():
        raise requests.ConnectionError(f"Max retries exceeded with url: {url}")

    rs = load_settings().refresh.model_copy(update={"max_retries": 1, "backoff_seconds": 0})
    with pytest.raises(ProviderError) as e:
        with_retries(boom, rs, "fred_api:BAA")
    assert secret not in str(e.value) and "api_key=***" in str(e.value)
    assert secret not in redact(f"API_KEY={secret}")


def test_api_key_never_reaches_refresh_log_health_or_meta(registry, monkeypatch):
    from macrosignal.ingestion.providers import Provider, ProviderError, redact
    from macrosignal.reporting.health import health_verdict, summary_markdown
    from macrosignal.storage import layer, scrub_meta

    secret = "fedcba9876543210fedcba9876543210"
    monkeypatch.setenv("FRED_API_KEY", secret)

    class LeakyProvider(Provider):
        name = "leaky"

        def fetch(self, series_id, cfg, since=None):
            raise ProviderError(f"url: /obs%3Fapi_key%3D{secret} params={{'api_key': '{secret}'}} raw {secret}")

    res = refresh(LeakyProvider(), registry, series=["BAA"])
    assert res[0].status == "failed" and secret not in res[0].message
    stored = (layer("meta") / "refresh_log.json").read_text(encoding="utf-8")
    assert secret not in stored

    # a log written before redaction existed is healed on disk by scrub_meta
    (layer("meta") / "old.json").write_text(f'{{"message": "x?api_key={secret}&y"}}', encoding="utf-8")
    assert scrub_meta() == 1 and secret not in (layer("meta") / "old.json").read_text(encoding="utf-8")

    log = {"series": [{"series_id": "BAA", "status": "failed", "message": f"api_key={secret}"}]}
    health = pd.DataFrame([{"series_id": "BAA", "status": "fresh", "synthetic": False}])
    scores = pd.DataFrame(
        {"asof": pd.to_datetime(["2026-11-30"]), "reliable": [True], "composite": [1.0], "band": ["Low"]}
    )
    v = health_verdict(health, registry, scores, log)
    assert secret not in " ".join(v["errors"]) and secret not in summary_markdown(health, v)
    assert redact(None) == "" and redact(float("nan")) == ""


def test_redaction_handles_encodings_and_keeps_json_valid(monkeypatch):
    import json

    from macrosignal.ingestion.providers import redact, redact_obj
    from macrosignal.storage import read_meta, write_meta

    k = "a1b2c3d4e5f6a7b8c9d0a1b2c3d4e5f6"
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    for text in (
        f"?api_key={k}&x=1",
        f"api_key%3D{k}",
        f"api_key%253D{k}",
        f"{{'api_key': '{k}'}}",
        f'{{"api_key": "{k}"}}',
        json.dumps({"m": f'{{"api_key": "{k}"}}'}),
    ):
        assert k not in redact(text), text
    assert redact(f"api_key={k}\nCaused by X") == "api_key=***\nCaused by X"
    once = redact(f"url: /obs%3Fapi_key%3D{k} params={{'api_key': '{k}'}} more")
    assert redact(once) == once and once.endswith(" more")  # idempotent, surrounding text kept
    write_meta("t", {"m": f'Invalid URL "https://x/?api_key={k}"', "n": [f"api_key={k}"]})
    got = read_meta("t")  # must still be valid JSON
    assert k not in json.dumps(got) and got["m"].endswith('api_key=***"')
    monkeypatch.setenv("FRED_API_KEY", k + "\n")  # pasted secrets often carry whitespace
    assert redact_obj({"a": f"raw {k}"}) == {"a": "raw ***"}


def test_registered_key_and_corrupt_meta_are_redacted(monkeypatch):
    from macrosignal.config import load_settings
    from macrosignal.ingestion.providers import FredApiProvider, redact, redact_obj
    from macrosignal.storage import layer, read_meta, scrub_meta

    monkeypatch.delenv("FRED_API_KEY", raising=False)
    k = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
    FredApiProvider(k, load_settings().refresh)  # registers the key
    assert k not in redact(f"api_key%22%3A%20%22{k}") and k not in redact(f"api_key=abc-{k}")
    assert redact("api_key=abc123-def456ghi789") == "api_key=***"
    assert k not in str(redact_obj({f"https://x/?api_key={k}": "failed"}))
    bad = layer("meta") / "broken.json"
    bad.write_text(f'{{"m": "api_key={k}', encoding="utf-8")  # truncated JSON holding a key
    assert read_meta("broken") is None  # corrupt metadata is treated as missing, never raises
    assert scrub_meta() >= 1 and k not in bad.read_text(encoding="utf-8")


def test_read_meta_redacts_without_writing(monkeypatch):
    from macrosignal.storage import layer, read_meta

    monkeypatch.delenv("FRED_API_KEY", raising=False)
    k = "1234567890abcdef1234567890abcdef"
    p = layer("meta") / "legacy.json"
    p.write_text(f'{{"m": "?api_key={k}"}}', encoding="utf-8")
    before = p.stat().st_mtime_ns
    assert read_meta("legacy") == {"m": "?api_key=***"}
    assert p.stat().st_mtime_ns == before  # reads never race with writers


def test_cli_survives_unwritable_metadata(monkeypatch, capsys):
    from macrosignal import cli

    def boom():
        raise PermissionError("read-only data dir")

    monkeypatch.setattr(cli, "scrub_meta", boom)
    assert cli.main(["health"]) == 2  # no data yet, but no traceback either
    assert "could not scrub" in capsys.readouterr().err
