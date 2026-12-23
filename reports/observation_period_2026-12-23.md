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
| Lane stake, 25 % or 4 % | the 12 lane banks replayed under today's staking rule: 1,484.7 from 1,200 at 25 %, 1,242.4 at 4 %; worst fall in one lane 44 % against 8 % | `--bank-check`; `--stake-mode daily_pct --stake-frac 0.04 --lane …` |
| Minimum EV for a lane leg | 0 % and 2 % not separable from none; 4 % and up lower, 6 % clearly so (interval below zero), the others not significant | `--ev-floors --stake-frac 0.04` |
| Legs whose book out-predicts the model | 41 tickets +27.1u without them, 102 tickets +31.4u with them; growth difference not separable from zero | same |
| EDGE's 2 % bar, MODEL without one | 2–10 % give EDGE the same 20 tickets; no MODEL floor beats none | same |
| One setting per lane | nothing yet: following each lane's best setting so far returned less than changing nothing (below) | `--lane-sweep` |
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
7. **Lane replays bet tickets that were never bet** (fixed after the first six).
   The replay counted 114 settled lane tickets; 102 were staked. Seven had been
   sized at zero, and five sat on two days the runner declined because the
   positions could not pay for each other (ger.1 12-18, eng.1 12-21). It also
   spread the whole day's 25 % over whatever was on the card, where the live rule
   cuts it into three shares and leaves an unclaimed one unspent.
   `--bank-check` now proves every lane's record and bank against the published
   ledger, and exits 1 if one drifts. All 12 match, as do the stakes on all 21 days
   frozen under today's staking rule.

Lane replays quoted before this fix count those 12 tickets: 49-65, +25.2u flat. The
real record is **45-57, +31.4u**.

## Which setting pays best in each lane

`--lane-sweep` tries 29 settings one at a time in each lane. Results through
2026-12-22, return per 1u ticket, settings with 5 or more settled tickets:

| Lane | Tickets now | Return now | Best other setting | Tickets | Return |
|---|---|---|---|---|---|
| cfb | 8 | -17.7% | no singles | 5 | +31.7% |
| eng.1 | 5 | +132.3% | 2 tickets a day | 6 | +133.6% |
| esp.1 | 10 | +109.2% | no singles | 6 | +161.9% |
| fra.1 | 6 | +12.1% | 2 tickets a day | 5 | +34.6% |
| ger.1 | 8 | -7.6% | leg EV to 5% | 5 | +112.8% |
| ita.1 | 9 | +46.5% | ticket odds to 3.00 | 6 | +119.7% |
| nba | 20 | +62.4% | 2 tickets a day | 14 | +90.7% |
| ncaa_m | 4 | -8.5% | rank by barbell | 5 | +86.7% |
| ncaa_w | 9 | -54.5% | leg EV to 5% | 5 | +92.5% |
| nfl | 10 | -11.0% | no spread | 9 | +36.5% |
| nhl | 10 | +43.4% | leg odds from 1.80 | 8 | +102.7% |
| uefa.champions | 3 | +15.5% | none has 5 tickets | | |

Something always looks good out of 29 settings on ten tickets, so the sweep also
asks whether the choice carries over. Each day it takes the setting that had been
best in that lane on earlier days only:

| Same days | Tickets | Won | Flat | Return |
|---|---|---|---|---|
| Best setting so far | 34 | 13 | +6.8u | +19.9% |
| No change | 40 | 18 | +17.0u | +42.6% |

Requiring 3, 4, 6 or 8 tickets instead of 5 also leaves it behind no change. (First
published as 35 tickets, +5.8u: a tie was settled by float rounding, which differs
between Python 3.11 and 3.12. Fixed.) **No lane has
a setting worth changing to yet.**

Across all lanes together, three settings beat the current +31 % by more than ten
points and still keep 40 tickets: dropping legs whose book out-predicts the model
(41 tickets, +66 %), dropping spreads (80 tickets, +47 %) and two tickets a day
instead of three (83 tickets, +43 %). They are leads for the 3rd. The sweep can only remove or regroup legs a lane admitted, never add one that a
gate refused.

## What the system records for tuning

| | Where | State |
|---|---|---|
| Every leg a lane priced, bet or refused: price, both probabilities, reasons, stake weight, settings | lane receipts | complete: 5,316 of 5,316 have a result |
| Lane stakes and banks | lane receipts and ledger | proven by `--bank-check` |
| Bullion tickets as placed, with the rule settings and the lane/market record behind each pick | `localdata/bullion/placed.jsonl` | **new** |
| Opening and closing odds and final line for every priced leg | `localdata/_closing/` | **new**; on file for every date from 12-09 to 12-22 |

Both new files are written by steps the daily run already has. The log is only ever
added to, and the receipts check fails if a line in it changes.

First reading of `--closing`, through 12-22: the market does not yet agree with our
picks. After we took a price it moved for us on 26 lane-ticket legs and against on 29,
38 and 52 for MODEL, 5 and 7 for BANKER.

### EDGE's test is easy to pass by luck

EDGE needs 10 settled legs and an observed edge that clears 2 %. If the market price
were exactly right everywhere, so no lane had any edge, about 7 of the 20
lane/markets with enough legs would still pass (2,000 simulations of the 888 settled
model-side legs, each cell judged at its median price). 8 pass now. EDGE's early
tickets therefore test the leads; passing the bar is not evidence for them.

### The Bullion record is not what was bet

The card replays every day under the current rules. Three rule changes on 2026-12-14
therefore changed the tickets of 9-13 December after the fact:

| Through 2026-12-22 | Card's RECORD | As placed |
|---|---|---|
| MODEL | 80 tickets, 22 won, -3.5 % flat, +3.2u | **91 tickets, 20 won, -20.7 % flat, -18.0u** |
| BANKER | 13 tickets, 8 won, +29.9 % flat, +12.8u | **19 tickets, 10 won, +14.4 % flat, +4.6u** |

From 14 December on, every published card is rebuilt ticket for ticket. The card now
prints an AS PLACED line wherever the two differ. The old days were read back from the
published cards, so their settings are blank. RECORD, banks and stakes are unchanged.
The card returns quoted elsewhere in this report are the RECORD kind.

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
same function and should be re-run before they are quoted. That fault never
reached lane returns; fault 7 did.
