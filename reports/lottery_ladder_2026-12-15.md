# The lottery ladder — evidence record, 2026-12-15

**Status:** measurement only. No lane, rule, stake or constant was changed. This records a
correction to an earlier reading of the pool, and one pre-registration. Figures are computed
from `origin/main@077b100` `localdata/` (receipts 2026-12-09 → 2026-12-14).

## 1. The question

Can a 10× → 1,000,000× ladder, built from the frozen pool's claimed-edge band, be staked?

## 2. Ladder arithmetic (unchanged by this record)

At the `{moneyline,total} × [+2%,+6%)` cell's median price **1.9259**, the rungs need
**4 / 8 / 11 / 15 / 18 / 22** legs and pay 13.8× / 189× / 1,352× / 18,600× / 132,864× /
1,827,857×. Break-even is **51.92%** per leg. The growth-optimal stake collapses from
**6.3%** of bank at 10× to **1.6e-5** at 1,000,000×; the system's 8.33% reference stake is
~5,200× Kelly at the top rung and is **growth-negative at every rung ≥ 100×** even granting
the in-sample edge.

## 3. The correction: the raw pool's −4.9% is the bookmaker's margin

Measured on all **1,328** graded pool rows: 47.9% hit, flat **−4.93%**.

Those rows sit in **636** `(lane, game, market)` slots, of which **580 hold exactly two rows —
both sides of the same market**. Across the **506** opposed pairs the mean overround is
**+4.92%**, which predicts a both-sides bet returning about **−4.7%**. The pool measures
**−4.93%**.

So the raw pool's return is the vig, not the model's error. `tickets._settled_pick_rows`
states this in its docstring and filters for exactly this reason: *"candidate_pool
deliberately contains both sides of every market, so feeding the whole pool to roi_band
measures the bookmaker's vig (about −4.5%)..."*

**Withdrawn:** every population base rate derived from the raw pool, including "the pool loses
5%" and "1,328 legs demonstrate no edge anywhere in either direction". Both described a
population that never measured the model.

## 4. Graded as the system grades

`tickets._settled_pick_rows` with defaults — model-favoured side only, one row per
game-and-market, receipt price band, claimed-edge cap:

| pool | n | hit | flat return | t |
|---|---|---|---|---|
| totals, all bands | 99 | 56.6% | **+7.38%** | +0.77 |
| all markets × [+2%,+6%) | 109 | 57.8% | **+8.17%** | +0.89 |
| {ML, total} × [+2%,+6%) | 67 | 59.7% | **+13.13%** | +1.09 |
| **all 313 picks** | 313 | — | **+1.82%** (+5.7u) | +0.34 |

Every figure is in-sample and small. The graded cell is **weaker than the raw one** (t 1.43 →
1.09), so the noise finding below strengthens.

## 5. Selection noise

The cell was chosen after reading the 24-cell band × market grid. Under fair pricing, the best
of 24 measured cells reaches **t ≥ 1.43 in 82.2%** of simulated grids, with a noise-max median
of t = 1.88 — above the observation. The cell's edge is consistent with best-of-24 selection.
On the graded population the same audit is a **floor**, since the graded t is lower still.

## 6. Chain, not ticket

The 15/18/22-leg rungs cannot be built as single-day parlays from a 10.2-leg/day pool. As
roll-over chains they complete at 6.7e-5 tickets/day at the top rung — median 28.4 years, mean
40.9 years, at the in-sample edge. Rungs ≥ 10,000× are **chain-only**; no book accepts a leg
added to a frozen ticket tomorrow.

## 7. Verdicts

10× and 100× are break-even lotteries, playable only at Kelly-sized stakes. 1,000× is the same,
thinner. 10,000× is break-even at Kelly under the optimistic read only. 100,000× and
1,000,000× are negative-EV at any stake a human would choose. **Nothing here is staked.**

## 8. What 2026-12-22 is, and is not

It is **not** a test date. On the graded population no pool reaches N = 400 before January —
P1 accrues ~16.5 picks/day and arrives ≈ 2027-01-03.

It is the date to adopt this correction **before new data**: zero legs have settled since
2026-12-14, so this is still pre-registration, not a moved goalpost.

What will be measured thereafter: the three pools above, on `_settled_pick_rows` output only,
through the instrument the repo already runs — `tickets.roi_band` per market feeding
`prior_roi_not_positive`, which blocks and unblocks a market on its own record, recency-weighted
and shrunk, dropping pushes. No new constants, no parallel verdict logic.

## 9. Withdrawn: the standalone monitor

A separate verdict script was drafted and is **not merged**. Three reasons, in order of
severity: its frozen constants described the two-sided (vig) population; it was redundant with
the gate, which already turns a market red or green; and it fixed its break-even at
`1/median(price)` where the zero-edge hit rate is `mean(1/price)` — 1.87 points apart on the
cell's prices, enough to retire a healthy pool about once in eight.
