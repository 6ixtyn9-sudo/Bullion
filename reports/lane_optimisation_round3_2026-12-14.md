# Lane optimisation round 3 — the landing round: export, re-verify, settle the seed question, ship the governance fix

> **Provenance note (2026-12-08).** Kept as the historical record of the round it describes. The
> one-off measurement scripts it cites (`walk_forward_ml_audit.py`, `walk_forward_counterfactual.py`,
> `anchor_weight_counterfactual.py`, `box_counterfactual.py`, `nhl_ot_audit.py`,
> `nhl_ot_support_audit.py`, `seasonal_home_counterfactual.py`, `lane_ledger_breakdown.py`,
> `d8_margin_slope.py`, `home_edge_acceptance.py`, `discrimination_audit.py`,
> `discrimination_delta.py`, `round2_repro_pack.py`, `mutation_check.py`, `price_arrival.py`) were
> retired after the 2026-12-08 warehouse read-out; the surviving instruments are
> `price_coverage.py`, `verify_source_generations.py` and `prior_strength_sweep.py`. Row-level
> numbers below are not reproducible without the retired files.

> **Stage-1 commitment.** This report was committed **before R2's first measurement command**.
> Everything in §3 (design), §6 (Stage-1 red team), §9 (pre-measured census facts) and §12 (export
> steps 1–4, already executed) is fixed; result sections are marked **PENDING MEASUREMENT** and are
> filled only by later commits on this branch, after the pre-registered runs have happened. The
> decision table in §3 is mechanical: whichever way it lands, the constant gets one value, one
> justification, one supply delta — no hedging.

## 0. TL;DR — the decision, and the merge recommendation

**PENDING MEASUREMENT** — filled by the final commit once R2's verdict, R3's governance fix and the
final battery are in. One sentence of this section will be the merge verdict ("safe to merge" or
"do not merge: <reason>"), identical to `pr_body.txt`'s final line.

## 1. What shipped: commit list, new base, tree hash, export paths

**PENDING MEASUREMENT** (commit list grows by the round-3 commits; export already exists — see §12).

Already fixed by R0:

* Branch `arena/lane-opt-20261214`, HEAD at stage-1 time `be14c6317ab7441c5126544f9d373252dad57106`,
  tree `39f2fbd458b4a8b26a8deb4a0d9c33866800ff02`, base `5cbb14b76076175bce50a6ac22355f7cd7b147b5`
  (`= live `origin/main` tip — see §2).
* Export directory `lane-opt-round3-export/` (delivered alongside this report): 14 mbox files
  (`0000-cover-letter.patch`, 13 patches), the six evidence JSONs, the round-1 report extract,
  `pr_body.txt`, `SHA256SUMS`.

## 2. R1 — rebase onto live `main`, then re-verify

**What the charter expected and what is true.** The charter says "`origin/main` has moved (daily
ticks)". Measured: `git fetch origin main` succeeds (public HTTPS, no credentials needed) and returns
**`5cbb14b76076175bce50a6ac22355f7cd7b147b5`** — the exact commit the branch is based on. The last
daily tick on GitHub is `5cbb14b` (`localdata: daily paper run 2026-12-14T06:16Z`); no tick has
landed after it. The **local** `main` ref was stale (`2b6a774`, an ancestor), so the rebase reduces
to a fast-forward of that ref and a no-op rebase:

```
git fetch origin main:main        # ff-only by construction: 2b6a774..5cbb14b, no rewrite
git merge-base --is-ancestor main HEAD   # exit 0 — branch base IS the live tip
```

* **New base commit:** `5cbb14b76076175bce50a6ac22355f7cd7b147b5` (unchanged — the branch was
  already on the live tip).
* **Conflicts resolved:** none. There is no rebase to conflict: `main` is an ancestor of the branch.
  Had a tick landed, the pre-registered rule stood: `localdata/` conflicts take **main's** side
  (receipts are main's truth), code conflicts by hand, receipts never rewritten.
* **Measured-number drift in round-2 §3/§4:** none — same base, same warehouse file (sha256
  `09d82b3e71ae418ce14eb356c90e1f638db4c0c629719a2b793a205d3b4d8488`, pinned in round-2 §1,
  re-verified unchanged today), so every §3/§4 row stands exactly as printed.

**Full battery on `be14c63` (all four commands, verbatim counts):**

| check | command | result |
|---|---|---|
| tests | `python3 -m pytest tests/ --tb=no` | **725 passed, 26 skipped** (requirement ≥ 725) |
| parity | `PYTHONPATH=src python3 scripts/replay_harness.py --parity` | `[PARITY] checked=36 matched=36 mismatched=0 vacuous=False` |
| isolation | `python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14` | `PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none` |
| ruff | `python3 -m ruff check scripts src tests --output-format=concise` | **14 errors** — all pre-existing (`scripts/price_arrival.py`, `scripts/bullion_autobet.py`, `scripts/daily.py`, `scripts/replay_harness.py`, `src/bullion/replay.py`, `src/bullion/runner.py`, `src/bullion/tick_clock.py`); none in branch-added files |

**The isolation day note (recorded, not hidden).** The charter writes `--day <newest receipt day>`;
taken literally that is `2026-12-13`, and that invocation FAILS with 20 movers. Audited: every mover
is an `auto_tickets_2026-12-13_no_bet.json` or `auto_tickets_performance.json` file whose only
diff is the freeze stamp of re-running a settled day (`captured_at`, `frozen_at`,
`decision_id` — verified on the nfl pair: identical decisions, different stamps). Zero
decision-bearing receipts move; the round-2-registered slate-day protocol (`--day 2026-12-14`,
pre-cutoff games still scheduled) is the one that measures lane isolation, and it passes with zero
movers. This is a protocol note for the next round: the isolation day must be a day with
pre-cutoff games, not merely the newest receipt day.

## 3. R2 — the seed-evidence test (pre-registered design, verbatim)

### 3.1 The contradiction

Round 2 removed seeded rows from calibration because a backfill had changed gate behaviour quietly.
But the seeder's own contract says the opposite of "contamination":

> "For every historical SAST matchday `D` the production engine is fitted on finals with SAST day
> strictly before `D` and scores that day's finals … No gate constant is read or modified here — the
> seeder only supplies observations; calibration and the ticket gates re-measure them every run and
> fail closed."
> — `scripts/backfill.py:805`

and `scripts/backfill.py:662`: *"guarantees `results` holds only finals with SAST day strictly
before `day` — that is the leak firewall."*

So the rows are legitimate out-of-sample forecasts — 55,118 of them (measured, round 2 §3) — and
excluding them cost the NFL lane 98% of its calibration evidence (n 919 → 17) and made the lane
**more** permissive (eligible legs 51→66, +29.4%), because `src/bullion/runner.py:994` sets
`allow_provisional=True` when `lane_is_cold` (`cal_games < 30`, `runner.py:976`). Round 2's fix is
therefore **supply-increasing on weaker evidence**. That may be right; it has not been tested. This
step tests it.

### 3.2 Population, split, arms, statistic, control (fixed before the first run)

* **Population.** Each backfilled lane's `provenance='walk_forward_seed'` rows, **restricted to rows
  whose `source` equals the current engine source version** (a `SOURCE` bump re-seeds history; stale
  rows are a different model and must be excluded, and the excluded count reported). Current source
  per lane is the tag `scripts/backfill.py:858-865` stamps today: `nhl_poisson` (nhl),
  `empirical_score` (nfl, cfb, nba, ncaa_m, ncaa_w).
* **Split.** Days ascending; first 80% of distinct SAST days = train, last 20% = holdout. Never
  split inside a day. This is round 1's `split_days` convention verbatim
  (`scripts/walk_forward_ml_audit.py:82-86`: `cutoff = math.floor(len(days) * 0.80)`), imported, not
  re-derived. `holdout_share=0.20`.
* **Arms.** Fit the calibration map on **train only** (production `fit_platt` hyperparameters:
  `prior_strength=10.0, iterations=400, learning_rate=0.08`, per-fixture weight `1/rows_for_game` —
  the exact call `CalibrationBook.report` makes): (a) seeded train rows; (b) a same-size random
  sample of live rows of the same segment if the lane has any (report `n`; most will be
  `[LOW SAMPLE]` and are descriptive only). Then score **holdout seeded rows** three ways: raw model
  probability, calibrated-on-seeds probability, and the devigged book price **where present**.
* **Statistic.** Paired Brier difference **calibrated minus raw** (so negative = calibrated better),
  per fixture (a moneyline fixture's home and away rows give the identical difference by complement
  symmetry — the fixture is the unit), with a 10k fixture-clustered bootstrap (seed `20261214`,
  `random.Random(20261214)`, percentile 95% CI), per lane. Report `n` holdout **fixtures**, point
  estimate, 95% CI, and **MDE80 before looking at the estimate**
  (`MDE80 = (z_0.975 + z_0.80) × SE = 2.8016 × SE`, `SE` = sd of the bootstrap draws).
* **Positive control (mandatory, run first).** Deliberately *invert* the calibration map: fit the
  Platt `(a, b)` on train exactly as production does, then apply it on the complement logit —
  `p_ctrl = sigmoid(a · logit(1 − p_raw) + b)`. The instrument must report a large, CI-excluded
  **worsening** on holdout. If the control does not fire, the instrument is deaf, the step is
  unmeasured, and the round ships `True` by the fail-closed rule below. Control output pasted in §6.
* **Secondary, descriptive:** does the calibrated map's shrinkage match the market's? Pre-measured
  census fact (below): this warehouse holds **zero** `book_snapshots` rows, so the devigged price is
  present for **no** row and the market-shrinkage signature cannot be measured here. The guard is
  reported as unmeasurable with n = 0, not silently skipped; what is reported instead is the fitted
  slope/intercept distance from identity (`(a, b)` vs `(1, 0)`) per lane, descriptive only.

### 3.3 Census facts (population scoping, measured before the run)

```
sqlite3 localdata/bullion.db
  SELECT league, source, COUNT(*), MIN(observed_day), MAX(observed_day)
  FROM forecast_snapshots WHERE provenance='walk_forward_seed'
  GROUP BY league, source ORDER BY 3 DESC;

  ncaa_w  empirical_score  15,602  2025-11-10 .. 2026-12-13
  ncaa_m  empirical_score  15,530  2025-11-10 .. 2026-12-13
  nhl     nhl_poisson      11,562  2023-01-04 .. 2026-12-08
  cfb     empirical_score   7,548  2023-08-31 .. 2026-12-12
  nba     empirical_score   3,056  2025-11-11 .. 2026-12-08
  nfl     empirical_score   1,820  2024-01-13 .. 2026-12-07
  total                    55,118  (matches round-2 §3 corrected headline)
```

* **Stale-source exclusion count: 0 in every lane** — one source per lane, and it is the tag the
  current engines emit. The population is one model per lane, not two stitched together (attack A3).
* **Markets/periods:** every seeded row is `moneyline / full_game` (the seeder scores moneyline
  only, by design) — so each lane has exactly ONE calibration segment
  `(league, 'moneyline', 'full_game', <source>)`.
* **Book quotes:** `SELECT COUNT(*) FROM book_snapshots` → **0**. The backfill manifests loaded
  results, not prices, and no live tick has written quotes either. The devig arm of the
  pre-registration therefore has no population in this warehouse (attack A6, §6).
* **Live rows of the same segment** (moneyline, full_game, current source): nhl 184, nba 158,
  nfl 60, cfb 22, ncaa_m 622 (espn_bpi rows are a different surface and are NOT the segment),
  ncaa_w 0 — ncaa_w's live rows are all `espn_bpi`, so arm (b) is unavailable there (n = 0,
  reported, descriptive only anyway).

### 3.4 Decision rule (pre-registered, mechanical, and it will be followed)

| holdout result (per lane, CI-excluded) | verdict |
|---|---|
| calibrated on seeds **beats** raw, in ≥3 of the lanes with `n_holdout ≥ 100` fixtures | seeds are informative → **`CALIBRATION_INCLUDES_SEEDED_ROWS = True`** |
| calibrated on seeds **loses to** raw, CI-excluded, in ≥3 such lanes | seeds are harmful → **keep `False`**, and say so with the numbers |
| anything else — mixed, CI includes 0, control didn't fire, population `< 100` fixtures | **inconclusive → fail closed: `True`** |

**Fail-closed means `True`.** Inconclusive evidence is not grounds to change live betting behaviour;
`True` is the status-quo production behaviour and produces no supply change, so it is the
conservative branch. **The burden of proof is on the change, not on the status quo.**

Whichever way it lands, the report states the expected post-merge effect on ticket supply per lane —
nfl **+29.4%** eligible legs under `False`; **0%** under `True` (status quo) — and that the direction
is a consequence of `runner.py:994` (`lane_is_cold → allow_provisional=True` when calibration
n < 30 games), not of the filter itself.

### 3.5 The instrument

`scripts/seed_calibration_trial.py` (committed with the results, stdlib only, no network): reads a
**backup copy** of the warehouse (sqlite3 backup API; the original is never written), scopes the
population per §3.2/§3.3, imports `split_days` from `scripts/walk_forward_ml_audit.py`, resolves
outcomes with the production `resolve_outcome` and regulation grading, fits with the production
`fit_platt`, bootstraps fixtures, and writes `localdata/_backfill/seed_calibration_trial.json`
(per-lane summaries; per-fixture paired rows are regenerable, not committed). Output print order per
lane: n, then MDE80, then point estimate, then CI — so the sensitivity is stated before the
estimate is read.

## 4. The constant's final value and why

**PENDING MEASUREMENT** — one value, one justification, one supply delta per lane, produced by
applying §3.4's table to §3's output. No hedging; a `True` from the fail-closed branch says so
explicitly ("inconclusive, not evidence of improvement").

## 5. R3 — the governance fix (ships regardless of the verdict)

The charter's actual requirement was never "exclude seeded rows"; it was **a backfill must never be
the unannounced cause of a gate change**. Three pieces, all shipping:

1. **Record the calibration population at every freeze.** A sidecar per lane-day
   (`auto_tickets_<day>_calibration.json`) containing: total rows read, rows by `provenance`, rows
   by `source`, rows by `(market, period)`, and a `calibration_inputs_hash` (sha256 over the sorted
   `(forecast_id, outcome)` pairs actually used). **Sidecar, not a new field inside the frozen
   receipt** — parity compares receipts byte-for-byte and must stay `36/36 vacuous=False`.
2. **Canary test** (`tests/test_calibration_backfill_canary.py`): build a decision on a synthetic
   store with N live rows; insert 100 `walk_forward_seed` rows; re-run. Assert exactly one of two
   acceptable outcomes — decisions identical, **or** decisions changed *and*
   `calibration_inputs_hash` differs and the change is attributable to a named gate. A silent
   decision change with an identical hash is a **test failure**.
3. **Document the two constants' interaction** in one paragraph at the top of `store.py`'s
   calibration section: which population live ticks use, why, and that flipping either is a
   pre-registered experiment with a forward-only date.
4. If R2 lands `True`, the fade-date constant becomes inert — say so explicitly in its docstring
   rather than deleting it, so the history of the decision survives.

### 5.1 R3 red team (Stage-1, pre-registered now)

* **A-C1 Vacuous pass.** The canary could pass because the synthetic lane has < 30 calibration games
  either way (`lane_is_cold` both arms → nothing depends on calibration). Mitigation: the synthetic
  store is built with ≥ 30 scored live-row games so calibration is live, and the test asserts which
  branch it took (identical vs attributed-change), never silently passing on a third outcome.
* **A-C2 Hash-only pass.** A `calibration_inputs_hash` that changes for an unrelated reason
  (timestamp strings inside the hash, day rollover) would satisfy "hash differs" without evidence.
  Mitigation: the hash is sha256 over **sorted `(forecast_id, outcome)` pairs** — pure content, no
  timestamps — and the test additionally asserts the named gate's reason set actually changed in the
  decision record for the changed-decision branch.
* **A-C3 Test written to always pass.** The assertion is an XOR: `decisions identical`
  XOR (`hash differs AND named gate flipped`). Any other combination — in particular decisions
  changed with identical hash — fails loudly. The test also asserts the sidecar exists at every
  freeze and records the population counts.
* **A-C4 Sidecar breaks parity.** The sidecar is a NEW file next to the receipt; `replay_harness
  --parity` compares the receipt files. Pre-registered acceptance: parity stays
  `36/36 vacuous=False` on the final tree, measured after the sidecar ships.

## 6. Red team — Stage 1 (attacks written before R2's first measurement)

* **A1. What result would make you keep `False`?** Exactly one: ≥ 3 lanes with `n_holdout ≥ 100`
  fixtures where the calibrated-on-seeds arm **loses** to raw with the 95% CI excluding zero. Nothing
  else keeps the change: mixed results, CI-including-zero results, a deaf control, or a population
  under 100 fixtures all land on the fail-closed `True` per §3.4 — the table is applied mechanically.
* **A2. Is the holdout tail contaminated by the seeder's own warm-up?** No, and the geometry is
  checkable: the seeder scores day `D` only when ≥ `MIN_SEED_HISTORY` finals exist strictly before
  `D` (`scripts/backfill.py:642`), so no row is a warm-up row in the "model had no data" sense. The
  day-ascending split puts the *earliest* days — the ones closest to the seeder's own cold start —
  in **train**, and the most recent days (maximum prior history, most mature fits) in **holdout**.
  The residual risk runs the other way: early under-powered rows can only weaken the fitted map,
  biasing the trial toward "no improvement" — i.e. toward the fail-closed `True`, the status quo.
  Pre-declared sensitivity (runs **only** if the verdict would flip within one qualifying lane):
  re-fit excluding the earliest 10% of train days and re-score; if that changes the verdict, both
  runs are reported and the fail-closed reading wins.
* **A3. Does a `source` mix make the population two models stitched together?** Measured (§3.3):
  one source per lane, zero stale-source rows to exclude. Known limitation, accepted by this
  pre-registration: `empirical_score` is a family tag, not a parameter version — a basketball refit
  window from Nov 2025 and one from Dec 2026 share the tag. The source tag is the only version
  marker the warehouse carries; stage 2 audits the raw-Brier train-vs-holdout gap as the composition
  check, and any large unexplained gap is reported with the verdict it threatens.
* **A4. Two-sided row duplication.** Each moneyline game emits home and away rows whose
  `(b_cal − b_raw)` difference is identical by complement symmetry — row-level counts inflate n by 2×
  with zero extra information. The fixture is the pre-registered unit (§3.2); n is reported in
  fixtures; the bootstrap resamples fixtures.
* **A5. Degenerate holdout composition.** The last 20% of days is the most recent play (for the ncaa
  lanes: December). If the holdout base rate departs from train, the trial measures calibration on a
  shifted mix. Pre-declared descriptives: raw Brier on train vs holdout, holdout base rate per lane.
* **A6. The market-shrinkage guard has no population.** Measured pre-run: `book_snapshots` is empty
  (0 rows) — the devigged arm is n = 0 in every lane, and "calibrated ≈ devigged price" cannot be
  tested here. Consequence stated up front: on this warehouse the trial **cannot** distinguish "the
  map learned the market" from "the map learned the outcomes"; the fail-closed branch of §3.4 exists
  for exactly this ambiguity, and the n required to close it is stated in §9.
* **A7. Instrument deafness (mandated control).** The positive control (§3.2) must fire CI-excluded
  with magnitude ≫ MDE80, or the round ships `True` and says the step was unmeasured.
* **A8. Multiple looks.** One run, one decision-table application. The only pre-declared re-run is
  A2's sensitivity under its trigger. No lane is dropped post hoc; `[LOW SAMPLE]` lanes are reported
  and cannot qualify.
* **A9. Environment.** stdlib only; no network; fixed seed `20261214`; the instrument reads a
  backup copy — the production warehouse file is never opened for write.
* **A10. The trial touches no live code path.** It is a read-only measurement of a counterfactual
  fit; `CALIBRATION_INCLUDES_SEEDED_ROWS` stays `False` in shipped behaviour until (and unless) §3.4
  lands a verdict, and any flip would be a forward-only pre-registered experiment per the
  `store.py` docstring.

### Stage 2 — audit after the run

**PENDING MEASUREMENT** — must answer: *could a reviewer with the patches and the warehouse get
these numbers?* (commands, seeds, hashes), plus the A2/A3/A5 audit outcomes.

## 7. Proposals killed and why

**PENDING MEASUREMENT** (already known at stage 1: the devig scoring arm dies with n = 0 — no book
rows in the warehouse; killed by population absence, not by measurement).

## 8. Backlog (unmeasured, explicitly NOT this round)

**PENDING** — any new idea goes here, unmeasured.

## 9. What is still not measurable, and the n required

Already fixed by the census:

* **Market-shrinkage signature** (calibrated ≈ devigged price with smaller error): requires
  `book_snapshots` rows for the seeded history. Current n = 0; the live pipeline writes quotes only
  when the scoreboard/pickcenter fetch returns them, so the required n is "the seeded games with
  pre-tip quotes" — for nfl-class discrimination, ≥ 100 fixtures with quotes on the SAME segment
  (see round-2 §10's n conventions for the per-lane floors).
* **Post-merge supply delta measured on real tickets:** requires future receipt days after the
  verdict date; nothing retroactive.

**PENDING MEASUREMENT** for the remaining rows (holdout-tail n, per-lane).

## 10. Post-merge expectations and the tripwire

**PENDING MEASUREMENT** — one constant, one supply delta per lane (nfl +29.4% under `False`; 0%
under `True`), one reversible tripwire.

## 11. Reproduction

**PENDING MEASUREMENT** — full command list, seeds, SHA256SUMS, format-patch paths, tree hashes.

## 12. How to rebuild the export (R0 steps 1–4, verbatim, already executed)

The branch is **not pushed** (this sandbox has no GitHub credentials); the mbox series is the
transport. These are the exact steps, with their exact outputs:

**Step 1 — export the series.**

```
$ git format-patch --cover-letter -o /tmp/lane-opt-series 5cbb14b..HEAD
```
→ 14 files: `0000-cover-letter.patch` + `0001`–`0013` (13 patches: round 1's eight, round 2's five).

**Step 2 — prove it applies clean on a scratch clone of `5cbb14b`.**

```
$ git clone . /tmp/scratch-clone && cd /tmp/scratch-clone
$ git checkout -b scratch 5cbb14b
$ git am /tmp/lane-opt-series/00[1-3]*.patch      # the 13 patches, in order
```
All 13 apply clean. Tree hash **both sides**:
```
branch tree:   39f2fbd458b4a8b26a8deb4a0d9c33866800ff02
scratch tree:  39f2fbd458b4a8b26a8deb4a0d9c33866800ff02   (equal)
```
Note, recorded honestly: the charter's literal `git am /tmp/lane-opt-series/*.patch` includes
`0000-cover-letter.patch`, which is a diffless series description, and `git am` rejects zero-diff
input ("Patch is empty.") — by design, not by drift. The cover letter is for the PR description and
is shipped in the export; the applicable series is `0001`–`0013`. The command above (or any glob
that excludes `0000`) is the working form of the same step.

**Step 3 — export the evidence artifacts** (plain text / JSON, each < 100 KB) into
`lane-opt-round3-export/`: `repro_pack_round2.json` (12,273 B), `gate_leak_audit.json` (41,656 B),
`seasonal_ncaa_m.json`, `seasonal_cfb.json`, `seasonal_ncaa_w.json`,
`seasonal_positive_control_ncaa_m.json`, the round-1 report extract
(`lane_optimisation_round1_2026-12-14_extract.md`, 35,659 B — §0–§11 of the in-tree file, verbatim;
the in-tree §12 annex embeds full file contents and the round-1 mbox, 407,352 B total, which exceeds
the 100 KB budget and duplicates the patch series `0001`–`0013`; the extract states this in a
bracketed note and `SHA256SUMS` records the verbatim file's sha256 for traceability), `pr_body.txt`,
and `SHA256SUMS` (23 entries, includes `pr_body.txt` and the verbatim round-1 file).

**Step 4 — `pr_body.txt`** (paste-ready): the 13 commit subjects, the §3.4 decision table, the
round-2 gate-transition table, the round-2 drift table, and an explicit verdict sentence. The R0
version ends **"do not merge: the R2 seed-evidence test and the R3 governance sidecar/canary are not
yet run and committed"**; the final version after R2/R3 lands replaces that sentence with the
final verdict, and §0 of this report repeats it.

**Gate audit:** the mbox series (`0001`–`0013`, verified applicable with matching tree hash) **is in
the deliverable**; the round does not trip the R0 failure condition.

## Dated clarifications — appended 2026-12-19

Nothing above is edited. The charter and the pre-registered rows are the record
of what was decided before the data arrived; a pre-registration amended after
the fact stops being one. What follows is appended, stamped with the day it was
made, and names the command or the receipt that reproduces it.

### 2026-12-19 — the cold-start door now opens on a thin per-market band, and that door also downgrades `worse_than_book`

**What changed.** `runner.py` decided `allow_provisional` from the lane's
*pooled* ROI band. The per-leg gate reads the *per-market* band, so a lane could
read positive pooled and hold no band the deciding gate would accept: on
2026-12-19 eng.1 refused 35/35 rows and ita.1 21/21 on
`prior_roi_insufficient_sample` with the door shut, and the picks that would
have filled those bands were the picks the gate refused. PR #144 (merge
`74c87ac`) adds `_thin_market_bands()`; a market whose band is
`insufficient_sample` or `cold_start` now opens the same provisional window a
cold lane gets. `non_positive` is deliberately not in that set — it is a
record, not an absence.

Blast radius, measured on the frozen book: **13 of 3,485 pool rows across 3
lane-days** (ita.1 12-18 ×7, ita.1 12-19 ×4, eng.1 12-19 ×2).

**The coupling this exposes.** `worse_than_book` and
`book_benchmark_implausible` sit behind the same `allow_provisional` switch in
`tickets.py` — inside a block whose own comment claims those gates "still
refuse". The comment is wrong and predates this change. A lane admitted by the
thin-band door therefore also admits legs whose model trails the book, with the
trail printed on the card.

**First admission under it, and the reason this note exists.** ita.1 2026-12-19
froze one 2-leg acca at @4.305 for 15.341u — Roma/Juventus moneyline home
@2.050, AC Milan/Como total 2.5 under @2.100. The moneyline leg carries
`book: trails (+0.0207 over 32 paired games)`; the total leg carries
`book: beaten (-0.0006 over 31)`. One of the two was admitted against a book
that had out-forecast the model on the same fixtures.

**Decision, 2026-12-19: keep the coupling until the 2026-12-22 review.** The
sample gates and the book gate stay joined for the remainder of the freeze.
Separating them is a one-conditional change — keep `worse_than_book` hard while
the thin-band door is open — and that is the option on the table for the 22nd,
not something to land quietly before it.

**What decides it.** Not this note. The dial census graded on the staked arm
these admissions join: refused 1,196 legs at 49.4% against a 51.9% break-even
(-2.5pp, z -1.7), staked 130 at 53.8% against 53.8% (-0.0pp). Reproduce with
`python3 scripts/replay_harness.py --dial`; the admission itself reproduces
from `localdata/ita.1/auto_tickets_2026-12-19_decision.json`
(`allow_provisional: true`, 10 of 14 rows `provisional_sample_gate_bypassed`)
against the superseded
`auto_tickets_2026-12-19_no_bet.superseded-2026-12-19T155532Z.json`
(`allow_provisional: false`, 0 eligible).
