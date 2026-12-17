# CLV capture — what was built, and the one piece I cannot push

**2026-12-17.** Read-only measurement. No selection, staking, receipt, grading or
schema path was touched; the full test suite passes unchanged.

## The finding that changed the plan

We do not need a price log. We already have one.

Every lane run stores a quote snapshot per fixture per tick — `runner.py:787`
on the scoreboard, and the `pickcenter` fallback at `runner.py:638` — through
`Store.record_quotes`. Each row carries `observed_utc` and a `pre_match` flag,
and nothing prunes `book_snapshots`. The warehouse cache is restored on every
tick and saved at the end of every tick, so that series has been accumulating
for as long as the lanes have been running.

What was missing was never evidence. It was the join between that evidence and
the picks we actually froze.

The reviewed proposal built a second capture path (`price_log.py` fetching
ESPN into `localdata/_prices/*.jsonl.gz`). That would have been a second
implementation of a price pipe that already exists, plus a second definition of
"the close" — the exact duplication the repo has been told twice not to do.

## What exists now

| File | What it is |
|---|---|
| `src/bullion/clv.py` | The join, and the definitions. |
| `scripts/clv_report.py` | Thin CLI over it. Prints coverage first, medians second. |
| `scripts/price_tick.py` | Capture-only tick for the 18:15–01:15 ET hole. |
| `tests/test_clv_capture.py` | 8 tests; the load-bearing one plants a price history against a real-shaped receipt leg. |
| `tests/test_price_tick.py` | 3 tests: records quotes, writes no card, one dead lane does not cost the others. |

**Definitions, fixed so the n≥30 read means one thing.** The close is
`tickets.latest_quotes` over the pre-tip snapshots — the same reduction the live
path already applies — and the open is the first such snapshot. The frozen price
comes from the receipt's `price_evidence`, never from the warehouse, so a
re-fetch cannot rewrite what we claim we took.

**Coverage is counted, not inferred.** Every settled leg lands in exactly one of
`with_close`, `no_frozen`, `no_game`, `no_market`, `no_line`, `no_close_price`,
and the report prints those counts beside the medians. A zero has to say why it
is zero.

## Two bugs in the reviewed reader, and how they were caught

The proposed `clv_report.py` read the side off a field receipts do not carry:
legs hold `market: "total"` and `selection: "over"` separately, so its join key
was `("total", "?")` and could never match a stored row. It also compared ESPN's
`pointSpread` against the receipts' `spread`. Both failures were invisible
because the two counters that would have exposed them were computed and never
printed — a zero-state run looked identical to a healthy one.

Reproduction, on one real leg (nba, game `401937110`, total/over, frozen
1.8696) with a single planted price row at 1.80:

| Reader | Close found | CLV |
|---|---|---|
| as proposed | 0 of 1 | — |
| side read from `selection` | 1 of 1 | +3.86% |

`tests/test_clv_capture.py` is that test, permanently. It fails against the
proposed reader and passes against this one.

## The workflow change — patched, not committed

`reports/clv_price_only_workflow_2026-12-17.patch` applies cleanly to
`bullion_daily.yml` (`git apply --check` verified). It is not committed because
the GitHub App this session pushes with lacks `workflows` permission:

```
refusing to allow a GitHub App to create or update workflow
`.github/workflows/bullion_daily.yml` without `workflows` permission
```

The patch adds, in one file:

1. a `price_only` dispatch mode;
2. a capture step that runs `scripts/price_tick.py` only in that mode;
3. a gate keeping the heartbeat, the lane runner and the parity gate out of
   those ticks — 03:15 SAST is the first tick of a new SAST day, and a full run
   there would freeze the next card four hours before the 20:00 SAST cutoff;
4. a read-only `scripts/clv_report.py` step on full ticks.

None of it is needed to read CLV from data already captured; the reader works
today wherever the warehouse exists. The capture step is needed only to close
the tip window.

## What is yours to decide

1. **Apply the patch** (or grant the App workflow permission and I will push it).
2. **Add three cron-job.org entries** — 03:15, 05:15, 07:15 SAST — each posting
   `repository_dispatch` `bullion-scheduled-tick` with
   `{"scheduled_for": "<UTC instant>", "mode": "price_only"}`. Until they exist,
   the last price we hold for an NBA prime tip stays up to four hours early, and
   the close is a proxy rather than a close.

## What is not claimed

No CLV number. There is none until the reader runs against the warehouse, and
the first honest output is a coverage table, not a median. The gate is 30 legs
with a real pre-tip close per lane; below that the report prints counts and
`gate_met: false`, and no conclusion gets drawn from it.
