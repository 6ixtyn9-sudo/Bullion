# Market menu · the 22nd's third item

*Written 2026-12-20. Read at the 22nd alongside the staking remit
(`reports/clv_capture_2026-12-17.md`) and the EDGE item
(`reports/edge_card_2026-12-20.md`).*

This is a register, not a proposal. It exists because "Bullion needs more markets"
has been a slogan, and the difference between a slogan and a decision is a count.

Every number below is printed by:

```
python3 scripts/replay_harness.py --menu
```

from `localdata/_probes/espn_probe_latest.json` (captured **2026-12-20T05:16:19Z**).
Read it as four columns in the order the shortcoming bites: **read → named →
classified → payable**. A lane can fail at any of the four, and knowing which one
is the whole point — a lane whose book nobody read needs no parser, and a lane
whose market names the classifier cannot place needs no model.

## The reading

```
[MENU] the book's menu per lane · probe 2026-12-20T05:16:19Z
  read → named → classified → payable: a lane can fail at any of the four
  lane           boards    pages  named  families  unmapped  payable
  cfb                 9        -      0         0         0        0
  eng.1               8     3/63      2         2         0        0
  esp.1               8     3/44     21        11         0        1
  fra.1               0        -      0         0         0        0
  ger.1               8     3/49      3         2         0        0
  ita.1               8     3/51      2         2         0        0
  nba                 9     3/40      3         2         2        0
  ncaa_m              9        -      0         0         0        0
  ncaa_w              9        -      0         0         0        0
  nfl                 9     3/75      7         1         7        0
  nhl                 9     3/22     14         4        10        0
  uefa.champions      0        -      0         0         0        0
  wnba                0        -      0         0         0        0

[UNMAPPED] market names the classifier cannot place — the first shortcoming
  nba        Total Points(57), Total Rebounds(6)
  nfl        Total Carries (incl. overtime)(20), Total Pass Completions (incl. overtime)(8), Total Passing Touchdowns (incl. overtime)(8), Total Passing Yards (incl. overtime)(8), Total Receiving Yards (incl. overtime)(12), Total Receptions (incl. overtime)(6) +1 more
  nhl        1st Period Moneyline(5), 1st Period Spread(2), 1st Period Total Goals(2), 2nd Period Moneyline(3), 2nd Period Spread(2), 2nd Period Total Goals(2) +4 more

[FAMILIES] quoted on any lane, against the gate that blocks it
  family                 lanes  parsed  graded  priced  example label
  btts                       1     yes     yes     yes  Both Teams To Score, Both Teams to Score - 1st Half
  btts_2h                    1      no      no      no  Both Teams to Score - 2nd Half
  clean_sheet                1      no     yes     yes  Team Clean Sheet
  corners                    1      no      no      no  Corners - Handicap, First Corner
  correct_score              1      no     yes     yes  Correct Score
  double_chance              1      no     yes     yes  Double Chance
  first_half_total           1      no      no      no  1st Half Moneyline, 1st Half Total
  goalscorer                 5      no      no      no  First Goalscorer, Last Goalscorer
  odd_even                   1      no     yes     yes  Total Goals - Odd/Even
  player_prop                2      no      no      no  Total Assists
  team_total                 2      no     yes     yes  1st Half Team Total Goals, Team Total Corners
  unclassified               7      no      no      no  1st Period Moneyline, 1st Period Spread
  1 of 12 quoted families are payable today (btts)
```

*The capture predates the two token fixes below, so its `btts` row still lists a
first-half label and its `esp.1` column still shows one unmapped name. Tonight's
capture re-reads both; the register keeps the old numbers because they are what the
22nd would have been shown without them.*

## What it says

**1. Read.** Every board with pages was read three deep. The books offered, in the
same capture: nfl 75 pages, eng.1 63, ita.1 51, ger.1 49, esp.1 44, nba 40, nhl 22.
So the vault is reading roughly 4–7 % of each prop board and calling the first
three pages "the menu". `cfb`, `ncaa_m` and `ncaa_w` have **no prop board in the
capture at all** — that is a capture fact, not a market fact.

**2. Named.** The books do print a menu: 21 distinct market names on esp.1, 14 on
nhl, 7 on nfl, 3 on nba. This is not a feed that only speaks three markets.

**3. Classified.** Twelve gate families appear across the whole capture. Ten of the
NHL's fourteen names and all seven of the NFL's are `unclassified` — the classifier
has no token for a period market or a player prop, so they never reach a gate.

**4. Payable.** One of twelve quoted families can be bet today: `btts`, on esp.1
only, and only when the prop board ships a side label (it does not, yet —
`labelled_quotes` is empty).

## The three defects this measurement exposed

| # | defect | state |
|---|---|---|
| 1 | `Both Teams to Score - 1st Half` classified as **`btts`** — a *payable* family, so a first-half price could be graded against a full game. Nothing leaks today only because `labelled_quotes` is empty; it is a loaded gun directly behind the parser that is closest to shipping. | **closed at source** 2026-12-20 (token order; `btts_1h`) |
| 2 | `Half Time or Full Time` left `unclassified` while the `ht_ft` gate sat in the registry waiting for it — the token list had the slash form only. | **closed at source** 2026-12-20 |
| 3 | NHL period markets (1st/2nd/3rd × moneyline/spread/total, 10 names, on 7 of 9 boards) have **no family, no grader and no model**. Period scorelines *are* captured and validated (`espn.py:483`), and the NHL engine fits home/away goal rates, so the data exists and the arithmetic does not. | **open — a 22nd decision** |

## What the 22nd has to decide

| # | item | what closing it needs | what admission additionally needs |
|---|---|---|---|
| A | **Depth** — read the boards that are quoted | a page budget worth the runtime (`prop_board_sweep` is serial, ~200 pages × 56 boards will not fit the 25-minute tick); tonight's 22:15Z run is the first measurement of whether deep pages carry *labelled* prices at all | nothing — capture is not admission |
| B | **Soccer tier A** — 7 families the model already prices (`double_chance`, `draw_no_bet`, `correct_score`, `team_total`, `odd_even`, `asian_handicap`, +`btts`) | a quote parser + market entries | 10 settled clean picks and 8 calibration pairs over 4+ fixtures **per family per lane** (`tickets.py`) |
| C | **NHL periods** — the biggest board in the vault | a token, a family, a grader, and a pre-registered period-scoring assumption | as B, plus the assumption itself has to survive its own read |
| D | **Player props** (nfl 7 names, nba 3) | a per-player model that does not exist | out of scope before January |

The ordering is not a preference, it is a cost ordering. **A costs capture budget;
B costs a parser; C costs a model assumption; D costs a model.**

## Proposed sequencing

- **20 Dec (done)** — parity comparator canonicalised. Every tick from 12:16Z had
  been red on `MISMATCH 2026-12-20 nhl`, which was the same three positions at the
  same prices in a different order: the writer publishes money-first, the rebuild
  ranks by edge. Receipts are write-once, so the comparison moved, not the data.
  The fix keeps the disagreement visible as a counted `reordered` rather than
  passing it silently.
- **Tonight (22:15Z)** — deep capture. Measurement only; it decides whether A is
  even worth spending on.
- **21 Dec** — parser in **quarantine**: write parsed families into a receipt field
  that `load_pool` does not read (`load_pool` reads `day.candidate_pool`), so the
  freeze holds and the 22nd arrives with the parser built rather than with a task.
- **22 Dec** — decide A/B/C/D individually. Nothing admits itself.
- **January** — the first pick carrying a new family lands ~2 weeks after that
  family's own warm-up starts, and the admitted set stays frozen through the pooled
  read so the read compares like with like.

## What none of this licenses

Not more bets. Not a wider bar. Not a moved default. The EDGE arithmetic is
unchanged by anything in this document: **+3.34 pp** of shrunk cell edge required,
**+0.77 pp** the best cell measured, and twenty new families would divide the same
fixtures across more cells, not fewer.

## Reproduce

```
python3 scripts/replay_harness.py --menu
python3 scripts/replay_harness.py --surface     # 58 families, 5 tradable, and the gate on each
python3 scripts/bullion_autobet.py --bar-sweep  # what the card does with the bar it has
```
