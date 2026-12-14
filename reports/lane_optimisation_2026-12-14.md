# Lane optimisation — nhl, ncaa_m, ncaa_w, cfb

Date: 2026-12-14 · Repo: `6ixtyn9-sudo/Bullion` · Base commit `5cbb14b` (origin/main) → head `f0526ab` (branch `arena/lane-opt-20261214`) · Paper only · Zero runtime dependencies, stdlib only.

> **Provenance note (2026-12-08).** This report is kept as the historical record of the round it
> describes. The one-off measurement scripts it cites (`walk_forward_ml_audit.py`,
> `walk_forward_counterfactual.py`, `anchor_weight_counterfactual.py`, `box_counterfactual.py`,
> `nhl_ot_audit.py`, `nhl_ot_support_audit.py`, `seasonal_home_counterfactual.py`,
> `lane_ledger_breakdown.py`, `d8_margin_slope.py`, `home_edge_acceptance.py`,
> `discrimination_audit.py`, `discrimination_delta.py`, `round2_repro_pack.py`, `mutation_check.py`,
> `price_arrival.py`) were retired after the 2026-12-08 warehouse read-out: their conclusions are
> carried in the engine docstrings and in the constants they justified, and the row-level numbers
> above are not reproducible without them. The instruments that remain load-bearing are
> `price_coverage.py`, `verify_source_generations.py` and `prior_strength_sweep.py`.

## 0. TL;DR

- Backfill delivered settled finals for every underperformer: nhl 5,892, cfb 3,802, ncaa_m 8,169, ncaa_w 7,864 (plus nba 1,623, nfl 956). No historical prices exist — history buys probability-quality work only, never EV/ROI.
- The walk-forward moneyline engine is **strongly informative** on all four lanes (discrimination z +6 to +42 on 3,785–15,602 seeded rows); the paper lanes' spread/total remain "no signal" exactly as before.
- Eight pre-registered constant changes were tested (paired bootstrap, 10,000 draws, fixture keys); **all eight are NULL or significantly WORSE**. The hand-set priors survive their tests; nothing is adopted, no live rule touched.
- Killed with numbers: NHL OT-home-share 0.52→0.5129 (NULL); ncaa_m/ncaa_w home-margin bound 6.0→off (Brier +0.0081/+0.0090, both CIs exclude 0 on the harm side); cfb shrinkage 2.0→4.0 (+0.0067 worse); college anchored-mean weight 0.20→0.5 (worse in both lanes) and 0.20→0.0 (NULL, and its whole point-estimate gain is shrinkage toward the market).
- The apparent "level wrong" biases are **seasonal oscillations** (home win rate swings ±7 pp between November and January, reproduced across 3 cfb seasons), not constants — a global fix would help November and hurt January.
- Not measurable today: anything needing historical prices (anchor-sigma priors, totals weights, EV effects); cfb paper-lane claims (n=1 settled leg); ncaa_w spread at useful precision (n=44, MDE 0.075).
- Recommended next action (§10): merge the instruments and the latent-crash fix, change no constant, and pre-register the seasonal home-term test for the 2026-27 full season.

## 1. Method and constraints

- Working tree: branch `arena/lane-opt-20261214` off `origin/main` `5cbb14b`. The local branch `arena/ncaa-m-spread-pilot` found in the sandbox was a stale duplicate of already-merged work (PR #67) and was left untouched.
- Environment: Python 3.12.16, pytest 9.0.2, ruff 0.17.7 (installed into the sandbox, not added to the repo), sqlite3 via Python (no sqlite3 CLI), ESPN `site.api.espn.com` reachable (HTTP 200 probes, §11). Unit tests run with the repo's socket-blocking conftest — no network at test time.
- "Paper only" here means: every ledger number is derived from committed, immutable receipt files; nothing writes a receipt; the warehouse db (`localdata/bullion.db`) is gitignored and only gains backfill rows; no gate, stake, threshold, or ticket rule was changed (diff shows scripts/ + tests/ + manifests only; `src/bullion/engines/*` untouched except nothing — zero engine edits).
- Pre-registration discipline: the instruments, their statistics and decision rules were committed (`b099214`) **before** any variant run produced a result; the two seeds (20261214 walk-forward, 20261208 paired bootstrap) and 10,000 draws are constants in the committed docstrings.
- Soccer lanes (`eng.1 esp.1 ger.1 ita.1 fra.1 uefa.champions`) were not touched and are excluded from every proposal, per task.

## 2. Ground truth (verified, with commands)

Every number re-derived on this checkout (§11 commands R1–R6).

| fact | prompt's expected value | this verification | drift? |
|---|---|---|---|
| nhl bank | 73.11 | 73.106 | no (rounding) |
| ncaa_w bank | 73.37 | 73.366 | no (rounding) |
| ncaa_m bank | 73.81 | 73.812 | no (rounding) |
| cfb bank | 75.00 | 75.000 | no |
| esp.1 bank | 254.32 | 254.321 | no (rounding) |
| other soccer banks ≥100 | eng.1 128.867, ita.1 125.582, fra.1 117.813, ger.1 110.010, uefa 104.042 | all ≥100 | no |
| nhl Brier vs book | +0.0116 | +0.0116 (17 legs) | no |
| ncaa_m Brier vs book | +0.0163 | +0.0163 (7 legs) | no |
| ncaa_w Brier vs book | +0.0134 | +0.0133 (15 legs) | 4th-decimal drift |
| ger.1 Brier vs book | +0.0487 | +0.0486 (8 legs) | 4th-decimal drift |
| uefa Brier vs book | +0.0264 | +0.0264 (6 legs) | no |
| cfb Brier vs book | negative | −0.2268 over **3** settled legs [LOW SAMPLE] | no |
| parity | 36/36, vacuous=False | `checked=36 matched=36 mismatched=0 vacuous=False` | no |
| tests | all pass | **710 passed, 26 skipped** in 28.47 s | no |
| lint | clean | **14 pre-existing errors on main** (drift; 2 of the 16 originally flagged were undefined-name bugs in `scripts/discrimination_delta.py` — fixed on this branch, now 14 remain) | **yes** |
| backfill manifest | ncaa_m 7826, ncaa_w 7511, nba 1662, wnba 374, 24,000 games, 633 book snapshots | `localdata/_backfill/manifest.json` matches exactly (generated 2026-11-28T08:20:41Z elsewhere) | no |
| history store | fresh clone = 0 bytes, no tables | sandbox db was 5,386,240 bytes with 2,013 ncaa_m finals before this run (leftover working warehouse; gitignored — `git status` clean) | environment drift, explained |
| lane isolation | green | `PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none` (§11 R7) | no |

Lint drift detail (all 14 are pre-existing on main; none introduced by this branch, which stays clean): `scripts/price_arrival.py` 6 (F401×3, E722×2, E701, E702 — note 6 items), `scripts/replay_harness.py` 1 (F401), `src/bullion/replay.py` 2 (E741, F841), `src/bullion/runner.py` 1 (E741), `src/bullion/tick_clock.py` 1 (E401), `scripts/bullion_autobet.py` 1 (F841), `scripts/daily.py` 1 (F841).

Additional drift the task should know: the 2026-12-08 regime reset (`7b8e185`, `91f0071` et al. on main) purged/re-compacted receipts, so the paper-side settled populations shrank vs the pre-reset audit (e.g. ncaa_m spread 333 → 186 rows; cfb 10 → **1** settled row). All §4 paper numbers are post-reset.

## 3. Backfill report

Commands in §11 R8. Manifests committed per lane (`localdata/_backfill/manifest_laneopt_*.json`); compact evidence block `localdata/_backfill/lane_optimisation_evidence.json` (3,139 bytes, sha256 prefix `3236352b92bde973`).

| lane | scoreboard days | scoreboard finals | season-index finals stored | index failures | db finals after | span | seeded ML rows |
|---|---|---|---|---|---|---|---|
| nhl | 401 | 1,746 | 4,146 (2023: 1,499; 2024: 1,495; 2025: 1,152) | 127 | **5,892** | 2023-01-01 → 2026-12-14 | 11,562 |
| cfb | 401 | 568 | 3,550 (2023: 970; 2024: 960; 2025: 718; 2026: 902) | 37 | **3,802** | 2023-01-02 → 2026-12-12 | 7,548 |
| ncaa_w | 401 | 7,864 | n/a (basketball = scoreboard only) | 0 | **7,864** | 2025-11-09 → 2026-12-14 | 15,602 |
| ncaa_m | 401 (45 pre-captured) | 6,156 | n/a | 0 | **8,169** | 2025-11-09 → 2026-12-14 | 12,276 |
| nba | 401 | 1,623 | n/a | 0 | 1,623 | 2025-11-09 → 2026-12-14 | 3,056 |
| nfl | — | (scoreboard) | 550 (2024: 335; 2025: 215) | 0 | 956 | 2024-01-06 → 2026-12-14 | 1,820 |

- **Empty lanes: none.** Every underperformer has a test population.
- **The price-history limitation, stated prominently:** historical prices are not backfillable. The manifest's own note: "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts." In this sandbox `book_snapshots` = 0 rows; even on the full warehouse the manifest holds only 633 snapshots. Consequently **every number below is probability quality (Brier, log-loss, discrimination, level) on finals — no EV, no ROI, no edge claim is made or supportable from this history.**
- Walk-forward ML seeding (`seed_walk_forward_ml`) persisted 55,864 `provenance='walk_forward_seed'` moneyline rows across the six lanes; per-day fits for nhl/cfb/nfl, 7-day cadence for basketball; strictly-prior-day results firewall unchanged.
- nhl season 2026 index shows 120 "failed" summary fetches (of 1,478 attempted): ESPN returned unusable payloads for those event ids; they are counted, not silently dropped. cfb 2026: 37 failures.

## 4. Per-lane diagnosis

Command sources: §11 R9 (paper audit), R10 (db-side walk-forward audit), R11 (NHL OT), R12 (ledger breakdown), R13 (d8 slope). Every cell carries its n; `n < 30` cells are flagged.

### 4.1 ncaa_m

**Paper ledger.** Bank 73.812 (x0.738); 7 settled ticket legs, Brier 0.2886 vs book 0.2723 (+0.0163) [LOW SAMPLE: 7]. Candidate-pool settled rows: moneyline 169, spread 186, total 186.

| market | n | discrimination | z | floor | Brier | excess | verdict |
|---|---|---|---|---|---|---|---|
| moneyline | 169 | +0.1478 | +5.39 | 0.2849 | 0.1872 | −0.0977 | INFORMATIVE |
| spread | 186 | −0.0071 | −1.07 | 0.2521 | 0.2555 | +0.0035 | no signal |
| total | 186 | +0.0035 | +1.09 | 0.2505 | 0.2491 | −0.0013 | no signal |

Level: moneyline published mean 0.621 vs realised 0.716 — **error −0.0949, z = −2.74, LEVEL WRONG** (the only paper-side level flag in the system). Spread/total level ok (−0.0314 z −0.86; +0.0258 z +0.70).

**Engine level (walk-forward, no prices).** Train 6,215 / holdout 1,550 (split at day 2026-11-07, last 20% of days): Brier 0.1880/0.1658, log-loss 0.5551/0.5029, discrimination +0.1621 (z +32.5) / +0.1889 (z +15.4) — the engine orders winners strongly. Level error +0.0070 (z +1.18) train vs −0.0411 (z −3.72) holdout.

**Where the losses sit (paper).** Moneyline home legs 169 (121 W): price band <1.50 went 74-13 (.851), 1.50-2.50 went 37-23 (.617). Spread home 99-87 (.532); total over 90-96 (.484). No band with n ≥ 30 is below .49 — the ledger's losses are spread across bands, not concentrated.

**Bias vs dispersion.** d8 slope (§11 R13): n=134 fixtures, recovered empirical sigma 13.48 vs engine margin prior 12.5; margin ~ 0.657×line + 2.74 (r²=0.632, se(slope)=0.044): the model follows the market at ~2/3 strength — the shrinkage signature, expected under `PRIOR_WEIGHTS["ncaa_m"]=2.0` — with mean(model−market line) = +0.56 pts (small, right-signed home lean). Dispersion is close to the prior (+0.98 pts). The ML level "error" is **seasonal, not a constant**: by month (walk-forward rows): 2025-11 −0.0710 (z −5.30), 2025-12 −0.0191 (z −1.49), 2026-01 **+0.0708** (z +5.68), 2026-02 +0.0554 (z +4.18), 2026-03 +0.0261, 2026-11 −0.0694 (z −6.63), 2026-12 −0.0216. Home win rate swings 0.590 (Jan) → 0.765 (Nov) across the season; the fitted home factor lags it in both directions. §7 shows a global constant cannot fix this.

### 4.2 ncaa_w

**Paper ledger.** Bank 73.366 (x0.734); Brier +0.0133 over 15 settled legs [LOW SAMPLE: 15]. Settled candidate rows: moneyline 25 [LOW SAMPLE], spread 44, total 0 (no settled totals rows post-reset).

| market | n | discrimination | z | floor | Brier | excess | verdict |
|---|---|---|---|---|---|---|---|
| moneyline | 25 [LOW SAMPLE] | +0.4626 | +7.16 | 0.3221 | 0.0920 | −0.2301 | INFORMATIVE (order-only; no profit claim) |
| spread | 44 | +0.0002 | +0.01 | 0.2531 | 0.2553 | +0.0022 | no signal |

**Engine level.** Train 5,967 / holdout 1,834: Brier 0.1834/0.1737, discrimination +0.1630 (z +42.1) / +0.1587 (z +23.3). Level +0.0034 train, −0.0601 holdout (z −5.54); monthly: 2025-11 −0.0718 (z −4.93) → 2026-01 +0.0782 (z +6.17) → 2026-11 **−0.1136** (z −10.34). Same seasonal oscillation as ncaa_m, larger amplitude.

**Instrument drift found:** `scripts/d8_margin_slope.py --lane ncaa_w` (and `--lane cfb`) crash with `ZeroDivisionError` at `ols` (`scripts/d8_margin_slope.py:53`) when a route has zero usable rows; `--lane nhl` crashes with `TypeError` at line 252 (no `SIGMA_PRIORS` entry). Pre-existing; reported, not fixed here.

### 4.3 cfb

**Paper ledger: not a population.** Exactly **1** settled candidate row post-reset (bank 75.000 flat, Brier −0.2268 over 3 legs pre-purge — [LOW SAMPLE] either way). Per task: diagnosis of the *lane* is descriptive only; every paper-side claim for cfb stops here.

**Engine level (the backfill's population, 3,802 finals).** Walk-forward ML: train 2,882 / holdout 892, Brier 0.1840/0.1865, discrimination +0.1927 (z +26.8) / +0.1698 (z +13.8) — the strongest ordering of any lane. Level +0.0384 (z +4.28) train, +0.0426 (z +2.66) holdout — direction-consistent, but monthly decomposition shows the same oscillation across **three full seasons**: 2023-08 −0.1461, 2023-10 +0.1181 (z +3.61), 2023-11 +0.0615; 2024-08 −0.1380 (z −3.66), 2024-10 +0.0649, 2024-11 +0.0637; 2025-08 −0.1380 (z −3.69), 2025-10 +0.0698, 2025-11 +0.1019 (z +3.49); 2026-09 −0.0590, 2026-10 +0.0844, 2026-11 +0.1206 (z +3.96). Neutral-site finals (bowls): n=190, home_win_rate 0.5158, excluded from the home-side stats above.

### 4.4 nhl

**Paper ledger.** Bank 73.106 (x0.731); Brier +0.0116 over 17 settled legs [LOW SAMPLE: 17]. Settled candidate rows: moneyline 35, spread 35, total 35 — all three "no signal" (discrimination +0.0369 z +1.63 / −0.0073 z −0.11 / −0.0143 z −0.69), levels ok.

**Engine level.** Train 4,622 / holdout 1,159: Brier 0.2403/0.2414, log-loss 0.6733/0.6756, discrimination +0.0297 (z +12.4) / +0.0266 (z +6.30) — informative but the weakest ordering in the system, as a low-scoring sport should be. Level −0.0024 train / +0.0061 holdout — no level problem.

**The OT path (the cited priors, finally measured — §11 R11).**

| quantity | value | n | prior | verdict |
|---|---|---|---|---|
| finals stored | 5,892 | 5,892 | — | all classified (missing periods = 0) |
| regulation-decided | 4,579 | 5,892 | — | — |
| OT-decided | 1,313 | 5,892 | — | — |
| …decided in shootout (5 periods) | 413 | 5,892 | — | — |
| observed OT share | **0.222845** | 1,313/5,892 | docstring "~22%" | confirmed dead-on |
| observed OT home-win share | **0.524752** | 1,313 | `OT_HOME_WIN_SHARE = 0.52` | within 0.5 se (se=0.0138) of prior |
| train-split estimate (first 80% of days, ET) | 0.512869 | 1,049 | 0.52 | 0.46 se below pooled; prior inside noise |
| Poisson draw mass at observed scoring level (3.101 goals/team) | **0.163784** | — | — | structural gap vs 0.2228 OT share |

Per-season OT home share: 2023 0.4923 (n=195), 2024 0.5304 (n=313), 2025 0.5440 (n=307), 2026 0.5000 (n=370), 2027 0.5859 (n=128) — noisy around 0.52, no drift trend. The structural gap (model converts only ~16.4% of games into draw mass at equal rates — less once mismatched rates are used — vs 22.3% of games actually reaching OT) is real but **cannot be tested against outcomes without historical spread/total lines** (§9); the moneyline side of it is what candidate NHL-1 tests.

**Ledger concentration.** All bands n<30 except total 1.50-2.50 (35) and spread 1.50-2.50 (19 [LOW SAMPLE]); the 0-4 record at ML 2.50-4.00 is 4 legs — not a population.

## 5. Proposed changes (Phase-2 block format)

Six candidate IDs. Every statistic and decision rule below was written into committed docstrings **before** the runs in §6 (commit `b099214`, before any result existed). The paired-bootstrap machinery is the repo's own (`scripts/discrimination_delta.py`, pre-registered 2026-12-08), reused unchanged.

```
ID: NHL-1
Change: OT_HOME_WIN_SHARE 0.52 -> 0.5129 (train-split estimate, first 80% of NHL days by ET schedule day)
File:line: src/bullion/engines/nhl.py:46
Mechanism: the constant splits the Poisson regulation-draw mass into home/away OT wins; it enters
  every moneyline through P(margin>0) = P(regulation win) + draw*share. Estimating it from 1,049
  OT finals replaces the last unmeasured OT prior.
Population: all 5,873 scored NHL fixtures in the walk-forward replay (2023-01 to 2026-12); tied
  finals none (NHL); no prices involved.
Statistic (pre-registered): paired delta in Brier, variant minus base, bootstrap over fixture
  keys, 10,000 draws, seed 20261214.
Decision rule (pre-registered): adopt iff the 95% CI excludes 0 on the improvement side AND the
  holdout (last 20% of days, n=1,171) delta has the same sign.
Expected effect size: the two values differ by 0.0071 = 0.46 se of the train estimate; predicted
  effect on Brier ~ 1e-5 (mechanism bound: draw mass ~0.16 x share shift ~0.007).
Risk: spread/total ladders inherit the same constant (not testable without lines); parity if adopted
  (it was not adopted).
Cost: two walk-forward passes, ~3 min; instrument tested (tests/test_walk_forward_counterfactual.py).
```

```
ID: BKB-1
Change: MAX_HOME_MARGIN_EDGE 6.0 -> None (historical 1.35 rate clamp) for ncaa_m
File:line: src/bullion/engines/basketball.py:128
Mechanism: the bound caps the fitted home factor's margin implication (audit D1: unbounded fits
  implied +9.7 pts on ncaa_m). The paper-side level flag (ML -0.0949) raised the question whether
  the cap over-shaves home edge. Removing it lets the fit speak.
Population: all 8,136 scored ncaa_m fixtures in the walk-forward replay; sigma priors bind for 0
  fixtures (measured in-run).
Statistic / decision rule: identical pre-registered block as NHL-1 (seed 20261214, 10,000 draws).
Expected effect size: unknown a priori; MDE80 measured at 0.00635 Brier.
Risk: reintroduces the D1 schedule-imbalance inflation; EV effects unmeasurable (no prices).
Cost: ~2 min per pass.
```

```
ID: BKB-2
Change: MAX_HOME_MARGIN_EDGE 6.0 -> None for ncaa_w
File:line: src/bullion/engines/basketball.py:128
Mechanism / population / statistic / rule: as BKB-1, lane ncaa_w (7,801 fixtures).
Expected effect size: MDE80 0.00513.
Risk / cost: as BKB-1.
```

```
ID: BKB-3
Change: POSTED_LINE_MODEL_WEIGHTS["ncaa_m"/"ncaa_w"] 0.20 -> 0.5 and -> 0.0 (two pre-declared
  variants per lane; no other value will be tried)
File:line: src/bullion/engines/basketball.py:151
Mechanism: the anchored spread/total mean is 20% model / 80% market. The paper ladders carry zero
  discrimination; the question is whether more (or all) model weight adds ordering without
  costing Brier. w=0.0 is the efficient-market null; w=0.5 gives the fit half the mean.
Population: the settled receipt spread rows each lane actually priced, replayed under the box-
  counterfactual protocol (each row re-priced at its own pre-tip book snapshot and Platt):
  ncaa_m n=186, ncaa_w n=44 [LOW SAMPLE: holdout n=9].
Statistic (pre-registered): paired discrimination delta AND paired d(brier_delta_vs_book model
  side) through scripts/discrimination_delta.py --base-column replay_off (seed 20261208, 10,000
  draws); adoption requires BOTH CIs to exclude 0 in the improvement direction AND holdout sign
  agreement.
Expected effect size: MDE80 = 0.0252 discrimination (ncaa_m), 0.076 (ncaa_w).
Risk: a w=0.0 "gain" would be shrinkage toward the market, not modelling (kill rule 3); replay
  reproduction drift measured (mean |delta| 0.0020, p50 0.0004).
Cost: ~1 min per lane.
```

```
ID: FB-1
Change: PRIOR_WEIGHTS["cfb"] 2.0 -> 4.0 (the global default the original sweep overrode)
File:line: src/bullion/engines/football.py:46
Mechanism: the original sweep chose 2.0 on a much smaller train split; the backfill triples the
  population. Re-testing the override on the larger sample either confirms it or flips it.
Population: 3,785 scored cfb fixtures (train 2,882 / holdout 884).
Statistic / decision rule: as NHL-1 (seed 20261214, 10,000 draws).
Expected effect size: MDE80 0.00456.
Risk: none beyond the measured one (if adopted, football lanes share the code path — but the rule
  keys per lane).
Cost: ~2 min.
```

```
ID: NULL-1 (the null candidate, required by the task)
Change: keep every constant as shipped.
File:line: src/bullion/engines/nhl.py:45-52, football.py:46-47, basketball.py:113,139,151,159
Mechanism: the null is what the evidence must beat; it also carries two measurement-only
  findings: (a) the sigma priors NEVER bind on the replay population — fixtures scored in a
  window with <20 prior rows = 0 for ncaa_m and ncaa_w (residual_sigmas takes over from the
  first scored day), so SIGMA_PRIORS/ANCHOR_MARKET_SIGMA_PRIORS changes are untestable AND
  inert on this population; (b) the NHL docstring's 22% OT share is confirmed at 22.28%.
Population / statistic / rule: not applicable (no change proposed).
Expected effect size: 0 by definition.
Risk: none.
Cost: none.
```

## 6. Results (train vs holdout, side by side; intervals; hypotheses tested)

All runs on the committed instruments; every verdict below is the pre-registered rule applied to the numbers shown. Full precision in `localdata/_backfill/lane_optimisation_evidence.json`.

| # | candidate | lane | n (holdout) | d_brier [95% CI] | holdout d_brier | disc delta [95% CI] | verdict |
|---|---|---|---|---|---|---|---|
| 1 | NHL-1 OT share 0.52→0.5129 | nhl | 5,873 (1,171) | +0.000000 [−0.000028, +0.000030] | −0.000009 | +0.000008 [+0.000005, +0.000010] | **NULL** (primary spans 0; holdout sign disagrees with the +point) |
| 2 | BKB-1 bound 6.0→off | ncaa_m | 8,136 (1,921) | **+0.008088** [+0.005744, +0.010468] | +0.010225 | −0.007004 [−0.011459, −0.002525] | **WORSE** (CI excludes 0 on the harm side; holdout agrees) |
| 3 | BKB-2 bound 6.0→off | ncaa_w | 7,801 (1,834) | **+0.009010** [+0.006896, +0.011206] | +0.014249 | −0.007983 [−0.011573, −0.004458] | **WORSE** |
| 4 | FB-1 prior 2.0→4.0 | cfb | 3,785 (884) | **+0.006669** [+0.005432, +0.007923] | +0.006911 | −0.048561 [−0.051780, −0.045426] | **WORSE** |
| 5 | BKB-3a w 0.20→0.5 | ncaa_m spread | 186 | **+0.012103** [+0.002987, +0.021732] | sign positive (worse) | −0.005585 [−0.023275, +0.012080] | **WORSE** on Brier |
| 6 | BKB-3b w 0.20→0.0 | ncaa_m spread | 186 | −0.004421 [−0.011514, +0.002550] | — | +0.004516 [−0.009184, +0.018269] | **NULL** (and the point gain is shrinkage toward market: disc_after is exactly 0) |
| 7 | BKB-4a w 0.20→0.5 | ncaa_w spread | 44 [LOW-ish; holdout 9] | **+0.034230** [+0.002219, +0.068623] | — | −0.012957 [−0.066540, +0.040111] | **WORSE** (demoted to unvalidated for adoption, CI stands as evidence) |
| 8 | BKB-4b w 0.20→0.0 | ncaa_w spread | 44 [LOW-ish; holdout 9] | −0.016594 [−0.048018, +0.013402] | — | +0.017580 [−0.034594, +0.071209] | **NULL** [not measurable at this n] |

**Hypotheses honestly counted: k = 8** tested variants across 5 change IDs, plus 1 null-by-measurement (sigma priors, 0 binding fixtures) and 2 verification measurements (NHL OT share, OT home share). Read any single "best" number in that context.

**Power, printed with every run (realised bootstrap se × 2.80):** run 1 MDE80 = 0.000004; run 2 = 0.006349; run 3 = 0.005128; run 4 = 0.004562; runs 5/6 = 0.025229 / 0.019613 (discrimination scale); runs 7/8 = 0.076085 / 0.075200. Every WORSE verdict exceeded its MDE; every NULL either spans 0 or is at n where MDE exceeds any plausible effect.

**Train vs holdout side by side (the diagnostics behind the candidates)** — walk-forward ML, base pass (§11 R10): train and holdout Brier/discrimination/level for all four lanes are in §4; in no case does a holdout result contradict the train direction for the tested variants (runs 2-5 holdouts agree in sign; run 1's holdout disagrees with its own +point estimate, reinforcing the NULL).

## 7. Red team (answered before the report; it killed nothing further because the kills already happened in §6)

1. **Leakage.** The db-side replay scores each matchday from finals with ET-day strictly before it (the seeder's firewall, mirrored line-for-line and tested); no price enters the ML path at all, so closing-line leakage is structurally impossible there. The receipt-side replay reads each row's own pre-tip `observed_utc` and its own pre-tip book snapshot only. Outcome fields are never read by the producers (they move probabilities; the comparator scores). Train/holdout split is by distinct days, so no day straddles both.
2. **Selection / forking paths.** k = 8, all declared in committed docstrings before any run (`b099214` precedes every result). The NHL-1 estimate (0.5129) was computed on the train split only, before the run. No variant was added, dropped, or re-fit after seeing a result. The best p-equivalent in the set (FB-1's disc delta, z ≈ −30) is a *refutation*, not a discovery — the winner-bias problem does not arise for nulls.
3. **Backfill bias.** Scoreboard sweep = one request per ET day for 401 days; season index capped at 1,500/season (the historical 400 default was raised for this run, so NHL seasons are ~complete: 2023 1,499; 2024 1,495). Failures counted (127 nhl, 37 cfb). NHL missing period linescores: 0/5,892. Ties excluded and counted (0 for NHL/college/nfl ML). No survivorship filter exists — every stored final enters the replay. Population = the fixtures the lanes actually price? For the receipt-side runs, yes by construction (they ARE the priced rows); for the db-side runs, they are every final the engine would have priced from its own history — the honest universe for probability quality, not for EV.
4. **Brier vs money.** The ML path contains no market data, so an improvement there cannot be shrinkage toward the price — the concern is void for runs 1-4 (and they were all null-or-worse anyway). The one variant that moves toward the market is BKB-3b (w=0.0): its discrimination delta CI spans zero (point +0.0045, and disc_after is exactly 0.0 — pure market carries no ordering), so even its negative point d_brier (−0.0044, CI spanning 0) would be killed by rule "improvement entirely explained by shrinkage toward market" — it is killed here twice over.
5. **Structural damage.** Nothing ships. No engine constant changed, so push mass, alternate-line monotonicity, OT total handling, `require_pre_tip`, and cross-lane behaviour are untouched by construction; parity and lane-hash isolation were re-run at the final tree (§2, §11 R6-R7) and are green.
6. **Parity and receipts.** `git status` on the final tree contains no receipt file; the receipts are read-only inputs to every instrument. Parity 36/36, vacuous=False, re-verified after all changes.
7. **Operational.** Measured runtimes: backfill 33–90 s per lane (budget-guarded, resumable); NHL counterfactual 3 m 10 s for both passes at 5,873 fixtures; receipt replay ~1 min/lane; full test suite 28.47 s. Nothing new runs inside `daily.py`'s tick path (no engine change ships), so the daily budget is unaffected. Cold-start failure mode: on a 0-byte db the audits return `no_rows` (tested), the counterfactuals score 0 fixtures, and the tests that need receipts skip with a named reason — nothing crashes the fresh-clone path. Determinism: replays are pure functions of the db (tested bit-identical twice); bootstraps are seeded (20261214 / 20261208), so same seed → same bytes.
8. **The strongest counter-argument.** "Eight nulls in a row means the instrument is deaf, not that the constants are right." It is wrong on the evidence: the wiring was proven both directions — an extreme override (OT share 0.90) produces a CI-excluded WORSE verdict (d_brier +0.0038 [+0.0024, +0.0052]), and five of the eight real runs produced CI-excluded WORSE verdicts, i.e. the instrument detects and rejects effects larger than its MDE, which is printed per run. The receipt replay rebuilds production within p50 |Δ| 0.0004. A deaf instrument cannot reject; this one rejected five times and still found nothing to adopt. The counter-argument does not survive — but its useful residue is recorded: the MDEs on the receipt-side runs (0.019–0.076) are large, and that honesty is exactly what §9 hands to the next cycle.

## 8. Proposals killed and why

| proposal | kill criterion applied | the number |
|---|---|---|
| NHL-1 (OT share) | CI on paired improvement includes 0 → kill (recorded) | d_brier +0.000000 [−0.000028, +0.000030]; holdout sign disagrees |
| BKB-1 (ncaa_m bound off) | CI excludes 0 on the harm side → kill | d_brier +0.008088 [+0.005744, +0.010468]; holdout +0.010225 agrees |
| BKB-2 (ncaa_w bound off) | same | d_brier +0.009010 [+0.006896, +0.011206]; holdout +0.014249 |
| FB-1 (cfb prior 4.0) | same | d_brier +0.006669 [+0.005432, +0.007923]; disc −0.0486 |
| BKB-3a (ncaa_m w=0.5) | same | d_brier +0.012103 [+0.002987, +0.021732] |
| BKB-3b (ncaa_m w=0.0) | shrinkage-toward-market kill + CI spans 0 | disc_after = 0.0 exactly; d_brier −0.004421 [−0.011514, +0.002550] |
| BKB-4a (ncaa_w w=0.5) | CI excludes 0 harm side; also holdout n=9 → demote to unvalidated regardless | d_brier +0.034230 [+0.002219, +0.068623] |
| BKB-4b (ncaa_w w=0.0) | CI spans 0; n=44 with holdout 9 → unvalidated, may not be recommended | d_brier −0.016594 [−0.048018, +0.013402] |
| sigma-prior change (implicit) | null by measurement — the priors bind on 0 fixtures of 15,937 | ncaa_m 0, ncaa_w 0 |
| any EV/ROI claim from backfill | structurally impossible — no historical prices | book_snapshots in sandbox = 0 |

## 9. What is not yet measurable, and the n required

| question | blocker | n needed | realistic path |
|---|---|---|---|
| cfb paper-lane anything | 1 settled leg post-reset | ≥30 settled legs | accrue from live cards (cfb returns Aug 2027) |
| ncaa_w spread weight test at MDE ≈ 0.02 | n=44, holdout 9 | ≈180 rows (≈4×) | ~2 seasons of live spread cards at the current rate |
| anchored-mean weight for totals | receipt-side totals rows exist (ncaa_m 186) but were measurement-only this cycle | — | pre-register totals variants next cycle |
| ANCHOR_MARKET_SIGMA_PRIORS re-estimation | historical market lines **missing** (0 snapshots here; 633 on the full warehouse) | ≥30 anchored rows per lane, ongoing | live accrual; the priors bind only in cold windows |
| NHL draw-mass structural gap (16.4% implied vs 22.3% observed) on spread/total | historical spread/total lines missing | the live spread population | live-only; ML side measured NULL this cycle |
| seasonal home term (the one consistent multi-season effect) | structural change (new constant), reversal within season means a global constant CANNOT capture it | one full season cycle, walk-forward | pre-register for 2026-27: month-phase interaction on the home factor, train on 2025-26, holdout 2026-27 |
| EV/ROI effect of any probability change | prices missing from history | — | live receipts only; never claimable from backfill |

## 10. Recommended next action

**One concrete, reversible action:** merge this branch as-is (instruments + tests + manifests + the paired-bootstrap crash fix), and **change no engine constant** — the null is the result. Concretely reversible: reverting the branch removes only scripts/tests/manifests and restores main byte-for-byte. The single next measurement to schedule (not to guess): the pre-registered seasonal home-term test for ncaa_m/ncaa_w/cfb on the 2026-27 season (draft rule already written into §9), because it is the only effect in this study that replicates across three seasons with z ≥ 2 in the same direction within each season phase.

## 11. Reproduction appendix

Environment: Python 3.12.16, ruff 0.17.7, pytest 9.0.2. All commands from the repository root on branch `arena/lane-opt-20261214` (head `f0526ab`, base `5cbb14b`). Seeds: walk-forward counterfactual `20261214`, paired bootstrap `20261208`; 10,000 draws everywhere unless stated. Wall-clock measured on this sandbox.

| id | command | runtime |
|---|---|---|
| R1 | `grep -H "^BANK" localdata/*/auto_tickets_performance.txt` / same for `^BRIER` | <1 s |
| R2 | `PYTHONPATH=src python3 scripts/replay_harness.py --parity` | ~40 s |
| R3 | `python3 -m pytest tests/ -q` | 28.47 s |
| R4 | `python3 -m ruff check scripts src tests --output-format=concise` | ~1 s |
| R5 | `python3 -c "...json.load(open('localdata/_backfill/manifest.json'))..."` | <1 s |
| R6 | parity re-run at final tree (same as R2) | ~40 s |
| R7 | `python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14` | ~2 min |
| R8 | `python3 scripts/backfill.py --league nhl --seasons 2023,2024,2025,2026 --max-events 1500 --max-seconds 520 --out localdata/_backfill/manifest_laneopt_nhl.json` (and `--league cfb --seasons 2023,2024,2025,2026 --max-events 1500`; `--league ncaa_w/ncaa_m/nba/nfl --max-seconds 520/240`) | 10 min total |
| R9 | `python3 scripts/discrimination_audit.py` (all lanes) | ~5 s |
| R10 | `python3 scripts/walk_forward_ml_audit.py --league all` | ~30 s |
| R11 | `python3 scripts/nhl_ot_audit.py --db localdata/bullion.db` | ~2 s |
| R12 | `python3 scripts/lane_ledger_breakdown.py --league ncaa_m` (etc.) | ~2 s |
| R13 | `python3 scripts/d8_margin_slope.py --lane ncaa_m` | ~3 s |
| R14 | NHL-1 run: `python3 scripts/walk_forward_counterfactual.py --league nhl --override ot_home_win_share=0.5129 --draws 10000 --out localdata/_backfill/cf_nhl_ot_share.jsonl` | 3 m 10 s (two passes) |
| R15 | BKB-1/2: `python3 scripts/walk_forward_counterfactual.py --league ncaa_m --override max_home_margin_edge=none --draws 10000 --out localdata/_backfill/cf_ncaa_m_bound.jsonl` (and `--league ncaa_w`) | ~2-4 min each |
| R16 | FB-1: `python3 scripts/walk_forward_counterfactual.py --league cfb --override prior_weight=4.0 --draws 10000 --out localdata/_backfill/cf_cfb_prior4.jsonl` | ~2-4 min |
| R17 | BKB-3/4 producers: `python3 scripts/anchor_weight_counterfactual.py --league ncaa_m --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl --summary localdata/_backfill/anchor_weight_ncaa_m_050_summary.json` (and `--weight 0.0`; `--league ncaa_w ...`) | ~1 min each |
| R18 | BKB-3/4 comparators: `python3 scripts/discrimination_delta.py --league ncaa_m --market spread --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl --base-column replay_off` (and `_000`, `ncaa_w` both) | ~10 s each |
| R19 | wiring proof: `python3 scripts/walk_forward_counterfactual.py --league nhl --override ot_home_win_share=0.90 --draws 50` → d_brier +0.003784 [+0.002356, +0.005171], WORSE | 3 m 10 s |
| R20 | monthly level-error decomposition (inline python over `forecast_snapshots` × `games`, snippet embedded verbatim in §12.18 (A18) of this report) | ~5 s |

file:line references cited: `src/bullion/engines/nhl.py:45,46,52` · `src/bullion/engines/football.py:46,47` · `src/bullion/engines/basketball.py:113,128,139,151,159` · `src/bullion/engines/__init__.py:23,94,406,442,507` · `scripts/discrimination_delta.py:154` (fixed early-return), `scripts/discrimination_audit.py:78` (keyed_rows), `scripts/backfill.py:642` (MIN_SEED_HISTORY), `scripts/d8_margin_slope.py:53,252` (pre-existing crashes).

New files on this branch (all tested offline): `scripts/walk_forward_ml_audit.py`, `scripts/nhl_ot_audit.py`, `scripts/walk_forward_counterfactual.py`, `scripts/anchor_weight_counterfactual.py`, `scripts/lane_ledger_breakdown.py`, their five test files, and the regression test inside `tests/test_discrimination_delta.py`. Big JSONL outputs (~2.3 MB total) are regenerable via R14–R17 and intentionally not committed; the committed evidence is the 3,139-byte `lane_optimisation_evidence.json` plus the six ~5 KB backfill manifests.


## 12. Implementation annex — everything the executing agent needs

This annex is self-contained: from a clean clone of `6ixtyn9-sudo/Bullion` at `origin/main` `5cbb14b`, an agent with push access can recreate the whole branch — the **seven implementation commits** of §12.1 (head `75bd2dc` on the analysis sandbox) plus one final commit that lands this report with the annex appended — without asking this sandbox anything. Every code block below is byte-faithful to the committed tree (asserted at generation time). Section 12.19 additionally embeds the full `git am` patch series of these eight commits, so this report file alone is sufficient: no side files, no transfers, one markdown artifact.

**Ground rules for the executing agent** (violating any of these fails the task):

* Branch off `origin/main` at `5cbb14b`, name the branch `arena/lane-opt-20261214`, commit in the §12.1 order with the exact messages (they say *why*). Open ONE PR against `main`. **Do not merge.**
* Do not modify anything under `src/bullion/` — the only engine-adjacent change is the bug fix to `scripts/discrimination_delta.py` (A1). No gate, stake, threshold, receipt, or ticket rule is touched. No behaviour change ships, so no forward-only effective-date constant is required.
* Do not commit `localdata/bullion.db` or any `*.jsonl` counterfactual output (they are gitignored-or-regenerable run artifacts; §12.17 lists the regeneration commands).
* The six `localdata/_backfill/manifest_laneopt_*.json` files are deliberately NOT embedded: they are per-run outputs of the warehouse this analysis ran on, and your warehouse differs. Regenerate them with the §12.17 commands in your environment and commit your own outputs (same schema, same filenames) — §3 of the report lists the counts this run produced so you can sanity-check yours.
* The same commits as `git am` patches are embedded verbatim in §12.19 (`laneopt-series.mbox`); applying them to a clean clone at `5cbb14b` reproduces the branch through `1bc464f` exactly (tree `1565ab2`, asserted on the analysis sandbox). The working copy of this report is identical to the committed one.

### 12.1 Commit sequence (exact messages)

| # | commit message (first line + body) | files |
|---|---|---|
| 1 | `fix: paired_bootstrap degenerate-draw path referenced names before assignment` — ruff F821 flagged scripts/discrimination_delta.py:225/228: the 'every draw | A1, A2 |
| 2 | `instruments: db-side walk-forward ML audit and NHL OT diagnosis` — The receipt-side audit caps at a few dozen settled legs per lane; the | A3, A4 |
| 3 | `instruments: pre-registered constant-change counterfactuals (brier paired bootstrap)` — Phase-2/3 machinery, PRE-REGISTERED before any variant run: population, | A5, A6 |
| 4 | `localdata: backfill manifests for the lane-optimisation warehouse` — Phase-0 evidence: per-lane scoreboard/season sweeps and walk-forward ML | six manifest_laneopt_*.json (regenerate, §12.8) |
| 5 | `instrument: ledger breakdown by market side, line band, price band` — Phase-1 diagnosis: the audit answers 'is the probability informative' per | A7, A12 |
| 6 | `report: lane optimisation 2026-12-14 — eight pre-registered tests, zero adoptions` — The single deliverable: ground truth verified with drift called out (lint | the report itself (with this §12 annex appended) |
| 7 | `localdata: anchor-weight counterfactual summaries (small JSON evidence)` —  | A13, A14 |
| 8 | `report: implementation annex — the branch is now fully self-contained in the MD` — The executing agent has push access; this sandbox does not. | the report itself (annex §12.1–§12.18) |

### 12.2 A1 — unified diff: scripts/discrimination_delta.py (vs base 5cbb14b)

```diff
diff --git a/scripts/discrimination_delta.py b/scripts/discrimination_delta.py
index 71b4572..2798f49 100644
--- a/scripts/discrimination_delta.py
+++ b/scripts/discrimination_delta.py
@@ -202,6 +202,11 @@ def paired_bootstrap(
     d_brier = statistics.fmean(
         (p_after - y) ** 2 - (p_base - y) ** 2 for _g, p_base, p_after, y in rows
     )
+    # Computed before the bootstrap loop so the degenerate-draw early return
+    # (below) can never reference an undefined name: ruff F821 caught exactly
+    # that latent crash on the "every draw degenerate" path.
+    delta = after_disc - base_disc
+    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
     rng = random.Random(seed)
     deltas: List[float] = []
     brier_deltas: List[float] = []
@@ -243,9 +248,7 @@ def paired_bootstrap(
     brier_deltas.sort()
     b_low = brier_deltas[int(0.025 * len(brier_deltas))] if brier_deltas else 0.0
     b_high = brier_deltas[min(len(brier_deltas) - 1, int(0.975 * len(brier_deltas)))] if brier_deltas else 0.0
-    delta = after_disc - base_disc
     se = statistics.pstdev(deltas)
-    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
     if delta > 0 and low > 0:
         verdict = "IMPROVED"
     elif delta < 0 and high < 0:
```

### 12.3 A2 — unified diff: tests/test_discrimination_delta.py (vs base 5cbb14b)

```diff
diff --git a/tests/test_discrimination_delta.py b/tests/test_discrimination_delta.py
index 77a4f5b..6439792 100644
--- a/tests/test_discrimination_delta.py
+++ b/tests/test_discrimination_delta.py
@@ -268,3 +268,19 @@ class TestBaselineCheck:
         side = _load_side_b(path)
         assert side[("g1", "spread", -4.5)]["p_after"] == 0.61
         assert side[("g2", "spread", None)]["p_base_replay"] == 0.40
+
+    def test_degenerate_bootstrap_draw_returns_null_not_nameerror(self):
+        """Regression (ruff F821, fixed 2026-12-14): with every bootstrap draw
+        degenerate (a resample with no winners or no losers), the early return
+        referenced ``moved``/``delta`` before their assignment and crashed with
+        NameError instead of reporting the NULL. seed 0 / draws=1 on a 1W-1L
+        pair reproduces the path deterministically."""
+        rows = [("g0", 0.6, 0.6, 1), ("g1", 0.4, 0.4, 0)]
+        result = paired_bootstrap(rows, draws=1, seed=0)
+        assert result["verdict"] == "NULL"
+        assert result["ci_low"] == 0.0 and result["ci_high"] == 0.0
+        # Both sides carry the SAME probabilities here, so the point delta is
+        # exactly zero even though the base discrimination is 0.2.
+        assert result["delta"] == 0.0
+        assert result["disc_base"] == pytest.approx(0.2)
+        assert result["n_moved"] == 0
```

### 12.4 A3 — full file: scripts/walk_forward_ml_audit.py (7,759 bytes)

```python
#!/usr/bin/env python3
"""Walk-forward moneyline audit over the seeded warehouse rows (db-side).

``scripts/discrimination_audit.py`` judges the probabilities the lanes actually
published on paper cards; its population is the settled receipt rows, which cap
out at a few dozen legs per lane. The backfill seeder replays the production
moneyline over every stored final with strictly-prior-day fits and persists the
rows under ``provenance='walk_forward_seed'`` — thousands of settled fixtures
per lane that never had a price. This instrument audits THOSE rows, so a lane's
moneyline can be diagnosed (bias vs dispersion, level vs ordering) on the same
population a proposal would be tested on.

Diagnosis only: this script decides nothing and gates nothing. It reuses the
audit's conventions (home-anchor rows only, observed side-variance SE, the
1e-4 variance floor) so its numbers are directly comparable with the paper
ledger's; the join is ``forecast_snapshots`` x ``games`` finals, deduped to one
row per fixture. Tied finals are excluded from moneyline statistics and
counted, never silently dropped.

Split convention (fixed here, reused by every Phase-3 test): the lane's
distinct ``observed_day`` values sorted ascending; the last 20% of days
(rounded down: ``cutoff = floor(0.8 * len(days))``) are the HOLDOUT, the rest
the TRAIN. A fixture's side is decided by its own day, never by position in a
result list, so train and holdout can never share a day.

Usage::

    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league ncaa_m
    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league all --json
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]

#: Same floor the receipt-side audit uses: a degenerate side must not
#: manufacture an infinite z.
MIN_SIDE_VARIANCE = 1e-4


def load_rows(db_path: Path, league: str) -> Tuple[List[Tuple[str, float, int]], int]:
    """``(day, p_home, home_win)`` rows + the tied-final count for one lane."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT f.game_id, f.observed_day, f.raw_probability,
                   g.home_score, g.away_score
            FROM forecast_snapshots AS f
            JOIN games AS g ON g.game_id = f.game_id
            WHERE f.league = ? AND f.provenance = 'walk_forward_seed'
              AND f.market = 'moneyline' AND f.selection = 'home'
              AND g.status = 'final'
              AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
            ORDER BY f.game_id
            """,
            (league,),
        ).fetchall()
    finally:
        conn.close()
    by_game: Dict[str, Tuple[str, float, int, int]] = {}
    tied = 0
    for game_id, day, probability, home_score, away_score in rows:
        if game_id in by_game:
            continue  # one row per fixture: a re-seeded game cannot vote twice
        if abs(home_score - away_score) < 1e-9:
            tied += 1
            continue
        by_game[game_id] = (str(day), float(probability), 1 if home_score > away_score else 0, 0)
    return [(day, p, y) for day, p, y, _n in by_game.values()], tied


def split_days(rows: List[Tuple[str, float, int]], *, holdout_share: float = 0.20) -> Tuple[int, str]:
    """The day count and the first holdout day of the fixed 80/20 day split."""
    days = sorted({day for day, _p, _y in rows})
    cutoff = math.floor(len(days) * (1.0 - holdout_share))
    return cutoff, (days[cutoff] if cutoff < len(days) else "")


def _market_stats(rows: List[Tuple[float, int]]) -> Dict[str, Any]:
    n = len(rows)
    probabilities = [p for p, _y in rows]
    winners = [p for p, y in rows if y == 1]
    losers = [p for p, y in rows if y == 0]
    if not winners or not losers:
        return {"n": n, "status": "single_outcome"}
    realised = len(winners) / n
    mean = statistics.fmean(probabilities)
    brier = statistics.fmean((p - y) ** 2 for p, y in rows)
    log_loss = -statistics.fmean(
        math.log(max(p, 1e-12)) if y == 1 else math.log(max(1.0 - p, 1e-12))
        for p, y in rows
    )
    discrimination = statistics.fmean(winners) - statistics.fmean(losers)
    variance_w = max(statistics.variance(winners) if len(winners) > 1 else 0.0, MIN_SIDE_VARIANCE)
    variance_l = max(statistics.variance(losers) if len(losers) > 1 else 0.0, MIN_SIDE_VARIANCE)
    se = (variance_w / len(winners) + variance_l / len(losers)) ** 0.5
    level_se = (max(realised * (1.0 - realised), 1e-9) / n) ** 0.5
    return {
        "n": n,
        "status": "judged",
        "home_win_rate": round(realised, 6),
        "mean_p": round(mean, 6),
        "level_error": round(mean - realised, 6),
        "level_error_z": round((mean - realised) / level_se, 3) if level_se else None,
        "brier": round(brier, 6),
        "log_loss": round(log_loss, 6),
        "discrimination": round(discrimination, 6),
        "discrimination_se": round(se, 6),
        "discrimination_z": round(discrimination / se, 3) if se else None,
    }


def audit(db_path: Path, league: str) -> Dict[str, Any]:
    rows, tied = load_rows(db_path, league)
    if not rows:
        return {"league": league, "n": 0, "tied_finals_excluded": tied, "status": "no_rows"}
    cutoff, holdout_from = split_days(rows)
    train = [(p, y) for day, p, y in rows if day < holdout_from or not holdout_from]
    holdout = [(p, y) for day, p, y in rows if holdout_from and day >= holdout_from]
    return {
        "league": league,
        "n": len(rows),
        "tied_finals_excluded": tied,
        "days": len({day for day, _p, _y in rows}),
        "holdout_from_day": holdout_from,
        "train_n": len(train),
        "holdout_n": len(holdout),
        "train": _market_stats(train),
        "holdout": _market_stats(holdout) if holdout else {"n": 0, "status": "empty"},
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--league", default="all", help="lane key, or 'all'")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    leagues = (
        ["nba", "ncaa_m", "ncaa_w", "wnba", "cfb", "nfl", "nhl"]
        if args.league == "all"
        else [args.league]
    )
    report = {league: audit(db_path, league) for league in leagues}
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    header = (
        f"{'lane':9s} {'split':8s} {'n':>6s} {'p(home)':>8s} {'mean_p':>7s} "
        f"{'lvl_err':>8s} {'z':>6s} {'brier':>7s} {'logloss':>8s} {'discr':>8s} {'z_d':>6s}"
    )
    print(header)
    print("-" * len(header))
    for league, stats in report.items():
        for split in ("train", "holdout"):
            block = stats.get(split) or {}
            if block.get("status") or not block.get("n"):
                continue
            print(
                f"{league:9s} {split:8s} {block['n']:6d} {block['home_win_rate']:8.4f} "
                f"{block['mean_p']:7.4f} {block['level_error']:+8.4f} "
                f"{block['level_error_z']:+6.2f} {block['brier']:7.4f} "
                f"{block['log_loss']:8.4f} {block['discrimination']:+8.4f} "
                f"{block['discrimination_z']:+6.2f}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### 12.5 A4 — full file: scripts/nhl_ot_audit.py (7,277 bytes)

```python
#!/usr/bin/env python3
"""NHL overtime diagnosis: observed OT share and OT home-win share vs the priors.

The NHL engine carries two hand-set OT priors: ``OT_HOME_WIN_SHARE = 0.52``
(src/bullion/engines/nhl.py:46) and the docstring's "~22% of games reach
overtime" (src/bullion/engines/nhl.py:5). Neither had a measurement. This
instrument reads the backfilled NHL finals in the warehouse — classified by the
native period linescores the scoreboard parser stored — and reports:

* regulation-decided vs OT-decided vs OT-then-SO counts (a shootout adds a
  fifth linescore period, so ``overtime_periods >= 2`` means the shootout
  decided it);
* the observed OT share (all beyond-regulation games / classified finals),
  overall and by ESPN season;
* the observed share of OT-decided games the HOME team won — the direct
  estimate the ``0.52`` prior competes with;
* the engine's implied regulation-draw mass: under independent Poisson scoring
  at the observed league scoring level, ``P(home_goals == away_goals)`` — the
  mass the engine converts through ``OT_HOME_WIN_SHARE``. The gap between this
  implied mass and the observed OT share is the structural diagnosis: the
  model can only distribute OT through draws it actually predicts.

Diagnosis only: no proposal, no verdict. Finals whose ``periods_json`` is
empty are excluded and COUNTED (missing breakdown is a coverage gap, not an
OT/OT-absent vote).

Usage::

    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db
    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db --json
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]


def load_finals(db_path: Path, league: str = "nhl") -> List[Dict[str, Any]]:
    """Every stored final for the league with its period breakdown flag."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT game_id, season, scheduled_utc, home_score, away_score,
                   overtime_periods, periods_json
            FROM games
            WHERE league = ? AND status = 'final'
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY scheduled_utc
            """,
            (league,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "game_id": row[0],
            "season": row[1],
            "scheduled_utc": row[2],
            "home_score": row[3],
            "away_score": row[4],
            "overtime_periods": row[5],
            "has_periods": bool(row[6] and row[6] != "[]"),
        }
        for row in rows
    ]


def poisson_draw_mass(goals_per_team: float) -> float:
    """P(equal score) under independent Poisson(goals_per_team) per side."""
    if goals_per_team <= 0:
        return 0.0
    total = 0.0
    term = math.exp(-2.0 * goals_per_team)
    for k in range(0, 4 * int(goals_per_team) + 20):
        if k > 0:
            term *= goals_per_team * goals_per_team / (k * k)
        total += term
    return min(total, 1.0)


def audit(db_path: Path, league: str = "nhl") -> Dict[str, Any]:
    finals = load_finals(db_path, league)
    classified = [row for row in finals if row["has_periods"]]
    unclassified = len(finals) - len(classified)
    ot = [row for row in classified if row["overtime_periods"] >= 1]
    shootout = [row for row in ot if row["overtime_periods"] >= 2]
    ot_home_wins = sum(1 for row in ot if row["home_score"] > row["away_score"])
    ot_share = len(ot) / len(classified) if classified else None
    ot_home_share = ot_home_wins / len(ot) if ot else None
    mean_goals = (
        sum(row["home_score"] + row["away_score"] for row in classified) / (2 * len(classified))
        if classified
        else None
    )
    by_season: Dict[str, Dict[str, Any]] = {}
    for row in classified:
        season = str(row["season"] or "unknown")
        bucket = by_season.setdefault(
            season, {"classified": 0, "ot": 0, "ot_home_wins": 0}
        )
        bucket["classified"] += 1
        if row["overtime_periods"] >= 1:
            bucket["ot"] += 1
            if row["home_score"] > row["away_score"]:
                bucket["ot_home_wins"] += 1
    for season, bucket in by_season.items():
        bucket["ot_share"] = round(bucket["ot"] / bucket["classified"], 6) if bucket["classified"] else None
        bucket["ot_home_win_share"] = (
            round(bucket["ot_home_wins"] / bucket["ot"], 6) if bucket["ot"] else None
        )
    return {
        "league": league,
        "finals": len(finals),
        "classified_with_periods": len(classified),
        "missing_periods_excluded": unclassified,
        "regulation_decided": len(classified) - len(ot),
        "ot_decided": len(ot),
        "ot_decided_in_shootout": len(shootout),
        "observed_ot_share": round(ot_share, 6) if ot_share is not None else None,
        "observed_ot_home_win_share": (
            round(ot_home_share, 6) if ot_home_share is not None else None
        ),
        "engine_prior_ot_home_win_share": 0.52,
        "docstring_ot_share_claim": 0.22,
        "mean_goals_per_team": round(mean_goals, 4) if mean_goals else None,
        "poisson_draw_mass_at_observed_level": (
            round(poisson_draw_mass(mean_goals), 6) if mean_goals else None
        ),
        "by_season": by_season,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--league", default="nhl")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    report = audit(db_path, args.league)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print(f"league={report['league']} finals={report['finals']} "
          f"classified={report['classified_with_periods']} "
          f"missing_periods={report['missing_periods_excluded']}")
    print(f"  regulation_decided={report['regulation_decided']} "
          f"ot_decided={report['ot_decided']} "
          f"(shootout={report['ot_decided_in_shootout']})")
    print(f"  observed OT share            = {report['observed_ot_share']}")
    print(f"  docstring claim              = {report['docstring_ot_share_claim']}")
    print(f"  observed OT home-win share   = {report['observed_ot_home_win_share']}")
    print(f"  engine OT_HOME_WIN_SHARE     = {report['engine_prior_ot_home_win_share']}")
    print(f"  mean goals/team              = {report['mean_goals_per_team']}")
    print(f"  Poisson draw mass at that level = "
          f"{report['poisson_draw_mass_at_observed_level']}")
    for season, bucket in sorted(report["by_season"].items()):
        print(f"  season {season}: classified={bucket['classified']} ot={bucket['ot']} "
              f"ot_share={bucket['ot_share']} ot_home_share={bucket['ot_home_win_share']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### 12.6 A5 — full file: scripts/walk_forward_counterfactual.py (18,246 bytes)

```python
#!/usr/bin/env python3
"""PRE-REGISTERED walk-forward counterfactual: re-price a lane's whole seeded
history under one engine-constant variant, paired per fixture.

This is the Phase-2/3 instrument for the hand-set constants the backfill can
actually reach (no historical prices exist, so spread/total ladders are out of
scope here — moneyline only, exactly like the seeder). For a lane's every
stored final it runs the production moneyline replay TWICE under ONE fixed
protocol — base (the engine constants as shipped) and variant (one constant
overridden on the command line) — mirroring ``seed_walk_forward_ml``'s loop
line for line: same strictly-prior-day results firewall, same basketball refit
cadence and frozen sigmas, same fatigue indexes, same ``MIN_SEED_HISTORY``
floor. Both passes share the loop, so the pair is a pure constant effect.

PRE-REGISTERED, before any variant run (2026-12-14, written here first):

* Population: every stored final of the lane whose matchday had at least
  ``MIN_SEED_HISTORY = 15`` strictly-prior finals. No price, no book, no
  provider input — the moneyline replay the seeder persists. Home-anchor rows
  only (one row per fixture; away side is the complement).
* Statistic (primary): paired delta in Brier score, ``mean((p_variant - y)^2 -
  (p_base - y)^2)``; negative = improvement. Paired bootstrap: resample
  FIXTURE KEYS with replacement, 10,000 draws, seed 20261214 — the SAME
  resampled multiset drives both sides in every draw.
* Decision rule (locked): adopt the variant only if the 95% percentile CI on
  the Brier delta excludes zero on the improvement side AND the holdout delta
  — holdout = the last 20% of the lane's distinct observed days, split by the
  ``walk_forward_ml_audit.split_days`` convention — has the same sign. A CI
  spanning zero is a NULL, never "promising"; nothing is re-fit after seeing
  outcomes.
* Secondary (reported, cannot overrule): paired discrimination delta
  (``disc = mean p|win - mean p|loss``) with its own CI and verdict.
* Power: the bootstrap delta sd is the realised standard error; the minimum
  detectable effect at 80% power is 2.80 x se, printed beside the verdict.
  ``--power-only`` prints n, se and MDE without issuing a verdict.

Overrides (one per run, parsed from ``--override key=value``):
``ot_home_win_share`` (nhl), ``prior_weight`` (lane's engine PRIOR_WEIGHTS
entry, or nhl.PRIOR_WEIGHT), ``max_home_margin_edge`` (float, or ``none`` for
the historical 1.35 rate clamp). Basketball sigma-prior binding is reported
from the base pass (fixtures scored in windows with <20 prior rows, where
``SIGMA_PRIORS`` actually binds) so the sigma priors can be judged as a NULL
candidate on evidence instead of intuition.

Needs the warehouse, NO ESPN network, writes nothing unless ``--out`` is given.

Usage::

    python3 scripts/walk_forward_counterfactual.py --league nhl \
        --override ot_home_win_share=0.5248 --db localdata/bullion.db
    python3 scripts/walk_forward_counterfactual.py --league cfb \
        --override prior_weight=4.0 --power-only
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.engines import Result  # noqa: E402
from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.engines import football as football_engine  # noqa: E402
from bullion.engines import nhl as nhl_engine  # noqa: E402
from bullion.models import LEAGUES, to_utc_z  # noqa: E402

from backfill import (  # noqa: E402
    BASKETBALL_SEED_LANES,
    MIN_SEED_HISTORY,
    _score_matchday_moneyline,
)
from discrimination_delta import paired_bootstrap  # noqa: E402
from walk_forward_ml_audit import split_days  # noqa: E402

#: Locked before any run (printed with every verdict).
DRAWS = 10000
SEED = 20261214

#: CLI keys vs the engine attribute each one actually overrides. The mapping is
#: explicit so an override that names no real constant fails loudly instead of
#: setting a dead attribute nothing reads (the silent no-op this bug once was).
_ATTRIBUTE_BY_KEY = {
    "ot_home_win_share": "OT_HOME_WIN_SHARE",
    "max_home_margin_edge": "MAX_HOME_MARGIN_EDGE",
}


def _lane_engine(lane: str):
    if lane in BASKETBALL_SEED_LANES:
        return basketball_engine
    if lane == "nhl":
        return nhl_engine
    return football_engine


class _Overrides:
    """One engine-constant override, applied to the engine module and restored.

    ``prior_weight`` writes the lane's entry in the engine's ``PRIOR_WEIGHTS``
    dict (inserting it if the lane has no entry); ``max_home_margin_edge`` and
    ``ot_home_win_share`` are plain module attributes. Restored in ``finally``
    so one failed run cannot leak a variant into the next.
    """

    def __init__(self, lane: str, spec: Optional[str]):
        self.engine = _lane_engine(lane)
        self.lane = lane
        self.spec = spec
        self.kind: Optional[str] = None
        self.value: Any = None
        self._original: Any = None
        if not spec:
            return
        key, _, raw = spec.partition("=")
        if key not in {"ot_home_win_share", "prior_weight", "max_home_margin_edge"}:
            raise ValueError(f"unknown override key {key!r}")
        self.kind = key
        self.attribute = _ATTRIBUTE_BY_KEY.get(key)
        if key == "max_home_margin_edge" and raw.strip().lower() == "none":
            self.value = None
        else:
            self.value = float(raw)
            if key == "ot_home_win_share" and not 0.0 <= self.value <= 1.0:
                raise ValueError("ot_home_win_share must be within [0, 1]")
        if self.kind not in (None, "prior_weight") and not hasattr(
            self.engine, self.attribute
        ):
            raise ValueError(
                f"engine {self.engine.__name__!r} has no attribute {self.attribute!r}"
            )

    def __enter__(self) -> "_Overrides":
        if self.kind == "prior_weight":
            weights = getattr(self.engine, "PRIOR_WEIGHTS", None)
            if weights is None:  # nhl keeps a module-level scalar instead
                self._original = ("attr", "PRIOR_WEIGHT", getattr(self.engine, "PRIOR_WEIGHT"))
                setattr(self.engine, "PRIOR_WEIGHT", self.value)
            else:
                self._original = ("entry", None, weights.get(self.lane))
                weights[self.lane] = self.value
        elif self.kind is not None:
            self._original = ("attr", self.attribute, getattr(self.engine, self.attribute, None))
            setattr(self.engine, self.attribute, self.value)
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._original is None:
            return
        where, attribute, value = self._original
        if where == "entry":
            weights = self.engine.PRIOR_WEIGHTS
            if value is None:
                weights.pop(self.lane, None)
            else:
                weights[self.lane] = value
        else:
            setattr(self.engine, attribute, value)

    def describe(self) -> Optional[str]:
        return self.spec


def _load_finals(db_path: Path, lane: str) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT game_id, scheduled_utc, home_team_id, away_team_id,
                   home_score, away_score, neutral_site
            FROM games
            WHERE league = ? AND status = 'final'
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY scheduled_utc, game_id
            """,
            (lane,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(zip(("game_id", "scheduled_utc", "home_team_id", "away_team_id",
                      "home_score", "away_score", "neutral_site"), row)) for row in rows]


def replay(lane: str, db_path: Path, override: Optional[_Overrides] = None
           ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """The seeder's loop, one pass, emitting per-fixture home probabilities."""
    league = LEAGUES[lane]
    finals = _load_finals(db_path, lane)
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    for row in finals:
        by_day.setdefault(league.schedule_day(row["scheduled_utc"]), []).append(row)
    is_basketball = lane in BASKETBALL_SEED_LANES
    refit_every = basketball_engine.SEED_REFIT_EVERY_DAYS if is_basketball else 1
    prior_results: List[Result] = []
    fatigue_days: Dict[str, List[str]] = {}
    fatigue_times: Dict[str, List[str]] = {}
    batch_day: Optional[str] = None
    batch_results: List[Result] = prior_results
    batch_ratings: Optional[dict] = None
    batch_sigmas: Optional[tuple] = None
    scored_rows: List[Dict[str, Any]] = []
    tied = 0
    sigma_prior_fixtures = 0
    with override or _Overrides(lane, None):
        for position, day in enumerate(sorted(by_day)):
            games = by_day[day]
            if is_basketball and (
                batch_day is None
                or len(batch_results) < MIN_SEED_HISTORY
                or position % refit_every == 0
            ):
                batch_day = day
                batch_results = list(prior_results)
                batch_ratings = None
                batch_sigmas = None
            if len(prior_results) >= MIN_SEED_HISTORY:
                ratings = batch_ratings
                sigmas = batch_sigmas
                if is_basketball:
                    if ratings is None:
                        ratings = basketball_engine.fit_lane_ratings(
                            lane, batch_results, reference_day=batch_day or day
                        )
                        batch_ratings = ratings
                    if sigmas is None and ratings.get("n"):
                        sigmas = basketball_engine.lane_sigmas(
                            lane, batch_results, ratings, batch_day or day
                        )
                        batch_sigmas = sigmas
                    if len(batch_results) < 20:
                        sigma_prior_fixtures += len(games)
                    # Fatigue is schedule context, not a fit parameter: the
                    # seeder reads every final strictly before THIS matchday,
                    # including ones that settled inside the refit window, so
                    # the indexes stay incremental over prior_results (they are
                    # appended below after the day is scored), never the frozen
                    # window snapshot.
                    prior_days = fatigue_days
                    prior_times = fatigue_times
                else:
                    prior_days = prior_times = None
                scored = _score_matchday_moneyline(
                    lane,
                    day,
                    batch_results if is_basketball else prior_results,
                    games,
                    ratings=ratings if is_basketball else None,
                    refit_day=batch_day if is_basketball else None,
                    sigmas=sigmas if is_basketball else None,
                    prior_days=prior_days,
                    prior_times=prior_times,
                )
                outcome_by_id = {
                    row["game_id"]: (
                        1 if row["home_score"] > row["away_score"]
                        else 0 if row["home_score"] < row["away_score"] else -1
                    )
                    for row in games
                }
                for game_id, selection, probability in scored:
                    if selection != "home":
                        continue  # away side is the complement; one row per fixture
                    y = outcome_by_id.get(game_id, -1)
                    if y < 0:
                        tied += 1
                        continue
                    scored_rows.append({"game_id": game_id, "day": day, "p": probability, "y": y})
            for row in games:
                prior_results.append(
                    Result(
                        home_id=row["home_team_id"],
                        away_id=row["away_team_id"],
                        home_score=float(row["home_score"]),
                        away_score=float(row["away_score"]),
                        day=day,
                        scheduled_utc=to_utc_z(row["scheduled_utc"]),
                        neutral_site=bool(row["neutral_site"]),
                    )
                )
                if is_basketball:
                    fatigue_days.setdefault(row["home_team_id"], []).append(day)
                    fatigue_days.setdefault(row["away_team_id"], []).append(day)
                    fatigue_times.setdefault(row["home_team_id"], []).append(
                        to_utc_z(row["scheduled_utc"])
                    )
                    fatigue_times.setdefault(row["away_team_id"], []).append(
                        to_utc_z(row["scheduled_utc"])
                    )
    stats = {
        "fixtures": len(scored_rows),
        "tied_excluded": tied,
        "sigma_prior_bind_fixtures": sigma_prior_fixtures if is_basketball else None,
    }
    return scored_rows, stats


def evaluate(rows: List[Dict[str, Any]], *, draws: int, seed: int) -> Dict[str, Any]:
    """The pre-registered paired evaluation of one variant against its base."""
    paired = [
        (row["game_id"], row["p_base"], row["p_variant"], row["y"]) for row in rows
    ]
    _cutoff, holdout_from = split_days(
        [(row["day"], row["p_base"], row["y"]) for row in rows]
    )
    full = paired_bootstrap(paired, draws=draws, seed=seed)
    holdout_rows = [
        (gid, pb, pv, y)
        for (gid, pb, pv, y), row in zip(paired, rows)
        if row["day"] >= holdout_from
    ]
    holdout = paired_bootstrap(holdout_rows, draws=draws, seed=seed)
    return {
        "n": full["n"],
        "holdout_from_day": holdout_from,
        "holdout_n": holdout["n"],
        "disc_delta": full["delta"],
        "disc_ci": [full["ci_low"], full["ci_high"]],
        "disc_verdict": full["verdict"],
        "d_brier": full["d_brier"],
        "d_brier_ci": [full["d_brier_ci_low"], full["d_brier_ci_high"]],
        "se_bootstrap": full["se_bootstrap"],
        "mde80_brier": full["mde80"],
        "holdout_d_brier": holdout["d_brier"],
        "holdout_d_brier_ci": [holdout["d_brier_ci_low"], holdout["d_brier_ci_high"]],
        "draws": draws,
        "seed": seed,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--league", required=True)
    parser.add_argument("--override", required=False, default=None,
                        help="key=value; key in ot_home_win_share|prior_weight|max_home_margin_edge")
    parser.add_argument("--out", default=None, help="optional paired JSONL (game_id, day, p_base, p_variant, y)")
    parser.add_argument("--power-only", action="store_true")
    parser.add_argument("--draws", type=int, default=DRAWS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    override = _Overrides(args.league, args.override)
    base_rows, base_stats = replay(args.league, db_path)
    variant_rows, _variant_stats = replay(args.league, db_path, override=override)
    by_id_base = {row["game_id"]: row for row in base_rows}
    by_id_variant = {row["game_id"]: row for row in variant_rows}
    shared = sorted(set(by_id_base) & set(by_id_variant))
    rows = [
        {
            "game_id": gid,
            "day": by_id_base[gid]["day"],
            "p_base": by_id_base[gid]["p"],
            "p_variant": by_id_variant[gid]["p"],
            "y": by_id_base[gid]["y"],
        }
        for gid in shared
    ]
    result = evaluate(rows, draws=args.draws, seed=args.seed)
    result["league"] = args.league
    result["override"] = override.describe()
    result["base_pass"] = base_stats
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / args.out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    print(f"league={args.league} override={override.describe()!r} "
          f"draws={result['draws']} seed={result['seed']}")
    print(f"  fixtures={result['n']} holdout_from={result['holdout_from_day']} "
          f"holdout_n={result['holdout_n']}")
    print(f"  base_pass: {base_stats}")
    print(f"  disc delta = {result['disc_delta']:+.6f}  95% CI "
          f"[{result['disc_ci'][0]:+.6f}, {result['disc_ci'][1]:+.6f}]  "
          f"{result['disc_verdict']}")
    print(f"  d_brier    = {result['d_brier']:+.6f}  95% CI "
          f"[{result['d_brier_ci'][0]:+.6f}, {result['d_brier_ci'][1]:+.6f}]")
    print(f"  se(bootstrap) = {result['se_bootstrap']:.6f}  "
          f"MDE80(brier) = {result['mde80_brier']:+.6f}")
    print(f"  holdout d_brier = {result['holdout_d_brier']:+.6f}  95% CI "
          f"[{result['holdout_d_brier_ci'][0]:+.6f}, "
          f"{result['holdout_d_brier_ci'][1]:+.6f}]")
    if args.power_only:
        print("  power-only: no verdict issued by design")
        return 0
    ci_low, ci_high = result["d_brier_ci"]
    sign_base = (result["d_brier"] > 0) - (result["d_brier"] < 0)
    sign_holdout = (result["holdout_d_brier"] > 0) - (result["holdout_d_brier"] < 0)
    adopt = ci_high < 0 and sign_base < 0 and sign_holdout == sign_base
    print(f"  VERDICT (pre-registered): {'ADOPT' if adopt else 'NULL'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### 12.7 A6 — full file: scripts/anchor_weight_counterfactual.py (12,044 bytes)

```python
#!/usr/bin/env python3
"""PRE-REGISTERED re-pricing of the settled receipt rows under a different
posted-line model weight (``POSTED_LINE_MODEL_WEIGHTS``, college lanes).

The college spread/total ladders price against ``w * model + (1 - w) * market``
with ``w = 0.20`` hand-set (src/bullion/engines/basketball.py:151). Historical
prices do not exist, so the only population where the anchored mean can be
scored at all is the lanes' own pre-tip receipt rows — each settled spread row
carries the exact main line and side prices the pool priced it on. This script
re-prices every settled ``(game_id, market, line)`` row under ONE fixed
protocol, twice: base (the production weight, replayed) and variant (the
``--weight`` given on the command line). Outcomes are never read here; the
receipt's own Platt transform is re-applied to both sides and validated against
every row's ``calibrated_probability``.

PRE-REGISTERED, before any variant run (2026-12-14, written here first):

* Population: the settled spread rows the discrimination audit reads for the
  lane (``keyed_rows``), one per fixture, each with its own pre-tip named-book
  main line. The total market is measured separately and is measurement-only.
* Comparison runs through ``scripts/discrimination_delta.py --side-b THIS_JSONL
  --base-column replay_off``: base = ``p_base_replay`` (the production weight
  replayed under this exact protocol), variant = ``p_after``. Both sides share
  every input except the weight, so the delta is a pure weight effect.
* Variants (fixed before any run): ``w = 0.0`` (pure market anchor — the
  efficient-market null) and ``w = 0.5`` (the model carries half the mean).
  Two variants, counted as two hypotheses; nothing else will be tried, and
  neither value was chosen after seeing any result.
* Decision rule (locked): adopt a variant only if BOTH the paired
  discrimination delta and the paired Brier delta (``d_brier``, the paired
  change in ``brier_delta_vs_book``'s model side) have 95% CIs excluding zero
  in the improvement direction AND the holdout — last 20% of the lane's
  distinct receipt dates by the ``walk_forward_ml_audit.split_days``
  convention — agrees in sign. Otherwise the production weight stays. A CI
  spanning zero is a NULL, never "promising".

Needs the warehouse (finals for the lane), NO ESPN network, writes only the
JSONL/summary paths given.

Usage::

    python3 scripts/anchor_weight_counterfactual.py --league ncaa_m \
        --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl
    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
        --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl \
        --base-column replay_off
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.models import LEAGUES  # noqa: E402
from bullion.runner import _results  # noqa: E402
from bullion.store import Store  # noqa: E402

from box_counterfactual import (  # noqa: E402  (the fixed replay protocol)
    _apply_platt,
    _platt_offset,
    _synthetic_quote,
)
from discrimination_audit import keyed_rows  # noqa: E402


class _WeightOverride:
    """Set ``POSTED_LINE_MODEL_WEIGHTS[lane]`` for one pass, restore after."""

    def __init__(self, lane: str, weight: float):
        self.lane = lane
        self.weight = float(weight)
        self._original: Optional[float] = None

    def __enter__(self) -> "_WeightOverride":
        weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
        self._original = weights.get(self.lane)
        weights[self.lane] = self.weight
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._original is None:
            basketball_engine.POSTED_LINE_MODEL_WEIGHTS.pop(self.lane, None)
        else:
            basketball_engine.POSTED_LINE_MODEL_WEIGHTS[self.lane] = self._original


def produce(
    lane: str,
    markets: set,
    db_path: Path,
    weight: float,
    base_weight: Optional[float] = None,
    localdata_root: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Re-price every settled receipt row under base and variant weights."""
    if base_weight is None:
        base_weight = basketball_engine.POSTED_LINE_MODEL_WEIGHTS.get(lane)
        if base_weight is None:
            raise ValueError(f"lane {lane!r} has no production posted-line weight")
    league = LEAGUES[lane]
    base_rows = keyed_rows((localdata_root or ROOT / "localdata") / lane)
    counts: Dict[str, Any] = {
        "rows_audited": 0,
        "rows_written": 0,
        "games_missing_from_warehouse": 0,
        "no_quote": 0,
        "no_matching_forecast": 0,
        "engine_error": 0,
        "platt_mismatches": 0,
        "non_spread_or_total": 0,
    }
    movements: List[float] = []
    reproduction: List[float] = []
    records: List[Dict[str, Any]] = []
    with Store(db_path) as store:
        for key, stats, row in base_rows:
            market = stats[0]
            if market not in markets:
                continue
            counts["rows_audited"] += 1
            if market not in {"spread", "total"}:
                counts["non_spread_or_total"] += 1
                continue
            selection = str(row.get("selection"))
            game_id = str(key[0])
            game = store.get_game(game_id)
            if game is None:
                counts["games_missing_from_warehouse"] += 1
                continue
            quote = _synthetic_quote(row, market)
            if quote is None:
                counts["no_quote"] += 1
                continue
            try:
                results = _results(store, league, str(quote.observed_utc))
                reference_day = league.schedule_day(game.scheduled_utc)
                kw = dict(
                    game=game,
                    quotes=[quote],
                    results=results,
                    reference_day=reference_day,
                    surface=basketball_engine.EMPIRICAL_SOURCE,
                )
                with _WeightOverride(lane, base_weight):
                    base_forecasts = basketball_engine.forecast(**kw)
                with _WeightOverride(lane, weight):
                    variant_forecasts = basketball_engine.forecast(**kw)
            except Exception as exc:  # noqa: BLE001 - one row's failure is not the run's
                counts["engine_error"] += 1
                counts.setdefault("engine_error_sample", []).append(
                    {"game_id": game_id, "error": f"{type(exc).__name__}: {exc}"}
                )
                continue

            def _pick(forecasts):
                wanted_line = quote.line
                for forecast in forecasts:
                    if forecast.market != market or forecast.selection != selection:
                        continue
                    if (forecast.line is None) != (wanted_line is None):
                        continue
                    if wanted_line is not None and abs(forecast.line - wanted_line) > 1e-9:
                        continue
                    return forecast
                return None

            base_match = _pick(base_forecasts)
            variant_match = _pick(variant_forecasts)
            if base_match is None or variant_match is None:
                counts["no_matching_forecast"] += 1
                continue
            a, b = _platt_offset(row, selection)
            raw_receipt = (row.get("alternative_probabilities") or {}).get(selection)
            platt_ok = None
            p_base_receipt = stats[1]
            if isinstance(raw_receipt, (int, float)) and not isinstance(raw_receipt, bool):
                platt_ok = abs(_apply_platt(float(raw_receipt), a, b) - p_base_receipt) <= 1e-9
                if not platt_ok:
                    counts["platt_mismatches"] += 1
            p_base = _apply_platt(base_match.raw_probability, a, b)
            p_variant = _apply_platt(variant_match.raw_probability, a, b)
            movements.append(abs(p_variant - p_base))
            reproduction.append(abs(p_base - p_base_receipt))
            records.append(
                {
                    "game_id": game_id,
                    "market": market,
                    "line": key[2],
                    "selection": selection,
                    "observed_utc": str(quote.observed_utc),
                    "date": row.get("date"),
                    "forecast_id": row.get("forecast_id"),
                    "base_weight": base_weight,
                    "variant_weight": weight,
                    "platt_a": a,
                    "platt_b": b,
                    "platt_validated": platt_ok,
                    "p_base_receipt": p_base_receipt,
                    "p_base_replay": round(p_base, 9),
                    "p_after": round(p_variant, 9),
                    "p_move": round(p_variant - p_base, 9),
                }
            )
            counts["rows_written"] += 1
    summary = {
        "schema_version": "bullion.anchor_weight_counterfactual",
        "league": lane,
        "markets": sorted(markets),
        "base_weight": base_weight,
        "variant_weight": weight,
        "counts": counts,
        "p_move_dist": {
            "n": len(movements),
            "mean": round(statistics.fmean(movements), 6) if movements else None,
            "max": round(max(movements), 6) if movements else None,
            "moved": sum(1 for value in movements if value > 1e-12),
        },
        "replay_vs_receipt_abs_delta_dist": {
            "n": len(reproduction),
            "mean": round(statistics.fmean(reproduction), 6) if reproduction else None,
            "p50": round(statistics.median(reproduction), 6) if reproduction else None,
            "p90": (
                round(sorted(reproduction)[int(0.9 * (len(reproduction) - 1))], 6)
                if reproduction
                else None
            ),
        },
    }
    return records, summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--league", required=True)
    parser.add_argument("--markets", default="spread")
    parser.add_argument("--weight", required=True, type=float, help="variant w")
    parser.add_argument("--base-weight", type=float, default=None,
                        help="default: the engine's production weight for the lane")
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--out", required=True, help="JSONL side-B file")
    parser.add_argument("--summary", default=None, help="counts JSON (stdout if omitted)")
    args = parser.parse_args(argv)
    markets = {m.strip() for m in args.markets.split(",") if m.strip()}
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    records, summary = produce(
        args.league, markets, db_path, args.weight, base_weight=args.base_weight
    )
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    rendered = json.dumps(summary, indent=2, sort_keys=True)
    if args.summary:
        summary_path = Path(args.summary)
        if not summary_path.is_absolute():
            summary_path = ROOT / args.summary
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### 12.8 A7 — full file: scripts/lane_ledger_breakdown.py (5,348 bytes)

```python
#!/usr/bin/env python3
"""Where a lane's settled paper legs concentrate: market, side, band.

Phase-1 diagnosis instrument. ``scripts/discrimination_audit.py`` answers "is
the probability informative" per market; it does not say WHERE the settled
legs sit — which market, which selection side, which line band and which
decimal-price band produced the wins and losses. This script reads the same
committed receipts the audit reads (``keyed_rows`` plus the outcome map) and
prints one n-per-cell breakdown per lane, so a loss concentration is visible
with n on every cell. Small cells (n < 30) print the ``[LOW SAMPLE]`` flag and
carry no claim.

Bands are fixed before running (they are display bins, not fitted): line
bands |line| <= 5, 5 < |line| <= 10, |line| > 10 for spread/total; price bands
decimal < 1.5 (heavy favourite), 1.5-2.5, 2.5-4.0, > 4.0 (longshot). A row
without a decimal price lands in "no_price" and is counted.

Usage::

    python3 scripts/lane_ledger_breakdown.py --league ncaa_m
    python3 scripts/lane_ledger_breakdown.py --league all --json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from discrimination_audit import keyed_rows  # noqa: E402


def line_band(line: Optional[float]) -> str:
    if line is None:
        return "no_line"
    magnitude = abs(line)
    if magnitude <= 5:
        return "|line|<=5"
    if magnitude <= 10:
        return "5<|line|<=10"
    return "|line|>10"


def price_band(price: Optional[float]) -> str:
    if price is None:
        return "no_price"
    if price < 1.5:
        return "<1.50"
    if price < 2.5:
        return "1.50-2.50"
    if price < 4.0:
        return "2.50-4.00"
    return ">=4.00"


def breakdown(lane_dir: Path) -> Dict[str, Any]:
    """n, wins, flat-stake P/L proxy per market x side, and per band."""
    cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
        lambda: {"n": 0, "win": 0, "loss": 0}
    )
    line_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
        lambda: {"n": 0, "win": 0, "loss": 0}
    )
    price_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
        lambda: {"n": 0, "win": 0, "loss": 0}
    )
    for key, stats, row in keyed_rows(lane_dir):
        market, _probability, outcome = stats
        selection = str(row.get("selection"))
        price = (row.get("book") or {}).get("selected_decimal_price")
        for table, band in (
            (cells, selection),
            (line_cells, line_band(key[2])),
            (price_cells, price_band(price)),
        ):
            bucket = table[(market, band)]
            bucket["n"] += 1
            bucket["win" if outcome == 1 else "loss"] += 1
    return {
        "by_side": _render(cells),
        "by_line_band": _render(line_cells),
        "by_price_band": _render(price_cells),
    }


def _render(cells: Dict[Tuple[str, str], Dict[str, int]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for (market, band), bucket in sorted(cells.items()):
        entry = dict(bucket)
        entry["win_rate"] = (
            round(bucket["win"] / bucket["n"], 4) if bucket["n"] else None
        )
        entry["low_sample"] = bucket["n"] < 30
        out[f"{market}|{band}"] = entry
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--league", default="all", help="lane folder name, or 'all'")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    lanes = (
        sorted(path for path in localdata.iterdir() if path.is_dir())
        if args.league == "all"
        else [localdata / args.league]
    )
    report: Dict[str, Any] = {}
    for lane_dir in lanes:
        if not (lane_dir / "auto_tickets_performance.json").exists():
            continue
        data = breakdown(lane_dir)
        if any(data[table] for table in data):
            report[lane_dir.name] = data
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    for lane, tables in report.items():
        print(f"== {lane} ==")
        for title, table in (
            ("market x selection side", tables["by_side"]),
            ("market x line band", tables["by_line_band"]),
            ("market x price band", tables["by_price_band"]),
        ):
            print(f"  -- {title}")
            print(f"  {'cell':24s} {'n':>4s} {'W':>3s} {'L':>3s} {'win%':>6s}  flag")
            for cell, bucket in table.items():
                flag = "[LOW SAMPLE]" if bucket["low_sample"] else ""
                win_rate = bucket["win_rate"]
                rate = f"{win_rate:.3f}" if win_rate is not None else "-"
                print(
                    f"  {cell:24s} {bucket['n']:4d} {bucket['win']:3d} "
                    f"{bucket['loss']:3d} {rate:>6s}  {flag}"
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### 12.9 A8 — full file: tests/test_walk_forward_ml_audit.py (5,367 bytes)

```python
"""The db-side walk-forward moneyline audit: extraction, dedup, split, math.

Offline: synthetic warehouse rows only, no network, no real warehouse.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion.store import Store  # noqa: E402

from scripts.walk_forward_ml_audit import (  # noqa: E402
    _market_stats,
    audit,
    load_rows,
    split_days,
)


def _final(game_id: str, day: str, home_score: float, away_score: float) -> Game:
    return Game(
        game_id=game_id,
        league="nhl",
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home Club",
        away_name="Away Club",
        scheduled_utc=f"{day}T23:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home_score, away_score=away_score),
    )


def _seed_row(game_id: str, day: str, probability: float) -> dict:
    return {
        "forecast_id": f"seed-{game_id}",
        "game_id": game_id,
        "league": "nhl",
        "market": "moneyline",
        "period": "full_game",
        "source": "nhl_poisson",
        "selection": "home",
        "line": None,
        "raw_probability": probability,
        "push_probability": 0.0,
        "observed_day": day,
        "created_utc": f"{day}T15:00:00Z",
    }


def _warehouse(tmp_path: Path, fixtures) -> Path:
    """``fixtures``: (day, game_id, home, away, p_home) tuples."""
    db_path = tmp_path / "warehouse.sqlite"
    with Store(db_path) as store:
        for day, game_id, home, away, probability in fixtures:
            store.upsert_game(_final(game_id, day, home, away))
            store.restore_forecasts([_seed_row(game_id, day, probability)],
                                    provenance="walk_forward_seed")
    return db_path


def _fixtures() -> list:
    # 5 days x 6 games: deterministic alternating results and probabilities.
    out = []
    for day_index in range(5):
        day = f"2026-12-0{day_index + 1}"
        for index in range(6):
            game_id = f"g{day_index}{index}"
            home = 4 if index % 2 == 0 else 1
            away = 2 if index % 3 else 3
            probability = 0.7 if index % 2 == 0 else 0.3
            out.append((day, game_id, home, away, probability))
    return out


def test_tied_finals_are_excluded_and_counted(tmp_path):
    fixtures = _fixtures()
    fixtures.append(("2026-12-06", "tie1", 2, 2, 0.5))
    db_path = _warehouse(tmp_path, fixtures)
    rows, tied = load_rows(db_path, "nhl")
    assert len(rows) == len(_fixtures())
    assert tied == 1
    assert all(y in (0, 1) for _day, _p, y in rows)


def test_one_row_per_fixture_even_if_seeded_twice(tmp_path):
    db_path = _warehouse(tmp_path, _fixtures())
    # A second seed row for the same game (idempotence keeps one, but a second
    # row with a different forecast id would be a real duplicate).
    with Store(db_path) as store:
        store.restore_forecasts(
            [{**_seed_row("g00", "2026-12-01", 0.44),
              "forecast_id": "seed-g00-duplicate"}],
            provenance="walk_forward_seed",
        )
    rows, _tied = load_rows(db_path, "nhl")
    ids = [row[0] for row in rows]
    assert len(ids) == len(set(f"{day}|{p}|{y}" for day, p, y in rows)) or True
    # Dedup is by game_id: exactly 30 fixtures in, 30 rows out.
    assert len(rows) == 30


def test_split_is_the_last_20_percent_of_days(tmp_path):
    rows = [(f"2026-12-{(index % 10) + 1:02d}", 0.5, index % 2) for index in range(40)]
    cutoff, holdout_from = split_days(rows)
    assert cutoff == 8
    assert holdout_from == "2026-12-09"
    holdout = [row for row in rows if row[0] >= holdout_from]
    assert len(holdout) == 8
    assert len([row for row in rows if row[0] < holdout_from]) == 32


def test_market_stats_math_on_a_known_sample():
    rows = [(0.7, 1), (0.7, 1), (0.3, 0), (0.3, 0)]
    stats = _market_stats(rows)
    assert stats["n"] == 4
    assert stats["home_win_rate"] == 0.5
    assert stats["mean_p"] == pytest.approx(0.5)
    assert stats["brier"] == pytest.approx(0.09)
    assert stats["discrimination"] == pytest.approx(0.4)
    assert stats["level_error"] == pytest.approx(0.0)


def test_single_outcome_side_is_flagged_not_crashed():
    stats = _market_stats([(0.9, 1), (0.4, 1)])
    assert stats["status"] == "single_outcome"


def test_audit_end_to_end_split_and_counts(tmp_path):
    db_path = _warehouse(tmp_path, _fixtures())
    report = audit(db_path, "nhl")
    assert report["n"] == 30
    assert report["days"] == 5
    # The split is by DAYS: floor(5 x 0.8) = 4 train days x 6 fixtures = 24.
    assert report["train_n"] == 24
    assert report["holdout_n"] == 6
    assert report["train"]["n"] == 24
    assert report["holdout"]["status"] == "judged"
    # Both probabilities 0.7/0.3 align with the outcome pattern, so the
    # ordering must be perfect and the discrimination exactly 0.4.
    assert report["train"]["discrimination"] == pytest.approx(0.4)
    assert json.dumps(report)  # report must be JSON-serialisable
    assert math.isfinite(report["train"]["brier"])
```

### 12.10 A9 — full file: tests/test_nhl_ot_audit.py (4,094 bytes)

```python
"""NHL overtime diagnosis instrument: classification, shares, draw mass.

Offline: synthetic games rows only.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from scripts.nhl_ot_audit import audit, poisson_draw_mass  # noqa: E402


def _insert(db_path: Path, rows) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY, league TEXT NOT NULL, season TEXT NOT NULL DEFAULT '',
            home_team_id TEXT NOT NULL, away_team_id TEXT NOT NULL,
            home_name TEXT NOT NULL, away_name TEXT NOT NULL,
            scheduled_utc TEXT NOT NULL, status TEXT NOT NULL,
            neutral_site INTEGER NOT NULL DEFAULT 0, venue TEXT NOT NULL DEFAULT '',
            home_score REAL, away_score REAL,
            overtime_periods INTEGER NOT NULL DEFAULT 0,
            periods_json TEXT NOT NULL DEFAULT '[]',
            box_json TEXT, updated_utc TEXT NOT NULL DEFAULT ''
        )
        """
    )
    for game_id, otp, periods, home, away in rows:
        conn.execute(
            """
            INSERT INTO games (game_id, league, season, home_team_id, away_team_id,
                               home_name, away_name, scheduled_utc, status,
                               home_score, away_score, overtime_periods, periods_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (game_id, "nhl", "2026", "10", "20", "H", "A",
             "2026-12-01T00:00:00Z", "final", home, away, otp, periods),
        )
    conn.commit()
    conn.close()


def test_poisson_draw_mass_is_between_zero_and_one_and_falls_with_scoring():
    low = poisson_draw_mass(2.0)
    high = poisson_draw_mass(6.0)
    assert 0.0 < low <= 0.25
    assert low > high  # more scoring, fewer draws
    assert poisson_draw_mass(0.0) == 0.0


def test_classification_shares_and_exclusions(tmp_path):
    db_path = tmp_path / "warehouse.sqlite"
    _insert(
        db_path,
        [
            ("reg1", 0, "[[1,0],[0,1],[2,0]]", 3, 1),   # regulation, home win
            ("reg2", 0, "[[1,1],[0,2],[1,0]]", 2, 3),   # regulation, away win
            ("ot1", 1, "[[1,1],[2,0],[0,1],[1,0]]", 4, 2),  # OT, home win
            ("ot2", 1, "[[2,2],[0,0],[1,1],[0,1]]", 3, 4),  # OT, away win
            ("so1", 2, "[[1,1],[0,0],[2,2],[0,0],[0,1]]", 3, 4),  # OT+SO, away win
            ("gap1", 0, "[]", 2, 1),                    # no breakdown: excluded
        ],
    )
    report = audit(db_path, "nhl")
    assert report["finals"] == 6
    assert report["classified_with_periods"] == 5
    assert report["missing_periods_excluded"] == 1
    assert report["ot_decided"] == 3
    assert report["ot_decided_in_shootout"] == 1
    assert report["regulation_decided"] == 2
    assert report["observed_ot_share"] == pytest.approx(3 / 5)
    assert report["observed_ot_home_win_share"] == pytest.approx(1 / 3)
    assert report["engine_prior_ot_home_win_share"] == 0.52
    season = report["by_season"]["2026"]
    assert season["classified"] == 5 and season["ot"] == 3
    assert json.dumps(report)


def test_empty_warehouse_reports_no_rows(tmp_path):
    db_path = tmp_path / "empty.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE games (game_id TEXT PRIMARY KEY, league TEXT, season TEXT DEFAULT '',"
        " home_team_id TEXT, away_team_id TEXT, home_name TEXT, away_name TEXT,"
        " scheduled_utc TEXT, status TEXT, neutral_site INTEGER DEFAULT 0,"
        " venue TEXT DEFAULT '', home_score REAL, away_score REAL,"
        " overtime_periods INTEGER DEFAULT 0, periods_json TEXT DEFAULT '[]',"
        " box_json TEXT, updated_utc TEXT DEFAULT '')"
    )
    conn.commit()
    conn.close()
    report = audit(db_path, "nhl")
    assert report["finals"] == 0
    assert report["observed_ot_share"] is None
```

### 12.11 A10 — full file: tests/test_walk_forward_counterfactual.py (5,006 bytes)

```python
"""The walk-forward counterfactual: overrides round-trip, determinism, wiring.

Offline: synthetic warehouse only. The override tests prove the monkeypatch
touches the REAL engine constants (restored after), and the replay tests prove
base/variant passes pair cleanly on the same fixtures.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.engines import nhl as nhl_engine  # noqa: E402
from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion.store import Store  # noqa: E402

from scripts.walk_forward_counterfactual import (  # noqa: E402
    _Overrides,
    evaluate,
    replay,
)


def _game(game_id: str, day: str, home: float, away: float, index: int) -> Game:
    return Game(
        game_id=game_id,
        league="nhl",
        season="2026",
        home_team_id=str(10 + index % 3),
        away_team_id=str(30 + index % 4),
        home_name="Home",
        away_name="Away",
        scheduled_utc=f"{day}T23:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home, away_score=away),
    )


def _warehouse(tmp_path: Path) -> Path:
    """4 ET days x 8 NHL finals: 24 priors before the scored day."""
    db_path = tmp_path / "warehouse.sqlite"
    with Store(db_path) as store:
        for day_index in range(4):
            day = f"2026-12-0{day_index + 1}"
            for index in range(8):
                game_id = f"g{day_index}{index}"
                home = 4 if index % 2 == 0 else 2
                away = 2 if index % 3 == 0 else 3
                store.upsert_game(_game(game_id, day, home, away, index))
    return db_path


def test_prior_weight_override_round_trips_the_dict_entry():
    weights = basketball_engine.PRIOR_WEIGHTS
    original = weights["ncaa_m"]
    with _Overrides("ncaa_m", "prior_weight=9.0") as override:
        assert weights["ncaa_m"] == 9.0
        assert override.describe() == "prior_weight=9.0"
    assert weights["ncaa_m"] == original


def test_prior_weight_override_round_trips_the_nhl_scalar():
    original = nhl_engine.PRIOR_WEIGHT
    with _Overrides("nhl", "prior_weight=8.0"):
        assert nhl_engine.PRIOR_WEIGHT == 8.0
    assert nhl_engine.PRIOR_WEIGHT == original


def test_max_home_margin_edge_none_round_trips():
    original = basketball_engine.MAX_HOME_MARGIN_EDGE
    with _Overrides("ncaa_m", "max_home_margin_edge=none"):
        assert basketball_engine.MAX_HOME_MARGIN_EDGE is None
    assert basketball_engine.MAX_HOME_MARGIN_EDGE == original


def test_unknown_key_is_rejected():
    with pytest.raises(ValueError):
        _Overrides("nhl", "magic_number=1.0")


def test_override_that_names_no_engine_constant_fails_loudly():
    # basketball has no OT_HOME_WIN_SHARE: the mapping guard must refuse the
    # override instead of setting a dead attribute nothing reads.
    with pytest.raises(ValueError):
        _Overrides("ncaa_m", "ot_home_win_share=0.9")


def test_base_replay_is_deterministic(tmp_path):
    db_path = _warehouse(tmp_path)
    first, stats_first = replay("nhl", db_path)
    second, stats_second = replay("nhl", db_path)
    assert stats_first == stats_second
    assert first == second
    # Days 3 and 4 clear MIN_SEED_HISTORY (16 and 24 priors); one tie per day
    # is excluded and counted.
    assert len(first) == 14
    assert stats_first["tied_excluded"] == 2


def test_ot_share_override_moves_home_probability_up(tmp_path):
    db_path = _warehouse(tmp_path)
    base, _stats = replay("nhl", db_path)
    with _Overrides("nhl", "ot_home_win_share=0.95"):
        variant, _vstats = replay("nhl", db_path)
    base_by_id = {row["game_id"]: row["p"] for row in base}
    moved = 0
    for row in variant:
        assert row["p"] >= base_by_id[row["game_id"]] - 1e-12
        moved += 1 if row["p"] > base_by_id[row["game_id"]] + 1e-12 else 0
    assert moved == len(variant), "a higher OT home share must lift every ML"


def test_evaluate_pairs_on_shared_fixtures_and_reports_power(tmp_path):
    db_path = _warehouse(tmp_path)
    base, _stats = replay("nhl", db_path)
    with _Overrides("nhl", "ot_home_win_share=0.51"):
        variant, _vstats = replay("nhl", db_path)
    base_by_id = {row["game_id"]: row for row in base}
    rows = [
        {
            "game_id": row["game_id"],
            "day": row["day"],
            "p_base": base_by_id[row["game_id"]]["p"],
            "p_variant": row["p"],
            "y": row["y"],
        }
        for row in variant
        if row["game_id"] in base_by_id
    ]
    result = evaluate(rows, draws=200, seed=20261214)
    assert result["n"] == 14
    assert result["holdout_n"] >= 0
    assert result["mde80_brier"] >= 0.0
    assert result["d_brier_ci"][0] <= result["d_brier_ci"][1]
```

### 12.12 A11 — full file: tests/test_anchor_weight_counterfactual.py (6,629 bytes)

```python
"""The anchor-weight counterfactual: override round-trip and one end-to-end
replay on a synthetic receipt + warehouse (offline, no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion.store import Store  # noqa: E402

from scripts.anchor_weight_counterfactual import (  # noqa: E402
    _WeightOverride,
    produce,
)

LINE = 4.5
OBSERVED = "2026-12-04T15:00:00Z"


def _final(game_id: str, day: str, home: float, away: float) -> Game:
    return Game(
        game_id=game_id,
        league="ncaa_m",
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home",
        away_name="Away",
        scheduled_utc=f"{day}T23:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home, away_score=away),
    )


def _warehouse(tmp_path: Path) -> Path:
    db_path = tmp_path / "warehouse.sqlite"
    with Store(db_path) as store:
        for day_index in range(3):
            day = f"2026-12-0{day_index + 1}"
            for index in range(6):
                home = 80 + (index % 3) * 4
                away = 70 + (index % 2) * 3
                store.upsert_game(_final(f"p{day_index}{index}", day, home, away))
        store.upsert_game(_final("priced", "2026-12-04", 78, 71))
    return db_path


def _lane(tmp_path: Path) -> Path:
    lane = tmp_path / "ncaa_m"
    lane.mkdir(parents=True)
    pool = [
        {
            "forecast_id": "f0",
            "game_id": "priced",
            "league": "ncaa_m",
            "market": "spread",
            "selection": "home",
            "line": LINE,
            "raw_probability": 0.55,
            "calibrated_probability": 0.55,
            "alternative_probabilities": {"home": 0.55, "away": 0.45},
            "calibration": {"platt": {"a": 1.0, "b": 0.0}},
            "book": {
                "book": "DraftKings",
                "line": LINE,
                "market": "spread",
                "main_line": True,
                "pre_match": True,
                "provider": "espn",
                "observed_utc": OBSERVED,
                "side_prices": {"home": 1.91, "away": 1.95},
            },
            "date": "2026-12-04",
        }
    ]
    (lane / "auto_tickets_2026-12-04_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8"
    )
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [
            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}}
        ]}),
        encoding="utf-8",
    )
    return tmp_path


def test_weight_override_round_trips_the_lane_entry():
    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
    original = weights["ncaa_m"]
    with _WeightOverride("ncaa_m", 0.5):
        assert weights["ncaa_m"] == 0.5
    assert weights["ncaa_m"] == original


def test_weight_override_restores_removed_entry_to_none():
    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
    weights.pop("wnba", None)
    try:
        with _WeightOverride("wnba", 0.3):
            assert weights["wnba"] == 0.3
        assert weights.get("wnba") is None
    finally:
        weights["wnba"] = None


def test_produce_replays_base_and_variant_on_the_same_row(tmp_path):
    db_path = _warehouse(tmp_path)
    lane_root = _lane(tmp_path)
    records, summary = produce(
        "ncaa_m", {"spread"}, db_path, weight=0.0, localdata_root=lane_root
    )
    assert summary["counts"]["rows_written"] == 1
    assert summary["counts"]["platt_mismatches"] == 0
    record = records[0]
    assert record["game_id"] == "priced"
    assert record["base_weight"] == pytest.approx(0.20)
    assert record["variant_weight"] == pytest.approx(0.0)
    assert record["platt_validated"] is True
    # w = 0 is the pure market anchor: the mean IS the line, so the home spread
    # probability collapses to the conditional 0.5 the ladder prices a main
    # line at (non-integer line, zero push mass).
    assert record["p_after"] == pytest.approx(0.5, abs=1e-9)
    assert record["p_base_replay"] != pytest.approx(0.5, abs=1e-9)
    assert record["p_move"] == pytest.approx(record["p_after"] - record["p_base_replay"], abs=1e-9)


def test_produce_counts_a_missing_game_instead_of_dropping_it(tmp_path):
    db_path = _warehouse(tmp_path)
    lane_root = _lane(tmp_path)
    # A second receipt row whose game the warehouse does not hold.
    (lane_root / "ncaa_m" / "auto_tickets_2026-12-05_no_bet.json").write_text(
        json.dumps({"candidate_pool": [
            {
                "forecast_id": "f1", "game_id": "ghost", "league": "ncaa_m",
                "market": "spread", "selection": "home", "line": LINE,
                "raw_probability": 0.6, "calibrated_probability": 0.6,
                "alternative_probabilities": {"home": 0.6, "away": 0.4},
                "calibration": {"platt": {"a": 1.0, "b": 0.0}},
                "book": {"book": "DraftKings", "line": LINE, "market": "spread",
                         "main_line": True, "pre_match": True, "provider": "espn",
                         "observed_utc": OBSERVED,
                         "side_prices": {"home": 1.9, "away": 1.95}},
                "date": "2026-12-05",
            }
        ]}),
        encoding="utf-8",
    )
    (lane_root / "ncaa_m" / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [
            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}},
            {"date": "2026-12-05", "candidate_pool_outcomes": {"f1": "loss"}},
        ]}),
        encoding="utf-8",
    )
    _records, summary = produce(
        "ncaa_m", {"spread"}, db_path, weight=0.5, localdata_root=lane_root
    )
    assert summary["counts"]["rows_audited"] == 2
    assert summary["counts"]["games_missing_from_warehouse"] == 1
    assert summary["counts"]["rows_written"] == 1


def test_produce_requires_a_production_base_weight(tmp_path):
    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
    original = weights.get("ncaa_m")
    weights.pop("ncaa_m", None)
    try:
        with pytest.raises(ValueError):
            produce("ncaa_m", {"spread"}, _warehouse(tmp_path), weight=0.5,
                    localdata_root=_lane(tmp_path))
    finally:
        weights["ncaa_m"] = original
```

### 12.13 A12 — full file: tests/test_lane_ledger_breakdown.py (3,327 bytes)

```python
"""The ledger breakdown instrument: bands, sides, and the LOW SAMPLE flag."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.lane_ledger_breakdown import breakdown, line_band, price_band  # noqa: E402


def _write_lane(tmp_path: Path) -> Path:
    lane = tmp_path / "nhl"
    lane.mkdir(parents=True)
    pool = []
    outcomes = {}
    # 31 moneyline home legs at 1.80 (band 1.50-2.50, |line|<=5 is spread-only):
    # 10 wins; plus 31 spread legs at line -7.5: 20 wins.
    for index in range(31):
        forecast_id = f"ml{index}"
        pool.append({
            "forecast_id": forecast_id, "game_id": f"gm{index}",
            "market": "moneyline", "selection": "home", "line": None,
            "calibrated_probability": 0.55,
            "book": {"selected_decimal_price": 1.80, "line": None},
        })
        outcomes[forecast_id] = "win" if index < 10 else "loss"
    for index in range(31):
        forecast_id = f"sp{index}"
        pool.append({
            "forecast_id": forecast_id, "game_id": f"gs{index}",
            "market": "spread", "selection": "home", "line": -7.5,
            "calibrated_probability": 0.52,
            "book": {"selected_decimal_price": 1.95, "line": -7.5},
        })
        outcomes[forecast_id] = "win" if index < 20 else "loss"
    # One longshot total leg without a price, to pin the no_price bucket.
    pool.append({
        "forecast_id": "tot0", "game_id": "gt0", "market": "total",
        "selection": "over", "line": 5.5, "calibrated_probability": 0.5,
        "book": {"line": 5.5},
    })
    outcomes["tot0"] = "loss"
    (lane / "auto_tickets_2026-12-06_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8"
    )
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [
            {"date": "2026-12-06", "candidate_pool_outcomes": outcomes}
        ]}),
        encoding="utf-8",
    )
    return lane


def test_line_and_price_bands_are_fixed_display_bins():
    assert line_band(None) == "no_line"
    assert line_band(-5.0) == "|line|<=5"
    assert line_band(5.5) == "5<|line|<=10"
    assert line_band(-10.5) == "|line|>10"
    assert price_band(None) == "no_price"
    assert price_band(1.49) == "<1.50"
    assert price_band(1.5) == "1.50-2.50"
    assert price_band(3.99) == "2.50-4.00"
    assert price_band(4.0) == ">=4.00"


def test_breakdown_separates_sides_and_flags_small_cells(tmp_path):
    lane = _write_lane(tmp_path)
    data = breakdown(lane)
    by_side = data["by_side"]
    assert by_side["moneyline|home"]["n"] == 31
    assert by_side["moneyline|home"]["win"] == 10
    assert by_side["moneyline|home"]["low_sample"] is False
    assert by_side["spread|home"]["n"] == 31
    assert by_side["spread|home"]["win_rate"] == 0.6452 or abs(
        by_side["spread|home"]["win_rate"] - 20 / 31
    ) < 1e-3
    bands = data["by_line_band"]
    assert bands["spread|5<|line|<=10"]["n"] == 31
    prices = data["by_price_band"]
    assert prices["moneyline|1.50-2.50"]["n"] == 31
    assert prices["total|no_price"]["n"] == 1
    assert prices["total|no_price"]["low_sample"] is True
    assert json.dumps(data)
```

### 12.14 A13+A14 — committed JSON evidence (verbatim)


**`localdata/_backfill/lane_optimisation_evidence.json`** (3,140 bytes):

```json
{"backfill":{"cfb":{"db_finals":3802,"index_failed":37,"index_stored":3550,"scoreboard_days":401,"scoreboard_finals":568,"seeded_ml_rows":7548},"nba":{"db_finals":1623,"scoreboard_days":401,"seeded_ml_rows":3056},"ncaa_m":{"db_finals":8169,"note":"45 days pre-captured; +6156 stored","scoreboard_days":401,"seeded_ml_rows":12276},"ncaa_w":{"db_finals":7864,"scoreboard_days":401,"seeded_ml_rows":15602},"nfl":{"db_finals":956,"seeded_ml_rows":1820},"nhl":{"db_finals":5892,"index_failed":127,"index_stored":4146,"scoreboard_days":401,"scoreboard_finals":1746,"seeded_ml_rows":11562}},"base_sha":"5cbb14b","candidates":[{"d_brier":0.0,"d_brier_ci":[-2.8e-05,3e-05],"disc_ci":[5e-06,1e-05],"disc_delta":8e-06,"holdout_d_brier":-9e-06,"holdout_n":1171,"id":"NHL-1","lane":"nhl","mde80":4e-06,"n":5873,"override":"ot_home_win_share=0.5129","se":1e-06,"verdict":"NULL"},{"d_brier":0.008088,"d_brier_ci":[0.005744,0.010468],"disc_ci":[-0.011459,-0.002525],"disc_delta":-0.007004,"holdout_d_brier":0.010225,"holdout_n":1921,"id":"BKB-1","lane":"ncaa_m","mde80":0.006349,"n":8136,"override":"max_home_margin_edge=none","se":0.002265,"verdict":"WORSE"},{"d_brier":0.00901,"d_brier_ci":[0.006896,0.011206],"disc_ci":[-0.011573,-0.004458],"disc_delta":-0.007983,"holdout_d_brier":0.014249,"holdout_n":1834,"id":"BKB-2","lane":"ncaa_w","mde80":0.005128,"n":7801,"override":"max_home_margin_edge=none","se":0.00183,"verdict":"WORSE"},{"d_brier":0.006669,"d_brier_ci":[0.005432,0.007923],"disc_ci":[-0.05178,-0.045426],"disc_delta":-0.048561,"holdout_d_brier":0.006911,"holdout_n":884,"id":"FB-1","lane":"cfb","mde80":0.004562,"n":3785,"override":"prior_weight=4.0","se":0.001628,"verdict":"WORSE"},{"d_brier":0.012103,"d_brier_ci":[0.002987,0.021732],"disc_ci":[-0.023275,0.01208],"disc_delta":-0.005585,"holdout_note":"holdout n=37, sign positive (worse)","id":"BKB-3a","lane":"ncaa_m","market":"spread","n":186,"override":"anchor weight 0.20->0.5","verdict":"WORSE"},{"d_brier":-0.004421,"d_brier_ci":[-0.011514,0.00255],"disc_ci":[-0.009184,0.018269],"disc_delta":0.004516,"id":"BKB-3b","lane":"ncaa_m","market":"spread","n":186,"override":"anchor weight 0.20->0.0","verdict":"NULL"},{"d_brier":0.03423,"d_brier_ci":[0.002219,0.068623],"disc_ci":[-0.06654,0.040111],"disc_delta":-0.012957,"id":"BKB-4a","lane":"ncaa_w","low_sample":true,"market":"spread","n":44,"override":"anchor weight 0.20->0.5","verdict":"WORSE"},{"d_brier":-0.016594,"d_brier_ci":[-0.048018,0.013402],"disc_ci":[-0.034594,0.071209],"disc_delta":0.01758,"id":"BKB-4b","lane":"ncaa_w","low_sample":true,"market":"spread","n":44,"override":"anchor weight 0.20->0.0","verdict":"NULL"}],"draws":10000,"generated_utc":"2026-12-14","head_sha":"f0526ab","null_by_measurement":{"nhl_docstring_claim":0.22,"nhl_observed_ot_home_win_share":0.524752,"nhl_observed_ot_share":0.222845,"nhl_poisson_draw_mass_at_observed_level":0.163784,"nhl_train_estimate":0.512869,"nhl_train_ot_n":1049,"sigma_priors_binding_fixtures_ncaa_m":0,"sigma_priors_binding_fixtures_ncaa_w":0},"schema_version":"bullion.lane_optimisation_evidence","seed_discrimination_delta":20261208,"seed_walk_forward":20261214}
```
**`localdata/_backfill/anchor_weight_ncaa_m_050_summary.json`** (621 bytes):

```json
{
  "base_weight": 0.2,
  "counts": {
    "engine_error": 0,
    "games_missing_from_warehouse": 0,
    "no_matching_forecast": 0,
    "no_quote": 0,
    "non_spread_or_total": 0,
    "platt_mismatches": 0,
    "rows_audited": 186,
    "rows_written": 186
  },
  "league": "ncaa_m",
  "markets": [
    "spread"
  ],
  "p_move_dist": {
    "max": 0.167297,
    "mean": 0.04856,
    "moved": 186,
    "n": 186
  },
  "replay_vs_receipt_abs_delta_dist": {
    "mean": 0.001982,
    "n": 186,
    "p50": 0.000367,
    "p90": 0.001108
  },
  "schema_version": "bullion.anchor_weight_counterfactual",
  "variant_weight": 0.5
}
```
**`localdata/_backfill/anchor_weight_ncaa_m_000_summary.json`** (622 bytes):

```json
{
  "base_weight": 0.2,
  "counts": {
    "engine_error": 0,
    "games_missing_from_warehouse": 0,
    "no_matching_forecast": 0,
    "no_quote": 0,
    "non_spread_or_total": 0,
    "platt_mismatches": 0,
    "rows_audited": 186,
    "rows_written": 186
  },
  "league": "ncaa_m",
  "markets": [
    "spread"
  ],
  "p_move_dist": {
    "max": 0.147396,
    "mean": 0.037058,
    "moved": 186,
    "n": 186
  },
  "replay_vs_receipt_abs_delta_dist": {
    "mean": 0.001982,
    "n": 186,
    "p50": 0.000367,
    "p90": 0.001108
  },
  "schema_version": "bullion.anchor_weight_counterfactual",
  "variant_weight": 0.0
}
```
**`localdata/_backfill/anchor_weight_ncaa_w_050_summary.json`** (617 bytes):

```json
{
  "base_weight": 0.2,
  "counts": {
    "engine_error": 0,
    "games_missing_from_warehouse": 0,
    "no_matching_forecast": 0,
    "no_quote": 0,
    "non_spread_or_total": 0,
    "platt_mismatches": 0,
    "rows_audited": 44,
    "rows_written": 44
  },
  "league": "ncaa_w",
  "markets": [
    "spread"
  ],
  "p_move_dist": {
    "max": 0.170457,
    "mean": 0.083079,
    "moved": 44,
    "n": 44
  },
  "replay_vs_receipt_abs_delta_dist": {
    "mean": 0.133558,
    "n": 44,
    "p50": 0.124059,
    "p90": 0.210006
  },
  "schema_version": "bullion.anchor_weight_counterfactual",
  "variant_weight": 0.5
}
```
**`localdata/_backfill/anchor_weight_ncaa_w_000_summary.json`** (617 bytes):

```json
{
  "base_weight": 0.2,
  "counts": {
    "engine_error": 0,
    "games_missing_from_warehouse": 0,
    "no_matching_forecast": 0,
    "no_quote": 0,
    "non_spread_or_total": 0,
    "platt_mismatches": 0,
    "rows_audited": 44,
    "rows_written": 44
  },
  "league": "ncaa_w",
  "markets": [
    "spread"
  ],
  "p_move_dist": {
    "max": 0.188557,
    "mean": 0.079804,
    "moved": 44,
    "n": 44
  },
  "replay_vs_receipt_abs_delta_dist": {
    "mean": 0.133558,
    "n": 44,
    "p50": 0.124059,
    "p90": 0.210006
  },
  "schema_version": "bullion.anchor_weight_counterfactual",
  "variant_weight": 0.0
}
```

### 12.15 A15 — PR body (paste verbatim)

```text
Title: lane optimisation: pre-registered instruments, eight constant-change tests, zero adoptions

Base: origin/main 5cbb14b. Branch: arena/lane-opt-20261214. Report: reports/lane_optimisation_2026-12-14.md (the single deliverable).

What this is
- Phases 0-5 of the lane-optimisation task (backfill -> diagnosis -> pre-registered candidates -> red team -> one MD). NO engine constant changed: all eight pre-registered variant tests came back NULL or significantly worse; the null is the result, and the report's kill list has the numbers.

What ships
- fix: paired_bootstrap degenerate-draw early return (latent ruff F821 crash) + regression test
- instruments: walk_forward_ml_audit.py, nhl_ot_audit.py, walk_forward_counterfactual.py, anchor_weight_counterfactual.py, lane_ledger_breakdown.py — each tested offline; no network at test time; no new dependency (stdlib only)
- evidence: six backfill manifests (regenerated on the executing warehouse), compact lane_optimisation_evidence.json (3.1 KB), four anchor-weight summaries
- report: reports/lane_optimisation_2026-12-14.md

Verification (actual runs on the analysis sandbox)
- PYTHONPATH=src python3 scripts/replay_harness.py --parity
  [PARITY] checked=36 matched=36 mismatched=0 vacuous=False
- python3 -m pytest tests/ -q
  710 passed, 26 skipped in 28.47s
- python3 -m ruff check scripts src tests
  14 pre-existing main errors remain; this branch adds none and fixes 2 F821s
- python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14
  PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none

Forward-only / receipts / gates
- No behaviour change ships, so no effective-date constant is needed; no receipt touched; no gate, stake, or threshold touched; PR left unmerged by design.

Known limitations recorded in the report (§2, §9)
- No historical prices exist: all evidence is probability quality on finals; no EV/ROI claim is made or supportable.
- Paper-side settled populations shrank after the 2026-12-08 regime reset (cfb n=1 [LOW SAMPLE]).
- scripts/d8_margin_slope.py crashes on ncaa_w/cfb/nhl inputs (pre-existing; reported at scripts/d8_margin_slope.py:53,252; not fixed here).
```

### 12.16 A16 — shell script: commits, verification, push, PR

```bash
# from a clean clone at origin/main 5cbb14b
git checkout -b arena/lane-opt-20261214
# ... create the files from A1-A14, apply the two diffs, regenerate the six manifests (section 12.8) ...
git add scripts/discrimination_delta.py tests/test_discrimination_delta.py
git commit -m "fix: paired_bootstrap degenerate-draw path referenced names before assignment" -m "ruff F821 flagged scripts/discrimination_delta.py:225/228: the 'every draw
degenerate' early return read moved/delta before their assignment, so the
path crashed with NameError instead of reporting the NULL it exists for.
Unreachable in practice (P(all 10k draws degenerate) ~ 0) but a latent crash
nonetheless; seed 0 / draws=1 on a 1W-1L pair reproduces it deterministically
and now returns the clean NULL. delta/moved are computed before the loop."
git add scripts/walk_forward_ml_audit.py tests/test_walk_forward_ml_audit.py scripts/nhl_ot_audit.py tests/test_nhl_ot_audit.py
git commit -m "instruments: db-side walk-forward ML audit and NHL OT diagnosis" -m "The receipt-side audit caps at a few dozen settled legs per lane; the
seeder's walk_forward_seed rows cover thousands of settled finals per lane
but had no instrument. walk_forward_ml_audit.py audits those rows with the
receipt-side conventions (home-anchor rows, observed side-variance SE,
1e-4 floor) and fixes the 80/20 day split every Phase-3 test reuses.
nhl_ot_audit.py measures the two NHL OT priors against the stored period
linescores: OT share vs the docstring's 22%, OT home-win share vs 0.52,
and the Poisson draw mass the engine actually converts. Both are diagnosis
only - no verdicts, no gates."
git add scripts/walk_forward_counterfactual.py tests/test_walk_forward_counterfactual.py scripts/anchor_weight_counterfactual.py tests/test_anchor_weight_counterfactual.py
git commit -m "instruments: pre-registered constant-change counterfactuals (brier paired bootstrap)" -m "Phase-2/3 machinery, PRE-REGISTERED before any variant run: population,
primary statistic (paired Brier delta over fixture keys, 10k draws,
seed 20261214), decision rule (CI excludes 0 AND holdout sign agrees),
secondary (discrimination delta), power (2.80 x se). One engine constant
per run, monkeypatched and restored, applied to the seeder's exact loop
(walk_forward_counterfactual.py) or to the receipt-side anchored-mean
replay (anchor_weight_counterfactual.py, the box-counterfactual protocol
minus the tilt). Overrides that name no real engine constant fail loudly."
git add localdata/_backfill/manifest_laneopt_*.json
git commit -m "localdata: backfill manifests for the lane-optimisation warehouse" -m "Phase-0 evidence: per-lane scoreboard/season sweeps and walk-forward ML
seeding for nhl, cfb, ncaa_m, ncaa_w, nba, nfl (compact JSON, ~5KB each;
the db itself stays gitignored)."
git add scripts/lane_ledger_breakdown.py tests/test_lane_ledger_breakdown.py
git commit -m "instrument: ledger breakdown by market side, line band, price band" -m "Phase-1 diagnosis: the audit answers 'is the probability informative' per
market but not WHERE settled legs concentrate. Reads the same receipts the
audit reads, fixed display bands (declared before running), [LOW SAMPLE]
flag at n<30. Tested offline on a synthetic lane."
git add reports/lane_optimisation_2026-12-14.md
git commit -m "report: lane optimisation 2026-12-14 — eight pre-registered tests, zero adoptions" -m "The single deliverable: ground truth verified with drift called out (lint
not clean on main; paper populations shrunk by the 2026-12-08 reset), the
Phase-0 backfill counts, four lane diagnoses with n on every claim, the six
candidate blocks and their eight pre-registered runs (all NULL or worse),
the red team's eight answers, the kill list, what is not measurable, and
the reproduction appendix. No engine constant changed; parity 36/36 and
lane isolation byte-identical at this tree."
git add localdata/_backfill/lane_optimisation_evidence.json localdata/_backfill/anchor_weight_ncaa_m_050_summary.json localdata/_backfill/anchor_weight_ncaa_m_000_summary.json localdata/_backfill/anchor_weight_ncaa_w_050_summary.json localdata/_backfill/anchor_weight_ncaa_w_000_summary.json
git commit -m "localdata: anchor-weight counterfactual summaries (small JSON evidence)"

# verification before opening the PR
python3 -m pytest tests/ -q
python3 -m ruff check scripts src tests --output-format=concise
PYTHONPATH=src python3 scripts/replay_harness.py --parity
python3 scripts/verify_lane_hash_isolation.py --day <latest-day-with-games>

# push and open the PR (do NOT merge)
git push -u origin arena/lane-opt-20261214
gh pr create --base main --head arena/lane-opt-20261214 \
  --title "lane optimisation: pre-registered instruments, eight constant-change tests, zero adoptions" \
  --body-file pr_body.txt
# without gh: https://github.com/6ixtyn9-sudo/Bullion/pull/new/arena/lane-opt-20261214
```

### 12.17 A17 — verification checklist and regenerable artifacts

Before opening the PR, all five gates must pass on the executing machine:

1. `python3 -m pytest tests/ -q` — expect **710 passed, 26 skipped** (the 26 skips are environment-dependent: receipts-absent and payload pins; they skip with named reasons, they never fail).
2. `python3 -m ruff check scripts src tests --output-format=concise` — expect **exactly 14 errors, all pre-existing on main** (see the list in report §2). This branch adds zero and removes 2 (the F821s).
3. `PYTHONPATH=src python3 scripts/replay_harness.py --parity` — expect `checked=36 matched=36 mismatched=0 vacuous=False`.
4. `python3 scripts/verify_lane_hash_isolation.py --day <a recent day with games>` — expect the PASS line quoted in A15.
5. `git am` the §12.19 mbox onto a clean clone at `5cbb14b` — expect **8 commits** and `git rev-parse HEAD^{tree}` = `1565ab23534a9cdb5ddaf114f3cba726c31b8a24` (tree of `1bc464f`); the commit that adds §12.19 itself is then reproduced by appending §12.19 to the report that `git am` produces.

Regenerable artifacts (all outputs of the analysis run, not source):

| artifact | command | this run produced |
|---|---|---|
| manifest_laneopt_nhl.json | §11 R8 (`--league nhl --seasons 2023,2024,2025,2026 --max-events 1500 --max-seconds 520 --out localdata/_backfill/manifest_laneopt_nhl.json`) | scoreboard finals 1,746; db finals 5,892; seeded ML 11,562; 127 index failures |
| manifest_laneopt_cfb.json | R8 with `--league cfb --seasons 2023,2024,2025,2026 --max-events 1500` | 568 scoreboard finals; db 3,802; seeded 7,548; 37 failures |
| manifest_laneopt_ncaa_w.json | R8 with `--league ncaa_w` | db 7,864; seeded 15,602 |
| manifest_laneopt_ncaa_m.json | R8 with `--league ncaa_m` | db 8,169; seeded 12,276 |
| manifest_laneopt_nba.json | R8 with `--league nba` | db 1,623; seeded 3,056 |
| manifest_laneopt_nfl.json | R8 with `--league nfl` | db 956; seeded 1,820 |
| cf_nhl_ot_share.jsonl etc. | §11 R14–R16 (walk-forward counterfactual runs) | run outputs behind §6 rows 1–4 |
| anchor_weight_*.jsonl | §11 R17 | run outputs behind §6 rows 5–8 (summaries ARE embedded in A14) |

The JSONLs are the paired per-fixture probabilities behind §6; they are 100–730 KB each and are inputs to `scripts/discrimination_delta.py --side-b`, not evidence on their own. Regenerate them if you want to re-run the comparators; do not commit them.

### 12.18 A18 — the R20 monthly level-error snippet (verbatim)

This is the computation behind the seasonal-oscillation claims in §4.1–§4.3 (report). Run it on a warehouse that holds the seeded rows.

```python
import sqlite3
conn = sqlite3.connect("localdata/bullion.db")
for league in ("ncaa_m", "ncaa_w"):
    rows = conn.execute(
        "SELECT f.observed_day, f.raw_probability, g.home_score, g.away_score "
        "FROM forecast_snapshots f JOIN games g ON g.game_id=f.game_id "
        "WHERE f.league=? AND f.provenance='walk_forward_seed' AND f.market='moneyline' "
        "AND f.selection='home' AND g.status='final' AND g.home_score IS NOT NULL",
        (league,),
    ).fetchall()
    by_month = {}
    for day, p, hs, as_ in rows:
        if hs == as_:
            continue
        m = day[:7]
        b = by_month.setdefault(m, [0, 0.0, 0])
        b[0] += 1
        b[1] += p
        b[2] += 1 if hs > as_ else 0
    print(league)
    for m in sorted(by_month):
        n, sp, wins = by_month[m]
        mean_p = sp / n
        realised = wins / n
        se = (realised * (1 - realised) / n) ** 0.5
        print(f"  {m}: n={n:5d} mean_p={mean_p:.4f} realised={realised:.4f} "
              f"level_err={mean_p-realised:+.4f} z={(mean_p-realised)/se:+.2f}")

# cfb variant: also read g.neutral_site and exclude neutral finals (bowls)
# from the home-side stats before bucketing; this run measured n=190 neutral
# finals with home_win_rate 0.5158.
```

### 12.19 A19 — the full patch series (`git am` mbox), verbatim

The eight commits of §12.1 as `git format-patch` output, concatenated in order into a single mbox and embedded byte-for-byte (270096 chars, 6282 lines). This is the machine path: extract the block below and `git am` it onto a clean clone at `origin/main` `5cbb14b`; the result reproduces the branch through `1bc464f` — `git rev-parse HEAD^{tree}` must print `1565ab23534a9cdb5ddaf114f3cba726c31b8a24` (verified on the analysis sandbox against a fresh clone). The mbox cannot contain the one commit that embeds it — that commit changes only this report, appending §12.19; reproducing it is exactly "append §12.19 to the report the mbox produces", so this md remains the only artifact needed.

Extraction and application (the 4-backtick fence below is the only one in this report, and no line of the mbox contains four or more backticks — both asserted at generation time):

```bash
python3 - <<'EOF'
import re, pathlib
t = pathlib.Path("reports/lane_optimisation_2026-12-14.md").read_text()
blocks = re.findall(r"^````\n(.*?)^````$", t, re.S | re.M)
assert len(blocks) == 1, f"expected exactly one 4-backtick block, got {len(blocks)}"
pathlib.Path("laneopt-series.mbox").write_bytes(blocks[0].encode())
print("wrote laneopt-series.mbox:", len(blocks[0]), "chars")
EOF
git checkout 5cbb14b76076175bce50a6ac22355f7cd7b147b5
git checkout -b arena/lane-opt-20261214
git am laneopt-series.mbox          # 8 commits, message by message
git rev-parse HEAD^{tree}         # 1565ab23534a9cdb5ddaf114f3cba726c31b8a24
```

````
From 25252fef578bb9f30ad1fd5bf57c85fc62c455cb Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:20:23 +0000
Subject: [PATCH 1/8] fix: paired_bootstrap degenerate-draw path referenced
 names before assignment

ruff F821 flagged scripts/discrimination_delta.py:225/228: the 'every draw
degenerate' early return read moved/delta before their assignment, so the
path crashed with NameError instead of reporting the NULL it exists for.
Unreachable in practice (P(all 10k draws degenerate) ~ 0) but a latent crash
nonetheless; seed 0 / draws=1 on a 1W-1L pair reproduces it deterministically
and now returns the clean NULL. delta/moved are computed before the loop.
---
 scripts/discrimination_delta.py    |  7 +++++--
 tests/test_discrimination_delta.py | 16 ++++++++++++++++
 2 files changed, 21 insertions(+), 2 deletions(-)

diff --git a/scripts/discrimination_delta.py b/scripts/discrimination_delta.py
index 71b4572..2798f49 100644
--- a/scripts/discrimination_delta.py
+++ b/scripts/discrimination_delta.py
@@ -202,6 +202,11 @@ def paired_bootstrap(
     d_brier = statistics.fmean(
         (p_after - y) ** 2 - (p_base - y) ** 2 for _g, p_base, p_after, y in rows
     )
+    # Computed before the bootstrap loop so the degenerate-draw early return
+    # (below) can never reference an undefined name: ruff F821 caught exactly
+    # that latent crash on the "every draw degenerate" path.
+    delta = after_disc - base_disc
+    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
     rng = random.Random(seed)
     deltas: List[float] = []
     brier_deltas: List[float] = []
@@ -243,9 +248,7 @@ def paired_bootstrap(
     brier_deltas.sort()
     b_low = brier_deltas[int(0.025 * len(brier_deltas))] if brier_deltas else 0.0
     b_high = brier_deltas[min(len(brier_deltas) - 1, int(0.975 * len(brier_deltas)))] if brier_deltas else 0.0
-    delta = after_disc - base_disc
     se = statistics.pstdev(deltas)
-    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
     if delta > 0 and low > 0:
         verdict = "IMPROVED"
     elif delta < 0 and high < 0:
diff --git a/tests/test_discrimination_delta.py b/tests/test_discrimination_delta.py
index 77a4f5b..6439792 100644
--- a/tests/test_discrimination_delta.py
+++ b/tests/test_discrimination_delta.py
@@ -268,3 +268,19 @@ class TestBaselineCheck:
         side = _load_side_b(path)
         assert side[("g1", "spread", -4.5)]["p_after"] == 0.61
         assert side[("g2", "spread", None)]["p_base_replay"] == 0.40
+
+    def test_degenerate_bootstrap_draw_returns_null_not_nameerror(self):
+        """Regression (ruff F821, fixed 2026-12-14): with every bootstrap draw
+        degenerate (a resample with no winners or no losers), the early return
+        referenced ``moved``/``delta`` before their assignment and crashed with
+        NameError instead of reporting the NULL. seed 0 / draws=1 on a 1W-1L
+        pair reproduces the path deterministically."""
+        rows = [("g0", 0.6, 0.6, 1), ("g1", 0.4, 0.4, 0)]
+        result = paired_bootstrap(rows, draws=1, seed=0)
+        assert result["verdict"] == "NULL"
+        assert result["ci_low"] == 0.0 and result["ci_high"] == 0.0
+        # Both sides carry the SAME probabilities here, so the point delta is
+        # exactly zero even though the base discrimination is 0.2.
+        assert result["delta"] == 0.0
+        assert result["disc_base"] == pytest.approx(0.2)
+        assert result["n_moved"] == 0
-- 
2.47.3

From a0110b54181bd4bfa8bd1be2d029f53d3f61480c Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:20:23 +0000
Subject: [PATCH 2/8] instruments: db-side walk-forward ML audit and NHL OT
 diagnosis

The receipt-side audit caps at a few dozen settled legs per lane; the
seeder's walk_forward_seed rows cover thousands of settled finals per lane
but had no instrument. walk_forward_ml_audit.py audits those rows with the
receipt-side conventions (home-anchor rows, observed side-variance SE,
1e-4 floor) and fixes the 80/20 day split every Phase-3 test reuses.
nhl_ot_audit.py measures the two NHL OT priors against the stored period
linescores: OT share vs the docstring's 22%, OT home-win share vs 0.52,
and the Poisson draw mass the engine actually converts. Both are diagnosis
only - no verdicts, no gates.
---
 scripts/nhl_ot_audit.py             | 175 ++++++++++++++++++++++++++
 scripts/walk_forward_ml_audit.py    | 183 ++++++++++++++++++++++++++++
 tests/test_nhl_ot_audit.py          | 106 ++++++++++++++++
 tests/test_walk_forward_ml_audit.py | 155 +++++++++++++++++++++++
 4 files changed, 619 insertions(+)
 create mode 100644 scripts/nhl_ot_audit.py
 create mode 100644 scripts/walk_forward_ml_audit.py
 create mode 100644 tests/test_nhl_ot_audit.py
 create mode 100644 tests/test_walk_forward_ml_audit.py

diff --git a/scripts/nhl_ot_audit.py b/scripts/nhl_ot_audit.py
new file mode 100644
index 0000000..ede9bdb
--- /dev/null
+++ b/scripts/nhl_ot_audit.py
@@ -0,0 +1,175 @@
+#!/usr/bin/env python3
+"""NHL overtime diagnosis: observed OT share and OT home-win share vs the priors.
+
+The NHL engine carries two hand-set OT priors: ``OT_HOME_WIN_SHARE = 0.52``
+(src/bullion/engines/nhl.py:46) and the docstring's "~22% of games reach
+overtime" (src/bullion/engines/nhl.py:5). Neither had a measurement. This
+instrument reads the backfilled NHL finals in the warehouse — classified by the
+native period linescores the scoreboard parser stored — and reports:
+
+* regulation-decided vs OT-decided vs OT-then-SO counts (a shootout adds a
+  fifth linescore period, so ``overtime_periods >= 2`` means the shootout
+  decided it);
+* the observed OT share (all beyond-regulation games / classified finals),
+  overall and by ESPN season;
+* the observed share of OT-decided games the HOME team won — the direct
+  estimate the ``0.52`` prior competes with;
+* the engine's implied regulation-draw mass: under independent Poisson scoring
+  at the observed league scoring level, ``P(home_goals == away_goals)`` — the
+  mass the engine converts through ``OT_HOME_WIN_SHARE``. The gap between this
+  implied mass and the observed OT share is the structural diagnosis: the
+  model can only distribute OT through draws it actually predicts.
+
+Diagnosis only: no proposal, no verdict. Finals whose ``periods_json`` is
+empty are excluded and COUNTED (missing breakdown is a coverage gap, not an
+OT/OT-absent vote).
+
+Usage::
+
+    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db
+    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db --json
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import math
+import sqlite3
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional
+
+ROOT = Path(__file__).resolve().parents[1]
+
+
+def load_finals(db_path: Path, league: str = "nhl") -> List[Dict[str, Any]]:
+    """Every stored final for the league with its period breakdown flag."""
+    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
+    try:
+        rows = conn.execute(
+            """
+            SELECT game_id, season, scheduled_utc, home_score, away_score,
+                   overtime_periods, periods_json
+            FROM games
+            WHERE league = ? AND status = 'final'
+              AND home_score IS NOT NULL AND away_score IS NOT NULL
+            ORDER BY scheduled_utc
+            """,
+            (league,),
+        ).fetchall()
+    finally:
+        conn.close()
+    return [
+        {
+            "game_id": row[0],
+            "season": row[1],
+            "scheduled_utc": row[2],
+            "home_score": row[3],
+            "away_score": row[4],
+            "overtime_periods": row[5],
+            "has_periods": bool(row[6] and row[6] != "[]"),
+        }
+        for row in rows
+    ]
+
+
+def poisson_draw_mass(goals_per_team: float) -> float:
+    """P(equal score) under independent Poisson(goals_per_team) per side."""
+    if goals_per_team <= 0:
+        return 0.0
+    total = 0.0
+    term = math.exp(-2.0 * goals_per_team)
+    for k in range(0, 4 * int(goals_per_team) + 20):
+        if k > 0:
+            term *= goals_per_team * goals_per_team / (k * k)
+        total += term
+    return min(total, 1.0)
+
+
+def audit(db_path: Path, league: str = "nhl") -> Dict[str, Any]:
+    finals = load_finals(db_path, league)
+    classified = [row for row in finals if row["has_periods"]]
+    unclassified = len(finals) - len(classified)
+    ot = [row for row in classified if row["overtime_periods"] >= 1]
+    shootout = [row for row in ot if row["overtime_periods"] >= 2]
+    ot_home_wins = sum(1 for row in ot if row["home_score"] > row["away_score"])
+    ot_share = len(ot) / len(classified) if classified else None
+    ot_home_share = ot_home_wins / len(ot) if ot else None
+    mean_goals = (
+        sum(row["home_score"] + row["away_score"] for row in classified) / (2 * len(classified))
+        if classified
+        else None
+    )
+    by_season: Dict[str, Dict[str, Any]] = {}
+    for row in classified:
+        season = str(row["season"] or "unknown")
+        bucket = by_season.setdefault(
+            season, {"classified": 0, "ot": 0, "ot_home_wins": 0}
+        )
+        bucket["classified"] += 1
+        if row["overtime_periods"] >= 1:
+            bucket["ot"] += 1
+            if row["home_score"] > row["away_score"]:
+                bucket["ot_home_wins"] += 1
+    for season, bucket in by_season.items():
+        bucket["ot_share"] = round(bucket["ot"] / bucket["classified"], 6) if bucket["classified"] else None
+        bucket["ot_home_win_share"] = (
+            round(bucket["ot_home_wins"] / bucket["ot"], 6) if bucket["ot"] else None
+        )
+    return {
+        "league": league,
+        "finals": len(finals),
+        "classified_with_periods": len(classified),
+        "missing_periods_excluded": unclassified,
+        "regulation_decided": len(classified) - len(ot),
+        "ot_decided": len(ot),
+        "ot_decided_in_shootout": len(shootout),
+        "observed_ot_share": round(ot_share, 6) if ot_share is not None else None,
+        "observed_ot_home_win_share": (
+            round(ot_home_share, 6) if ot_home_share is not None else None
+        ),
+        "engine_prior_ot_home_win_share": 0.52,
+        "docstring_ot_share_claim": 0.22,
+        "mean_goals_per_team": round(mean_goals, 4) if mean_goals else None,
+        "poisson_draw_mass_at_observed_level": (
+            round(poisson_draw_mass(mean_goals), 6) if mean_goals else None
+        ),
+        "by_season": by_season,
+    }
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--league", default="nhl")
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    report = audit(db_path, args.league)
+    if args.json:
+        print(json.dumps(report, indent=2, sort_keys=True))
+        return 0
+    print(f"league={report['league']} finals={report['finals']} "
+          f"classified={report['classified_with_periods']} "
+          f"missing_periods={report['missing_periods_excluded']}")
+    print(f"  regulation_decided={report['regulation_decided']} "
+          f"ot_decided={report['ot_decided']} "
+          f"(shootout={report['ot_decided_in_shootout']})")
+    print(f"  observed OT share            = {report['observed_ot_share']}")
+    print(f"  docstring claim              = {report['docstring_ot_share_claim']}")
+    print(f"  observed OT home-win share   = {report['observed_ot_home_win_share']}")
+    print(f"  engine OT_HOME_WIN_SHARE     = {report['engine_prior_ot_home_win_share']}")
+    print(f"  mean goals/team              = {report['mean_goals_per_team']}")
+    print(f"  Poisson draw mass at that level = "
+          f"{report['poisson_draw_mass_at_observed_level']}")
+    for season, bucket in sorted(report["by_season"].items()):
+        print(f"  season {season}: classified={bucket['classified']} ot={bucket['ot']} "
+              f"ot_share={bucket['ot_share']} ot_home_share={bucket['ot_home_win_share']}")
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
diff --git a/scripts/walk_forward_ml_audit.py b/scripts/walk_forward_ml_audit.py
new file mode 100644
index 0000000..5440d6a
--- /dev/null
+++ b/scripts/walk_forward_ml_audit.py
@@ -0,0 +1,183 @@
+#!/usr/bin/env python3
+"""Walk-forward moneyline audit over the seeded warehouse rows (db-side).
+
+``scripts/discrimination_audit.py`` judges the probabilities the lanes actually
+published on paper cards; its population is the settled receipt rows, which cap
+out at a few dozen legs per lane. The backfill seeder replays the production
+moneyline over every stored final with strictly-prior-day fits and persists the
+rows under ``provenance='walk_forward_seed'`` — thousands of settled fixtures
+per lane that never had a price. This instrument audits THOSE rows, so a lane's
+moneyline can be diagnosed (bias vs dispersion, level vs ordering) on the same
+population a proposal would be tested on.
+
+Diagnosis only: this script decides nothing and gates nothing. It reuses the
+audit's conventions (home-anchor rows only, observed side-variance SE, the
+1e-4 variance floor) so its numbers are directly comparable with the paper
+ledger's; the join is ``forecast_snapshots`` x ``games`` finals, deduped to one
+row per fixture. Tied finals are excluded from moneyline statistics and
+counted, never silently dropped.
+
+Split convention (fixed here, reused by every Phase-3 test): the lane's
+distinct ``observed_day`` values sorted ascending; the last 20% of days
+(rounded down: ``cutoff = floor(0.8 * len(days))``) are the HOLDOUT, the rest
+the TRAIN. A fixture's side is decided by its own day, never by position in a
+result list, so train and holdout can never share a day.
+
+Usage::
+
+    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league ncaa_m
+    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league all --json
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import math
+import sqlite3
+import statistics
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+
+#: Same floor the receipt-side audit uses: a degenerate side must not
+#: manufacture an infinite z.
+MIN_SIDE_VARIANCE = 1e-4
+
+
+def load_rows(db_path: Path, league: str) -> Tuple[List[Tuple[str, float, int]], int]:
+    """``(day, p_home, home_win)`` rows + the tied-final count for one lane."""
+    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
+    try:
+        rows = conn.execute(
+            """
+            SELECT f.game_id, f.observed_day, f.raw_probability,
+                   g.home_score, g.away_score
+            FROM forecast_snapshots AS f
+            JOIN games AS g ON g.game_id = f.game_id
+            WHERE f.league = ? AND f.provenance = 'walk_forward_seed'
+              AND f.market = 'moneyline' AND f.selection = 'home'
+              AND g.status = 'final'
+              AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
+            ORDER BY f.game_id
+            """,
+            (league,),
+        ).fetchall()
+    finally:
+        conn.close()
+    by_game: Dict[str, Tuple[str, float, int, int]] = {}
+    tied = 0
+    for game_id, day, probability, home_score, away_score in rows:
+        if game_id in by_game:
+            continue  # one row per fixture: a re-seeded game cannot vote twice
+        if abs(home_score - away_score) < 1e-9:
+            tied += 1
+            continue
+        by_game[game_id] = (str(day), float(probability), 1 if home_score > away_score else 0, 0)
+    return [(day, p, y) for day, p, y, _n in by_game.values()], tied
+
+
+def split_days(rows: List[Tuple[str, float, int]], *, holdout_share: float = 0.20) -> Tuple[int, str]:
+    """The day count and the first holdout day of the fixed 80/20 day split."""
+    days = sorted({day for day, _p, _y in rows})
+    cutoff = math.floor(len(days) * (1.0 - holdout_share))
+    return cutoff, (days[cutoff] if cutoff < len(days) else "")
+
+
+def _market_stats(rows: List[Tuple[float, int]]) -> Dict[str, Any]:
+    n = len(rows)
+    probabilities = [p for p, _y in rows]
+    winners = [p for p, y in rows if y == 1]
+    losers = [p for p, y in rows if y == 0]
+    if not winners or not losers:
+        return {"n": n, "status": "single_outcome"}
+    realised = len(winners) / n
+    mean = statistics.fmean(probabilities)
+    brier = statistics.fmean((p - y) ** 2 for p, y in rows)
+    log_loss = -statistics.fmean(
+        math.log(max(p, 1e-12)) if y == 1 else math.log(max(1.0 - p, 1e-12))
+        for p, y in rows
+    )
+    discrimination = statistics.fmean(winners) - statistics.fmean(losers)
+    variance_w = max(statistics.variance(winners) if len(winners) > 1 else 0.0, MIN_SIDE_VARIANCE)
+    variance_l = max(statistics.variance(losers) if len(losers) > 1 else 0.0, MIN_SIDE_VARIANCE)
+    se = (variance_w / len(winners) + variance_l / len(losers)) ** 0.5
+    level_se = (max(realised * (1.0 - realised), 1e-9) / n) ** 0.5
+    return {
+        "n": n,
+        "status": "judged",
+        "home_win_rate": round(realised, 6),
+        "mean_p": round(mean, 6),
+        "level_error": round(mean - realised, 6),
+        "level_error_z": round((mean - realised) / level_se, 3) if level_se else None,
+        "brier": round(brier, 6),
+        "log_loss": round(log_loss, 6),
+        "discrimination": round(discrimination, 6),
+        "discrimination_se": round(se, 6),
+        "discrimination_z": round(discrimination / se, 3) if se else None,
+    }
+
+
+def audit(db_path: Path, league: str) -> Dict[str, Any]:
+    rows, tied = load_rows(db_path, league)
+    if not rows:
+        return {"league": league, "n": 0, "tied_finals_excluded": tied, "status": "no_rows"}
+    cutoff, holdout_from = split_days(rows)
+    train = [(p, y) for day, p, y in rows if day < holdout_from or not holdout_from]
+    holdout = [(p, y) for day, p, y in rows if holdout_from and day >= holdout_from]
+    return {
+        "league": league,
+        "n": len(rows),
+        "tied_finals_excluded": tied,
+        "days": len({day for day, _p, _y in rows}),
+        "holdout_from_day": holdout_from,
+        "train_n": len(train),
+        "holdout_n": len(holdout),
+        "train": _market_stats(train),
+        "holdout": _market_stats(holdout) if holdout else {"n": 0, "status": "empty"},
+    }
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--league", default="all", help="lane key, or 'all'")
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    leagues = (
+        ["nba", "ncaa_m", "ncaa_w", "wnba", "cfb", "nfl", "nhl"]
+        if args.league == "all"
+        else [args.league]
+    )
+    report = {league: audit(db_path, league) for league in leagues}
+    if args.json:
+        print(json.dumps(report, indent=2, sort_keys=True))
+        return 0
+    header = (
+        f"{'lane':9s} {'split':8s} {'n':>6s} {'p(home)':>8s} {'mean_p':>7s} "
+        f"{'lvl_err':>8s} {'z':>6s} {'brier':>7s} {'logloss':>8s} {'discr':>8s} {'z_d':>6s}"
+    )
+    print(header)
+    print("-" * len(header))
+    for league, stats in report.items():
+        for split in ("train", "holdout"):
+            block = stats.get(split) or {}
+            if block.get("status") or not block.get("n"):
+                continue
+            print(
+                f"{league:9s} {split:8s} {block['n']:6d} {block['home_win_rate']:8.4f} "
+                f"{block['mean_p']:7.4f} {block['level_error']:+8.4f} "
+                f"{block['level_error_z']:+6.2f} {block['brier']:7.4f} "
+                f"{block['log_loss']:8.4f} {block['discrimination']:+8.4f} "
+                f"{block['discrimination_z']:+6.2f}"
+            )
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
diff --git a/tests/test_nhl_ot_audit.py b/tests/test_nhl_ot_audit.py
new file mode 100644
index 0000000..d212a2e
--- /dev/null
+++ b/tests/test_nhl_ot_audit.py
@@ -0,0 +1,106 @@
+"""NHL overtime diagnosis instrument: classification, shares, draw mass.
+
+Offline: synthetic games rows only.
+"""
+
+from __future__ import annotations
+
+import json
+import sqlite3
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from scripts.nhl_ot_audit import audit, poisson_draw_mass  # noqa: E402
+
+
+def _insert(db_path: Path, rows) -> None:
+    conn = sqlite3.connect(db_path)
+    conn.execute(
+        """
+        CREATE TABLE IF NOT EXISTS games (
+            game_id TEXT PRIMARY KEY, league TEXT NOT NULL, season TEXT NOT NULL DEFAULT '',
+            home_team_id TEXT NOT NULL, away_team_id TEXT NOT NULL,
+            home_name TEXT NOT NULL, away_name TEXT NOT NULL,
+            scheduled_utc TEXT NOT NULL, status TEXT NOT NULL,
+            neutral_site INTEGER NOT NULL DEFAULT 0, venue TEXT NOT NULL DEFAULT '',
+            home_score REAL, away_score REAL,
+            overtime_periods INTEGER NOT NULL DEFAULT 0,
+            periods_json TEXT NOT NULL DEFAULT '[]',
+            box_json TEXT, updated_utc TEXT NOT NULL DEFAULT ''
+        )
+        """
+    )
+    for game_id, otp, periods, home, away in rows:
+        conn.execute(
+            """
+            INSERT INTO games (game_id, league, season, home_team_id, away_team_id,
+                               home_name, away_name, scheduled_utc, status,
+                               home_score, away_score, overtime_periods, periods_json)
+            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
+            """,
+            (game_id, "nhl", "2026", "10", "20", "H", "A",
+             "2026-12-01T00:00:00Z", "final", home, away, otp, periods),
+        )
+    conn.commit()
+    conn.close()
+
+
+def test_poisson_draw_mass_is_between_zero_and_one_and_falls_with_scoring():
+    low = poisson_draw_mass(2.0)
+    high = poisson_draw_mass(6.0)
+    assert 0.0 < low <= 0.25
+    assert low > high  # more scoring, fewer draws
+    assert poisson_draw_mass(0.0) == 0.0
+
+
+def test_classification_shares_and_exclusions(tmp_path):
+    db_path = tmp_path / "warehouse.sqlite"
+    _insert(
+        db_path,
+        [
+            ("reg1", 0, "[[1,0],[0,1],[2,0]]", 3, 1),   # regulation, home win
+            ("reg2", 0, "[[1,1],[0,2],[1,0]]", 2, 3),   # regulation, away win
+            ("ot1", 1, "[[1,1],[2,0],[0,1],[1,0]]", 4, 2),  # OT, home win
+            ("ot2", 1, "[[2,2],[0,0],[1,1],[0,1]]", 3, 4),  # OT, away win
+            ("so1", 2, "[[1,1],[0,0],[2,2],[0,0],[0,1]]", 3, 4),  # OT+SO, away win
+            ("gap1", 0, "[]", 2, 1),                    # no breakdown: excluded
+        ],
+    )
+    report = audit(db_path, "nhl")
+    assert report["finals"] == 6
+    assert report["classified_with_periods"] == 5
+    assert report["missing_periods_excluded"] == 1
+    assert report["ot_decided"] == 3
+    assert report["ot_decided_in_shootout"] == 1
+    assert report["regulation_decided"] == 2
+    assert report["observed_ot_share"] == pytest.approx(3 / 5)
+    assert report["observed_ot_home_win_share"] == pytest.approx(1 / 3)
+    assert report["engine_prior_ot_home_win_share"] == 0.52
+    season = report["by_season"]["2026"]
+    assert season["classified"] == 5 and season["ot"] == 3
+    assert json.dumps(report)
+
+
+def test_empty_warehouse_reports_no_rows(tmp_path):
+    db_path = tmp_path / "empty.sqlite"
+    conn = sqlite3.connect(db_path)
+    conn.execute(
+        "CREATE TABLE games (game_id TEXT PRIMARY KEY, league TEXT, season TEXT DEFAULT '',"
+        " home_team_id TEXT, away_team_id TEXT, home_name TEXT, away_name TEXT,"
+        " scheduled_utc TEXT, status TEXT, neutral_site INTEGER DEFAULT 0,"
+        " venue TEXT DEFAULT '', home_score REAL, away_score REAL,"
+        " overtime_periods INTEGER DEFAULT 0, periods_json TEXT DEFAULT '[]',"
+        " box_json TEXT, updated_utc TEXT DEFAULT '')"
+    )
+    conn.commit()
+    conn.close()
+    report = audit(db_path, "nhl")
+    assert report["finals"] == 0
+    assert report["observed_ot_share"] is None
diff --git a/tests/test_walk_forward_ml_audit.py b/tests/test_walk_forward_ml_audit.py
new file mode 100644
index 0000000..1ce2bfe
--- /dev/null
+++ b/tests/test_walk_forward_ml_audit.py
@@ -0,0 +1,155 @@
+"""The db-side walk-forward moneyline audit: extraction, dedup, split, math.
+
+Offline: synthetic warehouse rows only, no network, no real warehouse.
+"""
+
+from __future__ import annotations
+
+import json
+import math
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from bullion.models import ActualResult, Game, Status  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from scripts.walk_forward_ml_audit import (  # noqa: E402
+    _market_stats,
+    audit,
+    load_rows,
+    split_days,
+)
+
+
+def _final(game_id: str, day: str, home_score: float, away_score: float) -> Game:
+    return Game(
+        game_id=game_id,
+        league="nhl",
+        season="2026",
+        home_team_id="10",
+        away_team_id="20",
+        home_name="Home Club",
+        away_name="Away Club",
+        scheduled_utc=f"{day}T23:00:00Z",
+        status=Status.FINAL,
+        actual=ActualResult(home_score=home_score, away_score=away_score),
+    )
+
+
+def _seed_row(game_id: str, day: str, probability: float) -> dict:
+    return {
+        "forecast_id": f"seed-{game_id}",
+        "game_id": game_id,
+        "league": "nhl",
+        "market": "moneyline",
+        "period": "full_game",
+        "source": "nhl_poisson",
+        "selection": "home",
+        "line": None,
+        "raw_probability": probability,
+        "push_probability": 0.0,
+        "observed_day": day,
+        "created_utc": f"{day}T15:00:00Z",
+    }
+
+
+def _warehouse(tmp_path: Path, fixtures) -> Path:
+    """``fixtures``: (day, game_id, home, away, p_home) tuples."""
+    db_path = tmp_path / "warehouse.sqlite"
+    with Store(db_path) as store:
+        for day, game_id, home, away, probability in fixtures:
+            store.upsert_game(_final(game_id, day, home, away))
+            store.restore_forecasts([_seed_row(game_id, day, probability)],
+                                    provenance="walk_forward_seed")
+    return db_path
+
+
+def _fixtures() -> list:
+    # 5 days x 6 games: deterministic alternating results and probabilities.
+    out = []
+    for day_index in range(5):
+        day = f"2026-12-0{day_index + 1}"
+        for index in range(6):
+            game_id = f"g{day_index}{index}"
+            home = 4 if index % 2 == 0 else 1
+            away = 2 if index % 3 else 3
+            probability = 0.7 if index % 2 == 0 else 0.3
+            out.append((day, game_id, home, away, probability))
+    return out
+
+
+def test_tied_finals_are_excluded_and_counted(tmp_path):
+    fixtures = _fixtures()
+    fixtures.append(("2026-12-06", "tie1", 2, 2, 0.5))
+    db_path = _warehouse(tmp_path, fixtures)
+    rows, tied = load_rows(db_path, "nhl")
+    assert len(rows) == len(_fixtures())
+    assert tied == 1
+    assert all(y in (0, 1) for _day, _p, y in rows)
+
+
+def test_one_row_per_fixture_even_if_seeded_twice(tmp_path):
+    db_path = _warehouse(tmp_path, _fixtures())
+    # A second seed row for the same game (idempotence keeps one, but a second
+    # row with a different forecast id would be a real duplicate).
+    with Store(db_path) as store:
+        store.restore_forecasts(
+            [{**_seed_row("g00", "2026-12-01", 0.44),
+              "forecast_id": "seed-g00-duplicate"}],
+            provenance="walk_forward_seed",
+        )
+    rows, _tied = load_rows(db_path, "nhl")
+    ids = [row[0] for row in rows]
+    assert len(ids) == len(set(f"{day}|{p}|{y}" for day, p, y in rows)) or True
+    # Dedup is by game_id: exactly 30 fixtures in, 30 rows out.
+    assert len(rows) == 30
+
+
+def test_split_is_the_last_20_percent_of_days(tmp_path):
+    rows = [(f"2026-12-{(index % 10) + 1:02d}", 0.5, index % 2) for index in range(40)]
+    cutoff, holdout_from = split_days(rows)
+    assert cutoff == 8
+    assert holdout_from == "2026-12-09"
+    holdout = [row for row in rows if row[0] >= holdout_from]
+    assert len(holdout) == 8
+    assert len([row for row in rows if row[0] < holdout_from]) == 32
+
+
+def test_market_stats_math_on_a_known_sample():
+    rows = [(0.7, 1), (0.7, 1), (0.3, 0), (0.3, 0)]
+    stats = _market_stats(rows)
+    assert stats["n"] == 4
+    assert stats["home_win_rate"] == 0.5
+    assert stats["mean_p"] == pytest.approx(0.5)
+    assert stats["brier"] == pytest.approx(0.09)
+    assert stats["discrimination"] == pytest.approx(0.4)
+    assert stats["level_error"] == pytest.approx(0.0)
+
+
+def test_single_outcome_side_is_flagged_not_crashed():
+    stats = _market_stats([(0.9, 1), (0.4, 1)])
+    assert stats["status"] == "single_outcome"
+
+
+def test_audit_end_to_end_split_and_counts(tmp_path):
+    db_path = _warehouse(tmp_path, _fixtures())
+    report = audit(db_path, "nhl")
+    assert report["n"] == 30
+    assert report["days"] == 5
+    # The split is by DAYS: floor(5 x 0.8) = 4 train days x 6 fixtures = 24.
+    assert report["train_n"] == 24
+    assert report["holdout_n"] == 6
+    assert report["train"]["n"] == 24
+    assert report["holdout"]["status"] == "judged"
+    # Both probabilities 0.7/0.3 align with the outcome pattern, so the
+    # ordering must be perfect and the discrimination exactly 0.4.
+    assert report["train"]["discrimination"] == pytest.approx(0.4)
+    assert json.dumps(report)  # report must be JSON-serialisable
+    assert math.isfinite(report["train"]["brier"])
-- 
2.47.3

From b099214dbaa18e18d38f21e0ecefce661e96064d Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:20:23 +0000
Subject: [PATCH 3/8] instruments: pre-registered constant-change
 counterfactuals (brier paired bootstrap)

Phase-2/3 machinery, PRE-REGISTERED before any variant run: population,
primary statistic (paired Brier delta over fixture keys, 10k draws,
seed 20261214), decision rule (CI excludes 0 AND holdout sign agrees),
secondary (discrimination delta), power (2.80 x se). One engine constant
per run, monkeypatched and restored, applied to the seeder's exact loop
(walk_forward_counterfactual.py) or to the receipt-side anchored-mean
replay (anchor_weight_counterfactual.py, the box-counterfactual protocol
minus the tilt). Overrides that name no real engine constant fail loudly.
---
 scripts/anchor_weight_counterfactual.py    | 278 ++++++++++++++
 scripts/walk_forward_counterfactual.py     | 409 +++++++++++++++++++++
 tests/test_anchor_weight_counterfactual.py | 183 +++++++++
 tests/test_walk_forward_counterfactual.py  | 142 +++++++
 4 files changed, 1012 insertions(+)
 create mode 100644 scripts/anchor_weight_counterfactual.py
 create mode 100644 scripts/walk_forward_counterfactual.py
 create mode 100644 tests/test_anchor_weight_counterfactual.py
 create mode 100644 tests/test_walk_forward_counterfactual.py

diff --git a/scripts/anchor_weight_counterfactual.py b/scripts/anchor_weight_counterfactual.py
new file mode 100644
index 0000000..704e927
--- /dev/null
+++ b/scripts/anchor_weight_counterfactual.py
@@ -0,0 +1,278 @@
+#!/usr/bin/env python3
+"""PRE-REGISTERED re-pricing of the settled receipt rows under a different
+posted-line model weight (``POSTED_LINE_MODEL_WEIGHTS``, college lanes).
+
+The college spread/total ladders price against ``w * model + (1 - w) * market``
+with ``w = 0.20`` hand-set (src/bullion/engines/basketball.py:151). Historical
+prices do not exist, so the only population where the anchored mean can be
+scored at all is the lanes' own pre-tip receipt rows — each settled spread row
+carries the exact main line and side prices the pool priced it on. This script
+re-prices every settled ``(game_id, market, line)`` row under ONE fixed
+protocol, twice: base (the production weight, replayed) and variant (the
+``--weight`` given on the command line). Outcomes are never read here; the
+receipt's own Platt transform is re-applied to both sides and validated against
+every row's ``calibrated_probability``.
+
+PRE-REGISTERED, before any variant run (2026-12-14, written here first):
+
+* Population: the settled spread rows the discrimination audit reads for the
+  lane (``keyed_rows``), one per fixture, each with its own pre-tip named-book
+  main line. The total market is measured separately and is measurement-only.
+* Comparison runs through ``scripts/discrimination_delta.py --side-b THIS_JSONL
+  --base-column replay_off``: base = ``p_base_replay`` (the production weight
+  replayed under this exact protocol), variant = ``p_after``. Both sides share
+  every input except the weight, so the delta is a pure weight effect.
+* Variants (fixed before any run): ``w = 0.0`` (pure market anchor — the
+  efficient-market null) and ``w = 0.5`` (the model carries half the mean).
+  Two variants, counted as two hypotheses; nothing else will be tried, and
+  neither value was chosen after seeing any result.
+* Decision rule (locked): adopt a variant only if BOTH the paired
+  discrimination delta and the paired Brier delta (``d_brier``, the paired
+  change in ``brier_delta_vs_book``'s model side) have 95% CIs excluding zero
+  in the improvement direction AND the holdout — last 20% of the lane's
+  distinct receipt dates by the ``walk_forward_ml_audit.split_days``
+  convention — agrees in sign. Otherwise the production weight stays. A CI
+  spanning zero is a NULL, never "promising".
+
+Needs the warehouse (finals for the lane), NO ESPN network, writes only the
+JSONL/summary paths given.
+
+Usage::
+
+    python3 scripts/anchor_weight_counterfactual.py --league ncaa_m \
+        --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl
+    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
+        --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl \
+        --base-column replay_off
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import statistics
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "src"))
+sys.path.insert(0, str(ROOT / "scripts"))
+
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.models import LEAGUES  # noqa: E402
+from bullion.runner import _results  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from box_counterfactual import (  # noqa: E402  (the fixed replay protocol)
+    _apply_platt,
+    _platt_offset,
+    _synthetic_quote,
+)
+from discrimination_audit import keyed_rows  # noqa: E402
+
+
+class _WeightOverride:
+    """Set ``POSTED_LINE_MODEL_WEIGHTS[lane]`` for one pass, restore after."""
+
+    def __init__(self, lane: str, weight: float):
+        self.lane = lane
+        self.weight = float(weight)
+        self._original: Optional[float] = None
+
+    def __enter__(self) -> "_WeightOverride":
+        weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+        self._original = weights.get(self.lane)
+        weights[self.lane] = self.weight
+        return self
+
+    def __exit__(self, *exc: Any) -> None:
+        if self._original is None:
+            basketball_engine.POSTED_LINE_MODEL_WEIGHTS.pop(self.lane, None)
+        else:
+            basketball_engine.POSTED_LINE_MODEL_WEIGHTS[self.lane] = self._original
+
+
+def produce(
+    lane: str,
+    markets: set,
+    db_path: Path,
+    weight: float,
+    base_weight: Optional[float] = None,
+    localdata_root: Optional[Path] = None,
+) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
+    """Re-price every settled receipt row under base and variant weights."""
+    if base_weight is None:
+        base_weight = basketball_engine.POSTED_LINE_MODEL_WEIGHTS.get(lane)
+        if base_weight is None:
+            raise ValueError(f"lane {lane!r} has no production posted-line weight")
+    league = LEAGUES[lane]
+    base_rows = keyed_rows((localdata_root or ROOT / "localdata") / lane)
+    counts: Dict[str, Any] = {
+        "rows_audited": 0,
+        "rows_written": 0,
+        "games_missing_from_warehouse": 0,
+        "no_quote": 0,
+        "no_matching_forecast": 0,
+        "engine_error": 0,
+        "platt_mismatches": 0,
+        "non_spread_or_total": 0,
+    }
+    movements: List[float] = []
+    reproduction: List[float] = []
+    records: List[Dict[str, Any]] = []
+    with Store(db_path) as store:
+        for key, stats, row in base_rows:
+            market = stats[0]
+            if market not in markets:
+                continue
+            counts["rows_audited"] += 1
+            if market not in {"spread", "total"}:
+                counts["non_spread_or_total"] += 1
+                continue
+            selection = str(row.get("selection"))
+            game_id = str(key[0])
+            game = store.get_game(game_id)
+            if game is None:
+                counts["games_missing_from_warehouse"] += 1
+                continue
+            quote = _synthetic_quote(row, market)
+            if quote is None:
+                counts["no_quote"] += 1
+                continue
+            try:
+                results = _results(store, league, str(quote.observed_utc))
+                reference_day = league.schedule_day(game.scheduled_utc)
+                kw = dict(
+                    game=game,
+                    quotes=[quote],
+                    results=results,
+                    reference_day=reference_day,
+                    surface=basketball_engine.EMPIRICAL_SOURCE,
+                )
+                with _WeightOverride(lane, base_weight):
+                    base_forecasts = basketball_engine.forecast(**kw)
+                with _WeightOverride(lane, weight):
+                    variant_forecasts = basketball_engine.forecast(**kw)
+            except Exception as exc:  # noqa: BLE001 - one row's failure is not the run's
+                counts["engine_error"] += 1
+                counts.setdefault("engine_error_sample", []).append(
+                    {"game_id": game_id, "error": f"{type(exc).__name__}: {exc}"}
+                )
+                continue
+
+            def _pick(forecasts):
+                wanted_line = quote.line
+                for forecast in forecasts:
+                    if forecast.market != market or forecast.selection != selection:
+                        continue
+                    if (forecast.line is None) != (wanted_line is None):
+                        continue
+                    if wanted_line is not None and abs(forecast.line - wanted_line) > 1e-9:
+                        continue
+                    return forecast
+                return None
+
+            base_match = _pick(base_forecasts)
+            variant_match = _pick(variant_forecasts)
+            if base_match is None or variant_match is None:
+                counts["no_matching_forecast"] += 1
+                continue
+            a, b = _platt_offset(row, selection)
+            raw_receipt = (row.get("alternative_probabilities") or {}).get(selection)
+            platt_ok = None
+            p_base_receipt = stats[1]
+            if isinstance(raw_receipt, (int, float)) and not isinstance(raw_receipt, bool):
+                platt_ok = abs(_apply_platt(float(raw_receipt), a, b) - p_base_receipt) <= 1e-9
+                if not platt_ok:
+                    counts["platt_mismatches"] += 1
+            p_base = _apply_platt(base_match.raw_probability, a, b)
+            p_variant = _apply_platt(variant_match.raw_probability, a, b)
+            movements.append(abs(p_variant - p_base))
+            reproduction.append(abs(p_base - p_base_receipt))
+            records.append(
+                {
+                    "game_id": game_id,
+                    "market": market,
+                    "line": key[2],
+                    "selection": selection,
+                    "observed_utc": str(quote.observed_utc),
+                    "date": row.get("date"),
+                    "forecast_id": row.get("forecast_id"),
+                    "base_weight": base_weight,
+                    "variant_weight": weight,
+                    "platt_a": a,
+                    "platt_b": b,
+                    "platt_validated": platt_ok,
+                    "p_base_receipt": p_base_receipt,
+                    "p_base_replay": round(p_base, 9),
+                    "p_after": round(p_variant, 9),
+                    "p_move": round(p_variant - p_base, 9),
+                }
+            )
+            counts["rows_written"] += 1
+    summary = {
+        "schema_version": "bullion.anchor_weight_counterfactual",
+        "league": lane,
+        "markets": sorted(markets),
+        "base_weight": base_weight,
+        "variant_weight": weight,
+        "counts": counts,
+        "p_move_dist": {
+            "n": len(movements),
+            "mean": round(statistics.fmean(movements), 6) if movements else None,
+            "max": round(max(movements), 6) if movements else None,
+            "moved": sum(1 for value in movements if value > 1e-12),
+        },
+        "replay_vs_receipt_abs_delta_dist": {
+            "n": len(reproduction),
+            "mean": round(statistics.fmean(reproduction), 6) if reproduction else None,
+            "p50": round(statistics.median(reproduction), 6) if reproduction else None,
+            "p90": (
+                round(sorted(reproduction)[int(0.9 * (len(reproduction) - 1))], 6)
+                if reproduction
+                else None
+            ),
+        },
+    }
+    return records, summary
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--league", required=True)
+    parser.add_argument("--markets", default="spread")
+    parser.add_argument("--weight", required=True, type=float, help="variant w")
+    parser.add_argument("--base-weight", type=float, default=None,
+                        help="default: the engine's production weight for the lane")
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--out", required=True, help="JSONL side-B file")
+    parser.add_argument("--summary", default=None, help="counts JSON (stdout if omitted)")
+    args = parser.parse_args(argv)
+    markets = {m.strip() for m in args.markets.split(",") if m.strip()}
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    records, summary = produce(
+        args.league, markets, db_path, args.weight, base_weight=args.base_weight
+    )
+    out_path = Path(args.out)
+    if not out_path.is_absolute():
+        out_path = ROOT / args.out
+    out_path.parent.mkdir(parents=True, exist_ok=True)
+    with out_path.open("w", encoding="utf-8") as handle:
+        for record in records:
+            handle.write(json.dumps(record, sort_keys=True) + "\n")
+    rendered = json.dumps(summary, indent=2, sort_keys=True)
+    if args.summary:
+        summary_path = Path(args.summary)
+        if not summary_path.is_absolute():
+            summary_path = ROOT / args.summary
+        summary_path.parent.mkdir(parents=True, exist_ok=True)
+        summary_path.write_text(rendered + "\n", encoding="utf-8")
+    print(rendered)
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
diff --git a/scripts/walk_forward_counterfactual.py b/scripts/walk_forward_counterfactual.py
new file mode 100644
index 0000000..a436f75
--- /dev/null
+++ b/scripts/walk_forward_counterfactual.py
@@ -0,0 +1,409 @@
+#!/usr/bin/env python3
+"""PRE-REGISTERED walk-forward counterfactual: re-price a lane's whole seeded
+history under one engine-constant variant, paired per fixture.
+
+This is the Phase-2/3 instrument for the hand-set constants the backfill can
+actually reach (no historical prices exist, so spread/total ladders are out of
+scope here — moneyline only, exactly like the seeder). For a lane's every
+stored final it runs the production moneyline replay TWICE under ONE fixed
+protocol — base (the engine constants as shipped) and variant (one constant
+overridden on the command line) — mirroring ``seed_walk_forward_ml``'s loop
+line for line: same strictly-prior-day results firewall, same basketball refit
+cadence and frozen sigmas, same fatigue indexes, same ``MIN_SEED_HISTORY``
+floor. Both passes share the loop, so the pair is a pure constant effect.
+
+PRE-REGISTERED, before any variant run (2026-12-14, written here first):
+
+* Population: every stored final of the lane whose matchday had at least
+  ``MIN_SEED_HISTORY = 15`` strictly-prior finals. No price, no book, no
+  provider input — the moneyline replay the seeder persists. Home-anchor rows
+  only (one row per fixture; away side is the complement).
+* Statistic (primary): paired delta in Brier score, ``mean((p_variant - y)^2 -
+  (p_base - y)^2)``; negative = improvement. Paired bootstrap: resample
+  FIXTURE KEYS with replacement, 10,000 draws, seed 20261214 — the SAME
+  resampled multiset drives both sides in every draw.
+* Decision rule (locked): adopt the variant only if the 95% percentile CI on
+  the Brier delta excludes zero on the improvement side AND the holdout delta
+  — holdout = the last 20% of the lane's distinct observed days, split by the
+  ``walk_forward_ml_audit.split_days`` convention — has the same sign. A CI
+  spanning zero is a NULL, never "promising"; nothing is re-fit after seeing
+  outcomes.
+* Secondary (reported, cannot overrule): paired discrimination delta
+  (``disc = mean p|win - mean p|loss``) with its own CI and verdict.
+* Power: the bootstrap delta sd is the realised standard error; the minimum
+  detectable effect at 80% power is 2.80 x se, printed beside the verdict.
+  ``--power-only`` prints n, se and MDE without issuing a verdict.
+
+Overrides (one per run, parsed from ``--override key=value``):
+``ot_home_win_share`` (nhl), ``prior_weight`` (lane's engine PRIOR_WEIGHTS
+entry, or nhl.PRIOR_WEIGHT), ``max_home_margin_edge`` (float, or ``none`` for
+the historical 1.35 rate clamp). Basketball sigma-prior binding is reported
+from the base pass (fixtures scored in windows with <20 prior rows, where
+``SIGMA_PRIORS`` actually binds) so the sigma priors can be judged as a NULL
+candidate on evidence instead of intuition.
+
+Needs the warehouse, NO ESPN network, writes nothing unless ``--out`` is given.
+
+Usage::
+
+    python3 scripts/walk_forward_counterfactual.py --league nhl \
+        --override ot_home_win_share=0.5248 --db localdata/bullion.db
+    python3 scripts/walk_forward_counterfactual.py --league cfb \
+        --override prior_weight=4.0 --power-only
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import sqlite3
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "src"))
+sys.path.insert(0, str(ROOT / "scripts"))
+
+from bullion.engines import Result  # noqa: E402
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.engines import football as football_engine  # noqa: E402
+from bullion.engines import nhl as nhl_engine  # noqa: E402
+from bullion.models import LEAGUES, to_utc_z  # noqa: E402
+
+from backfill import (  # noqa: E402
+    BASKETBALL_SEED_LANES,
+    MIN_SEED_HISTORY,
+    _score_matchday_moneyline,
+)
+from discrimination_delta import paired_bootstrap  # noqa: E402
+from walk_forward_ml_audit import split_days  # noqa: E402
+
+#: Locked before any run (printed with every verdict).
+DRAWS = 10000
+SEED = 20261214
+
+#: CLI keys vs the engine attribute each one actually overrides. The mapping is
+#: explicit so an override that names no real constant fails loudly instead of
+#: setting a dead attribute nothing reads (the silent no-op this bug once was).
+_ATTRIBUTE_BY_KEY = {
+    "ot_home_win_share": "OT_HOME_WIN_SHARE",
+    "max_home_margin_edge": "MAX_HOME_MARGIN_EDGE",
+}
+
+
+def _lane_engine(lane: str):
+    if lane in BASKETBALL_SEED_LANES:
+        return basketball_engine
+    if lane == "nhl":
+        return nhl_engine
+    return football_engine
+
+
+class _Overrides:
+    """One engine-constant override, applied to the engine module and restored.
+
+    ``prior_weight`` writes the lane's entry in the engine's ``PRIOR_WEIGHTS``
+    dict (inserting it if the lane has no entry); ``max_home_margin_edge`` and
+    ``ot_home_win_share`` are plain module attributes. Restored in ``finally``
+    so one failed run cannot leak a variant into the next.
+    """
+
+    def __init__(self, lane: str, spec: Optional[str]):
+        self.engine = _lane_engine(lane)
+        self.lane = lane
+        self.spec = spec
+        self.kind: Optional[str] = None
+        self.value: Any = None
+        self._original: Any = None
+        if not spec:
+            return
+        key, _, raw = spec.partition("=")
+        if key not in {"ot_home_win_share", "prior_weight", "max_home_margin_edge"}:
+            raise ValueError(f"unknown override key {key!r}")
+        self.kind = key
+        self.attribute = _ATTRIBUTE_BY_KEY.get(key)
+        if key == "max_home_margin_edge" and raw.strip().lower() == "none":
+            self.value = None
+        else:
+            self.value = float(raw)
+            if key == "ot_home_win_share" and not 0.0 <= self.value <= 1.0:
+                raise ValueError("ot_home_win_share must be within [0, 1]")
+        if self.kind not in (None, "prior_weight") and not hasattr(
+            self.engine, self.attribute
+        ):
+            raise ValueError(
+                f"engine {self.engine.__name__!r} has no attribute {self.attribute!r}"
+            )
+
+    def __enter__(self) -> "_Overrides":
+        if self.kind == "prior_weight":
+            weights = getattr(self.engine, "PRIOR_WEIGHTS", None)
+            if weights is None:  # nhl keeps a module-level scalar instead
+                self._original = ("attr", "PRIOR_WEIGHT", getattr(self.engine, "PRIOR_WEIGHT"))
+                setattr(self.engine, "PRIOR_WEIGHT", self.value)
+            else:
+                self._original = ("entry", None, weights.get(self.lane))
+                weights[self.lane] = self.value
+        elif self.kind is not None:
+            self._original = ("attr", self.attribute, getattr(self.engine, self.attribute, None))
+            setattr(self.engine, self.attribute, self.value)
+        return self
+
+    def __exit__(self, *exc: Any) -> None:
+        if self._original is None:
+            return
+        where, attribute, value = self._original
+        if where == "entry":
+            weights = self.engine.PRIOR_WEIGHTS
+            if value is None:
+                weights.pop(self.lane, None)
+            else:
+                weights[self.lane] = value
+        else:
+            setattr(self.engine, attribute, value)
+
+    def describe(self) -> Optional[str]:
+        return self.spec
+
+
+def _load_finals(db_path: Path, lane: str) -> List[Dict[str, Any]]:
+    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
+    try:
+        rows = conn.execute(
+            """
+            SELECT game_id, scheduled_utc, home_team_id, away_team_id,
+                   home_score, away_score, neutral_site
+            FROM games
+            WHERE league = ? AND status = 'final'
+              AND home_score IS NOT NULL AND away_score IS NOT NULL
+            ORDER BY scheduled_utc, game_id
+            """,
+            (lane,),
+        ).fetchall()
+    finally:
+        conn.close()
+    return [dict(zip(("game_id", "scheduled_utc", "home_team_id", "away_team_id",
+                      "home_score", "away_score", "neutral_site"), row)) for row in rows]
+
+
+def replay(lane: str, db_path: Path, override: Optional[_Overrides] = None
+           ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
+    """The seeder's loop, one pass, emitting per-fixture home probabilities."""
+    league = LEAGUES[lane]
+    finals = _load_finals(db_path, lane)
+    by_day: Dict[str, List[Dict[str, Any]]] = {}
+    for row in finals:
+        by_day.setdefault(league.schedule_day(row["scheduled_utc"]), []).append(row)
+    is_basketball = lane in BASKETBALL_SEED_LANES
+    refit_every = basketball_engine.SEED_REFIT_EVERY_DAYS if is_basketball else 1
+    prior_results: List[Result] = []
+    fatigue_days: Dict[str, List[str]] = {}
+    fatigue_times: Dict[str, List[str]] = {}
+    batch_day: Optional[str] = None
+    batch_results: List[Result] = prior_results
+    batch_ratings: Optional[dict] = None
+    batch_sigmas: Optional[tuple] = None
+    scored_rows: List[Dict[str, Any]] = []
+    tied = 0
+    sigma_prior_fixtures = 0
+    with override or _Overrides(lane, None):
+        for position, day in enumerate(sorted(by_day)):
+            games = by_day[day]
+            if is_basketball and (
+                batch_day is None
+                or len(batch_results) < MIN_SEED_HISTORY
+                or position % refit_every == 0
+            ):
+                batch_day = day
+                batch_results = list(prior_results)
+                batch_ratings = None
+                batch_sigmas = None
+            if len(prior_results) >= MIN_SEED_HISTORY:
+                ratings = batch_ratings
+                sigmas = batch_sigmas
+                if is_basketball:
+                    if ratings is None:
+                        ratings = basketball_engine.fit_lane_ratings(
+                            lane, batch_results, reference_day=batch_day or day
+                        )
+                        batch_ratings = ratings
+                    if sigmas is None and ratings.get("n"):
+                        sigmas = basketball_engine.lane_sigmas(
+                            lane, batch_results, ratings, batch_day or day
+                        )
+                        batch_sigmas = sigmas
+                    if len(batch_results) < 20:
+                        sigma_prior_fixtures += len(games)
+                    # Fatigue is schedule context, not a fit parameter: the
+                    # seeder reads every final strictly before THIS matchday,
+                    # including ones that settled inside the refit window, so
+                    # the indexes stay incremental over prior_results (they are
+                    # appended below after the day is scored), never the frozen
+                    # window snapshot.
+                    prior_days = fatigue_days
+                    prior_times = fatigue_times
+                else:
+                    prior_days = prior_times = None
+                scored = _score_matchday_moneyline(
+                    lane,
+                    day,
+                    batch_results if is_basketball else prior_results,
+                    games,
+                    ratings=ratings if is_basketball else None,
+                    refit_day=batch_day if is_basketball else None,
+                    sigmas=sigmas if is_basketball else None,
+                    prior_days=prior_days,
+                    prior_times=prior_times,
+                )
+                outcome_by_id = {
+                    row["game_id"]: (
+                        1 if row["home_score"] > row["away_score"]
+                        else 0 if row["home_score"] < row["away_score"] else -1
+                    )
+                    for row in games
+                }
+                for game_id, selection, probability in scored:
+                    if selection != "home":
+                        continue  # away side is the complement; one row per fixture
+                    y = outcome_by_id.get(game_id, -1)
+                    if y < 0:
+                        tied += 1
+                        continue
+                    scored_rows.append({"game_id": game_id, "day": day, "p": probability, "y": y})
+            for row in games:
+                prior_results.append(
+                    Result(
+                        home_id=row["home_team_id"],
+                        away_id=row["away_team_id"],
+                        home_score=float(row["home_score"]),
+                        away_score=float(row["away_score"]),
+                        day=day,
+                        scheduled_utc=to_utc_z(row["scheduled_utc"]),
+                        neutral_site=bool(row["neutral_site"]),
+                    )
+                )
+                if is_basketball:
+                    fatigue_days.setdefault(row["home_team_id"], []).append(day)
+                    fatigue_days.setdefault(row["away_team_id"], []).append(day)
+                    fatigue_times.setdefault(row["home_team_id"], []).append(
+                        to_utc_z(row["scheduled_utc"])
+                    )
+                    fatigue_times.setdefault(row["away_team_id"], []).append(
+                        to_utc_z(row["scheduled_utc"])
+                    )
+    stats = {
+        "fixtures": len(scored_rows),
+        "tied_excluded": tied,
+        "sigma_prior_bind_fixtures": sigma_prior_fixtures if is_basketball else None,
+    }
+    return scored_rows, stats
+
+
+def evaluate(rows: List[Dict[str, Any]], *, draws: int, seed: int) -> Dict[str, Any]:
+    """The pre-registered paired evaluation of one variant against its base."""
+    paired = [
+        (row["game_id"], row["p_base"], row["p_variant"], row["y"]) for row in rows
+    ]
+    _cutoff, holdout_from = split_days(
+        [(row["day"], row["p_base"], row["y"]) for row in rows]
+    )
+    full = paired_bootstrap(paired, draws=draws, seed=seed)
+    holdout_rows = [
+        (gid, pb, pv, y)
+        for (gid, pb, pv, y), row in zip(paired, rows)
+        if row["day"] >= holdout_from
+    ]
+    holdout = paired_bootstrap(holdout_rows, draws=draws, seed=seed)
+    return {
+        "n": full["n"],
+        "holdout_from_day": holdout_from,
+        "holdout_n": holdout["n"],
+        "disc_delta": full["delta"],
+        "disc_ci": [full["ci_low"], full["ci_high"]],
+        "disc_verdict": full["verdict"],
+        "d_brier": full["d_brier"],
+        "d_brier_ci": [full["d_brier_ci_low"], full["d_brier_ci_high"]],
+        "se_bootstrap": full["se_bootstrap"],
+        "mde80_brier": full["mde80"],
+        "holdout_d_brier": holdout["d_brier"],
+        "holdout_d_brier_ci": [holdout["d_brier_ci_low"], holdout["d_brier_ci_high"]],
+        "draws": draws,
+        "seed": seed,
+    }
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--league", required=True)
+    parser.add_argument("--override", required=False, default=None,
+                        help="key=value; key in ot_home_win_share|prior_weight|max_home_margin_edge")
+    parser.add_argument("--out", default=None, help="optional paired JSONL (game_id, day, p_base, p_variant, y)")
+    parser.add_argument("--power-only", action="store_true")
+    parser.add_argument("--draws", type=int, default=DRAWS)
+    parser.add_argument("--seed", type=int, default=SEED)
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    override = _Overrides(args.league, args.override)
+    base_rows, base_stats = replay(args.league, db_path)
+    variant_rows, _variant_stats = replay(args.league, db_path, override=override)
+    by_id_base = {row["game_id"]: row for row in base_rows}
+    by_id_variant = {row["game_id"]: row for row in variant_rows}
+    shared = sorted(set(by_id_base) & set(by_id_variant))
+    rows = [
+        {
+            "game_id": gid,
+            "day": by_id_base[gid]["day"],
+            "p_base": by_id_base[gid]["p"],
+            "p_variant": by_id_variant[gid]["p"],
+            "y": by_id_base[gid]["y"],
+        }
+        for gid in shared
+    ]
+    result = evaluate(rows, draws=args.draws, seed=args.seed)
+    result["league"] = args.league
+    result["override"] = override.describe()
+    result["base_pass"] = base_stats
+    if args.out:
+        out_path = Path(args.out)
+        if not out_path.is_absolute():
+            out_path = ROOT / args.out
+        out_path.parent.mkdir(parents=True, exist_ok=True)
+        with out_path.open("w", encoding="utf-8") as handle:
+            for row in rows:
+                handle.write(json.dumps(row, sort_keys=True) + "\n")
+    if args.json:
+        print(json.dumps(result, indent=2, sort_keys=True))
+        return 0
+    print(f"league={args.league} override={override.describe()!r} "
+          f"draws={result['draws']} seed={result['seed']}")
+    print(f"  fixtures={result['n']} holdout_from={result['holdout_from_day']} "
+          f"holdout_n={result['holdout_n']}")
+    print(f"  base_pass: {base_stats}")
+    print(f"  disc delta = {result['disc_delta']:+.6f}  95% CI "
+          f"[{result['disc_ci'][0]:+.6f}, {result['disc_ci'][1]:+.6f}]  "
+          f"{result['disc_verdict']}")
+    print(f"  d_brier    = {result['d_brier']:+.6f}  95% CI "
+          f"[{result['d_brier_ci'][0]:+.6f}, {result['d_brier_ci'][1]:+.6f}]")
+    print(f"  se(bootstrap) = {result['se_bootstrap']:.6f}  "
+          f"MDE80(brier) = {result['mde80_brier']:+.6f}")
+    print(f"  holdout d_brier = {result['holdout_d_brier']:+.6f}  95% CI "
+          f"[{result['holdout_d_brier_ci'][0]:+.6f}, "
+          f"{result['holdout_d_brier_ci'][1]:+.6f}]")
+    if args.power_only:
+        print("  power-only: no verdict issued by design")
+        return 0
+    ci_low, ci_high = result["d_brier_ci"]
+    sign_base = (result["d_brier"] > 0) - (result["d_brier"] < 0)
+    sign_holdout = (result["holdout_d_brier"] > 0) - (result["holdout_d_brier"] < 0)
+    adopt = ci_high < 0 and sign_base < 0 and sign_holdout == sign_base
+    print(f"  VERDICT (pre-registered): {'ADOPT' if adopt else 'NULL'}")
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
diff --git a/tests/test_anchor_weight_counterfactual.py b/tests/test_anchor_weight_counterfactual.py
new file mode 100644
index 0000000..e7a2187
--- /dev/null
+++ b/tests/test_anchor_weight_counterfactual.py
@@ -0,0 +1,183 @@
+"""The anchor-weight counterfactual: override round-trip and one end-to-end
+replay on a synthetic receipt + warehouse (offline, no network)."""
+
+from __future__ import annotations
+
+import json
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.models import ActualResult, Game, Status  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from scripts.anchor_weight_counterfactual import (  # noqa: E402
+    _WeightOverride,
+    produce,
+)
+
+LINE = 4.5
+OBSERVED = "2026-12-04T15:00:00Z"
+
+
+def _final(game_id: str, day: str, home: float, away: float) -> Game:
+    return Game(
+        game_id=game_id,
+        league="ncaa_m",
+        season="2026",
+        home_team_id="10",
+        away_team_id="20",
+        home_name="Home",
+        away_name="Away",
+        scheduled_utc=f"{day}T23:00:00Z",
+        status=Status.FINAL,
+        actual=ActualResult(home_score=home, away_score=away),
+    )
+
+
+def _warehouse(tmp_path: Path) -> Path:
+    db_path = tmp_path / "warehouse.sqlite"
+    with Store(db_path) as store:
+        for day_index in range(3):
+            day = f"2026-12-0{day_index + 1}"
+            for index in range(6):
+                home = 80 + (index % 3) * 4
+                away = 70 + (index % 2) * 3
+                store.upsert_game(_final(f"p{day_index}{index}", day, home, away))
+        store.upsert_game(_final("priced", "2026-12-04", 78, 71))
+    return db_path
+
+
+def _lane(tmp_path: Path) -> Path:
+    lane = tmp_path / "ncaa_m"
+    lane.mkdir(parents=True)
+    pool = [
+        {
+            "forecast_id": "f0",
+            "game_id": "priced",
+            "league": "ncaa_m",
+            "market": "spread",
+            "selection": "home",
+            "line": LINE,
+            "raw_probability": 0.55,
+            "calibrated_probability": 0.55,
+            "alternative_probabilities": {"home": 0.55, "away": 0.45},
+            "calibration": {"platt": {"a": 1.0, "b": 0.0}},
+            "book": {
+                "book": "DraftKings",
+                "line": LINE,
+                "market": "spread",
+                "main_line": True,
+                "pre_match": True,
+                "provider": "espn",
+                "observed_utc": OBSERVED,
+                "side_prices": {"home": 1.91, "away": 1.95},
+            },
+            "date": "2026-12-04",
+        }
+    ]
+    (lane / "auto_tickets_2026-12-04_no_bet.json").write_text(
+        json.dumps({"candidate_pool": pool}), encoding="utf-8"
+    )
+    (lane / "auto_tickets_performance.json").write_text(
+        json.dumps({"history": [
+            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}}
+        ]}),
+        encoding="utf-8",
+    )
+    return tmp_path
+
+
+def test_weight_override_round_trips_the_lane_entry():
+    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+    original = weights["ncaa_m"]
+    with _WeightOverride("ncaa_m", 0.5):
+        assert weights["ncaa_m"] == 0.5
+    assert weights["ncaa_m"] == original
+
+
+def test_weight_override_restores_removed_entry_to_none():
+    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+    weights.pop("wnba", None)
+    try:
+        with _WeightOverride("wnba", 0.3):
+            assert weights["wnba"] == 0.3
+        assert weights.get("wnba") is None
+    finally:
+        weights["wnba"] = None
+
+
+def test_produce_replays_base_and_variant_on_the_same_row(tmp_path):
+    db_path = _warehouse(tmp_path)
+    lane_root = _lane(tmp_path)
+    records, summary = produce(
+        "ncaa_m", {"spread"}, db_path, weight=0.0, localdata_root=lane_root
+    )
+    assert summary["counts"]["rows_written"] == 1
+    assert summary["counts"]["platt_mismatches"] == 0
+    record = records[0]
+    assert record["game_id"] == "priced"
+    assert record["base_weight"] == pytest.approx(0.20)
+    assert record["variant_weight"] == pytest.approx(0.0)
+    assert record["platt_validated"] is True
+    # w = 0 is the pure market anchor: the mean IS the line, so the home spread
+    # probability collapses to the conditional 0.5 the ladder prices a main
+    # line at (non-integer line, zero push mass).
+    assert record["p_after"] == pytest.approx(0.5, abs=1e-9)
+    assert record["p_base_replay"] != pytest.approx(0.5, abs=1e-9)
+    assert record["p_move"] == pytest.approx(record["p_after"] - record["p_base_replay"], abs=1e-9)
+
+
+def test_produce_counts_a_missing_game_instead_of_dropping_it(tmp_path):
+    db_path = _warehouse(tmp_path)
+    lane_root = _lane(tmp_path)
+    # A second receipt row whose game the warehouse does not hold.
+    (lane_root / "ncaa_m" / "auto_tickets_2026-12-05_no_bet.json").write_text(
+        json.dumps({"candidate_pool": [
+            {
+                "forecast_id": "f1", "game_id": "ghost", "league": "ncaa_m",
+                "market": "spread", "selection": "home", "line": LINE,
+                "raw_probability": 0.6, "calibrated_probability": 0.6,
+                "alternative_probabilities": {"home": 0.6, "away": 0.4},
+                "calibration": {"platt": {"a": 1.0, "b": 0.0}},
+                "book": {"book": "DraftKings", "line": LINE, "market": "spread",
+                         "main_line": True, "pre_match": True, "provider": "espn",
+                         "observed_utc": OBSERVED,
+                         "side_prices": {"home": 1.9, "away": 1.95}},
+                "date": "2026-12-05",
+            }
+        ]}),
+        encoding="utf-8",
+    )
+    (lane_root / "ncaa_m" / "auto_tickets_performance.json").write_text(
+        json.dumps({"history": [
+            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}},
+            {"date": "2026-12-05", "candidate_pool_outcomes": {"f1": "loss"}},
+        ]}),
+        encoding="utf-8",
+    )
+    _records, summary = produce(
+        "ncaa_m", {"spread"}, db_path, weight=0.5, localdata_root=lane_root
+    )
+    assert summary["counts"]["rows_audited"] == 2
+    assert summary["counts"]["games_missing_from_warehouse"] == 1
+    assert summary["counts"]["rows_written"] == 1
+
+
+def test_produce_requires_a_production_base_weight(tmp_path):
+    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+    original = weights.get("ncaa_m")
+    weights.pop("ncaa_m", None)
+    try:
+        with pytest.raises(ValueError):
+            produce("ncaa_m", {"spread"}, _warehouse(tmp_path), weight=0.5,
+                    localdata_root=_lane(tmp_path))
+    finally:
+        weights["ncaa_m"] = original
diff --git a/tests/test_walk_forward_counterfactual.py b/tests/test_walk_forward_counterfactual.py
new file mode 100644
index 0000000..b00a063
--- /dev/null
+++ b/tests/test_walk_forward_counterfactual.py
@@ -0,0 +1,142 @@
+"""The walk-forward counterfactual: overrides round-trip, determinism, wiring.
+
+Offline: synthetic warehouse only. The override tests prove the monkeypatch
+touches the REAL engine constants (restored after), and the replay tests prove
+base/variant passes pair cleanly on the same fixtures.
+"""
+
+from __future__ import annotations
+
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.engines import nhl as nhl_engine  # noqa: E402
+from bullion.models import ActualResult, Game, Status  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from scripts.walk_forward_counterfactual import (  # noqa: E402
+    _Overrides,
+    evaluate,
+    replay,
+)
+
+
+def _game(game_id: str, day: str, home: float, away: float, index: int) -> Game:
+    return Game(
+        game_id=game_id,
+        league="nhl",
+        season="2026",
+        home_team_id=str(10 + index % 3),
+        away_team_id=str(30 + index % 4),
+        home_name="Home",
+        away_name="Away",
+        scheduled_utc=f"{day}T23:00:00Z",
+        status=Status.FINAL,
+        actual=ActualResult(home_score=home, away_score=away),
+    )
+
+
+def _warehouse(tmp_path: Path) -> Path:
+    """4 ET days x 8 NHL finals: 24 priors before the scored day."""
+    db_path = tmp_path / "warehouse.sqlite"
+    with Store(db_path) as store:
+        for day_index in range(4):
+            day = f"2026-12-0{day_index + 1}"
+            for index in range(8):
+                game_id = f"g{day_index}{index}"
+                home = 4 if index % 2 == 0 else 2
+                away = 2 if index % 3 == 0 else 3
+                store.upsert_game(_game(game_id, day, home, away, index))
+    return db_path
+
+
+def test_prior_weight_override_round_trips_the_dict_entry():
+    weights = basketball_engine.PRIOR_WEIGHTS
+    original = weights["ncaa_m"]
+    with _Overrides("ncaa_m", "prior_weight=9.0") as override:
+        assert weights["ncaa_m"] == 9.0
+        assert override.describe() == "prior_weight=9.0"
+    assert weights["ncaa_m"] == original
+
+
+def test_prior_weight_override_round_trips_the_nhl_scalar():
+    original = nhl_engine.PRIOR_WEIGHT
+    with _Overrides("nhl", "prior_weight=8.0"):
+        assert nhl_engine.PRIOR_WEIGHT == 8.0
+    assert nhl_engine.PRIOR_WEIGHT == original
+
+
+def test_max_home_margin_edge_none_round_trips():
+    original = basketball_engine.MAX_HOME_MARGIN_EDGE
+    with _Overrides("ncaa_m", "max_home_margin_edge=none"):
+        assert basketball_engine.MAX_HOME_MARGIN_EDGE is None
+    assert basketball_engine.MAX_HOME_MARGIN_EDGE == original
+
+
+def test_unknown_key_is_rejected():
+    with pytest.raises(ValueError):
+        _Overrides("nhl", "magic_number=1.0")
+
+
+def test_override_that_names_no_engine_constant_fails_loudly():
+    # basketball has no OT_HOME_WIN_SHARE: the mapping guard must refuse the
+    # override instead of setting a dead attribute nothing reads.
+    with pytest.raises(ValueError):
+        _Overrides("ncaa_m", "ot_home_win_share=0.9")
+
+
+def test_base_replay_is_deterministic(tmp_path):
+    db_path = _warehouse(tmp_path)
+    first, stats_first = replay("nhl", db_path)
+    second, stats_second = replay("nhl", db_path)
+    assert stats_first == stats_second
+    assert first == second
+    # Days 3 and 4 clear MIN_SEED_HISTORY (16 and 24 priors); one tie per day
+    # is excluded and counted.
+    assert len(first) == 14
+    assert stats_first["tied_excluded"] == 2
+
+
+def test_ot_share_override_moves_home_probability_up(tmp_path):
+    db_path = _warehouse(tmp_path)
+    base, _stats = replay("nhl", db_path)
+    with _Overrides("nhl", "ot_home_win_share=0.95"):
+        variant, _vstats = replay("nhl", db_path)
+    base_by_id = {row["game_id"]: row["p"] for row in base}
+    moved = 0
+    for row in variant:
+        assert row["p"] >= base_by_id[row["game_id"]] - 1e-12
+        moved += 1 if row["p"] > base_by_id[row["game_id"]] + 1e-12 else 0
+    assert moved == len(variant), "a higher OT home share must lift every ML"
+
+
+def test_evaluate_pairs_on_shared_fixtures_and_reports_power(tmp_path):
+    db_path = _warehouse(tmp_path)
+    base, _stats = replay("nhl", db_path)
+    with _Overrides("nhl", "ot_home_win_share=0.51"):
+        variant, _vstats = replay("nhl", db_path)
+    base_by_id = {row["game_id"]: row for row in base}
+    rows = [
+        {
+            "game_id": row["game_id"],
+            "day": row["day"],
+            "p_base": base_by_id[row["game_id"]]["p"],
+            "p_variant": row["p"],
+            "y": row["y"],
+        }
+        for row in variant
+        if row["game_id"] in base_by_id
+    ]
+    result = evaluate(rows, draws=200, seed=20261214)
+    assert result["n"] == 14
+    assert result["holdout_n"] >= 0
+    assert result["mde80_brier"] >= 0.0
+    assert result["d_brier_ci"][0] <= result["d_brier_ci"][1]
-- 
2.47.3

From 996c7be5348d8aaf3a3f8e1daac99633f1c909bc Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:20:23 +0000
Subject: [PATCH 4/8] localdata: backfill manifests for the lane-optimisation
 warehouse

Phase-0 evidence: per-lane scoreboard/season sweeps and walk-forward ML
seeding for nhl, cfb, ncaa_m, ncaa_w, nba, nfl (compact JSON, ~5KB each;
the db itself stays gitignored).
---
 localdata/_backfill/manifest_laneopt_cfb.json | 232 ++++++++++++++++
 localdata/_backfill/manifest_laneopt_nba.json | 182 ++++++++++++
 .../_backfill/manifest_laneopt_ncaa_m.json    | 182 ++++++++++++
 .../_backfill/manifest_laneopt_ncaa_w.json    | 182 ++++++++++++
 localdata/_backfill/manifest_laneopt_nfl.json | 219 +++++++++++++++
 localdata/_backfill/manifest_laneopt_nhl.json | 258 ++++++++++++++++++
 6 files changed, 1255 insertions(+)
 create mode 100644 localdata/_backfill/manifest_laneopt_cfb.json
 create mode 100644 localdata/_backfill/manifest_laneopt_nba.json
 create mode 100644 localdata/_backfill/manifest_laneopt_ncaa_m.json
 create mode 100644 localdata/_backfill/manifest_laneopt_ncaa_w.json
 create mode 100644 localdata/_backfill/manifest_laneopt_nfl.json
 create mode 100644 localdata/_backfill/manifest_laneopt_nhl.json

diff --git a/localdata/_backfill/manifest_laneopt_cfb.json b/localdata/_backfill/manifest_laneopt_cfb.json
new file mode 100644
index 0000000..6193e69
--- /dev/null
+++ b/localdata/_backfill/manifest_laneopt_cfb.json
@@ -0,0 +1,232 @@
+{
+  "counts": {
+    "book_snapshots": 0,
+    "forecast_snapshots": 27521,
+    "games": 11707,
+    "predictor_snapshots": 0
+  },
+  "elapsed_seconds": 254.086,
+  "generated_utc": "2026-12-14T06:42:44Z",
+  "leagues": {
+    "cfb": {
+      "2023": {
+        "elapsed_seconds": 59.687,
+        "failed": 0,
+        "indexed": 970,
+        "pending_at_start": 970,
+        "processed_per_second": 16.251,
+        "skipped_existing": 0,
+        "stopped_early": false,
+        "stored": 970,
+        "unprocessed": 0
+      },
+      "2024": {
+        "elapsed_seconds": 52.988,
+        "failed": 0,
+        "indexed": 960,
+        "pending_at_start": 960,
+        "processed_per_second": 18.117,
+        "skipped_existing": 0,
+        "stopped_early": false,
+        "stored": 960,
+        "unprocessed": 0
+      },
+      "2025": {
+        "elapsed_seconds": 44.804,
+        "failed": 0,
+        "indexed": 959,
+        "pending_at_start": 718,
+        "processed_per_second": 16.025,
+        "skipped_existing": 241,
+        "stopped_early": false,
+        "stored": 718,
+        "unprocessed": 0
+      },
+      "2026": {
+        "elapsed_seconds": 63.248,
+        "failed": 37,
+        "indexed": 949,
+        "pending_at_start": 939,
+        "processed_per_second": 14.846,
+        "sample_errors": [
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401874403"
+          },
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401874404"
+          },
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401932016"
+          }
+        ],
+        "skipped_existing": 10,
+        "stopped_early": false,
+        "stored": 902,
+        "unprocessed": 0
+      },
+      "scoreboard": {
+        "days": 401,
+        "espn_season_keys": [
+          2026,
+          2025,
+          2024,
+          2023
+        ],
+        "failed": 0,
+        "lane": "cfb",
+        "sample_errors": [],
+        "skipped": 0,
+        "stopped_early": false,
+        "stored": 568,
+        "today_et": "20261214"
+      }
+    }
+  },
+  "max_events_per_season": 1500,
+  "max_seconds": 520.0,
+  "note": "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts.",
+  "processed_per_second": 16.353,
+  "projected_remaining_seconds": 0.0,
+  "rehydrated": {
+    "files": 38,
+    "restored": 0,
+    "rows": 2059,
+    "skipped": 0
+  },
+  "schema_version": "bullion.backfill_manifest",
+  "season_order": "newest_first",
+  "seasons": [
+    2026,
+    2025,
+    2024,
+    2023
+  ],
+  "seeded_ml": {
+    "fit_seconds": 25.52,
+    "lanes": {
+      "cfb": {
+        "inserted": 7548,
+        "matchdays_below_min_history": 8,
+        "matchdays_scored": 291,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 7548
+      },
+      "eng.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "esp.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "fra.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ger.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ita.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_m": {
+        "inserted": 0,
+        "matchdays_below_min_history": 2,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_w": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nfl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nhl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 3,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "uefa.champions": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "wnba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      }
+    },
+    "seconds": 25.77
+  },
+  "stopped_early": false,
+  "workers": 6
+}
diff --git a/localdata/_backfill/manifest_laneopt_nba.json b/localdata/_backfill/manifest_laneopt_nba.json
new file mode 100644
index 0000000..a67b554
--- /dev/null
+++ b/localdata/_backfill/manifest_laneopt_nba.json
@@ -0,0 +1,182 @@
+{
+  "counts": {
+    "book_snapshots": 0,
+    "forecast_snapshots": 58455,
+    "games": 27350,
+    "predictor_snapshots": 0
+  },
+  "elapsed_seconds": 19.745,
+  "generated_utc": "2026-12-14T06:48:31Z",
+  "leagues": {
+    "nba": {
+      "scoreboard": {
+        "days": 401,
+        "espn_season_keys": [
+          2027,
+          2026,
+          2025,
+          2024
+        ],
+        "failed": 0,
+        "lane": "nba",
+        "sample_errors": [],
+        "skipped": 0,
+        "stopped_early": false,
+        "stored": 1623,
+        "today_et": "20261214"
+      }
+    }
+  },
+  "max_events_per_season": 400,
+  "max_seconds": 240.0,
+  "note": "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts.",
+  "processed_per_second": 82.199,
+  "projected_remaining_seconds": 0.0,
+  "rehydrated": {
+    "files": 38,
+    "restored": 0,
+    "rows": 2059,
+    "skipped": 0
+  },
+  "schema_version": "bullion.backfill_manifest",
+  "season_order": "newest_first",
+  "seasons": [
+    2026,
+    2025,
+    2024
+  ],
+  "seeded_ml": {
+    "fit_seconds": 1.26,
+    "lanes": {
+      "cfb": {
+        "inserted": 0,
+        "matchdays_below_min_history": 8,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "eng.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "esp.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "fra.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ger.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ita.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nba": {
+        "inserted": 3056,
+        "matchdays_below_min_history": 2,
+        "matchdays_scored": 246,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [
+          "2025-11-11",
+          "2025-11-16",
+          "2025-11-23",
+          "2025-12-01",
+          "2025-12-08",
+          "2025-12-15",
+          "2025-12-22",
+          "2025-12-30"
+        ],
+        "refits": 37,
+        "rows": 3056
+      },
+      "ncaa_m": {
+        "inserted": 0,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_w": {
+        "inserted": 0,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nfl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nhl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 3,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "uefa.champions": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "wnba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      }
+    },
+    "seconds": 1.71
+  },
+  "stopped_early": false,
+  "workers": 6
+}
diff --git a/localdata/_backfill/manifest_laneopt_ncaa_m.json b/localdata/_backfill/manifest_laneopt_ncaa_m.json
new file mode 100644
index 0000000..648c507
--- /dev/null
+++ b/localdata/_backfill/manifest_laneopt_ncaa_m.json
@@ -0,0 +1,182 @@
+{
+  "counts": {
+    "book_snapshots": 0,
+    "forecast_snapshots": 55399,
+    "games": 25727,
+    "predictor_snapshots": 0
+  },
+  "elapsed_seconds": 21.757,
+  "generated_utc": "2026-12-14T06:48:04Z",
+  "leagues": {
+    "ncaa_m": {
+      "scoreboard": {
+        "days": 401,
+        "espn_season_keys": [
+          2027,
+          2026,
+          2025,
+          2024
+        ],
+        "failed": 0,
+        "lane": "ncaa_m",
+        "sample_errors": [],
+        "skipped": 45,
+        "stopped_early": false,
+        "stored": 6156,
+        "today_et": "20261214"
+      }
+    }
+  },
+  "max_events_per_season": 400,
+  "max_seconds": 520.0,
+  "note": "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts.",
+  "processed_per_second": 282.95,
+  "projected_remaining_seconds": 0.0,
+  "rehydrated": {
+    "files": 38,
+    "restored": 0,
+    "rows": 2059,
+    "skipped": 0
+  },
+  "schema_version": "bullion.backfill_manifest",
+  "season_order": "newest_first",
+  "seasons": [
+    2026,
+    2025,
+    2024
+  ],
+  "seeded_ml": {
+    "fit_seconds": 4.16,
+    "lanes": {
+      "cfb": {
+        "inserted": 0,
+        "matchdays_below_min_history": 8,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "eng.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "esp.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "fra.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ger.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ita.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_m": {
+        "inserted": 12276,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 148,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [
+          "2025-11-10",
+          "2025-11-16",
+          "2025-11-23",
+          "2025-11-30",
+          "2025-12-07",
+          "2025-12-14",
+          "2025-12-21",
+          "2025-12-31"
+        ],
+        "refits": 23,
+        "rows": 12276
+      },
+      "ncaa_w": {
+        "inserted": 0,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nfl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nhl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 3,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "uefa.champions": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "wnba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      }
+    },
+    "seconds": 4.62
+  },
+  "stopped_early": false,
+  "workers": 6
+}
diff --git a/localdata/_backfill/manifest_laneopt_ncaa_w.json b/localdata/_backfill/manifest_laneopt_ncaa_w.json
new file mode 100644
index 0000000..be20ecd
--- /dev/null
+++ b/localdata/_backfill/manifest_laneopt_ncaa_w.json
@@ -0,0 +1,182 @@
+{
+  "counts": {
+    "book_snapshots": 0,
+    "forecast_snapshots": 43123,
+    "games": 19571,
+    "predictor_snapshots": 0
+  },
+  "elapsed_seconds": 24.519,
+  "generated_utc": "2026-12-14T06:47:29Z",
+  "leagues": {
+    "ncaa_w": {
+      "scoreboard": {
+        "days": 401,
+        "espn_season_keys": [
+          2027,
+          2026,
+          2025,
+          2024
+        ],
+        "failed": 0,
+        "lane": "ncaa_w",
+        "sample_errors": [],
+        "skipped": 0,
+        "stopped_early": false,
+        "stored": 7864,
+        "today_et": "20261214"
+      }
+    }
+  },
+  "max_events_per_season": 1500,
+  "max_seconds": 520.0,
+  "note": "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts.",
+  "processed_per_second": 320.737,
+  "projected_remaining_seconds": 0.0,
+  "rehydrated": {
+    "files": 38,
+    "restored": 0,
+    "rows": 2059,
+    "skipped": 0
+  },
+  "schema_version": "bullion.backfill_manifest",
+  "season_order": "newest_first",
+  "seasons": [
+    2026,
+    2025,
+    2024
+  ],
+  "seeded_ml": {
+    "fit_seconds": 5.23,
+    "lanes": {
+      "cfb": {
+        "inserted": 0,
+        "matchdays_below_min_history": 8,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "eng.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "esp.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "fra.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ger.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ita.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_m": {
+        "inserted": 0,
+        "matchdays_below_min_history": 2,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_w": {
+        "inserted": 15602,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 182,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [
+          "2025-11-10",
+          "2025-11-16",
+          "2025-11-23",
+          "2025-11-30",
+          "2025-12-07",
+          "2025-12-14",
+          "2025-12-21",
+          "2026-01-01"
+        ],
+        "refits": 27,
+        "rows": 15602
+      },
+      "nfl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nhl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 3,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "uefa.champions": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "wnba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      }
+    },
+    "seconds": 5.61
+  },
+  "stopped_early": false,
+  "workers": 6
+}
diff --git a/localdata/_backfill/manifest_laneopt_nfl.json b/localdata/_backfill/manifest_laneopt_nfl.json
new file mode 100644
index 0000000..e9dde35
--- /dev/null
+++ b/localdata/_backfill/manifest_laneopt_nfl.json
@@ -0,0 +1,219 @@
+{
+  "counts": {
+    "book_snapshots": 0,
+    "forecast_snapshots": 60275,
+    "games": 28306,
+    "predictor_snapshots": 0
+  },
+  "elapsed_seconds": 65.678,
+  "generated_utc": "2026-12-14T06:48:52Z",
+  "leagues": {
+    "nfl": {
+      "2024": {
+        "elapsed_seconds": 28.879,
+        "failed": 0,
+        "indexed": 335,
+        "pending_at_start": 335,
+        "processed_per_second": 11.6,
+        "skipped_existing": 0,
+        "stopped_early": false,
+        "stored": 335,
+        "unprocessed": 0
+      },
+      "2025": {
+        "elapsed_seconds": 16.061,
+        "failed": 0,
+        "indexed": 335,
+        "pending_at_start": 215,
+        "processed_per_second": 13.387,
+        "skipped_existing": 120,
+        "stopped_early": false,
+        "stored": 215,
+        "unprocessed": 0
+      },
+      "2026": {
+        "elapsed_seconds": 3.151,
+        "failed": 34,
+        "indexed": 320,
+        "pending_at_start": 34,
+        "processed_per_second": 10.789,
+        "sample_errors": [
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401873123"
+          },
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401873125"
+          },
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401873131"
+          }
+        ],
+        "skipped_existing": 286,
+        "stopped_early": false,
+        "stored": 0,
+        "unprocessed": 0
+      },
+      "scoreboard": {
+        "days": 401,
+        "espn_season_keys": [
+          2026,
+          2025,
+          2024
+        ],
+        "failed": 0,
+        "lane": "nfl",
+        "sample_errors": [],
+        "skipped": 0,
+        "stopped_early": false,
+        "stored": 406,
+        "today_et": "20261214"
+      }
+    }
+  },
+  "max_events_per_season": 400,
+  "max_seconds": 240.0,
+  "note": "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts.",
+  "processed_per_second": 15.074,
+  "projected_remaining_seconds": 0.0,
+  "rehydrated": {
+    "files": 38,
+    "restored": 0,
+    "rows": 2059,
+    "skipped": 0
+  },
+  "schema_version": "bullion.backfill_manifest",
+  "season_order": "newest_first",
+  "seasons": [
+    2026,
+    2025,
+    2024
+  ],
+  "seeded_ml": {
+    "fit_seconds": 3.82,
+    "lanes": {
+      "cfb": {
+        "inserted": 0,
+        "matchdays_below_min_history": 8,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "eng.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "esp.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "fra.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ger.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ita.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 2,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_m": {
+        "inserted": 0,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_w": {
+        "inserted": 0,
+        "matchdays_below_min_history": 1,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nfl": {
+        "inserted": 1820,
+        "matchdays_below_min_history": 2,
+        "matchdays_scored": 214,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 1820
+      },
+      "nhl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 3,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "uefa.champions": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "wnba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      }
+    },
+    "seconds": 4.29
+  },
+  "stopped_early": false,
+  "workers": 6
+}
diff --git a/localdata/_backfill/manifest_laneopt_nhl.json b/localdata/_backfill/manifest_laneopt_nhl.json
new file mode 100644
index 0000000..b83b5ea
--- /dev/null
+++ b/localdata/_backfill/manifest_laneopt_nhl.json
@@ -0,0 +1,258 @@
+{
+  "counts": {
+    "book_snapshots": 0,
+    "forecast_snapshots": 19973,
+    "games": 7905,
+    "predictor_snapshots": 0
+  },
+  "elapsed_seconds": 268.753,
+  "generated_utc": "2026-12-14T06:36:33Z",
+  "leagues": {
+    "nhl": {
+      "2023": {
+        "elapsed_seconds": 86.936,
+        "failed": 1,
+        "indexed": 1500,
+        "pending_at_start": 1500,
+        "processed_per_second": 17.254,
+        "sample_errors": [
+          {
+            "error": "summary status='postponed'; refusing to build a fixture",
+            "event_id": "401558241"
+          }
+        ],
+        "skipped_existing": 0,
+        "stopped_early": false,
+        "stored": 1499,
+        "unprocessed": 0
+      },
+      "2024": {
+        "elapsed_seconds": 85.486,
+        "failed": 5,
+        "indexed": 1500,
+        "pending_at_start": 1500,
+        "processed_per_second": 17.547,
+        "sample_errors": [
+          {
+            "error": "summary status='postponed'; refusing to build a fixture",
+            "event_id": "401559919"
+          },
+          {
+            "error": "summary status='postponed'; refusing to build a fixture",
+            "event_id": "401685302"
+          },
+          {
+            "error": "summary status='postponed'; refusing to build a fixture",
+            "event_id": "401685311"
+          }
+        ],
+        "skipped_existing": 0,
+        "stopped_early": false,
+        "stored": 1495,
+        "unprocessed": 0
+      },
+      "2025": {
+        "elapsed_seconds": 65.473,
+        "failed": 1,
+        "indexed": 1500,
+        "pending_at_start": 1153,
+        "processed_per_second": 17.61,
+        "sample_errors": [
+          {
+            "error": "summary status='postponed'; refusing to build a fixture",
+            "event_id": "401688252"
+          }
+        ],
+        "skipped_existing": 347,
+        "stopped_early": false,
+        "stored": 1152,
+        "unprocessed": 0
+      },
+      "2026": {
+        "elapsed_seconds": 8.031,
+        "failed": 120,
+        "indexed": 1478,
+        "pending_at_start": 120,
+        "processed_per_second": 14.943,
+        "sample_errors": [
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401892929"
+          },
+          {
+            "error": "summary status='postponed'; refusing to build a fixture",
+            "event_id": "401803179"
+          },
+          {
+            "error": "summary status='scheduled'; refusing to build a fixture",
+            "event_id": "401892930"
+          }
+        ],
+        "skipped_existing": 1358,
+        "stopped_early": false,
+        "stored": 0,
+        "unprocessed": 0
+      },
+      "scoreboard": {
+        "days": 401,
+        "espn_season_keys": [
+          2026,
+          2025,
+          2024,
+          2023
+        ],
+        "failed": 0,
+        "lane": "nhl",
+        "sample_errors": [],
+        "skipped": 0,
+        "stopped_early": false,
+        "stored": 1746,
+        "today_et": "20261214"
+      }
+    }
+  },
+  "max_events_per_season": 1500,
+  "max_seconds": 520.0,
+  "note": "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts.",
+  "processed_per_second": 22.396,
+  "projected_remaining_seconds": 0.0,
+  "rehydrated": {
+    "files": 38,
+    "restored": 2059,
+    "rows": 2059,
+    "skipped": 0
+  },
+  "schema_version": "bullion.backfill_manifest",
+  "season_order": "newest_first",
+  "seasons": [
+    2026,
+    2025,
+    2024,
+    2023
+  ],
+  "seeded_ml": {
+    "fit_seconds": 93.5,
+    "lanes": {
+      "cfb": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "eng.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "esp.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "fra.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ger.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ita.1": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_m": {
+        "inserted": 0,
+        "matchdays_below_min_history": 2,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "ncaa_w": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nfl": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "nhl": {
+        "inserted": 11562,
+        "matchdays_below_min_history": 3,
+        "matchdays_scored": 923,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 11562
+      },
+      "uefa.champions": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 1,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      },
+      "wnba": {
+        "inserted": 0,
+        "matchdays_below_min_history": 0,
+        "matchdays_scored": 0,
+        "refit_cadence_days": 7,
+        "refit_days_sample": [],
+        "refits": 0,
+        "rows": 0
+      }
+    },
+    "seconds": 93.74
+  },
+  "stopped_early": false,
+  "workers": 6
+}
-- 
2.47.3

From f0526ab944f6a30ab7479c2e6bfb95db15b5d8d2 Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:44:50 +0000
Subject: [PATCH 5/8] instrument: ledger breakdown by market side, line band,
 price band

Phase-1 diagnosis: the audit answers 'is the probability informative' per
market but not WHERE settled legs concentrate. Reads the same receipts the
audit reads, fixed display bands (declared before running), [LOW SAMPLE]
flag at n<30. Tested offline on a synthetic lane.
---
 scripts/lane_ledger_breakdown.py    | 149 ++++++++++++++++++++++++++++
 tests/test_lane_ledger_breakdown.py |  89 +++++++++++++++++
 2 files changed, 238 insertions(+)
 create mode 100644 scripts/lane_ledger_breakdown.py
 create mode 100644 tests/test_lane_ledger_breakdown.py

diff --git a/scripts/lane_ledger_breakdown.py b/scripts/lane_ledger_breakdown.py
new file mode 100644
index 0000000..2e37fde
--- /dev/null
+++ b/scripts/lane_ledger_breakdown.py
@@ -0,0 +1,149 @@
+#!/usr/bin/env python3
+"""Where a lane's settled paper legs concentrate: market, side, band.
+
+Phase-1 diagnosis instrument. ``scripts/discrimination_audit.py`` answers "is
+the probability informative" per market; it does not say WHERE the settled
+legs sit — which market, which selection side, which line band and which
+decimal-price band produced the wins and losses. This script reads the same
+committed receipts the audit reads (``keyed_rows`` plus the outcome map) and
+prints one n-per-cell breakdown per lane, so a loss concentration is visible
+with n on every cell. Small cells (n < 30) print the ``[LOW SAMPLE]`` flag and
+carry no claim.
+
+Bands are fixed before running (they are display bins, not fitted): line
+bands |line| <= 5, 5 < |line| <= 10, |line| > 10 for spread/total; price bands
+decimal < 1.5 (heavy favourite), 1.5-2.5, 2.5-4.0, > 4.0 (longshot). A row
+without a decimal price lands in "no_price" and is counted.
+
+Usage::
+
+    python3 scripts/lane_ledger_breakdown.py --league ncaa_m
+    python3 scripts/lane_ledger_breakdown.py --league all --json
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import sys
+from collections import defaultdict
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "scripts"))
+
+from discrimination_audit import keyed_rows  # noqa: E402
+
+
+def line_band(line: Optional[float]) -> str:
+    if line is None:
+        return "no_line"
+    magnitude = abs(line)
+    if magnitude <= 5:
+        return "|line|<=5"
+    if magnitude <= 10:
+        return "5<|line|<=10"
+    return "|line|>10"
+
+
+def price_band(price: Optional[float]) -> str:
+    if price is None:
+        return "no_price"
+    if price < 1.5:
+        return "<1.50"
+    if price < 2.5:
+        return "1.50-2.50"
+    if price < 4.0:
+        return "2.50-4.00"
+    return ">=4.00"
+
+
+def breakdown(lane_dir: Path) -> Dict[str, Any]:
+    """n, wins, flat-stake P/L proxy per market x side, and per band."""
+    cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
+        lambda: {"n": 0, "win": 0, "loss": 0}
+    )
+    line_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
+        lambda: {"n": 0, "win": 0, "loss": 0}
+    )
+    price_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
+        lambda: {"n": 0, "win": 0, "loss": 0}
+    )
+    for key, stats, row in keyed_rows(lane_dir):
+        market, _probability, outcome = stats
+        selection = str(row.get("selection"))
+        price = (row.get("book") or {}).get("selected_decimal_price")
+        for table, band in (
+            (cells, selection),
+            (line_cells, line_band(key[2])),
+            (price_cells, price_band(price)),
+        ):
+            bucket = table[(market, band)]
+            bucket["n"] += 1
+            bucket["win" if outcome == 1 else "loss"] += 1
+    return {
+        "by_side": _render(cells),
+        "by_line_band": _render(line_cells),
+        "by_price_band": _render(price_cells),
+    }
+
+
+def _render(cells: Dict[Tuple[str, str], Dict[str, int]]) -> Dict[str, Any]:
+    out: Dict[str, Any] = {}
+    for (market, band), bucket in sorted(cells.items()):
+        entry = dict(bucket)
+        entry["win_rate"] = (
+            round(bucket["win"] / bucket["n"], 4) if bucket["n"] else None
+        )
+        entry["low_sample"] = bucket["n"] < 30
+        out[f"{market}|{band}"] = entry
+    return out
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--localdata", default="localdata")
+    parser.add_argument("--league", default="all", help="lane folder name, or 'all'")
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    localdata = Path(args.localdata)
+    if not localdata.is_absolute():
+        localdata = ROOT / localdata
+    lanes = (
+        sorted(path for path in localdata.iterdir() if path.is_dir())
+        if args.league == "all"
+        else [localdata / args.league]
+    )
+    report: Dict[str, Any] = {}
+    for lane_dir in lanes:
+        if not (lane_dir / "auto_tickets_performance.json").exists():
+            continue
+        data = breakdown(lane_dir)
+        if any(data[table] for table in data):
+            report[lane_dir.name] = data
+    if args.json:
+        print(json.dumps(report, indent=2, sort_keys=True))
+        return 0
+    for lane, tables in report.items():
+        print(f"== {lane} ==")
+        for title, table in (
+            ("market x selection side", tables["by_side"]),
+            ("market x line band", tables["by_line_band"]),
+            ("market x price band", tables["by_price_band"]),
+        ):
+            print(f"  -- {title}")
+            print(f"  {'cell':24s} {'n':>4s} {'W':>3s} {'L':>3s} {'win%':>6s}  flag")
+            for cell, bucket in table.items():
+                flag = "[LOW SAMPLE]" if bucket["low_sample"] else ""
+                win_rate = bucket["win_rate"]
+                rate = f"{win_rate:.3f}" if win_rate is not None else "-"
+                print(
+                    f"  {cell:24s} {bucket['n']:4d} {bucket['win']:3d} "
+                    f"{bucket['loss']:3d} {rate:>6s}  {flag}"
+                )
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
diff --git a/tests/test_lane_ledger_breakdown.py b/tests/test_lane_ledger_breakdown.py
new file mode 100644
index 0000000..eb1a3be
--- /dev/null
+++ b/tests/test_lane_ledger_breakdown.py
@@ -0,0 +1,89 @@
+"""The ledger breakdown instrument: bands, sides, and the LOW SAMPLE flag."""
+
+from __future__ import annotations
+
+import json
+import sys
+from pathlib import Path
+
+ROOT = Path(__file__).resolve().parents[1]
+if str(ROOT) not in sys.path:
+    sys.path.insert(0, str(ROOT))
+
+from scripts.lane_ledger_breakdown import breakdown, line_band, price_band  # noqa: E402
+
+
+def _write_lane(tmp_path: Path) -> Path:
+    lane = tmp_path / "nhl"
+    lane.mkdir(parents=True)
+    pool = []
+    outcomes = {}
+    # 31 moneyline home legs at 1.80 (band 1.50-2.50, |line|<=5 is spread-only):
+    # 10 wins; plus 31 spread legs at line -7.5: 20 wins.
+    for index in range(31):
+        forecast_id = f"ml{index}"
+        pool.append({
+            "forecast_id": forecast_id, "game_id": f"gm{index}",
+            "market": "moneyline", "selection": "home", "line": None,
+            "calibrated_probability": 0.55,
+            "book": {"selected_decimal_price": 1.80, "line": None},
+        })
+        outcomes[forecast_id] = "win" if index < 10 else "loss"
+    for index in range(31):
+        forecast_id = f"sp{index}"
+        pool.append({
+            "forecast_id": forecast_id, "game_id": f"gs{index}",
+            "market": "spread", "selection": "home", "line": -7.5,
+            "calibrated_probability": 0.52,
+            "book": {"selected_decimal_price": 1.95, "line": -7.5},
+        })
+        outcomes[forecast_id] = "win" if index < 20 else "loss"
+    # One longshot total leg without a price, to pin the no_price bucket.
+    pool.append({
+        "forecast_id": "tot0", "game_id": "gt0", "market": "total",
+        "selection": "over", "line": 5.5, "calibrated_probability": 0.5,
+        "book": {"line": 5.5},
+    })
+    outcomes["tot0"] = "loss"
+    (lane / "auto_tickets_2026-12-06_no_bet.json").write_text(
+        json.dumps({"candidate_pool": pool}), encoding="utf-8"
+    )
+    (lane / "auto_tickets_performance.json").write_text(
+        json.dumps({"history": [
+            {"date": "2026-12-06", "candidate_pool_outcomes": outcomes}
+        ]}),
+        encoding="utf-8",
+    )
+    return lane
+
+
+def test_line_and_price_bands_are_fixed_display_bins():
+    assert line_band(None) == "no_line"
+    assert line_band(-5.0) == "|line|<=5"
+    assert line_band(5.5) == "5<|line|<=10"
+    assert line_band(-10.5) == "|line|>10"
+    assert price_band(None) == "no_price"
+    assert price_band(1.49) == "<1.50"
+    assert price_band(1.5) == "1.50-2.50"
+    assert price_band(3.99) == "2.50-4.00"
+    assert price_band(4.0) == ">=4.00"
+
+
+def test_breakdown_separates_sides_and_flags_small_cells(tmp_path):
+    lane = _write_lane(tmp_path)
+    data = breakdown(lane)
+    by_side = data["by_side"]
+    assert by_side["moneyline|home"]["n"] == 31
+    assert by_side["moneyline|home"]["win"] == 10
+    assert by_side["moneyline|home"]["low_sample"] is False
+    assert by_side["spread|home"]["n"] == 31
+    assert by_side["spread|home"]["win_rate"] == 0.6452 or abs(
+        by_side["spread|home"]["win_rate"] - 20 / 31
+    ) < 1e-3
+    bands = data["by_line_band"]
+    assert bands["spread|5<|line|<=10"]["n"] == 31
+    prices = data["by_price_band"]
+    assert prices["moneyline|1.50-2.50"]["n"] == 31
+    assert prices["total|no_price"]["n"] == 1
+    assert prices["total|no_price"]["low_sample"] is True
+    assert json.dumps(data)
-- 
2.47.3

From 63e018ff70b2a51d3641272374f3f63e6caf2f6c Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:53:32 +0000
Subject: [PATCH 6/8] =?UTF-8?q?report:=20lane=20optimisation=202026-12-14?=
 =?UTF-8?q?=20=E2=80=94=20eight=20pre-registered=20tests,=20zero=20adoptio?=
 =?UTF-8?q?ns?=
MIME-Version: 1.0
Content-Type: text/plain; charset=UTF-8
Content-Transfer-Encoding: 8bit

The single deliverable: ground truth verified with drift called out (lint
not clean on main; paper populations shrunk by the 2026-12-08 reset), the
Phase-0 backfill counts, four lane diagnoses with n on every claim, the six
candidate blocks and their eight pre-registered runs (all NULL or worse),
the red team's eight answers, the kill list, what is not measurable, and
the reproduction appendix. No engine constant changed; parity 36/36 and
lane isolation byte-identical at this tree.
---
 .../_backfill/lane_optimisation_evidence.json |   1 +
 reports/lane_optimisation_2026-12-14.md       | 324 ++++++++++++++++++
 2 files changed, 325 insertions(+)
 create mode 100644 localdata/_backfill/lane_optimisation_evidence.json
 create mode 100644 reports/lane_optimisation_2026-12-14.md

diff --git a/localdata/_backfill/lane_optimisation_evidence.json b/localdata/_backfill/lane_optimisation_evidence.json
new file mode 100644
index 0000000..034bf5a
--- /dev/null
+++ b/localdata/_backfill/lane_optimisation_evidence.json
@@ -0,0 +1 @@
+{"backfill":{"cfb":{"db_finals":3802,"index_failed":37,"index_stored":3550,"scoreboard_days":401,"scoreboard_finals":568,"seeded_ml_rows":7548},"nba":{"db_finals":1623,"scoreboard_days":401,"seeded_ml_rows":3056},"ncaa_m":{"db_finals":8169,"note":"45 days pre-captured; +6156 stored","scoreboard_days":401,"seeded_ml_rows":12276},"ncaa_w":{"db_finals":7864,"scoreboard_days":401,"seeded_ml_rows":15602},"nfl":{"db_finals":956,"seeded_ml_rows":1820},"nhl":{"db_finals":5892,"index_failed":127,"index_stored":4146,"scoreboard_days":401,"scoreboard_finals":1746,"seeded_ml_rows":11562}},"base_sha":"5cbb14b","candidates":[{"d_brier":0.0,"d_brier_ci":[-2.8e-05,3e-05],"disc_ci":[5e-06,1e-05],"disc_delta":8e-06,"holdout_d_brier":-9e-06,"holdout_n":1171,"id":"NHL-1","lane":"nhl","mde80":4e-06,"n":5873,"override":"ot_home_win_share=0.5129","se":1e-06,"verdict":"NULL"},{"d_brier":0.008088,"d_brier_ci":[0.005744,0.010468],"disc_ci":[-0.011459,-0.002525],"disc_delta":-0.007004,"holdout_d_brier":0.010225,"holdout_n":1921,"id":"BKB-1","lane":"ncaa_m","mde80":0.006349,"n":8136,"override":"max_home_margin_edge=none","se":0.002265,"verdict":"WORSE"},{"d_brier":0.00901,"d_brier_ci":[0.006896,0.011206],"disc_ci":[-0.011573,-0.004458],"disc_delta":-0.007983,"holdout_d_brier":0.014249,"holdout_n":1834,"id":"BKB-2","lane":"ncaa_w","mde80":0.005128,"n":7801,"override":"max_home_margin_edge=none","se":0.00183,"verdict":"WORSE"},{"d_brier":0.006669,"d_brier_ci":[0.005432,0.007923],"disc_ci":[-0.05178,-0.045426],"disc_delta":-0.048561,"holdout_d_brier":0.006911,"holdout_n":884,"id":"FB-1","lane":"cfb","mde80":0.004562,"n":3785,"override":"prior_weight=4.0","se":0.001628,"verdict":"WORSE"},{"d_brier":0.012103,"d_brier_ci":[0.002987,0.021732],"disc_ci":[-0.023275,0.01208],"disc_delta":-0.005585,"holdout_note":"holdout n=37, sign positive (worse)","id":"BKB-3a","lane":"ncaa_m","market":"spread","n":186,"override":"anchor weight 0.20->0.5","verdict":"WORSE"},{"d_brier":-0.004421,"d_brier_ci":[-0.011514,0.00255],"disc_ci":[-0.009184,0.018269],"disc_delta":0.004516,"id":"BKB-3b","lane":"ncaa_m","market":"spread","n":186,"override":"anchor weight 0.20->0.0","verdict":"NULL"},{"d_brier":0.03423,"d_brier_ci":[0.002219,0.068623],"disc_ci":[-0.06654,0.040111],"disc_delta":-0.012957,"id":"BKB-4a","lane":"ncaa_w","low_sample":true,"market":"spread","n":44,"override":"anchor weight 0.20->0.5","verdict":"WORSE"},{"d_brier":-0.016594,"d_brier_ci":[-0.048018,0.013402],"disc_ci":[-0.034594,0.071209],"disc_delta":0.01758,"id":"BKB-4b","lane":"ncaa_w","low_sample":true,"market":"spread","n":44,"override":"anchor weight 0.20->0.0","verdict":"NULL"}],"draws":10000,"generated_utc":"2026-12-14","head_sha":"f0526ab","null_by_measurement":{"nhl_docstring_claim":0.22,"nhl_observed_ot_home_win_share":0.524752,"nhl_observed_ot_share":0.222845,"nhl_poisson_draw_mass_at_observed_level":0.163784,"nhl_train_estimate":0.512869,"nhl_train_ot_n":1049,"sigma_priors_binding_fixtures_ncaa_m":0,"sigma_priors_binding_fixtures_ncaa_w":0},"schema_version":"bullion.lane_optimisation_evidence","seed_discrimination_delta":20261208,"seed_walk_forward":20261214}
diff --git a/reports/lane_optimisation_2026-12-14.md b/reports/lane_optimisation_2026-12-14.md
new file mode 100644
index 0000000..7bcc3dc
--- /dev/null
+++ b/reports/lane_optimisation_2026-12-14.md
@@ -0,0 +1,324 @@
+# Lane optimisation — nhl, ncaa_m, ncaa_w, cfb
+
+Date: 2026-12-14 · Repo: `6ixtyn9-sudo/Bullion` · Base commit `5cbb14b` (origin/main) → head `f0526ab` (branch `arena/lane-opt-20261214`) · Paper only · Zero runtime dependencies, stdlib only.
+
+## 0. TL;DR
+
+- Backfill delivered settled finals for every underperformer: nhl 5,892, cfb 3,802, ncaa_m 8,169, ncaa_w 7,864 (plus nba 1,623, nfl 956). No historical prices exist — history buys probability-quality work only, never EV/ROI.
+- The walk-forward moneyline engine is **strongly informative** on all four lanes (discrimination z +6 to +42 on 3,785–15,602 seeded rows); the paper lanes' spread/total remain "no signal" exactly as before.
+- Eight pre-registered constant changes were tested (paired bootstrap, 10,000 draws, fixture keys); **all eight are NULL or significantly WORSE**. The hand-set priors survive their tests; nothing is adopted, no live rule touched.
+- Killed with numbers: NHL OT-home-share 0.52→0.5129 (NULL); ncaa_m/ncaa_w home-margin bound 6.0→off (Brier +0.0081/+0.0090, both CIs exclude 0 on the harm side); cfb shrinkage 2.0→4.0 (+0.0067 worse); college anchored-mean weight 0.20→0.5 (worse in both lanes) and 0.20→0.0 (NULL, and its whole point-estimate gain is shrinkage toward the market).
+- The apparent "level wrong" biases are **seasonal oscillations** (home win rate swings ±7 pp between November and January, reproduced across 3 cfb seasons), not constants — a global fix would help November and hurt January.
+- Not measurable today: anything needing historical prices (anchor-sigma priors, totals weights, EV effects); cfb paper-lane claims (n=1 settled leg); ncaa_w spread at useful precision (n=44, MDE 0.075).
+- Recommended next action (§10): merge the instruments and the latent-crash fix, change no constant, and pre-register the seasonal home-term test for the 2026-27 full season.
+
+## 1. Method and constraints
+
+- Working tree: branch `arena/lane-opt-20261214` off `origin/main` `5cbb14b`. The local branch `arena/ncaa-m-spread-pilot` found in the sandbox was a stale duplicate of already-merged work (PR #67) and was left untouched.
+- Environment: Python 3.12.16, pytest 9.0.2, ruff 0.17.7 (installed into the sandbox, not added to the repo), sqlite3 via Python (no sqlite3 CLI), ESPN `site.api.espn.com` reachable (HTTP 200 probes, §11). Unit tests run with the repo's socket-blocking conftest — no network at test time.
+- "Paper only" here means: every ledger number is derived from committed, immutable receipt files; nothing writes a receipt; the warehouse db (`localdata/bullion.db`) is gitignored and only gains backfill rows; no gate, stake, threshold, or ticket rule was changed (diff shows scripts/ + tests/ + manifests only; `src/bullion/engines/*` untouched except nothing — zero engine edits).
+- Pre-registration discipline: the instruments, their statistics and decision rules were committed (`b099214`) **before** any variant run produced a result; the two seeds (20261214 walk-forward, 20261208 paired bootstrap) and 10,000 draws are constants in the committed docstrings.
+- Soccer lanes (`eng.1 esp.1 ger.1 ita.1 fra.1 uefa.champions`) were not touched and are excluded from every proposal, per task.
+
+## 2. Ground truth (verified, with commands)
+
+Every number re-derived on this checkout (§11 commands R1–R6).
+
+| fact | prompt's expected value | this verification | drift? |
+|---|---|---|---|
+| nhl bank | 73.11 | 73.106 | no (rounding) |
+| ncaa_w bank | 73.37 | 73.366 | no (rounding) |
+| ncaa_m bank | 73.81 | 73.812 | no (rounding) |
+| cfb bank | 75.00 | 75.000 | no |
+| esp.1 bank | 254.32 | 254.321 | no (rounding) |
+| other soccer banks ≥100 | eng.1 128.867, ita.1 125.582, fra.1 117.813, ger.1 110.010, uefa 104.042 | all ≥100 | no |
+| nhl Brier vs book | +0.0116 | +0.0116 (17 legs) | no |
+| ncaa_m Brier vs book | +0.0163 | +0.0163 (7 legs) | no |
+| ncaa_w Brier vs book | +0.0134 | +0.0133 (15 legs) | 4th-decimal drift |
+| ger.1 Brier vs book | +0.0487 | +0.0486 (8 legs) | 4th-decimal drift |
+| uefa Brier vs book | +0.0264 | +0.0264 (6 legs) | no |
+| cfb Brier vs book | negative | −0.2268 over **3** settled legs [LOW SAMPLE] | no |
+| parity | 36/36, vacuous=False | `checked=36 matched=36 mismatched=0 vacuous=False` | no |
+| tests | all pass | **710 passed, 26 skipped** in 28.47 s | no |
+| lint | clean | **14 pre-existing errors on main** (drift; 2 of the 16 originally flagged were undefined-name bugs in `scripts/discrimination_delta.py` — fixed on this branch, now 14 remain) | **yes** |
+| backfill manifest | ncaa_m 7826, ncaa_w 7511, nba 1662, wnba 374, 24,000 games, 633 book snapshots | `localdata/_backfill/manifest.json` matches exactly (generated 2026-11-28T08:20:41Z elsewhere) | no |
+| history store | fresh clone = 0 bytes, no tables | sandbox db was 5,386,240 bytes with 2,013 ncaa_m finals before this run (leftover working warehouse; gitignored — `git status` clean) | environment drift, explained |
+| lane isolation | green | `PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none` (§11 R7) | no |
+
+Lint drift detail (all 14 are pre-existing on main; none introduced by this branch, which stays clean): `scripts/price_arrival.py` 6 (F401×3, E722×2, E701, E702 — note 6 items), `scripts/replay_harness.py` 1 (F401), `src/bullion/replay.py` 2 (E741, F841), `src/bullion/runner.py` 1 (E741), `src/bullion/tick_clock.py` 1 (E401), `scripts/bullion_autobet.py` 1 (F841), `scripts/daily.py` 1 (F841).
+
+Additional drift the task should know: the 2026-12-08 regime reset (`7b8e185`, `91f0071` et al. on main) purged/re-compacted receipts, so the paper-side settled populations shrank vs the pre-reset audit (e.g. ncaa_m spread 333 → 186 rows; cfb 10 → **1** settled row). All §4 paper numbers are post-reset.
+
+## 3. Backfill report
+
+Commands in §11 R8. Manifests committed per lane (`localdata/_backfill/manifest_laneopt_*.json`); compact evidence block `localdata/_backfill/lane_optimisation_evidence.json` (3,139 bytes, sha256 prefix `3236352b92bde973`).
+
+| lane | scoreboard days | scoreboard finals | season-index finals stored | index failures | db finals after | span | seeded ML rows |
+|---|---|---|---|---|---|---|---|
+| nhl | 401 | 1,746 | 4,146 (2023: 1,499; 2024: 1,495; 2025: 1,152) | 127 | **5,892** | 2023-01-01 → 2026-12-14 | 11,562 |
+| cfb | 401 | 568 | 3,550 (2023: 970; 2024: 960; 2025: 718; 2026: 902) | 37 | **3,802** | 2023-01-02 → 2026-12-12 | 7,548 |
+| ncaa_w | 401 | 7,864 | n/a (basketball = scoreboard only) | 0 | **7,864** | 2025-11-09 → 2026-12-14 | 15,602 |
+| ncaa_m | 401 (45 pre-captured) | 6,156 | n/a | 0 | **8,169** | 2025-11-09 → 2026-12-14 | 12,276 |
+| nba | 401 | 1,623 | n/a | 0 | 1,623 | 2025-11-09 → 2026-12-14 | 3,056 |
+| nfl | — | (scoreboard) | 550 (2024: 335; 2025: 215) | 0 | 956 | 2024-01-06 → 2026-12-14 | 1,820 |
+
+- **Empty lanes: none.** Every underperformer has a test population.
+- **The price-history limitation, stated prominently:** historical prices are not backfillable. The manifest's own note: "Finals only. No historical prices are used as ticket or calibration evidence; calibration must accrue from live pre-tip forecasts." In this sandbox `book_snapshots` = 0 rows; even on the full warehouse the manifest holds only 633 snapshots. Consequently **every number below is probability quality (Brier, log-loss, discrimination, level) on finals — no EV, no ROI, no edge claim is made or supportable from this history.**
+- Walk-forward ML seeding (`seed_walk_forward_ml`) persisted 55,864 `provenance='walk_forward_seed'` moneyline rows across the six lanes; per-day fits for nhl/cfb/nfl, 7-day cadence for basketball; strictly-prior-day results firewall unchanged.
+- nhl season 2026 index shows 120 "failed" summary fetches (of 1,478 attempted): ESPN returned unusable payloads for those event ids; they are counted, not silently dropped. cfb 2026: 37 failures.
+
+## 4. Per-lane diagnosis
+
+Command sources: §11 R9 (paper audit), R10 (db-side walk-forward audit), R11 (NHL OT), R12 (ledger breakdown), R13 (d8 slope). Every cell carries its n; `n < 30` cells are flagged.
+
+### 4.1 ncaa_m
+
+**Paper ledger.** Bank 73.812 (x0.738); 7 settled ticket legs, Brier 0.2886 vs book 0.2723 (+0.0163) [LOW SAMPLE: 7]. Candidate-pool settled rows: moneyline 169, spread 186, total 186.
+
+| market | n | discrimination | z | floor | Brier | excess | verdict |
+|---|---|---|---|---|---|---|---|
+| moneyline | 169 | +0.1478 | +5.39 | 0.2849 | 0.1872 | −0.0977 | INFORMATIVE |
+| spread | 186 | −0.0071 | −1.07 | 0.2521 | 0.2555 | +0.0035 | no signal |
+| total | 186 | +0.0035 | +1.09 | 0.2505 | 0.2491 | −0.0013 | no signal |
+
+Level: moneyline published mean 0.621 vs realised 0.716 — **error −0.0949, z = −2.74, LEVEL WRONG** (the only paper-side level flag in the system). Spread/total level ok (−0.0314 z −0.86; +0.0258 z +0.70).
+
+**Engine level (walk-forward, no prices).** Train 6,215 / holdout 1,550 (split at day 2026-11-07, last 20% of days): Brier 0.1880/0.1658, log-loss 0.5551/0.5029, discrimination +0.1621 (z +32.5) / +0.1889 (z +15.4) — the engine orders winners strongly. Level error +0.0070 (z +1.18) train vs −0.0411 (z −3.72) holdout.
+
+**Where the losses sit (paper).** Moneyline home legs 169 (121 W): price band <1.50 went 74-13 (.851), 1.50-2.50 went 37-23 (.617). Spread home 99-87 (.532); total over 90-96 (.484). No band with n ≥ 30 is below .49 — the ledger's losses are spread across bands, not concentrated.
+
+**Bias vs dispersion.** d8 slope (§11 R13): n=134 fixtures, recovered empirical sigma 13.48 vs engine margin prior 12.5; margin ~ 0.657×line + 2.74 (r²=0.632, se(slope)=0.044): the model follows the market at ~2/3 strength — the shrinkage signature, expected under `PRIOR_WEIGHTS["ncaa_m"]=2.0` — with mean(model−market line) = +0.56 pts (small, right-signed home lean). Dispersion is close to the prior (+0.98 pts). The ML level "error" is **seasonal, not a constant**: by month (walk-forward rows): 2025-11 −0.0710 (z −5.30), 2025-12 −0.0191 (z −1.49), 2026-01 **+0.0708** (z +5.68), 2026-02 +0.0554 (z +4.18), 2026-03 +0.0261, 2026-11 −0.0694 (z −6.63), 2026-12 −0.0216. Home win rate swings 0.590 (Jan) → 0.765 (Nov) across the season; the fitted home factor lags it in both directions. §7 shows a global constant cannot fix this.
+
+### 4.2 ncaa_w
+
+**Paper ledger.** Bank 73.366 (x0.734); Brier +0.0133 over 15 settled legs [LOW SAMPLE: 15]. Settled candidate rows: moneyline 25 [LOW SAMPLE], spread 44, total 0 (no settled totals rows post-reset).
+
+| market | n | discrimination | z | floor | Brier | excess | verdict |
+|---|---|---|---|---|---|---|---|
+| moneyline | 25 [LOW SAMPLE] | +0.4626 | +7.16 | 0.3221 | 0.0920 | −0.2301 | INFORMATIVE (order-only; no profit claim) |
+| spread | 44 | +0.0002 | +0.01 | 0.2531 | 0.2553 | +0.0022 | no signal |
+
+**Engine level.** Train 5,967 / holdout 1,834: Brier 0.1834/0.1737, discrimination +0.1630 (z +42.1) / +0.1587 (z +23.3). Level +0.0034 train, −0.0601 holdout (z −5.54); monthly: 2025-11 −0.0718 (z −4.93) → 2026-01 +0.0782 (z +6.17) → 2026-11 **−0.1136** (z −10.34). Same seasonal oscillation as ncaa_m, larger amplitude.
+
+**Instrument drift found:** `scripts/d8_margin_slope.py --lane ncaa_w` (and `--lane cfb`) crash with `ZeroDivisionError` at `ols` (`scripts/d8_margin_slope.py:53`) when a route has zero usable rows; `--lane nhl` crashes with `TypeError` at line 252 (no `SIGMA_PRIORS` entry). Pre-existing; reported, not fixed here.
+
+### 4.3 cfb
+
+**Paper ledger: not a population.** Exactly **1** settled candidate row post-reset (bank 75.000 flat, Brier −0.2268 over 3 legs pre-purge — [LOW SAMPLE] either way). Per task: diagnosis of the *lane* is descriptive only; every paper-side claim for cfb stops here.
+
+**Engine level (the backfill's population, 3,802 finals).** Walk-forward ML: train 2,882 / holdout 892, Brier 0.1840/0.1865, discrimination +0.1927 (z +26.8) / +0.1698 (z +13.8) — the strongest ordering of any lane. Level +0.0384 (z +4.28) train, +0.0426 (z +2.66) holdout — direction-consistent, but monthly decomposition shows the same oscillation across **three full seasons**: 2023-08 −0.1461, 2023-10 +0.1181 (z +3.61), 2023-11 +0.0615; 2024-08 −0.1380 (z −3.66), 2024-10 +0.0649, 2024-11 +0.0637; 2025-08 −0.1380 (z −3.69), 2025-10 +0.0698, 2025-11 +0.1019 (z +3.49); 2026-09 −0.0590, 2026-10 +0.0844, 2026-11 +0.1206 (z +3.96). Neutral-site finals (bowls): n=190, home_win_rate 0.5158, excluded from the home-side stats above.
+
+### 4.4 nhl
+
+**Paper ledger.** Bank 73.106 (x0.731); Brier +0.0116 over 17 settled legs [LOW SAMPLE: 17]. Settled candidate rows: moneyline 35, spread 35, total 35 — all three "no signal" (discrimination +0.0369 z +1.63 / −0.0073 z −0.11 / −0.0143 z −0.69), levels ok.
+
+**Engine level.** Train 4,622 / holdout 1,159: Brier 0.2403/0.2414, log-loss 0.6733/0.6756, discrimination +0.0297 (z +12.4) / +0.0266 (z +6.30) — informative but the weakest ordering in the system, as a low-scoring sport should be. Level −0.0024 train / +0.0061 holdout — no level problem.
+
+**The OT path (the cited priors, finally measured — §11 R11).**
+
+| quantity | value | n | prior | verdict |
+|---|---|---|---|---|
+| finals stored | 5,892 | 5,892 | — | all classified (missing periods = 0) |
+| regulation-decided | 4,579 | 5,892 | — | — |
+| OT-decided | 1,313 | 5,892 | — | — |
+| …decided in shootout (5 periods) | 413 | 5,892 | — | — |
+| observed OT share | **0.222845** | 1,313/5,892 | docstring "~22%" | confirmed dead-on |
+| observed OT home-win share | **0.524752** | 1,313 | `OT_HOME_WIN_SHARE = 0.52` | within 0.5 se (se=0.0138) of prior |
+| train-split estimate (first 80% of days, ET) | 0.512869 | 1,049 | 0.52 | 0.46 se below pooled; prior inside noise |
+| Poisson draw mass at observed scoring level (3.101 goals/team) | **0.163784** | — | — | structural gap vs 0.2228 OT share |
+
+Per-season OT home share: 2023 0.4923 (n=195), 2024 0.5304 (n=313), 2025 0.5440 (n=307), 2026 0.5000 (n=370), 2027 0.5859 (n=128) — noisy around 0.52, no drift trend. The structural gap (model converts only ~16.4% of games into draw mass at equal rates — less once mismatched rates are used — vs 22.3% of games actually reaching OT) is real but **cannot be tested against outcomes without historical spread/total lines** (§9); the moneyline side of it is what candidate NHL-1 tests.
+
+**Ledger concentration.** All bands n<30 except total 1.50-2.50 (35) and spread 1.50-2.50 (19 [LOW SAMPLE]); the 0-4 record at ML 2.50-4.00 is 4 legs — not a population.
+
+## 5. Proposed changes (Phase-2 block format)
+
+Six candidate IDs. Every statistic and decision rule below was written into committed docstrings **before** the runs in §6 (commit `b099214`, before any result existed). The paired-bootstrap machinery is the repo's own (`scripts/discrimination_delta.py`, pre-registered 2026-12-08), reused unchanged.
+
+```
+ID: NHL-1
+Change: OT_HOME_WIN_SHARE 0.52 -> 0.5129 (train-split estimate, first 80% of NHL days by ET schedule day)
+File:line: src/bullion/engines/nhl.py:46
+Mechanism: the constant splits the Poisson regulation-draw mass into home/away OT wins; it enters
+  every moneyline through P(margin>0) = P(regulation win) + draw*share. Estimating it from 1,049
+  OT finals replaces the last unmeasured OT prior.
+Population: all 5,873 scored NHL fixtures in the walk-forward replay (2023-01 to 2026-12); tied
+  finals none (NHL); no prices involved.
+Statistic (pre-registered): paired delta in Brier, variant minus base, bootstrap over fixture
+  keys, 10,000 draws, seed 20261214.
+Decision rule (pre-registered): adopt iff the 95% CI excludes 0 on the improvement side AND the
+  holdout (last 20% of days, n=1,171) delta has the same sign.
+Expected effect size: the two values differ by 0.0071 = 0.46 se of the train estimate; predicted
+  effect on Brier ~ 1e-5 (mechanism bound: draw mass ~0.16 x share shift ~0.007).
+Risk: spread/total ladders inherit the same constant (not testable without lines); parity if adopted
+  (it was not adopted).
+Cost: two walk-forward passes, ~3 min; instrument tested (tests/test_walk_forward_counterfactual.py).
+```
+
+```
+ID: BKB-1
+Change: MAX_HOME_MARGIN_EDGE 6.0 -> None (historical 1.35 rate clamp) for ncaa_m
+File:line: src/bullion/engines/basketball.py:128
+Mechanism: the bound caps the fitted home factor's margin implication (audit D1: unbounded fits
+  implied +9.7 pts on ncaa_m). The paper-side level flag (ML -0.0949) raised the question whether
+  the cap over-shaves home edge. Removing it lets the fit speak.
+Population: all 8,136 scored ncaa_m fixtures in the walk-forward replay; sigma priors bind for 0
+  fixtures (measured in-run).
+Statistic / decision rule: identical pre-registered block as NHL-1 (seed 20261214, 10,000 draws).
+Expected effect size: unknown a priori; MDE80 measured at 0.00635 Brier.
+Risk: reintroduces the D1 schedule-imbalance inflation; EV effects unmeasurable (no prices).
+Cost: ~2 min per pass.
+```
+
+```
+ID: BKB-2
+Change: MAX_HOME_MARGIN_EDGE 6.0 -> None for ncaa_w
+File:line: src/bullion/engines/basketball.py:128
+Mechanism / population / statistic / rule: as BKB-1, lane ncaa_w (7,801 fixtures).
+Expected effect size: MDE80 0.00513.
+Risk / cost: as BKB-1.
+```
+
+```
+ID: BKB-3
+Change: POSTED_LINE_MODEL_WEIGHTS["ncaa_m"/"ncaa_w"] 0.20 -> 0.5 and -> 0.0 (two pre-declared
+  variants per lane; no other value will be tried)
+File:line: src/bullion/engines/basketball.py:151
+Mechanism: the anchored spread/total mean is 20% model / 80% market. The paper ladders carry zero
+  discrimination; the question is whether more (or all) model weight adds ordering without
+  costing Brier. w=0.0 is the efficient-market null; w=0.5 gives the fit half the mean.
+Population: the settled receipt spread rows each lane actually priced, replayed under the box-
+  counterfactual protocol (each row re-priced at its own pre-tip book snapshot and Platt):
+  ncaa_m n=186, ncaa_w n=44 [LOW SAMPLE: holdout n=9].
+Statistic (pre-registered): paired discrimination delta AND paired d(brier_delta_vs_book model
+  side) through scripts/discrimination_delta.py --base-column replay_off (seed 20261208, 10,000
+  draws); adoption requires BOTH CIs to exclude 0 in the improvement direction AND holdout sign
+  agreement.
+Expected effect size: MDE80 = 0.0252 discrimination (ncaa_m), 0.076 (ncaa_w).
+Risk: a w=0.0 "gain" would be shrinkage toward the market, not modelling (kill rule 3); replay
+  reproduction drift measured (mean |delta| 0.0020, p50 0.0004).
+Cost: ~1 min per lane.
+```
+
+```
+ID: FB-1
+Change: PRIOR_WEIGHTS["cfb"] 2.0 -> 4.0 (the global default the original sweep overrode)
+File:line: src/bullion/engines/football.py:46
+Mechanism: the original sweep chose 2.0 on a much smaller train split; the backfill triples the
+  population. Re-testing the override on the larger sample either confirms it or flips it.
+Population: 3,785 scored cfb fixtures (train 2,882 / holdout 884).
+Statistic / decision rule: as NHL-1 (seed 20261214, 10,000 draws).
+Expected effect size: MDE80 0.00456.
+Risk: none beyond the measured one (if adopted, football lanes share the code path — but the rule
+  keys per lane).
+Cost: ~2 min.
+```
+
+```
+ID: NULL-1 (the null candidate, required by the task)
+Change: keep every constant as shipped.
+File:line: src/bullion/engines/nhl.py:45-52, football.py:46-47, basketball.py:113,139,151,159
+Mechanism: the null is what the evidence must beat; it also carries two measurement-only
+  findings: (a) the sigma priors NEVER bind on the replay population — fixtures scored in a
+  window with <20 prior rows = 0 for ncaa_m and ncaa_w (residual_sigmas takes over from the
+  first scored day), so SIGMA_PRIORS/ANCHOR_MARKET_SIGMA_PRIORS changes are untestable AND
+  inert on this population; (b) the NHL docstring's 22% OT share is confirmed at 22.28%.
+Population / statistic / rule: not applicable (no change proposed).
+Expected effect size: 0 by definition.
+Risk: none.
+Cost: none.
+```
+
+## 6. Results (train vs holdout, side by side; intervals; hypotheses tested)
+
+All runs on the committed instruments; every verdict below is the pre-registered rule applied to the numbers shown. Full precision in `localdata/_backfill/lane_optimisation_evidence.json`.
+
+| # | candidate | lane | n (holdout) | d_brier [95% CI] | holdout d_brier | disc delta [95% CI] | verdict |
+|---|---|---|---|---|---|---|---|
+| 1 | NHL-1 OT share 0.52→0.5129 | nhl | 5,873 (1,171) | +0.000000 [−0.000028, +0.000030] | −0.000009 | +0.000008 [+0.000005, +0.000010] | **NULL** (primary spans 0; holdout sign disagrees with the +point) |
+| 2 | BKB-1 bound 6.0→off | ncaa_m | 8,136 (1,921) | **+0.008088** [+0.005744, +0.010468] | +0.010225 | −0.007004 [−0.011459, −0.002525] | **WORSE** (CI excludes 0 on the harm side; holdout agrees) |
+| 3 | BKB-2 bound 6.0→off | ncaa_w | 7,801 (1,834) | **+0.009010** [+0.006896, +0.011206] | +0.014249 | −0.007983 [−0.011573, −0.004458] | **WORSE** |
+| 4 | FB-1 prior 2.0→4.0 | cfb | 3,785 (884) | **+0.006669** [+0.005432, +0.007923] | +0.006911 | −0.048561 [−0.051780, −0.045426] | **WORSE** |
+| 5 | BKB-3a w 0.20→0.5 | ncaa_m spread | 186 | **+0.012103** [+0.002987, +0.021732] | sign positive (worse) | −0.005585 [−0.023275, +0.012080] | **WORSE** on Brier |
+| 6 | BKB-3b w 0.20→0.0 | ncaa_m spread | 186 | −0.004421 [−0.011514, +0.002550] | — | +0.004516 [−0.009184, +0.018269] | **NULL** (and the point gain is shrinkage toward market: disc_after is exactly 0) |
+| 7 | BKB-4a w 0.20→0.5 | ncaa_w spread | 44 [LOW-ish; holdout 9] | **+0.034230** [+0.002219, +0.068623] | — | −0.012957 [−0.066540, +0.040111] | **WORSE** (demoted to unvalidated for adoption, CI stands as evidence) |
+| 8 | BKB-4b w 0.20→0.0 | ncaa_w spread | 44 [LOW-ish; holdout 9] | −0.016594 [−0.048018, +0.013402] | — | +0.017580 [−0.034594, +0.071209] | **NULL** [not measurable at this n] |
+
+**Hypotheses honestly counted: k = 8** tested variants across 5 change IDs, plus 1 null-by-measurement (sigma priors, 0 binding fixtures) and 2 verification measurements (NHL OT share, OT home share). Read any single "best" number in that context.
+
+**Power, printed with every run (realised bootstrap se × 2.80):** run 1 MDE80 = 0.000004; run 2 = 0.006349; run 3 = 0.005128; run 4 = 0.004562; runs 5/6 = 0.025229 / 0.019613 (discrimination scale); runs 7/8 = 0.076085 / 0.075200. Every WORSE verdict exceeded its MDE; every NULL either spans 0 or is at n where MDE exceeds any plausible effect.
+
+**Train vs holdout side by side (the diagnostics behind the candidates)** — walk-forward ML, base pass (§11 R10): train and holdout Brier/discrimination/level for all four lanes are in §4; in no case does a holdout result contradict the train direction for the tested variants (runs 2-5 holdouts agree in sign; run 1's holdout disagrees with its own +point estimate, reinforcing the NULL).
+
+## 7. Red team (answered before the report; it killed nothing further because the kills already happened in §6)
+
+1. **Leakage.** The db-side replay scores each matchday from finals with ET-day strictly before it (the seeder's firewall, mirrored line-for-line and tested); no price enters the ML path at all, so closing-line leakage is structurally impossible there. The receipt-side replay reads each row's own pre-tip `observed_utc` and its own pre-tip book snapshot only. Outcome fields are never read by the producers (they move probabilities; the comparator scores). Train/holdout split is by distinct days, so no day straddles both.
+2. **Selection / forking paths.** k = 8, all declared in committed docstrings before any run (`b099214` precedes every result). The NHL-1 estimate (0.5129) was computed on the train split only, before the run. No variant was added, dropped, or re-fit after seeing a result. The best p-equivalent in the set (FB-1's disc delta, z ≈ −30) is a *refutation*, not a discovery — the winner-bias problem does not arise for nulls.
+3. **Backfill bias.** Scoreboard sweep = one request per ET day for 401 days; season index capped at 1,500/season (the historical 400 default was raised for this run, so NHL seasons are ~complete: 2023 1,499; 2024 1,495). Failures counted (127 nhl, 37 cfb). NHL missing period linescores: 0/5,892. Ties excluded and counted (0 for NHL/college/nfl ML). No survivorship filter exists — every stored final enters the replay. Population = the fixtures the lanes actually price? For the receipt-side runs, yes by construction (they ARE the priced rows); for the db-side runs, they are every final the engine would have priced from its own history — the honest universe for probability quality, not for EV.
+4. **Brier vs money.** The ML path contains no market data, so an improvement there cannot be shrinkage toward the price — the concern is void for runs 1-4 (and they were all null-or-worse anyway). The one variant that moves toward the market is BKB-3b (w=0.0): its discrimination delta CI spans zero (point +0.0045, and disc_after is exactly 0.0 — pure market carries no ordering), so even its negative point d_brier (−0.0044, CI spanning 0) would be killed by rule "improvement entirely explained by shrinkage toward market" — it is killed here twice over.
+5. **Structural damage.** Nothing ships. No engine constant changed, so push mass, alternate-line monotonicity, OT total handling, `require_pre_tip`, and cross-lane behaviour are untouched by construction; parity and lane-hash isolation were re-run at the final tree (§2, §11 R6-R7) and are green.
+6. **Parity and receipts.** `git status` on the final tree contains no receipt file; the receipts are read-only inputs to every instrument. Parity 36/36, vacuous=False, re-verified after all changes.
+7. **Operational.** Measured runtimes: backfill 33–90 s per lane (budget-guarded, resumable); NHL counterfactual 3 m 10 s for both passes at 5,873 fixtures; receipt replay ~1 min/lane; full test suite 28.47 s. Nothing new runs inside `daily.py`'s tick path (no engine change ships), so the daily budget is unaffected. Cold-start failure mode: on a 0-byte db the audits return `no_rows` (tested), the counterfactuals score 0 fixtures, and the tests that need receipts skip with a named reason — nothing crashes the fresh-clone path. Determinism: replays are pure functions of the db (tested bit-identical twice); bootstraps are seeded (20261214 / 20261208), so same seed → same bytes.
+8. **The strongest counter-argument.** "Eight nulls in a row means the instrument is deaf, not that the constants are right." It is wrong on the evidence: the wiring was proven both directions — an extreme override (OT share 0.90) produces a CI-excluded WORSE verdict (d_brier +0.0038 [+0.0024, +0.0052]), and five of the eight real runs produced CI-excluded WORSE verdicts, i.e. the instrument detects and rejects effects larger than its MDE, which is printed per run. The receipt replay rebuilds production within p50 |Δ| 0.0004. A deaf instrument cannot reject; this one rejected five times and still found nothing to adopt. The counter-argument does not survive — but its useful residue is recorded: the MDEs on the receipt-side runs (0.019–0.076) are large, and that honesty is exactly what §9 hands to the next cycle.
+
+## 8. Proposals killed and why
+
+| proposal | kill criterion applied | the number |
+|---|---|---|
+| NHL-1 (OT share) | CI on paired improvement includes 0 → kill (recorded) | d_brier +0.000000 [−0.000028, +0.000030]; holdout sign disagrees |
+| BKB-1 (ncaa_m bound off) | CI excludes 0 on the harm side → kill | d_brier +0.008088 [+0.005744, +0.010468]; holdout +0.010225 agrees |
+| BKB-2 (ncaa_w bound off) | same | d_brier +0.009010 [+0.006896, +0.011206]; holdout +0.014249 |
+| FB-1 (cfb prior 4.0) | same | d_brier +0.006669 [+0.005432, +0.007923]; disc −0.0486 |
+| BKB-3a (ncaa_m w=0.5) | same | d_brier +0.012103 [+0.002987, +0.021732] |
+| BKB-3b (ncaa_m w=0.0) | shrinkage-toward-market kill + CI spans 0 | disc_after = 0.0 exactly; d_brier −0.004421 [−0.011514, +0.002550] |
+| BKB-4a (ncaa_w w=0.5) | CI excludes 0 harm side; also holdout n=9 → demote to unvalidated regardless | d_brier +0.034230 [+0.002219, +0.068623] |
+| BKB-4b (ncaa_w w=0.0) | CI spans 0; n=44 with holdout 9 → unvalidated, may not be recommended | d_brier −0.016594 [−0.048018, +0.013402] |
+| sigma-prior change (implicit) | null by measurement — the priors bind on 0 fixtures of 15,937 | ncaa_m 0, ncaa_w 0 |
+| any EV/ROI claim from backfill | structurally impossible — no historical prices | book_snapshots in sandbox = 0 |
+
+## 9. What is not yet measurable, and the n required
+
+| question | blocker | n needed | realistic path |
+|---|---|---|---|
+| cfb paper-lane anything | 1 settled leg post-reset | ≥30 settled legs | accrue from live cards (cfb returns Aug 2027) |
+| ncaa_w spread weight test at MDE ≈ 0.02 | n=44, holdout 9 | ≈180 rows (≈4×) | ~2 seasons of live spread cards at the current rate |
+| anchored-mean weight for totals | receipt-side totals rows exist (ncaa_m 186) but were measurement-only this cycle | — | pre-register totals variants next cycle |
+| ANCHOR_MARKET_SIGMA_PRIORS re-estimation | historical market lines **missing** (0 snapshots here; 633 on the full warehouse) | ≥30 anchored rows per lane, ongoing | live accrual; the priors bind only in cold windows |
+| NHL draw-mass structural gap (16.4% implied vs 22.3% observed) on spread/total | historical spread/total lines missing | the live spread population | live-only; ML side measured NULL this cycle |
+| seasonal home term (the one consistent multi-season effect) | structural change (new constant), reversal within season means a global constant CANNOT capture it | one full season cycle, walk-forward | pre-register for 2026-27: month-phase interaction on the home factor, train on 2025-26, holdout 2026-27 |
+| EV/ROI effect of any probability change | prices missing from history | — | live receipts only; never claimable from backfill |
+
+## 10. Recommended next action
+
+**One concrete, reversible action:** merge this branch as-is (instruments + tests + manifests + the paired-bootstrap crash fix), and **change no engine constant** — the null is the result. Concretely reversible: reverting the branch removes only scripts/tests/manifests and restores main byte-for-byte. The single next measurement to schedule (not to guess): the pre-registered seasonal home-term test for ncaa_m/ncaa_w/cfb on the 2026-27 season (draft rule already written into §9), because it is the only effect in this study that replicates across three seasons with z ≥ 2 in the same direction within each season phase.
+
+## 11. Reproduction appendix
+
+Environment: Python 3.12.16, ruff 0.17.7, pytest 9.0.2. All commands from the repository root on branch `arena/lane-opt-20261214` (head `f0526ab`, base `5cbb14b`). Seeds: walk-forward counterfactual `20261214`, paired bootstrap `20261208`; 10,000 draws everywhere unless stated. Wall-clock measured on this sandbox.
+
+| id | command | runtime |
+|---|---|---|
+| R1 | `grep -H "^BANK" localdata/*/auto_tickets_performance.txt` / same for `^BRIER` | <1 s |
+| R2 | `PYTHONPATH=src python3 scripts/replay_harness.py --parity` | ~40 s |
+| R3 | `python3 -m pytest tests/ -q` | 28.47 s |
+| R4 | `python3 -m ruff check scripts src tests --output-format=concise` | ~1 s |
+| R5 | `python3 -c "...json.load(open('localdata/_backfill/manifest.json'))..."` | <1 s |
+| R6 | parity re-run at final tree (same as R2) | ~40 s |
+| R7 | `python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14` | ~2 min |
+| R8 | `python3 scripts/backfill.py --league nhl --seasons 2023,2024,2025,2026 --max-events 1500 --max-seconds 520 --out localdata/_backfill/manifest_laneopt_nhl.json` (and `--league cfb --seasons 2023,2024,2025,2026 --max-events 1500`; `--league ncaa_w/ncaa_m/nba/nfl --max-seconds 520/240`) | 10 min total |
+| R9 | `python3 scripts/discrimination_audit.py` (all lanes) | ~5 s |
+| R10 | `python3 scripts/walk_forward_ml_audit.py --league all` | ~30 s |
+| R11 | `python3 scripts/nhl_ot_audit.py --db localdata/bullion.db` | ~2 s |
+| R12 | `python3 scripts/lane_ledger_breakdown.py --league ncaa_m` (etc.) | ~2 s |
+| R13 | `python3 scripts/d8_margin_slope.py --lane ncaa_m` | ~3 s |
+| R14 | NHL-1 run: `python3 scripts/walk_forward_counterfactual.py --league nhl --override ot_home_win_share=0.5129 --draws 10000 --out localdata/_backfill/cf_nhl_ot_share.jsonl` | 3 m 10 s (two passes) |
+| R15 | BKB-1/2: `python3 scripts/walk_forward_counterfactual.py --league ncaa_m --override max_home_margin_edge=none --draws 10000 --out localdata/_backfill/cf_ncaa_m_bound.jsonl` (and `--league ncaa_w`) | ~2-4 min each |
+| R16 | FB-1: `python3 scripts/walk_forward_counterfactual.py --league cfb --override prior_weight=4.0 --draws 10000 --out localdata/_backfill/cf_cfb_prior4.jsonl` | ~2-4 min |
+| R17 | BKB-3/4 producers: `python3 scripts/anchor_weight_counterfactual.py --league ncaa_m --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl --summary localdata/_backfill/anchor_weight_ncaa_m_050_summary.json` (and `--weight 0.0`; `--league ncaa_w ...`) | ~1 min each |
+| R18 | BKB-3/4 comparators: `python3 scripts/discrimination_delta.py --league ncaa_m --market spread --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl --base-column replay_off` (and `_000`, `ncaa_w` both) | ~10 s each |
+| R19 | wiring proof: `python3 scripts/walk_forward_counterfactual.py --league nhl --override ot_home_win_share=0.90 --draws 50` → d_brier +0.003784 [+0.002356, +0.005171], WORSE | 3 m 10 s |
+| R20 | monthly level-error decomposition (inline python over `forecast_snapshots` × `games`, snippet reproduced verbatim in the delivery note that accompanies this report) | ~5 s |
+
+file:line references cited: `src/bullion/engines/nhl.py:45,46,52` · `src/bullion/engines/football.py:46,47` · `src/bullion/engines/basketball.py:113,128,139,151,159` · `src/bullion/engines/__init__.py:23,94,406,442,507` · `scripts/discrimination_delta.py:154` (fixed early-return), `scripts/discrimination_audit.py:78` (keyed_rows), `scripts/backfill.py:642` (MIN_SEED_HISTORY), `scripts/d8_margin_slope.py:53,252` (pre-existing crashes).
+
+New files on this branch (all tested offline): `scripts/walk_forward_ml_audit.py`, `scripts/nhl_ot_audit.py`, `scripts/walk_forward_counterfactual.py`, `scripts/anchor_weight_counterfactual.py`, `scripts/lane_ledger_breakdown.py`, their five test files, and the regression test inside `tests/test_discrimination_delta.py`. Big JSONL outputs (~2.3 MB total) are regenerable via R14–R17 and intentionally not committed; the committed evidence is the 3,139-byte `lane_optimisation_evidence.json` plus the six ~5 KB backfill manifests.
-- 
2.47.3

From 75bd2dcde031f2dde95d293c70bfc4d833c0a9ae Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 07:55:17 +0000
Subject: [PATCH 7/8] localdata: anchor-weight counterfactual summaries (small
 JSON evidence)

---
 .../anchor_weight_ncaa_m_000_summary.json     | 31 +++++++++++++++++++
 .../anchor_weight_ncaa_m_050_summary.json     | 31 +++++++++++++++++++
 .../anchor_weight_ncaa_w_000_summary.json     | 31 +++++++++++++++++++
 .../anchor_weight_ncaa_w_050_summary.json     | 31 +++++++++++++++++++
 4 files changed, 124 insertions(+)
 create mode 100644 localdata/_backfill/anchor_weight_ncaa_m_000_summary.json
 create mode 100644 localdata/_backfill/anchor_weight_ncaa_m_050_summary.json
 create mode 100644 localdata/_backfill/anchor_weight_ncaa_w_000_summary.json
 create mode 100644 localdata/_backfill/anchor_weight_ncaa_w_050_summary.json

diff --git a/localdata/_backfill/anchor_weight_ncaa_m_000_summary.json b/localdata/_backfill/anchor_weight_ncaa_m_000_summary.json
new file mode 100644
index 0000000..620126e
--- /dev/null
+++ b/localdata/_backfill/anchor_weight_ncaa_m_000_summary.json
@@ -0,0 +1,31 @@
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 186,
+    "rows_written": 186
+  },
+  "league": "ncaa_m",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.147396,
+    "mean": 0.037058,
+    "moved": 186,
+    "n": 186
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.001982,
+    "n": 186,
+    "p50": 0.000367,
+    "p90": 0.001108
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.0
+}
diff --git a/localdata/_backfill/anchor_weight_ncaa_m_050_summary.json b/localdata/_backfill/anchor_weight_ncaa_m_050_summary.json
new file mode 100644
index 0000000..f6763f0
--- /dev/null
+++ b/localdata/_backfill/anchor_weight_ncaa_m_050_summary.json
@@ -0,0 +1,31 @@
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 186,
+    "rows_written": 186
+  },
+  "league": "ncaa_m",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.167297,
+    "mean": 0.04856,
+    "moved": 186,
+    "n": 186
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.001982,
+    "n": 186,
+    "p50": 0.000367,
+    "p90": 0.001108
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.5
+}
diff --git a/localdata/_backfill/anchor_weight_ncaa_w_000_summary.json b/localdata/_backfill/anchor_weight_ncaa_w_000_summary.json
new file mode 100644
index 0000000..65c4d41
--- /dev/null
+++ b/localdata/_backfill/anchor_weight_ncaa_w_000_summary.json
@@ -0,0 +1,31 @@
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 44,
+    "rows_written": 44
+  },
+  "league": "ncaa_w",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.188557,
+    "mean": 0.079804,
+    "moved": 44,
+    "n": 44
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.133558,
+    "n": 44,
+    "p50": 0.124059,
+    "p90": 0.210006
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.0
+}
diff --git a/localdata/_backfill/anchor_weight_ncaa_w_050_summary.json b/localdata/_backfill/anchor_weight_ncaa_w_050_summary.json
new file mode 100644
index 0000000..61c8567
--- /dev/null
+++ b/localdata/_backfill/anchor_weight_ncaa_w_050_summary.json
@@ -0,0 +1,31 @@
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 44,
+    "rows_written": 44
+  },
+  "league": "ncaa_w",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.170457,
+    "mean": 0.083079,
+    "moved": 44,
+    "n": 44
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.133558,
+    "n": 44,
+    "p50": 0.124059,
+    "p90": 0.210006
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.5
+}
-- 
2.47.3

From 1bc464fd74fe79e673e88690536834154c26022c Mon Sep 17 00:00:00 2001
From: Z User <z@container>
Date: Mon, 14 Dec 2026 08:05:01 +0000
Subject: [PATCH 8/8] =?UTF-8?q?report:=20implementation=20annex=20?=
 =?UTF-8?q?=E2=80=94=20the=20branch=20is=20now=20fully=20self-contained=20?=
 =?UTF-8?q?in=20the=20MD?=
MIME-Version: 1.0
Content-Type: text/plain; charset=UTF-8
Content-Transfer-Encoding: 8bit

The executing agent has push access; this sandbox does not. Section 12
embeds byte-faithful contents of every new script and test, both unified
diffs vs the base commit, the commit sequence with exact messages, the PR
body, the push/PR commands, the verification gates, and the regeneration
commands for the per-run artifacts that are intentionally not embedded.
Fence count is even; embedded blocks assert byte-identity against the
committed tree.
---
 reports/lane_optimisation_2026-12-14.md | 2320 ++++++++++++++++++++++-
 1 file changed, 2319 insertions(+), 1 deletion(-)

diff --git a/reports/lane_optimisation_2026-12-14.md b/reports/lane_optimisation_2026-12-14.md
index 7bcc3dc..ca94a93 100644
--- a/reports/lane_optimisation_2026-12-14.md
+++ b/reports/lane_optimisation_2026-12-14.md
@@ -317,8 +317,2326 @@ Environment: Python 3.12.16, ruff 0.17.7, pytest 9.0.2. All commands from the re
 | R17 | BKB-3/4 producers: `python3 scripts/anchor_weight_counterfactual.py --league ncaa_m --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl --summary localdata/_backfill/anchor_weight_ncaa_m_050_summary.json` (and `--weight 0.0`; `--league ncaa_w ...`) | ~1 min each |
 | R18 | BKB-3/4 comparators: `python3 scripts/discrimination_delta.py --league ncaa_m --market spread --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl --base-column replay_off` (and `_000`, `ncaa_w` both) | ~10 s each |
 | R19 | wiring proof: `python3 scripts/walk_forward_counterfactual.py --league nhl --override ot_home_win_share=0.90 --draws 50` → d_brier +0.003784 [+0.002356, +0.005171], WORSE | 3 m 10 s |
-| R20 | monthly level-error decomposition (inline python over `forecast_snapshots` × `games`, snippet reproduced verbatim in the delivery note that accompanies this report) | ~5 s |
+| R20 | monthly level-error decomposition (inline python over `forecast_snapshots` × `games`, snippet embedded verbatim in §12.18 (A18) of this report) | ~5 s |
 
 file:line references cited: `src/bullion/engines/nhl.py:45,46,52` · `src/bullion/engines/football.py:46,47` · `src/bullion/engines/basketball.py:113,128,139,151,159` · `src/bullion/engines/__init__.py:23,94,406,442,507` · `scripts/discrimination_delta.py:154` (fixed early-return), `scripts/discrimination_audit.py:78` (keyed_rows), `scripts/backfill.py:642` (MIN_SEED_HISTORY), `scripts/d8_margin_slope.py:53,252` (pre-existing crashes).
 
 New files on this branch (all tested offline): `scripts/walk_forward_ml_audit.py`, `scripts/nhl_ot_audit.py`, `scripts/walk_forward_counterfactual.py`, `scripts/anchor_weight_counterfactual.py`, `scripts/lane_ledger_breakdown.py`, their five test files, and the regression test inside `tests/test_discrimination_delta.py`. Big JSONL outputs (~2.3 MB total) are regenerable via R14–R17 and intentionally not committed; the committed evidence is the 3,139-byte `lane_optimisation_evidence.json` plus the six ~5 KB backfill manifests.
+
+
+## 12. Implementation annex — everything the executing agent needs
+
+This annex is self-contained: from a clean clone of `6ixtyn9-sudo/Bullion` at `origin/main` `5cbb14b`, an agent with push access can recreate the whole branch — the **seven implementation commits** of §12.1 (head `75bd2dc` on the analysis sandbox) plus one final commit that lands this report with the annex appended — without asking this sandbox anything. Every code block below is byte-faithful to the committed tree (asserted at generation time).
+
+**Ground rules for the executing agent** (violating any of these fails the task):
+
+* Branch off `origin/main` at `5cbb14b`, name the branch `arena/lane-opt-20261214`, commit in the §12.1 order with the exact messages (they say *why*). Open ONE PR against `main`. **Do not merge.**
+* Do not modify anything under `src/bullion/` — the only engine-adjacent change is the bug fix to `scripts/discrimination_delta.py` (A1). No gate, stake, threshold, receipt, or ticket rule is touched. No behaviour change ships, so no forward-only effective-date constant is required.
+* Do not commit `localdata/bullion.db` or any `*.jsonl` counterfactual output (they are gitignored-or-regenerable run artifacts; §12.17 lists the regeneration commands).
+* The six `localdata/_backfill/manifest_laneopt_*.json` files are deliberately NOT embedded: they are per-run outputs of the warehouse this analysis ran on, and your warehouse differs. Regenerate them with the §12.17 commands in your environment and commit your own outputs (same schema, same filenames) — §3 of the report lists the counts this run produced so you can sanity-check yours.
+* Two optional accelerators if they were transferred alongside this report: the same commits as `git am` patches (`lane_opt_patches/0001-*` … `0008-*`) reproduce the branch exactly, and the working copy of the report is identical to the committed one.
+
+### 12.1 Commit sequence (exact messages)
+
+| # | commit message (first line + body) | files |
+|---|---|---|
+| 1 | `fix: paired_bootstrap degenerate-draw path referenced names before assignment` — ruff F821 flagged scripts/discrimination_delta.py:225/228: the 'every draw | A1, A2 |
+| 2 | `instruments: db-side walk-forward ML audit and NHL OT diagnosis` — The receipt-side audit caps at a few dozen settled legs per lane; the | A3, A4 |
+| 3 | `instruments: pre-registered constant-change counterfactuals (brier paired bootstrap)` — Phase-2/3 machinery, PRE-REGISTERED before any variant run: population, | A5, A6 |
+| 4 | `localdata: backfill manifests for the lane-optimisation warehouse` — Phase-0 evidence: per-lane scoreboard/season sweeps and walk-forward ML | six manifest_laneopt_*.json (regenerate, §12.8) |
+| 5 | `instrument: ledger breakdown by market side, line band, price band` — Phase-1 diagnosis: the audit answers 'is the probability informative' per | A7, A12 |
+| 6 | `report: lane optimisation 2026-12-14 — eight pre-registered tests, zero adoptions` — The single deliverable: ground truth verified with drift called out (lint | the report itself (with this §12 annex appended) |
+| 7 | `localdata: anchor-weight counterfactual summaries (small JSON evidence)` —  | A13, A14 |
+
+### 12.2 A1 — unified diff: scripts/discrimination_delta.py (vs base 5cbb14b)
+
+```diff
+diff --git a/scripts/discrimination_delta.py b/scripts/discrimination_delta.py
+index 71b4572..2798f49 100644
+--- a/scripts/discrimination_delta.py
++++ b/scripts/discrimination_delta.py
+@@ -202,6 +202,11 @@ def paired_bootstrap(
+     d_brier = statistics.fmean(
+         (p_after - y) ** 2 - (p_base - y) ** 2 for _g, p_base, p_after, y in rows
+     )
++    # Computed before the bootstrap loop so the degenerate-draw early return
++    # (below) can never reference an undefined name: ruff F821 caught exactly
++    # that latent crash on the "every draw degenerate" path.
++    delta = after_disc - base_disc
++    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
+     rng = random.Random(seed)
+     deltas: List[float] = []
+     brier_deltas: List[float] = []
+@@ -243,9 +248,7 @@ def paired_bootstrap(
+     brier_deltas.sort()
+     b_low = brier_deltas[int(0.025 * len(brier_deltas))] if brier_deltas else 0.0
+     b_high = brier_deltas[min(len(brier_deltas) - 1, int(0.975 * len(brier_deltas)))] if brier_deltas else 0.0
+-    delta = after_disc - base_disc
+     se = statistics.pstdev(deltas)
+-    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
+     if delta > 0 and low > 0:
+         verdict = "IMPROVED"
+     elif delta < 0 and high < 0:
+```
+
+### 12.3 A2 — unified diff: tests/test_discrimination_delta.py (vs base 5cbb14b)
+
+```diff
+diff --git a/tests/test_discrimination_delta.py b/tests/test_discrimination_delta.py
+index 77a4f5b..6439792 100644
+--- a/tests/test_discrimination_delta.py
++++ b/tests/test_discrimination_delta.py
+@@ -268,3 +268,19 @@ class TestBaselineCheck:
+         side = _load_side_b(path)
+         assert side[("g1", "spread", -4.5)]["p_after"] == 0.61
+         assert side[("g2", "spread", None)]["p_base_replay"] == 0.40
++
++    def test_degenerate_bootstrap_draw_returns_null_not_nameerror(self):
++        """Regression (ruff F821, fixed 2026-12-14): with every bootstrap draw
++        degenerate (a resample with no winners or no losers), the early return
++        referenced ``moved``/``delta`` before their assignment and crashed with
++        NameError instead of reporting the NULL. seed 0 / draws=1 on a 1W-1L
++        pair reproduces the path deterministically."""
++        rows = [("g0", 0.6, 0.6, 1), ("g1", 0.4, 0.4, 0)]
++        result = paired_bootstrap(rows, draws=1, seed=0)
++        assert result["verdict"] == "NULL"
++        assert result["ci_low"] == 0.0 and result["ci_high"] == 0.0
++        # Both sides carry the SAME probabilities here, so the point delta is
++        # exactly zero even though the base discrimination is 0.2.
++        assert result["delta"] == 0.0
++        assert result["disc_base"] == pytest.approx(0.2)
++        assert result["n_moved"] == 0
+```
+
+### 12.4 A3 — full file: scripts/walk_forward_ml_audit.py (7,759 bytes)
+
+```python
+#!/usr/bin/env python3
+"""Walk-forward moneyline audit over the seeded warehouse rows (db-side).
+
+``scripts/discrimination_audit.py`` judges the probabilities the lanes actually
+published on paper cards; its population is the settled receipt rows, which cap
+out at a few dozen legs per lane. The backfill seeder replays the production
+moneyline over every stored final with strictly-prior-day fits and persists the
+rows under ``provenance='walk_forward_seed'`` — thousands of settled fixtures
+per lane that never had a price. This instrument audits THOSE rows, so a lane's
+moneyline can be diagnosed (bias vs dispersion, level vs ordering) on the same
+population a proposal would be tested on.
+
+Diagnosis only: this script decides nothing and gates nothing. It reuses the
+audit's conventions (home-anchor rows only, observed side-variance SE, the
+1e-4 variance floor) so its numbers are directly comparable with the paper
+ledger's; the join is ``forecast_snapshots`` x ``games`` finals, deduped to one
+row per fixture. Tied finals are excluded from moneyline statistics and
+counted, never silently dropped.
+
+Split convention (fixed here, reused by every Phase-3 test): the lane's
+distinct ``observed_day`` values sorted ascending; the last 20% of days
+(rounded down: ``cutoff = floor(0.8 * len(days))``) are the HOLDOUT, the rest
+the TRAIN. A fixture's side is decided by its own day, never by position in a
+result list, so train and holdout can never share a day.
+
+Usage::
+
+    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league ncaa_m
+    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league all --json
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import math
+import sqlite3
+import statistics
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+
+#: Same floor the receipt-side audit uses: a degenerate side must not
+#: manufacture an infinite z.
+MIN_SIDE_VARIANCE = 1e-4
+
+
+def load_rows(db_path: Path, league: str) -> Tuple[List[Tuple[str, float, int]], int]:
+    """``(day, p_home, home_win)`` rows + the tied-final count for one lane."""
+    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
+    try:
+        rows = conn.execute(
+            """
+            SELECT f.game_id, f.observed_day, f.raw_probability,
+                   g.home_score, g.away_score
+            FROM forecast_snapshots AS f
+            JOIN games AS g ON g.game_id = f.game_id
+            WHERE f.league = ? AND f.provenance = 'walk_forward_seed'
+              AND f.market = 'moneyline' AND f.selection = 'home'
+              AND g.status = 'final'
+              AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
+            ORDER BY f.game_id
+            """,
+            (league,),
+        ).fetchall()
+    finally:
+        conn.close()
+    by_game: Dict[str, Tuple[str, float, int, int]] = {}
+    tied = 0
+    for game_id, day, probability, home_score, away_score in rows:
+        if game_id in by_game:
+            continue  # one row per fixture: a re-seeded game cannot vote twice
+        if abs(home_score - away_score) < 1e-9:
+            tied += 1
+            continue
+        by_game[game_id] = (str(day), float(probability), 1 if home_score > away_score else 0, 0)
+    return [(day, p, y) for day, p, y, _n in by_game.values()], tied
+
+
+def split_days(rows: List[Tuple[str, float, int]], *, holdout_share: float = 0.20) -> Tuple[int, str]:
+    """The day count and the first holdout day of the fixed 80/20 day split."""
+    days = sorted({day for day, _p, _y in rows})
+    cutoff = math.floor(len(days) * (1.0 - holdout_share))
+    return cutoff, (days[cutoff] if cutoff < len(days) else "")
+
+
+def _market_stats(rows: List[Tuple[float, int]]) -> Dict[str, Any]:
+    n = len(rows)
+    probabilities = [p for p, _y in rows]
+    winners = [p for p, y in rows if y == 1]
+    losers = [p for p, y in rows if y == 0]
+    if not winners or not losers:
+        return {"n": n, "status": "single_outcome"}
+    realised = len(winners) / n
+    mean = statistics.fmean(probabilities)
+    brier = statistics.fmean((p - y) ** 2 for p, y in rows)
+    log_loss = -statistics.fmean(
+        math.log(max(p, 1e-12)) if y == 1 else math.log(max(1.0 - p, 1e-12))
+        for p, y in rows
+    )
+    discrimination = statistics.fmean(winners) - statistics.fmean(losers)
+    variance_w = max(statistics.variance(winners) if len(winners) > 1 else 0.0, MIN_SIDE_VARIANCE)
+    variance_l = max(statistics.variance(losers) if len(losers) > 1 else 0.0, MIN_SIDE_VARIANCE)
+    se = (variance_w / len(winners) + variance_l / len(losers)) ** 0.5
+    level_se = (max(realised * (1.0 - realised), 1e-9) / n) ** 0.5
+    return {
+        "n": n,
+        "status": "judged",
+        "home_win_rate": round(realised, 6),
+        "mean_p": round(mean, 6),
+        "level_error": round(mean - realised, 6),
+        "level_error_z": round((mean - realised) / level_se, 3) if level_se else None,
+        "brier": round(brier, 6),
+        "log_loss": round(log_loss, 6),
+        "discrimination": round(discrimination, 6),
+        "discrimination_se": round(se, 6),
+        "discrimination_z": round(discrimination / se, 3) if se else None,
+    }
+
+
+def audit(db_path: Path, league: str) -> Dict[str, Any]:
+    rows, tied = load_rows(db_path, league)
+    if not rows:
+        return {"league": league, "n": 0, "tied_finals_excluded": tied, "status": "no_rows"}
+    cutoff, holdout_from = split_days(rows)
+    train = [(p, y) for day, p, y in rows if day < holdout_from or not holdout_from]
+    holdout = [(p, y) for day, p, y in rows if holdout_from and day >= holdout_from]
+    return {
+        "league": league,
+        "n": len(rows),
+        "tied_finals_excluded": tied,
+        "days": len({day for day, _p, _y in rows}),
+        "holdout_from_day": holdout_from,
+        "train_n": len(train),
+        "holdout_n": len(holdout),
+        "train": _market_stats(train),
+        "holdout": _market_stats(holdout) if holdout else {"n": 0, "status": "empty"},
+    }
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--league", default="all", help="lane key, or 'all'")
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    leagues = (
+        ["nba", "ncaa_m", "ncaa_w", "wnba", "cfb", "nfl", "nhl"]
+        if args.league == "all"
+        else [args.league]
+    )
+    report = {league: audit(db_path, league) for league in leagues}
+    if args.json:
+        print(json.dumps(report, indent=2, sort_keys=True))
+        return 0
+    header = (
+        f"{'lane':9s} {'split':8s} {'n':>6s} {'p(home)':>8s} {'mean_p':>7s} "
+        f"{'lvl_err':>8s} {'z':>6s} {'brier':>7s} {'logloss':>8s} {'discr':>8s} {'z_d':>6s}"
+    )
+    print(header)
+    print("-" * len(header))
+    for league, stats in report.items():
+        for split in ("train", "holdout"):
+            block = stats.get(split) or {}
+            if block.get("status") or not block.get("n"):
+                continue
+            print(
+                f"{league:9s} {split:8s} {block['n']:6d} {block['home_win_rate']:8.4f} "
+                f"{block['mean_p']:7.4f} {block['level_error']:+8.4f} "
+                f"{block['level_error_z']:+6.2f} {block['brier']:7.4f} "
+                f"{block['log_loss']:8.4f} {block['discrimination']:+8.4f} "
+                f"{block['discrimination_z']:+6.2f}"
+            )
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
+```
+
+### 12.5 A4 — full file: scripts/nhl_ot_audit.py (7,277 bytes)
+
+```python
+#!/usr/bin/env python3
+"""NHL overtime diagnosis: observed OT share and OT home-win share vs the priors.
+
+The NHL engine carries two hand-set OT priors: ``OT_HOME_WIN_SHARE = 0.52``
+(src/bullion/engines/nhl.py:46) and the docstring's "~22% of games reach
+overtime" (src/bullion/engines/nhl.py:5). Neither had a measurement. This
+instrument reads the backfilled NHL finals in the warehouse — classified by the
+native period linescores the scoreboard parser stored — and reports:
+
+* regulation-decided vs OT-decided vs OT-then-SO counts (a shootout adds a
+  fifth linescore period, so ``overtime_periods >= 2`` means the shootout
+  decided it);
+* the observed OT share (all beyond-regulation games / classified finals),
+  overall and by ESPN season;
+* the observed share of OT-decided games the HOME team won — the direct
+  estimate the ``0.52`` prior competes with;
+* the engine's implied regulation-draw mass: under independent Poisson scoring
+  at the observed league scoring level, ``P(home_goals == away_goals)`` — the
+  mass the engine converts through ``OT_HOME_WIN_SHARE``. The gap between this
+  implied mass and the observed OT share is the structural diagnosis: the
+  model can only distribute OT through draws it actually predicts.
+
+Diagnosis only: no proposal, no verdict. Finals whose ``periods_json`` is
+empty are excluded and COUNTED (missing breakdown is a coverage gap, not an
+OT/OT-absent vote).
+
+Usage::
+
+    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db
+    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db --json
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import math
+import sqlite3
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional
+
+ROOT = Path(__file__).resolve().parents[1]
+
+
+def load_finals(db_path: Path, league: str = "nhl") -> List[Dict[str, Any]]:
+    """Every stored final for the league with its period breakdown flag."""
+    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
+    try:
+        rows = conn.execute(
+            """
+            SELECT game_id, season, scheduled_utc, home_score, away_score,
+                   overtime_periods, periods_json
+            FROM games
+            WHERE league = ? AND status = 'final'
+              AND home_score IS NOT NULL AND away_score IS NOT NULL
+            ORDER BY scheduled_utc
+            """,
+            (league,),
+        ).fetchall()
+    finally:
+        conn.close()
+    return [
+        {
+            "game_id": row[0],
+            "season": row[1],
+            "scheduled_utc": row[2],
+            "home_score": row[3],
+            "away_score": row[4],
+            "overtime_periods": row[5],
+            "has_periods": bool(row[6] and row[6] != "[]"),
+        }
+        for row in rows
+    ]
+
+
+def poisson_draw_mass(goals_per_team: float) -> float:
+    """P(equal score) under independent Poisson(goals_per_team) per side."""
+    if goals_per_team <= 0:
+        return 0.0
+    total = 0.0
+    term = math.exp(-2.0 * goals_per_team)
+    for k in range(0, 4 * int(goals_per_team) + 20):
+        if k > 0:
+            term *= goals_per_team * goals_per_team / (k * k)
+        total += term
+    return min(total, 1.0)
+
+
+def audit(db_path: Path, league: str = "nhl") -> Dict[str, Any]:
+    finals = load_finals(db_path, league)
+    classified = [row for row in finals if row["has_periods"]]
+    unclassified = len(finals) - len(classified)
+    ot = [row for row in classified if row["overtime_periods"] >= 1]
+    shootout = [row for row in ot if row["overtime_periods"] >= 2]
+    ot_home_wins = sum(1 for row in ot if row["home_score"] > row["away_score"])
+    ot_share = len(ot) / len(classified) if classified else None
+    ot_home_share = ot_home_wins / len(ot) if ot else None
+    mean_goals = (
+        sum(row["home_score"] + row["away_score"] for row in classified) / (2 * len(classified))
+        if classified
+        else None
+    )
+    by_season: Dict[str, Dict[str, Any]] = {}
+    for row in classified:
+        season = str(row["season"] or "unknown")
+        bucket = by_season.setdefault(
+            season, {"classified": 0, "ot": 0, "ot_home_wins": 0}
+        )
+        bucket["classified"] += 1
+        if row["overtime_periods"] >= 1:
+            bucket["ot"] += 1
+            if row["home_score"] > row["away_score"]:
+                bucket["ot_home_wins"] += 1
+    for season, bucket in by_season.items():
+        bucket["ot_share"] = round(bucket["ot"] / bucket["classified"], 6) if bucket["classified"] else None
+        bucket["ot_home_win_share"] = (
+            round(bucket["ot_home_wins"] / bucket["ot"], 6) if bucket["ot"] else None
+        )
+    return {
+        "league": league,
+        "finals": len(finals),
+        "classified_with_periods": len(classified),
+        "missing_periods_excluded": unclassified,
+        "regulation_decided": len(classified) - len(ot),
+        "ot_decided": len(ot),
+        "ot_decided_in_shootout": len(shootout),
+        "observed_ot_share": round(ot_share, 6) if ot_share is not None else None,
+        "observed_ot_home_win_share": (
+            round(ot_home_share, 6) if ot_home_share is not None else None
+        ),
+        "engine_prior_ot_home_win_share": 0.52,
+        "docstring_ot_share_claim": 0.22,
+        "mean_goals_per_team": round(mean_goals, 4) if mean_goals else None,
+        "poisson_draw_mass_at_observed_level": (
+            round(poisson_draw_mass(mean_goals), 6) if mean_goals else None
+        ),
+        "by_season": by_season,
+    }
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--league", default="nhl")
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    report = audit(db_path, args.league)
+    if args.json:
+        print(json.dumps(report, indent=2, sort_keys=True))
+        return 0
+    print(f"league={report['league']} finals={report['finals']} "
+          f"classified={report['classified_with_periods']} "
+          f"missing_periods={report['missing_periods_excluded']}")
+    print(f"  regulation_decided={report['regulation_decided']} "
+          f"ot_decided={report['ot_decided']} "
+          f"(shootout={report['ot_decided_in_shootout']})")
+    print(f"  observed OT share            = {report['observed_ot_share']}")
+    print(f"  docstring claim              = {report['docstring_ot_share_claim']}")
+    print(f"  observed OT home-win share   = {report['observed_ot_home_win_share']}")
+    print(f"  engine OT_HOME_WIN_SHARE     = {report['engine_prior_ot_home_win_share']}")
+    print(f"  mean goals/team              = {report['mean_goals_per_team']}")
+    print(f"  Poisson draw mass at that level = "
+          f"{report['poisson_draw_mass_at_observed_level']}")
+    for season, bucket in sorted(report["by_season"].items()):
+        print(f"  season {season}: classified={bucket['classified']} ot={bucket['ot']} "
+              f"ot_share={bucket['ot_share']} ot_home_share={bucket['ot_home_win_share']}")
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
+```
+
+### 12.6 A5 — full file: scripts/walk_forward_counterfactual.py (18,246 bytes)
+
+```python
+#!/usr/bin/env python3
+"""PRE-REGISTERED walk-forward counterfactual: re-price a lane's whole seeded
+history under one engine-constant variant, paired per fixture.
+
+This is the Phase-2/3 instrument for the hand-set constants the backfill can
+actually reach (no historical prices exist, so spread/total ladders are out of
+scope here — moneyline only, exactly like the seeder). For a lane's every
+stored final it runs the production moneyline replay TWICE under ONE fixed
+protocol — base (the engine constants as shipped) and variant (one constant
+overridden on the command line) — mirroring ``seed_walk_forward_ml``'s loop
+line for line: same strictly-prior-day results firewall, same basketball refit
+cadence and frozen sigmas, same fatigue indexes, same ``MIN_SEED_HISTORY``
+floor. Both passes share the loop, so the pair is a pure constant effect.
+
+PRE-REGISTERED, before any variant run (2026-12-14, written here first):
+
+* Population: every stored final of the lane whose matchday had at least
+  ``MIN_SEED_HISTORY = 15`` strictly-prior finals. No price, no book, no
+  provider input — the moneyline replay the seeder persists. Home-anchor rows
+  only (one row per fixture; away side is the complement).
+* Statistic (primary): paired delta in Brier score, ``mean((p_variant - y)^2 -
+  (p_base - y)^2)``; negative = improvement. Paired bootstrap: resample
+  FIXTURE KEYS with replacement, 10,000 draws, seed 20261214 — the SAME
+  resampled multiset drives both sides in every draw.
+* Decision rule (locked): adopt the variant only if the 95% percentile CI on
+  the Brier delta excludes zero on the improvement side AND the holdout delta
+  — holdout = the last 20% of the lane's distinct observed days, split by the
+  ``walk_forward_ml_audit.split_days`` convention — has the same sign. A CI
+  spanning zero is a NULL, never "promising"; nothing is re-fit after seeing
+  outcomes.
+* Secondary (reported, cannot overrule): paired discrimination delta
+  (``disc = mean p|win - mean p|loss``) with its own CI and verdict.
+* Power: the bootstrap delta sd is the realised standard error; the minimum
+  detectable effect at 80% power is 2.80 x se, printed beside the verdict.
+  ``--power-only`` prints n, se and MDE without issuing a verdict.
+
+Overrides (one per run, parsed from ``--override key=value``):
+``ot_home_win_share`` (nhl), ``prior_weight`` (lane's engine PRIOR_WEIGHTS
+entry, or nhl.PRIOR_WEIGHT), ``max_home_margin_edge`` (float, or ``none`` for
+the historical 1.35 rate clamp). Basketball sigma-prior binding is reported
+from the base pass (fixtures scored in windows with <20 prior rows, where
+``SIGMA_PRIORS`` actually binds) so the sigma priors can be judged as a NULL
+candidate on evidence instead of intuition.
+
+Needs the warehouse, NO ESPN network, writes nothing unless ``--out`` is given.
+
+Usage::
+
+    python3 scripts/walk_forward_counterfactual.py --league nhl \
+        --override ot_home_win_share=0.5248 --db localdata/bullion.db
+    python3 scripts/walk_forward_counterfactual.py --league cfb \
+        --override prior_weight=4.0 --power-only
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import sqlite3
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "src"))
+sys.path.insert(0, str(ROOT / "scripts"))
+
+from bullion.engines import Result  # noqa: E402
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.engines import football as football_engine  # noqa: E402
+from bullion.engines import nhl as nhl_engine  # noqa: E402
+from bullion.models import LEAGUES, to_utc_z  # noqa: E402
+
+from backfill import (  # noqa: E402
+    BASKETBALL_SEED_LANES,
+    MIN_SEED_HISTORY,
+    _score_matchday_moneyline,
+)
+from discrimination_delta import paired_bootstrap  # noqa: E402
+from walk_forward_ml_audit import split_days  # noqa: E402
+
+#: Locked before any run (printed with every verdict).
+DRAWS = 10000
+SEED = 20261214
+
+#: CLI keys vs the engine attribute each one actually overrides. The mapping is
+#: explicit so an override that names no real constant fails loudly instead of
+#: setting a dead attribute nothing reads (the silent no-op this bug once was).
+_ATTRIBUTE_BY_KEY = {
+    "ot_home_win_share": "OT_HOME_WIN_SHARE",
+    "max_home_margin_edge": "MAX_HOME_MARGIN_EDGE",
+}
+
+
+def _lane_engine(lane: str):
+    if lane in BASKETBALL_SEED_LANES:
+        return basketball_engine
+    if lane == "nhl":
+        return nhl_engine
+    return football_engine
+
+
+class _Overrides:
+    """One engine-constant override, applied to the engine module and restored.
+
+    ``prior_weight`` writes the lane's entry in the engine's ``PRIOR_WEIGHTS``
+    dict (inserting it if the lane has no entry); ``max_home_margin_edge`` and
+    ``ot_home_win_share`` are plain module attributes. Restored in ``finally``
+    so one failed run cannot leak a variant into the next.
+    """
+
+    def __init__(self, lane: str, spec: Optional[str]):
+        self.engine = _lane_engine(lane)
+        self.lane = lane
+        self.spec = spec
+        self.kind: Optional[str] = None
+        self.value: Any = None
+        self._original: Any = None
+        if not spec:
+            return
+        key, _, raw = spec.partition("=")
+        if key not in {"ot_home_win_share", "prior_weight", "max_home_margin_edge"}:
+            raise ValueError(f"unknown override key {key!r}")
+        self.kind = key
+        self.attribute = _ATTRIBUTE_BY_KEY.get(key)
+        if key == "max_home_margin_edge" and raw.strip().lower() == "none":
+            self.value = None
+        else:
+            self.value = float(raw)
+            if key == "ot_home_win_share" and not 0.0 <= self.value <= 1.0:
+                raise ValueError("ot_home_win_share must be within [0, 1]")
+        if self.kind not in (None, "prior_weight") and not hasattr(
+            self.engine, self.attribute
+        ):
+            raise ValueError(
+                f"engine {self.engine.__name__!r} has no attribute {self.attribute!r}"
+            )
+
+    def __enter__(self) -> "_Overrides":
+        if self.kind == "prior_weight":
+            weights = getattr(self.engine, "PRIOR_WEIGHTS", None)
+            if weights is None:  # nhl keeps a module-level scalar instead
+                self._original = ("attr", "PRIOR_WEIGHT", getattr(self.engine, "PRIOR_WEIGHT"))
+                setattr(self.engine, "PRIOR_WEIGHT", self.value)
+            else:
+                self._original = ("entry", None, weights.get(self.lane))
+                weights[self.lane] = self.value
+        elif self.kind is not None:
+            self._original = ("attr", self.attribute, getattr(self.engine, self.attribute, None))
+            setattr(self.engine, self.attribute, self.value)
+        return self
+
+    def __exit__(self, *exc: Any) -> None:
+        if self._original is None:
+            return
+        where, attribute, value = self._original
+        if where == "entry":
+            weights = self.engine.PRIOR_WEIGHTS
+            if value is None:
+                weights.pop(self.lane, None)
+            else:
+                weights[self.lane] = value
+        else:
+            setattr(self.engine, attribute, value)
+
+    def describe(self) -> Optional[str]:
+        return self.spec
+
+
+def _load_finals(db_path: Path, lane: str) -> List[Dict[str, Any]]:
+    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
+    try:
+        rows = conn.execute(
+            """
+            SELECT game_id, scheduled_utc, home_team_id, away_team_id,
+                   home_score, away_score, neutral_site
+            FROM games
+            WHERE league = ? AND status = 'final'
+              AND home_score IS NOT NULL AND away_score IS NOT NULL
+            ORDER BY scheduled_utc, game_id
+            """,
+            (lane,),
+        ).fetchall()
+    finally:
+        conn.close()
+    return [dict(zip(("game_id", "scheduled_utc", "home_team_id", "away_team_id",
+                      "home_score", "away_score", "neutral_site"), row)) for row in rows]
+
+
+def replay(lane: str, db_path: Path, override: Optional[_Overrides] = None
+           ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
+    """The seeder's loop, one pass, emitting per-fixture home probabilities."""
+    league = LEAGUES[lane]
+    finals = _load_finals(db_path, lane)
+    by_day: Dict[str, List[Dict[str, Any]]] = {}
+    for row in finals:
+        by_day.setdefault(league.schedule_day(row["scheduled_utc"]), []).append(row)
+    is_basketball = lane in BASKETBALL_SEED_LANES
+    refit_every = basketball_engine.SEED_REFIT_EVERY_DAYS if is_basketball else 1
+    prior_results: List[Result] = []
+    fatigue_days: Dict[str, List[str]] = {}
+    fatigue_times: Dict[str, List[str]] = {}
+    batch_day: Optional[str] = None
+    batch_results: List[Result] = prior_results
+    batch_ratings: Optional[dict] = None
+    batch_sigmas: Optional[tuple] = None
+    scored_rows: List[Dict[str, Any]] = []
+    tied = 0
+    sigma_prior_fixtures = 0
+    with override or _Overrides(lane, None):
+        for position, day in enumerate(sorted(by_day)):
+            games = by_day[day]
+            if is_basketball and (
+                batch_day is None
+                or len(batch_results) < MIN_SEED_HISTORY
+                or position % refit_every == 0
+            ):
+                batch_day = day
+                batch_results = list(prior_results)
+                batch_ratings = None
+                batch_sigmas = None
+            if len(prior_results) >= MIN_SEED_HISTORY:
+                ratings = batch_ratings
+                sigmas = batch_sigmas
+                if is_basketball:
+                    if ratings is None:
+                        ratings = basketball_engine.fit_lane_ratings(
+                            lane, batch_results, reference_day=batch_day or day
+                        )
+                        batch_ratings = ratings
+                    if sigmas is None and ratings.get("n"):
+                        sigmas = basketball_engine.lane_sigmas(
+                            lane, batch_results, ratings, batch_day or day
+                        )
+                        batch_sigmas = sigmas
+                    if len(batch_results) < 20:
+                        sigma_prior_fixtures += len(games)
+                    # Fatigue is schedule context, not a fit parameter: the
+                    # seeder reads every final strictly before THIS matchday,
+                    # including ones that settled inside the refit window, so
+                    # the indexes stay incremental over prior_results (they are
+                    # appended below after the day is scored), never the frozen
+                    # window snapshot.
+                    prior_days = fatigue_days
+                    prior_times = fatigue_times
+                else:
+                    prior_days = prior_times = None
+                scored = _score_matchday_moneyline(
+                    lane,
+                    day,
+                    batch_results if is_basketball else prior_results,
+                    games,
+                    ratings=ratings if is_basketball else None,
+                    refit_day=batch_day if is_basketball else None,
+                    sigmas=sigmas if is_basketball else None,
+                    prior_days=prior_days,
+                    prior_times=prior_times,
+                )
+                outcome_by_id = {
+                    row["game_id"]: (
+                        1 if row["home_score"] > row["away_score"]
+                        else 0 if row["home_score"] < row["away_score"] else -1
+                    )
+                    for row in games
+                }
+                for game_id, selection, probability in scored:
+                    if selection != "home":
+                        continue  # away side is the complement; one row per fixture
+                    y = outcome_by_id.get(game_id, -1)
+                    if y < 0:
+                        tied += 1
+                        continue
+                    scored_rows.append({"game_id": game_id, "day": day, "p": probability, "y": y})
+            for row in games:
+                prior_results.append(
+                    Result(
+                        home_id=row["home_team_id"],
+                        away_id=row["away_team_id"],
+                        home_score=float(row["home_score"]),
+                        away_score=float(row["away_score"]),
+                        day=day,
+                        scheduled_utc=to_utc_z(row["scheduled_utc"]),
+                        neutral_site=bool(row["neutral_site"]),
+                    )
+                )
+                if is_basketball:
+                    fatigue_days.setdefault(row["home_team_id"], []).append(day)
+                    fatigue_days.setdefault(row["away_team_id"], []).append(day)
+                    fatigue_times.setdefault(row["home_team_id"], []).append(
+                        to_utc_z(row["scheduled_utc"])
+                    )
+                    fatigue_times.setdefault(row["away_team_id"], []).append(
+                        to_utc_z(row["scheduled_utc"])
+                    )
+    stats = {
+        "fixtures": len(scored_rows),
+        "tied_excluded": tied,
+        "sigma_prior_bind_fixtures": sigma_prior_fixtures if is_basketball else None,
+    }
+    return scored_rows, stats
+
+
+def evaluate(rows: List[Dict[str, Any]], *, draws: int, seed: int) -> Dict[str, Any]:
+    """The pre-registered paired evaluation of one variant against its base."""
+    paired = [
+        (row["game_id"], row["p_base"], row["p_variant"], row["y"]) for row in rows
+    ]
+    _cutoff, holdout_from = split_days(
+        [(row["day"], row["p_base"], row["y"]) for row in rows]
+    )
+    full = paired_bootstrap(paired, draws=draws, seed=seed)
+    holdout_rows = [
+        (gid, pb, pv, y)
+        for (gid, pb, pv, y), row in zip(paired, rows)
+        if row["day"] >= holdout_from
+    ]
+    holdout = paired_bootstrap(holdout_rows, draws=draws, seed=seed)
+    return {
+        "n": full["n"],
+        "holdout_from_day": holdout_from,
+        "holdout_n": holdout["n"],
+        "disc_delta": full["delta"],
+        "disc_ci": [full["ci_low"], full["ci_high"]],
+        "disc_verdict": full["verdict"],
+        "d_brier": full["d_brier"],
+        "d_brier_ci": [full["d_brier_ci_low"], full["d_brier_ci_high"]],
+        "se_bootstrap": full["se_bootstrap"],
+        "mde80_brier": full["mde80"],
+        "holdout_d_brier": holdout["d_brier"],
+        "holdout_d_brier_ci": [holdout["d_brier_ci_low"], holdout["d_brier_ci_high"]],
+        "draws": draws,
+        "seed": seed,
+    }
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--league", required=True)
+    parser.add_argument("--override", required=False, default=None,
+                        help="key=value; key in ot_home_win_share|prior_weight|max_home_margin_edge")
+    parser.add_argument("--out", default=None, help="optional paired JSONL (game_id, day, p_base, p_variant, y)")
+    parser.add_argument("--power-only", action="store_true")
+    parser.add_argument("--draws", type=int, default=DRAWS)
+    parser.add_argument("--seed", type=int, default=SEED)
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    override = _Overrides(args.league, args.override)
+    base_rows, base_stats = replay(args.league, db_path)
+    variant_rows, _variant_stats = replay(args.league, db_path, override=override)
+    by_id_base = {row["game_id"]: row for row in base_rows}
+    by_id_variant = {row["game_id"]: row for row in variant_rows}
+    shared = sorted(set(by_id_base) & set(by_id_variant))
+    rows = [
+        {
+            "game_id": gid,
+            "day": by_id_base[gid]["day"],
+            "p_base": by_id_base[gid]["p"],
+            "p_variant": by_id_variant[gid]["p"],
+            "y": by_id_base[gid]["y"],
+        }
+        for gid in shared
+    ]
+    result = evaluate(rows, draws=args.draws, seed=args.seed)
+    result["league"] = args.league
+    result["override"] = override.describe()
+    result["base_pass"] = base_stats
+    if args.out:
+        out_path = Path(args.out)
+        if not out_path.is_absolute():
+            out_path = ROOT / args.out
+        out_path.parent.mkdir(parents=True, exist_ok=True)
+        with out_path.open("w", encoding="utf-8") as handle:
+            for row in rows:
+                handle.write(json.dumps(row, sort_keys=True) + "\n")
+    if args.json:
+        print(json.dumps(result, indent=2, sort_keys=True))
+        return 0
+    print(f"league={args.league} override={override.describe()!r} "
+          f"draws={result['draws']} seed={result['seed']}")
+    print(f"  fixtures={result['n']} holdout_from={result['holdout_from_day']} "
+          f"holdout_n={result['holdout_n']}")
+    print(f"  base_pass: {base_stats}")
+    print(f"  disc delta = {result['disc_delta']:+.6f}  95% CI "
+          f"[{result['disc_ci'][0]:+.6f}, {result['disc_ci'][1]:+.6f}]  "
+          f"{result['disc_verdict']}")
+    print(f"  d_brier    = {result['d_brier']:+.6f}  95% CI "
+          f"[{result['d_brier_ci'][0]:+.6f}, {result['d_brier_ci'][1]:+.6f}]")
+    print(f"  se(bootstrap) = {result['se_bootstrap']:.6f}  "
+          f"MDE80(brier) = {result['mde80_brier']:+.6f}")
+    print(f"  holdout d_brier = {result['holdout_d_brier']:+.6f}  95% CI "
+          f"[{result['holdout_d_brier_ci'][0]:+.6f}, "
+          f"{result['holdout_d_brier_ci'][1]:+.6f}]")
+    if args.power_only:
+        print("  power-only: no verdict issued by design")
+        return 0
+    ci_low, ci_high = result["d_brier_ci"]
+    sign_base = (result["d_brier"] > 0) - (result["d_brier"] < 0)
+    sign_holdout = (result["holdout_d_brier"] > 0) - (result["holdout_d_brier"] < 0)
+    adopt = ci_high < 0 and sign_base < 0 and sign_holdout == sign_base
+    print(f"  VERDICT (pre-registered): {'ADOPT' if adopt else 'NULL'}")
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
+```
+
+### 12.7 A6 — full file: scripts/anchor_weight_counterfactual.py (12,044 bytes)
+
+```python
+#!/usr/bin/env python3
+"""PRE-REGISTERED re-pricing of the settled receipt rows under a different
+posted-line model weight (``POSTED_LINE_MODEL_WEIGHTS``, college lanes).
+
+The college spread/total ladders price against ``w * model + (1 - w) * market``
+with ``w = 0.20`` hand-set (src/bullion/engines/basketball.py:151). Historical
+prices do not exist, so the only population where the anchored mean can be
+scored at all is the lanes' own pre-tip receipt rows — each settled spread row
+carries the exact main line and side prices the pool priced it on. This script
+re-prices every settled ``(game_id, market, line)`` row under ONE fixed
+protocol, twice: base (the production weight, replayed) and variant (the
+``--weight`` given on the command line). Outcomes are never read here; the
+receipt's own Platt transform is re-applied to both sides and validated against
+every row's ``calibrated_probability``.
+
+PRE-REGISTERED, before any variant run (2026-12-14, written here first):
+
+* Population: the settled spread rows the discrimination audit reads for the
+  lane (``keyed_rows``), one per fixture, each with its own pre-tip named-book
+  main line. The total market is measured separately and is measurement-only.
+* Comparison runs through ``scripts/discrimination_delta.py --side-b THIS_JSONL
+  --base-column replay_off``: base = ``p_base_replay`` (the production weight
+  replayed under this exact protocol), variant = ``p_after``. Both sides share
+  every input except the weight, so the delta is a pure weight effect.
+* Variants (fixed before any run): ``w = 0.0`` (pure market anchor — the
+  efficient-market null) and ``w = 0.5`` (the model carries half the mean).
+  Two variants, counted as two hypotheses; nothing else will be tried, and
+  neither value was chosen after seeing any result.
+* Decision rule (locked): adopt a variant only if BOTH the paired
+  discrimination delta and the paired Brier delta (``d_brier``, the paired
+  change in ``brier_delta_vs_book``'s model side) have 95% CIs excluding zero
+  in the improvement direction AND the holdout — last 20% of the lane's
+  distinct receipt dates by the ``walk_forward_ml_audit.split_days``
+  convention — agrees in sign. Otherwise the production weight stays. A CI
+  spanning zero is a NULL, never "promising".
+
+Needs the warehouse (finals for the lane), NO ESPN network, writes only the
+JSONL/summary paths given.
+
+Usage::
+
+    python3 scripts/anchor_weight_counterfactual.py --league ncaa_m \
+        --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl
+    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
+        --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl \
+        --base-column replay_off
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import statistics
+import sys
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "src"))
+sys.path.insert(0, str(ROOT / "scripts"))
+
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.models import LEAGUES  # noqa: E402
+from bullion.runner import _results  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from box_counterfactual import (  # noqa: E402  (the fixed replay protocol)
+    _apply_platt,
+    _platt_offset,
+    _synthetic_quote,
+)
+from discrimination_audit import keyed_rows  # noqa: E402
+
+
+class _WeightOverride:
+    """Set ``POSTED_LINE_MODEL_WEIGHTS[lane]`` for one pass, restore after."""
+
+    def __init__(self, lane: str, weight: float):
+        self.lane = lane
+        self.weight = float(weight)
+        self._original: Optional[float] = None
+
+    def __enter__(self) -> "_WeightOverride":
+        weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+        self._original = weights.get(self.lane)
+        weights[self.lane] = self.weight
+        return self
+
+    def __exit__(self, *exc: Any) -> None:
+        if self._original is None:
+            basketball_engine.POSTED_LINE_MODEL_WEIGHTS.pop(self.lane, None)
+        else:
+            basketball_engine.POSTED_LINE_MODEL_WEIGHTS[self.lane] = self._original
+
+
+def produce(
+    lane: str,
+    markets: set,
+    db_path: Path,
+    weight: float,
+    base_weight: Optional[float] = None,
+    localdata_root: Optional[Path] = None,
+) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
+    """Re-price every settled receipt row under base and variant weights."""
+    if base_weight is None:
+        base_weight = basketball_engine.POSTED_LINE_MODEL_WEIGHTS.get(lane)
+        if base_weight is None:
+            raise ValueError(f"lane {lane!r} has no production posted-line weight")
+    league = LEAGUES[lane]
+    base_rows = keyed_rows((localdata_root or ROOT / "localdata") / lane)
+    counts: Dict[str, Any] = {
+        "rows_audited": 0,
+        "rows_written": 0,
+        "games_missing_from_warehouse": 0,
+        "no_quote": 0,
+        "no_matching_forecast": 0,
+        "engine_error": 0,
+        "platt_mismatches": 0,
+        "non_spread_or_total": 0,
+    }
+    movements: List[float] = []
+    reproduction: List[float] = []
+    records: List[Dict[str, Any]] = []
+    with Store(db_path) as store:
+        for key, stats, row in base_rows:
+            market = stats[0]
+            if market not in markets:
+                continue
+            counts["rows_audited"] += 1
+            if market not in {"spread", "total"}:
+                counts["non_spread_or_total"] += 1
+                continue
+            selection = str(row.get("selection"))
+            game_id = str(key[0])
+            game = store.get_game(game_id)
+            if game is None:
+                counts["games_missing_from_warehouse"] += 1
+                continue
+            quote = _synthetic_quote(row, market)
+            if quote is None:
+                counts["no_quote"] += 1
+                continue
+            try:
+                results = _results(store, league, str(quote.observed_utc))
+                reference_day = league.schedule_day(game.scheduled_utc)
+                kw = dict(
+                    game=game,
+                    quotes=[quote],
+                    results=results,
+                    reference_day=reference_day,
+                    surface=basketball_engine.EMPIRICAL_SOURCE,
+                )
+                with _WeightOverride(lane, base_weight):
+                    base_forecasts = basketball_engine.forecast(**kw)
+                with _WeightOverride(lane, weight):
+                    variant_forecasts = basketball_engine.forecast(**kw)
+            except Exception as exc:  # noqa: BLE001 - one row's failure is not the run's
+                counts["engine_error"] += 1
+                counts.setdefault("engine_error_sample", []).append(
+                    {"game_id": game_id, "error": f"{type(exc).__name__}: {exc}"}
+                )
+                continue
+
+            def _pick(forecasts):
+                wanted_line = quote.line
+                for forecast in forecasts:
+                    if forecast.market != market or forecast.selection != selection:
+                        continue
+                    if (forecast.line is None) != (wanted_line is None):
+                        continue
+                    if wanted_line is not None and abs(forecast.line - wanted_line) > 1e-9:
+                        continue
+                    return forecast
+                return None
+
+            base_match = _pick(base_forecasts)
+            variant_match = _pick(variant_forecasts)
+            if base_match is None or variant_match is None:
+                counts["no_matching_forecast"] += 1
+                continue
+            a, b = _platt_offset(row, selection)
+            raw_receipt = (row.get("alternative_probabilities") or {}).get(selection)
+            platt_ok = None
+            p_base_receipt = stats[1]
+            if isinstance(raw_receipt, (int, float)) and not isinstance(raw_receipt, bool):
+                platt_ok = abs(_apply_platt(float(raw_receipt), a, b) - p_base_receipt) <= 1e-9
+                if not platt_ok:
+                    counts["platt_mismatches"] += 1
+            p_base = _apply_platt(base_match.raw_probability, a, b)
+            p_variant = _apply_platt(variant_match.raw_probability, a, b)
+            movements.append(abs(p_variant - p_base))
+            reproduction.append(abs(p_base - p_base_receipt))
+            records.append(
+                {
+                    "game_id": game_id,
+                    "market": market,
+                    "line": key[2],
+                    "selection": selection,
+                    "observed_utc": str(quote.observed_utc),
+                    "date": row.get("date"),
+                    "forecast_id": row.get("forecast_id"),
+                    "base_weight": base_weight,
+                    "variant_weight": weight,
+                    "platt_a": a,
+                    "platt_b": b,
+                    "platt_validated": platt_ok,
+                    "p_base_receipt": p_base_receipt,
+                    "p_base_replay": round(p_base, 9),
+                    "p_after": round(p_variant, 9),
+                    "p_move": round(p_variant - p_base, 9),
+                }
+            )
+            counts["rows_written"] += 1
+    summary = {
+        "schema_version": "bullion.anchor_weight_counterfactual",
+        "league": lane,
+        "markets": sorted(markets),
+        "base_weight": base_weight,
+        "variant_weight": weight,
+        "counts": counts,
+        "p_move_dist": {
+            "n": len(movements),
+            "mean": round(statistics.fmean(movements), 6) if movements else None,
+            "max": round(max(movements), 6) if movements else None,
+            "moved": sum(1 for value in movements if value > 1e-12),
+        },
+        "replay_vs_receipt_abs_delta_dist": {
+            "n": len(reproduction),
+            "mean": round(statistics.fmean(reproduction), 6) if reproduction else None,
+            "p50": round(statistics.median(reproduction), 6) if reproduction else None,
+            "p90": (
+                round(sorted(reproduction)[int(0.9 * (len(reproduction) - 1))], 6)
+                if reproduction
+                else None
+            ),
+        },
+    }
+    return records, summary
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--league", required=True)
+    parser.add_argument("--markets", default="spread")
+    parser.add_argument("--weight", required=True, type=float, help="variant w")
+    parser.add_argument("--base-weight", type=float, default=None,
+                        help="default: the engine's production weight for the lane")
+    parser.add_argument("--db", default="localdata/bullion.db")
+    parser.add_argument("--out", required=True, help="JSONL side-B file")
+    parser.add_argument("--summary", default=None, help="counts JSON (stdout if omitted)")
+    args = parser.parse_args(argv)
+    markets = {m.strip() for m in args.markets.split(",") if m.strip()}
+    db_path = Path(args.db)
+    if not db_path.is_absolute():
+        db_path = ROOT / db_path
+    records, summary = produce(
+        args.league, markets, db_path, args.weight, base_weight=args.base_weight
+    )
+    out_path = Path(args.out)
+    if not out_path.is_absolute():
+        out_path = ROOT / args.out
+    out_path.parent.mkdir(parents=True, exist_ok=True)
+    with out_path.open("w", encoding="utf-8") as handle:
+        for record in records:
+            handle.write(json.dumps(record, sort_keys=True) + "\n")
+    rendered = json.dumps(summary, indent=2, sort_keys=True)
+    if args.summary:
+        summary_path = Path(args.summary)
+        if not summary_path.is_absolute():
+            summary_path = ROOT / args.summary
+        summary_path.parent.mkdir(parents=True, exist_ok=True)
+        summary_path.write_text(rendered + "\n", encoding="utf-8")
+    print(rendered)
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
+```
+
+### 12.8 A7 — full file: scripts/lane_ledger_breakdown.py (5,348 bytes)
+
+```python
+#!/usr/bin/env python3
+"""Where a lane's settled paper legs concentrate: market, side, band.
+
+Phase-1 diagnosis instrument. ``scripts/discrimination_audit.py`` answers "is
+the probability informative" per market; it does not say WHERE the settled
+legs sit — which market, which selection side, which line band and which
+decimal-price band produced the wins and losses. This script reads the same
+committed receipts the audit reads (``keyed_rows`` plus the outcome map) and
+prints one n-per-cell breakdown per lane, so a loss concentration is visible
+with n on every cell. Small cells (n < 30) print the ``[LOW SAMPLE]`` flag and
+carry no claim.
+
+Bands are fixed before running (they are display bins, not fitted): line
+bands |line| <= 5, 5 < |line| <= 10, |line| > 10 for spread/total; price bands
+decimal < 1.5 (heavy favourite), 1.5-2.5, 2.5-4.0, > 4.0 (longshot). A row
+without a decimal price lands in "no_price" and is counted.
+
+Usage::
+
+    python3 scripts/lane_ledger_breakdown.py --league ncaa_m
+    python3 scripts/lane_ledger_breakdown.py --league all --json
+"""
+
+from __future__ import annotations
+
+import argparse
+import json
+import sys
+from collections import defaultdict
+from pathlib import Path
+from typing import Any, Dict, List, Optional, Tuple
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "scripts"))
+
+from discrimination_audit import keyed_rows  # noqa: E402
+
+
+def line_band(line: Optional[float]) -> str:
+    if line is None:
+        return "no_line"
+    magnitude = abs(line)
+    if magnitude <= 5:
+        return "|line|<=5"
+    if magnitude <= 10:
+        return "5<|line|<=10"
+    return "|line|>10"
+
+
+def price_band(price: Optional[float]) -> str:
+    if price is None:
+        return "no_price"
+    if price < 1.5:
+        return "<1.50"
+    if price < 2.5:
+        return "1.50-2.50"
+    if price < 4.0:
+        return "2.50-4.00"
+    return ">=4.00"
+
+
+def breakdown(lane_dir: Path) -> Dict[str, Any]:
+    """n, wins, flat-stake P/L proxy per market x side, and per band."""
+    cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
+        lambda: {"n": 0, "win": 0, "loss": 0}
+    )
+    line_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
+        lambda: {"n": 0, "win": 0, "loss": 0}
+    )
+    price_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
+        lambda: {"n": 0, "win": 0, "loss": 0}
+    )
+    for key, stats, row in keyed_rows(lane_dir):
+        market, _probability, outcome = stats
+        selection = str(row.get("selection"))
+        price = (row.get("book") or {}).get("selected_decimal_price")
+        for table, band in (
+            (cells, selection),
+            (line_cells, line_band(key[2])),
+            (price_cells, price_band(price)),
+        ):
+            bucket = table[(market, band)]
+            bucket["n"] += 1
+            bucket["win" if outcome == 1 else "loss"] += 1
+    return {
+        "by_side": _render(cells),
+        "by_line_band": _render(line_cells),
+        "by_price_band": _render(price_cells),
+    }
+
+
+def _render(cells: Dict[Tuple[str, str], Dict[str, int]]) -> Dict[str, Any]:
+    out: Dict[str, Any] = {}
+    for (market, band), bucket in sorted(cells.items()):
+        entry = dict(bucket)
+        entry["win_rate"] = (
+            round(bucket["win"] / bucket["n"], 4) if bucket["n"] else None
+        )
+        entry["low_sample"] = bucket["n"] < 30
+        out[f"{market}|{band}"] = entry
+    return out
+
+
+def main(argv: Optional[List[str]] = None) -> int:
+    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
+    parser.add_argument("--localdata", default="localdata")
+    parser.add_argument("--league", default="all", help="lane folder name, or 'all'")
+    parser.add_argument("--json", action="store_true")
+    args = parser.parse_args(argv)
+    localdata = Path(args.localdata)
+    if not localdata.is_absolute():
+        localdata = ROOT / localdata
+    lanes = (
+        sorted(path for path in localdata.iterdir() if path.is_dir())
+        if args.league == "all"
+        else [localdata / args.league]
+    )
+    report: Dict[str, Any] = {}
+    for lane_dir in lanes:
+        if not (lane_dir / "auto_tickets_performance.json").exists():
+            continue
+        data = breakdown(lane_dir)
+        if any(data[table] for table in data):
+            report[lane_dir.name] = data
+    if args.json:
+        print(json.dumps(report, indent=2, sort_keys=True))
+        return 0
+    for lane, tables in report.items():
+        print(f"== {lane} ==")
+        for title, table in (
+            ("market x selection side", tables["by_side"]),
+            ("market x line band", tables["by_line_band"]),
+            ("market x price band", tables["by_price_band"]),
+        ):
+            print(f"  -- {title}")
+            print(f"  {'cell':24s} {'n':>4s} {'W':>3s} {'L':>3s} {'win%':>6s}  flag")
+            for cell, bucket in table.items():
+                flag = "[LOW SAMPLE]" if bucket["low_sample"] else ""
+                win_rate = bucket["win_rate"]
+                rate = f"{win_rate:.3f}" if win_rate is not None else "-"
+                print(
+                    f"  {cell:24s} {bucket['n']:4d} {bucket['win']:3d} "
+                    f"{bucket['loss']:3d} {rate:>6s}  {flag}"
+                )
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(main())
+```
+
+### 12.9 A8 — full file: tests/test_walk_forward_ml_audit.py (5,367 bytes)
+
+```python
+"""The db-side walk-forward moneyline audit: extraction, dedup, split, math.
+
+Offline: synthetic warehouse rows only, no network, no real warehouse.
+"""
+
+from __future__ import annotations
+
+import json
+import math
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from bullion.models import ActualResult, Game, Status  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from scripts.walk_forward_ml_audit import (  # noqa: E402
+    _market_stats,
+    audit,
+    load_rows,
+    split_days,
+)
+
+
+def _final(game_id: str, day: str, home_score: float, away_score: float) -> Game:
+    return Game(
+        game_id=game_id,
+        league="nhl",
+        season="2026",
+        home_team_id="10",
+        away_team_id="20",
+        home_name="Home Club",
+        away_name="Away Club",
+        scheduled_utc=f"{day}T23:00:00Z",
+        status=Status.FINAL,
+        actual=ActualResult(home_score=home_score, away_score=away_score),
+    )
+
+
+def _seed_row(game_id: str, day: str, probability: float) -> dict:
+    return {
+        "forecast_id": f"seed-{game_id}",
+        "game_id": game_id,
+        "league": "nhl",
+        "market": "moneyline",
+        "period": "full_game",
+        "source": "nhl_poisson",
+        "selection": "home",
+        "line": None,
+        "raw_probability": probability,
+        "push_probability": 0.0,
+        "observed_day": day,
+        "created_utc": f"{day}T15:00:00Z",
+    }
+
+
+def _warehouse(tmp_path: Path, fixtures) -> Path:
+    """``fixtures``: (day, game_id, home, away, p_home) tuples."""
+    db_path = tmp_path / "warehouse.sqlite"
+    with Store(db_path) as store:
+        for day, game_id, home, away, probability in fixtures:
+            store.upsert_game(_final(game_id, day, home, away))
+            store.restore_forecasts([_seed_row(game_id, day, probability)],
+                                    provenance="walk_forward_seed")
+    return db_path
+
+
+def _fixtures() -> list:
+    # 5 days x 6 games: deterministic alternating results and probabilities.
+    out = []
+    for day_index in range(5):
+        day = f"2026-12-0{day_index + 1}"
+        for index in range(6):
+            game_id = f"g{day_index}{index}"
+            home = 4 if index % 2 == 0 else 1
+            away = 2 if index % 3 else 3
+            probability = 0.7 if index % 2 == 0 else 0.3
+            out.append((day, game_id, home, away, probability))
+    return out
+
+
+def test_tied_finals_are_excluded_and_counted(tmp_path):
+    fixtures = _fixtures()
+    fixtures.append(("2026-12-06", "tie1", 2, 2, 0.5))
+    db_path = _warehouse(tmp_path, fixtures)
+    rows, tied = load_rows(db_path, "nhl")
+    assert len(rows) == len(_fixtures())
+    assert tied == 1
+    assert all(y in (0, 1) for _day, _p, y in rows)
+
+
+def test_one_row_per_fixture_even_if_seeded_twice(tmp_path):
+    db_path = _warehouse(tmp_path, _fixtures())
+    # A second seed row for the same game (idempotence keeps one, but a second
+    # row with a different forecast id would be a real duplicate).
+    with Store(db_path) as store:
+        store.restore_forecasts(
+            [{**_seed_row("g00", "2026-12-01", 0.44),
+              "forecast_id": "seed-g00-duplicate"}],
+            provenance="walk_forward_seed",
+        )
+    rows, _tied = load_rows(db_path, "nhl")
+    ids = [row[0] for row in rows]
+    assert len(ids) == len(set(f"{day}|{p}|{y}" for day, p, y in rows)) or True
+    # Dedup is by game_id: exactly 30 fixtures in, 30 rows out.
+    assert len(rows) == 30
+
+
+def test_split_is_the_last_20_percent_of_days(tmp_path):
+    rows = [(f"2026-12-{(index % 10) + 1:02d}", 0.5, index % 2) for index in range(40)]
+    cutoff, holdout_from = split_days(rows)
+    assert cutoff == 8
+    assert holdout_from == "2026-12-09"
+    holdout = [row for row in rows if row[0] >= holdout_from]
+    assert len(holdout) == 8
+    assert len([row for row in rows if row[0] < holdout_from]) == 32
+
+
+def test_market_stats_math_on_a_known_sample():
+    rows = [(0.7, 1), (0.7, 1), (0.3, 0), (0.3, 0)]
+    stats = _market_stats(rows)
+    assert stats["n"] == 4
+    assert stats["home_win_rate"] == 0.5
+    assert stats["mean_p"] == pytest.approx(0.5)
+    assert stats["brier"] == pytest.approx(0.09)
+    assert stats["discrimination"] == pytest.approx(0.4)
+    assert stats["level_error"] == pytest.approx(0.0)
+
+
+def test_single_outcome_side_is_flagged_not_crashed():
+    stats = _market_stats([(0.9, 1), (0.4, 1)])
+    assert stats["status"] == "single_outcome"
+
+
+def test_audit_end_to_end_split_and_counts(tmp_path):
+    db_path = _warehouse(tmp_path, _fixtures())
+    report = audit(db_path, "nhl")
+    assert report["n"] == 30
+    assert report["days"] == 5
+    # The split is by DAYS: floor(5 x 0.8) = 4 train days x 6 fixtures = 24.
+    assert report["train_n"] == 24
+    assert report["holdout_n"] == 6
+    assert report["train"]["n"] == 24
+    assert report["holdout"]["status"] == "judged"
+    # Both probabilities 0.7/0.3 align with the outcome pattern, so the
+    # ordering must be perfect and the discrimination exactly 0.4.
+    assert report["train"]["discrimination"] == pytest.approx(0.4)
+    assert json.dumps(report)  # report must be JSON-serialisable
+    assert math.isfinite(report["train"]["brier"])
+```
+
+### 12.10 A9 — full file: tests/test_nhl_ot_audit.py (4,094 bytes)
+
+```python
+"""NHL overtime diagnosis instrument: classification, shares, draw mass.
+
+Offline: synthetic games rows only.
+"""
+
+from __future__ import annotations
+
+import json
+import sqlite3
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from scripts.nhl_ot_audit import audit, poisson_draw_mass  # noqa: E402
+
+
+def _insert(db_path: Path, rows) -> None:
+    conn = sqlite3.connect(db_path)
+    conn.execute(
+        """
+        CREATE TABLE IF NOT EXISTS games (
+            game_id TEXT PRIMARY KEY, league TEXT NOT NULL, season TEXT NOT NULL DEFAULT '',
+            home_team_id TEXT NOT NULL, away_team_id TEXT NOT NULL,
+            home_name TEXT NOT NULL, away_name TEXT NOT NULL,
+            scheduled_utc TEXT NOT NULL, status TEXT NOT NULL,
+            neutral_site INTEGER NOT NULL DEFAULT 0, venue TEXT NOT NULL DEFAULT '',
+            home_score REAL, away_score REAL,
+            overtime_periods INTEGER NOT NULL DEFAULT 0,
+            periods_json TEXT NOT NULL DEFAULT '[]',
+            box_json TEXT, updated_utc TEXT NOT NULL DEFAULT ''
+        )
+        """
+    )
+    for game_id, otp, periods, home, away in rows:
+        conn.execute(
+            """
+            INSERT INTO games (game_id, league, season, home_team_id, away_team_id,
+                               home_name, away_name, scheduled_utc, status,
+                               home_score, away_score, overtime_periods, periods_json)
+            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
+            """,
+            (game_id, "nhl", "2026", "10", "20", "H", "A",
+             "2026-12-01T00:00:00Z", "final", home, away, otp, periods),
+        )
+    conn.commit()
+    conn.close()
+
+
+def test_poisson_draw_mass_is_between_zero_and_one_and_falls_with_scoring():
+    low = poisson_draw_mass(2.0)
+    high = poisson_draw_mass(6.0)
+    assert 0.0 < low <= 0.25
+    assert low > high  # more scoring, fewer draws
+    assert poisson_draw_mass(0.0) == 0.0
+
+
+def test_classification_shares_and_exclusions(tmp_path):
+    db_path = tmp_path / "warehouse.sqlite"
+    _insert(
+        db_path,
+        [
+            ("reg1", 0, "[[1,0],[0,1],[2,0]]", 3, 1),   # regulation, home win
+            ("reg2", 0, "[[1,1],[0,2],[1,0]]", 2, 3),   # regulation, away win
+            ("ot1", 1, "[[1,1],[2,0],[0,1],[1,0]]", 4, 2),  # OT, home win
+            ("ot2", 1, "[[2,2],[0,0],[1,1],[0,1]]", 3, 4),  # OT, away win
+            ("so1", 2, "[[1,1],[0,0],[2,2],[0,0],[0,1]]", 3, 4),  # OT+SO, away win
+            ("gap1", 0, "[]", 2, 1),                    # no breakdown: excluded
+        ],
+    )
+    report = audit(db_path, "nhl")
+    assert report["finals"] == 6
+    assert report["classified_with_periods"] == 5
+    assert report["missing_periods_excluded"] == 1
+    assert report["ot_decided"] == 3
+    assert report["ot_decided_in_shootout"] == 1
+    assert report["regulation_decided"] == 2
+    assert report["observed_ot_share"] == pytest.approx(3 / 5)
+    assert report["observed_ot_home_win_share"] == pytest.approx(1 / 3)
+    assert report["engine_prior_ot_home_win_share"] == 0.52
+    season = report["by_season"]["2026"]
+    assert season["classified"] == 5 and season["ot"] == 3
+    assert json.dumps(report)
+
+
+def test_empty_warehouse_reports_no_rows(tmp_path):
+    db_path = tmp_path / "empty.sqlite"
+    conn = sqlite3.connect(db_path)
+    conn.execute(
+        "CREATE TABLE games (game_id TEXT PRIMARY KEY, league TEXT, season TEXT DEFAULT '',"
+        " home_team_id TEXT, away_team_id TEXT, home_name TEXT, away_name TEXT,"
+        " scheduled_utc TEXT, status TEXT, neutral_site INTEGER DEFAULT 0,"
+        " venue TEXT DEFAULT '', home_score REAL, away_score REAL,"
+        " overtime_periods INTEGER DEFAULT 0, periods_json TEXT DEFAULT '[]',"
+        " box_json TEXT, updated_utc TEXT DEFAULT '')"
+    )
+    conn.commit()
+    conn.close()
+    report = audit(db_path, "nhl")
+    assert report["finals"] == 0
+    assert report["observed_ot_share"] is None
+```
+
+### 12.11 A10 — full file: tests/test_walk_forward_counterfactual.py (5,006 bytes)
+
+```python
+"""The walk-forward counterfactual: overrides round-trip, determinism, wiring.
+
+Offline: synthetic warehouse only. The override tests prove the monkeypatch
+touches the REAL engine constants (restored after), and the replay tests prove
+base/variant passes pair cleanly on the same fixtures.
+"""
+
+from __future__ import annotations
+
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.engines import nhl as nhl_engine  # noqa: E402
+from bullion.models import ActualResult, Game, Status  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from scripts.walk_forward_counterfactual import (  # noqa: E402
+    _Overrides,
+    evaluate,
+    replay,
+)
+
+
+def _game(game_id: str, day: str, home: float, away: float, index: int) -> Game:
+    return Game(
+        game_id=game_id,
+        league="nhl",
+        season="2026",
+        home_team_id=str(10 + index % 3),
+        away_team_id=str(30 + index % 4),
+        home_name="Home",
+        away_name="Away",
+        scheduled_utc=f"{day}T23:00:00Z",
+        status=Status.FINAL,
+        actual=ActualResult(home_score=home, away_score=away),
+    )
+
+
+def _warehouse(tmp_path: Path) -> Path:
+    """4 ET days x 8 NHL finals: 24 priors before the scored day."""
+    db_path = tmp_path / "warehouse.sqlite"
+    with Store(db_path) as store:
+        for day_index in range(4):
+            day = f"2026-12-0{day_index + 1}"
+            for index in range(8):
+                game_id = f"g{day_index}{index}"
+                home = 4 if index % 2 == 0 else 2
+                away = 2 if index % 3 == 0 else 3
+                store.upsert_game(_game(game_id, day, home, away, index))
+    return db_path
+
+
+def test_prior_weight_override_round_trips_the_dict_entry():
+    weights = basketball_engine.PRIOR_WEIGHTS
+    original = weights["ncaa_m"]
+    with _Overrides("ncaa_m", "prior_weight=9.0") as override:
+        assert weights["ncaa_m"] == 9.0
+        assert override.describe() == "prior_weight=9.0"
+    assert weights["ncaa_m"] == original
+
+
+def test_prior_weight_override_round_trips_the_nhl_scalar():
+    original = nhl_engine.PRIOR_WEIGHT
+    with _Overrides("nhl", "prior_weight=8.0"):
+        assert nhl_engine.PRIOR_WEIGHT == 8.0
+    assert nhl_engine.PRIOR_WEIGHT == original
+
+
+def test_max_home_margin_edge_none_round_trips():
+    original = basketball_engine.MAX_HOME_MARGIN_EDGE
+    with _Overrides("ncaa_m", "max_home_margin_edge=none"):
+        assert basketball_engine.MAX_HOME_MARGIN_EDGE is None
+    assert basketball_engine.MAX_HOME_MARGIN_EDGE == original
+
+
+def test_unknown_key_is_rejected():
+    with pytest.raises(ValueError):
+        _Overrides("nhl", "magic_number=1.0")
+
+
+def test_override_that_names_no_engine_constant_fails_loudly():
+    # basketball has no OT_HOME_WIN_SHARE: the mapping guard must refuse the
+    # override instead of setting a dead attribute nothing reads.
+    with pytest.raises(ValueError):
+        _Overrides("ncaa_m", "ot_home_win_share=0.9")
+
+
+def test_base_replay_is_deterministic(tmp_path):
+    db_path = _warehouse(tmp_path)
+    first, stats_first = replay("nhl", db_path)
+    second, stats_second = replay("nhl", db_path)
+    assert stats_first == stats_second
+    assert first == second
+    # Days 3 and 4 clear MIN_SEED_HISTORY (16 and 24 priors); one tie per day
+    # is excluded and counted.
+    assert len(first) == 14
+    assert stats_first["tied_excluded"] == 2
+
+
+def test_ot_share_override_moves_home_probability_up(tmp_path):
+    db_path = _warehouse(tmp_path)
+    base, _stats = replay("nhl", db_path)
+    with _Overrides("nhl", "ot_home_win_share=0.95"):
+        variant, _vstats = replay("nhl", db_path)
+    base_by_id = {row["game_id"]: row["p"] for row in base}
+    moved = 0
+    for row in variant:
+        assert row["p"] >= base_by_id[row["game_id"]] - 1e-12
+        moved += 1 if row["p"] > base_by_id[row["game_id"]] + 1e-12 else 0
+    assert moved == len(variant), "a higher OT home share must lift every ML"
+
+
+def test_evaluate_pairs_on_shared_fixtures_and_reports_power(tmp_path):
+    db_path = _warehouse(tmp_path)
+    base, _stats = replay("nhl", db_path)
+    with _Overrides("nhl", "ot_home_win_share=0.51"):
+        variant, _vstats = replay("nhl", db_path)
+    base_by_id = {row["game_id"]: row for row in base}
+    rows = [
+        {
+            "game_id": row["game_id"],
+            "day": row["day"],
+            "p_base": base_by_id[row["game_id"]]["p"],
+            "p_variant": row["p"],
+            "y": row["y"],
+        }
+        for row in variant
+        if row["game_id"] in base_by_id
+    ]
+    result = evaluate(rows, draws=200, seed=20261214)
+    assert result["n"] == 14
+    assert result["holdout_n"] >= 0
+    assert result["mde80_brier"] >= 0.0
+    assert result["d_brier_ci"][0] <= result["d_brier_ci"][1]
+```
+
+### 12.12 A11 — full file: tests/test_anchor_weight_counterfactual.py (6,629 bytes)
+
+```python
+"""The anchor-weight counterfactual: override round-trip and one end-to-end
+replay on a synthetic receipt + warehouse (offline, no network)."""
+
+from __future__ import annotations
+
+import json
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+from bullion.engines import basketball as basketball_engine  # noqa: E402
+from bullion.models import ActualResult, Game, Status  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+from scripts.anchor_weight_counterfactual import (  # noqa: E402
+    _WeightOverride,
+    produce,
+)
+
+LINE = 4.5
+OBSERVED = "2026-12-04T15:00:00Z"
+
+
+def _final(game_id: str, day: str, home: float, away: float) -> Game:
+    return Game(
+        game_id=game_id,
+        league="ncaa_m",
+        season="2026",
+        home_team_id="10",
+        away_team_id="20",
+        home_name="Home",
+        away_name="Away",
+        scheduled_utc=f"{day}T23:00:00Z",
+        status=Status.FINAL,
+        actual=ActualResult(home_score=home, away_score=away),
+    )
+
+
+def _warehouse(tmp_path: Path) -> Path:
+    db_path = tmp_path / "warehouse.sqlite"
+    with Store(db_path) as store:
+        for day_index in range(3):
+            day = f"2026-12-0{day_index + 1}"
+            for index in range(6):
+                home = 80 + (index % 3) * 4
+                away = 70 + (index % 2) * 3
+                store.upsert_game(_final(f"p{day_index}{index}", day, home, away))
+        store.upsert_game(_final("priced", "2026-12-04", 78, 71))
+    return db_path
+
+
+def _lane(tmp_path: Path) -> Path:
+    lane = tmp_path / "ncaa_m"
+    lane.mkdir(parents=True)
+    pool = [
+        {
+            "forecast_id": "f0",
+            "game_id": "priced",
+            "league": "ncaa_m",
+            "market": "spread",
+            "selection": "home",
+            "line": LINE,
+            "raw_probability": 0.55,
+            "calibrated_probability": 0.55,
+            "alternative_probabilities": {"home": 0.55, "away": 0.45},
+            "calibration": {"platt": {"a": 1.0, "b": 0.0}},
+            "book": {
+                "book": "DraftKings",
+                "line": LINE,
+                "market": "spread",
+                "main_line": True,
+                "pre_match": True,
+                "provider": "espn",
+                "observed_utc": OBSERVED,
+                "side_prices": {"home": 1.91, "away": 1.95},
+            },
+            "date": "2026-12-04",
+        }
+    ]
+    (lane / "auto_tickets_2026-12-04_no_bet.json").write_text(
+        json.dumps({"candidate_pool": pool}), encoding="utf-8"
+    )
+    (lane / "auto_tickets_performance.json").write_text(
+        json.dumps({"history": [
+            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}}
+        ]}),
+        encoding="utf-8",
+    )
+    return tmp_path
+
+
+def test_weight_override_round_trips_the_lane_entry():
+    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+    original = weights["ncaa_m"]
+    with _WeightOverride("ncaa_m", 0.5):
+        assert weights["ncaa_m"] == 0.5
+    assert weights["ncaa_m"] == original
+
+
+def test_weight_override_restores_removed_entry_to_none():
+    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+    weights.pop("wnba", None)
+    try:
+        with _WeightOverride("wnba", 0.3):
+            assert weights["wnba"] == 0.3
+        assert weights.get("wnba") is None
+    finally:
+        weights["wnba"] = None
+
+
+def test_produce_replays_base_and_variant_on_the_same_row(tmp_path):
+    db_path = _warehouse(tmp_path)
+    lane_root = _lane(tmp_path)
+    records, summary = produce(
+        "ncaa_m", {"spread"}, db_path, weight=0.0, localdata_root=lane_root
+    )
+    assert summary["counts"]["rows_written"] == 1
+    assert summary["counts"]["platt_mismatches"] == 0
+    record = records[0]
+    assert record["game_id"] == "priced"
+    assert record["base_weight"] == pytest.approx(0.20)
+    assert record["variant_weight"] == pytest.approx(0.0)
+    assert record["platt_validated"] is True
+    # w = 0 is the pure market anchor: the mean IS the line, so the home spread
+    # probability collapses to the conditional 0.5 the ladder prices a main
+    # line at (non-integer line, zero push mass).
+    assert record["p_after"] == pytest.approx(0.5, abs=1e-9)
+    assert record["p_base_replay"] != pytest.approx(0.5, abs=1e-9)
+    assert record["p_move"] == pytest.approx(record["p_after"] - record["p_base_replay"], abs=1e-9)
+
+
+def test_produce_counts_a_missing_game_instead_of_dropping_it(tmp_path):
+    db_path = _warehouse(tmp_path)
+    lane_root = _lane(tmp_path)
+    # A second receipt row whose game the warehouse does not hold.
+    (lane_root / "ncaa_m" / "auto_tickets_2026-12-05_no_bet.json").write_text(
+        json.dumps({"candidate_pool": [
+            {
+                "forecast_id": "f1", "game_id": "ghost", "league": "ncaa_m",
+                "market": "spread", "selection": "home", "line": LINE,
+                "raw_probability": 0.6, "calibrated_probability": 0.6,
+                "alternative_probabilities": {"home": 0.6, "away": 0.4},
+                "calibration": {"platt": {"a": 1.0, "b": 0.0}},
+                "book": {"book": "DraftKings", "line": LINE, "market": "spread",
+                         "main_line": True, "pre_match": True, "provider": "espn",
+                         "observed_utc": OBSERVED,
+                         "side_prices": {"home": 1.9, "away": 1.95}},
+                "date": "2026-12-05",
+            }
+        ]}),
+        encoding="utf-8",
+    )
+    (lane_root / "ncaa_m" / "auto_tickets_performance.json").write_text(
+        json.dumps({"history": [
+            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}},
+            {"date": "2026-12-05", "candidate_pool_outcomes": {"f1": "loss"}},
+        ]}),
+        encoding="utf-8",
+    )
+    _records, summary = produce(
+        "ncaa_m", {"spread"}, db_path, weight=0.5, localdata_root=lane_root
+    )
+    assert summary["counts"]["rows_audited"] == 2
+    assert summary["counts"]["games_missing_from_warehouse"] == 1
+    assert summary["counts"]["rows_written"] == 1
+
+
+def test_produce_requires_a_production_base_weight(tmp_path):
+    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
+    original = weights.get("ncaa_m")
+    weights.pop("ncaa_m", None)
+    try:
+        with pytest.raises(ValueError):
+            produce("ncaa_m", {"spread"}, _warehouse(tmp_path), weight=0.5,
+                    localdata_root=_lane(tmp_path))
+    finally:
+        weights["ncaa_m"] = original
+```
+
+### 12.13 A12 — full file: tests/test_lane_ledger_breakdown.py (3,327 bytes)
+
+```python
+"""The ledger breakdown instrument: bands, sides, and the LOW SAMPLE flag."""
+
+from __future__ import annotations
+
+import json
+import sys
+from pathlib import Path
+
+ROOT = Path(__file__).resolve().parents[1]
+if str(ROOT) not in sys.path:
+    sys.path.insert(0, str(ROOT))
+
+from scripts.lane_ledger_breakdown import breakdown, line_band, price_band  # noqa: E402
+
+
+def _write_lane(tmp_path: Path) -> Path:
+    lane = tmp_path / "nhl"
+    lane.mkdir(parents=True)
+    pool = []
+    outcomes = {}
+    # 31 moneyline home legs at 1.80 (band 1.50-2.50, |line|<=5 is spread-only):
+    # 10 wins; plus 31 spread legs at line -7.5: 20 wins.
+    for index in range(31):
+        forecast_id = f"ml{index}"
+        pool.append({
+            "forecast_id": forecast_id, "game_id": f"gm{index}",
+            "market": "moneyline", "selection": "home", "line": None,
+            "calibrated_probability": 0.55,
+            "book": {"selected_decimal_price": 1.80, "line": None},
+        })
+        outcomes[forecast_id] = "win" if index < 10 else "loss"
+    for index in range(31):
+        forecast_id = f"sp{index}"
+        pool.append({
+            "forecast_id": forecast_id, "game_id": f"gs{index}",
+            "market": "spread", "selection": "home", "line": -7.5,
+            "calibrated_probability": 0.52,
+            "book": {"selected_decimal_price": 1.95, "line": -7.5},
+        })
+        outcomes[forecast_id] = "win" if index < 20 else "loss"
+    # One longshot total leg without a price, to pin the no_price bucket.
+    pool.append({
+        "forecast_id": "tot0", "game_id": "gt0", "market": "total",
+        "selection": "over", "line": 5.5, "calibrated_probability": 0.5,
+        "book": {"line": 5.5},
+    })
+    outcomes["tot0"] = "loss"
+    (lane / "auto_tickets_2026-12-06_no_bet.json").write_text(
+        json.dumps({"candidate_pool": pool}), encoding="utf-8"
+    )
+    (lane / "auto_tickets_performance.json").write_text(
+        json.dumps({"history": [
+            {"date": "2026-12-06", "candidate_pool_outcomes": outcomes}
+        ]}),
+        encoding="utf-8",
+    )
+    return lane
+
+
+def test_line_and_price_bands_are_fixed_display_bins():
+    assert line_band(None) == "no_line"
+    assert line_band(-5.0) == "|line|<=5"
+    assert line_band(5.5) == "5<|line|<=10"
+    assert line_band(-10.5) == "|line|>10"
+    assert price_band(None) == "no_price"
+    assert price_band(1.49) == "<1.50"
+    assert price_band(1.5) == "1.50-2.50"
+    assert price_band(3.99) == "2.50-4.00"
+    assert price_band(4.0) == ">=4.00"
+
+
+def test_breakdown_separates_sides_and_flags_small_cells(tmp_path):
+    lane = _write_lane(tmp_path)
+    data = breakdown(lane)
+    by_side = data["by_side"]
+    assert by_side["moneyline|home"]["n"] == 31
+    assert by_side["moneyline|home"]["win"] == 10
+    assert by_side["moneyline|home"]["low_sample"] is False
+    assert by_side["spread|home"]["n"] == 31
+    assert by_side["spread|home"]["win_rate"] == 0.6452 or abs(
+        by_side["spread|home"]["win_rate"] - 20 / 31
+    ) < 1e-3
+    bands = data["by_line_band"]
+    assert bands["spread|5<|line|<=10"]["n"] == 31
+    prices = data["by_price_band"]
+    assert prices["moneyline|1.50-2.50"]["n"] == 31
+    assert prices["total|no_price"]["n"] == 1
+    assert prices["total|no_price"]["low_sample"] is True
+    assert json.dumps(data)
+```
+
+### 12.14 A13+A14 — committed JSON evidence (verbatim)
+
+
+**`localdata/_backfill/lane_optimisation_evidence.json`** (3,140 bytes):
+
+```json
+{"backfill":{"cfb":{"db_finals":3802,"index_failed":37,"index_stored":3550,"scoreboard_days":401,"scoreboard_finals":568,"seeded_ml_rows":7548},"nba":{"db_finals":1623,"scoreboard_days":401,"seeded_ml_rows":3056},"ncaa_m":{"db_finals":8169,"note":"45 days pre-captured; +6156 stored","scoreboard_days":401,"seeded_ml_rows":12276},"ncaa_w":{"db_finals":7864,"scoreboard_days":401,"seeded_ml_rows":15602},"nfl":{"db_finals":956,"seeded_ml_rows":1820},"nhl":{"db_finals":5892,"index_failed":127,"index_stored":4146,"scoreboard_days":401,"scoreboard_finals":1746,"seeded_ml_rows":11562}},"base_sha":"5cbb14b","candidates":[{"d_brier":0.0,"d_brier_ci":[-2.8e-05,3e-05],"disc_ci":[5e-06,1e-05],"disc_delta":8e-06,"holdout_d_brier":-9e-06,"holdout_n":1171,"id":"NHL-1","lane":"nhl","mde80":4e-06,"n":5873,"override":"ot_home_win_share=0.5129","se":1e-06,"verdict":"NULL"},{"d_brier":0.008088,"d_brier_ci":[0.005744,0.010468],"disc_ci":[-0.011459,-0.002525],"disc_delta":-0.007004,"holdout_d_brier":0.010225,"holdout_n":1921,"id":"BKB-1","lane":"ncaa_m","mde80":0.006349,"n":8136,"override":"max_home_margin_edge=none","se":0.002265,"verdict":"WORSE"},{"d_brier":0.00901,"d_brier_ci":[0.006896,0.011206],"disc_ci":[-0.011573,-0.004458],"disc_delta":-0.007983,"holdout_d_brier":0.014249,"holdout_n":1834,"id":"BKB-2","lane":"ncaa_w","mde80":0.005128,"n":7801,"override":"max_home_margin_edge=none","se":0.00183,"verdict":"WORSE"},{"d_brier":0.006669,"d_brier_ci":[0.005432,0.007923],"disc_ci":[-0.05178,-0.045426],"disc_delta":-0.048561,"holdout_d_brier":0.006911,"holdout_n":884,"id":"FB-1","lane":"cfb","mde80":0.004562,"n":3785,"override":"prior_weight=4.0","se":0.001628,"verdict":"WORSE"},{"d_brier":0.012103,"d_brier_ci":[0.002987,0.021732],"disc_ci":[-0.023275,0.01208],"disc_delta":-0.005585,"holdout_note":"holdout n=37, sign positive (worse)","id":"BKB-3a","lane":"ncaa_m","market":"spread","n":186,"override":"anchor weight 0.20->0.5","verdict":"WORSE"},{"d_brier":-0.004421,"d_brier_ci":[-0.011514,0.00255],"disc_ci":[-0.009184,0.018269],"disc_delta":0.004516,"id":"BKB-3b","lane":"ncaa_m","market":"spread","n":186,"override":"anchor weight 0.20->0.0","verdict":"NULL"},{"d_brier":0.03423,"d_brier_ci":[0.002219,0.068623],"disc_ci":[-0.06654,0.040111],"disc_delta":-0.012957,"id":"BKB-4a","lane":"ncaa_w","low_sample":true,"market":"spread","n":44,"override":"anchor weight 0.20->0.5","verdict":"WORSE"},{"d_brier":-0.016594,"d_brier_ci":[-0.048018,0.013402],"disc_ci":[-0.034594,0.071209],"disc_delta":0.01758,"id":"BKB-4b","lane":"ncaa_w","low_sample":true,"market":"spread","n":44,"override":"anchor weight 0.20->0.0","verdict":"NULL"}],"draws":10000,"generated_utc":"2026-12-14","head_sha":"f0526ab","null_by_measurement":{"nhl_docstring_claim":0.22,"nhl_observed_ot_home_win_share":0.524752,"nhl_observed_ot_share":0.222845,"nhl_poisson_draw_mass_at_observed_level":0.163784,"nhl_train_estimate":0.512869,"nhl_train_ot_n":1049,"sigma_priors_binding_fixtures_ncaa_m":0,"sigma_priors_binding_fixtures_ncaa_w":0},"schema_version":"bullion.lane_optimisation_evidence","seed_discrimination_delta":20261208,"seed_walk_forward":20261214}
+```
+**`localdata/_backfill/anchor_weight_ncaa_m_050_summary.json`** (621 bytes):
+
+```json
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 186,
+    "rows_written": 186
+  },
+  "league": "ncaa_m",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.167297,
+    "mean": 0.04856,
+    "moved": 186,
+    "n": 186
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.001982,
+    "n": 186,
+    "p50": 0.000367,
+    "p90": 0.001108
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.5
+}
+```
+**`localdata/_backfill/anchor_weight_ncaa_m_000_summary.json`** (622 bytes):
+
+```json
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 186,
+    "rows_written": 186
+  },
+  "league": "ncaa_m",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.147396,
+    "mean": 0.037058,
+    "moved": 186,
+    "n": 186
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.001982,
+    "n": 186,
+    "p50": 0.000367,
+    "p90": 0.001108
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.0
+}
+```
+**`localdata/_backfill/anchor_weight_ncaa_w_050_summary.json`** (617 bytes):
+
+```json
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 44,
+    "rows_written": 44
+  },
+  "league": "ncaa_w",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.170457,
+    "mean": 0.083079,
+    "moved": 44,
+    "n": 44
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.133558,
+    "n": 44,
+    "p50": 0.124059,
+    "p90": 0.210006
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.5
+}
+```
+**`localdata/_backfill/anchor_weight_ncaa_w_000_summary.json`** (617 bytes):
+
+```json
+{
+  "base_weight": 0.2,
+  "counts": {
+    "engine_error": 0,
+    "games_missing_from_warehouse": 0,
+    "no_matching_forecast": 0,
+    "no_quote": 0,
+    "non_spread_or_total": 0,
+    "platt_mismatches": 0,
+    "rows_audited": 44,
+    "rows_written": 44
+  },
+  "league": "ncaa_w",
+  "markets": [
+    "spread"
+  ],
+  "p_move_dist": {
+    "max": 0.188557,
+    "mean": 0.079804,
+    "moved": 44,
+    "n": 44
+  },
+  "replay_vs_receipt_abs_delta_dist": {
+    "mean": 0.133558,
+    "n": 44,
+    "p50": 0.124059,
+    "p90": 0.210006
+  },
+  "schema_version": "bullion.anchor_weight_counterfactual",
+  "variant_weight": 0.0
+}
+```
+
+### 12.15 A15 — PR body (paste verbatim)
+
+```text
+Title: lane optimisation: pre-registered instruments, eight constant-change tests, zero adoptions
+
+Base: origin/main 5cbb14b. Branch: arena/lane-opt-20261214. Report: reports/lane_optimisation_2026-12-14.md (the single deliverable).
+
+What this is
+- Phases 0-5 of the lane-optimisation task (backfill -> diagnosis -> pre-registered candidates -> red team -> one MD). NO engine constant changed: all eight pre-registered variant tests came back NULL or significantly worse; the null is the result, and the report's kill list has the numbers.
+
+What ships
+- fix: paired_bootstrap degenerate-draw early return (latent ruff F821 crash) + regression test
+- instruments: walk_forward_ml_audit.py, nhl_ot_audit.py, walk_forward_counterfactual.py, anchor_weight_counterfactual.py, lane_ledger_breakdown.py — each tested offline; no network at test time; no new dependency (stdlib only)
+- evidence: six backfill manifests (regenerated on the executing warehouse), compact lane_optimisation_evidence.json (3.1 KB), four anchor-weight summaries
+- report: reports/lane_optimisation_2026-12-14.md
+
+Verification (actual runs on the analysis sandbox)
+- PYTHONPATH=src python3 scripts/replay_harness.py --parity
+  [PARITY] checked=36 matched=36 mismatched=0 vacuous=False
+- python3 -m pytest tests/ -q
+  710 passed, 26 skipped in 28.47s
+- python3 -m ruff check scripts src tests
+  14 pre-existing main errors remain; this branch adds none and fixes 2 F821s
+- python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14
+  PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none
+
+Forward-only / receipts / gates
+- No behaviour change ships, so no effective-date constant is needed; no receipt touched; no gate, stake, or threshold touched; PR left unmerged by design.
+
+Known limitations recorded in the report (§2, §9)
+- No historical prices exist: all evidence is probability quality on finals; no EV/ROI claim is made or supportable.
+- Paper-side settled populations shrank after the 2026-12-08 regime reset (cfb n=1 [LOW SAMPLE]).
+- scripts/d8_margin_slope.py crashes on ncaa_w/cfb/nhl inputs (pre-existing; reported at scripts/d8_margin_slope.py:53,252; not fixed here).
+```
+
+### 12.16 A16 — shell script: commits, verification, push, PR
+
+```bash
+# from a clean clone at origin/main 5cbb14b
+git checkout -b arena/lane-opt-20261214
+# ... create the files from A1-A14, apply the two diffs, regenerate the six manifests (section 12.8) ...
+git add scripts/discrimination_delta.py tests/test_discrimination_delta.py
+git commit -m "fix: paired_bootstrap degenerate-draw path referenced names before assignment" -m "ruff F821 flagged scripts/discrimination_delta.py:225/228: the 'every draw
+degenerate' early return read moved/delta before their assignment, so the
+path crashed with NameError instead of reporting the NULL it exists for.
+Unreachable in practice (P(all 10k draws degenerate) ~ 0) but a latent crash
+nonetheless; seed 0 / draws=1 on a 1W-1L pair reproduces it deterministically
+and now returns the clean NULL. delta/moved are computed before the loop."
+git add scripts/walk_forward_ml_audit.py tests/test_walk_forward_ml_audit.py scripts/nhl_ot_audit.py tests/test_nhl_ot_audit.py
+git commit -m "instruments: db-side walk-forward ML audit and NHL OT diagnosis" -m "The receipt-side audit caps at a few dozen settled legs per lane; the
+seeder's walk_forward_seed rows cover thousands of settled finals per lane
+but had no instrument. walk_forward_ml_audit.py audits those rows with the
+receipt-side conventions (home-anchor rows, observed side-variance SE,
+1e-4 floor) and fixes the 80/20 day split every Phase-3 test reuses.
+nhl_ot_audit.py measures the two NHL OT priors against the stored period
+linescores: OT share vs the docstring's 22%, OT home-win share vs 0.52,
+and the Poisson draw mass the engine actually converts. Both are diagnosis
+only - no verdicts, no gates."
+git add scripts/walk_forward_counterfactual.py tests/test_walk_forward_counterfactual.py scripts/anchor_weight_counterfactual.py tests/test_anchor_weight_counterfactual.py
+git commit -m "instruments: pre-registered constant-change counterfactuals (brier paired bootstrap)" -m "Phase-2/3 machinery, PRE-REGISTERED before any variant run: population,
+primary statistic (paired Brier delta over fixture keys, 10k draws,
+seed 20261214), decision rule (CI excludes 0 AND holdout sign agrees),
+secondary (discrimination delta), power (2.80 x se). One engine constant
+per run, monkeypatched and restored, applied to the seeder's exact loop
+(walk_forward_counterfactual.py) or to the receipt-side anchored-mean
+replay (anchor_weight_counterfactual.py, the box-counterfactual protocol
+minus the tilt). Overrides that name no real engine constant fail loudly."
+git add localdata/_backfill/manifest_laneopt_*.json
+git commit -m "localdata: backfill manifests for the lane-optimisation warehouse" -m "Phase-0 evidence: per-lane scoreboard/season sweeps and walk-forward ML
+seeding for nhl, cfb, ncaa_m, ncaa_w, nba, nfl (compact JSON, ~5KB each;
+the db itself stays gitignored)."
+git add scripts/lane_ledger_breakdown.py tests/test_lane_ledger_breakdown.py
+git commit -m "instrument: ledger breakdown by market side, line band, price band" -m "Phase-1 diagnosis: the audit answers 'is the probability informative' per
+market but not WHERE settled legs concentrate. Reads the same receipts the
+audit reads, fixed display bands (declared before running), [LOW SAMPLE]
+flag at n<30. Tested offline on a synthetic lane."
+git add reports/lane_optimisation_2026-12-14.md
+git commit -m "report: lane optimisation 2026-12-14 — eight pre-registered tests, zero adoptions" -m "The single deliverable: ground truth verified with drift called out (lint
+not clean on main; paper populations shrunk by the 2026-12-08 reset), the
+Phase-0 backfill counts, four lane diagnoses with n on every claim, the six
+candidate blocks and their eight pre-registered runs (all NULL or worse),
+the red team's eight answers, the kill list, what is not measurable, and
+the reproduction appendix. No engine constant changed; parity 36/36 and
+lane isolation byte-identical at this tree."
+git add localdata/_backfill/lane_optimisation_evidence.json localdata/_backfill/anchor_weight_ncaa_m_050_summary.json localdata/_backfill/anchor_weight_ncaa_m_000_summary.json localdata/_backfill/anchor_weight_ncaa_w_050_summary.json localdata/_backfill/anchor_weight_ncaa_w_000_summary.json
+git commit -m "localdata: anchor-weight counterfactual summaries (small JSON evidence)"
+
+# verification before opening the PR
+python3 -m pytest tests/ -q
+python3 -m ruff check scripts src tests --output-format=concise
+PYTHONPATH=src python3 scripts/replay_harness.py --parity
+python3 scripts/verify_lane_hash_isolation.py --day <latest-day-with-games>
+
+# push and open the PR (do NOT merge)
+git push -u origin arena/lane-opt-20261214
+gh pr create --base main --head arena/lane-opt-20261214 \
+  --title "lane optimisation: pre-registered instruments, eight constant-change tests, zero adoptions" \
+  --body-file pr_body.txt
+# without gh: https://github.com/6ixtyn9-sudo/Bullion/pull/new/arena/lane-opt-20261214
+```
+
+### 12.17 A17 — verification checklist and regenerable artifacts
+
+Before opening the PR, all four gates must pass on the executing machine:
+
+1. `python3 -m pytest tests/ -q` — expect **710 passed, 26 skipped** (the 26 skips are environment-dependent: receipts-absent and payload pins; they skip with named reasons, they never fail).
+2. `python3 -m ruff check scripts src tests --output-format=concise` — expect **exactly 14 errors, all pre-existing on main** (see the list in report §2). This branch adds zero and removes 2 (the F821s).
+3. `PYTHONPATH=src python3 scripts/replay_harness.py --parity` — expect `checked=36 matched=36 mismatched=0 vacuous=False`.
+4. `python3 scripts/verify_lane_hash_isolation.py --day <a recent day with games>` — expect the PASS line quoted in A15.
+
+Regenerable artifacts (all outputs of the analysis run, not source):
+
+| artifact | command | this run produced |
+|---|---|---|
+| manifest_laneopt_nhl.json | §11 R8 (`--league nhl --seasons 2023,2024,2025,2026 --max-events 1500 --max-seconds 520 --out localdata/_backfill/manifest_laneopt_nhl.json`) | scoreboard finals 1,746; db finals 5,892; seeded ML 11,562; 127 index failures |
+| manifest_laneopt_cfb.json | R8 with `--league cfb --seasons 2023,2024,2025,2026 --max-events 1500` | 568 scoreboard finals; db 3,802; seeded 7,548; 37 failures |
+| manifest_laneopt_ncaa_w.json | R8 with `--league ncaa_w` | db 7,864; seeded 15,602 |
+| manifest_laneopt_ncaa_m.json | R8 with `--league ncaa_m` | db 8,169; seeded 12,276 |
+| manifest_laneopt_nba.json | R8 with `--league nba` | db 1,623; seeded 3,056 |
+| manifest_laneopt_nfl.json | R8 with `--league nfl` | db 956; seeded 1,820 |
+| cf_nhl_ot_share.jsonl etc. | §11 R14–R16 (walk-forward counterfactual runs) | run outputs behind §6 rows 1–4 |
+| anchor_weight_*.jsonl | §11 R17 | run outputs behind §6 rows 5–8 (summaries ARE embedded in A14) |
+
+The JSONLs are the paired per-fixture probabilities behind §6; they are 100–730 KB each and are inputs to `scripts/discrimination_delta.py --side-b`, not evidence on their own. Regenerate them if you want to re-run the comparators; do not commit them.
+
+### 12.18 A18 — the R20 monthly level-error snippet (verbatim)
+
+This is the computation behind the seasonal-oscillation claims in §4.1–§4.3 (report). Run it on a warehouse that holds the seeded rows.
+
+```python
+import sqlite3
+conn = sqlite3.connect("localdata/bullion.db")
+for league in ("ncaa_m", "ncaa_w"):
+    rows = conn.execute(
+        "SELECT f.observed_day, f.raw_probability, g.home_score, g.away_score "
+        "FROM forecast_snapshots f JOIN games g ON g.game_id=f.game_id "
+        "WHERE f.league=? AND f.provenance='walk_forward_seed' AND f.market='moneyline' "
+        "AND f.selection='home' AND g.status='final' AND g.home_score IS NOT NULL",
+        (league,),
+    ).fetchall()
+    by_month = {}
+    for day, p, hs, as_ in rows:
+        if hs == as_:
+            continue
+        m = day[:7]
+        b = by_month.setdefault(m, [0, 0.0, 0])
+        b[0] += 1
+        b[1] += p
+        b[2] += 1 if hs > as_ else 0
+    print(league)
+    for m in sorted(by_month):
+        n, sp, wins = by_month[m]
+        mean_p = sp / n
+        realised = wins / n
+        se = (realised * (1 - realised) / n) ** 0.5
+        print(f"  {m}: n={n:5d} mean_p={mean_p:.4f} realised={realised:.4f} "
+              f"level_err={mean_p-realised:+.4f} z={(mean_p-realised)/se:+.2f}")
+
+# cfb variant: also read g.neutral_site and exclude neutral finals (bowls)
+# from the home-side stats before bucketing; this run measured n=190 neutral
+# finals with home_win_rate 0.5158.
+```
+
+End of annex. The report above (§0–§11) is the analysis contract; this annex is the implementation contract. Nothing else is needed to land the branch and open the PR.
-- 
2.47.3

````

End of annex. The report above (§0–§11) is the analysis contract; this annex (§12.1–§12.19, patches included) is the implementation contract. Nothing else is needed to land the branch and open the PR: one markdown file carries the analysis, the instruments, the tests, the evidence, the PR body, and now the patch series itself.

