# Lane optimisation round 2 — landing round 1, the calibration gate leak, and ≤2 new candidates

> **Provenance note (2026-12-08).** Kept as the historical record of the round it describes. The
> one-off measurement scripts it cites (`walk_forward_ml_audit.py`, `walk_forward_counterfactual.py`,
> `anchor_weight_counterfactual.py`, `box_counterfactual.py`, `nhl_ot_audit.py`,
> `nhl_ot_support_audit.py`, `seasonal_home_counterfactual.py`, `lane_ledger_breakdown.py`,
> `d8_margin_slope.py`, `home_edge_acceptance.py`, `discrimination_audit.py`,
> `discrimination_delta.py`, `round2_repro_pack.py`, `mutation_check.py`, `price_arrival.py`) were
> retired after the 2026-12-08 warehouse read-out; the surviving instruments are
> `price_coverage.py`, `verify_source_generations.py` and `prior_strength_sweep.py`. Row-level
> numbers below are not reproducible without the retired files.

## 0. TL;DR

Round 1 landed on `arena/lane-opt-20261214` (9 commits, §12.1 order preserved; push/PR prepared —
this sandbox has no GitHub credentials). Its db-side numbers reproduce on the hash-pinned warehouse
for six of seven drift rows; the headline "55,864 seeded ML rows" matches no query on the unchanged
file (true value 55,118) and is downgraded to unverified — no §6 verdict changes.

**The gate leak is real and material.** `calibration_observations()` had no provenance filter, so
the backfill's 55,118 seeded rows (up to 18,288 in one lane) entered live calibration. Under the
pre-registered materiality rule: nfl eligible legs 51→66 (+29.4%), cfb 2→3 (+50%, [LOW SAMPLE]
pool n=6). The fix ships: `CALIBRATION_INCLUDES_SEEDED_ROWS = False` with a forward-only fade date
(`2026-12-14`, `MODEL_FADE_FROM` style), 7 new tests, parity 36/36 (`vacuous=False`), lane-hash
isolation PASS, ruff at the branch baseline.

Both new candidates are dead. C1a (time-varying home term): cfb and ncaa_w ABANDONED by the
pre-registered thin-bucket rule; ncaa_m measured NULL and significantly WORSE on holdout
(+0.0142, CI [+0.0067, +0.0218] ≈ 1.4× MDE80) — the monthly offsets (Nov +11.2 points) expose
the fit's learning curve, not a home-advantage swing. C2 (OT support): confirmed exactly — 1,313
OT finals, margins {−1: 624, +1: 689}, totals all regulation+1; engine unchanged. k = 3.
Kills: K1 (plan-level, committed before any run), K2 (C1a), K3 (C2's implicit change).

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

**Round-2 commit ledger (this branch, in order).**

| commit | content |
|---|---|
| `e6cfacd` | round 2 stage 1: pre-registrations and plan red team, committed before measurement |
| `4d13b73` | phase B: calibration excludes seeded rows from the fade date; gate-leak audit + repro pack |
| `c03f5ae` | phase C instruments: seasonal home offset (killed) and OT support audit (null, confirmed) |
| *(this commit)* | the round-2 report |

The Stage-1 commit (`e6cfacd`, `2026-12-14T08:55:51Z` per `git log`) precedes every measurement
command in §12 — that ordering is the round's integrity claim, and it is checkable in the history.

## 2. Round 1 landed: PR link, commit list, parity/tests/lint on the final tree

**Push/PR status.** This sandbox has no GitHub write credentials (`git push --dry-run` fails:
`could not read Username for 'https://github.com'`), so the PR is prepared, not opened from here —
the same handoff round 1 documented. §12 R-push carries the paste-ready commands (the branch is
applied locally; `git push -u origin arena/lane-opt-20261214`, then the PR body below via
`gh pr create` or the web form at `https://github.com/6ixtyn9-sudo/Bullion/pull/new/arena/lane-opt-20261214`).
**Do not merge.** The PR is ONE, carrying round 1 (commits 1–9) and round 2 (4 commits) in order.

**Verification gates on the FINAL tree** (includes the Phase-B fix and the Phase-C instruments;
round 1's landing tree `1bc464f` separately passed 710 passed / 26 skipped in round 1's own §12.17
checklist):

| gate | command (§12) | result |
|---|---|---|
| tests | `python3 -m pytest tests/ --tb=no` | **725 passed, 26 skipped** (26 named environment skips, as in round 1) |
| parity | `PYTHONPATH=src python3 scripts/replay_harness.py --parity` | `[PARITY] checked=36 matched=36 mismatched=0 vacuous=False` — every committed receipt replays byte-identically with the fix live |
| lint | `python3 -m ruff check scripts src tests --output-format=concise` | **14 errors, all pre-existing on the branch** (16 on `5cbb14b`, minus the 2 F821s round 1 fixed; round 2 adds zero) |
| lane isolation | `python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14` | `PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none` |

**PR body (paste-ready).** Title: `lane optimisation: round 1 landing + the calibration gate leak closed (forward-only) + two candidates killed`. Body:

```markdown
## Round 1 (commits 25252fe..1bc464f, report-only fold 22878c6)
Eight pre-registered constant-change tests, zero adoptions; full report at
reports/lane_optimisation_2026-12-14.md (self-contained, incl. the git-am patch series in §12.19).

## Round 2 (e6cfacd..HEAD)
- Round-1 reproduction: 4/4 finals counts exact, OT share +0.0045pp, OT train home-win share
  −0.00052 — in tolerance; "55,864 seeded ML rows" downgraded to unverified (true value 55,118;
  round 1's own manifest table sums to 51,864 — the headline was a stale/mis-summed aggregate).
- Phase B — the calibration gate leak (measured, pre-registered rule, 13 lanes x 8 gates):

| lane | obs A/B | legs | elig A→B | chg | research_only flip | per-gate flips A/B (brier, cal-suff, roi-np, roi-ins, EV*, worse-book, edge-cap, band) |
|---|---|---|---|---|---|---|
| nfl | 1,922/102 | 84 | 51→66 | +29.4% | no | 0/0, 0/0, 0/0, 0/0, 17/0, 0/0, 0/0, 0/0 |
| cfb [LOW SAMPLE] | 7,606/60 | 6 | 2→3 | +50% | no | 0/0, 0/0, 0/0, 0/0, 1/0, 0/0, 0/0, 0/0 |
| ncaa_m | 18,288/2,782 | 1,082 | 157→157 | 0% | no | 0/0, 0/0, 0/0, 0/0, 34/29, 0/0, 22/34, 0/0 |
| nba | 3,494/438 | 168 | 48→46 | −4.2% | no | 0/0, 0/0, 0/0, 0/0, 4/6, 0/0, 1/0, 0/0 |
| nhl | 12,090/528 | 210 | 90→90 | 0% | no | 0/0, 0/0, 0/0, 0/0, 3/0, 0/0, 3/3, 0/0 |
| ncaa_w | 15,530/92 | 138 | 55→55 | 0% | no | all 0/0 |
| eng.1/esp.1/ger.1/ita.1/fra.1/uefa.champions | 0/0 | 56–63 | unchanged | 0% | no | all 0/0 (no warehouse calibration rows at all) |
| wnba | — | 0 | — | missing | — | no receipt candidate pool |

Verdict: MATERIAL (nfl, cfb) → the fix ships: CALIBRATION_INCLUDES_SEEDED_ROWS = False at
src/bullion/store.py, forward-only via CALIBRATION_SEEDED_ROWS_FADE_FROM = "2026-12-14"
(receipts frozen before the date replay byte-identically — parity 36/36, vacuous=False;
nothing on an unseeded warehouse changes; no receipt touched). Flip the constant only as a
deliberate, pre-registered experiment.
- Phase C: seasonal home offset KILLED (2 plan-rule abandonments + holdout significantly worse
  in ncaa_m); OT support CONFIRMED (1,313 finals, 100.0% at |margin|=1 and total=reg+1) —
  engine unchanged.
- Gates at the final tree: pytest 725 passed / 26 skipped; parity 36/36 vacuous=False;
  ruff 14 (all pre-existing); verify_lane_hash_isolation PASS (moved lanes: none).
- Do NOT merge without reading reports/lane_optimisation_round2_2026-12-14.md §4–§9.
```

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
verdict.

**Results (§12 R-gate; full JSON committed at `localdata/_backfill/gate_leak_audit.json`, 41.7 KB).**

Calibration population actually seen by the runner at the latest receipt day (arm A vs arm B):

| lane | obs A (with seeds) | obs B (live only) | receipt days | candidate-pool legs |
|---|---|---|---|---|
| ncaa_m | 18,288 | 2,782 | 5 | 1,082 |
| nhl | 12,090 | 528 | 5 | 210 |
| cfb | 7,606 | 60 | 1 | 6 [LOW SAMPLE] |
| ncaa_w | 15,530 | 92 | 4 | 138 |
| nba | 3,494 | 438 | 4 | 168 |
| nfl | 1,922 | 102 | 2 | 84 |
| six soccer lanes | 0 | 0 | 1–3 each | 56–63 each |
| wnba | — | — | 0 | 0 (missing) |

Moneyline-segment Brier at the latest receipt day, both arms (the leak's direct effect on what
calibration believes):

| segment | A (with seeds) brier / n_games / sufficient | B (live only) brier / n_games / sufficient |
|---|---|---|
| nhl moneyline | 0.2404 / 5,869 / True | 0.2319 / 88 / True |
| ncaa_m moneyline | 0.1853 / 8,100 / True | 0.2192 / 347 / True |
| nba moneyline | 0.2164 / 1,601 / True | 0.2436 / 73 / True |
| nfl moneyline | 0.2296 / 919 / True | 0.2537 / 17 / **False** |
| cfb moneyline | 0.1845 / 3,783 / True | 0.1746 / 10 / **False** |
| ncaa_w espn_bpi moneyline | 0.0754 / 19 / False | identical (seed rows are a different surface) |
| soccer moneyline | None / 0 / False | identical (no warehouse rows at all) |

**Gate-transition table** — per gate, legs moving blocked→eligible under the fix (`A_only`) vs
eligible→blocked (`B_only`); `EV*` sums both EV variants; full 9-reason detail in the committed JSON:

| lane | brier | cal-suff | roi-np | roi-ins | EV* | worse-book | edge-cap | price-band | eligible A→B (chg) | research_only flip |
|---|---|---|---|---|---|---|---|---|---|---|
| nfl | 0/0 | 0/0 | 0/0 | 0/0 | **17/0** | 0/0 | 0/0 | 0/0 | 51→66 (+29.4%) | no |
| cfb [LOW SAMPLE] | 0/0 | 0/0 | 0/0 | 0/0 | **1/0** | 0/0 | 0/0 | 0/0 | 2→3 (+50%) | no |
| ncaa_m | 0/0 | 0/0 | 0/0 | 0/0 | 34/29 | 0/0 | 22/34 | 0/0 | 157→157 (0%) | no |
| nba | 0/0 | 0/0 | 0/0 | 0/0 | 4/6 | 0/0 | 1/0 | 0/0 | 48→46 (−4.2%) | no |
| nhl | 0/0 | 0/0 | 0/0 | 0/0 | 3/0 | 0/0 | 3/3 | 0/0 | 90→90 (0%) | no |
| ncaa_w | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 55→55 (0%) | no |
| 6 soccer lanes | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 | unchanged (0%) | no |
| wnba | — | — | — | — | — | — | — | — | missing | — |

**Mechanism, read off the tables.** The leak never flipped a Brier/sufficiency HARD gate on a leg
(brier 0/0, cal-suff 0/0 everywhere): what it moved is the calibrated probability, which flips EV
(`EV*`) and the edge sanity cap. nfl is the one-directional case: with seeds, calibration looks
sufficient (n=919) and its EV refuses 17 legs; without seeds, live-only calibration is
insufficient (n=17), the EV gate correctly downgrades to provisional ("model uncertain"), and
those legs return to the cold-start state production already gives genuinely cold lanes. cfb is
the same story on a 6-leg pool. ncaa_m shows 63 churn flips with zero net change; nhl/nba churn
small. `prior_roi_*` and `price_outside_ticket_band` never flip — they read settled receipts and
stored prices, exactly as the pre-registration predicted.

**Materiality verdict: MATERIAL** (pre-registered rule fires on nfl +29.4%; cfb +50% on a
[LOW SAMPLE] n=6 pool — reported with that flag, not hidden behind it). No lane flips
research_only. Per the pre-registration, the §5 fix ships.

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
§9.

**Shipped (§12 R-fix):** exactly the pre-registered design, in `src/bullion/store.py` —
`CALIBRATION_INCLUDES_SEEDED_ROWS = False` (docstring states why, including the measured nfl/cfb
effects) and `CALIBRATION_SEEDED_ROWS_FADE_FROM = "2026-12-14"` (newest receipt day at fix time was
2026-12-13, so no existing receipt is re-decided). Filter:
`AND (f.provenance IS NULL OR f.provenance = 'live')`, applied only on/after the fade date.
Tests: `tests/test_calibration_provenance_gate.py`, 7 tests — the charter's two-row test (one
`live`, one `walk_forward_seed`: after the fade date only the live row returns; before it, both),
the explicit-flip case, the **unseeded-warehouse default-preserving proof** (all-live rows:
identical output under either setting), the fade-date equivalence check, and the result-delay
untouched check. All four charter properties verified: default-preserving (parity 36/36
`vacuous=False` + lane-hash isolation PASS at the final tree), explicit (named constant, docstring,
flip = pre-registered experiment), tested, forward-only (fade date; no receipt rewritten).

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
* **Outcome (§12 R-seasonal)**: cf. §7 — cfb and ncaa_w ABANDONED by the pre-registered thin-bucket
  rule; ncaa_m NULL with holdout significantly WORSE. Positive control passed. Killed (§9 K2).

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
* **Outcome (§12 R-ot)**: SUPPORT_CONFIRMED — 1,313 OT-decided finals, margin distribution exactly
  {−1: 624, +1: 689} (100.0% at |margin|=1), final total = regulation total + 1 on 100.0% of the
  1,313 rows (periods_json coverage complete: 0 not-measurable), overtime_periods {1: 900, 2: 412,
  4: 1} — the lone 4OT final still lands margin ±1, total +1: sudden-death structure intact even
  in multi-OT. Resolution as pre-registered: SE at the bar 0.001947, violations ≥ ~0.66% detectable
  at 80% power. Positive control passed (10 planted margin-2 finals flip the decision to
  SUPPORT_VIOLATED and every planted row is listed). Engine unchanged; null recorded.

*(Third lead — receipt-side power specification — was gated on BOTH candidates rejecting; both
are now rejected (K2, K3), so the power specification is carried in §10 as measurement context
with its explicit no-adoption rule. No third candidate was measured: the charter caps new
candidates at two.)*

## 7. Results — train vs holdout, intervals, hypotheses counted (k = 3)

Every population gets point estimate + interval, train and holdout side by side, paired on
identical fixture keys; the holdout tail was never used for any selection. Hypotheses co-tested:
**k = 3** — (1) Phase-B leak materiality, (2) C1a seasonal-offset Brier improvement, (3) C2 OT
support confirmation. Positive controls are controls, not hypotheses. Each result vs its round-1
prior: (1) has no round-1 measurement (round 1's red team checked parity/isolation only); (2)
carries round 1's 0-for-8 prior; (3) carries the engine's own rules-based assertion.

**C1a — seasonal month-of-season home-edge offset** (`localdata/_backfill/seasonal_*.json`):

| lane | verdict | n | holdout_from | full d_brier (95% CI) | holdout d_brier (95% CI) | MDE80 |
|---|---|---|---|---|---|---|
| cfb | ABANDONED (plan rule: January holds 1 train fixture after the neutral-bowl filter) | — | — | — | — | — |
| ncaa_m | **NULL — significantly worse on holdout** | 7,129 | 2026-11-10 | +0.00157 (−0.00130, +0.00443) | **+0.01419 (+0.00666, +0.02175)** | 0.00989 |
| ncaa_w | ABANDONED (plan rule: April holds 3 train fixtures) | — | — | — | — | — |

The ncaa_m offsets the fit produced: November **+11.18** points of home margin, December +5.80,
January −3.62, February −2.61, March −1.73 (train n per bucket 1,331/1,105/1,556/1,366/281).
Two independent readings, both damning: (a) the decision rule fails — full-population CI includes
0 and the holdout CI excludes 0 on the WORSENING side at ≈1.4× MDE80; (b) the offsets themselves
are physically absurd (no real home-advantage swing is worth 11 points in one month and −3.6 the
next). The mechanism: the monthly residual is dominated by the fit's own learning curve (early-
season ratings are thin, so residuals are large and biased), not by home advantage — round 1's
±7pp home-RATE swing is a statement about published probabilities, and pushing a correction into
the fit's home edge overcorrects exactly where evidence is thinnest. Holdout sign agrees with the
full-population point estimate (both worsening), so the failure is consistent, not a split
verdict.

**Positive control (δ = +1.0 forced on every month, ncaa_m)**: the wrapper demonstrably reaches
the producer — holdout d_brier −0.00100 (CI −0.00195, −0.00065) excludes 0, discrimination delta
−0.00521 (CI −0.00553, −0.00488) is ~5× its own SE — and its direction FLIPS between train
(+0.00051, worse) and holdout (−0.00100, better). That flip is itself the seasonal signature the
candidate hunted, seen cleanly: a constant edge bump helps some months and hurts others. It is
evidence the instrument works, not a finding for adoption — the fitted variant that follows the
same machinery through the honest decision rule is killed above.

**C2 — OT support**: SUPPORT_CONFIRMED (numbers in §6's outcome block). The engine's
`{1: 1.0}` is exactly what the warehouse shows; the round-1 OT-share null (22.28% observed vs
22% docstring) and this support confirmation together close the OT question on this warehouse.

**Phase B**: materiality measured (§4); the fix's own eligibility effects are its pre-registered
subject, not a side effect (the round-2 kill criterion).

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

**Provenance.** Every db-side number names its rows: finals and seeded counts are
`games`/`forecast_snapshots` queries with the predicates quoted in §3; the gate audit's two arms
differ by exactly one predicate (`AND (f.provenance IS NULL OR f.provenance = 'live')`); the
seasonal populations are the seeder's scored fixtures (provenance-independent — the loop scores
finals, not forecast rows) minus neutral sites; C2's population is `overtime_periods > 0` finals.
The baseline-check mismatches (e.g. ncaa_m 326/1,082 legs beyond 0.01, max 0.080; soccer lanes up
to 0.023 despite zero warehouse calibration rows ever) are disclosed as receipt-freeze-vs-now
drift and reconstruction notes, not hidden: the transition table's two arms share one pipeline,
so they cannot inherit that drift.

**Side-effect.** The round's only eligibility-affecting change is the Phase-B fix, whose
eligibility effects ARE its pre-registered subject (measured in §4, table in the PR body). The
Phase-C instruments ship no engine change (verified: `git diff 5cbb14b..HEAD -- src/bullion/`
touches only `store.py`'s calibration reader); replay parity 36/36 and lane-hash isolation
(moved lanes: none) at the final tree prove no lane's frozen supply moved.

**Reproducibility.** §12 publishes the pack (`repro_pack_round2.json`: per-lane counts,
walk-forward/OT audit JSONs, per-population fixture-key hashes and paired point estimates) and
every R-command. A clean clone + the pack reproduces every committed-evidence number; numbers that
depend on the gitignored warehouse carry its sha256. The round-1 headline that fails this test is
already downgraded (§3).

**Round-1's eight vectors, applied to the round-2 results.** Leakage: the seasonal offsets are
fitted on train days only and frozen before holdout (verified in the instrument's code path); the
OT audit reads only settled finals; no producer reads outcomes. Forking paths: the seasonal
design's one computable-way choice was fixed in Stage 1; the OT audit's raw-score choice likewise.
Backfill bias: the leak itself WAS the backfill-bias question — measured, not assumed. Brier-vs-
money shrinkage: no candidate improved Brier at all, so the shrinkage share is moot; the Phase-B
fix's direction is away from market-anchored seeded calibration, and it changes EV eligibility in
the cold-start direction production already defines — disclosed in §4's mechanism paragraph.
Structural damage: none — `src/bullion/` diff is the store reader + two constants. Parity +
receipts: 36/36 `vacuous=False`, receipts untouched. Operational: the fix is two constants and one
filter in a reader; rollout risk is the fade date, which is pinned and testable. Strongest
counter-argument: "the nfl +29.4% says the fix makes things worse" — the reply is in §4's
mechanism paragraph: those 17 legs return to the cold-start provisional state the gates define for
any genuinely cold lane; shipping the leak to keep them gated would mean calibrated decisions
rest on rows that are not live evidence.

## 9. Proposals killed and why

* **K1 (Stage-1, plan-level) — C1b constant home-term for the swing window.** Killed before any
  measurement: the round-1 monthly level error changes sign across the window, so a constant
  necessarily worsens the opposite-sign months; the charter names this exact move as task failure.
  No measurement was needed or run; the kill is design-level and final.
* **K2 — C1a time-varying month-of-season offset (the round's headline lead).** Three failures,
  two of them at plan-rule level: cfb and ncaa_w ABANDONED by the pre-registered thin-bucket rule
  (1 and 3 train fixtures in a month bucket — the neutral-bowl filter makes cfb's Dec/Jan buckets
  structurally empty, a population-wrongness blind spot Stage 1 should have caught and the rule
  did catch); ncaa_m measured and significantly WORSE on holdout (+0.0142, CI excludes 0, ≈1.4×
  MDE80). The two-sport requirement makes the candidate unadoptable even before the measurement.
* **K3 — C2's implicit proposal (change the OT goal-distribution support).** Killed by
  confirmation: the warehouse agrees with `{1: 1.0}` on 100.0% of 1,313 OT finals at the 0.995
  bar, with a passed positive control proving the instrument could have said otherwise. A null
  that closes a question, not an adoption.
* **Self-caught instrument weakness (recorded, not a kill):** the C2 positive control's first
  version planted ONE violating row — 0.08%, inside the rule's own 0.5% resolution, so it could
  not trip the aggregate decision by construction. It was strengthened to 10 planted rows (0.76%)
  and re-run BEFORE any real null was trusted. The Stage-1 attack ("which instrument has never
  returned non-null") found it; the fix was mechanical.

## 10. What is still not measurable, and the n required

* **Post-fix live behaviour.** Everything in §4 is a counterfactual replay on the audited days;
  the fix's LIVE eligibility effects on future slates (new candidate pools, new seeded rows
  arriving under the fade gate) need post-fade ticks. One week of frozen receipts suffices to
  verify §11's check; nothing smaller is meaningful.
* **cfb seasonal structure.** Untestable as registered: after the neutral filter, cfb's Dec/Jan
  train buckets hold 1 fixture (Jan) and 32 (Dec). Either restrict the offset set to Sep–Nov
  (≥699 train fixtures per bucket) or collect another season of home-site January finals; as is,
  the honest n required for a January bucket at shrinkage k=25 is ≈50+ train fixtures.
* **Receipt-side power (unchanged from round 1, still binding).** Round 1's MDEs on priced rows
  are 0.019–0.076; nothing small can be detected there. For a 0.005 Brier effect at 80% power on
  the paired statistic, the population needs roughly the se implied by §7's bootstrap: ncaa_m's
  full-population se (0.00353) would need to fall to ~0.0018 — about 4× the priced-row population.
  No proposal may be adopted from under-powered rows; none was.
* **Soccer calibration.** The six soccer lanes hold ZERO rows in `forecast_snapshots` (any
  provenance) — there is no calibration to leak and nothing for the fix to change; their receipts'
  gates run on raw probabilities in both arms. Making soccer calibratable at all is a separate
  warehouse question, not a round-2 item.
* **wnba.** No receipts and no warehouse rows (off-season + no backfill); a Phase-B row for wnba
  is structurally `missing`, not zero.
* **NHL OT home-win share as a tuning target.** Round 1's null (0.5129 train, engine prior 0.52
  survived) plus this round's support confirmation: the remaining OT parameter is structural, not
  statistical — no n makes it worth re-nudging.

## 11. Recommended next action (one, concrete, reversible)

**Land the PR (reviewer pushes `arena/lane-opt-20261214` from §12 R-push; do not merge without
reading §4–§9), let one scheduled tick run past the fade date, then re-run
`python3 scripts/gate_leak_audit.py` on the new warehouse and compare its arm-B predictions
against the fresh frozen receipts: if any lane's live eligible-leg count differs from the audit's
arm-B figure by more than 10% on the new days, flip
`CALIBRATION_SEEDED_ROWS_FADE_FROM` forward one week and re-verify parity — a one-constant revert,
fully reversible, touching no receipt.** This closes the loop the charter demands: the fix's live
behaviour gets measured against its own counterfactual prediction, with the revert path
pre-agreed.

## 12. Reproduction pack (paths, hashes, commands, seeds)

**Warehouse identity.** `localdata/bullion.db`, sha256
`09d82b3e71ae418ce14eb356c90e1f638db4c0c629719a2b793a205d3b4d8488`, last modified `2026-12-14T06:50Z`
(before every round-2 command). Phase B ran on a SQLite-backup copy at `/tmp/bullion_gateleak_copy.db`;
nothing in this round wrote the original.

**Committed evidence artifacts** (all < 100 KB, no datasets, no `bullion.db`):

| path | bytes | content |
|---|---|---|
| `localdata/_backfill/repro_pack_round2.json` | 12,273 | per-lane counts (finals / OT finals / seeded+live rows), the walk-forward ML audit JSON (7 lanes), the NHL OT audit JSON, the OT train-split home-win share, per-population fixture-key sha256 + paired point estimates for the four round-1 counterfactual populations, commands, seeds |
| `localdata/_backfill/gate_leak_audit.json` | 41,656 | the full Phase-B audit: 13 lanes, obs A/B, per-segment Brier A/B (all segments), per-gate transitions, research_only days, baseline check |
| `localdata/_backfill/seasonal_positive_control_ncaa_m.json` | 618 | C1a positive control (δ=+1.0) |
| `localdata/_backfill/seasonal_cfb.json` / `seasonal_ncaa_m.json` / `seasonal_ncaa_w.json` | 536–903 | C1a outcomes (two abandonments, one measured null-worse) with the fitted offsets |

**Command ledger** (R-numbers continue round 1; every measurement command ran after the Stage-1
commit `e6cfacd`, `2026-12-14T08:55:51Z`):

| # | command | result anchor |
|---|---|---|
| R-pack | `python3 scripts/round2_repro_pack.py --db localdata/bullion.db --out localdata/_backfill/repro_pack_round2.json` | §3 drift table + pack |
| R-def | inline SQL (seeded-row definitions; quoted verbatim in §3's finding) | §3 seeded-rows finding |
| R-gate | `python3 scripts/gate_leak_audit.py` | §4 tables + verdict |
| R-fix | `python3 -m pytest tests/test_calibration_provenance_gate.py -q` | §5 (7 passed) |
| R-final | `python3 -m pytest tests/ --tb=no` | **725 passed, 26 skipped** |
| R-parity | `PYTHONPATH=src python3 scripts/replay_harness.py --parity` | `[PARITY] checked=36 matched=36 mismatched=0 vacuous=False` |
| R-ruff | `python3 -m ruff check scripts src tests --output-format=concise` | 14 errors, all pre-existing on the branch |
| R-iso | `python3 scripts/verify_lane_hash_isolation.py --day 2026-12-14` | `PASS: every lane outside --expected-moving is byte-identical across the two runs; moved lanes: none` |
| R-ot | `python3 scripts/nhl_ot_support_audit.py` (positive control runs first, asserts before the real audit) | §6/§7 C2 |
| R-seasonal | `python3 scripts/seasonal_home_counterfactual.py --league {cfb,ncaa_m,ncaa_w} --out localdata/_backfill/seasonal_<lane>.json`; control: `--league ncaa_m --positive-control` | §7 C1a |
| R-push | `git push -u origin arena/lane-opt-20261214 && gh pr create --base main --head arena/lane-opt-20261214 --title "lane optimisation: round 1 landing + the calibration gate leak closed (forward-only) + two candidates killed" --body-file pr_body.txt` (body = §2's paste-ready block; without gh: `https://github.com/6ixtyn9-sudo/Bullion/pull/new/arena/lane-opt-20261214`) | §2 |

**Seeds and conventions.** Bootstrap draws 10,000, seed `20261214` (round-1 conventions); the
80/20 day split is `split_days` from `scripts/walk_forward_ml_audit.py` (`holdout_share=0.20`,
days sorted, cutoff = floor(0.8·len(days))); the seasonal shrinkage constant is k=25; the OT
support bar is 0.995 with the binomial resolution stated in §6. Cross-warehouse comparison: take
the pack's per-lane counts and `fixture_key_hash` values, run the same three commands on any
warehouse, and diff — same hashes mean same populations, different hashes mean drift to explain.
