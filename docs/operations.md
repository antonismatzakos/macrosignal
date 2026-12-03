# Operations guide

How to deploy, run and look after MacroSignal. For the data flow see [architecture.md](architecture.md); for what the numbers mean see [methodology.md](methodology.md) and [model_card.md](model_card.md).

## 1. What runs where

| Job | Where | When | What it does | Fails when |
|---|---|---|---|---|
| CI (`ci.yml`) | GitHub Actions | pushes to `main` and every PR | ruff, pytest (synthetic, no network), synthetic pipeline smoke run, checks `health --strict` rejects synthetic data, builds and starts the Docker image and loads the app modules inside it | lint, a test, the smoke run or the container health check fails |
| Data refresh (`refresh.yml`) | GitHub Actions | weekdays 13:30 UTC, or by hand | full FRED/ALFRED download from scratch (no state is kept between runs, and the manual run no longer takes a `full` input), validation, features, scores, `health --strict`; writes a job summary | `FRED_API_KEY` missing, every series fails, or `health --strict` fails, including when any series the pipeline uses (active indicator inputs or the NBER label) failed to download or validate (see §4) |
| Model retrain (`retrain.yml`) | GitHub Actions | 3rd of each month 06:00 UTC, or by hand | full vintage download, the pre-registered walk-forward backtest and final refit, `health --strict`; writes the acceptance verdict to the job summary (the model artefacts are discarded with the runner) | same as refresh, or the backtest cannot run |
| Dashboard | Streamlit Community Cloud or Docker | on demand | refreshes its own data when it is older than 12 hours (in vintage mode a full vintage download of a minute or two, inside the first page load after that); re-runs the backtest only when a new month of data arrives or the stored run is missing or out of date | never blocks: if a refresh fails it keeps showing the last stored data and says so on Data health. Stored data built in the other data mode (restricted vs open) is never shown: it is rebuilt, and demo data is shown until a rebuild succeeds |

Several series are copyrighted (see §6), so the workflows keep nothing built from them: no commits, no workflow artifacts and no Actions cache. Artifacts can be downloaded by anyone who can read the repository, and pull requests from forks can restore caches saved on `main`, so either would publish the data once the repository is public. The job summaries and logs carry only health metadata (dates, row counts), the composite score and the backtest metrics. The dashboard keeps its own data directory and never depended on the workflow outputs.

In a **public** repository, GitHub pauses scheduled workflows after 60 days without repository activity (it emails the owner first); re-enable them under **Actions**. Private repositories are not paused.

## 2. Secrets and settings

| Name | Where | Required | Meaning |
|---|---|---|---|
| `FRED_API_KEY` | GitHub Actions secret; Streamlit secrets; Docker `-e` | yes, for real data | Free key from fredaccount.stlouisfed.org. Never commit it. |
| `MACROSIGNAL_VINTAGES` | Actions variable for the refresh (default `1`); the retrain always uses `1`, as the protocol requires; Streamlit secrets; Docker (image default `1`) | no | `1` = ALFRED real-time vintages (recommended); `0` = latest revised data with assumed lags |
| `MACROSIGNAL_DATA_DIR` | environment | no | Data directory (default `<repository>/data`, whatever the working directory; `/data` in Docker) |
| `MACROSIGNAL_ALLOW_CSV` | environment | no | Development only: keyless fallback to FRED's public CSVs |
| `MACROSIGNAL_PUBLIC` | Streamlit secrets or environment of any public deployment | yes, on a public deployment | `1` marks a public deployment: restricted sources stay off even if `MACROSIGNAL_RESTRICTED_SOURCES=1` is also set by mistake. Fails closed: any value other than unset, empty, `0`, `false`, `no` or `off` counts as public. |
| `MACROSIGNAL_RESTRICTED_SOURCES` | environment, local only | no | Unset or anything but `1` (default): **open-data mode**, public-domain series only. `1` adds the copyrighted series (Moody's Baa, NFCI, STLFSI4, VIX) and the Phase 3 feature set, for private research. **Never set it on a public deployment** until the owners have given permission. The retrain workflow has a manual `restricted_sources` input for comparison runs; it is refused while the repository is public, because the run log and summary show scores, model metrics and series health derived from the copyrighted series. If the repository is made private again and such runs are made, delete them before it goes public again. |

Rotating the key: create a new key on FRED, update it in GitHub (Settings → Secrets and variables → Actions) and in the Streamlit or Docker deployment, then revoke the old key.

## 3. Deploying

### Streamlit Community Cloud

Free, with a free `<name>.streamlit.app` address.

1. On [share.streamlit.io](https://share.streamlit.io), sign in with GitHub and create an app from this repository: branch `main`, main file `app/streamlit_app.py`, a custom subdomain of your choice (the FRED API terms forbid "FRED", "ALFRED" and "Federal Reserve Bank" in the hostname), and under **Advanced settings** Python 3.12. It installs the pinned `requirements.txt` and, from `packages.txt`, the OpenMP runtime LightGBM needs.
2. In the same **Advanced settings** (or later under **App settings → Secrets**) add:
   ```toml
   FRED_API_KEY = "your-key"
   MACROSIGNAL_VINTAGES = "1"
   MACROSIGNAL_PUBLIC = "1"
   ```
   Never add `MACROSIGNAL_RESTRICTED_SOURCES` here; `MACROSIGNAL_PUBLIC` would override it anyway.
3. The first load downloads the vintages and computes the point-in-time history (a few minutes); later loads use the cache. Community Cloud storage is not permanent, so after a restart the app rebuilds its data the same way.
4. Apps without traffic for 12 hours go to sleep; the next visitor wakes them with one click, then waits for the first load. The resource limit is roughly 2.7 GB of memory; a full open-data pipeline plus backtest peaked at about 0.4 GB in a keyless (latest-vintage) test run, vintage mode downloads more.
5. The sidebar shows the notice the [FRED API Terms of Use](https://fred.stlouisfed.org/docs/api/terms_of_use.html) require ("This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis") and links to those terms. Keep it.

### Docker (self-hosting)

```bash
docker build -t macrosignal .
docker run -d --name macrosignal -p 8501:8501 \
  -e FRED_API_KEY=... -e MACROSIGNAL_VINTAGES=1 \
  -v macrosignal-data:/data macrosignal
```

The image runs as a non-root user, keeps data on the `/data` volume and has a health check on `/_stcore/health`. Put it behind a reverse proxy with TLS for anything beyond a private network.

## 4. Health checks and alerts

`python -m macrosignal health --strict` exits with code 1 when the data is not fit to publish:

- a series that feeds an active **critical** indicator (10y–3m spread, Baa spread, NFCI, Sahm rule) is stale or missing;
- a series used by an active indicator, or the NBER label series, has no data or failed to download or validate in the last refresh;
- the latest composite is flagged unreliable;
- the data is synthetic.

Other stale series only produce warnings. Staleness limits are in `config/settings.yaml` (daily 10, weekly 21, monthly 75, quarterly 150 days since the latest observation became available).

A failed scheduled run makes GitHub email **only the user who last changed that workflow's cron schedule** (or who created it, or who last re-enabled it after an automatic pause), provided their notification settings allow it. Repository watchers are not emailed. If more people need to know, add a notification step that runs on `failure()` (for example a Slack or email action with its own secret). Each run's **Summary** tab shows the health table, the latest composite and, for the retrain, the acceptance verdict.

## 5. Runbook

| Symptom | Likely cause | What to do |
|---|---|---|
| Refresh fails with `FRED_API_KEY secret is not set` | secret missing or renamed | add the secret (§2) |
| Refresh fails on one series with HTTP 400 | ALFRED limits a request to 2,000 vintage dates | set `vintages: false` for that series in `config/indicators.yaml` (as for VIXCLS) and document it |
| Refresh fails with 429 or 5xx | FRED rate limit or outage | retries with backoff are built in; re-run the workflow later. The previous data is kept. |
| `health --strict` fails: critical series stale | release delayed (government shutdown, holiday) or the series was discontinued | check the series page on FRED; if it is a delay, wait; if discontinued, replace the indicator and record it in `docs/research.md` |
| Latest composite unreliable | coverage below 70%, fewer than 4 categories, or a critical input stale | Data health page shows which; same steps as above |
| Retrain fails with `Backtest not possible` | too few known recession labels for the configuration | check `config/models.yaml`; this should not happen with the default protocol |
| Backtesting page says results are hidden | stored model run is older than the data, from older code, or failed | run `python -m macrosignal backtest`, or wait for the next new month |
| Dependabot PR fails CI | a dependency update broke something | do not merge; pin back or fix the code in a separate PR |

## 6. Public-release checklist

Before making the dashboard public or using it commercially:

- [x] The public deployment runs in open-data mode (`MACROSIGNAL_RESTRICTED_SOURCES` unset), so it uses only public-domain series plus USREC with its NBER citation. Research items L-1/L-2 (2026-12-02).
- [ ] Only if the restricted series should ever be shown publicly: written permission from the Chicago Fed (NFCI), St. Louis Fed (STLFSI4), Cboe (VIX) and Moody's (Baa).
- [x] The public deployment sets `MACROSIGNAL_PUBLIC=1`, which keeps restricted sources off whatever else is set; the retrain workflow refuses `restricted_sources` while the repository is public.
- [x] FRED API notice and a link to the FRED API Terms of Use in the sidebar on every page (required by those terms for apps used by others).
- [x] Attribution visible in the app (Methodology → Data sources, and the sidebar) and kept up to date.
- [x] `data/` still git-ignored (only `data/README.md` is tracked); no raw data in images or releases.
- [x] Workflows upload no artifacts and save no Actions cache built from the data (only the pip package cache remains).
- [x] Before switching the repository to public, delete any Model retrain run started with `restricted_sources: true`, and the Data refresh and Model retrain runs from before the open-data change (PR #10). Done 2026-12-03: runs 46975633156, 46925194731 and 46925187748 deleted.
- [ ] Before switching the repository to public, delete the artifacts and caches that earlier runs left behind (Actions → each run's Artifacts; Actions → Caches → `macrosignal-data-*`), because they become readable too.
- [x] Disclaimer shown on every page (sidebar): research tool, not investment advice, not a probability.
- [ ] Model card current, and the Overview shows probabilities only if the pre-registered acceptance test passed on real data.

## 7. Dependencies

`requirements.in` lists the direct dependencies with version ranges. `requirements.txt` is the pinned lock used by CI, Docker and Streamlit Cloud, so all three run the same versions. Regenerate it with:

```bash
uv pip compile requirements.in --python-version 3.12 --python-platform linux --no-annotate -o requirements.txt
```

Dependabot proposes weekly updates to the lock (grouped minor and patch updates) and monthly updates to GitHub Actions and the Docker base image. Merge them only when CI is green.
