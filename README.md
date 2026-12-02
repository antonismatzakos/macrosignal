# MacroSignal

**A transparent, point-in-time financial crisis early warning platform for the United States.**

MacroSignal collects official macro-financial data, rebuilds what was actually known at each date in the past, and turns it into an explainable composite risk score, a systemic stress score and an interactive Streamlit dashboard. It treats **recessions**, **equity crashes** and **banking crises** as three separate events.

> **Status: v0.4, monitoring-only.** Phase 3 recession-onset models were backtested under a pre-registered protocol and failed its out-of-sample acceptance test (see [docs/model_card.md](docs/model_card.md)), so the app shows no recession or crash probabilities. The composite score is a relative risk index (0–100), **not a probability**. See [PLAN.md](PLAN.md).

![Overview](docs/images/overview.png)

## What it does

- **12 indicators in 5 categories**: monetary conditions, credit and financial conditions, labour market, real economy and market stress, all from official sources via FRED. A structural category (BIS credit gap and debt service ratio) is planned. The reasoning, sources, licences, lags and false positives for each indicator are in [docs/research.md](docs/research.md).
- **Point-in-time data**: every observation has an availability date, taken either from ALFRED vintages or from an explicit release-lag rule. Features at date *t* are computed only from data published by *t*. Tests check this by corrupting data published after *t* and confirming the features at *t* do not change.
- **Explainable score**: indicator risk = how far the current reading sits above its own historical median. Category and composite scores are weighted means, and the contributions add up exactly to the composite. If coverage is too low, or a critical input is stale, the score is flagged *unreliable*.
- **Dashboard**: six pages (Overview, Indicators, Historical backtesting, Explainability, Methodology, Data health) in dark mode, using Plotly with NBER recession shading.
- **Offline-safe**: with no API key or no network, the app runs on **clearly labelled synthetic demo data**.

| Indicators | Historical check |
|---|---|
| ![Indicators](docs/images/indicators.png) | ![Backtesting](docs/images/backtesting_models.png) |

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

- **Streamlit Community Cloud:** main file `app/streamlit_app.py`, Python 3.12, and the secrets `FRED_API_KEY` and `MACROSIGNAL_VINTAGES = "1"`.
- **Docker:** `docker build -t macrosignal . && docker run -p 8501:8501 -e FRED_API_KEY=... -e MACROSIGNAL_VINTAGES=1 -v macrosignal-data:/data macrosignal`.
- **Scheduled jobs:** a weekday data refresh and a monthly model retrain run on GitHub Actions. Both fail loudly (`python -m macrosignal health --strict`) when critical data is stale or the score is unreliable, and write a summary to the run page.

[docs/operations.md](docs/operations.md) covers secrets, deployment, health checks, alerts, a runbook and the **public-release checklist**. Keep the app private until that checklist is complete.

![Data health](docs/images/data_health.png)

## Data attribution and licensing

The data comes from **FRED®, Federal Reserve Bank of St. Louis**, and the original owners listed below. Use is subject to the [FRED Terms of Use](https://fred.stlouisfed.org/legal/) and to each owner's terms. Licence status as shown on FRED on 2026-12-01:

| Source | Series | FRED licence badge |
|---|---|---|
| Board of Governors (H.15, G.17, SLOOS) | GS10, TB3MS, FEDFUNDS, INDPRO, DRTSCILM | Public Domain: Citation Requested |
| BLS, U.S. ETA, Census/HUD | CPILFESL, PAYEMS, ICSA, PERMIT | Public Domain: Citation Requested |
| Claudia Sahm | SAHMREALTIME | Public Domain: Citation Requested |
| Moody's | BAA | Copyrighted: Moody's proprietary information. Citation required, and commercial use needs permission |
| Federal Reserve Bank of Chicago | NFCI | Copyrighted: Citation Required |
| Federal Reserve Bank of St. Louis | STLFSI4, USREC (NBER dates) | Copyrighted: Citation Required |
| Cboe | VIXCLS | Copyrighted: Citation Required |

These are deliberately not used: ICE BofA HY OAS and the S&P 500 (reproduction needs the owner's permission), and University of Michigan sentiment. Raw data is never committed to this repository.

**Public-release checklist:** confirm display rights for the copyrighted series (research §6, L-1/L-2), keep `data/` out of git, and keep this attribution visible.

## Limitations

- Monitoring-only. The recession models rank risk reasonably well out of sample (ROC-AUC 0.79–0.87), but their probabilities lost to a constant base rate on Brier score, so they are not shown as probabilities.
- Without vintages, the history is a revised-data reconstruction that uses assumed release lags. NFCI and STLFSI4 are re-estimated by their publishers every week.
- There have been about 8 recessions since 1960, so any performance figure is statistically fragile.
- Equity-crash modelling is disabled until a licensed long equity index history is available.

## Disclaimer

MacroSignal is a research and educational tool. It is **not investment advice** and does not make personalised recommendations. Financial crises cannot be predicted with certainty, and past relationships between indicators and crises may not hold in the future.

## License

Code: [MIT](LICENSE). Data: see the attribution section above.
