"""Command line entry point.

python -m macrosignal refresh [--full] [--synthetic]   fetch data (provider chosen from env)
python -m macrosignal features                          build point-in-time feature panel
python -m macrosignal score                             compute composite scores
python -m macrosignal all [--synthetic]                 refresh + features + score + backtest
python -m macrosignal backtest                          walk-forward model backtest (exit 2 if not possible)
python -m macrosignal health [--strict]                 print data health table; exit 2 if there is no data;
                                                        --strict: exit 1 when the data is not fit to publish
"""

from __future__ import annotations

import argparse
import os
import sys

import pandas as pd

from macrosignal.config import load_registry, load_settings, public_deployment
from macrosignal.features.builder import build_features
from macrosignal.ingestion.pipeline import make_provider, refresh
from macrosignal.ingestion.providers import SyntheticProvider
from macrosignal.reporting.health import series_health
from macrosignal.scoring.composite import score_panel
from macrosignal.storage import (
    frame_mode,
    log_mode,
    read_frame,
    read_meta,
    read_observations,
    scrub_meta,
    stored_modes,
    write_frame,
    write_meta,
)


def _mode_mismatch(stored_mode: str | None, what: str, registry, fix: str = "refresh and features") -> bool:
    """True (and an error message) when stored data was built in the other data mode. None = nothing to check."""
    if stored_mode is None or stored_mode == registry.mode:
        return False
    selector = "MACROSIGNAL_PUBLIC" if public_deployment() else "MACROSIGNAL_RESTRICTED_SOURCES"
    print(
        f"{what} were built in {stored_mode} mode but {selector} selects {registry.mode} mode; "
        f"run {fix} again in this mode.",
        file=sys.stderr,
    )
    return True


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
    if _mode_mismatch(log_mode(read_meta("refresh_log")), "Processed observations", reg, "refresh"):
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
    if _mode_mismatch(frame_mode(feats), "Features", reg):
        return 2
    scores, contribs = score_panel(feats, reg, st)
    write_frame(scores, "scores", "scores")
    write_frame(contribs, "scores", "contributions")
    write_meta(
        "score_run", {"scored_at": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"), "rows": len(scores)}
    )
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
    reg = load_registry()
    if (
        _mode_mismatch(log_mode(read_meta("refresh_log")), "Processed observations", reg, "refresh")
        or _mode_mismatch(frame_mode(feats), "Features", reg)
        or _mode_mismatch(frame_mode(read_frame("scores", "scores")), "Scores", reg, "score")
    ):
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
    _backtest_summary(res.metrics)
    return 0


def _backtest_summary(metrics: dict) -> None:
    """Append the acceptance verdict to the GitHub Actions job summary, when running there."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    proto = metrics["protocol"]
    lines = [
        "## MacroSignal model retrain",
        "",
        f"Version `{metrics['version']}`, data mode: {proto.get('data_mode', 'n/a')}, data to {proto['last_asof']}, "
        f"vintages: {proto['data_vintage_mode']}, synthetic: {proto['synthetic']}.",
        "",
        "| Horizon | Selected model | Test ROC-AUC | Brier skill | Recessions detected | Accepted |",
        "|---|---|---|---|---|---|",
    ]
    for h, m in metrics["horizons"].items():
        sel = m["choices"]["selected_model"]
        t = m["models"][sel].get("test", {})
        auc, bss = t.get("roc_auc"), t.get("brier_skill")
        lines.append(
            f"| {h}m | {sel} | {'n/a' if auc is None else f'{auc:.2f}'} | {'n/a' if bss is None else f'{bss:+.2f}'} | "
            f"{t.get('events_detected')}/{t.get('events_total')} | {'yes' if m['acceptance']['passed'] else 'no'} |"
        )
    lines.append("\nA failed acceptance test keeps the app in monitoring-only mode (no probabilities shown).\n")
    bands = metrics.get("band_validation") or []
    if bands:
        lines += [
            "Composite score bands (expansion months, confirmed labels only; descriptive):",
            "",
            "| Band | Months | " + " | ".join(f"Onset within {h}m" for h in metrics["horizons"]) + " |",
            "|---|---|" + "---|" * len(metrics["horizons"]),
        ]
        for b in bands:
            rates = [b.get(f"onset_rate_{h}m") for h in metrics["horizons"]]
            cells = " | ".join("n/a" if r is None else f"{r:.0%}" for r in rates)
            lines.append(f"| {b['band']} | {b['months']} | {cells} |")
        lines.append("")
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines))


def cmd_health(strict: bool = False) -> int:
    """Print series health. With --strict, exit 1 when the data is not fit to publish (for scheduled jobs)."""
    from macrosignal.reporting.health import health_verdict, summary_markdown

    reg, st = load_registry(), load_settings()
    obs = read_observations()
    if obs is None or obs.empty:
        print("No observations; run refresh first.", file=sys.stderr)
        return 2
    other = {
        k: v
        for k, v in stored_modes(
            read_meta("refresh_log"), read_frame("features", "features"), read_frame("scores", "scores")
        ).items()
        if v != reg.mode
    }
    if other:
        print(
            f"ERROR stored {', '.join(other)} built in another data mode ({other}); current mode is {reg.mode}. "
            "Run the pipeline again in this mode.",
            file=sys.stderr,
        )
    h = series_health(obs, reg, st)
    cols = ["series_id", "status", "last_observation", "last_available", "age_days", "observations", "missing_values"]
    with pd.option_context("display.width", 200, "display.max_columns", 12):
        print(h[[c for c in cols if c in h.columns]])
    verdict = health_verdict(h, reg, read_frame("scores", "scores"), read_meta("refresh_log"))
    for e in verdict["errors"]:
        print(f"ERROR {e}", file=sys.stderr)
    for w in verdict["warnings"]:
        print(f"WARNING {w}", file=sys.stderr)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(summary_markdown(h, verdict))
    return 1 if strict and (other or not verdict["ok"]) else 0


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
    hp = sub.add_parser("health")
    hp.add_argument("--strict", action="store_true", help="exit 1 if critical data is stale/missing or unreliable")
    sub.add_parser("backtest")
    args = p.parse_args(argv)
    try:  # never carry an API key forward in stored metadata; a read-only data dir must not stop the command
        scrub_meta()
    except OSError as exc:
        print(f"WARNING could not scrub stored metadata: {exc}", file=sys.stderr)
    if args.cmd == "refresh":
        return cmd_refresh(args.full, args.synthetic)
    if args.cmd == "features":
        return cmd_features()
    if args.cmd == "score":
        return cmd_score()
    if args.cmd == "health":
        return cmd_health(args.strict)
    if args.cmd == "backtest":
        return cmd_backtest()
    rc = cmd_refresh(args.full, args.synthetic)
    if rc == 2 or rc == 1:
        return rc
    return cmd_features() or cmd_score() or cmd_backtest()


if __name__ == "__main__":
    raise SystemExit(main())
