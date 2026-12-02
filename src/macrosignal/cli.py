"""Command line entry point.

python -m macrosignal refresh [--full] [--synthetic]   fetch data (provider chosen from env)
python -m macrosignal features                          build point-in-time feature panel
python -m macrosignal score                             compute composite scores
python -m macrosignal all [--synthetic]                 refresh + features + score + backtest
python -m macrosignal health                             print data health table
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from macrosignal.config import load_registry, load_settings
from macrosignal.features.builder import build_features
from macrosignal.ingestion.pipeline import make_provider, refresh
from macrosignal.ingestion.providers import SyntheticProvider
from macrosignal.reporting.health import series_health
from macrosignal.scoring.composite import score_panel
from macrosignal.storage import read_frame, read_observations, write_frame, write_meta


def cmd_refresh(full: bool, synthetic: bool) -> int:
    reg, st = load_registry(), load_settings()
    provider = SyntheticProvider() if synthetic else make_provider(st)
    if provider is None:
        print(
            "No data provider configured. Set FRED_API_KEY (recommended), or MACROSIGNAL_ALLOW_CSV=1 for the "
            "keyless development fallback, or pass --synthetic for labelled demo data.",
            file=sys.stderr,
        )
        return 2
    results = refresh(provider, reg, incremental=not full)
    failed = [r for r in results if r.status != "ok"]
    for r in results:
        print(f"{r.series_id:14s} {r.status:8s} rows={r.rows:6d} new={r.new_rows:6d} {r.message}")
    return 1 if len(failed) == len(results) else 0


def cmd_features() -> int:
    reg, st = load_registry(), load_settings()
    obs = read_observations()
    if obs.empty:
        print("No processed observations; run refresh first.", file=sys.stderr)
        return 2
    feats = build_features(obs, reg, st)
    write_frame(feats, "features", "features")
    print(f"features: {len(feats)} rows, {feats['asof'].nunique()} as-of dates")
    return 0


def cmd_score() -> int:
    reg, st = load_registry(), load_settings()
    feats = read_frame("features", "features")
    if feats is None:
        print("No features; run features first.", file=sys.stderr)
        return 2
    scores, contribs = score_panel(feats, reg, st)
    write_frame(scores, "scores", "scores")
    write_frame(contribs, "scores", "contributions")
    write_meta("score_run", {"scored_at": pd.Timestamp.now(tz=None).isoformat(timespec="seconds"), "rows": len(scores)})
    last = scores.iloc[-1]
    print(
        f"latest {last['asof'].date()}: composite={last['composite']:.1f} band={last['band']} reliable={last['reliable']}"
    )
    return 0


def cmd_backtest() -> int:
    from macrosignal.backtesting.walkforward import BacktestError, run_backtest
    from macrosignal.config import load_model_settings
    from macrosignal.storage import save_model_artifacts

    feats = read_frame("features", "features")
    if feats is None:
        print("No features; run features first.", file=sys.stderr)
        return 2
    try:
        res = run_backtest(
            feats, read_frame("scores", "scores"), read_observations(), load_settings(), load_model_settings()
        )
    except BacktestError as exc:
        print(f"Backtest not possible: {exc}", file=sys.stderr)
        return 2
    path = save_model_artifacts(res)
    for h, m in res.metrics["horizons"].items():
        sel = m["choices"]["selected_model"]
        t = m["models"][sel].get("test", {})
        print(
            f"h={h}m selected={sel} test: AUC={t.get('roc_auc', float('nan')):.3f} BSS={t.get('brier_skill', float('nan')):+.3f} "
            f"events={t.get('events_detected')}/{t.get('events_total')} accepted={m['acceptance']['passed']}"
        )
    print(f"artifacts: {path}")
    return 0


def cmd_health() -> int:
    reg, st = load_registry(), load_settings()
    h = series_health(read_observations(), reg, st)
    with pd.option_context("display.width", 200, "display.max_columns", 12):
        print(
            h[
                [
                    "series_id",
                    "status",
                    "last_observation",
                    "last_available",
                    "age_days",
                    "observations",
                    "missing_values",
                ]
            ]
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="macrosignal")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh")
    r.add_argument("--full", action="store_true")
    r.add_argument("--synthetic", action="store_true")
    a = sub.add_parser("all")
    a.add_argument("--full", action="store_true")
    a.add_argument("--synthetic", action="store_true")
    sub.add_parser("features")
    sub.add_parser("score")
    sub.add_parser("health")
    sub.add_parser("backtest")
    args = p.parse_args(argv)
    if args.cmd == "refresh":
        return cmd_refresh(args.full, args.synthetic)
    if args.cmd == "features":
        return cmd_features()
    if args.cmd == "score":
        return cmd_score()
    if args.cmd == "health":
        return cmd_health()
    if args.cmd == "backtest":
        return cmd_backtest()
    rc = cmd_refresh(args.full, args.synthetic)
    if rc == 2 or rc == 1:
        return rc
    return cmd_features() or cmd_score() or cmd_backtest()


if __name__ == "__main__":
    raise SystemExit(main())
