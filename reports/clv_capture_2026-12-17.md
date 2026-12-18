# CLV: what actually needs building (revision 2)

**2026-12-17.** Revision 1 of this report proposed a `price_only` dispatch mode,
a `scripts/price_tick.py` and a workflow patch. All three are **withdrawn**: the
question "can you not use existing machinery?" was the right one, and the answer
was that most of that machinery already exists.

## Capture needs no code

`run_lane` records quotes at `runner.py:787` and only *afterwards* evaluates the
cutoff, returning `pre_cutoff_scan` at `runner.py:1433` without freezing. A tick
that lands before a lane's cutoff therefore captures prices and writes no
receipt — which is exactly what a capture-only tick is.

`decision_cutoff` anchors to `SCAN_TICKS_UTC`, so dispatches that are not in that
list cannot move a freeze time. Adding ticks does not change when any card is
frozen.

So the 18:15–01:15 ET window is closed by **three plain cron entries** at 03:15,
05:15 and 07:15 SAST, posting the same `bullion-scheduled-tick` dispatch as the
other ten, with no `mode` field and no code change.

What one of those ticks does in the normal case: restores the warehouse, fetches
the board, stores a quote snapshot per fixture, finds the day's card already
locked (the 23:15 SAST tick froze it at the 21:15Z cutoff), grades what it can,
saves the warehouse. If the 23:15 dispatch was dropped, the 03:15 tick freezes
the card late instead of not at all — `attach_quotes` still refuses a post-tip
quote, so a late freeze cannot smuggle in a stale price.

Two honest costs: three more Actions runs a night, and
`write_heartbeat` records them as unscheduled ticks, which `tick_audit.py` will
report as such. Leaving them out of `SCAN_TICKS_UTC` is deliberate — adding them
would move every cutoff.

## The reader is one file, and it is fenced out of the coverage tool

`src/bullion/clv.py` joins the warehouse to the settled receipts: close is
`tickets.latest_quotes` over the pre-tip snapshots, open is the first of them,
frozen price comes from the receipt's `price_evidence`.

The first attempt wired it into `scripts/price_coverage.py`, which already owns
"what does the price store hold" and already runs in CI where the warehouse
lives. **`tests/test_price_firewall.py` refused it**: fence (c) allows that
command to import `bullion.store` and `bullion.models` only, and the reader
pulls in `tickets`. Allowlisting it would have hollowed the fence by proxy,
since `tickets` is a producer. The fence is right; the convenience was not a
reason. So the reader stays a separate instrument, `scripts/clv_report.py`.

## What was removed

| Removed | Why |
|---|---|
| `scripts/price_tick.py` + tests | The runner already captures pre-cutoff. |
| `price_only` dispatch mode (patch) | No dispatch needs gating: pre-cutoff runs freeze nothing. |
| CLV block in `price_coverage.py` | Fence (c). Reverted. |

What remains: `src/bullion/clv.py`, `scripts/clv_report.py`,
`tests/test_clv_capture.py` (9 tests). Suite green, ruff clean.

## What is yours

1. **Three cron entries**, 03:15 / 05:15 / 07:15 SAST, same payload as the rest.
   This is the whole capture change.
2. **One workflow line** to make the reader print in CI, after "Show cards":
   `python3 scripts/clv_report.py || true`. I cannot push it — the App is
   refused on `.github/workflows/` without `workflows` permission — and I could
   not reach the warehouse any other way either (the cache download URL comes
   back null for this token).

Until line 2 exists, the reader runs only where the warehouse is; I cannot quote
a coverage number from here, and I am not going to guess one.

## Measured, 2026-12-17 17:17Z: coverage total, interval empty

`localdata/_backfill/clv_2026-12-17.json`, n=144 settled legs, 129 games,
gate_n=30. Reader at `scripts/clv_report.py`, warehouse source of truth.

| | |
|---|---|
| legs with a pre-tip close | 144 / 144 (100 %) |
| book-matched | 144 / 144 |
| snapshots per leg | median 7–19 by lane |
| median CLV | 0.0000 in every lane |
| close **is** the freeze row | 86 / 144 (60 %) |
| later close, price unchanged | 27 / 144 |
| legs with any movement | 31 / 144 (22 %) |

Mechanism: `decision_cutoff` is anchored to `SCAN_TICKS_UTC`, so the card
freezes on the last slot before tip. "Newest pre-tip snapshot" and "the price we
froze at" are then the same observation, and the interval has zero length by
construction. This is not attenuation (k<1); it is an empty window, and any k̂
computed from it returns 0 correctly. The 31 non-zero legs are median +0.0038,
range −0.057…+0.111 — one night, not readable.

## Closing the window: ticks, not settings

Legs with ≥1 observation between freeze and tip, computed from the 144 settled
legs' `price_evidence.observed_utc` and `scheduled_utc` against each candidate
grid (same script, not committed):

| grid | measurable |
|---|---|
| 10 slots + the 3 capture ticks (today) | 70 / 144 — 49 % |
| + 5 twins at 17:46, 19:46, 21:46, 22:46, 23:46 | 112 / 144 — **78 %** |
| + all 10 slot twins (`:46`) | 125 / 144 — 87 % |

The five late twins take the US lanes to complete: nba 14→33 of 33, nfl 2→9,
nhl 11→19. European lanes do not move — ger.1 froze 15 min before kickoff, so
there is no room for any tick between freeze and tip there.

## Why the freeze lead stays (it is not a fence artefact)

| shift | legs lost entirely (tip before the new freeze) |
|---|---|
| 30 min later | 19 / 144 |
| 60 min later | 56 / 144 |
| 120 min later | 74 / 144 |

Moving it 120 min **earlier** does make 144/144 measurable, and takes median
price age at the moment of betting from 120 to 240 min. That is paying double
staleness on every bet to make a diagnostic work — backwards. Later loses the
card; earlier loses money. The lever is the clock, not the cutoff.

## Carried forward: what a reader needs on 2026-12-22

Written because a session that measured this may not be the session that reads it.
Nothing here is new evidence; it is the state, the pre-registered rule, and the
boundary of what the numbers license.

### What is running

One cron-job.org line, because that service gates the console at one expression
per job:

```
16,46 0-1,3,5,7-8,12,14,16-17,19,21-23 * * *
```

Set to **SAST** (cron-job.org defaults a job to the account's zone; the API
reference lists `schedule.timezone` default `UTC`, so the zone must be set
explicitly). Cron cannot vary minutes by hour, so both minutes apply to every
listed hour: 14 hours × 2 = 28 dispatches a day, at UTC hours 22, 23, 01, 03, 05,
06, 10, 12, 14, 15, 17, 19, 20, 21, minute 16 and minute 46.

The five late twins named in the table above — 17:46, 19:46, 21:46, 22:46, 23:46
UTC — are in that set, and so are twins of every other slot. **The deployed set is
therefore a superset of the "+ all 10 slot twins" row**, which measured 125/144
(87 %); the 78 % row no longer describes what runs. Read 87 % as the floor, not
the estimate, and note that the four remaining fires (01:46, 03:46, 05:46, 20:46)
can only add legs that had no observation in an otherwise empty freeze-to-tip gap.

Every dispatch carries `client_payload.scheduled_for = %cjo:unixtime%`. All of
them record quotes and none can move a freeze: `record_quotes` runs at
`runner.py:787`, the write-once lock check at 1377, the cutoff evaluation at 1391.
In `scripts/tick_audit.py` a `:46` dispatch reads **`off-grid (+31 min)`** and
never satisfies a slot — that is the guarantee from PR #130, not a fault, and the
line is suppressed when the slot it twins lands on its own. Slotless capture
heartbeats (01:16Z/03:16Z/05:16Z) read `unscheduled`; so do the 20:16Z and 01:46Z
fires, which sit on no grid position at all.

### Pre-registered read — fixed before the data arrives

| | |
|---|---|
| population | legs with an observation strictly between freeze and tip, at the frozen selection/line |
| statistic | mean and median CLV; day-clustered CR1 SE with t(G−1) criticals |
| quartiles | both nearest-rank and linear — they differ; name which |
| lane rows | only at n_lane ≥ 30 **measurable** legs (not settled — nba already has 33 settled) |
| read points | n_movers = 50 and 100 |
| σ_m | from the accruing series at n ≥ 50, never assumed |
| cohort one | the 31 movers in `clv_2026-12-17.json` (30 in the 70-tier) |

Bands, decided in advance:

1. **Settles at today's scale** — CI covering 0 at n=100, median ≈ +0.4 % →
   UNINFORMATIVE. Not vindication: measured CLV attenuates the close claim, so
   +0.4 % fits a 1–2 % close edge and no edge alike.
2. **t16 lower bound > 0 at n=100** — the frozen price beat the last pre-tip
   price on the measurable stratum. Corroboration only, never a gate.
3. **t16 upper bound < 0 at n=100** — the market drifts against frozen picks;
   counted against the edge.

### The 22nd

Decidable: **staking**. It needs zero legs — linear scaling, not an edge claim.
At m=12: 25 % → 616u [99, 3709], P(touch 50u) 4.4 %; 4 % → 142u [106, 189],
0.0 %; Kelly f*=0.628 → 1848u. At m=4: 25 % → 259u [10, 5941], 27.8 %;
4 % → 139u [83, 230], 10.0 %; f*=0.214.

Not decidable: "does the model beat the market". That waits for the pooled
n ≥ 200 ROI read (≈2027-01-03) and, as corroboration only, the CLV read above.

### What none of this licenses

Lane promotion or demotion; stake increases justified by CLV; generalising from
the measurable share (112 of 144 under the twins, all of nba/nfl/nhl, 1 of 8
ger.1) to the card; European-lane CLV claims (their freeze sits 15–60 min before
kickoff, so the window is structurally empty there); pooling across tick
geometries. Denominators are never mixed: US 305, all-lane 380, soccer 75 — quote
whichever one the claim is about, and say which.

### First thing to check

`nba` legs whose `close_utc` is later than their freeze. If the twins are
recording and that count is still zero, the close is being taken from the freeze
row for a reason unrelated to tick geometry, and the next stop is `clv.py::leg_clv`.

## Dated clarifications — appended 2026-12-18

Nothing above is edited. The pre-registered rows and the seeded thread message are
the record of what was decided before the data arrived, and a pre-registration
amended after the fact stops being one. Both corrections are therefore appended,
stamped with the day they were made, and each names the command or the receipt
that reproduces it.

### 2026-12-18 — σ_m: which population

In the σ_m row, "the accruing series" means the **measurable population**: legs
with an observation strictly between freeze and tip. "n ≥ 50" counts measurable
legs, not stored rows.

Basis, recomputable from committed files. `clv_2026-12-17.json` holds 144 settled
legs; 58 are observable (31 moved + 27 observed and unchanged); 86 have
`close_utc` equal to the freeze row. Those 86 are structural zeros — every one
exactly `0.000000` to six decimals — the absence of an observation, not a measured
no-move. σ_m = **0.027356** over n = 58.

The two readings the row left open bracket it in opposite directions:

| reading | n | σ | error |
|---|---|---|---|
| file as stored | 144 | 0.017313 | understates by 37 % (0.63×) |
| movers only | 31 | 0.037574 | overstates by 37 % (1.37×) |
| **measurable** | **58** | **0.027356** | — |

The two disagree with each other by 2.2×, and everything downstream scales with
σ_m: the t16 bounds of all three bands at n = 100, and band 1's "CI covering 0".
Under the file-as-stored reading every interval shrinks to 63 % of its honest
width — a verdict manufactured by the denominator. The same defect corrupts the
threshold: "n ≥ 50" is satisfied on day one by a series that is majority
non-observation.

Reproduce:

    python3 scripts/clv_report.py --populations localdata/_backfill/clv_2026-12-17.json --receipts localdata

From the next capture onward the committed CLV file carries `frozen_utc` per leg,
so the receipts join is no longer required.

### 2026-12-18 — the record line: one sentence, two denominators

"81 graded positions across 12 lanes, 36 won / 45 lost, none open" merges two
denominators. The staked record is **78 positions, 35W / 43L** — the twelve lane
RECORD lines.

36/45 reaches 81 only by folding in the three graded-with-no-stake positions,
which the ledgers exclude from RECORD, BANK and ROI ("counted in LEGS and BRIER,
never in RECORD, BANK or ROI"):

| lane | date | position | stake | result |
|---|---|---|---|---|
| esp.1 | 2026-12-14 | PAPER SINGLE #2 @1.769 | `0.000000` | ✅ WIN |
| esp.1 | 2026-12-14 | PAPER SINGLE #3 @2.050 | `0.000000` | ❌ LOSS |
| nhl | 2026-12-14 | PAPER 2-LEG ACCA #1 @2.437 | `0.000000` | ❌ LOSS |

That split is read off the receipts' result field, not inferred from arithmetic:
35W/43L + 1W/2L = 36W/45L exactly.

Ledger-honest sentence: **"81 graded positions across 12 lanes — 78 staked
(35W / 43L) and 3 graded with no stake — none open."**

### 2026-12-18 — "measurable": recorded, or merely possible

The word carries two different counts in this file, and the difference is 12 legs.

| what is counted | source | n |
|---|---|---|
| legs with a tick slot inside the window | the grid table above, from an uncommitted script | 70 |
| legs with a recorded close after the freeze | `clv_2026-12-17.json` joined to the receipts | **58** |

The grid table is a **capacity** projection: it says a snapshot *would* have been
taken at one of the configured slots. It does not say one was. Twelve legs had a
slot land inside the window and produced no recorded close, so the readable
population is 58, and that is the n behind σ_m = 0.027356.

Per lane, capacity today against recorded today: nba 14 → **8**, nhl 11 → **7**,
nfl 2 → 2. The gap is not confined to one lane and is not explained by tick
geometry, which is why the "first thing to check" section above remains open.

Consequence for the lane gate (`n_lane ≥ 30 measurable legs`): **no lane qualifies
today under either reading** — recorded peaks at ncaa_w 12, capacity peaks at nba
14. The gate is unmet, not nearly met. Lanerows would first become possible for a
US lane under the five-twin grid, where nba reaches 33 of 33.

Verify the recorded column:

    python3 scripts/clv_report.py --populations localdata/_backfill/clv_2026-12-17.json --receipts localdata

The global σ over the 86 legs with no observation after the freeze is exactly
0.000000, which is the signature of a close taken from the freeze row itself
(`clv = frozen / close − 1 = 0`). A join that had mis-keyed legs would show
nonzero values in that bucket; it does not.

### 2026-12-18 — correction: the block above quoted the wrong capacity row

The block immediately above compares 58 recorded legs against a capacity of 70.
Seventy is the "10 slots + the 3 capture ticks" row — **a configuration that is not
running**. The dispatcher section earlier in this file says so plainly: the
deployed cron fires twice an hour across fourteen hours, which is a superset of
the "+ all 10 slot twins" row, and that row measured **125 / 144 (87 %)**. The
78 % row stopped describing the deployment when the second minute was added.

So the right comparison is 58 recorded against 125 possible — a gap of **67 legs,
not 12** — and the correction makes the finding larger, not smaller:

| reading | n | reproducible from the repo |
|---|---|---|
| recorded close after freeze | 58 | yes, one command |
| capacity, "10 slots + 3 ticks" | 70 | no — uncommitted script, and not deployed |
| capacity, "+ all 10 slot twins" (deployed) | 125 | no — same uncommitted script |

Three consequences, in order of how much they change:

1. **The five-twin lever is spent.** Those fires already run. `tick_audit.py`
   reads each `:46` dispatch as `off-grid (+31 min)`, which is the guarantee from
   PR #130, not a fault. No workflow file and no cron change can add observations
   that the schedule is already asking for.
2. **The deficit is in the capture path, not the schedule.** All 144 legs carry a
   median of 11 warehouse snapshots and `book_matched = true`, in both the
   recorded and the unrecorded group. Legs with eleven quotes on file and a close
   equal to their freeze row are not short of data; the close selection is
   stopping at the freeze. That is `tickets.latest_quotes` / `clv.leg_clv`, and it
   is the open item the "first thing to check" section named.
3. **The gate result is unchanged.** Recorded legs still peak at ncaa_w 12 against
   a threshold of 30, so no lane row can be claimed today, and the answer for the
   22nd does not move.

The recorded column remains the only number here a reader can reproduce:

    python3 scripts/clv_report.py --populations localdata/_backfill/clv_2026-12-17.json --receipts localdata
