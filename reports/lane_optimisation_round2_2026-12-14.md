# Lane optimisation round 2 — landing round 1, the calibration gate leak, and ≤2 new candidates

## 0. TL;DR

*(Written at close, after §3–§9 are final. This report is committed in stages: this commit is the
Stage-1 contract — every pre-registration, the red team's plan attacks, and one plan-level kill were
written and committed before the first measurement command ran. Result sections carry the marker
"PENDING MEASUREMENT" until the commands in §12 have run; the final commit removes every such marker.)*

## 1. Method, environment, commits, commands

**Environment.** Analysis sandbox, Python 3.12.16, stdlib only. Working tree:
`arena/lane-opt-20261214` at `22878c6` — round 1's nine commits stacked on `origin/main`
(`5cbb14b`, `localdata: daily paper run 2026-12-14T06:16Z`). Round-2 commits continue on the same
branch so exactly ONE PR carries round 1 + round 2, unmerged.

**Warehouse identity.** `localdata/bullion.db`, sha256 `09d82b3e71ae418ce14eb356c90e1f638db4c0c629719a2b793a205d3b4d8488`
(gitignored; this hash is the identity every §3 number is tied to). Phase-B measurement runs on a
SQLite backup COPY of this file; the original is never written by any round-2 command. No
`ALLOW_BULLION_WRITES=true` run happens in this round except the scratch-copy isolation check
(`verify_lane_hash_isolation.py` writes only its own `/tmp` scratch copies).

**Round-1 commit ledger (verified on this tree, `git log origin/main..HEAD`).**

| # | commit | message |
|---|---|---|
| 1 | `25252fe` | fix: paired_bootstrap degenerate-draw path referenced names before assignment |
| 2 | `a0110b5` | instruments: db-side walk-forward ML audit and NHL OT diagnosis |
| 3 | `b099214` | instruments: pre-registered constant-change counterfactuals (brier paired bootstrap) |
| 4 | `996c7be` | localdata: backfill manifests for the lane-optimisation warehouse |
| 5 | `f0526ab` | instrument: ledger breakdown by market side, line band, price band |
| 6 | `63e018f` | report: lane optimisation 2026-12-14 — eight pre-registered tests, zero adoptions |
| 7 | `75bd2dc` | localdata: anchor-weight counterfactual summaries (small JSON evidence) |
| 8 | `1bc464f` | report: implementation annex — the branch is now fully self-contained in the MD |
| 9 | `22878c6` | report: embed the full patch series in the MD (A19) — one artifact, zero side files |

Commits 1–8 are exactly the §12.1 sequence of the round-1 report; commit 9 is the report-only fold
that appended §12.19 (the patch-series mbox) and is anticipated by that section's own text.

**Command ledger.** Every number in this report traces to an R-command in §12 (R-numbers continue
round 1's ledger). Measurement commands are run only AFTER this Stage-1 commit; §12 records them
with the commit they appear in.

## 2. Round 1 landed: PR link, commit list, parity/tests/lint on the final tree

**Push/PR status.** This sandbox has no GitHub write credentials (`git push --dry-run` fails:
`could not read Username for 'https://github.com'`), so the PR is prepared, not opened from here —
the same handoff round 1 documented. §12 R-push carries the paste-ready commands (branch is already
applied locally; `git push -u origin arena/lane-opt-20261214`, then the PR body from §2.2 below via
`gh pr create` or the web form at `https://github.com/6ixtyn9-sudo/Bullion/pull/new/arena/lane-opt-20261214`).
**Do not merge.**

**Round-1 gates on the landing tree (`1bc464f`):** reproduced in round 1 and re-run at the round-2
final tree below (§12 R-final). PENDING MEASUREMENT (final-tree runs).

**PR body.** One PR, one body: round-1 body (report A15) + round-2 addendum carrying the Phase-B
gate-transition table, the drift table verdict, and the round-2 commit list. PENDING MEASUREMENT
(the gate table is §4's output; the body is assembled at close).

## 3. Round 1 reproduction and drift table (including what could NOT be reproduced)

Pre-registered now, before running: populations, commands, and tolerances exactly as the round-2
charter fixes them. A row outside tolerance is a finding (state which, and whether it changes a
round-1 verdict); a number that cannot be reproduced at all downgrades that round-1 verdict to
**unverified**. Circularity caveat, stated up front: this reproduction runs on the SAME warehouse
file round 1 ran on (hash above) — it verifies the COMMANDS and detects post-run drift, not an
independent warehouse. Cross-warehouse verification is what the reproduction pack (§12) is for: it
publishes fixture-key hashes and point estimates so any reviewer's warehouse can be compared.

| quantity | round 1 | your run | Δ | tolerance |
|---|---|---|---|---|
| nhl finals (db) | 5,892 | 5,892 | 0 | ±0 — **in tolerance** |
| ncaa_m finals (db) | 8,169 | 8,169 | 0 | ±0 — **in tolerance** |
| ncaa_w finals (db) | 7,864 | 7,864 | 0 | ±0 — **in tolerance** |
| cfb finals (db) | 3,802 | 3,802 | 0 | ±0 — **in tolerance** |
| nhl OT-decided share | 22.28% | 22.2845% | +0.0045pp | ±0.5pp — **in tolerance** |
| OT home-win share (train split) | 0.5129 | 0.512381 | −0.00052 | ±0.005 — **in tolerance** |
| seeded ML rows (all lanes) | 55,864 | 55,118 | −746 (−1.34%) | ±1% — **OUT OF TOLERANCE: finding below** |

**The seeded-rows finding.** The warehouse file is unchanged since `06:50Z` — BEFORE round 1's
commands ran (`07:20–08:05Z`) — so today's counts were also round 1's counts. On this warehouse,
`provenance='walk_forward_seed' AND market='moneyline'` is exactly **55,118** (all seeded rows are
moneyline, so every market filter agrees). Five of round-1's six committed manifest figures
reproduce exactly (+0: nhl 11,562, cfb 7,548, ncaa_w 15,602, nba 3,056, nfl 1,820); `ncaa_m` is
**15,530**, not the 12,276 its manifest table printed — the manifest's own snapshot
(`counts.forecast_snapshots = 55,399` at `06:48:04Z`) was taken before that run's scoreboard sweep
and seeding completed (db totals rose to 28,306 games / 60,275 forecast rows by `06:50Z`), so the
committed manifest table documented a mid-run count as if it were final. Round 1's headline
**55,864 matches no query on this warehouse** (55,118 seeded; 51,864 = the manifest table's own
per-lane sum; 56,334/56,679 with live rows included): it is internally inconsistent with round 1's
own §12.17 table by exactly 4,000, and is **downgraded to unverified** — most plausibly a stale or
mis-summed aggregate. **No round-1 §6 verdict changes**: the eight counterfactual verdicts were
computed from per-fixture paired JSONLs (re-derived below with matching point estimates), not from
this headline. The corrected scale claim: **55,118 seeded ML rows**, `ncaa_m` final figure 15,530.

Populations: "finals" = `games` rows with `status='final'` and both scores non-null, per league (the
same population the round-1 manifests reported as *db finals*). "OT-decided share" = OT finals /
all NHL finals (`nhl_ot_audit.py`). "OT home-win share (train split)" = home wins among OT-decided
finals on the 80/20 day-split train portion. "seeded ML rows" = `forecast_snapshots` rows with
`provenance='walk_forward_seed' AND market='moneyline'`. Paired-bootstrap point estimates behind
round-1 §6 are re-derived from the committed-run JSONLs (hashes into §12) rather than re-running the
engine loop — the loop is deterministic in the warehouse, so re-deriving the statistic from the same
per-fixture pairs is the same evidence at 1/100th the cost; the JSONL-to-warehouse identity is
asserted by the fixture-key hash check (§12 R-pack). If that hash check fails, the point estimates
are re-run from the loop, not the cache.

## 4. The calibration gate leak — measurement, gate-transition table, materiality verdict

**The chain (verified on this tree, quoted with file:line).**

1. `scripts/daily.py:281` — `seeded = seed_walk_forward_ml(store, deadline=deadline)` runs on every
   tick, after receipt restore.
2. `src/bullion/store.py:861` — `calibration_observations()` selects from `forecast_snapshots`
   joined to final `games` with league / status / cutoff conditions and **no `provenance` filter**
   (`WHERE f.league = ? AND g.status = 'final' AND g.home_score IS NOT NULL AND g.scheduled_utc <= ?`).
3. `src/bullion/runner.py:205` — `_calibration_book` feeds every returned row into
   `CalibrationBook.record_input(...)`; the per-segment `CalibrationReport` (sufficiency, Brier,
   beats-book, Platt/intercept fit) drives `gate_forecast` (`src/bullion/tickets.py:627`) and the
   lane-level `calibration_is_cold` / `lane_is_cold` state (`src/bullion/runner.py:975-995`).

So a backfilled warehouse (thousands of `provenance='walk_forward_seed'` rows) participates in live
calibration, which can move `brier_above_lane_cap`, `calibration_not_sufficient_for_accas`,
`non_positive_expected_value*` (via the calibrated probability), `worse_than_book`, and
`edge_above_sanity_cap`, and can flip `lane_is_cold` — i.e. **ticket supply can change with zero
engine edits**. Round 1's red team checked parity and lane-hash isolation only; it never measured
this. `prior_roi_*` gates read settled receipts (not calibration) and `price_outside_ticket_band`
reads the stored price — both are leak-immune, and the measurement below verifies that.

**Protocol (pre-registered).** Population and arms fixed before any run:

* **Warehouse**: SQLite backup copy (`sqlite3` backup API) of the file hashed in §1. Original untouched.
* **Legs**: every `candidate_pool` row in `localdata/<lane>/auto_tickets_<day>_decision.json` and
  `auto_tickets_<day>_<...>_no_bet.json` across all 13 lanes (`nhl, nfl, cfb, eng.1, esp.1, ger.1,
  ita.1, fra.1, uefa.champions, nba, ncaa_m, ncaa_w, wnba`), deduped by `(receipt day, forecast_id)`;
  rows without `forecast_id` are counted and excluded from transitions. The candidate pool is the
  population whose eligibility the gates actually decide — receipts are not re-priced, not rewritten.
* **Arms**: A = status quo (production query, unfiltered). B = the fix's exact filter:
  `AND (f.provenance IS NULL OR f.provenance = 'live')`. The audit measures the leak's full blast
  radius (filter applied for every receipt day); the forward-only fade date (§5) governs shipped
  live behaviour and replay preservation, and is verified separately by parity + isolation.
* **Reports**: per receipt day, production conventions only — the day's
  `CalibrationBook` built as `runner._calibration_book` does, `book.report(segment, day,
  brier_cap=policy.brier_cap(league, market), cap_vs_base_rate=True, min_book_brier_games=30,
  uniform_brier=...)` exactly as `runner._reports` builds them; legs re-gated with the production
  `gate_forecast` (`policy=GatePolicy()` defaults, per-day `allow_provisional` mirroring
  production's `lane_is_cold` determination per arm). 3-way legs get the production
  simplex-normalised probability path. prior-ROI bands are computed ONCE from settled receipts
  (`settled_pick_history_by_market` → `roi_band`, plus `_prior_band_after_cleaning`) — identical
  across arms by construction.
* **Transitions**: per gate, legs where the reason fires in A but not B (blocked→eligible under the
  fix) and in B but not A (eligible→blocked under the fix). Both directions reported side by side.
* **Per-lane verdict line**: eligible-leg count A vs B, transition counts, and the research_only
  flip (`calibration_is_cold`/`lane_is_cold` per day per arm).
* **Forking guard (baseline check)**: arm-A calibrated probabilities are compared against the
  `calibrated_probability` stored on each receipt leg. Receipts frozen on day D were built from the
  warehouse as it existed at D's freeze; seeded rows for older finals may have been inserted after
  D (the leak is cumulative), so rebuilt-A is the warehouse-as-now, not the warehouse-at-freeze.
  The mismatch rate is therefore reported as leak evidence, not as instrument failure; the
  transition table's two arms are always rebuilt under the same pipeline, so the comparison has a
  single forking surface (the filter), by construction.

**Materiality rule (pre-registered, adopted verbatim from the round-2 charter):** the leak is
**material** iff any lane's eligible-leg count changes by more than 10% **or** any lane flips
between `research_only` and priceable on any measured day. Only then ships the §5 fix; otherwise
this section ships measurement-only and no code. Tables: per-lane calibration-observation counts
A/B, per-segment Brier A/B (segment = `league, market, period, source`), the 13-lane × 8-gate
transition table (`brier_above_lane_cap`, `calibration_not_sufficient_for_accas`,
`prior_roi_not_positive`, `prior_roi_insufficient_sample`, `non_positive_expected_value*`,
`worse_than_book`, `edge_above_sanity_cap`, `price_outside_ticket_band`), and the per-lane supply
verdict. PENDING MEASUREMENT.

## 5. The fix (or the measurement-only verdict), with tests and forward-only date if applicable

Pre-registered design, shipped **only** if §4's verdict is material. Four required properties:

* **Default-preserving**: on an unseeded warehouse the filter removes nothing, so behaviour is
  byte-identical — parity 36/36 (`vacuous=False`) and `verify_lane_hash_isolation.py` green
  before/after on the final tree.
* **Explicit**: `CALIBRATION_INCLUDES_SEEDED_ROWS = False` at `src/bullion/store.py`, module
  constant with a docstring saying *why* (a backfill must never be the unannounced cause of a gate
  change). Changing it is a deliberate, pre-registered experiment — never a side effect of a run.
* **Tested**: `tests/test_calibration_provenance_gate.py` — seed two rows (one `live`, one
  `walk_forward_seed`), assert exactly which ones `calibration_observations()` returns under each
  setting; plus an all-live-rows case asserting identical output either way.
* **Forward-only**: receipts frozen before the fade date must reproduce byte-for-byte, so the
  filter takes an explicit effective date in the `MODEL_FADE_FROM` style:
  `CALIBRATION_SEEDED_ROWS_FADE_FROM = "<date>"` — `as_of` days before the date keep the old
  behaviour (seeded rows included) so committed receipts still replay; days on/after it exclude
  seeded rows. No retroactive rewrite; no receipt touched.

**Kill conditions (from the charter, binding):** the fix changes any lane's live eligibility on an
unseeded warehouse, or breaks parity, or rewrites a receipt → revert it and report the attempt in
§9. PENDING MEASUREMENT (existence and shape of the fix are decided by §4's verdict only).

## 6. New candidates (≤2), pre-registered blocks

Round-1's eight nulls stand: the hand-set priors are not where the error is. These two leads are
the only new candidates; both blocks were fixed before measurement, and each carries a null.

### C1a — month-of-season home-edge offset (time-varying), two sports

* **ID/Change**: instrument only (`scripts/seasonal_home_counterfactual.py`); no engine edit ships
  in this PR. In the seeder's exact loop (the `walk_forward_counterfactual.py` replication), wrap
  `rates_for` with a month-aware home edge: month bucket `m` = calendar month of the matchday; the
  variant solves `lr·(s_m − 1/s_m) = lr·(s − 1/s) + δ_m` for `s_m` (the same algebra as
  `fit_ratings`' own margin-edge clamp) and rebuilds the rates from `s_m`. Producers never read
  outcomes: the offset is fitted by the instrument and passed as a parameter.
* **Fitting (train only)**: on TRAIN days (the 80/20 day split, `split_days`), per month bucket:
  `δ_m = Σ(residual_m) / (n_m + k)`, residual = actual margin − (λ_home − λ_away) under that day's
  base fit; shrinkage `k = 25` pseudo-fixtures (pre-registered); buckets with no train fixtures get
  `δ_m = 0`. Offsets frozen before holdout scoring. Neutral-site finals (cfb bowls) are excluded
  from fitting and from scoring in BOTH arms (round-1 A18 excluded them for the same reason).
* **Population**: per lane, every moneyline fixture the seeder scores (home side; tied finals
  excluded), primary lanes `cfb` (football) and `ncaa_m`/`ncaa_w` (basketball). `nba`, `nfl`, `nhl`
  run as secondary evidence only and never gate adoption.
* **Statistic**: paired Brier delta (variant − base) over fixture keys, 10,000-draw bootstrap,
  seed `20261214` — round-1 conventions, paired on `game_id`.
* **Decision rule (pre-registered)**: FINDING iff (i) train CI excludes 0 with the improving sign
  AND (ii) holdout sign agrees AND (iii) it holds in `cfb` AND in at least one of `ncaa_m`/`ncaa_w`
  — two sports, not one season. Otherwise NULL. A finding adopts nothing here: it pre-registers a
  follow-up forward-only adoption PR as §11's next action.
* **Expected effect size**: round-1 §4.1–§4.3 measured monthly home-win level error up to ±7pp; a
  level error of that size on the affected months' mass bounds the full-population paired Brier
  effect at order 0.002–0.01. Prior for a null: round 1 went 0-for-8.
* **MDE80**: `2.80 × se_bootstrap` of the paired delta on each lane's full population (round-1
  convention), reported per lane.
* **Risk**: month buckets are small (shrinkage may be wrong); offsets fitted on one season may be a
  season, not a model; the loop scores the seed population, which Phase B may exclude from live
  calibration — disclosed, and the candidate's adoption path inherits Phase B's rule.
* **Cost**: one loop pass per lane (≈ round-1 counterfactual runtime each).
* **Null**: `δ_m ≈ 0` after shrinkage, or Brier deltas null → the swing is in the fit's residual
  noise, and the honest verdict is "no time-varying term".

### C1b — constant home-term for the swing window — **KILLED AT STAGE 1 (plan-level)**

Pre-registered variant, rejected in writing before any measurement: set a global home-factor bump
for the October–January window. Kill reason: round 1 measured the monthly level error with
**changing sign** across the window (§4.1–§4.3); a constant shifts every month in the same
direction, necessarily worsening the opposite-sign months while helping the others — the
round-1 diagnostic rules the constant out on its face, and the round-2 charter names exactly this
("presenting the October–January home-rate swing as a constant to be set") as task failure. No
measurement can rescue it; the kill is plan-level and final. *(This is §9's Stage-1 kill.)*

### C2 — OT goal-distribution support (`OT_GOAL_DISTRIBUTION = {1: 1.0}`)

* **ID/Change**: measurement instrument (`scripts/nhl_ot_support_audit.py`, read-only SQL); no
  engine edit in this PR under either outcome. The engine docstring
  (`src/bullion/engines/nhl.py:47-52`) asserts the support follows from hockey's rules: overtime is
  sudden death and a shootout winner is credited exactly one goal, so every regulation draw ends
  1-0 in the extra period — final margin ±1, final total = regulation total + 1. This candidate
  measures whether the warehouse agrees.
* **Population**: NHL finals with `overtime_periods > 0` and both scores non-null.
* **Statistic**: (a) share with `|home_score − away_score| = 1`; (b) share with
  `final_total = regulation_total + 1`, regulation reconstructed from `periods_json` (rows without
  a usable `periods_json` go to a disclosed not-measurable bucket, counted); (c) the
  `overtime_periods` distribution (1 / 2 / 3+); (d) the full margin histogram.
* **Decision rule (pre-registered)**: support CONFIRMED iff (a) ≥ 0.995 AND (b) ≥ 0.995 on the
  measurable rows; otherwise SUPPORT VIOLATED, with every violating row listed in full
  (`game_id`, scores, periods) as a data-integrity finding. Either way the engine is unchanged in
  this PR; a violation would pre-register a follow-up change, never slip one in.
* **Expected effect size / power**: expected CONFIRMED (rules-driven). At n ≈ 1.3k OT finals the
  binomial SE at p=0.995 is ≈ 0.002, so the 0.995 bar detects violation rates ≥ ~0.6% at ~80%
  power — the rule's own resolution, stated before running.
* **Risk**: `periods_json` coverage gaps shrink (b)'s measurable set (disclosed bucket); ESPN
  score-recording quirks would surface as violations — which is the finding, not noise.
* **Cost**: one SQL pass plus the positive-control run.
* **Null**: support confirmed → verdict "no evidence the support is wrong on this warehouse";
  engine unchanged; recorded as a null with receipts.

*(Third lead — receipt-side power specification — is gated on BOTH candidates rejecting; it
specifies honest power-raising, never adopts from under-powered rows. PENDING MEASUREMENT.)*

## 7. Results — train vs holdout, intervals, hypotheses counted (k = ?)

PENDING MEASUREMENT. Every population gets point estimate + interval, train and holdout side by
side, paired on identical fixture keys; the holdout tail was never used for any selection. §12
counts the hypotheses co-tested (k) including Phase B's, and each result names its round-1 prior.

## 8. Red team — Stage 1 (attacks written before running) and Stage 2 (audit after)

### Stage 1 — attack the plan (committed before the first measurement command)

**Instrument R-gate (Phase-B audit).**

* *Abandon-before-run rule*: if the receipts hold zero candidate-pool legs for a lane (no decision
  files at all), that lane's row reports `missing` — the phase does not fabricate a supply verdict
  for it.
* *Computable more than one way?* Yes — per-receipt-day walk-forward reports (as production builds
  them) vs a single as-of-now report per lane. Fixed NOW: per-day reports are the headline (that is
  what the runner does per receipt); as-of-now appears only as a robustness column, never quoted
  alone.
* *Where the population could be wrong*: repeated `forecast_id`s across days (counted separately,
  not silently deduped); receipt files of the no-bet kind (their pools included if present, else
  the lane's leg set is decision-files-only, disclosed); missing receipts entirely (`missing` row);
  pushes (push legs carry `push_probability`; the EV gate receives it exactly as production does);
  OT/period flags irrelevant to these gates. Detection before trusting: the baseline check (§4)
  reconciles rebuilt-A probabilities against the stored `calibrated_probability` values, and the
  per-day scored-count check asserts both arms score the same leg set (pairing integrity).
* *Instruments never shown to return non-null*: the gate audit is new. **Positive control
  (pre-registered, run before trusting any "no effect")**: on a scratch db copy, inject ~40
  synthetic `walk_forward_seed` rows into one small segment shifting p by +0.15 on winners; the
  audit must move that segment's Brier and flip at least one gate on it. If the audit reports "no
  change" on the injected copy, the instrument is broken — not the world.
* *Cheapest way this phase produces a confident-sounding number that means nothing*: headlining a
  raw Brier delta ("calibration moved 0.0001!") instead of the pre-registered materiality rule.
  Guard: materiality is decided ONLY by eligible-leg counts and research_only flips.

**Instrument R-seasonal (C1a).**

* *Abandon-before-run rule*: if a primary lane's train fixtures total < 100, or any month bucket's
  train n is too thin to shrink against (n_m + k ≤ 30), that lane is abandoned for this candidate
  and reported as untestable — before any holdout number exists. A cross-season stability check
  (offset signs fitted per season on train) must agree, or the candidate is abandoned as "a season,
  not a model".
* *Computable more than one way?* Yes — margin-unit offsets (this design) vs probability-space
  month intercepts. Fixed NOW: margin units, because `fit_ratings`' own parameterisation lives
  there and probability-space intercepts would double-count the Platt layer above them.
* *Where the population could be wrong*: neutral-site finals (bowls) fake a home edge — excluded
  in both arms, pre-registered; renamed teams (ESPN ids are stable in the warehouse — the fit keys
  on ids, verified by team-name spot checks in the audit output); pushes impossible (moneyline
  finals with scores are decided); silent seeder-floor gaps (days before `MIN_SEED_HISTORY` score
  nothing — both arms identically). Detection: per-bucket n table with `[LOW SAMPLE]` flags, and
  the pairing-integrity check (both arms must emit identical fixture sets).
* *Instruments never shown to return non-null*: the paired bootstrap HAS returned non-null (round
  1: removing the basketball home-margin bound made Brier significantly worse — a real, detected
  effect). The NEW surface is the month-aware `rates_for` wrapper. **Positive control
  (pre-registered)**: an extreme offset δ_m = ±1.0 scoring units on one lane must worsen Brier
  detectably (CI excludes 0); if it does not, the wrapper is not reaching the producer and no NULL
  from this instrument is evidence.
* *Cheapest meaningless number*: "improves November" headlined as a finding. Guard: the two-sport +
  holdout + cross-season rules; a single-month or single-season effect is reported as exactly that.

**Instrument R-otsupport (C2).**

* *Computable two ways*: margin from raw final scores vs reconstructed from `periods_json`. Fixed
  NOW: raw scores for (a); `periods_json` only for (b)'s total check, with a disclosed
  not-measurable bucket (fail closed).
* *Population wrongness*: unsettled OT rows excluded (`status='final'` filter); violating rows are
  listed in full so a reviewer can eyeball every one — the population check IS the result.
* *Positive control (pre-registered)*: inject one synthetic OT final with margin 2 into a scratch
  db copy; the instrument must report (a) < 0.995 on that copy. Run before trusting a CONFIRMED.
* *Cheapest meaningless number*: "99.6% confirmed" headlined as engine validation. Honest framing:
  a null that says "no evidence the support is wrong here", on this warehouse, at this resolution.

**Whole-phase.** The §3 drift table on the same warehouse file risks a circular "everything
reproduces" — every §3 row carries the same-warehouse caveat, and the reproduction pack publishes
the fixture-key hashes that make a cross-warehouse check possible. The Phase-C loops run on the
seed population, which Phase B may fence off from live calibration — adoption paths inherit Phase
B's rule explicitly, so no candidate can quietly rely on the leak.

**Kill criteria (round-1 five, plus the round-2 addition).** CI includes 0 → kill. Holdout sign
disagrees → kill or demote. Improvement explained by shrinkage toward the market → kill. Requires
weakening a gate or rewriting a receipt → kill. Only evidence is n < 30 → kill/unvalidated.
**New:** any change that alters eligibility without that being the explicit, pre-registered subject
of the change → kill.

### Stage 2 — audit the results (after running)

PENDING MEASUREMENT. Will answer: round-1's eight vectors (leakage / forking paths / backfill
bias / Brier-vs-money shrinkage share / structural damage / parity + receipts / operational /
strongest counter-argument) against the round-2 results, PLUS: **provenance** (every number names
the provenance of its rows; a reader can tell which rows entered each population), **side-effect**
(did anything change a lane's ticket supply that was not the pre-registered subject of a change —
checked for Phase-C instruments too), **reproducibility** (clean clone + reproduction pack must
obtain every number; any that cannot are labelled `unverified`, not evidence).

## 9. Proposals killed and why

* **K1 (Stage-1, plan-level) — C1b constant home-term for the swing window.** Killed before any
  measurement: the round-1 monthly level error changes sign across the window, so a constant
  necessarily worsens the opposite-sign months; the charter names this exact move as task failure.
  No measurement was needed or run; the kill is design-level and final.
* *(Further kills from measured results are appended at close; at least one Stage-1 kill exists by
  construction — K1.)*

## 10. What is still not measurable, and the n required

PENDING MEASUREMENT (carries round-1's open items forward and adds Phase-B/C resolution limits).

## 11. Recommended next action (one, concrete, reversible)

PENDING MEASUREMENT (decided at close from §4's verdict and §7's results; one action, reversible).

## 12. Reproduction pack (paths, hashes, commands, seeds)

Holds: the command ledger (R-numbers, exact argv, run order — measurement commands only after this
commit), the reproduction-pack JSON path and schema (per-lane counts, paired point estimates,
fixture-key hashes, commands; < 100 KB, committed), the db identity hash, the scratch-copy
protocol, and the seeds (`20261214`, draws 10000). PENDING MEASUREMENT (ledger and pack assembled
as commands run).
