"""Dashboard data loading: the synthetic demo fallback must not take over the real data directory."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

APP_STATE = Path(__file__).resolve().parents[1] / "app" / "state.py"


def test_demo_fallback_restores_the_real_data_dir(tmp_data_dir, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_data_dir.parent / "tmp"))  # keep the demo dir per test
    (tmp_data_dir.parent / "tmp").mkdir()
    spec = importlib.util.spec_from_file_location("ms_app_state", APP_STATE)
    state_mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "ms_app_state", state_mod)
    spec.loader.exec_module(state_mod)
    state_mod.load_state.clear()
    state = state_mod.load_state()  # no FRED key: synthetic demo
    assert state.synthetic
    assert "macrosignal_demo" in state.mode_note
    assert os.environ["MACROSIGNAL_DATA_DIR"] == str(tmp_data_dir)
    state_mod.load_state.clear()
