#!/usr/bin/env bash
# Refresh data, build point-in-time features and scores. Uses FRED_API_KEY if set.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m macrosignal all "$@"
python -m macrosignal health
