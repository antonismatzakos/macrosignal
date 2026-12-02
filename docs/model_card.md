# Model card: recession-onset models (v0.5)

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
| Baa spread, and its 6-month change (restricted mode only) | BAA, GS10 |
| NFCI (restricted mode only) | NFCI |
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
- **Selection period** (forecast dates 1985–1999 whose whole horizon ends by December 1999): contains **one** recession onset (1990). Forecasts from the last h months of 1999 are **purged**: their labels depend on what happened in 2000, so they are used neither for choices nor for the final test.
- **Final test period** (2000 onward): three onsets (2001, 2008, 2020). It was not used for any choice. A month is scored only once its label is confirmed by the same rule as training labels (t + h + 12 months have passed, or the onset was announced), so the test ends 2025-05 at 6 months and 2024-11 at 12 months. Later months are "live" and unscored.
- Each recession onset is counted in exactly one period.

### Final-test results (run 2026-12-02, ALFRED vintages, after the review fixes)

| h | Model | ROC-AUC | PR-AUC | Brier | Brier skill vs event rate | Onsets detected |
|---|---|---|---|---|---|---|
| 6 | Event rate | 0.33 | 0.06 | 0.062 | 0 | – |
| 6 | Yield-curve logit | 0.82 | 0.16 | 0.098 | −0.57 | 3/3 |
| 6 | **Logistic C=0.1 (selected)** | 0.79 | 0.14 | 0.111 | **−0.79** | 2/3 (missed 2020) |
| 6 | LightGBM (not admitted) | 0.83 | 0.16 | 0.112 | −0.81 | 3/3 |
| 12 | Event rate | 0.33 | 0.12 | 0.119 | 0 | – |
| 12 | Yield-curve logit | 0.87 | 0.34 | 0.135 | −0.13 | 3/3 |
| 12 | **Logistic C=0.1 (selected)** | 0.83 | 0.29 | 0.174 | **−0.46** | 2/3 (missed 2020) |
| 12 | LightGBM (not admitted) | 0.84 | 0.30 | 0.154 | −0.29 | 2/3 |

The composite risk score, used as a ranking signal for the same target, has a test ROC-AUC of 0.82 at 6 months and 0.80 at 12 months.

**Review corrections (2026-12-02).** An independent code review found that the first run (a) let selection-period choices see labels decided by 2000 outcomes, (b) scored the latest ~12 months against NBER zeros that are not yet confirmed, and (c) could count an onset near the boundary in both periods. All three were implementation errors against the pre-registered protocol, not changes to it. After fixing them, every choice (C, LightGBM admission, selected model) is unchanged and acceptance still fails at both horizons. The first run's selected-model figures were AUC 0.76/0.79 and Brier skill −0.87/−0.79 at 6/12 months.

**Reading the results.**

- The models **rank** months reasonably well (AUC around 0.79–0.87).
- Their **probabilities are badly overconfident** out of sample, so every model loses to the constant event rate on Brier score.
- Two episodes drive this:
  - The 2022–2024 yield-curve inversion, which was followed by no recession within the confirmed test window. The 12-month probability was near 1.0 for most of 2023–2024.
  - The months after the 2020 recession. Extreme Sahm-rule and claims readings were extrapolated to probabilities near 1.0.
- COVID-19 (an exogenous shock) is missed by the multivariate models. The yield-curve logit "detects" it only because the curve inverted in 2019 for unrelated reasons.

**Acceptance (pre-registered):** Brier skill > 0 and at least 2 of 3 onsets detected. **Failed at both horizons.**

## Open-data mode (default since 2026-12-02)

The public deployment uses no copyrighted series (`PLAN.md` Phase 5, pre-registered before any substitute was computed). The models use the Phase 3 features **minus** the Baa spread (level and 6-month change) and NFCI. No substitute enters the models: the public-domain credit spread starts in 1984 and the funding spread in 1997, and the protocol keeps only features with history back to about 1971. Everything else in the protocol is unchanged. Both modes were rerun on 2026-12-02 with ALFRED vintages on GitHub Actions; the restricted run reproduced the Phase 3 figures exactly.

| Horizon | Mode | Selected on 1985–1999 | Test ROC-AUC | Brier skill | Onsets detected | Accepted |
|---|---|---|---|---|---|---|
| 6m | restricted (Phase 3) | logistic, C=0.1 | 0.79 | −0.79 | 2 of 3 | no |
| 6m | **open** | yield-curve logit | 0.82 | −0.62 | 3 of 3 | no |
| 12m | restricted (Phase 3) | logistic, C=0.1 | 0.83 | −0.46 | 2 of 3 | no |
| 12m | **open** | yield-curve logit | 0.87 | −0.12 | 3 of 3 | no |

**How to read this.** The open test figures look better, but that is not evidence that the open data is better. Without the Baa spread and NFCI, the multivariate logistic model did worse on the 1985–1999 selection period, so the protocol selected the simpler yield-curve baseline instead. That baseline happened to do better after 2000, partly because the curve inverted in 2019 for reasons unrelated to COVID-19 (see above). Both modes still fail acceptance (Brier skill below 0), so the app stays monitoring-only either way.

**Composite score (descriptive, revised data via the CSV fallback, 2026-12-02, same download for both modes).** The open and restricted composites correlate at 0.90 over 1960–2026 (mean absolute difference 6 points). Figures use the HQM par yield (see the deviation note in `PLAN.md`); with the spot rate that was first registered, the open composite missed 1990 as well (1989 peak 39.0), with the other figures nearly unchanged. At the a-priori threshold of 40:

| | Restricted | Open |
|---|---|---|
| Recessions since 1970 preceded by a crossing within 24 months | 7 of 8 (missed 2020) | 7 of 8 (missed 2020) |
| Expansion months ≥ 40 with no recession within 24 months | 40 | 45 |
| Onset-within-12-months rate, Elevated band | 57% | 41% |
| Onset-within-12-months rate, High band (few months) | 14% (7 months) | 75% (16 months) |
| Latest composite (ALFRED vintages, 2026-12-02) | 15 (Low) | 21 (Moderate) |

**Systemic stress score.** The open and restricted versions correlate at only 0.59, so they are different measures, not one measure with noise. Where both are marked reliable (from 2002 for the open version, 1995 for the restricted one), the open version reaches about the same peak in 2008 (96 vs 98), rises higher in rate-driven episodes (2022: 65 vs 43; 2023: 42 vs 25), and lower in equity-led ones (2011: 52 vs 67; March 2020: 63 vs 83). Values before 2002 rest on one or two of its three inputs and are not compared here.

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
