# Methodology

## What MacroSignal measures

MacroSignal keeps three event types separate:

1. **Economic recession**: NBER business-cycle contractions.
2. **Equity market crash**: a fall of at least 20% (configurable) from the index level on the forecast date to a later low within 3 or 6 months.
3. **Systemic banking crisis**: severe banking-system distress with major policy intervention (Laeven–Valencia definition).

In the current release (v0.5) the platform is in **monitoring-only mode**. It publishes a transparent composite risk score and an indicator-based systemic stress score. Phase 3 recession-onset models were backtested under a pre-registered protocol. They failed its out-of-sample acceptance test, so no probability appears on the Overview. Full results are on the Historical backtesting page and in `docs/model_card.md`.

## Indicators

By default (**open-data mode**) there are 11 indicators in 5 active categories, all built from public-domain series. The evidence, sources, licences, lags and known false positives for each one are in the research review (`docs/research.md`; substitutes in §3.6b).

| Category | Indicators (open-data mode, default) | Restricted mode (`MACROSIGNAL_RESTRICTED_SOURCES=1`, local only) |
|---|---|---|
| Monetary conditions | 10y–3m Treasury spread; real fed funds rate | same |
| Credit & financial conditions | Treasury HQM corporate–10y spread; financial CP–T-bill funding spread; SLOOS C&I tightening | Moody's Baa–10y spread; Chicago Fed NFCI; SLOOS |
| Labour market | Real-time Sahm rule; initial claims (YoY); payrolls (3m annualised) | same |
| Real economy | Industrial production (YoY); building permits (YoY) | same |
| Market stress | 10-year Treasury realised volatility | VIX; St. Louis Fed Financial Stress Index |
| Structural vulnerabilities | *Disabled*: BIS credit gap / DSR not yet integrated | same |

**Why two modes.** Moody's (Baa yield), the Chicago Fed (NFCI), the St. Louis Fed (STLFSI4) and Cboe (VIX) mark their series as copyrighted on FRED, and no permission for public display has been obtained. A public deployment therefore uses only public-domain substitutes (pre-registered in `PLAN.md`, Phase 5). The restricted series can be switched on for private, local research; the app then warns that the deployment must not be published, and data or model results built in one mode are never shown in the other.

**What the substitutes lose.** The HQM spread covers A-to-AAA bonds, so it moves less than the Baa spread in credit stress, and it starts in 1984 instead of 1919. The funding spread starts in 1997. Treasury volatility measures bond-market stress, not equity-market fear, so it reacts less to equity-led shocks (2011, 2020) and more to rate shocks (2022, 2023). There is no public replacement for the breadth of NFCI (over 100 inputs). The measured effect on the score and the models is in "Open-data substitutes: measured effect" below.

Excluded on purpose: the 10y–2y spread (collinear with 10y–3m, so it would double count), ICE BofA high-yield OAS (FRED now serves only 3 years, and reproduction needs ICE's permission), S&P 500 (10 years on FRED, and reproduction needs permission), consumer sentiment (licence), and real GDP (quarterly and heavily revised).

## Point-in-time construction

Every observation is stored with its observation date, **availability date**, vintage window, retrieval time, source, unit and frequency.

- With the FRED API in vintage mode, the availability date is ALFRED's `realtime_start`, which is the date that value was actually published.
- Without vintages, the availability date is the end (or start) of the period plus an assumed release lag (see `config/indicators.yaml`). The backtest is then a **revised-data** backtest and is labelled as such.

For each month-end forecast date *t*, the system builds a **snapshot** that holds only rows with availability ≤ *t*, taking the latest published vintage of each observation. All features are computed from that snapshot alone. Windows only look backwards, and the expanding statistics use only history known at *t*. Nothing is ever back-filled. A missing month stays missing, so a YoY change that needs it is missing too.

## Features

For each indicator the system computes the level, 1/3/6/12-month changes, YoY % change, 3- and 12-month moving averages, 3-month momentum and acceleration, the expanding percentile and z-score, threshold breaches, the current breach run length, breach months in the last 24, and a "re-normalising after breach" flag (for example, re-steepening after a yield-curve inversion).

## Composite risk score (0–100)

1. For each indicator, take the **signal** (a level or a transformation) and compute its direction-adjusted expanding percentile *q* within its own history known at *t* (mid-rank). At least 60 months of history are required.
2. Indicator risk: **r = 100 × max(0, 2q − 1)**. A reading at or better than its historical median scores 0. The worst reading on record scores close to 100.
3. Category score = weighted mean of usable indicator risks. Composite = weighted mean of categories (equal weights by default).
4. Contributions are exact: the indicator contributions sum to the composite.

**Reliability.** The score is flagged *unreliable* if fewer than 4 of the 5 categories have usable data, if usable indicator weight is below 70%, or if a critical indicator (yield curve, Sahm, and the HQM corporate spread; in restricted mode the Baa spread and NFCI instead) is missing, stale, or lacks enough history. In open-data mode the HQM spread starts in 1984 and needs 60 months of history, so **every composite before 1989 is flagged unreliable** (in restricted mode the Baa spread is available from 1919). The early composite values are still computed and shown, from the remaining indicators.

**Bands** (Low < 20, Moderate < 40, Elevated < 60, High < 80, Severe ≤ 100) are provisional **display conventions**. They are not calibrated, and the score is **not a probability**.

**Thresholds.** Two kinds are shown, and they are labelled differently:
- *Source-supported*: yield-curve inversion, the Sahm rule at 0.5 pp, and (restricted mode) the NFCI/STLFSI4 zero lines.
- *Experimental*: claims +20% YoY, permits −20% YoY, and (restricted mode) VIX > 30.

## Systemic stress score

In open-data mode this is the mean risk of the HQM corporate spread, the commercial paper funding spread and Treasury realised volatility. It is marked reliable only when all three have usable data, which is the case from 2002 (the funding spread starts in 1997 and needs 60 months of history). In restricted mode it is the mean risk of NFCI, STLFSI4, the Baa spread and VIX. It is indicator-based and is **not** a calibrated banking-crisis probability. The US has too few systemic banking crises for that.

## Validation status and known limitations

- The recession-onset models failed the pre-registered acceptance test (overconfident probabilities, 2020 missed). Recession and crash probabilities are not shown on the Overview.
- Observations older than each series' first ALFRED vintage are revised data released with an assumed lag.
- In restricted mode, NFCI and STLFSI4 are re-estimated by their publishers every week, so their historical values include information from later dates. The open substitutes are market rates and are not re-estimated.
- Percentile scoring is relative to each series' own history. A structural shift, such as the post-2008 low-rate regime, changes what counts as "unusual".
- There have been about 8 recessions since 1960. Any performance statistic rests on very few independent events.
- Equity-crash modelling is disabled until a licensed long equity history is available.

## Recession-onset validation (Phase 3, implemented)

- Recession-onset targets at 6 and 12 months, estimated on non-recession months only.
- Labels are used only after their NBER announcement date.
- Expanding-window walk-forward evaluation, with a purge gap equal to the horizon.
- Model selection runs up to 1999. Final evaluation runs from 2000 to the present and is not used for tuning.
- Baselines (the event rate, and a yield-curve-only probit) are compared with regularised logistic regression and then LightGBM, which is used only if it is justified.
- Reported metrics: precision, recall, ROC-AUC, PR-AUC, Brier score, calibration, false alarms, missed events, lead time, and event-level detection.

## Disclaimer

MacroSignal is a research and monitoring tool. It does not provide investment advice. Financial crises cannot be predicted with certainty.
