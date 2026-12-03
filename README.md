# MacroSignal

**A transparent, point-in-time financial crisis early warning platform for the United States.**

MacroSignal collects official macro-financial data, rebuilds what was actually known at each date in the past, and turns it into an explainable composite risk score, a systemic stress score and an interactive Streamlit dashboard. It treats **recessions**, **equity crashes** and **banking crises** as three separate events.

> **Status: v0.5, monitoring-only, public-domain data by default.** Phase 3 recession-onset models were backtested under a pre-registered protocol and failed its out-of-sample acceptance test (see [docs/model_card.md](docs/model_card.md)), so the app shows no recession or crash probabilities; the open-data rerun (Phase 5) also fails it. The composite score is a relative risk index (0–100), **not a probability**. See [PLAN.md](PLAN.md).

![Overview](docs/images/overview.png)

## What it does

- **11 indicators in 5 categories**: monetary conditions, credit and financial conditions, labour market, real economy and market stress, all from **public-domain** official sources via FRED (open-data mode, the default). Copyrighted series (Moody's Baa, Chicago Fed NFCI, St. Louis Fed STLFSI4, Cboe VIX) are an opt-in local option (`MACROSIGNAL_RESTRICTED_SOURCES=1`), off in public deployments; see [docs/methodology.md](docs/methodology.md#indicators) for the substitutes and what they change. A structural category (BIS credit gap and debt service ratio) is planned. The reasoning, sources, licences, lags and false positives for each indicator are in [docs/research.md](docs/research.md).
- **Point-in-time data**: every observation has an availability date, taken either from ALFRED vintages or from an explicit release-lag rule. Features at date *t* are computed only from data published by *t*. Tests check this by corrupting data published after *t* and confirming the features at *t* do not change.
- **Explainable score**: indicator risk = how far the current reading sits above its own historical median. Category and composite scores are weighted means, and the contributions add up exactly to the composite. If coverage is too low, or a critical input is stale, the score is flagged *unreliable*.
- **Dashboard**: six pages (Overview, Indicators, Historical backtesting, Explainability, Methodology, Data health) in dark mode, using Plotly with NBER recession shading.
- **Offline-safe**: with no API key or no network, the app runs on **clearly labelled synthetic demo data**.

| Indicators | Historical check |
|---|---|
| ![Indicators](docs/images/indicators.png) | ![Backtesting](docs/images/backtesting_models.png) |

Screenshots: open-data mode, taken 3 December 2026 from a keyless run on the latest revised FRED data (`MACROSIGNAL_ALLOW_CSV=1`), so the backtest figures differ from the vintage-based results in the [model card](docs/model_card.md).

## Quick start

```bash
git clone https://github.com/antonismatzakos/macrosignal && cd macrosignal
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt && pip install -e . --no-deps   # pinned versions (requirements.txt is a lock)

# real data: free key from https://fredaccount.stlouisfed.org/apikeys
export FRED_API_KEY=...            # never commit it
export MACROSIGNAL_VINTAGES=1      # optional: full ALFRED real-time vintages
python -m macrosignal all          # refresh -> validate -> features -> scores -> backtest
python -m macrosignal health

streamlit run app/streamlit_app.py
```

Without a key, either `python -m macrosignal all --synthetic` or just starting the app gives you labelled demo data. `MACROSIGNAL_ALLOW_CSV=1` turns on a keyless fallback that downloads FRED's public CSVs. It is meant for development only, because FRED's terms favour the API for automated access.

Run the tests with `pytest`. They use synthetic fixtures and no network.

## Repository layout

```
app/                Streamlit dashboard (streamlit_app.py, views/, state.py, ui.py)
src/macrosignal/    package: ingestion/ validation/ features/ scoring/ reporting/ models/ backtesting/
config/             indicators.yaml (registry), settings.yaml (bands, staleness, NBER announcement dates)
data/               runtime Parquet layers (git-ignored)
docs/               research.md, methodology.md, architecture.md, model_card.md, operations.md, images/
tests/              PyTest suite (synthetic fixtures)
.github/workflows/  ci.yml (lint + tests), refresh.yml (daily data refresh), retrain.yml (monthly backtest + refit)
```

See [docs/architecture.md](docs/architecture.md) for the data flow and design decisions.

## Deploying and operating

- **Streamlit Community Cloud (free, `*.streamlit.app`):** main file `app/streamlit_app.py`, Python 3.12, and the secrets `FRED_API_KEY`, `MACROSIGNAL_VINTAGES = "1"` and `MACROSIGNAL_PUBLIC = "1"` (keeps the copyrighted series off). Step by step in [docs/operations.md](docs/operations.md#streamlit-community-cloud).
- **Docker:** `docker build -t macrosignal . && docker run -p 8501:8501 -e FRED_API_KEY=... -e MACROSIGNAL_VINTAGES=1 -v macrosignal-data:/data macrosignal`.
- **Scheduled jobs:** a weekday data refresh and a monthly model retrain run on GitHub Actions. Both fail loudly (`python -m macrosignal health --strict`) when critical data is stale or the score is unreliable, and write a summary to the run page.

[docs/operations.md](docs/operations.md) covers secrets, deployment, health checks, alerts, a runbook and the **public-release checklist**. Check that list before each public release.

![Data health](docs/images/data_health.png)

## Data attribution and licensing

The data comes from **FRED®, Federal Reserve Bank of St. Louis**, and the original owners listed below. Use is subject to the [FRED Terms of Use](https://fred.stlouisfed.org/legal/) and to each owner's terms. Licence status as shown on FRED (checked 2026-12-01 and 2026-12-02):

| Source | Series | FRED licence badge | Used |
|---|---|---|---|
| Board of Governors (H.15, G.17, SLOOS, Commercial Paper) | GS10, DGS10, TB3MS, FEDFUNDS, INDPRO, DRTSCILM, CPF3M | Public Domain: Citation Requested | always |
| U.S. Department of the Treasury (HQM Corporate Bond Yield Curve) | HQMCB10YRP | Public Domain: Citation Requested | always |
| BLS, U.S. ETA, Census/HUD | CPILFESL, PAYEMS, ICSA, PERMIT | Public Domain: Citation Requested | always |
| Claudia Sahm | SAHMREALTIME | Public Domain: Citation Requested | always |
| NBER, via the Federal Reserve Bank of St. Louis | USREC | Copyrighted: Citation Required | always, with citation below |
| Moody's | BAA | Copyrighted: Moody's proprietary information | local restricted mode only |
| Federal Reserve Bank of Chicago | NFCI | Copyrighted: Citation Required | local restricted mode only |
| Federal Reserve Bank of St. Louis | STLFSI4 | Copyrighted: Citation Required | local restricted mode only |
| Cboe | VIXCLS | Copyrighted: Citation Required | local restricted mode only |

**Recession dates:** National Bureau of Economic Research, *US Business Cycle Expansions and Contractions*, https://www.nber.org/research/business-cycle-dating; retrieved as `USREC` from FRED, Federal Reserve Bank of St. Louis.

These are deliberately not used: ICE BofA HY OAS and the S&P 500 (reproduction needs the owner's permission), and University of Michigan sentiment. Raw data is never committed to this repository.

**Public-release checklist:** run in open-data mode (the default), keep `data/` out of git, and keep this attribution visible. See [docs/operations.md](docs/operations.md#6-public-release-checklist).

## Limitations

- Monitoring-only. The recession models rank risk reasonably well out of sample (ROC-AUC 0.79–0.87), but their probabilities lost to a constant base rate on Brier score, so they are not shown as probabilities.
- Without vintages, the history is a revised-data reconstruction that uses assumed release lags. In restricted mode, NFCI and STLFSI4 are re-estimated by their publishers every week.
- The open-data substitutes are cruder than the copyrighted series they replace (shorter history, high-grade instead of Baa spreads, bond rather than equity volatility). Measured differences are in the model card.
- There have been about 8 recessions since 1960, so any performance figure is statistically fragile.
- Equity-crash modelling is disabled until a licensed long equity index history is available.

## Disclaimer

MacroSignal is a research and educational tool. It is **not investment advice** and does not make personalised recommendations. Financial crises cannot be predicted with certainty, and past relationships between indicators and crises may not hold in the future.

## License

Code: [MIT](LICENSE). Data: see the attribution section above.
