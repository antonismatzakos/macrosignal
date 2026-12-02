# MacroSignal research review

Status: Phase 1 review, written 2026-12-01. This document records what the indicator choices in
`config/indicators.yaml` rest on, what was verified and how, and what remains open.

## 0. How this review was verified (read first)

The review was produced in a cloud session with restricted network access. Verification levels:

| Level | Meaning | Applies to |
|---|---|---|
| **V1 – verified live** | Downloaded or read directly from the official source during this session (2026-12-01). | FRED series coverage (first/last observation, row counts), FRED licence badges and copyright notes on each series page, FRED Terms of Use summary, FRED API `series/observations` parameters (`realtime_start`, `realtime_end`, `vintage_dates`, `output_type`), ALFRED keyless vintage download (`alfredgraph.csv?id=...&vintage_date=...`), NBER Business Cycle Dating Committee announcement dates. |
| **V2 – bibliographic check** | Title, authors, venue, volume/pages confirmed via web search results pointing to RePEc/IDEAS, NBER, BIS, IMF, Fed or journal pages. The paper text itself was **not** re-read in this session. | All academic references in section 2. |
| **V3 – unverified** | From the author's prior knowledge of the literature and of agency release practice. Treat as an assumption to be checked. | Summaries of *findings* of the papers below, typical publication lags, revision behaviour of composite indices, BIS terms of use (bis.org was not reachable from the session), CAPE/Shiller data terms. |

Every claim about what a paper *found* is level V3 unless stated otherwise. Before public release
the summaries in section 2 should be checked against the papers (tracked in `PLAN.md`, item R-1).

## 1. Event definitions: three different things

MacroSignal never treats these as interchangeable.

| Event | Definition used | Label source | Notes |
|---|---|---|---|
| **Economic recession** | NBER business-cycle contraction, peak month exclusive to trough month inclusive. A *recession onset* is the first month after an NBER peak. | NBER chronology via FRED `USREC` (monthly, 1854–present, V1) plus NBER announcement dates (V1, below). | Labels are known only after NBER announces them (lag 4–21 months, see 1.1). |
| **Equity market crash** | Decline of at least X% (default 20%) from the index level on the forecast date to the lowest close within the horizon (3 or 6 months). | Requires a legally usable long equity index history. **Not available under clear terms in the MVP** (see 3.6). | Model B is deferred until a licensed source is configured. |
| **Systemic banking crisis** | Laeven–Valencia definition (significant signs of financial distress in the banking system and significant policy intervention). | Laeven & Valencia (2018/2020) database (V2). For the US it records very few events (1988 and 2007 are commonly cited, V3), far too few to calibrate a probability. | MVP shows an *indicator-based systemic stress score*, explicitly not a probability. |

### 1.1 NBER announcement dates (V1)

Read from <https://www.nber.org/research/business-cycle-dating/business-cycle-dating-committee-announcements> on 2026-12-01.

| Turning point | Type | Announced | Lag (approx.) |
|---|---|---|---|
| 1980-01 | Peak | 1980-06-03 | 5 months |
| 1980-07 | Trough | 1981-07-08 | 12 months |
| 1981-07 | Peak | 1982-01-06 | 6 months |
| 1982-11 | Trough | 1983-07-08 | 8 months |
| 1990-07 | Peak | 1991-04-25 | 9 months |
| 1991-03 | Trough | 1992-12-22 | 21 months |
| 2001-03 | Peak | 2001-11-26 | 8 months |
| 2001-11 | Trough | 2003-07-17 | 20 months |
| 2007-12 | Peak | 2008-12-01 | 12 months |
| 2009-06 | Trough | 2010-09-20 | 15 months |
| 2020-02 | Peak | 2020-06-08 | 4 months |
| 2020-04 | Trough | 2021-07-19 | 15 months |

Consequence for backtesting (Phase 3): a training row for forecast date *t* may only use a recession
label if that label was announced by *t*. Before 1980 the committee did not publish dated
announcements on this page; for those cycles a conservative assumed lag (12 months after the turning
point) will be used and disclosed.

## 2. Literature review

### 2.1 Yield curve and recessions

- **Estrella, A. & Hardouvelis, G. (1991).** "The Term Structure as a Predictor of Real Economic
  Activity." *Journal of Finance* 46(2), 555–576. (V2)
- **Estrella, A. & Mishkin, F. (1998).** "Predicting U.S. Recessions: Financial Variables as Leading
  Indicators." *Review of Economics and Statistics* 80(1), 45–61. NBER WP 5379. (V2)
- **Estrella, A. & Trubin, M. (2006).** "The Yield Curve as a Leading Indicator: Some Practical
  Issues." FRBNY *Current Issues in Economics and Finance* 12(5). (V2)
- **Engstrom, E. & Sharpe, S. (2018).** "(Don't Fear) The Yield Curve." FEDS Notes, Board of
  Governors, 28 June 2018. (V2) Related FEDS Note, 1 March 2018: "Predicting Recession
  Probabilities Using the Slope of the Yield Curve." (V2)

Findings (V3): the 10-year minus 3-month Treasury spread is the single most robust financial
predictor of US recessions 2–6 quarters ahead in a probit framework; adding other financial
variables improves in-sample fit at short horizons but adds little out of sample at 4+ quarters.
Estrella & Trubin recommend the 10y–3m spread, monthly averages, and caution that the
threshold for "signal" is a modelling choice; inversion has preceded each recession since the late
1960s with lead times varying roughly 6–24 months, and there have been episodes of inversion
without a following recession within a year (1966 is the classic false positive; the 2022–2024
inversion is a recent case whose outcome is part of the out-of-sample record). Engstrom & Sharpe
argue the near-term forward spread is more informative than long-term spreads.

**Design implications:** use the 10y–3m spread as the anchor monetary indicator and the
yield-curve-only probit as the mandatory Phase 3 baseline. Track inversion duration and
re-steepening separately because historically the recession often begins after the curve has
started to re-steepen (V3). The 10y–2y spread is highly collinear with 10y–3m and is excluded from
the score to avoid double counting (shown for reference only, not in MVP).

### 2.2 Credit spreads, financial conditions and stress

- **Gilchrist, S. & Zakrajšek, E. (2012).** "Credit Spreads and Business Cycle Fluctuations."
  *American Economic Review* 102(4), 1692–1720. (V2)
- **Brave, S. & Butters, R. A. (2011).** "Monitoring financial stability: A financial conditions
  index approach." Chicago Fed *Economic Perspectives* 35(1). (V2)
- **Brave, S. & Butters, R. A. (2012).** "Diagnosing the Financial System: Financial Conditions and
  Financial Stress." *International Journal of Central Banking* 8(2). (V2)
- **Kliesen, K. & Smith, D. (2010).** St. Louis Fed Financial Stress Index, *Economic Synopses*
  2010 No. 2; STLFSI version 2.0 note (2020) and later version 4 (STLFSI4). (V2)

Findings (V3): corporate credit spreads, and especially the component not explained by default risk
(the excess bond premium), lead declines in activity. The NFCI is a dynamic factor index over 105
measures; positive values mean tighter-than-average conditions (this sign convention is documented
by the Chicago Fed, V3). The ANFCI removes the component explained by current economic conditions.
STLFSI4 is a principal-components index of 18 weekly series; zero is designed to be "normal".

**Caveat (important):** NFCI, ANFCI and STLFSI are **re-estimated each release**, so their entire
history changes. Latest-vintage values used in a backtest contain information not available at the
time. ALFRED holds vintages for these series (to be confirmed per series in Phase 3). Until then
they are flagged `revised_history: true` and their backtest contributions are disclosed as
optimistic.

### 2.3 Labour market

- **Sahm, C. (2019).** "Direct Stimulus Payments to Individuals." In *Recession Ready: Fiscal
  Policies to Stabilize the American Economy*, The Hamilton Project / Washington Center for
  Equitable Growth. (V2)

Findings (V3): the Sahm rule triggers when the 3-month moving average of the unemployment rate rises
0.5 percentage points or more above its minimum over the previous 12 months. FRED's
`SAHMREALTIME` is computed from real-time unemployment vintages, so it is natively point-in-time.
The 2024 trigger without an NBER recession (as of this writing) is a widely discussed false
positive/caveat, attributed to labour supply growth (V3). Initial claims are the timeliest labour
indicator (weekly) but noisy and affected by seasonal adjustment problems, holidays, storms and the
2020 pandemic surge.

### 2.4 Credit booms, structural vulnerabilities and banking crises

- **Borio, C. & Lowe, P. (2002).** "Asset prices, financial and monetary stability: exploring the
  nexus." BIS Working Paper 114. (V2)
- **Drehmann, M., Borio, C. & Tsatsaronis, K. (2011).** "Anchoring countercyclical capital buffers:
  the role of credit aggregates." *International Journal of Central Banking* 7(4); BIS WP 355. (V2)
- **Drehmann, M. & Juselius, M. (2014).** "Evaluating early warning indicators of banking crises:
  Satisfying policy requirements." *International Journal of Forecasting* 30(3), 759–780; BIS WP
  421. (V2)
- **Schularick, M. & Taylor, A. M. (2012).** "Credit Booms Gone Bust: Monetary Policy, Leverage
  Cycles, and Financial Crises, 1870–2008." *American Economic Review* 102(2), 1029–1061. (V2)
- **Reinhart, C. & Rogoff, K. (2009).** *This Time Is Different: Eight Centuries of Financial
  Folly.* Princeton University Press. (V3 – not re-checked this session)
- **Laeven, L. & Valencia, F. (2018).** "Systemic Banking Crises Revisited." IMF Working Paper
  18/206; published version in *IMF Economic Review* (2020). (V2)

Findings (V3): the credit-to-GDP gap (one-sided HP filter, λ = 400,000) and the debt service ratio
are among the best long-horizon early warning indicators of banking crises across countries; the
DSR works better at short horizons. Drehmann & Juselius evaluate indicators by AUROC and by the
timing/stability policymakers need. Schularick & Taylor show credit growth predicts financial
crises in long panels. These are **cross-country, low-frequency** results: the US alone offers one
or two events, so a US-only calibrated banking-crisis probability is not defensible.

**Design implications:** Structural vulnerabilities are a separate category, populated from BIS
statistics in a later release. The credit-to-GDP gap must be the BIS **one-sided** gap (a two-sided
filter would leak future data).

### 2.5 Equity market crashes

- **Mishkin, F. & White, E. (2002).** "U.S. Stock Market Crashes and Their Aftermath: Implications
  for Monetary Policy." NBER WP 8992. (V2)

Findings (V3): the paper documents US crashes (defined by 20% declines over set windows) and finds
that crashes accompanied by widening credit spreads (financial instability) had worse real
consequences than those without. This supports keeping market declines distinct from recessions
and monitoring credit conditions alongside market stress. Equity crash prediction at 3–6 month
horizons has weak predictability in the literature (V3); the default stance is monitoring-only.

## 3. Indicator dossiers

Coverage figures are V1 (downloaded 2026-12-01 from `fred.stlouisfed.org/graph/fredgraph.csv`).
Licence badge and copyright text are V1 (series pages on FRED). Lags are V3 approximations of the
release calendar; ALFRED `realtime_start` replaces them wherever vintages are used.

Licence badge meanings (FRED Terms of Use FAQ, V1): FRED data may be used for non-commercial,
educational and personal purposes; series with a copyright notice are owned by third parties and,
for anything other than personal use, permission must be obtained from the owner. FRED terms also
prohibit "data mining, scraping or extraction"; MacroSignal therefore uses the **official FRED API**
(free key) as its production provider and keeps the CSV download path only as an opt-in
development fallback.

### 3.1 Monetary conditions

| Field | 10y–3m term spread (`YC_10Y3M`) | Real fed funds rate (`REAL_FFR`) |
|---|---|---|
| Construction | `GS10 − TB3MS`, monthly averages | `FEDFUNDS − YoY% of CPILFESL` |
| Rationale | Expected policy path and term premium; inversion signals tight policy relative to expectations | Stance of policy relative to underlying inflation |
| Evidence | Strong (2.1) | Moderate; tight real policy precedes many recessions (V3) |
| Source | Board of Governors H.15 (GS10, TB3MS) | Board H.15 (FEDFUNDS); BLS CPI (CPILFESL) |
| Licence | Public Domain: Citation Requested (V1) | Public Domain: Citation Requested (V1) |
| Coverage | GS10 1953-04 → 2026-11; TB3MS 1934-01 → 2026-11 | FEDFUNDS 1954-07 →; CPILFESL 1957-01 → |
| Frequency / lag | Monthly; available ~1 day after month end | Monthly; CPI ~15 days after month end |
| Revisions | Not revised (market rates) | CPI SA factors revised annually (minor) |
| Transform | Level; months inverted in last 24m; re-steepening flag | Level; 12m change |
| Timing | Leading (6–24 months) | Leading |
| False positives | 1966; 1998 brief flattening; 2022–24 inversion under evaluation | Disinflation periods with high real rates and no recession |

Note: FRED's own `T10Y3M` (daily, from 1982) carries a "Copyrighted: Citation Required" badge
because it is a St. Louis Fed derived series (V1); building the spread from the public-domain
H.15 components is equivalent in concept and gives history back to 1953. TB3MS is a discount-basis
yield; the NY Fed model uses a bond-equivalent 3-month yield. The difference is small but is
documented as a deviation.

### 3.2 Credit and financial conditions

| Field | Baa–10y spread (`BAA_SPREAD`) | NFCI | STLFSI4 | SLOOS C&I tightening (`SLOOS_CI`) |
|---|---|---|---|---|
| Series | `BAA − GS10` (monthly) | `NFCI` (weekly) | `STLFSI4` (weekly) | `DRTSCILM` (quarterly) |
| Rationale | Default and risk premia, credit supply | Broad financial conditions | Financial market stress | Bank credit supply to firms |
| Source | Moody's via FRED; Board H.15 | Federal Reserve Bank of Chicago | Federal Reserve Bank of St. Louis | Board of Governors (SLOOS) |
| Licence (V1) | BAA: Moody's copyright notice; FRED badge on BAA10Y "Copyrighted: Citation Required"; notes say Moody's information is proprietary and licensed | Copyrighted: Citation Required | Copyrighted: Citation Required | Public Domain: Citation Requested |
| Coverage (V1) | BAA 1919 →; GS10 1953 → | 1971-01 → 2026-11 | 1993-12 → 2026-11 | 1990-04 → 2026-10 |
| Lag (V3) | ~1 day after month end | ~5 days after week end | ~7 days after week end | ~45 days after survey quarter start |
| Revisions | None | **Whole history re-estimated weekly** | **Re-estimated** | Rare |
| Transform | Level; 6m change (widening) | Level (0 = average) | Level (0 = normal) | Net % tightening level |
| Timing | Leading/coincident | Coincident/short leading | Coincident | Leading (2–4 quarters, V3) |
| False positives | 1998 LTCM, 2011, 2015–16 energy-led widening | 2011 euro stress | 2011, 2015–16 | 1998 tightening |

Excluded: **ICE BofA HY OAS (`BAMLH0A0HYM2`)**. FRED now returns only ~3 years
(first observation 2023-12-04, V1) and the notes state "Reproduction of this data in any form is
prohibited except with the prior written permission of ICE Data Indices" (V1). Unusable for history
and for public display without a licence.

Moody's caveat: the FRED notes for Baa series carry Moody's proprietary-information language.
MacroSignal uses it with citation for non-commercial research display; **commercial use requires
permission from Moody's** (blocker for any paid product, tracked as L-2).

### 3.3 Labour market

| Field | Sahm rule (`SAHM`) | Initial claims (`ICSA`) | Payrolls (`PAYEMS`) |
|---|---|---|---|
| Series | `SAHMREALTIME` | `ICSA` | `PAYEMS` |
| Source / licence (V1) | Claudia Sahm via FRED; Public Domain: Citation Requested | US ETA (DOL); Public Domain | BLS; Public Domain |
| Coverage (V1) | 1959-12 → 2026-10 | 1967-01 → 2026-11 | 1939-01 → 2026-10 |
| Lag (V3) | Employment Situation, ~first Friday after month (≤10 days; longer in shutdowns) | Thursday after week ending Saturday (~5 days) | same as Sahm |
| Revisions | Real-time by construction | Revised one week later; SA factors annually | Revised twice monthly + annual benchmark (large) |
| Transform | Level; threshold 0.5 pp (source-supported) | 4-week avg, YoY % change | 3m annualised growth |
| Timing | Coincident / early recession | Leading (short) | Coincident |
| False positives | 2024 trigger | Hurricanes, holidays, 2020 policy effects | Strikes, census hiring |

### 3.4 Real economy

| Field | Industrial production (`INDPRO`) | Building permits (`PERMIT`) |
|---|---|---|
| Source / licence (V1) | Board G.17; Public Domain | Census/HUD; Public Domain |
| Coverage (V1) | 1919-01 → 2026-10 | 1960-01 → 2026-10 |
| Lag (V3) | ~17 days after month end | ~18 days after month end |
| Revisions | Revised for several months + annual | Revised next month |
| Transform | YoY % change | YoY % change |
| Timing | Coincident | Leading |
| False positives | Manufacturing-only slowdowns (2015–16) | Housing-only corrections (2006 lead long; 2022) |

Not in MVP: real GDP (`GDPC1`, quarterly, too slow and heavily revised; kept for reference), real
consumer spending (`PCEC96` only from 2007-01 on FRED, V1 – too short), consumer sentiment
(`UMCSENT`, "Copyrighted: Citation Required", University of Michigan "Reprinted with permission",
V1 – excluded from public display pending permission).

### 3.5 Market stress

| Field | VIX (`VIX`) |
|---|---|
| Series | `VIXCLS` (daily) |
| Source / licence (V1) | Cboe; "Copyrighted: Citation Required", notes "Reprinted with permission" |
| Coverage (V1) | 1990-01-02 → 2026-11-30 |
| Lag | 1 day |
| Transform | Monthly average level |
| Timing | Coincident |
| False positives | 1998, 2011, 2015, 2018 Q4 spikes without recession |

Realised volatility and drawdowns need an equity index (3.6).

### 3.6 Equity index data (blocker for Model B)

- `SP500` on FRED: only 10 years (2016-12 → , V1) and notes: "Reproduction of S&P 500 in any form is
  prohibited except with the prior written permission of S&P Dow Jones Indices LLC" (V1).
- `NASDAQCOM`: from 1971 (V1), Nasdaq copyright; badge "Copyrighted: Pre-approval Required" (V1).
- `WILL5000IND`: no longer served by FRED (download returned HTML, V1).
- Shiller CAPE / long S&P data (Yale): terms not verified (V3).

**Decision:** Model B and equity drawdown display are disabled by default. The provider interface
accepts a user-supplied, locally licensed CSV (`MACROSIGNAL_EQUITY_CSV`), never committed or
redistributed. Realised volatility is postponed with it.

### 3.6b Public-domain substitutes for the copyrighted series (V1, 2026-12-02)

Checked on each FRED series page on 2026-12-02: every series below carries the badge "Public Domain: Citation Requested". First and last observations from `fredgraph.csv` the same day.

| Substitute | Series | Coverage | Replaces | What it captures, and what it misses |
|---|---|---|---|---|
| `CORP_SPREAD` | `HQMCB10YRP` (U.S. Treasury, HQM Corporate Bond Yield Curve, 10-year par yield) minus `GS10` | 1984-01 → 2026-10, monthly | Moody's Baa – 10y | Yield premium on high-quality (A to AAA) corporate bonds, so the default-risk premium is smaller and less cyclical than Baa. ALFRED vintages show the June–October 2026 values first published 3–8 days after month end; the lag rule conservatively uses 21 days. |
| `FUNDING_SPREAD` | `CPF3M` (Board of Governors, 3-month AA financial commercial paper) minus `TB3MS` | 1997-01 → 2026-11, monthly | part of NFCI / STLFSI4 (funding markets) | Short-term funding stress of financial firms (2007–08, March 2020). Too short for the recession models. |
| `TSY_VOL` | `DGS10` (H.15, daily 10-year constant-maturity yield): standard deviation of daily changes within each calendar month, in bp, at least 10 trading days | 1962-01 → present | VIX and STLFSI4 (volatility component) | Realised bond-market volatility. It is not equity volatility: it rises in rate shocks and flights to safety, and less in equity-led selloffs. No public-domain equity index long enough exists (§3.6). |

Rejected candidates: `BAA10Y`, `AAA` (Moody's, copyrighted), the TED spread and LIBOR-based spreads (ICE, licensed), ICE BofA option-adjusted spreads (licensed, §3.2), the Gilchrist–Zakrajšek excess bond premium (built from proprietary bond data; terms not checked), and the broad dollar index volatility (`DTWEXBGS` starts in 2006). Excluded from the substitute models (pre-registration, `PLAN.md` Phase 5) because their history starts after 1984: all three substitutes.

### 3.7 Structural vulnerabilities (BIS)

BIS credit-to-GDP gap (one-sided, quarterly) and private non-financial sector DSR (quarterly) are
the target series. `data.bis.org` is reachable but the SDMX endpoint path guessed in this session
returned 404; the correct dataflow keys must be read from the BIS data portal documentation.
BIS terms of permitted use for statistics exist at <https://www.bis.org/terms_statistics.htm>
(found via search, **not read**: V3). Category disabled in MVP (tracked D-3).

### 3.8 Labels

`USREC` (V1: 1854-12 → 2026-10; badge "Copyrighted: Citation Required" as a St. Louis Fed derived
series, underlying NBER chronology). Recession *onset* = first month with `USREC = 1` after a month
with `USREC = 0`.

## 4. Point-in-time data: what exists

- **ALFRED / FRED API** (V1 for parameters): `fred/series/observations` accepts `realtime_start`,
  `realtime_end`, `vintage_dates`, `output_type`. Requesting `realtime_start=1776-07-04` and
  `realtime_end=9999-12-31` returns every value with the period over which it was the published
  value, i.e. the full real-time panel. This needs a free API key.
- **Keyless ALFRED** (V1): `alfred.stlouisfed.org/graph/alfredgraph.csv?id=UNRATE&vintage_date=2008-06-30`
  returns the vintage as of that date. Useful for spot checks, not bulk use.
- Vintage history depth differs by series (many begin in the 1990s or later, V3). Before the first
  vintage, MacroSignal falls back to latest-revised data with a release-lag rule and flags the rows.

## 5. Scoring evidence and what is experimental

| Element | Basis |
|---|---|
| Yield curve inversion (spread < 0) | Source-supported (2.1) |
| Sahm rule ≥ 0.5 pp | Source-supported (2.3) |
| NFCI > 0 = tighter than average; STLFSI4 > 0 = above-normal stress | Index construction convention (V3) |
| Percentile-to-risk mapping, category weights, risk bands 0–20/…/80–100 | **Experimental** display conventions, to be validated in Phase 3 |
| VIX > 30, claims YoY > 20%, permits YoY < −20% | **Experimental** thresholds |

## 6. Open items

| ID | Item |
|---|---|
| R-1 | Re-read primary papers and confirm the V3 finding summaries in section 2. |
| L-1 | Resolved for the public deployment by the open-data default (Phase 5, 2026-12-02): NFCI, STLFSI4 and VIX are used only in local restricted mode. Permission from the Chicago Fed, St. Louis Fed and Cboe is still needed before showing them publicly. USREC needs only a citation of NBER and the St. Louis Fed, shown in the app and README. |
| L-2 | Same for Moody's Baa: local restricted mode only; permission needed before any public or commercial display. |
| L-3 | Licensed equity index history for Model B. |
| D-1 | ✅ Done 2026-12-02 (V1, FRED API): first ALFRED vintage per series is GS10/TB3MS/BAA/FEDFUNDS 1997-01-07, CPILFESL 1996-12-12, PERMIT 1999-08-17, ICSA 2009-05-28, DRTSCILM 2010-04-20, NFCI 2011-05-25, USREC 2011-06-01, SAHMREALTIME 2019-09-06 (real-time by construction anyway), STLFSI4 2022-11-10, PAYEMS 1955-05-06, INDPRO 1927-02-28. VIXCLS exceeds the API limit of 2,000 vintage dates per request and is not revised, so it uses the lag rule. |
| D-2 | ✅ Implemented: with `MACROSIGNAL_VINTAGES=1` availability comes from ALFRED `realtime_start`; observations older than a series' first vintage fall back to the lag rule (`lag_rule_previntage`) and carry the first vintage's (revised) value. NFCI before 2011 and STLFSI4 before 2022 therefore remain revised history. |
| D-3 | BIS SDMX keys and terms for credit gap / DSR. |
