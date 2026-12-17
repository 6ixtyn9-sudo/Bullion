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
