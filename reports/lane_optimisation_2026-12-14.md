# Lane optimisation — nhl, ncaa_m, ncaa_w, cfb

Date: 2026-12-14 · Repo: `6ixtyn9-sudo/Bullion` · Base commit `5cbb14b` (origin/main) → head `f0526ab` (branch `arena/lane-opt-20261214`) · Paper only · Zero runtime dependencies, stdlib only.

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
| R20 | monthly level-error decomposition (inline python over `forecast_snapshots` × `games`, snippet reproduced verbatim in the delivery note that accompanies this report) | ~5 s |

file:line references cited: `src/bullion/engines/nhl.py:45,46,52` · `src/bullion/engines/football.py:46,47` · `src/bullion/engines/basketball.py:113,128,139,151,159` · `src/bullion/engines/__init__.py:23,94,406,442,507` · `scripts/discrimination_delta.py:154` (fixed early-return), `scripts/discrimination_audit.py:78` (keyed_rows), `scripts/backfill.py:642` (MIN_SEED_HISTORY), `scripts/d8_margin_slope.py:53,252` (pre-existing crashes).

New files on this branch (all tested offline): `scripts/walk_forward_ml_audit.py`, `scripts/nhl_ot_audit.py`, `scripts/walk_forward_counterfactual.py`, `scripts/anchor_weight_counterfactual.py`, `scripts/lane_ledger_breakdown.py`, their five test files, and the regression test inside `tests/test_discrimination_delta.py`. Big JSONL outputs (~2.3 MB total) are regenerable via R14–R17 and intentionally not committed; the committed evidence is the 3,139-byte `lane_optimisation_evidence.json` plus the six ~5 KB backfill manifests.
