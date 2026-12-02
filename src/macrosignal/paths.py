"""Filesystem layout. `MACROSIGNAL_DATA_DIR` overrides the data root (used by tests and the app)."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
DOCS_DIR = REPO_ROOT / "docs"


def data_dir() -> Path:
    return Path(os.environ.get("MACROSIGNAL_DATA_DIR", REPO_ROOT / "data"))


def layer(name: str) -> Path:
    """Return (and create) a storage layer directory: raw, processed, features, scores, meta."""
    if name not in {"raw", "processed", "features", "scores", "meta", "models"}:
        raise ValueError(f"unknown layer {name}")
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p
