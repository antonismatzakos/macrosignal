# Model card: recession-onset models (v0.3)

## Status

**Experimental. Not shown as a probability on the Overview.** The selected model failed the acceptance test that was registered before any model was fitted (see the protocol in `PLAN.md`, commit "Pre-register Phase 3 validation protocol"). The app stays in **monitoring-only mode**.

## Intended use

Research and education. The models show how far simple, point-in-time recession models could have warned of US recessions since 1985. They are **not** for investment decisions and they give no personalised advice.

## Target

`onset_h(t) = 1` if an NBER recession starts within h ∈ {6, 12} months after month-end t. Months that are themselves in recession are excluded. The outcome is scored against the latest NBER chronology.

## Data and features

FRED/ALFRED, taken point-in-time from the feature panel. Values are as published at each date wherever ALFRED vintages exist. Before a series' first vintage the values are revised data, released with a lag rule (see `docs/research.md` D-1/D-2).

| Feature | Source series |
|---|---|
| 10y–3m spread; months inverted in the last 24 | GS10, TB3MS |
| Real fed funds rate | FEDFUNDS, CPILFESL |
| Baa spread, and its 6-month change | BAA, GS10 |
| NFCI | NFCI |
| Real-time Sahm rule | SAHMREALTIME |
| Claims YoY %, payrolls 3m annualised %, industrial production YoY %, permits YoY % | ICSA, PAYEMS, INDPRO, PERMIT |

## Models

| Model | Notes |
|---|---|
| Event-rate baseline | The share of eligible training months that were followed by an onset |
| Yield-curve logit | Spread only, nearly unregularised. The Estrella–Mishkin baseline, fitted as a logit instead of a probit |
| Regularised logistic | All features, standardised within each training window; L2 strength C ∈ {0.01, 0.1, 1}, chosen on 1985–1999 |
| LightGBM | Depth 2, 4 leaves, 150 trees. Admitted only if it beats the logistic model on 1985–1999. It did not, for either horizon |

There is no class reweighting and no recalibration.

## Validation

- Expanding-window walk-forward, refitted each January. A training label is used only once it could have been known: t + h + 12 months, or after the NBER peak announcement.
- **Selection period** (forecast dates 1985–1999): contains **one** recession onset (1990).
- **Final test period** (2000 to the latest month with a known outcome): three onsets (2001, 2008, 2020). It was not used for any choice.

### Final-test results (run 2026-12-02, ALFRED vintages)

| h | Model | ROC-AUC | PR-AUC | Brier | Brier skill vs event rate | Onsets detected |
|---|---|---|---|---|---|---|
| 6 | Event rate | 0.35 | 0.06 | 0.060 | 0 | – |
| 6 | Yield-curve logit | 0.82 | 0.15 | 0.094 | −0.58 | 3/3 |
| 6 | **Logistic C=0.1 (selected)** | 0.76 | 0.12 | 0.112 | **−0.87** | 2/3 (missed 2020) |
| 6 | LightGBM (not admitted) | 0.80 | 0.14 | 0.114 | −0.91 | 3/3 |
| 12 | Event rate | 0.34 | 0.12 | 0.115 | 0 | – |
| 12 | Yield-curve logit | 0.86 | 0.32 | 0.143 | −0.24 | 3/3 |
| 12 | **Logistic C=0.1 (selected)** | 0.79 | 0.24 | 0.206 | **−0.79** | 2/3 (missed 2020) |
| 12 | LightGBM (not admitted) | 0.80 | 0.25 | 0.185 | −0.60 | 2/3 |

The composite risk score, used as a ranking signal for the same target, has a test ROC-AUC of 0.81 at 6 months and 0.79 at 12 months.

**Reading the results.**

- The models **rank** months reasonably well (AUC around 0.76–0.86).
- Their **probabilities are badly overconfident** out of sample, so every model loses to the constant event rate on Brier score.
- Two episodes drive this:
  - The 2022–2025 yield-curve inversion, which was followed by no recession up to the latest data. The 12-month probability was near 1.0 for most of 2023–2024.
  - The months after the 2020 recession. Extreme Sahm-rule and claims readings were extrapolated to probabilities near 1.0.
- COVID-19 (an exogenous shock) is missed by the multivariate models. The yield-curve logit "detects" it only because the curve inverted in 2019 for unrelated reasons.

**Acceptance (pre-registered):** Brier skill > 0 and at least 2 of 3 onsets detected. **Failed at both horizons.**

## Limitations

- Very few independent events: 7 onsets in the training history and only 1 in the selection period. Choices made on one event are fragile, and no confidence interval would be meaningful.
- Values before each series' first vintage are revised data. NFCI before 2011 is the publisher's re-estimated history.
- Structural change (central bank behaviour, a lower neutral rate, pandemic dynamics) means past relationships may not hold.
- These are statistical associations, not causal effects.

## Possible improvements (would need a new pre-registered protocol)

- Recalibrate, for example by shrinking the probabilities toward the event rate.
- Treat post-recession months separately.
- Use term-spread measures that adjust for the term premium.
- Use a probit with an autoregressive term.
- Pool data across countries to get more events, as in the BIS/ECB literature.
