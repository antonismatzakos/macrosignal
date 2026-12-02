# MacroSignal plan

Living plan. Status markers: ✅ done, 🟡 in progress, ⬜ not started, ⛔ blocked.

## Design decisions

| # | Decision | Why |
|---|---|---|
| D1 | Python package lives in `src/macrosignal/` (sub-packages `ingestion`, `validation`, `features`, `scoring`, `models`, `backtesting`, `reporting`) instead of bare `src/<pkg>` folders. | Makes the code installable/importable (`pip install -e .`) from the app, scripts, tests and CI without path hacks. |
| D2 | One long-format observation table with full metadata (indicator, observation date, availability date, vintage start/end, retrieval time, source, unit, frequency, synthetic flag). | Every downstream step can enforce "known at time t" with a single filter. |
| D3 | **Point-in-time by construction**: features are computed from a snapshot of what was available at each forecast date (`PointInTimeStore.snapshot(asof)`), never from the full revised series and then shifted. | Rules out look-ahead via revisions, centred windows, back-fill or misaligned joins. Expanding statistics are naturally limited to the past. |
| D4 | Monthly forecast grid (month-end). Daily/weekly inputs are averaged over the available days of the month at the snapshot date. | Matches recession-dating frequency; keeps the MVP simple. |
| D5 | Production provider = official FRED API (free key, supports ALFRED vintages). Keyless CSV download only as opt-in dev fallback (`MACROSIGNAL_ALLOW_CSV=1`). | FRED terms prohibit scraping; the API is the sanctioned route. |
| D6 | When vintages are not used, availability = period end (or start) + configured release lag, and the backtest is labelled **revised-data**. | Honest disclosure instead of implied real-time accuracy. |
| D7 | Indicator risk = how far the indicator is above its own historical median (expanding percentile, direction-adjusted): `risk = 100·max(0, 2p−1)`. Category = mean of indicator risks; composite = weighted mean of categories. | Transparent, unit-free, no fitted parameters; only "worse than usual" counts as risk. Experimental, validated in Phase 3. |
| D8 | Composite is flagged **unreliable** when category coverage < 4 of 5 active categories, indicator weight coverage < 70%, or a critical indicator is missing/stale. | No false confidence. |
| D9 | Raw / processed / features / scores layers as Parquet under `data/`, queried with DuckDB. `data/` is git-ignored. | Third-party copyrighted series must not be redistributed in the repo. |
| D10 | Synthetic demo data is generated only when no real data is available, and every page shows a banner while it is in use. | App works offline without passing off fake data. |
| D11 | Equity crash model (B) disabled until a licensed equity history is configured. Structural (BIS) category disabled until D-3. | Licensing/data availability (research §3.6, §3.7). |
| D12 | pip + `requirements.txt` (pinned lower bounds) with `pyproject.toml` for package metadata; no Poetry. | Streamlit Community Cloud installs from `requirements.txt` natively. |

## Phase 1 — Research and architecture ✅

- ✅ Inspect repository (was empty).
- ✅ Literature review and indicator dossiers → `docs/research.md` (with verification levels).
- ✅ Verify FRED coverage and licence badges live.
- ✅ Define targets (recession onset, equity crash, systemic stress) and scoring assumptions.
- ✅ This plan.

Acceptance: every MVP indicator has rationale, source, licence, coverage, lag, transform, timing and
false-positive notes; unverified claims are marked.

## Phase 2 — Functional MVP ✅ (pending review)

| Item | Acceptance criteria |
|---|---|
| Indicator registry (`config/indicators.yaml`) with 12 indicators across 5 active categories | Validated by Pydantic on load; unknown fields rejected. |
| Providers: FRED API (with vintages), FRED CSV (dev), synthetic | Retries with backoff, structured logs, schema validation, incremental append. |
| Storage layers + DuckDB access | Raw per-series Parquet, processed observation table, features, scores. |
| Point-in-time store | Unit tests prove future data / later revisions cannot change a past snapshot. |
| Features | Levels, changes, MA, expanding percentile and z-score, momentum, acceleration, threshold flags and durations; tested against hand calculations. |
| Risk score | 0–100 bounded, contributions sum to composite, reliability flags, bands. |
| Data health | Freshness, missing values, coverage, validation failures per indicator. |
| Dashboard | Overview, Indicators, Backtesting (Phase 3 placeholder + descriptive history), Explainability (contributions), Methodology, Data health; dark theme, Plotly, NBER shading. |
| Tests + CI | PyTest suite on synthetic fixtures; GitHub Actions test workflow. |

## Phase 3 — Quantitative validation ✅ (pending review)

- Recession-onset target (6m, 12m), excluding in-recession months, label availability using NBER announcement dates.
- Expanding-window walk-forward with purge gap = horizon; model selection period vs final evaluation period (proposed: select ≤ 1999, evaluate 2000–present; to be fixed before any results are viewed).
- Baselines: unconditional event rate; yield-curve-only probit/logit (Estrella–Mishkin style).
- Regularised logistic regression; LightGBM only if it beats the logistic model out of sample.
- Metrics: precision, recall, ROC-AUC, PR-AUC, Brier, calibration, false alarms, missed events, lead time, event-level detection; bootstrap-free honest reporting of the ~6 independent recessions.
- Validate or revise risk bands against historical score distribution.
- ✅ ALFRED vintage ingestion (done 2026-12-02 with the API key; see research D-1/D-2).

### Pre-registered protocol (written 2026-12-02, before any model was fitted or any result was seen)

- **Target.** `onset_h(t) = 1` if an NBER recession starts in months t+1 … t+h. Rows where month t is itself in recession are excluded. The truth used for scoring is the latest NBER chronology.
- **Label availability.** At refit date T, a training row t may be used only if t + h + 12 months ≤ T. A positive row may be used earlier, once its peak has been announced (the announcement dates are in `config/settings.yaml`). Peaks before 1980 are assumed to have been announced 12 months after the fact. The h-month gap also serves as the purge for overlapping horizons.
- **Features.** Only indicators with history back to about 1971 are used, so that the 1970s and 1980s events can be learned from. These are the yield curve (level and months inverted in the last 24), the real fed funds rate, the Baa spread (level and 6-month change), NFCI, Sahm, claims, payrolls, industrial production and permits. VIX, STLFSI4 and SLOOS start too late and are left out of the models. All features are point-in-time values taken from the feature panel.
- **Walk-forward.** Expanding window, refit every January, predictions for each month-end. The selection period has forecast dates 1985-01 to 1999-12. The final test period runs from 2000-01 to the last date whose outcome is known. Nothing in the final period is used for any choice.
- **Choices made on the selection period only.**
  - The logistic L2 strength C, from {0.01, 0.1, 1}, chosen by Brier score.
  - The alarm threshold for each model, set to maximise F1 on selection-period predictions.
  - Whether LightGBM is admitted: only if its selection-period Brier beats the selected logistic model.
- **No class reweighting.** Probabilities are kept unweighted so they stay interpretable. There is no post-hoc recalibration either: too few events.
- **Acceptance for showing a probability on the Overview, labelled "experimental".** The selected model must have, on the final test period, Brier skill > 0 against the event-rate baseline AND detect at least 2 of the 3 final-period recessions (2001, 2008, 2020) within its horizon. Otherwise the app stays monitoring-only.

### Phase 3 results (2026-12-02, ALFRED vintages; details in docs/model_card.md)

- The selected model, regularised logistic with C=0.1, was chosen on 1985–1999 for both horizons. LightGBM was **not admitted** because it did not beat the logistic model on the selection period.
- Final test (2000 onward):
  - 6m: ROC-AUC 0.79, Brier skill −0.79, 2 of 3 onsets detected (missed 2020). Test ends 2025-05.
  - 12m: ROC-AUC 0.83, Brier skill −0.46, 2 of 3 onsets detected (missed 2020). Test ends 2024-11.
- These figures follow an independent review that fixed three implementation errors against the protocol: a horizon-length purge before the selection/test split, test labels scored only once confirmed (same rule as training labels), and each onset counted in one period only. No choice changed; the first run gave AUC 0.76/0.79 and Brier skill −0.87/−0.79.
- **Acceptance failed at both horizons, so the app stays monitoring-only.** The models rank risk reasonably well but their probabilities are overconfident. The main causes are the 2022–2024 inversion that has not been followed by a recession, and the months after the 2020 recession.
- Risk bands, checked descriptively over all expansion months, show onset-within-12-months rates of Low 2%, Moderate 16% and Elevated 51% (counting only labels NBER has confirmed). High and Severe readings almost only occur during recessions (7 expansion months in total). The bands are kept as they are; re-tuning them on this table would be in-sample fitting.
- Equity crash model (B): still blocked on licensed data. Systemic stress (C): stays indicator-based.

## Phase 4 — Production readiness ✅ (2026-12-02)

- Scheduled refresh workflow (data) and separate retrain workflow (models). Since 2026-12-02 neither uploads data or model artefacts, so the repository can be public. Both ran end to end on GitHub Actions with the real key on 2026-12-02 (about 1.5 minutes each); the retrain reproduced the Phase 3 results exactly.
- `health --strict` fails a scheduled run when a critical series is stale or missing, the score is unreliable, or the data is synthetic; runs write a job summary (health table, latest score, acceptance verdict).
- Pinned dependency lock (`requirements.txt` from `requirements.in`), used by CI, Docker and Streamlit Cloud; Dependabot for pip, Actions and Docker.
- Dockerfile (non-root, `/data` volume, health check), built and started in CI.
- In-app data attribution (Methodology → Data sources), visitor toolbar mode.
- [docs/operations.md](docs/operations.md): deployment (Streamlit Cloud, Docker), secrets, alerts, runbook, public-release licence checklist. Model card and screenshots updated.

### Phase 2 results (2026-12-01, real FRED data via the CSV dev fallback, revised data + assumed lags)

- All 15 source series refreshed and validated. 42/42 tests pass and ruff is clean.
- Latest composite (2026-12-01): about 19 (Low, reliable).
- Descriptive check at the a-priori Elevated threshold of 40 (not tuned): 7 of the 8 recessions since 1970 were preceded by a crossing within 24 months. The COVID-19 recession (2020-03) was **missed**, as expected for an exogenous shock. 40 of 708 non-recession months were above 40 with no recession starting within 24 months. Most of these are months just after recessions ended, when the score is still elevated. In-sample, revised data, about 8 events: **not evidence of predictive skill**.

### Known issues / next steps

- Historical scores right after a recession stay elevated (post-trough), which inflates the false-alarm counts. Phase 3 targets exclude in-recession months, and the reporting should separate post-recession months.
- A full point-in-time rebuild takes about 50 seconds. Fine for batch, but slow for the first load on Streamlit Cloud.
- With ALFRED vintages (2026-12-02), the same descriptive check gives the same 7 of 8 recessions flagged, COVID-19 still missed, and **51** false-alarm months instead of 40. Revised data made the score look somewhat better than it would have been in real time.

## Phase 5 — Open-data default (2026-12-02)

Goal: the public deployment uses only public-domain series. The series whose FRED badge is "Copyrighted" and whose owners have not granted display permission (Moody's `BAA`, Chicago Fed `NFCI`, St. Louis Fed `STLFSI4`, Cboe `VIXCLS`) become an opt-in local source, off by default (`MACROSIGNAL_RESTRICTED_SOURCES=1` turns them on). `USREC` stays: it only requires citing NBER and the St. Louis Fed.

### Pre-registered substitution protocol (written 2026-12-02, before any substitute was computed or any result was seen)

- **Substitutes (all "Public Domain: Citation Requested" on FRED, checked 2026-12-02).** Parameters are fixed here and will not be changed after seeing results.
  - `CORP_SPREAD` = Treasury HQM 10-year corporate bond yield (`HQMCB10YR`, monthly, 1984–) minus `GS10`. Replaces `BAA_SPREAD` (credit, critical).
  - `FUNDING_SPREAD` = 3-month AA financial commercial paper (`CPF3M`, monthly, 1997–) minus `TB3MS`. Short-term funding stress, credit category.
  - `TSY_VOL` = standard deviation of daily changes in the 10-year Treasury yield (`DGS10`, 1962–) within each calendar month, in basis points, at least 10 trading days. Replaces `VIX` and `STLFSI4` in the market category.
  - `NFCI` has no single open replacement; its role in the systemic stress score is taken by the three series above.
  - Systemic stress score (open) = mean risk of `CORP_SPREAD`, `FUNDING_SPREAD`, `TSY_VOL`; the restricted mode keeps `NFCI`, `STLFSI4`, `BAA_SPREAD`, `VIX`.
- **Recession models.** Same protocol, choices and acceptance test as Phase 3, with the features that use restricted series removed (`BAA_SPREAD.signal`, `BAA_SPREAD.change_6m`, `NFCI.signal`). The open substitutes are **not** added to the models: they start in 1984 or later, and the Phase 3 rule keeps only features with history back to about 1971 so the 1970s and 1980s recessions can be learned from.
- **Comparison reported.** Both modes run on the same data download and code: (1) Phase 3 metrics for both feature sets; (2) the composite score's descriptive check at the a-priori threshold of 40 (recessions preceded by a crossing within 24 months, false-alarm months) and the band table; (3) correlation of the open and restricted composite and systemic stress scores. All differences are reported, whichever direction they go.

**Deviation from the pre-registration (2026-12-02, found by the second code review, before the PR merged).** The protocol named `HQMCB10YR`, which is the HQM 10-year *spot* rate. `GS10` is a *par* yield, so spot minus par adds a term that moves with the slope of the Treasury curve, not with credit risk. The intended measure (research §3.6b says "10-year par yield") is `HQMCB10YRP`, the HQM par yield, same source, licence and coverage. The code now uses `HQMCB10YRP`. Results for both are reported below; nothing else changed.

### Phase 5 results (2026-12-02; details in docs/model_card.md, "Open-data mode")

- Restricted mode reproduced the Phase 3 vintage results exactly (6m AUC 0.79 / BSS −0.79; 12m AUC 0.83 / BSS −0.46).
- Open mode, ALFRED vintages: the yield-curve logit was selected at both horizons (the multivariate logistic did worse on 1985–1999 without the Baa spread and NFCI). Test: 6m AUC 0.82 / BSS −0.62, 12m AUC 0.87 / BSS −0.12, 3 of 3 onsets. **Acceptance still fails**, so the app stays monitoring-only. The better test figures come from a different model being selected, not from better data.
- Composite (revised data, same download, HQM par yield): correlation 0.90 with the restricted composite. At 40, 7 of 8 recessions flagged as in restricted mode (2020 missed), 45 false-alarm months instead of 40. With the registered spot rate it was 6 of 8 (1990 missed, peak 39.0). Systemic stress: correlation 0.59; where both are reliable (2002 on), lower in equity-led stress (2011, 2020) and higher in rate shocks (2022, 2023). Models are unaffected by the spot/par change (the spread is not a model feature); the open vintage rerun after the change gave identical model figures.

## Open blockers

| ID | Blocker | Owner |
|---|---|---|
| B2 | Resolved for the public deployment by the open-data default. Permission is needed only if the copyrighted series should be shown publicly (research L-1, L-2). | Antonis |
| B3 | Licensed equity index history for Model B (research L-3). | Antonis |
