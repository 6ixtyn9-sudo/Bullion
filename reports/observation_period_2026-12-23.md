# Observation period extended to 2027-01-03

*Written 2026-12-23, on the owner's instruction: no rule changes now, fix the
harness, extend the observation period.*

The settings freeze that ran to 2026-12-22 now runs until the review on
**2027-01-03**, the date already set for the pooled n ≥ 200 ROI read
(`reports/clv_capture_2026-12-17.md`). If that read is not at n ≥ 200 by then, the
"does the model beat the market" question waits; the settings questions do not.

## What stays as it is

Stake sizes (25 % a day), every admission gate, every EV cutoff, the freeze
schedule, the league and lane caps, and the set of markets that may be bet. That
includes the 4 % stake PR #128 scheduled for the 22nd: it was not applied.

One thing changes inside the window, because it was approved and merged before it
(PR #177): **EDGE starts betting on 2026-12-24.** EDGE picks first, so MODEL and
BANKER see a slightly smaller pool from that date. Read the cards before and after
the 24th separately.

## What the review decides

| Question | Reading on 2026-12-23 | Command |
|---|---|---|
| Lane stake, 25 % or 4 % | 25 % ends higher and falls 83 % on the way; 4 % falls 20 % | `--stake-mode daily_pct --stake-frac 0.04` |
| Minimum EV for a lane leg | 0 % and 2 % not separable from none; 4 % and up lower, not significant against none | `--ev-floors --stake-frac 0.04` |
| Legs whose book out-predicts the model | removing them more than halves the tickets for about the same flat profit; growth difference not separable from zero | same |
| EDGE's 2 % bar, MODEL without one | 2–10 % give EDGE the same 20 tickets; no MODEL floor beats none | same |
| Lane cap on the cards | cap 4 +8.5 %, cap 3 +10.1 %, off +1.2 % flat, in-sample; banks 123.0 / 116.8 / 116.0 | `Rule(max_legs_per_lane_per_day=…)` |
| Seventh freeze, new markets, CLV cluster day, MODEL's blended record | unchanged since the 22nd | |

The floors were looked at many times on two weeks of results, so the best row is a
lead. **What counts on the 3rd is the same comparison on dates from 2026-12-23 on.**

## What was wrong in the harness

1. **Flat return on the cards was wrong.** It added one average per day, then
   divided by the number of tickets. Banks, growth, drawdown and every verdict built
   on growth were right.
2. **`stake_frac` and `kelly_frac` in a variant were ignored**, so "4 %" ran at 25 %.
   `allow_provisional` was ignored too.
3. **The card reports ignored `--lane`, `--since`, `--until` and `--stake-frac`.** The
   stake now reaches them; the other three are refused with a message.
4. **`--bar-sweep` tested the EDGE rule that ends on the 23rd.** It now applies the
   current rule to every date; `--bar-sweep committed` gives the old reading. Its
   units were card stakes labelled as flat, and it could say CANDIDATE after two
   days or for a losing arm. It now needs 30 days and a positive interval.
5. **Nothing could test removing legs whose book out-predicts the model.** That is
   now the variant key `admit_trailing_book=false`, and a block of `--ev-floors`.
6. A variant that changes nothing now prints `NO EFFECT`.

No betting code path changed: every card, backfill and receipt reproduces byte for byte.

## Published card returns this corrects

Flat return per ticket, 2026-12-09..22:

| | printed | correct |
|---|---|---|
| MODEL | +0.9 % | **−3.5 %** |
| BANKER | +7.8 % | **+29.9 %** (13 tickets) |
| All cards | +1.6 % | **+1.2 %** |
| League cap off, change | −4.1 pp | **−29.2 pp** |
| Combined odds cap off, change | −2.4 pp | **+2.5 pp** |

Flat returns for the cards in PRs #150, #151, #152, #153 and #163 came from the
same function and should be re-run before they are quoted. Lane returns were never
affected.
