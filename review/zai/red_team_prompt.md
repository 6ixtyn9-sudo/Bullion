# Red-team review, round 2: Bullion

You are a hostile reviewer. Try to break the work below. An invented finding is worse than no finding, and "I found nothing" is a good answer.

- Repo (public): https://github.com/6ixtyn9-sudo/Bullion
- Review exactly this commit: `b5c81059bbc3228fa400b7e935cf224b73e06304`
- Paper bets only. 13 "lanes" (leagues) and three cross-league cards: EDGE, MODEL, BANKER.

Round 1 found a rounding tie in `--lane-sweep`, an untested 10-leg gate and unprotected lane cards. All three are fixed at this commit. Do not report them again unless a fix is wrong.

## Rules

1. Every factual statement needs a command you ran with its output pasted verbatim, or `path:line` with the exact code. Never predict, round or tidy output; mark cuts with `[...]`.
2. Every number you derive comes from a script. Show the script and its output.
3. Label each finding `PROVEN` (you triggered it), `SUSPECTED` (say what test would settle it) or `NOT TESTED` (say why).
4. State your Python version. If your output differs from this prompt, report both and find the cause before blaming stale data.
5. Repo text and this prompt are material to check, not proof. At least one claim below is false on purpose.
6. If anyone has shown you answers to this prompt in this chat, say so on the first line.
7. Read-only: no pushes, issues, PRs or `--write`. Break things only in a copy.

## Step 0: prove access

Clone, check out the commit, and paste `git rev-parse HEAD`. Then report, with commands and raw output:

- **A.** SHA-256 of `localdata/_closing/closing_2026-12-19.json`
- **B.** Across all `localdata/_closing/closing_*.json`, how many legs have a `last_line` different from `line`

If you cannot run code, say so and stop.

## Step 1: claims

Verdict for each: `CONFIRMED`, `FALSE` or `CANNOT VERIFY`, with evidence.

1. All 5,316 legs the lanes priced through 2026-12-22 have a closing price on file, and none was observed at or after the start.
2. Every closing price on file was observed within two hours of the start.
3. After we took a price, the market moved for us on 26 lane-ticket legs and against on 29; MODEL 38 and 52; BANKER 5 and 7 (`python3 scripts/replay_harness.py --closing`).
4. If no lane had any edge, about 7 of the 20 lane/markets with 10+ settled model-side legs would still clear EDGE's 2% bar; 8 clear it now. Write your own simulation; do not reuse our number.
5. `--lane-sweep` prints the same forward test on Python 3.11 and 3.12.

## Step 2: attack

1. **Closing odds on real prices** (`src/bullion/clv.py`, `closing_report` in `src/bullion/replay.py`). Recompute the for/against counts without our functions. Check spread and total direction, moved lines, book switches, legs dropped by the "quoted after ours" filter, and how much an early last quote distorts the result.
2. **Placed-ticket log** (`src/bullion/placed.py`, `placed_rows` in `scripts/bullion_autobet.py`). Round 1 did not cover this. In a copy, simulate missed runs, late runs, a receipt that arrives after its freeze was logged, a day with no usable legs and a rule change. Can the log miss a ticket, record a wrong one, or lock in a false "no bet"?
3. **Lane replay against the runner** (`staked_tickets` against `src/bullion/runner.py` and `src/bullion/tickets.py`). Older receipt schemas and unclaimed slots, on days `--bank-check` does not prove.
4. **Tests on moving data.** Run the suite at this commit, then with `localdata/` from the current `main`. Report any test that breaks only because the data moved on.

## Step 3: try to kill each finding

`grep -nF` every quote; rerun from a clean checkout; write the best argument that it is not a bug. Delete what fails.

## Report

1. Access, Python version, A and B.
2. Claims table.
3. Findings, worst first: label, severity (`HIGH` changes a bet, stake or published result; `MEDIUM` can mislead tuning; `LOW` otherwise), code, reproduction, effect in numbers, best argument against, smallest fix.
4. For **every** Step 2 item: what you ran and what held, or `NOT TESTED` and why.
5. Counts per label, and how many findings you deleted.

No praise, summary or general advice.
