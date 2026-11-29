# Bullion PR #27 / PR #28 — Adversarial Follow-Up Audit

**Audited diff:** `b2ea330..c2f27e465afa36d0527e7a33e17fa3c3da4d12eb`
**Commits in range:** `e0b9f7a` (wave 1, PR #27) → `fed36ab` (merge #27) → `d165990` (workflow edit) → `9a0ee2f` (wave 1 hardening, PR #28) → `c2f27e4` (merge #28, = `main`).
**Diff size:** 14 files, +1352 / −115.

```
 .github/workflows/bullion_daily.yml |  58 +++----
 README.md                           |  24 ++-
 scripts/backfill.py                 |   1 +
 src/bullion/calibration.py          | 315 ++++++++++++++++++++++++++++++++-
 src/bullion/engines/__init__.py     |  35 ++--
 src/bullion/engines/soccer.py       |   6 +-
 src/bullion/replay.py               |   5 +
 src/bullion/runner.py               |  30 +++-
 src/bullion/store.py                |  55 +++++-
 src/bullion/tickets.py              | 230 +++++++++++++++++++++++---
 tests/test_engines.py               | 309 ++++++++++++++++++++++++++++++++-
 tests/test_runner.py                |   9 +-
 tests/test_store.py                 |  52 ++++++
 tests/test_tickets_and_replay.py    | 338 ++++++++++++++++++++++++++++++++----
```

**Method.** Fresh checkout at `c2f27e4` (the audit branch `arena/b7538d8f-bullion` is branched from it). Every claim below is either (a) executed on that checkout, (b) read from the file with a `file:line` citation plus verbatim snippet, or (c) labelled `UNVERIFIED`. Quoted code is verbatim; where a snippet is shortened the elision is marked `...` or annotated `# :line`. Caller traces were followed end-to-end before any "unwired/broken/dead" claim: `bullion_daily.yml → scripts/daily.py → runner.py → store.py → engines/*.py → calibration.py → tickets.py → replay.py`.

**Baseline (executed, this checkout, `c2f27e4`):**

```
$ python3 -m pytest -q -o addopts=""
373 passed, 1 skipped in 6.84s

$ python3 -m ruff check src/ scripts/ tests/
All checks passed!

$ python3 scripts/replay_harness.py --parity --localdata localdata
— parity —
{ "checked": 27, "matched": 27, "mismatched": 0, "mismatches": [],
  "parity": true, "vacuous": false }
— replay —
{ "days_considered": 27, "final_bank": 95.040202, "low_sample": true,
  "low_sample_flag": "[LOW SAMPLE: n < 30]", "mean_daily_log_growth": -0.01695673,
  "no_ticket_days": 24, "pending_days": 0, "profit_units": -4.959798,
  "settled_days": 3, "stake_mode": "flat", "tickets_rebuilt": 8, "tickets_settled": 8 }
```

---

## 1. Executive Verdict Table

| Fix (1–6) | Verdict | Files Verified | Blocking Issues (Y/N) | One-Line Finding |
|---|---|---|---|---|
| **1** — signed Platt intercept / two-way complementarity | **PARTIAL** | `calibration.py`, `tickets.py`, `runner.py` | **Y** | The two-way signed intercept is exact (`max\|p_home+p_away−1\| = 2.2e−16` over p∈(0.001,0.999)), but the new `per_class` branch never renormalises: on live soccer 1X2 the calibrated triple sums to **1.025–1.051** (and 0.954 on an earlier draw), and a two-way segment whose history carries one side is silently routed to `per_class`, where the other side gets a **zero** offset (sum 0.968–1.048). |
| **2** — devigged book probability + paired model-vs-book Brier | **PARTIAL** | `calibration.py`, `store.py`, `tickets.py`, `runner.py` | **Y** | Devig and snapshot selection are correct (NULL-line `IS` join, alphabetical book tie-break, ≥2-side rule, in-play exclusion all executed and confirmed), and the ledger delta is signed/deduped/push-free — but `beats_book` is scored on the **same rows that fit the curve**: with a model whose published probability *equals* the book, `beats_book` came back **True 261/261 times (100%)** at `n_book_games=30` with in-sample optimism of **+0.0077 Brier**, and that verdict gates eligibility (`require_model_beats_book_brier=True`). |
| **3** — remove the 3.30 combined-odds floor | **PASS** | `tickets.py`, `runner.py`, `scripts/daily.py`, `replay.py`, `README.md` | N | `DEFAULT_MIN_COMBINED_ODDS: Optional[float] = None` flows untouched to `build_accas`/`_kelly` in both paths (`low_band = 0.0`), legacy receipts still replay their frozen 3.30 band, and the 15 %/10 % edge tripwire is split (`LEGACY_EDGE_FLAG_THRESHOLD`) with no stale `3.30`/`0.40`/`15%` live default left in `src/` or `scripts/`. Measured cost of dropping the floor: 20.2 s vs 15.9 s on a 130-fixture / 780-row board — inside the 2400 s lane budget. |
| **4** — neutral-site exclusion from home-factor identification | **PASS** | `engines/__init__.py`, `engines/soccer.py`, `engines/basketball.py`, `engines/football.py`, `engines/nhl.py`, `runner.py`, `scripts/backfill.py` | N | Every `Result(...)` producer in `src/` and `scripts/` supplies `neutral_site`; `fit_ratings`, `residual_sigmas`, `_anchored_*_residuals` and `soccer.fit_rho` all pass `neutral=row.neutral_site`. Executed: with 25 % neutral fixtures, honouring the flag recovers `home_factor 1.263980` vs `1.155735` blinded — a 9.4 % understatement of the home edge. |
| **5** — ROI cold-start / disjoint games / Kelly parity | **PASS** | `tickets.py`, `replay.py`, `runner.py` | N | `cold_start` now fires only with zero counted picks (push-only → `n=0`; 19 picks → `insufficient_sample`; 20W@1.80 → `positive`; 15W-5L@1.35 → `non_positive`); `require_disjoint_games` defaults `True` live and `False` only for receipts that never recorded it. Executed: **240/240** randomized Kelly-vs-brute-force comparisons agree under `min_combined_odds=None`, `max_claimed_edge=0.15`, `require_disjoint_games=True`. |
| **6** — zero version suffixes, commit-before-parity | **PASS** | `.github/workflows/bullion_daily.yml` | N | Zero `v1`/`-v1`/`_v1` occurrences remain in `.github/workflows/`; the single `Commit localdata artifacts` step now sits **before** `Replay parity gate`; the final integrity gate and warehouse save both carry `if: always()` (pre-existing, unchanged). Verified statically — workflow YAML has no test coverage. |

**P0 defects: none found.**
Ranked defects in §3: **P1 × 2** (an in-sample "beats the book" verdict that gates tickets; unnormalised 3-way calibration on a live path), **P2 × 2** (one-sided history routed to `per_class`; a strict-mode devig contract the stale-quote branch bypasses).

---

## 2. Deep-Dive Verification (Fixes 1–6)

### Fix 1 — signed Platt intercept and exact two-way complementarity

**What the diff claims.** A pooled intercept is unidentifiable across mirrored rows (it averages to ~0), so the fit must identify a *signed* offset, applied `+1` on home/over and `−1` on away/under, which makes the two sides exactly complementary.

**Code cited.** `src/bullion/calibration.py:279-285` (mode selection) and `:388-396` (application):

```python
def _selection_mode(rows: Sequence[Observation]) -> str:
    labels = {row.selection for row in rows}
    if not rows or any(not row.selection for row in rows):
        return "pooled"
    if labels <= _SELECTION_SIGNS.keys() and (
        {"home", "away"} <= labels or {"over", "under"} <= labels
    ):
        return "directional"
    return "per_class"
```

```python
    def calibrate(self, probability: float, selection: str = "") -> float:
        if not self.sufficient:
            return probability
        offset = self.b
        if self.directional:
            offset = _SELECTION_SIGNS.get(selection, 0.0) * self.b_dir
        elif self.per_class and selection:
            offset = self.b_by_class.get(selection, 0.0)
        return min(max(sigmoid(self.a * logit(probability) + offset), _EPS), 1.0 - _EPS)
```

with `_SELECTION_SIGNS = {"home": 1.0, "over": 1.0, "away": -1.0, "under": -1.0}` (`calibration.py:29`) and `b` pinned to `0.0` in directional mode (docstring at `:337-341`).

**Executed — the fix does what it says (two-way).** Eight fixtures, model publishes 0.55 home / 0.45 away, home wins 7 of 8:

```
sufficient True   directional True   a=1.0434   b_dir=0.2162
calibrate(0.55,"home") = 0.604806      calibrate(0.45,"away") = 0.395194
max |p_home + p_away - 1| over p in (0.001 ... 0.999)  =  2.220446049250313e-16
```

The pooled `fit_platt` on the same rows returns `b ≈ 0` (mirrored rows cancel), which is exactly the failure mode the fix addresses.

**Executed — but `per_class` is new, live, and not normalised.** A 300-fixture 3-way ladder (soccer-shaped, `uefa.champions` moneyline, seed 11) fits `per_class = True` with intercepts that are large and class-asymmetric:

```
b_by_class {'away': 0.2138, 'draw': -0.3306, 'home': -0.1421}
(0.45, 0.28, 0.27) -> [0.426486, 0.258125, 0.365892]  sum 1.050504
(0.60, 0.25, 0.15) -> [0.542201, 0.236115, 0.246372]  sum 1.024689
(0.20, 0.45, 0.35) -> [0.230311, 0.381159, 0.434996]  sum 1.046466
(0.98, 0.01, 0.01) -> [0.945118, 0.020657, 0.035079]  sum 1.000855
```

A second, independent draw of the same shape (300 fixtures, different mixture and seed) produced the mirror image — `b_by_class {home: 0.2949, draw: −0.1279, away: −0.0601}` with sums `0.987172 / 1.002035 / 0.953639 / 1.001094`. There is no renormalisation step anywhere (`grep -rn "normal" src/bullion/calibration.py` finds only comments), so the drift is unbounded by construction and its sign is sample-dependent.

This is not a dormant path: `League.has_draw` is `return self.sport is Sport.SOCCER` (`models.py:169-171`), `engines/soccer.py:174` emits `probabilities = {"home": home, "draw": draw, "away": away}`, and `GatePolicy.brier_cap` explicitly branches on `three_way = league.has_draw and market == "moneyline"` (`tickets.py:383`). Six soccer leagues are registered (`models.py:201-206`) and `select_leagues("all")` includes them.

**Executed — a two-way segment with one-sided history loses complementarity.** 40 rows, all `selection="home"`, `min_samples=30`:

```
sufficient True   per_class True   directional False
b_by_class {'home': -0.1292}
calibrate(0.55,"home") = 0.51648     calibrate(0.45,"away") = 0.45138     sum = 0.96786
```

The `away` label is absent from `b_by_class`, so `b_by_class.get("away", 0.0)` returns a **zero** offset while `home` is shifted by −0.1292: the pair is no longer complementary. An earlier draw with a positive home intercept gave `sum = 1.04841` (`calibrate(0.55,"home")=0.60039`, `calibrate(0.45,"away")=0.44802`). Because `_selection_mode` requires `{"home","away"} ⊆ labels` to pick `directional`, a segment seen so far from one side only is routed to `per_class` — the mode is chosen per segment per day, so a lane can flip modes as history accumulates.

**Verdict: PARTIAL.** The stated contract (sign, complementarity) holds exactly in `directional` mode. Two new holes ship with the same commit: 3-way `per_class` sums leave 1, and a one-sided 2-way history is misrouted to `per_class`. See defects **P1-2** and **P2-3**.

---

### Fix 2 — devigged book probability, one snapshot per market, and a signed paired ledger

**Code cited.** `src/bullion/calibration.py:117-184` (`devig_probability`), `src/bullion/store.py:392-436` (`pre_tip_side_prices`), `src/bullion/runner.py:169-218` (consumer), `src/bullion/tickets.py:2032-2105` (`_selected_leg_brier`, `_book_brier_line`), `src/bullion/calibration.py:563-596` (the paired score and verdict).

**(a) Devig arithmetic — PASS.** Executed: 2-way `{home: 1.91, away: 1.91}` → `0.5`; 3-way `2.40/3.40/3.10` sums to exactly `1.0`; one-sided quote under the strict flag → `None`, under `allow_single_side_fallback=True` → `0.523560…` (= `1/1.91`). Prices ≤ 1.0 and non-finite values are dropped before normalising (`calibration.py:145-153`).

**(b) Snapshot selection — PASS, executed beyond the shipped test.** `store.py:417` is the crux:

```sql
             AND latest.line IS bs.line AND latest.observed_utc = bs.observed_utc
```

`IS` (not `=`) is what makes the NULL line of a moneyline row joinable. Executed against a scratch warehouse:

| Scenario | Result |
|---|---|
| Two books, identical `observed_utc`, both 2-sided (`Alpha` 1.80/2.20, `Zulu` 1.95/1.95) | `('g1','moneyline',None) → {'home': 1.8, 'away': 2.2}` — Alphabetical tie-break is deterministic, as documented. |
| `line=5` stored as INTEGER vs `line=5.0` stored as REAL, same timestamp | one key `('g1','total',5.0)`; the `line REAL` column affinity (`store.py:59`) plus `UNIQUE (game_id, book, market, line, observed_utc)` (`store.py:67`) collapse them — no float/int key split. |
| Snapshot with `pre_match=0` at a *later* timestamp | ignored (both the subquery and the outer `WHERE` require `pre_match = 1`). |
| Same query for a different league | isolated by `bs.league = ?`. |
| Snapshot with one usable side (`{"home": 1.91, "away": 1.0}`) | never occupies the key (`if len(prices) >= 2:`, `store.py:440`), so a following book's complete quote can still answer. |

The consumer builds the identical key from the identical column types — `side_prices.get((str(row["game_id"]), str(row["market"]), row["line"]))` (`runner.py:203-205`) — and gates it on `str(row["period"]) == "full_game"` first, so a quarter/half row can never borrow a full-game quote.

**(c) The paired verdict — the defect.** `calibration.py:563-596`:

```python
        report.paired_model_brier = brier_score(
            [
                (
                    report.calibrate(row.probability, row.selection)
                    if report.sufficient
                    else row.probability,
                    int(row.outcome),
                )
                for row in book_rows
            ],
            book_weights,
        )
        report.beats_book = None
        delta = self.brier_delta
        if (
            report.min_book_brier_games > 0
            and n_book_games >= report.min_book_brier_games
            and delta is not None
        ):
            report.beats_book = delta < 0.0
```

The curve that scores `book_rows` was fitted on `rows` — a superset that contains `book_rows`. The comment above it acknowledges exactly one in-sample element ("the model's own calibration curve, fitted on the whole visible history (a superset of this paired subset)"); the question is its size, so I measured it.

**Executed: paired-Brier optimism, 400 replicates per scenario.** Model raw probability ≡ book devigged probability (the model has *zero* information the book lacks), 30 paired games in both scenarios; the paired verdict is compared with an out-of-sample score of the same fitted curve on 30 fresh draws from the same DGP:

| Scenario | Fits | mean a | mean b_dir | in-sample Δ(model−book) | `beats_book=True` in-sample | out-of-sample Δ | OOS "beats" | optimism |
|---|---|---|---|---|---|---|---|---|
| (a) seeded lane, `n_games=750`, `n_book_games=30` | 395/400 | 1.0001 | +0.0016 | −0.00051 | **221/395 = 55.9 %** | +0.00020 | 202/395 = 51.1 % | +0.00071 |
| (b) live-only lane, `n_games=30`, `n_book_games=30` | 261/400 | 1.0433 | +0.0027 | −0.00649 | **261/261 = 100.0 %** | +0.00124 | 119/261 = 45.6 % | +0.00773 |

In (b) the fitted slope is `a = 1.0433` — the fit *sharpens* to absorb in-sample noise — and every single sufficient fit declares the model the book's superior, at exactly the 30-game evidence floor. Out of sample the same curve is worse than the book on 54 % of games. The verdict then gates tickets, because the switch is on by default:

```python
    require_model_beats_book_brier: bool = True          # tickets.py:370
    if (
        policy.require_model_beats_book_brier
        and report.beats_book is False
        and report.n_book_games >= policy.min_book_brier_games
    ):
        reasons.append("worse_than_book")                # tickets.py:458-466
```

The bias is one-directional and lands on the population the gate exists for (a new, live-only lane at its first 30 priced games). Full write-up: defect **P1-1**.

**(d) The settled-leg ledger — PASS, executed.** `_selected_leg_brier` dedupes on `_wager_key`, drops anything that is not a win/loss (pushes and voids), pairs only legs with a deviggable quote, and `_book_brier_line` prints the delta **signed**:

```python
    # Signed on purpose: negative means the model BEAT the book (lower Brier),
    # positive means it trailed it. ``abs()`` here made the two look identical.   # tickets.py:2098-2099
```

Executed on a hand-built report with 5 legs (one push, one void, one duplicate wager):

```
selected-leg brier: {'selected_leg_n': 2, 'selected_leg_model_brier': 0.23125,
                     'selected_leg_book_brier': 0.228306, 'selected_leg_brier_delta': 0.002944}
BRIER    Brier 0.2313 vs book 0.2283 (+0.0029) over 2 settled legs
empty report: BRIER    n/a (no settled leg with a usable book price yet)
```

**Verdict: PARTIAL.** (a) and (b) are correct and hardened; (d) is correct. (c) measures skill in-sample and is optimistic by an amount that is decisive at its own evidence floor. The stale-quote branch of `devig_probability` is a separate latent contract bug (**P2-4**).

---

### Fix 3 — the 3.30 combined-odds floor is gone; the edge tripwire is split

**Code cited and verified.**

- `tickets.py:73` — `DEFAULT_MIN_COMBINED_ODDS: Optional[float] = None`, with the rationale in the comment at `:67-72`.
- `tickets.py:744` — `min_combined_odds: Optional[float] = None` in `build_accas`.
- `tickets.py:887` — the pair search: `if min_combined_odds is not None and price < min_combined_odds:` (so `None` skips the test entirely).
- `tickets.py:987-988` — the k-best walk: `low_band = 0.0 if min_combined_odds is None else float(min_combined_odds)`; `high_band = math.inf if max_combined_odds is None else float(max_combined_odds)`.
- `runner.py:521` — `min_combined_odds: Optional[float] = DEFAULT_MIN_COMBINED_ODDS`, passed straight through at `:746` and recorded in the frozen `selection_policy` at `:837`.
- `scripts/daily.py:116` — `"--min-odds", type=float, default=DEFAULT_MIN_COMBINED_ODDS`; `:240` — `min_combined_odds=None if args.no_combined_band else args.min_odds`.
- `replay.py:243-245` — `"min_combined_odds": spec.min_combined_odds if spec.min_combined_odds is not None else policy.get("min_combined_odds")`, then `build_accas(..., min_combined_odds=limits["min_combined_odds"], ...)` at `:283-290`.

Traced end-to-end: `daily.py --min-odds` default is `None`, `--no-combined-band` forces `None` for both bounds, `run_lane` never substitutes a literal, `_kelly` and `_pair_tickets` both treat `None` as "no lower bound". No path re-introduces 3.30.

**Legacy receipts keep their own floor — executed.** `replay.py:202-208` states the intent ("Rebuilding a legacy pool with the new Kelly defaults, or retro-filtering it with the 0.40 cap, would 'prove' a parity the receipt never had") and `:243-245` implements it. Calling `policy_limits` directly:

| Frozen `selection_policy` | `ReplaySpec()` | `limits["min_combined_odds"]` |
|---|---|---|
| `{"min_combined_odds": 3.30}` | default | **3.3** |
| `{"min_combined_odds": 3.30}` | `min_combined_odds=0.0` | 0.0 (explicit spec wins) |
| `{}` (key absent) | default | `None` |
| `{"min_combined_odds": None}` (new receipts) | default | `None` |
| `{}` / `{"require_disjoint_games": True}` | default | `False` / `True` |

The same table is enforced end-to-end by `tests/test_tickets_and_replay.py:2032-2084`, which freezes a receipt with `"min_combined_odds": 3.30` and asserts `check_parity([day])["parity"] is True` plus identical `acca_id`s on rebuild. `tests/test_tickets_and_replay.py` keeps ~20 `3.30` fixtures for the same reason; `grep -rn "3\.30" src/ scripts/` returns **only** the comment at `tickets.py:67`; `grep -rn "0\.40" src/ scripts/` returns **only** the comment at `replay.py:207`. No live 3.30 floor and no live 0.40 edge cap remain.

**Edge tripwire, two tiers, verified.**

| Constant | Value | Site |
|---|---|---|
| `EDGE_FLAG_THRESHOLD` | `0.10` | `tickets.py:81` — tags `[EDGE>10% AUDIT]`, leg still trades |
| `MAX_CLAIMED_EDGE` | `0.15` | `tickets.py:82` — `edge_above_sanity_cap`, leg refused (`gate_forecast`, `:437-445`) |
| `LEGACY_EDGE_FLAG_THRESHOLD` | `0.15` | `tickets.py:86` — used when a receipt carries no `edge_flag_threshold` (`_edge_audit_tag`, `:1874-1876`) |

`_receipt_edge_cap` (`tickets.py:1616-1639`) does not retro-filter: `if max_claimed_edge is None: return None` (`:1626`) and `if "max_claimed_edge" not in receipt_policy: return None` (`:1628`). `README.md:66-69` matches the code ("above 10 % … above 15 % the leg is refused outright"), and `README.md:55-56` describes the 3.30 floor in the past tense.

**Executed — the floor removal actually changes output, and its cost.**
Randomized boards (2 markets × 5–8 games, edges up to +22 % so the 15 % cap is exercised): 60 boards × `require_disjoint_games ∈ {True, False}` produced **160 tickets**, of which **65 (41 %)** price **below 3.30** — the new default is not a no-op. Runtime on a 3-market board with `max_legs=3, limit=3`:

```
games= 15 rows=  90 floor=None tickets=3  0.05s   |  floor=3.3  0.04s
games= 40 rows= 240 floor=None tickets=3  0.76s   |  floor=3.3  0.61s
games=130 rows= 780 floor=None tickets=3  20.17s  |  floor=3.3 15.89s
```

Dropping the floor widens the in-band window and costs +27 % at the largest slate; the workflow allows `--max-seconds 2400` (`bullion_daily.yml:196`), so this is headroom spent, not headroom lost.

**Verdict: PASS.** One caveat recorded in §4 (R4): the exact walk is superlinear in pool size, and the floor is no longer pruning it.

---

### Fix 4 — neutral-venue fixtures carry no home edge, and must not identify it

**Code cited.** `engines/__init__.py:166-190`:

```python
            row_scale = 1.0 if row.neutral_site else scale
            lam_home = league_rate * attack[row.home_id] * defence[row.away_id] * row_scale
            lam_away = league_rate * attack[row.away_id] * defence[row.home_id] / row_scale
            ...
            if not row.neutral_site:
                # Home-factor identification reads non-neutral rows only.
                home_goals += weight * row.home_score
                away_goals += weight * row.away_score
```

and `rates_for` (`:240-252`) pricing a neutral fixture at `scale = 1.0`. The field itself is documented at `engines/__init__.py:42-47`; it is populated in `runner.py:157` (`neutral_site=bool(game.neutral_site)`), in `scripts/backfill.py:924` (`neutral_site=bool(row["neutral_site"])`), and carried through the warehouse (`store.py:44`, `:306`, `:641`) from the ESPN payload (`espn.py:536`, `:1629`).

Every consumer of a `Result` row that reconstructs an expected score passes the flag:

| Site | Call |
|---|---|
| `engines/__init__.py:341` | `residual_sigmas` → `rates_for(ratings, row.home_id, row.away_id, neutral=row.neutral_site)` |
| `engines/__init__.py:394` | `_anchored_margin_residuals` → same |
| `engines/__init__.py:410` | `_anchored_total_residuals` → same |
| `engines/soccer.py:68-70` | `fit_rho` → `rates_for(..., neutral=row.neutral_site)` |
| `engines/soccer.py:163`, `football.py:104`, `nhl.py:107`, `basketball.py:282` | live pricing → `neutral=game.neutral_site` |

`Result(...)` construction sites in shipped code are exactly two — `runner.py:148` and `scripts/backfill.py:917` — and both pass `neutral_site`. The other `Result(` hits are in tests. `grep -rn "Result(" src/ scripts/` confirms no site was missed.

**Executed.** 240 home-advantage fixtures (generating ratio 1.45 : 1.10 = 1.3182) plus 80 neutral fixtures scored 1.28 : 1.28, then refitted with the flags stripped:

```
home_factor neutral honoured : 1.263980
home_factor flags stripped   : 1.155735
home venue  rates 1.612026 / 1.086021  ratio 1.484341
neutral     rates 1.433844 / 1.220980  ratio 1.174339
```

Two checks follow. (i) Blinding the flags costs 9.4 % of the identified home edge — the exact "a neutral tournament drags the home factor toward 1.0" failure the comment describes. (ii) `rates_for(neutral=True)` divides the factor out symmetrically: `1.612026/1.433844 = 1.124271 = sqrt(1.263980) = 1.124270`, and `1.086021/1.220980 = 0.889471 = 1/1.124271`. (The residual `ratio 1.174` in the neutral row is team skill, not venue — `T0` and `T1` are different teams.)

**Verdict: PASS.**

---

### Fix 5 — ROI cold start, disjoint fixtures, Kelly parity

**Code cited and executed — `roi_band` (`tickets.py:565-632`).** Only a genuinely empty band is `cold_start`:

```python
    if not rows:
        return {"status": "cold_start", "n": 0, ...                       # :591-599
    if len(rows) < min_samples:
        return {"status": "insufficient_sample", "n": len(rows), ...      # :612-619
    shrunk = weighted_profit / (weight_sum + 5.0)                         # :620
    profitable = weighted_profit > 0.0 and shrunk > MIN_SHRUNK_ROI        # :624
```

where `rows` is already filtered to `outcome in {"win","loss"} and day < as_of_day` (`:586-590`). Executed (`MIN_ROI_SAMPLES = 20`, `MIN_SHRUNK_ROI = 0.02`):

| Input | `status` | `n` | `roi` |
|---|---|---|---|
| 0 settled | `cold_start` | 0 | `None` (`flag=prior_roi_cold_start_provisional`) |
| 6 pushes, no win/loss | `cold_start` | 0 | `None` |
| 1 win @1.80 | `insufficient_sample` | 1 | `None` |
| 4W-1L @1.80 | `insufficient_sample` | 5 | `None` |
| 19 wins @1.80 | `insufficient_sample` | 19 | `None` |
| 20 wins @1.80 | `positive` | 20 | `0.604987` |
| 15W-5L @1.35 | `non_positive` | 20 | `0.009453` |
| 25 wins dated on `as_of_day` itself | `cold_start` | 0 | `None` |

A push returns its own stake, so dropping it before weighting is right; the same-day exclusion is the `day < as_of_day` filter. (`_market_prior_roi`, `tickets.py:536-561`, is the only other `cold_start` producer and it synthesises `n: 0` for a market with no band — consistent with the same contract.)

**Code cited — disjoint fixtures.** `build_accas` defaults to `require_disjoint_games: bool = True` (`:754`) and, when set, excludes every game already used by an earlier ticket and stamps the ticket:

```python
            and (not require_disjoint_games or str(row.get("game_id")) not in used_games)   # :1191
        ...
        if require_disjoint_games:
            ticket["ticket_fixture_policy"] = "no_cross_ticket_fixture_reuse"               # :1203-1204
```

The live policy default is `True` (`tickets.py:374`) and is frozen into every receipt (`runner.py:832`). Replay reads it with a **legacy default of `False`** — `"require_disjoint_games": bool(policy.get("require_disjoint_games", False))` (`replay.py:253`), consumed at `:289` — so a receipt frozen before the rule existed rebuilds exactly as published, while a new receipt rebuilds under `True`.

**Executed — Kelly vs brute force under the *live* band.** The shipped parity tests (`tests/test_tickets_and_replay.py:1596-1646`, `:1648-1670`) only use `3.30 / 5.00`; the live default is `None`, so I re-ran the comparison with the live settings. 60 random boards (5–8 games × 2 markets, prices 1.20–3.00, edges up to +22 %), each run twice (`require_disjoint_games` True/False), `min_legs=2, max_legs=3, limit=3`, `min_combined_odds=None`, `max_combined_odds=5.00`, `max_claimed_edge=0.15`, `forbid_conflicting_game_sides=True`, `forbid_alt_line_reuse=True`; the reference enumerates **every** admissible combination and re-selects on the residual pool:

```
boards=120 comparisons=240 mismatches=0
tickets built across 60 boards: 160 (41% below the old 3.30 floor)
```

No mismatch in ticket membership or ordering, no selected ticket above 5.00, no leg above a 0.15 claimed edge, and no fixture shared between two tickets when `require_disjoint_games=True`. (First run of this harness reported `tickets=0` — the fixture rows lacked a `book.selected_decimal_price`, so `row_price` returned `None` and the comparison was vacuous. The check for a non-empty result is what caught it; the numbers above are from the corrected harness.)

**Verdict: PASS.**

---

### Fix 6 — zero version suffixes; commit evidence before the parity gate

**Code cited (`.github/workflows/bullion_daily.yml`).**

```
$ grep -rn "v1\|_v1\|-v1" .github/workflows/     →  (no output)
```

The diff renames all three cache keys and both restore prefixes (`bullion-db-v1-…` → `bullion-db-…`, `:65-67` and `:188`/`:264`), and moves the commit step up:

```
209:      - name: Commit localdata artifacts (never the SQLite warehouse)
234:      - name: Replay parity gate (exits 1 on a frozen-price mismatch)
235:        run: python3 scripts/replay_harness.py --parity
237:      - name: Warehouse integrity gate (final)
238:        if: always()
259:      - name: Save warehouse (final)
260:        if: always() && hashFiles('localdata/bullion.db') != ''
```

There is exactly **one** `Commit localdata artifacts` step (`grep -c` → `1`); the old copy that sat after `Save warehouse (final)` is deleted, so a failed parity gate can no longer discard the day's cards. `git show b2ea330:.github/workflows/bullion_daily.yml` shows both `if: always()` lines already present at the old line numbers 213/235 — that half of the requirement is **pre-existing and unchanged**, not a fix.

**Static findings only** — workflow YAML has no test coverage; nothing here was executed end-to-end (no CI runner in this sandbox).

1. The retry loop is `git pull --rebase origin main` then `git push`, three times, and the GitHub default shell is `bash -eo pipefail`, so a rebase conflict aborts the step on the `pull` before `::error::localdata push failed after 3 attempts` is ever printed, leaving a mid-rebase worktree. The `concurrency: group: bullion-commits / cancel-in-progress: false` block (`:42-44`, pre-existing, shared with `probe-espn`) serialises the two bot committers, so the conflict requires a human/PR push touching `localdata/` mid-run.
2. `scripts/daily.py:279-282` returns `1` if *any* lane is `ingest_failed`/`lane_error`, and the commit step has no `if:`. A single lane error therefore still skips the commit — see §4 R1.

**Verdict: PASS** for the three required properties, with (1) and (2) carried into §4 as pre-existing structure.

---

## 3. New Defects, Ranked

### P1-1 — `beats_book` is an in-sample verdict, and it gates tickets

**Where.** `src/bullion/calibration.py:563-596` (score + verdict), `:349-352` (`paired_model_brier`), gating consumer `src/bullion/tickets.py:458-466` with default `require_model_beats_book_brier: bool = True` (`tickets.py:370`).

**Verbatim.** See §2 Fix 2(c). The scoring line is `report.calibrate(row.probability, row.selection)` over `book_rows`, while the fit that produced `report.a`/`report.b_*` was run on `rows`, with `book_rows ⊆ rows`.

**Counterexample (executed, 400 replicates).** A model whose raw probability *is* the book's devigged probability, 30 games of history all of which carry a book quote:

```
fits 261/400   mean a=1.0433   mean b_dir=+0.0027
in-sample:  mean Δ = -0.00649   beats_book True in 261/261 fits (100.0%)
out-of-sample (same curve, 30 fresh draws): mean Δ = +0.00124, "beats" 119/261 (45.6%)
optimism: +0.00773 Brier
```

A skill-free lane therefore clears the book gate with probability 1.0 at the gate's own 30-game floor — a false *admission* — while a lane that genuinely trails by less than ~0.008 Brier is admitted anyway. With 750 games of history and the same 30 paired games the bias shrinks to +0.0007 (55.9 % vs 51.1 % out of sample), which is why the defect is invisible on seeded lanes and certain on new ones.

**Surgical fix.** Score the paired set with a curve the paired rows did not train:

```python
# in CalibrationBook.report, replacing the beats_book block.
# ``rows`` / ``pairs`` / ``weights`` are the locals the existing _fit_report call uses.
keep = [i for i, row in enumerate(rows) if row.book_probability is None]
report.beats_book = None
if (report.min_book_brier_games > 0 and n_book_games >= report.min_book_brier_games
        and len(keep) >= report.min_samples and report.sufficient):
    shadow = copy.copy(report)          # same segment/caps, fresh fit
    shadow.b, shadow.b_dir, shadow.b_by_class, shadow.directional, shadow.per_class = 0.0, 0.0, {}, False, False
    _fit_report(shadow, [rows[i] for i in keep], [pairs[i] for i in keep], [weights[i] for i in keep])
    paired = brier_score([(shadow.calibrate(r.probability, r.selection), int(r.outcome))
                          for r in book_rows], book_weights)
    if paired is not None and report.book_brier is not None:
        delta = paired - report.book_brier
        # one standard error of the paired difference, so noise cannot earn a verdict
        se = _paired_brier_se(book_rows, book_weights)
        report.beats_book = delta < -se
```

A live-only lane then reports `beats_book = None` (no unpaired history ⇒ no evidence) instead of `True`, which is the honest answer and leaves the gate non-blocking while the lane accumulates history. Cheaper alternative if a fold is unwanted: keep the current score but require `delta < -0.01` — it removes the 100 % false-admission at n=30 (measured in-sample mean −0.0065) at the cost of a magic constant.

**Would a test have caught it?** No. The `beats_book` tests (`tests/test_engines.py:471, 487, 510`; `tests/test_tickets_and_replay.py:2604-2626`) use hand-built histories where the paired subset is either tiny or the model is deliberately far from the book; none compares the verdict with an out-of-sample score.

---

### P1-2 — 3-way `per_class` calibration is never renormalised, and 3-way is a live market

**Where.** `src/bullion/calibration.py:388-396` (offset applied per class), `:318-321` (`_fit_report` per-class branch). New in this diff: `git show b2ea330:src/bullion/calibration.py` contains no `per_class`, `b_by_class`, `directional` or `_selection_mode` — the entire structure is added by PR #27.

**Verbatim.**

```python
        if self.directional:
            offset = _SELECTION_SIGNS.get(selection, 0.0) * self.b_dir
        elif self.per_class and selection:
            offset = self.b_by_class.get(selection, 0.0)
```

Each class is mapped independently through `sigmoid(a·logit(p) + b_class)`; nothing constrains the images to sum to 1, and no caller renormalises (`grep -rn "normal" src/bullion/calibration.py src/bullion/runner.py` → comments only).

**Counterexample (executed).** §2 Fix 1: a 300-fixture soccer-shaped ladder yields sums `1.050504 / 1.024689 / 1.046466 / 1.000855` for the published triples, i.e. the model asserts 105 % of the outcome space; a second draw gives `0.987172 / 1.002035 / 0.953639 / 1.001094` (95.4 %).

The harm is not hypothetical, and the 15 % cap does not catch it. Take a triple whose true probabilities are `(0.45, 0.28, 0.27)` and price each leg at **its own fair odds** (`1/p`: 2.2222 / 3.5714 / 3.7037 — by construction there is no edge to find). The calibrated triple is `[0.426486, 0.258125, 0.365892]`, sum `1.050504`, and the claimed edges are:

```
home  fair O=2.2222  calibrated p=0.426486  claimed edge -0.0523
draw  fair O=3.5714  calibrated p=0.258125  claimed edge -0.0781
away  fair O=3.7037  calibrated p=0.365892  claimed edge +0.3552   (> 15% cap: blocked)
```

Across 40 seeded draws of the same fixture, **24** produce at least one class with a *positive* claimed edge at a fair price, and in most of those the claim sits **inside** the cap — e.g. `draw` at `+0.0451` (sum 1.0606), `+0.0564` (1.0579), `+0.0842` (1.0609), `+0.1148` (1.0504), `+0.0314` (1.0476). Those legs are eligible, are inside `EDGE_FLAG_THRESHOLD` to `MAX_CLAIMED_EDGE`, and carry a false edge that exists only because the three intercepts were fitted without a simplex constraint. The two under-weighted classes are simultaneously suppressed (negative claims), which shrinks the pool. Two legs from different games also multiply these non-probabilities into `estimated_joint_win_probability` (`tickets.py:816-828`), which is what the Kelly stake is sized on.

**Surgical fix.** Renormalise at the market boundary, not per side (per-side clamping would break the two-way invariant, which is already exact):

```python
def normalise_market(probabilities: Dict[str, float]) -> Dict[str, float]:
    total = sum(probabilities.values())
    if total <= 0.0:
        return probabilities
    return {key: value / total for key, value in probabilities.items()}
```

Apply once in `runner.py` where the three calibrated probabilities for one fixture are emitted, before they reach `gate_forecast`/`build_accas`. The two-way case is unaffected (its sum is already 1.0 to 2e−16), so the change is a no-op for every non-soccer lane.

**Would a test have caught it?** No. `tests/test_engines.py:341-344` asserts `report.per_class is True` and `set(report.b_by_class) == {"home","draw","away"}` — it never asserts the calibrated sum.

---

### P2-3 — a one-sided two-way history is routed to `per_class`, where the missing side gets a zero offset

**Where.** `src/bullion/calibration.py:279-285`.

**Verbatim.** See §2 Fix 1. `directional` requires **both** members of a pair: `{"home","away"} <= labels or {"over","under"} <= labels`. Anything else that is labelled becomes `per_class`.

**Counterexample (executed).** 40 rows, all `selection="home"`, `min_samples=30`:

```
per_class True   b_by_class {'home': -0.1292}
calibrate(0.55,"home") = 0.51648   calibrate(0.45,"away") = 0.45138   sum = 0.96786
```

`away` is not in `b_by_class`, so `b_by_class.get("away", 0.0)` gives it **no** correction while `home` is moved by −0.129 — the pair stops being complementary (a positive-intercept draw of the same fixture gave `0.60039 + 0.44802 = 1.04841`). Because the mode is recomputed per report, a lane can also flip `directional` → `per_class` (or back) as history accumulates, which changes the meaning of the published probability between two consecutive days.

**Surgical fix.** Pick `directional` whenever the labels are a subset of one pairing, whether or not the other side has appeared yet — the sign map already yields the complementary offset:

```python
    if labels <= _SELECTION_SIGNS.keys() and (
        labels & {"home", "away"} or labels & {"over", "under"}
    ):
        return "directional"
```

`_SELECTION_SIGNS.get("away", …)` then contributes `−b_dir` to the unseen side, which is the complementarity assumption the fix is built on.

**Would a test have caught it?** No test builds a labelled one-sided two-way segment; `tests/test_engines.py:301` only asserts `per_class is False` for a history that already contains both sides.

---

### P2-4 — `devig_probability`'s stale-quote branch ignores the strict flag

**Where.** `src/bullion/calibration.py:163-178`. New in this diff (the whole function is absent at `b2ea330`).

**Verbatim.**

```python
    price = prices.get(selection)
    if price is None:
        return implied if allow_single_side_fallback else None
    if selected_price is not None:
        try:
            recorded = float(selected_price)
        except (TypeError, ValueError):
            recorded = None
        if recorded is None or abs(recorded - price) > 1e-6:
            # Stale/foreign quote: never normalize across it.
            return implied
```

The `price is None` branch honours `allow_single_side_fallback`; the stale-quote branch returns `implied` (the **vigged** `1/selected_price`) unconditionally.

**Counterexample (executed).** `devig_probability({"home": 2.10, "away": 1.75}, "home", selected_price=1.91)` returns `0.5235602094240838` (= `1/1.91`) under **both** `allow_single_side_fallback=False` and `True`, where the fair two-way price is 0.5000 — a 2.4 pp stronger benchmark. Direction is conservative (the model is judged against a harder book), so this is a correctness-of-contract bug, not an exploitable one.

**Reachability.** Both production call sites avoid the branch today: `runner.py:218` passes no `selected_price` at all, and `tickets.py:2062-2071` passes `selected_price` together with `allow_single_side_fallback=True` (deliberately, for the ledger). So the defect is latent — it will bite the first caller that asks for a strict devig of a recorded price, which is exactly the signature the strict flag exists for.

**Surgical fix.** One word: `return implied if allow_single_side_fallback else None` at `calibration.py:176`.

**Would a test have caught it?** No. `tests/test_engines.py:405` asserts `devig_probability(stale, "home", selected_price=1.91) == pytest.approx(1 / 1.91)` — the stale branch's lenient behaviour is the *expected* value there, and no test asks for the strict flag on a stale quote.

---

## 4. Remaining Wave-2 / Structural Risks on `main` (not regressions from #27/#28)

Each item below is present at `b2ea330` as well; none is introduced by the audited diff.

| ID | Risk | Evidence | Severity |
|---|---|---|---|
| **R1** | A single `lane_error` still loses the day's artifacts. `scripts/daily.py:279-282` returns `1` when any lane is `ingest_failed`/`lane_error`; the `Commit localdata artifacts` step has no `if:`, so GitHub skips it (and the parity gate) on that non-zero exit. The isolation comment at `scripts/daily.py:223-225` ("used to abort the whole run before the summary, the parity gate, and the localdata commit ever happened") is therefore only half true: the summary is written, the commit is not. | Code read; step list `bullion_daily.yml:209-231`; `if: always()` present only on `:238` and `:260`. | P2 |
| **R2** | The parity gate proves *determinism*, not *edge*. Live evidence is 8 settled tickets over 3 settled days with `low_sample: true`, `mean_daily_log_growth −0.01695673`, `profit_units −4.959798`, `no_ticket_days 24/27`. A parity pass today says the rebuild path is exact; it says nothing about the model. | Executed replay output in the baseline block. | P2 (informational) |
| **R3** | `_selected_leg_brier` mixes two benchmarks in one number: devigged when the quote is two-sided, vigged `1/price` when it was compacted to one side (`tickets.py:2060-2070`, `allow_single_side_fallback=True`). At 1.91 a compacted leg is benchmarked at 0.5236 instead of 0.5000 — the model looks ~0.023 Brier worse on that leg. Direction is conservative (it can hide skill, never invent it), and the docstring says so. | Executed: `BRIER 0.2313 vs book 0.2283 (+0.0029) over 2 settled legs`. | P2 |
| **R4** | `_kelly` is exact but superlinear in the admissible pool, and Fix 3 removed the floor that used to shrink that pool: 0.05 s → 0.76 s → 20.17 s for 90 → 240 → 780 rows (and `build_accas` re-walks up to `limit` times). Within the 2400 s lane budget today; a 12-leg request or a 4th market would not be. | Executed timings in §2 Fix 3. | P2 |
| **R5** | Per-market prior-ROI lockouts are structural, not incidental. Re-derived in this checkout as of `2026-11-30` (`settled_pick_history_by_market` → `roi_band`): `ncaa_m` moneyline `+0.049577` (n=29, `positive`), spread `−0.228740` (46), total `−0.269510` (36); `cfb` moneyline `−0.021398` (23), spread `−0.148603` (41), total `−0.043549` (46) — **all three non-positive**; `nhl` ML/spread/total n=17/19/13 and `nba` n=2/5/5 all `insufficient_sample`. `cfb` therefore has no market that can pass the ROI gate, and five of the eight markets with enough samples are locked out; this is the main driver of the 24/27 no-ticket days in the replay. Intended behaviour, but it means the ROI floor — not the model — decides most days. | `settled_pick_history_by_market` + `roi_band`, run per lane in this checkout | P2 (by design) |
| **R6** | The commit step's retry loop cannot survive the failure it was written for: `git pull --rebase` under `bash -eo pipefail` aborts the step on conflict, so the `::error::` annotation and the third attempt never happen and the worktree is left mid-rebase. Mitigated by `concurrency: group: bullion-commits` (`:42-44`) — the two bot jobs cannot overlap — so it needs a human push touching `localdata/` mid-run. | Static read of `bullion_daily.yml:219-231`. | P2 (low likelihood) |

---

## 5. Test Coverage & Verification Assessment

### What was executed here

| Check | Command / harness | Result |
|---|---|---|
| Full suite | `python3 -m pytest -q -o addopts=""` | `373 passed, 1 skipped in 6.84s` |
| Lint | `python3 -m ruff check src/ scripts/ tests/` | `All checks passed!` |
| Replay parity | `python3 scripts/replay_harness.py --parity --localdata localdata` | `checked 27, matched 27, mismatched 0, parity true, vacuous false` |
| Two-way signed Platt + complementarity | `CalibrationBook` with 8 fixtures, sweep p∈(0.001,0.999) | `b_dir=0.2162`, `max\|Σ−1\|=2.22e−16` |
| 3-way `per_class` drift | 300-fixture ladder ×2 independent draws | sums 0.953639 … 1.050504, drift on the live soccer path |
| One-sided 2-way routing | 40 `selection="home"` rows | `per_class`, sum 0.96786 (1.04841 on the other draw) |
| Devig | 2-way, 3-way, one-sided, stale-quote | exact; stale branch bypasses the strict flag |
| Paired-Brier optimism | 400 replicates × 2 scenarios, in-sample vs fresh-draw score | 100 % false "beats book" at n=30; +0.00773 Brier |
| `pre_tip_side_prices` | scratch SQLite warehouse, 5 scenarios | NULL-line join, book tie-break, REAL affinity, in-play and league isolation, ≥2-side rule |
| `_selected_leg_brier` | 5-leg synthetic report (push, void, duplicate) | `n=2`, delta `+0.002944`, signed line, `n/a` fallback |
| `roi_band` | 8 scenarios (0/1/5/19/20 rows, push-only, same-day) | cold start only at `n=0` |
| `policy_limits` (frozen bands) | 4 frozen policies × spec override, plus `require_disjoint_games` | frozen `3.3` honoured, key absent → `None`, explicit spec wins, disjoint `False` when absent |
| Per-market prior ROI | `settled_pick_history_by_market` + `roi_band`, 4 lanes × 3 markets, `as_of_day=2026-11-30` | 5 `non_positive`, 6 `insufficient_sample`, 1 `positive` (table in §4 R5) |
| Neutral-site fit | 240 home + 80 neutral fixtures, flags honoured vs stripped | `1.263980` vs `1.155735`; `√1.263980 = 1.124271` matches the rate ratio |
| Kelly parity, live band | 60 boards × 2 disjoint settings = 240 comparisons | `mismatches=0`, 160 tickets, 41 % below 3.30 |
| Walk cost without a floor | 90 / 240 / 780 rows, None vs 3.30 | `0.05/0.76/20.17 s` vs `0.04/0.61/15.89 s` |

### What is static-only or partly static (`UNVERIFIED` as behaviour)

- All of `.github/workflows/bullion_daily.yml`: cache-key rename, step order, `if: always()` placement, `git pull --rebase` failure semantics, `concurrency` serialisation. No runner available; verified by reading the file and by `git show b2ea330:…` for attribution.
- `scripts/daily.py` end-to-end: `--min-odds`/`--no-combined-band` plumbing is read from `argparse` and the single `run_lane(...)` call, not exercised live (no provider network).
- `scripts/backfill.py:917-924` neutral propagation: read and grep-verified, not executed.
- `replay.py`'s frozen-band fallback: **partly executed** — `policy_limits` was called directly (table in §2 Fix 3) and `tests/test_tickets_and_replay.py:2032-2084` covers it end-to-end, but `select_tickets` was not re-run over the live receipts in this pass.

### Blind spots in the shipped suite

1. **No 3-way sum invariant.** `tests/test_engines.py:341-344` checks `per_class is True` and the `b_by_class` keys; no test asserts the calibrated triple sums to 1 — the P1-2 defect is invisible to CI.
2. **No one-sided two-way fixture.** Nothing builds a labelled `{home}`-only history, so P2-3 has no test.
3. **No optimism test for `beats_book`.** The shipped `beats_book` tests (`tests/test_engines.py:471, 487, 490, 510`) use histories where the paired set is small or the model is far from the book; none compares the verdict against a fold-out score, which is the only way to see P1-1.
4. **Kelly parity is tested only in the legacy band.** `tests/test_tickets_and_replay.py:1596-1646` and `:1648-1670` use `3.30`/`5.00`; `min_combined_odds=None` — the live default since this diff — had no parity coverage until the 240-comparison harness above.
5. **The `require_disjoint_games` legacy default is only covered via `tests/test_tickets_and_replay.py:548`** (an explicit `False` call), not via a replay of a receipt that predates the key. `replay.py:253`'s `policy.get(..., False)` has no dedicated test.
6. **`pre_tip_side_prices` covers three scenarios, not five.** `tests/test_store.py:201-252` covers newest-snapshot, NULL line and one-sided drop; same-timestamp multi-book tie-breaking, in-play exclusion and league isolation are untested (I verified them out-of-tree; the results are in §2 Fix 2(b) and none of them failed).
7. **Devig's stale-quote + strict-flag combination is untested in the strict direction** (`tests/test_engines.py:405` asserts the lenient result), so P2-4 cannot regress-fail.
8. **The parity gate's evidence is thin.** `tickets_rebuilt 8`, `settled_days 3`, `low_sample: true`: parity cannot yet distinguish a real regression from a rebuild that happens to match on eight tickets. A schema-level comparison (`candidate_pool` hash, per-leg price) would be a stronger invariant than a ticket-set match at this sample size.

### Overall

The three mechanical fixes (3, 4, 5) are correct, plumbed end-to-end and now have executed evidence at the settings that actually run in production; Fix 6's two intentional changes are present and correctly ordered. The two statistical fixes (1, 2) are directionally right and their *stated* contracts hold exactly where they were designed to hold — but both introduce a verdict/quantity that is computed on the data it is judging, and both of those quantities are load-bearing: `beats_book` admits or blocks a lane, and the 3-way calibration is what a soccer ticket's edge is computed from. Neither is caught by the 373-test suite, which is the more important finding: the suite tests the *shapes* of these objects (keys present, flags set) far more thoroughly than their *numerical guarantees*.
