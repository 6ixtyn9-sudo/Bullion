# Evidence pack for reading-only review

Generated from commit `4b5a04213d7b0e529822abcae92de21f912e5afc`, compared with `24e6ada0e3407de3ef5112c65f80d36b70dc20e8`. Command output is unedited, except that the per-lane `receipts=` inventory lines are removed. **This output was produced by the project's side, not by the reviewer.**

## Command output

### `python3 scripts/replay_harness.py --parity`

````text
REPLAY INVENTORY (all dates, all lanes) — 90 receipt-days across 12 active lane(s)

[PARITY] checked=90 matched=90 mismatched=0 vacuous=False
  2 receipt(s) matched only once position order was ignored: the writer publishes money-first, the rebuild ranks by edge. Same positions, same prices — a presentation difference, not a price one.
  DECLINED 2026-12-09 nhl: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-10 ncaa_m: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-11 ncaa_m: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-12 ncaa_m: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-13 ncaa_m: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-13 nhl: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-14 nfl: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-15 nba: no_position_covers_the_siblings_it_would_share_the_day_with (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-15 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-15 nhl: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-16 cfb: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-16 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-16 nhl: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-17 nba: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-17 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-17 nfl: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-17 nhl: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-18 ger.1: no_position_may_carry_a_stake (a rebuild would have made 3 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-18 ita.1: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-18 nba: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-18 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-18 nhl: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-19 eng.1: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-19 nba: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-19 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-19 nhl: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-20 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-21 eng.1: no_position_covers_the_siblings_it_would_share_the_day_with (a rebuild would have made 2 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-21 esp.1: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-21 nba: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-21 ncaa_m: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-21 nfl: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-22 nba: no qualifying pre-tip ticket at cutoff (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)
  DECLINED 2026-12-22 ncaa_m: no_position_may_carry_a_stake (a rebuild would have made 0 position(s); declining is a decision, not a price mismatch)

[REPLAY] live mode=per-league settled_days=54 pending=0 no_ticket=36 sample >= 30 settled bet-days
  Record: 45W-57L-0P ( 44.1%)  Flat: +31.36u / 102u ( +30.7%)
  Wealth: bank=131.4 vault=0.0 total=131.4 peak=132.4 maxDD=-8.4%
  Growth: mean_log_g=+0.0051/day
  Note: paper replay only; not a forecast of future returns
sample >= 30 settled bet-days | paper replay only; not a forecast of future returns
````

### `python3 scripts/replay_harness.py --bank-check`

````text
REPLAY INVENTORY (all dates, all lanes) — 90 receipt-days across 12 active lane(s)

[BANKS] real = the published ledger; settled = the receipts' own stakes graded here; today = today's staking rule on every date
  lane             bets     real   bets  settled  match  stake rule   bets    today  worst drop
  cfb                 8    81.13      8    81.13    yes         5/5      8    81.13      -38.1%
  eng.1               5   159.69      5   159.69    yes         1/1      5   152.71      -16.7%
  esp.1              10   361.55     10   361.55    yes         2/2     10   226.56        0.0%
  fra.1               6   117.81      6   117.81    yes         0/0      6   103.22      -16.7%
  ger.1               8    84.03      8    84.03    yes         2/2      8    91.14      -30.0%
  ita.1               9   179.72      9   179.72    yes         2/2      9   136.11       -8.3%
  nba                20   228.35     20   228.35    yes         2/2     20   228.35      -25.0%
  ncaa_m              4    90.18      4    90.18    yes         0/0      4    91.63      -25.0%
  ncaa_w              9    72.18      9    72.18    yes         2/2      9    60.95      -43.8%
  nfl                10    83.40     10    83.40    yes         2/2     10    83.40      -31.2%
  nhl                10   102.75     10   102.75    yes         3/3     10   125.59      -31.2%
  uefa.champions      3   104.04      3   104.04    yes         0/0      3   103.86        0.0%

[BANKS] every lane matches
````

### `python3 scripts/replay_harness.py --lane-sweep`

````text
REPLAY INVENTORY (all dates, all lanes) — 90 receipt-days across 12 active lane(s)

[LANE SWEEP] return per 1u ticket, 29 settings tried one at a time in each lane; 5+ settled tickets to be ranked
  cfb             as it runs today               8 bets   2 won    -1.42u   -17.7%
                  no singles                     5 bets   2 won    +1.58u   +31.7%
                  sibling rule on every date     5 bets   2 won    +1.58u   +31.7%
                  1 ticket a day                 6 bets   2 won    +0.58u    +9.7%
  eng.1           as it runs today               5 bets   3 won    +6.62u  +132.3%
                  2 tickets a day                6 bets   4 won    +8.02u  +133.6%
                  sibling rule off               7 bets   4 won    +7.02u  +100.2%
                  leg EV to 10%                  5 bets   2 won    +2.96u   +59.3%
  esp.1           as it runs today              10 bets   8 won   +10.92u  +109.2%
                  no singles                     6 bets   5 won    +9.71u  +161.9%
                  sibling rule on every date     6 bets   5 won    +9.71u  +161.9%
                  leg EV above 0%                7 bets   6 won    +8.97u  +128.1%
  fra.1           as it runs today               6 bets   3 won    +0.73u   +12.1%
                  2 tickets a day                5 bets   3 won    +1.73u   +34.6%
                  3 legs only                    5 bets   2 won    -1.13u   -22.6%
                  leg odds from 1.60             5 bets   2 won    -1.13u   -22.6%
  ger.1           as it runs today               8 bets   3 won    -0.61u    -7.6%
                  leg EV to 5%                   5 bets   4 won    +5.64u  +112.8%
                  leg EV to 10%                  7 bets   4 won    +3.64u   +52.0%
                  leg odds to 2.00               7 bets   4 won    +2.63u   +37.5%
  ita.1           as it runs today               9 bets   5 won    +4.18u   +46.5%
                  ticket odds to 3.00            6 bets   5 won    +7.18u  +119.7%
                  leg EV above 2%                5 bets   4 won    +5.88u  +117.6%
                  leg EV above 4%                5 bets   4 won    +4.76u   +95.2%
  nba             as it runs today              20 bets  10 won   +12.48u   +62.4%
                  2 tickets a day               14 bets   8 won   +12.70u   +90.7%
                  no singles                    17 bets   8 won   +11.52u   +67.7%
                  ticket odds to 8.00           19 bets   9 won   +12.25u   +64.5%
  ncaa_m          as it runs today               4 bets   1 won    -0.34u    -8.5%
                  rank by barbell                5 bets   3 won    +4.33u   +86.7%
                  rank by price blend            5 bets   3 won    +4.29u   +85.7%
                  dial off                      25 bets   4 won   -10.13u   -40.5%
  ncaa_w          as it runs today               9 bets   2 won    -4.90u   -54.5%
                  leg EV to 5%                   5 bets   3 won    +4.62u   +92.5%
                  leg EV to 10%                  7 bets   3 won    +2.67u   +38.2%
                  no spread                      5 bets   3 won    +1.45u   +28.9%
  nfl             as it runs today              10 bets   3 won    -1.10u   -11.0%
                  no spread                      9 bets   4 won    +3.29u   +36.5%
                  leg EV above 2%                7 bets   3 won    +1.90u   +27.2%
                  3 legs only                    6 bets   2 won    +0.92u   +15.3%
  nhl             as it runs today              10 bets   4 won    +4.34u   +43.4%
                  leg odds from 1.80             8 bets   4 won    +8.22u  +102.7%
                  leg EV to 5%                   6 bets   3 won    +4.99u   +83.2%
                  sibling rule on every date     8 bets   4 won    +6.34u   +79.3%
  uefa.champions  as it runs today               3 bets   1 won    +0.46u   +15.5%
                  no other setting has 5 settled tickets

  all lanes pooled
                  trailing-book legs out        41 bets  24 won   +27.10u   +66.1%
                  no spread                     80 bets  38 won   +37.70u   +47.1%
                  cold-start legs out            7 bets   3 won    +3.21u   +45.8%
                  2 tickets a day               83 bets  40 won   +35.94u   +43.3%
                  sibling rule on every date    77 bets  32 won   +30.77u   +40.0%
                  leg EV above 0%               85 bets  39 won   +32.88u   +38.7%
                  leg EV above 2%               72 bets  33 won   +26.31u   +36.5%
                  no singles                    81 bets  33 won   +29.37u   +36.3%
                  ticket odds to 8.00          101 bets  45 won   +34.77u   +34.4%
                  leg odds from 1.40           104 bets  46 won   +33.69u   +32.4%
                  1 ticket a day                54 bets  25 won   +16.70u   +30.9%
                  as it runs today             102 bets  45 won   +31.36u   +30.7%
                  leg odds from 1.60           101 bets  43 won   +30.92u   +30.6%
                  ticket odds to 4.00           97 bets  45 won   +29.37u   +30.3%
                  sibling rule off             106 bets  47 won   +31.45u   +29.7%
                  2 legs only                  102 bets  45 won   +29.93u   +29.3%
                  leg EV to 5%                  71 bets  32 won   +20.43u   +28.8%
                  leg odds from 1.80            83 bets  32 won   +23.59u   +28.4%
                  leg EV to 10%                 92 bets  40 won   +25.65u   +27.9%
                  leg odds to 2.50             101 bets  44 won   +27.59u   +27.3%
                  leg EV above 4%               64 bets  27 won   +15.16u   +23.7%
                  no moneyline                  91 bets  37 won   +17.90u   +19.7%
                  3 legs only                   68 bets  28 won   +12.69u   +18.7%
                  leg odds to 2.00              93 bets  39 won   +13.61u   +14.6%
                  ticket odds to 3.00           75 bets  35 won    +8.39u   +11.2%
                  dial off                     135 bets  50 won   +14.67u   +10.9%
                  leg EV above 6%               56 bets  22 won    +5.20u    +9.3%
                  rank by barbell              107 bets  43 won    +4.11u    +3.8%
                  rank by price blend          105 bets  44 won    +0.53u    +0.5%
                  no total                      80 bets  27 won    -5.71u    -7.1%

  does picking each lane's best setting so far work on the next day?
                  best so far                   35 bets  13 won    +5.75u   +16.4%
                  as it runs today              40 bets  18 won   +17.02u   +42.6%
  9 day(s) differed; the best of many settings on a few tickets is expected to look good; the forward test is the evidence
````

### `python3 scripts/replay_harness.py --ev-floors --stake-frac 0.04`

````text
REPLAY INVENTORY (all dates, all lanes) — 90 receipt-days across 12 active lane(s)

[EV FLOORS] every leg must be above the floor; growth per day at 4%, paired by day with the surface as it runs today
  surface                           floor  tickets  won     flat      ROI   d log g                95% CI  p better
  lanes                              none      102   45   +31.36   +30.7%  +0.00000                     -         -
  lanes                                0%       85   39   +32.88   +38.7%  +0.00041    [-0.0023, +0.0032]     61.3%
  lanes                                2%       72   33   +26.31   +36.5%  -0.00107    [-0.0058, +0.0037]     32.6%
  lanes                                4%       64   27   +15.16   +23.7%  -0.00378    [-0.0089, +0.0010]      5.9%
  lanes                                6%       56   22    +5.20    +9.3%  -0.00619    [-0.0121, -0.0008]      1.5%
  lanes                                8%       50   20    +9.18   +18.4%  -0.00517    [-0.0121, +0.0017]      7.8%
  lanes                               10%       33   13    +3.46   +10.5%  -0.00649    [-0.0135, +0.0003]      3.0%
  lanes, trailing-book legs out      none       41   24   +27.10   +66.1%  -0.00076    [-0.0072, +0.0058]     41.1%
  lanes, trailing-book legs out        0%       31   20   +29.91   +96.5%  -0.00006    [-0.0066, +0.0067]     50.4%
  lanes, trailing-book legs out        2%       25   16   +24.08   +96.3%  -0.00141    [-0.0088, +0.0059]     36.2%
  lanes, trailing-book legs out        4%       22   14   +17.63   +80.1%  -0.00299    [-0.0103, +0.0042]     19.9%
  lanes, trailing-book legs out        6%       19   11    +8.21   +43.2%  -0.00525    [-0.0129, +0.0024]      8.9%
  lanes, trailing-book legs out        8%       18    9    +4.17   +23.2%  -0.00624    [-0.0142, +0.0016]      5.7%
  lanes, trailing-book legs out       10%       11    6    +3.10   +28.2%  -0.00649    [-0.0145, +0.0013]      5.7%
  edge                                 2%       20   11    +0.78    +3.9%  +0.00000                     -         -
  edge                                 0%       23    8    -6.28   -27.3%  -0.00113    [-0.0034, +0.0000]      0.0%
  edge                                 4%       20   11    +0.78    +3.9%  +0.00000                     -         -
  edge                                 6%       20   11    +0.78    +3.9%  +0.00000                     -         -
  edge                                 8%       20   11    +0.78    +3.9%  +0.00000                     -         -
  edge                                10%       20   11    +0.78    +3.9%  +0.00000                     -         -
  model                              none       80   22    -2.77    -3.5%  +0.00000                     -         -
  model                                0%       62   15   -10.65   -17.2%  -0.00102    [-0.0062, +0.0033]     34.1%
  model                                2%       52   12   -12.36   -23.8%  -0.00298    [-0.0078, +0.0013]      9.8%
  model                                4%       43   11    -6.51   -15.1%  -0.00195    [-0.0078, +0.0030]     24.3%
  model                                6%       30    9    -2.58    -8.6%  -0.00015    [-0.0069, +0.0063]     47.3%
  model                                8%       22    7    -0.03    -0.1%  -0.00008    [-0.0066, +0.0062]     48.7%
  model                               10%       10    2    -4.27   -42.7%  -0.00129    [-0.0078, +0.0046]     35.0%
  trailing-book legs: admitted although the book out-predicts the model; EDGE is its current rule on every date
  paper replay; the best of many floors is a lead, not a finding
````

### `python3 scripts/replay_harness.py --closing`

````text
REPLAY INVENTORY (all dates, all lanes) — 90 receipt-days across 12 active lane(s)

[CLOSING] no closing odds on file yet: scripts/clv_report.py writes localdata/_closing/ in the daily run
````

### `python3 scripts/bullion_autobet.py --bar-sweep`

````text
BAR SWEEP · edge · bar = a x min_ev · per-day profit, flat 1u · 2026-12-09..2026-12-22 (14 dates) · anchor min_ev +0.020 · EDGE's current rule applied from 2026-12-09

  min_ev  tickets  settled  legs    hit  days    units  mean/day             95% CI   MDE80  verdict
  +0.020       20       20    20  55.0%     7   +0.783    +0.112     [-0.82, +1.00]    1.32  NULL
  +0.010       23       23    29  48.3%     7   -6.279    -0.897     [-2.55, +0.49]    2.22  NULL
  +0.005       23       23    29  48.3%     7   -6.279    -0.897     [-2.55, +0.49]    2.22  NULL
  +0.000       23       23    29  48.3%     7   -6.279    -0.897     [-2.55, +0.49]    2.22  NULL
  -0.020       39       39    47  42.6%     8  -14.252    -1.781     [-3.21, -0.49]    1.96  LOW SAMPLE
  -0.030       63       63    72  40.3%    10  -22.849    -2.285     [-3.52, -1.05]    1.79  LOW SAMPLE
  -0.040       72       72    82  43.9%    11  -18.450    -1.677     [-2.98, -0.32]    1.92  LOW SAMPLE
  -0.050       72       72    82  43.9%    11  -18.450    -1.677     [-2.98, -0.32]    1.92  LOW SAMPLE

No paired test: every arm is measured against zero, not against the production arm.
CANDIDATE needs a day-clustered interval above 0 and 30 days staked (LOW SAMPLE until then); an arm that bets nothing is NO EVIDENCE, not a null result.
````

### `python3 scripts/bullion_autobet.py`

````text
BULLION AUTO TICKETS · 2026-12-22
=================================

EDGE · only legs whose lane/market has proven an edge over the market; otherwise no bet
  midday · no bet — nothing frozen by 10:00 UTC was still to tip
  afternoon · no bet — nothing frozen by 15:00 UTC was still to tip
  prime · no bet — nothing proven yet
  evening · no bet — nothing proven yet
  night · no bet — nothing proven yet
  late · no bet — nothing proven yet
  RECORD  14 days · no tickets · bank 100.000u

MODEL · the model's most confident calls, tempered by each lane/market's realised edge, one per game, up to 5 legs, combined odds ≤ 5.00
  midday · no bet — nothing frozen by 10:00 UTC was still to tip
  afternoon · no bet — nothing frozen by 15:00 UTC was still to tip
  prime #1 · 2 legs @ 3.661 · p=31.1% · cv +0.14 · 1.390u · RESULT ❌ LOST -1.390u
  cfb     Georgia Southern Eagles vs Toledo Rockets            SPREAD +10.5 AWAY   @1.926  p=55.4% mkt=49.6%  DraftKings  · ✅ WIN
  ncaa_m  Sacramento State Hornets vs Pacific Tigers           TOTAL +145.5 UNDER  @1.901  p=56.2% mkt=50.2%  DraftKings  · ❌ LOSS
  prime #2 · 2 legs @ 4.677 · p=22.7% · cv +0.06 · 1.390u · RESULT ✅ WON +5.112u
  ncaa_m  TCU Horned Frogs vs Houston Christian Huskies        TOTAL +147.5 OVER   @1.909  p=55.4% mkt=50.0%  DraftKings  · ✅ WIN
  cfb     Miami (OH) RedHawks vs Delaware Blue Hens            MONEYLINE HOME      @2.450  p=41.1% mkt=39.1%  DraftKings  · ✅ WIN
  prime #3 · 2 legs @ 3.583 · p=22.1% · cv -0.21 · 1.390u · RESULT ✅ WON +3.591u
  ncaa_m  Michigan State Spartans vs Oakland Golden Grizzlies  TOTAL +145.5 OVER   @1.893  p=55.2% mkt=50.4%  DraftKings  · ✅ WIN
  cfb     Washington Huskies vs Arizona State Sun Devils       SPREAD -9.5 HOME    @1.893  p=40.0% mkt=50.4%  DraftKings  · ✅ WIN
  evening · no bet — no qualifying eligible pick left
  night · no bet — no qualifying eligible pick left
  late #1 · 2 legs @ 3.168 · p=37.4% · cv +0.18 · 2.085u · RESULT ❌ LOST -2.085u
  nhl     Minnesota Wild vs Los Angeles Kings                  SPREAD +1.5 AWAY    @1.645  p=69.6% mkt=58.3%  DraftKings  · ✅ WIN
  ncaa_m  San José State Spartans vs UC San Diego Tritons      TOTAL +150.5 OVER   @1.926  p=53.6% mkt=49.6%  DraftKings  · ❌ LOSS
  late #2 · 2 legs @ 2.822 · p=40.9% · cv +0.16 · 2.085u · RESULT ❌ LOST -2.085u
  nhl     Seattle Kraken vs San Jose Sharks                    SPREAD +1.5 HOME    @1.459  p=78.3% mkt=65.7%  DraftKings  · ❌ LOSS
  ncaa_m  Valparaiso Beacons vs Evansville Purple Aces         TOTAL +149.5 OVER   @1.935  p=52.3% mkt=49.4%  DraftKings  · ✅ WIN
  RECORD  14 days · 80 tickets · 22 won, 58 lost, 0 open · bank 103.232u
  AS PLACED  91 tickets · 20 won, 71 lost, 0 open · -17.986u staked as printed at the time · RECORD above replays every day under today's rules

BANKER · a market baseline, not a model: favourites at 60%+ market chance, 3 per ticket, expected to lose the vig
  midday · no bet — nothing frozen by 10:00 UTC was still to tip
  afternoon · no bet — nothing frozen by 15:00 UTC was still to tip
  prime · no bet — no favourite at 60%+ left
  evening · no bet — no favourite at 60%+ left
  night · no bet — no favourite at 60%+ left
  late · no bet — no favourite at 60%+ left
  RECORD  14 days · 13 tickets · 8 won, 5 lost, 0 open · bank 112.817u
  AS PLACED  19 tickets · 10 won, 9 lost, 0 open · +4.609u staked as printed at the time · RECORD above replays every day under today's rules

CLOSEST TO PROVING AN EDGE
  eng.1 / spread           6 games  hit 60.0% vs market 50.5% ±20.4   ~245 games to go
  nba / moneyline         48 games  hit 59.7% vs market 53.6% ±7.2   ~552 games to go
  ger.1 / spread          18 games  hit 56.7% vs market 50.6% ±11.8   ~594 games to go

TODAY    218 eligible leg(s): odds ≥ 1.30, claimed value ≤ 15% · edge bar 2.0% (a = 1.02) · τ 4.0 pts is a stated prior (cells so far say ≈0.0)
RULES    6 freezes a day, 10:00 UTC, 15:00 UTC, 18:00 UTC, 23:00 UTC, 23:30 UTC and 00:00 UTC next day: each card places up to 3 paper tickets per freeze from legs frozen by then and still to tip; singles allowed, one game per ticket, cards picking in order EDGE → MODEL → BANKER · this file is re-composed at every tick; a placed ticket never changes, its result does
STAKING  daily_pct 25% of bank per day, locked per freeze (budget 4.17% per freeze split among its tickets); a placed bet never changes when later freezes add tickets
````

## Report under review: `reports/observation_period_2026-12-23.md`

````markdown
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
| Lane stake, 25 % or 4 % | the 12 lane banks: 1,484.7 from 1,200 at 25 %, 1,242.4 at 4 %; worst fall in one lane 44 % against 8 % | `--bank-check`; `--stake-mode daily_pct --stake-frac 0.04 --lane …` |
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
| Best setting so far | 35 | 13 | +5.8u | +16.4% |
| No change | 40 | 18 | +17.0u | +42.6% |

Requiring 3, 4, 6 or 8 tickets instead of 5 gives the same answer. **No lane has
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
| Opening and closing odds and final line for every priced leg | `localdata/_closing/` | **new**; it covered lane tickets only, 83 of MODEL's 169 legs and 1 of BANKER's 27 |

Both new files are written by steps the daily run already has. The first tick after
the merge starts filling in closing odds from 2026-12-09, five dates at a time. The
log is only ever added to, and the receipts check fails if a line in it changes.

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
````

## New file with line numbers: `src/bullion/placed.py`

````text
     1	"""Bullion card tickets as they were placed, written once.
     2	
     3	The card is recomposed from the lane receipts on every tick under the rules in
     4	force that day, so a rule change also changes the tickets of days already bet. On
     5	2026-12-14 three of them did: the card that had printed MODEL at 8 won, 31 lost
     6	printed 13 won, 21 lost a day later. This file is what a later reader can trust:
     7	one line per date and freeze, appended after the freeze and never edited.
     8	
     9	Each line carries the settings and the numbers behind every pick, so a ticket can
    10	be studied under the rules that chose it. Results are not stored: they are joined
    11	from the graded lane receipts when read.
    12	"""
    13	
    14	from __future__ import annotations
    15	
    16	import json
    17	from pathlib import Path
    18	from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
    19	
    20	LOG_NAME = "placed.jsonl"
    21	
    22	
    23	def log_path(localdata: Path) -> Path:
    24	    return Path(localdata) / "bullion" / LOG_NAME
    25	
    26	
    27	def read_log(localdata: Path) -> List[Dict[str, Any]]:
    28	    path = log_path(localdata)
    29	    if not path.exists():
    30	        return []
    31	    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    32	
    33	
    34	def append_log(localdata: Path, rows: Iterable[Dict[str, Any]]) -> int:
    35	    """Append the freezes not on file yet. A freeze already there is never replaced."""
    36	    seen = {(row["date"], row["freeze"]) for row in read_log(localdata)}
    37	    fresh = [row for row in rows if (row["date"], row["freeze"]) not in seen]
    38	    if fresh:
    39	        path = log_path(localdata)
    40	        path.parent.mkdir(parents=True, exist_ok=True)
    41	        with path.open("a", encoding="utf-8") as handle:
    42	            for row in fresh:
    43	                handle.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    44	    return len(fresh)
    45	
    46	
    47	def _settle(legs: Sequence[Dict[str, Any]], outcomes: Sequence[Optional[str]]) -> Optional[float]:
    48	    """Profit on one unit, or ``None`` while open. A pushed leg drops out."""
    49	    if any(outcome == "loss" for outcome in outcomes):
    50	        return -1.0
    51	    if not legs or any(outcome not in ("win", "push") for outcome in outcomes):
    52	        return None
    53	    odds = 1.0
    54	    for leg, outcome in zip(legs, outcomes):
    55	        if outcome == "win":
    56	            odds *= float(leg["price"])
    57	    return odds - 1.0
    58	
    59	
    60	def placed_tickets(log: Sequence[Dict[str, Any]], outcomes: Dict[Tuple[str, str], str]) -> List[Dict[str, Any]]:
    61	    """Every placed ticket with its result. ``outcomes`` is (date, forecast_id) -> grade."""
    62	    out: List[Dict[str, Any]] = []
    63	    for row in log:
    64	        for card, tickets in row["cards"].items():
    65	            for ticket in tickets:
    66	                legs = ticket["legs"]
    67	                flat = _settle(legs, [outcomes.get((row["date"], str(leg["forecast_id"]))) for leg in legs])
    68	                out.append({**ticket, "date": row["date"], "freeze": row["freeze"], "card": card, "flat": flat})
    69	    return out
    70	
    71	
    72	def card_totals(tickets: Sequence[Dict[str, Any]], card: str) -> Dict[str, Any]:
    73	    mine = [t for t in tickets if t["card"] == card]
    74	    done = [t for t in mine if t["flat"] is not None]
    75	    flat = sum(t["flat"] for t in done)
    76	    return {
    77	        "tickets": len(mine),
    78	        "won": sum(1 for t in done if t["flat"] > 0),
    79	        "lost": sum(1 for t in done if t["flat"] < 0),
    80	        "open": len(mine) - len(done),
    81	        "flat_profit": round(flat, 4),
    82	        "flat_roi": round(flat / len(done), 6) if done else None,
    83	        "units": round(sum(t["flat"] * float(t["stake"]) for t in done), 4),
    84	    }
````

## Code changes under review (unified diff, 10 lines of context)

````diff
diff --git a/scripts/bullion_autobet.py b/scripts/bullion_autobet.py
index f433dce..900db07 100644
--- a/scripts/bullion_autobet.py
+++ b/scripts/bullion_autobet.py
@@ -19,21 +19,22 @@ Selection (dynamic, walk-forward, nothing hard-coded):
   = mean(outcome - p_market) shrunk by its own SE: believed = mean * tau^2/(tau^2+se^2)
   with tau = EDGE_PRIOR_SD (4.0 pts). Each leg priced as p_adj = p_market + believed/100,
   ev = p_adj*price-1, qualifies when ev >= a*MIN_EV where a = clip(1 - GAIN*recent_ROI) over WINDOW.
   Ranked by ev (EDGE), by edge (MODEL), by p_market (BANKER). One per game,
   combined <= MAX_COMBINED, legs < MAX_LEGS, every leg frozen before earliest tip.
 
   Three cards so ledger can tell hypotheses apart:
     MODEL  top model confidence after subtracting the cell's realised edge, up to 5 legs
              (raw claimed edge before MODEL_FADE_FROM, so past receipts reproduce)
     BANKER 3 favourites market 60%+
-    EDGE   only legs clearing the bar; no bet until a cell has proven an edge (z>=3)
+    EDGE   legs whose cell's results so far, taken at face value, clear the bar after
+             the vig (EDGE_OBSERVED_FROM onward; before it, on the shrunk edge only)
 
   Six freezes a day: 10:00, 15:00, 18:00, 23:00, 23:30, 24:00 UTC (24 = 00:00 next day).
   At each freeze, from legs frozen by then and still to tip after it, each
   card places up to --tickets-per-freeze tickets (default 3, matches per-lane limit);
   no game on two tickets in a day. Early date
   like 2026-12-08 with ~9 pending legs re-composes as new freezes arrive.
 
 Usage:
   python3 scripts/bullion_autobet.py --localdata localdata
   python3 scripts/bullion_autobet.py --write --localdata localdata
@@ -56,20 +57,21 @@ from pathlib import Path
 from typing import Any, Callable, Container, Dict, List, Optional, Sequence, Tuple
 
 ROOT = Path(__file__).resolve().parents[1]
 sys.path.insert(0, str(ROOT / "src"))
 # ``bar_sweep`` borrows the repo's clustered bootstrap from the calibration trial;
 # a tick never calls it, but the import has to resolve when tests load this file
 # by path as well as when the tick runs it as a script.
 sys.path.insert(0, str(ROOT / "scripts"))
 
 from bullion.calibration import devig_probability  # noqa: E402
+from bullion.placed import append_log, card_totals, placed_tickets, read_log  # noqa: E402
 from bullion.replay import load_evidence  # noqa: E402
 from bullion.tickets import PAPER_BANK_UNITS, pick_line  # noqa: E402  (existing machinery, no new module)
 
 TICKET_DIR = "bullion"
 
 #: The European boards. Everything else in the vault is North American, so the
 #: split is worth counting: a soccer-heavy card means a soccer-heavy slate, and a
 #: reader deserves to see which of the two they are looking at.
 SOCCER_LEAGUES = frozenset({"eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "uefa.champions", "uefa.europa"})
 _VERDICT_Z = 3.0
@@ -100,20 +102,32 @@ def freezes_for(rule: "Rule") -> Tuple[Tuple[str, str], ...]:
     return tuple(sorted(merged, key=lambda item: float(getattr(rule, item[1]))))
 BANKER_MIN_P = 0.60
 # MODEL used to rank on raw claimed edge (p - p_market), which never looked at
 # results: a lane/market that kept losing kept getting picked as long as the
 # model stayed confident. From MODEL_FADE_FROM it ranks on the same shrunk
 # realised edge EDGE already uses, so a cell that has lost to the market has
 # its probability pulled down and its legs sink in the order.
 # Forward-only: dates before this keep the old ranking so every committed
 # receipt still reproduces and no already-placed ticket is rewritten.
 MODEL_FADE_FROM = "2026-12-14"
+# EDGE held its bar against the SHRUNK cell edge and placed no ticket in fourteen
+# dates: the best cell was at +1.44 pp against the ~3.3 pp the bar needs. From
+# EDGE_OBSERVED_FROM the same bar is applied to the edge as OBSERVED (unshrunk,
+# still _MIN_CELL_LEGS or more), so the card bets where a cell's results would beat
+# the vig if they held up. That is a lead, not a proof. Ranking stays on the shrunk
+# value, so a better-evidenced cell goes ahead of a small, noisy one.
+# Only the side the model prefers is measured, and only that side is bet. Lanes often
+# admit both sides of a game; averaged together they cancel (ncaa_m totals read
+# exactly 0.00 over 289 games), and the cell then says nothing about which to back.
+# Forward-only, like the fade: EDGE picks first, so an earlier date would also
+# change MODEL and BANKER tickets that are already placed.
+EDGE_OBSERVED_FROM = "2026-12-24"
 # Autobet paper bank — mirrors per-lane daily_pct 25% (src/bullion/tickets.py LIVE_STAKE_* )
 AUTOBET_STAKE_MODE = "daily_pct"
 AUTOBET_STAKE_FRAC = 0.25
 AUTOBET_STARTING_BANK = PAPER_BANK_UNITS
 
 
 class Rule:
     # class-level defaults so argparse can read Rule.min_ev etc without an instance
     min_ev: float = 0.02
     #: MODEL's own EV floor. 0.0 means "no floor": MODEL only orders legs, so a
@@ -146,21 +160,21 @@ class Rule:
     proven_lane_legs: int = 2
     tickets_per_freeze: int = 3
     allow_singles: bool = True
     midday_freeze_hour: int = 10
     afternoon_freeze_hour: int = 15
     prime_freeze_hour: int = 18
     evening_freeze_hour: int = 23
     night_freeze_hour: float = 23.5
     late_freeze_hour: int = 24
 
-    def __init__(self, min_ev: float = 0.02, model_min_ev: float = 0.0, edge_prior_sd: float = 4.0, gain: float = 2.0, a_min: float = 0.75, a_max: float = 1.5, window: int = 200, feedback_min: int = 30, max_legs: int = 5, max_combined: float = 5.0, min_leg_odds: float = 1.30, max_claimed_ev: float = 0.15, max_per_league: int = 1, proven_lane_legs: int = 2, ranking: Optional[str] = None, ranking_seed: int = 0, tickets_per_freeze: int = 3, allow_singles: bool = True, midday_freeze_hour: int = 10, afternoon_freeze_hour: int = 15, prime_freeze_hour: int = 18, evening_freeze_hour: int = 23, night_freeze_hour: float = 23.5, late_freeze_hour: int = 24, pre_evening_freeze_hour: Optional[float] = None, max_legs_per_lane_per_day: Optional[int] = None):
+    def __init__(self, min_ev: float = 0.02, model_min_ev: float = 0.0, edge_prior_sd: float = 4.0, gain: float = 2.0, a_min: float = 0.75, a_max: float = 1.5, window: int = 200, feedback_min: int = 30, max_legs: int = 5, max_combined: float = 5.0, min_leg_odds: float = 1.30, max_claimed_ev: float = 0.15, max_per_league: int = 1, proven_lane_legs: int = 2, ranking: Optional[str] = None, ranking_seed: int = 0, tickets_per_freeze: int = 3, allow_singles: bool = True, midday_freeze_hour: int = 10, afternoon_freeze_hour: int = 15, prime_freeze_hour: int = 18, evening_freeze_hour: int = 23, night_freeze_hour: float = 23.5, late_freeze_hour: int = 24, pre_evening_freeze_hour: Optional[float] = None, max_legs_per_lane_per_day: Optional[int] = None, edge_observed_from: Optional[str] = None):
         self.min_ev = min_ev
         self.model_min_ev = model_min_ev
         self.edge_prior_sd = edge_prior_sd
         self.gain = gain
         self.a_min = a_min
         self.a_max = a_max
         self.window = window
         self.feedback_min = feedback_min
         self.max_legs = max_legs
         self.max_combined = max_combined
@@ -177,55 +191,77 @@ class Rule:
         self.prime_freeze_hour = prime_freeze_hour
         self.evening_freeze_hour = evening_freeze_hour
         self.night_freeze_hour = night_freeze_hour
         self.late_freeze_hour = late_freeze_hour
         self.pre_evening_freeze_hour = pre_evening_freeze_hour
         # Off by default. The card already refuses two legs from one fixture on a
         # day (``used_games``), but nothing stops twelve legs from two lanes: on
         # 2026-12-19, 12 of 14 legs sat on nhl and ncaa_m. A lane cap is the same
         # reasoning one level up, and it costs diversification to buy it.
         self.max_legs_per_lane_per_day = max_legs_per_lane_per_day
+        #: First date of EDGE's observed-edge rule; ``None`` is the committed switch.
+        #: A replay sets it earlier to rehearse the rule on dates that predate it.
+        self.edge_observed_from = edge_observed_from
 
     def freeze_at(self, name: str, date: str) -> datetime:
         field = dict(freezes_for(self))[name]
         hrs = float(getattr(self, field))
         base = datetime.fromisoformat(date).replace(tzinfo=timezone.utc)
         # support half-hour freezes like 23.5 = 23:30
         whole = int(hrs)
         frac = hrs - whole
         return base + timedelta(hours=whole, minutes=int(round(frac*60)))
 
 
 class CellStat:
     def __init__(self, n: int, games: int, class_edge_pp: float, raw_class_edge_pp: float, raw_class_edge_se: float, raw_slope: float, market_p: float):
         self.n = n
         self.games = games
         self.class_edge_pp = class_edge_pp
         self.raw_class_edge_pp = raw_class_edge_pp
         self.raw_class_edge_se = raw_class_edge_se
         self.raw_slope = raw_slope
         self.market_p = market_p
+        #: The same cell on the model-preferred side only; ``None`` if it has none.
+        self.preferred: Optional["CellStat"] = None
 
     @property
     def lower_bound_pp(self) -> float:
         return self.raw_class_edge_pp - _VERDICT_Z * self.raw_class_edge_se
 
     @property
     def games_to_verdict(self) -> Optional[int]:
         if self.raw_class_edge_pp <= 0 or self.games < 2:
             return None
         sd_game = self.raw_class_edge_se * math.sqrt(self.games)
         need = (_VERDICT_Z * sd_game / self.raw_class_edge_pp) ** 2
         return max(0, math.ceil(need - 1e-9) - self.games)
 
 
+def model_prefers(leg: dict) -> bool:
+    """The model rates this side above the devigged market price."""
+    return leg["p"] > leg["p_market"]
+
+
+def preferred_stats(stats: Dict[Tuple[str, str], CellStat]) -> Dict[Tuple[str, str], CellStat]:
+    """Each cell's record on the model-preferred side: what EDGE reads and bets."""
+    return {key: stat.preferred for key, stat in stats.items() if stat.preferred is not None}
+
+
 def cell_stats(prior_legs: List[dict], prior_sd: float) -> Dict[Tuple[str, str], CellStat]:
+    stats = _cell_stats(prior_legs, prior_sd)
+    for key, stat in _cell_stats([leg for leg in prior_legs if model_prefers(leg)], prior_sd).items():
+        stats[key].preferred = stat
+    return stats
+
+
+def _cell_stats(prior_legs: List[dict], prior_sd: float) -> Dict[Tuple[str, str], CellStat]:
     groups: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
     for leg in prior_legs:
         if leg.get("grade") is not None:
             groups[(leg["league"], leg["market"])].append(leg)
     stats: Dict[Tuple[str, str], CellStat] = {}
     for key, legs in groups.items():
         n = len(legs)
         xs = [leg["edge"] for leg in legs]
         ys = [100.0 * (leg["grade"] - leg["p_market"]) for leg in legs]
         mean = sum(ys) / n
@@ -240,20 +276,31 @@ def cell_stats(prior_legs: List[dict], prior_sd: float) -> Dict[Tuple[str, str],
     return stats
 
 
 def adjusted_value(leg: dict, stat: Optional[CellStat]) -> Tuple[float, float]:
     if stat is None:
         return leg["p_market"], leg["p_market"] * leg["price"] - 1.0
     p_adj = min(0.99, max(0.01, leg["p_market"] + stat.class_edge_pp / 100.0))
     return p_adj, p_adj * leg["price"] - 1.0
 
 
+def observed_value(leg: dict, stat: Optional[CellStat]) -> Optional[float]:
+    """EV if the cell's record so far, unshrunk, were its true edge.
+
+    ``None`` below ``_MIN_CELL_LEGS``: a cell with no record has no lead to follow.
+    """
+    if stat is None or stat.n < _MIN_CELL_LEGS:
+        return None
+    p = min(0.99, max(0.01, leg["p_market"] + stat.raw_class_edge_pp / 100.0))
+    return p * leg["price"] - 1.0
+
+
 def model_value(leg: dict, stat: Optional[CellStat]) -> float:
     """Model EV after subtracting how far this lane/market cell has beaten the market.
 
     The adjustment is the shrunk realised edge (0.0 below _MIN_CELL_LEGS), so a
     cold-start cell keeps its raw model confidence and a cell with a negative
     record has its legs pushed down the MODEL order.
     """
     if stat is None:
         return leg["p"] * leg["price"] - 1.0
     p = min(0.99, max(0.01, leg["p"] + stat.class_edge_pp / 100.0))
@@ -452,31 +499,36 @@ def load_pool(
                 "badge": None,
                 "close": None,
                 "forecast_id": fid,
             })
     return {d: legs for d, legs in pool.items()}, implausible
 
 
 BANKER_MIN_P = 0.60
 
 
+#: What EDGE's header said while its bar was on the shrunk edge. Kept so a card for
+#: one of those dates still describes the rule it was composed under.
+EDGE_RULE_BEFORE_OBSERVED = "only legs whose lane/market has proven an edge over the market; otherwise no bet"
+
+
 class CardSpec:
     def __init__(self, key: str, title: str, rule: str, max_legs: Optional[int] = None, min_legs: Optional[int] = None):
         self.key = key
         self.title = title
         self.rule = rule
         self.max_legs = max_legs
         self.min_legs = min_legs
 
 
 CARDS = (
-    CardSpec("edge", "EDGE", "only legs whose lane/market has proven an edge over the market; otherwise no bet"),
+    CardSpec("edge", "EDGE", "the model's side, in lanes/markets where that side's results so far would beat the vig if they held up; a lead, not a proven edge"),
     CardSpec("model", "MODEL", "the model's most confident calls, tempered by each lane/market's realised edge, one per game, up to 5 legs, combined odds \u2264 5.00", min_legs=2),
     CardSpec("banker", "BANKER", f"a market baseline, not a model: favourites at {BANKER_MIN_P:.0%}+ market chance, 3 per ticket, expected to lose the vig", max_legs=3, min_legs=2),
 )
 
 
 def _leg_cap(leg: dict, stats: Dict[Tuple[str, str], CellStat], rule: Rule) -> int:
     """Legs this lane may put in ONE ticket: the flat cap, or two if proven.
 
     ``lower_bound_pp`` is the cell's own record at the verdict z, so the extra
     slot is earned by evidence and not by how many fixtures a league happens to
@@ -524,35 +576,49 @@ def _stable_hash(text: str) -> float:
 def _ranking_key(name: str, seed: int = 0):
     """Sort key for a named ordering; raises on an unknown name."""
     if name == "random":
         return lambda leg: _stable_hash(f"{seed}:{leg.get('forecast_id') or leg.get('game')}")
     try:
         return RANKINGS[name]
     except KeyError as exc:  # a typo must not quietly become the production ordering
         raise ValueError(f"unknown ranking {name!r}; known: card, {', '.join(RANKING_NAMES)}") from exc
 
 
+def edge_observed_from(rule: Rule) -> str:
+    return getattr(rule, "edge_observed_from", None) or EDGE_OBSERVED_FROM
+
+
 def compose(legs: List[dict], stats: Dict[Tuple[str, str], CellStat], rule: Rule, spec: CardSpec, a: float = 1.0):
+    observed = spec.key == "edge" and any(str(leg.get("date") or "") >= edge_observed_from(rule) for leg in legs)
+    if observed:
+        legs = [leg for leg in legs if model_prefers(leg)]
+        stats = preferred_stats(stats)
     for leg in legs:
         leg["p_adj"], leg["ev"] = adjusted_value(leg, stats.get((leg["league"], leg["market"])))
     ranking = getattr(rule, "ranking", None)
     def _vig_metric(leg: dict) -> float:
         return float(leg["ev"])
 
     def _model_metric(leg: dict) -> float:
         if "model_ev" in leg:
             return float(leg["model_ev"])
         return float(leg.get("edge") or 0.0) / 100.0
 
     metric = _vig_metric
     if spec.key == "edge":
         threshold, keep = a * rule.min_ev, (lambda leg: True)
+        if observed:
+
+            def metric(leg: dict) -> float:
+                value = observed_value(leg, stats.get((leg["league"], leg["market"])))
+                return -math.inf if value is None else value
+
     elif spec.key == "model":
         # MODEL used to have no floor at all: it ordered legs and never refused
         # one, so a thin late board was staked regardless of what the model
         # thought. ``model_min_ev`` at 0 keeps that (the default, and what every
         # receipt in the vault was built with); above 0 the card refuses a leg
         # whose model EV is negative, and a freeze with no qualifying leg is a
         # no bet instead of a ticket.
         floor = float(getattr(rule, "model_min_ev", 0.0) or 0.0)
         threshold = a * floor if floor else None
 
@@ -842,20 +908,21 @@ def _card_facets(record: List[dict], key: str) -> dict:
     soccer = sum(n for lg, n in by_league.items() if lg in SOCCER_LEAGUES)
     return {
         "leagues": dict(sorted(by_league.items(), key=lambda kv: (-kv[1], kv[0]))),
         "soccer_legs": soccer,
         "soccer_share": (soccer / len(legs)) if legs else None,
         "days": len({r["date"] for r in record if r["cards"][key]["tickets"]}),
         "tickets": len(tickets),
         "settled": len(settled),
         "won_tickets": sum(1 for t in settled if t["profit"] > 0),
         "units": unit_total,
+        "flat": sum(_flat(t) for t in settled),
         "legs": len(legs),
         "leg_won": won,
         "leg_lost": lost,
         "leg_roi": (
             sum((leg["price"] - 1.0 if leg["grade"] == 1.0 else -1.0) for leg in legs) / len(legs)
             if legs
             else None
         ),
         "negative_legs": len(negative_legs),
         "negative_won": sum(1 for leg in negative_legs if leg["grade"] == 1.0),
@@ -892,21 +959,22 @@ def facets(record: List[dict], pool: Dict[str, List[dict]], rule: Rule, *, floor
         f"({offered_soccer / len(offered) * 100 if offered else 0:.0f}%) · "
         f"{sum(1 for d in dates if any(leg['league'] in SOCCER_LEAGUES for leg in pool.get(d, [])))} "
         f"of {len(dates)} dates offered any"
     )
     out.append("")
     for spec in CARDS:
         f = _card_facets(record, spec.key)
         roi = "n/a" if f["leg_roi"] is None else f"{f['leg_roi'] * 100:+.1f}%"
         out.append(
             f"{spec.key:<7} {f['days']} of {len(record)} dates staked · {f['tickets']} tickets "
-            f"({f['settled']} settled, {f['won_tickets']} won) · {f['units']:+.3f}u flat"
+            f"({f['settled']} settled, {f['won_tickets']} won) · {f['units']:+.3f}u at card stakes · "
+            f"{f['flat']:+.3f}u at 1u a ticket"
         )
         out.append(
             f"        {f['legs']} legs · {f['leg_won']}W-{f['leg_lost']}L · leg ROI {roi}"
         )
         if f["legs"]:
             mix = " ".join(f"{lg}:{n}" for lg, n in f["leagues"].items())
             out.append(
                 f"        leagues {mix} · soccer {f['soccer_legs']} of {f['legs']} "
                 f"({f['soccer_share'] * 100:.0f}%)"
             )
@@ -950,25 +1018,35 @@ def facets(record: List[dict], pool: Dict[str, List[dict]], rule: Rule, *, floor
 #: ``min_ev`` grid for ``--bar-sweep``. 0.02 is production, so the anchor row is
 #: the committed card itself; the negative arms are not proposals, they exist to
 #: find where the card starts firing at all, which is the first thing to know
 #: before arguing about where its bar belongs.
 BAR_ARMS: Tuple[float, ...] = (0.02, 0.01, 0.005, 0.0, -0.02, -0.03, -0.04, -0.05)
 
 #: Fixed before the first run, so an arm cannot be re-drawn until it looks good.
 BAR_SWEEP_SEED = 20261220
 
 
+#: Settled bet-days before the bar sweep may call an arm anything but LOW SAMPLE;
+#: the same 30 the replay harness uses. Two winning days once read CANDIDATE here.
+BAR_MIN_DAYS = 30
+
+
+def _flat(ticket: dict) -> float:
+    """A settled ticket's result per 1u staked. ``profit`` is in card stakes."""
+    return ticket["profit"] / ticket["stake"] if ticket.get("stake") else ticket["profit"]
+
+
 def _daily_units(record: List[dict], key: str) -> List[float]:
-    """Settled profit per day that staked, in the ledger's flat-1u convention."""
+    """Settled profit per day that staked, at a flat 1u per ticket."""
     out: List[float] = []
     for row in record:
-        settled = [t["profit"] for t in row["cards"][key]["tickets"] if t["profit"] is not None]
+        settled = [_flat(t) for t in row["cards"][key]["tickets"] if t["profit"] is not None]
         if settled:
             out.append(sum(settled))
     return out
 
 
 def bar_sweep(
     record: List[dict],
     pool: Dict[str, List[dict]],
     rule: Rule,
     *,
@@ -993,21 +1071,21 @@ def bar_sweep(
     against zero, and the output says so instead of dressing a one-sample read as an
     A/B.
     """
     from seed_calibration_trial import MDE80_FACTOR, bootstrap
 
     current = float(getattr(rule, "min_ev", 0.0) or 0.0)
     dates = [r["date"] for r in record]
     span = f"{dates[0]}..{dates[-1]} ({len(dates)} dates)" if dates else "no dates"
     out: List[str] = [
         f"BAR SWEEP · {card} · bar = a x min_ev · per-day profit, flat 1u · "
-        f"{span} · anchor min_ev {current:+.3f}",
+        f"{span} · anchor min_ev {current:+.3f} · EDGE's current rule applied from {edge_observed_from(rule)}",
         "",
         f"{'min_ev':>8s} {'tickets':>8s} {'settled':>8s} {'legs':>5s} {'hit':>6s} "
         f"{'days':>5s} {'units':>8s} {'mean/day':>9s} {'95% CI':>18s} {'MDE80':>7s}  verdict",
     ]
     for arm in arms:
         if abs(arm - current) < 1e-12:
             arm_record = record
         else:
             arm_rule = Rule(**{**{k: getattr(rule, k) for k in _rule_fields()}, "min_ev": arm})
             # Same reason ``facets`` deep-copies: the walk-forward writes on the legs
@@ -1018,51 +1096,136 @@ def bar_sweep(
         hit = "n/a"
         if f["leg_won"] + f["leg_lost"]:
             hit = f"{f['leg_won'] / (f['leg_won'] + f['leg_lost']) * 100:.1f}%"
         if not per_day:
             mean, ci, mde, verdict = "n/a", "n/a", "n/a", "NO EVIDENCE"
         elif len(per_day) < 2:
             mean, ci, mde, verdict = f"{per_day[0]:+.3f}", "n/a", "n/a", "SINGLE DAY"
         else:
             point, lo, hi, se = bootstrap(per_day, random.Random(BAR_SWEEP_SEED))
             mean, ci, mde = f"{point:+.3f}", f"[{lo:+.2f}, {hi:+.2f}]", f"{MDE80_FACTOR * se:.2f}"
-            verdict = "CANDIDATE" if (lo > 0.0 or hi < 0.0) else "NULL"
+            if lo <= 0.0 <= hi:
+                verdict = "NULL"
+            elif len(per_day) < BAR_MIN_DAYS:
+                verdict = "LOW SAMPLE"
+            else:
+                verdict = "CANDIDATE" if lo > 0.0 else "LOSING"
         out.append(
             f"{arm:>+8.3f} {f['tickets']:>8d} {f['settled']:>8d} {f['legs']:>5d} "
-            f"{hit:>6s} {f['days']:>5d} {f['units']:>+8.3f} {mean:>9s} {ci:>18s} {mde:>7s}  {verdict}"
+            f"{hit:>6s} {f['days']:>5d} {sum(per_day):>+8.3f} {mean:>9s} {ci:>18s} {mde:>7s}  {verdict}"
         )
     out.append("")
+    if _card_facets(record, card)["tickets"]:
+        out.append("No paired test: every arm is measured against zero, not against the production arm.")
+    else:
+        out.append(
+            "No paired test: the production arm places zero tickets, so every arm is measured "
+            "against zero rather than against a baseline that bet."
+        )
     out.append(
-        "No paired test: the production arm places zero tickets, so every arm is measured "
-        "against zero rather than against a baseline that bet."
-    )
-    out.append(
-        "CANDIDATE needs a day-clustered interval that excludes 0 and more than one day "
-        "staked; an arm that bets nothing is NO EVIDENCE, not a null result."
+        f"CANDIDATE needs a day-clustered interval above 0 and {BAR_MIN_DAYS} days staked (LOW SAMPLE "
+        "until then); an arm that bets nothing is NO EVIDENCE, not a null result."
     )
     return "\n".join(out)
 
 
 def write_card(localdata: Path, record: List[dict], card: str) -> Path:
     """Write the card, and only the card.
 
     A census file lived here for one afternoon and was removed: rewritten on every
     tick it was bloat in the commit stream, and the numbers it carried are one
     command away in ``--facets``. Nothing needs them at 13 dispatches a day.
     """
     directory = localdata / TICKET_DIR
     directory.mkdir(parents=True, exist_ok=True)
     path = directory / f"auto_ticket_{record[-1]['date']}.txt"
     path.write_text(card, encoding="utf-8")
     return path
 
 
+def placed_rows(record: List[dict], rule: Rule, now: datetime) -> List[dict]:
+    """One log line per freeze that has passed: what was placed, and on what numbers."""
+    settings = {name: getattr(rule, name) for name in _rule_fields()}
+    rows: List[dict] = []
+    for r in record:
+        for freeze, field in freezes_for(rule):
+            at = rule.freeze_at(freeze, r["date"])
+            if now < at:
+                continue
+            cards = {}
+            for spec in CARDS:
+                cards[spec.key] = [
+                    {
+                        "stake": ticket["stake"],
+                        "combined": round(ticket["combined"], 6),
+                        "legs": [_placed_leg(leg, r["stats"]) for leg in ticket["legs"]],
+                    }
+                    for ticket in r["cards"][spec.key]["tickets"]
+                    if ticket["freeze"] == freeze
+                ]
+            rows.append(
+                {
+                    "date": r["date"],
+                    "freeze": freeze,
+                    "freeze_utc": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
+                    "logged_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
+                    "source": "composed",
+                    "rule": settings,
+                    "bar_multiplier": r["a"],
+                    "offered_legs": r["freezes"][freeze]["legs"],
+                    "offered_games": r["freezes"][freeze]["games"],
+                    "cards": cards,
+                }
+            )
+    return rows
+
+
+def _placed_leg(leg: dict, stats: Dict[Tuple[str, str], CellStat]) -> dict:
+    """The pick, both probabilities, and the lane/market record it was judged on."""
+    out = {
+        key: leg.get(key)
+        for key in ("forecast_id", "league", "game", "market", "selection", "line", "price", "p", "p_market", "cutoff", "tip")
+    }
+    cell = stats.get((leg["league"], leg["market"]))
+    side = cell.preferred if cell is not None else None
+    out["cell_legs"] = None if cell is None else cell.n
+    out["cell_edge_pp"] = None if cell is None else round(cell.class_edge_pp, 4)
+    out["cell_observed_edge_pp"] = None if side is None else round(side.raw_class_edge_pp, 4)
+    return out
+
+
+def as_placed(localdata: Path) -> Dict[str, dict]:
+    """card -> totals of the tickets on the log, graded from the lane receipts."""
+    log = read_log(localdata)
+    if not log:
+        return {}
+    outcomes = {(day.date, str(fid)): grade for day in load_evidence(localdata) for fid, grade in day.outcomes_by_fid.items()}
+    tickets = placed_tickets(log, outcomes)
+    return {spec.key: card_totals(tickets, spec.key) for spec in CARDS}
+
+
+def _as_placed_line(spec: CardSpec, record: List[dict], placed: Optional[Dict[str, dict]]) -> Optional[str]:
+    """Shown only where today's rules rebuild a different past from the one that was bet."""
+    was = (placed or {}).get(spec.key)
+    if not was or not was["tickets"]:
+        return None
+    every = [t for r in record for t in r["cards"][spec.key]["tickets"]]
+    won = sum(1 for t in every if t["profit"] is not None and t["profit"] > 0)
+    lost = sum(1 for t in every if t["profit"] is not None and t["profit"] <= 0)
+    if (was["tickets"], was["won"], was["lost"]) == (len(every), won, lost):
+        return None
+    return (
+        f"  AS PLACED  {was['tickets']} tickets · {was['won']} won, {was['lost']} lost, {was['open']} open · "
+        f"{was['units']:+.3f}u staked as printed at the time · RECORD above replays every day under today's rules"
+    )
+
+
 def _rule_fields() -> List[str]:
     """The constructor's keyword names, so a rule can be copied without guessing."""
     import inspect
 
     return [
         name
         for name in inspect.signature(Rule.__init__).parameters
         if name != "self"
     ]
 
@@ -1104,43 +1267,45 @@ def _closest_lines(stats: Dict[Tuple[str, str], CellStat], limit: int = 3) -> Li
         return [f"  none yet: no lane/market with {_MIN_CELL_LEGS}+ settled legs is beating the market"]
     lines = []
     for key, s in ahead[:limit]:
         todo = s.games_to_verdict
         verdict = "proven" if todo == 0 else f"~{todo:,} games to go"
         market = 100.0 * s.market_p
         lines.append(f"  {' / '.join(key):<22}{s.games:>4} games  hit {market + s.raw_class_edge_pp:.1f}% vs market {market:.1f}% ±{s.raw_class_edge_se:.1f}   {verdict}")
     return lines
 
 
-def _card_block(record: List[dict], rule: Rule, spec: CardSpec) -> List[str]:
+def _card_block(record: List[dict], rule: Rule, spec: CardSpec, placed: Optional[Dict[str, dict]] = None) -> List[str]:
     today = record[-1]
     tickets = today["cards"][spec.key]["tickets"]
     every = [t for r in record for t in r["cards"][spec.key]["tickets"]]
     settled = [t for t in every if t["profit"] is not None]
     wins = sum(1 for t in settled if t["profit"] > 0)
     if "banks" in today:
         bank_val = today["banks"].get(spec.key, AUTOBET_STARTING_BANK)
     else:
         bank_val = 100.0 + sum(t["profit"] for t in settled) if settled else 100.0
-    out = [f"{spec.title} · {spec.rule}"]
+    observed = str(today["date"]) >= edge_observed_from(rule)
+    rule_text = EDGE_RULE_BEFORE_OBSERVED if spec.key == "edge" and not observed else spec.rule
+    out = [f"{spec.title} · {rule_text}"]
     shown = [leg for t in tickets for leg in t["legs"]]
     width = max((len(f"{leg['home']} vs {leg['away']}") for leg in shown), default=0)
     for freeze, _field in freezes_for(rule):
         batch = [t for t in tickets if t["freeze"] == freeze]
         at = today["freezes"][freeze]
         if not batch:
             if at["legs"] == 0:
                 why = f"nothing frozen by {at['utc']} was still to tip"
             elif spec.key == "banker":
                 why = f"no favourite at {BANKER_MIN_P:.0%}+ left"
             elif spec.key == "edge":
-                why = "nothing proven yet"
+                why = "no pick left in a lane/market whose results beat the vig" if observed else "nothing proven yet"
             else:
                 why = "no qualifying eligible pick left"
             out.append(f"  {freeze} · no bet — {why}")
             continue
         for idx, ticket in enumerate(batch, start=1):
             legs, profit = ticket["legs"], ticket["profit"]
             stake = ticket.get("stake")
             stake_str = f"{stake:.3f}u" if isinstance(stake, (int, float)) else "1.000u"
             result = "pending" if profit is None else f"{'WON' if profit > 0 else 'LOST'} {profit:+.3f}u"
             mark = "⏳" if profit is None else ("✅" if profit > 0 else "❌")
@@ -1149,46 +1314,50 @@ def _card_block(record: List[dict], rule: Rule, spec: CardSpec) -> List[str]:
             joint = _joint_p(legs, ticket["combined"])
             odds_str = f"@ {ticket['combined']:.3f}" + ("" if joint is None else f" · p={joint[0]:.1%} · cv {joint[1]:+.2f}")
             out.append(f"{prefix} · {count} {odds_str} · {stake_str} · RESULT {mark} {result}")
             out.extend(_leg_line(leg, width) for leg in legs)
     days = f"{len(record)} day{'s' if len(record) != 1 else ''}"
     if every:
         rec = f"  RECORD  {days} · {len(every)} ticket{'s' if len(every) != 1 else ''} · {wins} won, {len(settled)-wins} lost, {len(every)-len(settled)} open · bank {bank_val:.3f}u"
     else:
         rec = f"  RECORD  {days} · no tickets · bank {bank_val:.3f}u"
     out.append(rec)
+    line = _as_placed_line(spec, record, placed)
+    if line:
+        out.append(line)
     return out
 
 
 def lanes_short_of_history(localdata: Path) -> List[str]:
     out: List[str] = []
     for path in sorted(localdata.glob("*/history_status.json")):
         try:
             status = json.loads(path.read_text(encoding="utf-8"))
         except (OSError, ValueError):
             continue
         have, floor = int(status.get("reconciled_finals", 0)), int(status.get("first_forecast_floor", 0))
         if 0 < floor and have < floor:
             out.append(f"{path.parent.name} {have}/{floor}")
     return out
 
 
-def render(record: List[dict], rule: Rule, pool: Optional[Dict[str, List[dict]]] = None, waiting: Optional[List[str]] = None) -> str:
+def render(record: List[dict], rule: Rule, pool: Optional[Dict[str, List[dict]]] = None, waiting: Optional[List[str]] = None, placed: Optional[Dict[str, dict]] = None) -> str:
     today = record[-1]
     title = f"BULLION AUTO TICKETS · {today['date']}"
     out = [title, "=" * len(title), ""]
     for spec in CARDS:
-        out.extend(_card_block(record, rule, spec))
+        out.extend(_card_block(record, rule, spec, placed))
         out.append("")
     if today["stats"]:
         out.append("CLOSEST TO PROVING AN EDGE")
-        out.extend(_closest_lines(today["stats"]))
+        observed = str(today["date"]) >= edge_observed_from(rule)
+        out.extend(_closest_lines(preferred_stats(today["stats"]) if observed else today["stats"]))
         out.append("")
     prior = None
     # measured prior SD
     cells = [s for s in today["stats"].values() if s.n >= _MIN_CELL_LEGS]
     if len(cells) >= 3:
         edges = [s.raw_class_edge_pp for s in cells]
         mean = sum(edges) / len(edges)
         between = sum((e - mean) ** 2 for e in edges) / (len(edges) - 1) if len(edges) > 1 else 0.0
         noise = sum(s.raw_class_edge_se ** 2 for s in cells) / len(cells) if cells else 0.0
         prior = math.sqrt(max(0.0, between - noise))
@@ -1240,22 +1409,25 @@ def main(argv=None) -> None:
         "--facets",
         nargs="?",
         type=float,
         const=MODEL_FLOOR_CANDIDATE,
         default=None,
         metavar="FLOOR",
         help="per-card census and a shadow run with MODEL's floor on (default 0.02)",
     )
     parser.add_argument(
         "--bar-sweep",
-        action="store_true",
-        help="what the EDGE card would bet at a grid of min_ev, with day-clustered intervals",
+        nargs="?",
+        const="current",
+        default=None,
+        choices=["current", "committed"],
+        help="what the EDGE card would bet at a grid of min_ev, with day-clustered intervals; 'current' (default) applies EDGE's rule in force to every date, 'committed' keeps each date's own rule",
     )
     parser.add_argument("--write", action="store_true", help="write localdata/bullion/auto_ticket_<date>.txt")
     args = parser.parse_args(argv)
     rule = Rule(min_ev=args.min_ev, edge_prior_sd=args.edge_prior_sd, gain=args.gain, a_min=args.a_min, a_max=args.a_max, window=args.window, feedback_min=args.feedback_min, max_legs=args.max_legs, max_combined=args.max_combined, min_leg_odds=args.min_leg_odds, max_claimed_ev=args.max_claimed_ev, max_per_league=args.max_per_league, proven_lane_legs=args.proven_lane_legs, tickets_per_freeze=args.tickets_per_freeze, allow_singles=args.allow_singles, midday_freeze_hour=args.midday_freeze_hour, afternoon_freeze_hour=args.afternoon_freeze_hour, prime_freeze_hour=args.prime_freeze_hour, evening_freeze_hour=args.evening_freeze_hour, night_freeze_hour=args.night_freeze_hour, late_freeze_hour=args.late_freeze_hour, max_legs_per_lane_per_day=args.lane_cap, model_min_ev=args.model_min_ev)
     localdata = Path(args.localdata)
     pool, _ = load_pool(localdata, rule)
     if not pool:
         print("no eligible Bullion frozen legs found (need auto_tickets_*_decision.json pools)")
         return
     record = walk_forward(pool, rule)
@@ -1280,29 +1452,43 @@ def main(argv=None) -> None:
                 summary += f" · {len(legs)} legs · leg hit {hit*100:.1f}% · leg ROI {roi*100:+.1f}%"
             summary += f" · bank {100+sum(t['profit'] for t in settled):.3f}u"
             print(summary)
         print()
     if args.facets is not None:
         print(facets(record, pool, rule, floor=args.facets))
         if not args.write and not args.bar_sweep:
             return
         print()
     if args.bar_sweep:
-        print(bar_sweep(record, pool, rule))
+        sweep_rule, sweep_record = rule, record
+        if args.bar_sweep == "current":
+            sweep_rule = Rule(**{**{k: getattr(rule, k) for k in _rule_fields()}, "edge_observed_from": min(pool)})
+            sweep_record = walk_forward(copy.deepcopy(pool), sweep_rule)
+        print(bar_sweep(sweep_record, pool, sweep_rule))
         if not args.write:
             return
         print()
     if args.date is not None:
         record = [r for r in record if r["date"] <= args.date]
         if not record:
             print(f"no eligible Bullion legs on {args.date}")
             return
-    card = render(record, rule, pool, waiting=lanes_short_of_history(localdata))
-    print(card)
     if args.write:
         if os.environ.get("ALLOW_BULLION_WRITES") != "true" and os.environ.get("ALLOW_MAGOLIDE_WRITES") != "true":
             sys.exit("refusing to write: set ALLOW_BULLION_WRITES=true (or ALLOW_MAGOLIDE_WRITES=true)")
+    # The log must never cost the day its card.
+    placed: Dict[str, dict] = {}
+    try:
+        if args.write:
+            added = append_log(localdata, placed_rows(record, rule, datetime.now(timezone.utc)))
+            print(f"placed-ticket log: {added} new freeze(s)")
+        placed = as_placed(localdata)
+    except Exception as exc:  # noqa: BLE001
+        print(f"placed-ticket log failed: {type(exc).__name__}: {exc}", file=sys.stderr)
+    card = render(record, rule, pool, waiting=lanes_short_of_history(localdata), placed=placed)
+    print(card)
+    if args.write:
         print(f"wrote {write_card(localdata, record, card)}")
 
 
 if __name__ == "__main__":
     main()
diff --git a/scripts/clv_report.py b/scripts/clv_report.py
index d91ad8a..74a49ad 100644
--- a/scripts/clv_report.py
+++ b/scripts/clv_report.py
@@ -13,39 +13,43 @@ the counters are printed beside the medians.
 
 It does leave evidence on the tree: one JSON per SAST day under
 ``localdata/_backfill/clv_<day>.json``, carrying the per-leg rows behind the
 table. Printing to a CI log is not evidence anyone can check later — the log
 expires and, in some networks, cannot be fetched at all — and this repository's
 rule is that a number you cannot hand over the data and the script for is a
 number you cannot claim. The file is written by the ordinary
 "Commit localdata artifacts" step that already runs after it; no workflow change
 is involved. ``--no-out`` suppresses it for a local look.
 
+It also writes ``localdata/_closing/closing_<date>.json``: open, close and final
+line for every leg the lanes priced that date, bet or not, once its last fixture has
+tipped. ``replay_harness.py --closing`` reads them.
+
 Definitions live in ``bullion.clv`` (frozen / open / close / clv / late).
 
 Examples
 --------
     python3 scripts/clv_report.py                      # US + soccer, summary
     python3 scripts/clv_report.py --lanes nba --detail  # per-leg rows on stdout
     python3 scripts/clv_report.py --json --no-out       # machine-readable, no file
 """
 from __future__ import annotations
 
 import argparse
 import json
 import sys
 from pathlib import Path
 
 REPO = Path(__file__).resolve().parent.parent
 sys.path.insert(0, str(REPO / "src"))
 
-from bullion.clv import analyse  # noqa: E402
+from bullion.clv import analyse, write_closing  # noqa: E402
 from bullion.models import now_utc, sast_day  # noqa: E402
 from bullion.store import Store  # noqa: E402
 
 US_LANES = ("nba", "nfl", "nhl", "ncaa_m", "ncaa_w", "cfb")
 SOCCER_LANES = ("eng.1", "esp.1", "fra.1", "ger.1", "ita.1", "uefa.champions")
 
 
 def _print_summary(report: dict) -> None:
     print(
         f"legs {report['legs_total']}  games queried {report['games_queried']}  "
@@ -251,35 +255,38 @@ def main(argv=None) -> int:
             "note": "no warehouse: nothing captured to read yet",
         }
         print(json.dumps(payload, indent=1) if args.json else payload["note"])
         return 0
 
     store = Store(db_path)
     try:
         # One pass, always with the per-leg rows: the table is a summary of the
         # evidence, so the evidence has to be built before the summary is shown.
         report = analyse(store, Path(args.localdata), args.lanes.split(","), detail=True)
+        closed = [] if args.no_out else write_closing(store, Path(args.localdata), now_utc())
     finally:
         store.close()
 
     if not args.no_out:
         out_path = Path(args.out) if args.out else (
             Path(args.localdata) / "_backfill" / f"clv_{sast_day(now_utc())}.json"
         )
         out_path.parent.mkdir(parents=True, exist_ok=True)
         payload = {
             "captured_utc": now_utc(),
             "warehouse": str(db_path),
             **report,
         }
         out_path.write_text(json.dumps(payload, indent=1, sort_keys=False) + "\n")
         print(f"evidence: {out_path}")
+        if closed:
+            print(f"closing odds written for {', '.join(closed)}")
 
     shown = report if args.detail else {k: v for k, v in report.items() if k != "legs"}
     if args.json:
         print(json.dumps(shown, indent=1, sort_keys=False))
     else:
         _print_summary(shown)
     return 0
 
 
 if __name__ == "__main__":
diff --git a/scripts/probe_espn.py b/scripts/probe_espn.py
index 1cd7a72..b7d5add 100644
--- a/scripts/probe_espn.py
+++ b/scripts/probe_espn.py
@@ -318,21 +318,21 @@ def _coverage_block(counts: Dict[str, int], sample: int, denominator: str) -> Di
         }
     return block
 
 
 def summarise_prop_quotes(field_presence: Any) -> Optional[Dict[str, Any]]:
     """Per-lane tally of labelled board quotes, measured and deliberately unused.
 
     Admission is driven by ``named_book_pre_tip``, which counts parsed core and
     summary quotes. Folding board quotes into it would widen what may be bet, and
     nothing widens while the freeze stands. So the number is recorded where it can
-    be read and compared on the 22nd, and it changes no ticket today.
+    be read and compared at the 2027-01-03 review, and it changes no ticket today.
     """
     quotes: List[Dict[str, Any]] = []
     boards = 0
     for record in field_presence or []:
         if not isinstance(record, dict):
             continue
         for board in (record.get("core_odds") or {}).get("prop_board") or []:
             boards += 1
             for quote in board.get("labelled_quotes") or []:
                 quotes.append({**quote, "game_id": record.get("game_id")})
@@ -723,28 +723,28 @@ def probe_league(
             summary_sample += 1
             markets_with_quotes = set(record["pickcenter_parse"]["markets_priced"])
             if record["pickcenter_parse"]["pre_match_quotes"] <= 0:
                 markets_with_quotes = set()
             for market in markets_with_quotes:
                 summary_market_counts[market] += 1
     # Prop-board quotes, measured and NOT admitted. Admission is driven by
     # ``named_book_pre_tip``, which is counted from parsed core/summary quotes;
     # folding board quotes into it would widen what may be bet, and nothing widens
     # while the freeze stands. So the number is recorded where it can be read and
-    # compared on the 22nd, and it changes no ticket today.
+    # compared at the 2027-01-03 review, and it changes no ticket today.
     tally = summarise_prop_quotes(entry["summary"]["field_presence"])
     if tally is not None:
         entry["prop_quotes"] = tally
         # The board is a named book's own feed, but its prices are counted in a
         # separate block. Folding them into ``named_book_pre_tip`` would let a
         # swept page admit a market, and nothing widens while the freeze stands.
-        # Kept apart, the 22nd can read both numbers side by side and decide.
+        # Kept apart, the 2027-01-03 review can read both numbers side by side and decide.
         entry["coverage"]["prop_board_pre_tip"] = {
             "by_family": tally["family_coverage"],
             "boards_swept": tally["boards_swept"],
             "admitted": False,
             "note": "counted separately from named_book_pre_tip; admission still reads the named-book block",
         }
 
     if summary_sample:
         summary_block = _coverage_block(
             summary_market_counts, summary_sample, "summary_pickcenter_pre_match_events"
diff --git a/scripts/receipt_integrity.py b/scripts/receipt_integrity.py
index aa993cc..938c5b5 100644
--- a/scripts/receipt_integrity.py
+++ b/scripts/receipt_integrity.py
@@ -18,20 +18,22 @@ violation):
 2. REWRITE of such a receipt whose ``captured_at`` moves later for the same
    (lane, date) — the fabrication path: a later run replacing an earlier
    freeze with a different verdict. A rewrite whose captured_at is unchanged
    or earlier passes; a receipt that stops parsing counts as destroyed.
 3. DELETION of anything under ``localdata/_coverage/`` or
    ``localdata/_runs/``.
 4. DELETION of ``localdata/bullion/auto_ticket_<date>.json`` (receipt
    if present) or ``.txt`` (view) — the cross-league paper ticket. JSON
    uses captured_at monotonicity when present; TXT rewrites are not flagged
    because the view is recomposed per freeze by design.
+5. DELETION of ``localdata/bullion/placed.jsonl``, or any change to it other
+   than lines added at the end: it is the only copy of what the card bet.
 
 Renames (git R status at 100% similarity) are moves, not deletions, and pass;
 a moved-and-changed receipt presents as delete+add and is flagged, because a
 receipt whose bytes change in transit is exactly class 2 wearing a different
 path. New receipts pass. Ordinary daily/backfill commits touch none of these
 and pass without a marker.
 
 Exit codes: 0 clean (or marker accepted); 1 violations present. The marker is
 VISIBILITY, not permission: the verdict line names every purged path so a
 reviewer sees the deletion even when it is excused.
@@ -48,20 +50,21 @@ import sys
 from pathlib import Path
 from typing import List, Optional, Tuple
 
 DEFAULT_ALLOWED_REASONS = (
     "baseline-reset",
     "archive",
     "lane-root-publish",
     "schema-migration",
 )
 
+PLACED_LOG = "localdata/bullion/placed.jsonl"
 RECEIPT_RE = re.compile(r"^localdata/[^/]+/auto_tickets_\d{4}-\d{2}-\d{2}_.*\.json$")
 AUTOBET_JSON_RE = re.compile(r"^localdata/bullion/auto_ticket_\d{4}-\d{2}-\d{2}\.json$")
 AUTOBET_TXT_RE = re.compile(r"^localdata/bullion/auto_ticket_\d{4}-\d{2}-\d{2}\.txt$")
 AUTOBET_RE = re.compile(r"^localdata/bullion/auto_ticket_\d{4}-\d{2}-\d{2}\.(json|txt)$")
 PROTECTED_DIR_RE = re.compile(r"^localdata/(_coverage|_runs)/")
 MARKER_RE = re.compile(r"\[receipt-purge:\s*([^]]*?)\s*\]")
 
 
 def _git(repo: Path, *args: str) -> str:
     out = subprocess.run(
@@ -134,20 +137,22 @@ def audit(
     """(violations, excused) — excused lines still name every purged path."""
     violations: List[str] = []
     for status, path, old_path in _changes(repo, base, head):
         if status == "R":
             continue  # a 100% rename is a move, not a destruction
         if status == "D":
             if RECEIPT_RE.match(path):
                 violations.append(f"receipt deleted: {path}")
             elif AUTOBET_RE.match(path):
                 violations.append(f"autobet ticket deleted: {path}")
+            elif path == PLACED_LOG:
+                violations.append(f"placed-ticket log deleted: {path}")
             elif PROTECTED_DIR_RE.match(path):
                 violations.append(f"telemetry/history deleted: {path}")
             continue
         if status == "M" and RECEIPT_RE.match(path):
             before = _captured_at(repo, base, path)
             after = _captured_at(repo, head, path)
             if before is None and after is None:
                 violations.append(
                     f"receipt rewritten and no longer parses: {path}"
                 )
@@ -182,20 +187,25 @@ def audit(
                     f"({before} -> {after}): {path}"
                 )
             else:
                 # captured_at same/earlier but content changed — still a rewrite
                 before_content = _content(repo, base, path)
                 after_content = _content(repo, head, path)
                 if before_content != after_content:
                     # Allow monotonic no-change? Any content change without
                     # captured_at bump is still a history rewrite.
                     violations.append(f"autobet receipt content changed: {path}")
+        elif status == "M" and path == PLACED_LOG:
+            # Append-only: what was placed yesterday must read the same tomorrow.
+            before_log, after_log = _content(repo, base, path), _content(repo, head, path)
+            if before_log is not None and not (after_log or "").startswith(before_log):
+                violations.append(f"placed-ticket log rewritten: {path}")
         elif status == "M" and AUTOBET_TXT_RE.match(path):
             # TXT is a recomposed view (EDGE→MODEL→BANKER per freeze), not a
             # write-once receipt — rewrites are expected as freezes advance.
             # Deletions are still protected above; content changes are not.
             pass
     excused: List[str] = []
     if violations:
         # Purge marker is only honoured on pull_request, never on direct push
         # to main. The daily bot pushes to main, so it must never be able to
         # excuse a deletion with a marker it controls.
diff --git a/scripts/replay_harness.py b/scripts/replay_harness.py
index fbb55c2..efb625d 100644
--- a/scripts/replay_harness.py
+++ b/scripts/replay_harness.py
@@ -2,21 +2,23 @@
 """Replay frozen decision pools: parity, variants, sizing, paired A/B — thorough.
 
 Thorough mode mirrors Ma_Golide Satellites forecasting/replay + scripts/replay_harness.py:
   inventory, parity, single-variant replay, paired A/B bootstrap, kelly/daily-pct
   deployment sweep, slot + odds-band breakdowns.
 
 Examples
 --------
     python3 scripts/replay_harness.py --parity
     python3 scripts/replay_harness.py --mode cross-league --legs 2 --limit 3
-    python3 scripts/replay_harness.py --stake-mode daily_pct --daily-pct 0.25 --slots 3
+    python3 scripts/replay_harness.py --stake-mode daily_pct --daily-pct 0.25
+    python3 scripts/replay_harness.py --bank-check
+    python3 scripts/replay_harness.py --lane-sweep [--lane nba,nfl]
     python3 scripts/replay_harness.py --stake-mode per_acca_pct --stake-frac 0.25
     python3 scripts/replay_harness.py --variant "stake_mode=daily_pct,stake_frac=0.25"
     python3 scripts/replay_harness.py --variant legs=3 --against legs=2 --ab
     python3 scripts/replay_harness.py --variant "stake_mode=kelly,kelly_frac=0.25,stake_frac=0.25" --kelly-sweep
     python3 scripts/replay_harness.py --variant "markets=moneyline,leagues=nba" --slots-breakdown
 
 Zero settled days prints zeros and a low-sample flag — never a flat curve that
 looks like a result.
 """
 
@@ -42,24 +44,28 @@ from bullion.replay import (  # noqa: E402
     card_league_split,
     card_opportunity_cost,
     card_permutation_report,
     card_ranking_sweep,
     card_rejection_ledger,
     card_report,
     check_parity,
     dial_census,
     compare_variants,
     kelly_sweep,
+    bank_check,
+    closing_report,
     lane_barbell_report,
+    lane_knob_sweep,
     load_evidence,
     merge_days,
     replay,
+    ev_floor_report,
     replay_autobet,
 )
 
 from bullion.models import SOCCER_LEAGUES  # noqa: E402
 
 VALID_KEYS = {
     "legs",
     "min_legs",
     "max_legs",
     "limit",
@@ -69,44 +75,53 @@ VALID_KEYS = {
     "price_weight",
     "min_odds",
     "max_odds",
     "ranking_metric",
     "max_claimed_edge",
     "min_claimed_edge",
     "edge_flag_threshold",
     "forbid_alt_line_reuse",
     "forbid_opposing",
     "allow_provisional",
+    "admit_trailing_book",
     "allow_single_fallback",
     "include_derived",
     "stake_mode",
     "stake_frac",
     "daily_pct",
     "kelly_frac",
     "kelly_fraction",
     "weights",
     "skim",
     "slots",
+    "fund_refused",
+    "sibling_cover",
     "markets",
     "exclude_markets",
     "leagues",
 }
 
 ALIASES = {
     "min_odds": "min_combined_odds",
     "max_odds": "max_combined_odds",
 }
 
-BOOL_FIELDS = {"forbid_alt_line_reuse", "forbid_opposing", "allow_provisional", "allow_single_fallback", "include_derived"}
+BOOL_FIELDS = {"forbid_alt_line_reuse", "forbid_opposing", "allow_provisional", "admit_trailing_book", "allow_single_fallback", "include_derived", "fund_refused", "sibling_cover"}
 INT_FIELDS = {"legs", "min_legs", "max_legs", "limit", "slots"}
 
 
+#: Two names for one number. The spec resolves the second name over the first, so
+#: a variant naming only ``stake_frac`` ran at the base's ``daily_pct``: every
+#: "4 %" typed that way was measured at 25 %.
+PAIRED_KEYS = (("stake_frac", "daily_pct"), ("kelly_frac", "kelly_fraction"))
+
+
 def _parse_bool(raw: str) -> bool:
     lowered = raw.strip().lower()
     if lowered in {"1", "true", "yes", "on"}:
         return True
     if lowered in {"0", "false", "no", "off"}:
         return False
     raise SystemExit(f"expected a boolean (true/false), got {raw!r}")
 
 
 def parse_variant(raw: Optional[str], base: ReplaySpec) -> ReplaySpec:
@@ -155,21 +170,28 @@ def parse_variant(raw: Optional[str], base: ReplaySpec) -> ReplaySpec:
                 items = tuple(item.strip().lower() for item in value.split(sep) if item.strip())
                 overrides[field] = items
         else:
             # float fields
             overrides[field] = float(value)
     metric = overrides.get("ranking_metric")
     if metric is not None and metric not in VALID_RANKING_METRICS:
         raise SystemExit(
             f"unknown ranking_metric {metric!r}; known: {sorted(VALID_RANKING_METRICS)}"
         )
-    # handle alias daily_pct -> stake_frac sync happens in ReplaySpec __post_init__
+    if overrides.get("allow_provisional") is True:
+        raise SystemExit("allow_provisional=true cannot be replayed: a receipt's refused legs stay refused")
+    for first, second in PAIRED_KEYS:
+        given = {overrides[key] for key in (first, second) if key in overrides}
+        if len(given) > 1:
+            raise SystemExit(f"{first} and {second} are the same setting; got {sorted(given)}")
+        if given:
+            overrides[first] = overrides[second] = given.pop()
     return ReplaySpec(**{**base.__dict__, **overrides})
 
 
 def _fmt_pct(v: Optional[float]) -> str:
     return "--" if v is None else f"{v*100:+.1f}%"
 
 def _fmt_rate(v: Optional[float]) -> str:
     return "--" if v is None else f"{v*100:.1f}%"
 
 
@@ -385,26 +407,26 @@ def main(argv: Optional[List[str]] = None) -> int:
         "--dial",
         action="store_true",
         help="grade the sizing dial on every leg it saw: refused vs staked, hit rate against break-even",
     )
     parser.add_argument("--legs", type=int, default=None)
     parser.add_argument("--limit", type=int, default=None)
     parser.add_argument("--min-leg-odds", type=float, default=None)
     parser.add_argument("--max-leg-odds", type=float, default=None)
     parser.add_argument("--price-weight", type=float, default=None)
     parser.add_argument("--stake-mode", choices=["flat", "daily_pct", "per_acca_pct", "kelly", "skim"], default="flat")
-    parser.add_argument("--daily-pct", type=float, default=0.25, help="alias for stake_frac when stake_mode=daily_pct")
+    parser.add_argument("--daily-pct", type=float, default=None, help="alias for --stake-frac (default 0.25)")
     parser.add_argument("--stake-frac", type=float, default=None, help="stake fraction of bank (0.25 equals 25 pct)")
     parser.add_argument("--kelly", type=float, default=0.25, help="kelly fraction")
     parser.add_argument("--weights", default=None, help="colon-separated weights e.g. 3:2:1 for daily_pct split")
     parser.add_argument("--skim", type=float, default=0.0, help="profit skim to vault (0.1 equals 10 pct of daily profit)")
-    parser.add_argument("--slots", type=int, default=3, help="legacy slots for per-ticket daily_pct (now uses actual n)")
+    parser.add_argument("--slots", type=int, default=None, help="equal shares the day is cut into for daily_pct (default: the card's own limit, as live); an unclaimed share is not bet")
     parser.add_argument("--variant", default=None, help="A: key=value,key=value (comma sep)")
     parser.add_argument("--against", default=None, help="B for --ab")
     parser.add_argument("--ab", action="store_true", help="paired A/B bootstrap (needs --variant and --against)")
     parser.add_argument("--json", action="store_true")
     parser.add_argument("--slots-breakdown", action="store_true", help="print rank-slot and odds-band breakdown")
     parser.add_argument("--kelly-sweep", action="store_true", help="sweep daily_pct deployment fractions")
     parser.add_argument("--bootstraps", type=int, default=2000, help="bootstrap resamples for --ab")
     parser.add_argument("--markets", default=None, help="comma or pipe separated markets filter")
     parser.add_argument("--leagues", default=None, help="comma or pipe separated leagues filter")
     parser.add_argument("--autobet", action="store_true", help="replay Bullion Autobet (cross-league 4-freeze 25%% daily_pct) instead of per-lane")
@@ -413,45 +435,68 @@ def main(argv: Optional[List[str]] = None) -> int:
     parser.add_argument("--split", metavar="soccer|league,...", help="split the Bullion card by whether a bet-day carried these leagues (soccer = the six football lanes)")
     parser.add_argument("--capability", action="store_true", help="per lane: markets priced, markets admitted, markets that can actually be bet")
     parser.add_argument("--menu", action="store_true", help="what each lane's book quotes, read from the probe capture, against the gate blocking it")
     parser.add_argument("--surface", action="store_true", help="every market family the provider is known to quote, with the gate blocking it (static contract, no network)")
     parser.add_argument("--scores", action="store_true", help="final scores and both-teams-to-score rates per soccer lane, read from the graded cards")
     parser.add_argument("--freezes", metavar="H,H", help="measure an optional extra freeze slot (hours UTC, e.g. 16.5,17) against the six-freeze day")
     parser.add_argument("--permutations", type=int, metavar="N", help="every ordering, on every pool the card could be given (including the refused legs), with N seeded permutations per pool")
     parser.add_argument("--barbell", action="store_true", help="every lane under its own ranking and under a barbell (widest admissible price span per ticket), with the banks each would hold")
     parser.add_argument("--sweep", action="store_true", help="is the card's book a result or an artefact of how it was built: named orderings, seeded permutations, and a floor/ceiling ladder")
     parser.add_argument("--sweep-permutations", type=int, default=40, help="seeded permutations of the leg list to sample (default 40)")
+    parser.add_argument("--bank-check", action="store_true", help="are the harness's lane stakes and banks the real ones? grades every receipt's own stakes against the published ledger; exits 1 if not")
+    parser.add_argument("--lane-sweep", action="store_true", help="per lane, what each setting would have returned per ticket, and what following the best one so far would have returned next")
+    parser.add_argument("--closing", action="store_true", help="did the market move toward our picks after we took them? every priced leg, by whether it was bet, and the Bullion cards as placed")
+    parser.add_argument("--top", type=int, default=3, help="settings to print per lane for --lane-sweep")
+    parser.add_argument("--ev-floors", action="store_true", help="what each minimum leg EV would have done to the lanes, EDGE and MODEL, paired by day; also prices removing legs whose book out-predicts the model")
     parser.add_argument("--rejects", action="store_true", help="every leg the evidence contains, by the gate that stopped it, plus a replay with each rejected stratum admitted")
     parser.add_argument("--oppcost", action="store_true", help="what the Bullion card's own rules cost it: one rule relaxed at a time, capacity used, legs passed")
     args = parser.parse_args(argv)
+    if None not in (args.stake_frac, args.daily_pct) and args.stake_frac != args.daily_pct:
+        parser.error("--stake-frac and --daily-pct are the same setting; give one")
+    # The card is composed across lanes from the whole vault, so these cannot reach
+    # it. They used to be accepted and ignored, which printed the full record under
+    # a header that said otherwise.
+    whole_card = [
+        flag
+        for flag, on in (
+            ("--autobet", args.autobet), ("--card", args.card), ("--oppcost", args.oppcost),
+            ("--split", args.split), ("--rejects", args.rejects), ("--sweep", args.sweep),
+            ("--freezes", args.freezes), ("--permutations", args.permutations is not None),
+            ("--ev-floors", args.ev_floors),
+        )
+        if on
+    ]
+    filters = [flag for flag, on in (("--lane", args.lane), ("--since", args.since), ("--until", args.until)) if on]
+    if whole_card and filters:
+        parser.error(f"{', '.join(whole_card)} always reads the whole vault; {', '.join(filters)} would be ignored")
 
     localdata = Path(args.localdata)
     if not localdata.is_absolute():
         localdata = ROOT / localdata
     lanes = [item.strip() for item in (args.lane or "").split(",") if item.strip()]
     # also support leagues filter via variant; lanes filter is directory name
     days = load_evidence(localdata, lanes=lanes, since=args.since, until=args.until)
     if args.mode == "cross-league":
         days = merge_days(days)
 
     # Build base spec from CLI flat args
     weights_tuple = tuple(float(x) for x in args.weights.split(":") if x.strip()) if args.weights else ()
-    stake_frac_cli = args.stake_frac if args.stake_frac is not None else args.daily_pct
+    stake_frac_cli = next((v for v in (args.stake_frac, args.daily_pct) if v is not None), 0.25)
     base = ReplaySpec(
         legs=args.legs,
         limit=args.limit,
         min_leg_odds=args.min_leg_odds,
         max_leg_odds=args.max_leg_odds,
         price_weight=args.price_weight,
         stake_mode=args.stake_mode,
         stake_frac=stake_frac_cli,
-        daily_pct=args.daily_pct,
+        daily_pct=stake_frac_cli,
         kelly_frac=args.kelly,
         kelly_fraction=args.kelly,
         weights=weights_tuple,
         skim=args.skim,
         slots=args.slots,
         markets=tuple(s.strip().lower() for s in args.markets.split(",") if s.strip()) if args.markets else (),
         leagues=tuple(s.strip().lower() for s in args.leagues.split(",") if s.strip()) if args.leagues else (),
     )
 
     # In non-JSON mode, print inventory header (thorough)
@@ -510,21 +555,21 @@ def main(argv: Optional[List[str]] = None) -> int:
         "no_bet_days": sum(
             1 for day in days if day.receipt.get("schema_version") == "magolide.no_bet_decision"
         ),
     }
     if args.card or args.oppcost or args.split or args.rejects or args.sweep:
         # The card was the one betting surface with no harness: --parity and
         # --dial replay lane receipts, so the composed card could be quoted but
         # never checked. Measure it on the lane metric (mean log growth per
         # bet-day) and rank it, because "the card is our best lane" is a claim
         # with an n, not a slogan.
-        card = card_report(localdata)
+        card = card_report(localdata, stake_frac=stake_frac_cli)
         report["card"] = card
         if not args.json:
             print("\n[CARD] Bullion autobet, replayed from the frozen pools it was composed from")
             print(f"  {'card':<8}{'bet-days':>9}{'tickets':>8}{'open':>5}{'W-L':>9}{'flat':>10}{'ROI':>9}{'log g/day':>12}{'maxDD':>8}{'bank':>9}")
             for key in ("model", "banker", "all"):
                 cell = (card.get("cards") or {}).get(key)
                 if not cell or not cell.get("bet_days"):
                     continue
                 print(
                     f"  {key.upper():<8}{cell['bet_days']:>9}{cell['tickets']:>8}{cell['pending']:>5}"
@@ -541,34 +586,34 @@ def main(argv: Optional[List[str]] = None) -> int:
                     " (a single day that flips the sign or halves the effect is the effect"
                     " living in one day)"
                 )
             print(f"[CARD] {card.get('low_sample_flag')}")
             # scoreboard: the card against every lane, same staking, same metric
             rows = []
             all_cell = (card.get("cards") or {}).get("all") or {}
             if all_cell.get("mean_log_growth_per_day") is not None:
                 rows.append(("bullion-card", all_cell["bet_days"], all_cell["flat_roi"], all_cell["mean_log_growth_per_day"]))
             lane_names = sorted({day.lane for day in days})
-            lane_spec = ReplaySpec(stake_mode="daily_pct", stake_frac=0.25)
+            lane_spec = ReplaySpec(stake_mode="daily_pct", stake_frac=stake_frac_cli)
             for lane in lane_names:
                 res = replay(days, replace(lane_spec, leagues=(lane,)))
                 if res.get("mean_log_growth_per_day") is None:
                     continue
                 rows.append((lane, res["settled_days"], res["flat_roi"], res["mean_log_growth_per_day"]))
             rows.sort(key=lambda row: -(row[3] or 0.0))
-            print("\n[SCOREBOARD] mean log growth per bet-day, daily_pct 25%, n = settled bet-days")
+            print(f"\n[SCOREBOARD] mean log growth per bet-day, daily_pct {stake_frac_cli:.0%}, n = settled bet-days")
             print(f"  {'surface':<14}{'n':>4}{'flat ROI':>11}{'log g/day':>12}")
             for name, n, roi, growth in rows:
                 roi_txt = f"{roi:+.1%}" if roi is not None else "-"
                 print(f"  {name:<14}{n:>4}{roi_txt:>11}{growth:>+12.5f}")
         if args.oppcost:
-            cost = card_opportunity_cost(localdata)
+            cost = card_opportunity_cost(localdata, stake_frac=stake_frac_cli)
             report["oppcost"] = cost
             if not args.json:
                 print("\n[OPPCOST] what the card's own rules cost it — same pools, same days, same staking, one rule relaxed")
                 print(f"  {'rule change':<44}{'tickets':>8}{'d ROI':>9}{'d log g/day':>13}{'95% CI':>22}{'p':>7}{'n':>4}  verdict")
                 for row in cost.get("rule_variants") or []:
                     roi = f"{row['delta_flat_roi']:+.1%}" if row["delta_flat_roi"] is not None else "-"
                     ci = row["ci95"]
                     ci_txt = f"[{ci[0]:+.4f},{ci[1]:+.4f}]" if ci else "-"
                     p_txt = f"{row['p_variant_better']:.2f}" if row["p_variant_better"] is not None else "-"
                     print(
@@ -601,21 +646,21 @@ def main(argv: Optional[List[str]] = None) -> int:
                         " the card chooses from."
                     )
                 print(f"[OPPCOST] {cost.get('low_sample_flag')}")
         if args.split:
             if args.split.strip().lower() == "soccer":
                 leagues = list(SOCCER_LEAGUES)
                 group_label = f"soccer ({len(leagues)} football lanes)"
             else:
                 leagues = [part.strip() for part in args.split.split(",") if part.strip()]
                 group_label = ", ".join(leagues)
-            split = card_league_split(localdata, leagues)
+            split = card_league_split(localdata, leagues, stake_frac=stake_frac_cli)
             report["split"] = split
             if not args.json:
                 print(f"\n[SPLIT] does the card do better on days that carry {group_label}?")
                 if not split.get("days_with"):
                     print(f"  {split.get('verdict')}")
                 else:
                     print(f"  {'arm':<20}{'days':>5}{'tickets':>8}{'W-L':>9}{'staked':>10}{'ROI':>9}{'mean/day':>10}")
                     for label, key in (("day carried it", "with_group"), ("day did not", "without_group")):
                         arm = split["summary"][key]
                         if not arm["days"]:
@@ -657,21 +702,21 @@ def main(argv: Optional[List[str]] = None) -> int:
                             f"  legs: {ing['legs']} staked legs from it {ing['flat_roi']:+.1%} flat"
                             f" ({ing['hit_rate']:.0%} hit) vs {oth_l['legs']} others"
                             f" {oth_l['flat_roi']:+.1%} flat ({oth_l['hit_rate']:.0%} hit)"
                         )
                     print(
                         "  reading: the day buckets are an observation, not identification — the same"
                         " days can be good for every ticket. The counterfactual is the marginal value."
                     )
                 print(f"[SPLIT] {split.get('verdict')} {split.get('low_sample_flag') or ''}".rstrip())
         if args.rejects:
-            rejects = card_rejection_ledger(localdata)
+            rejects = card_rejection_ledger(localdata, stake_frac=stake_frac_cli)
             report["rejects"] = rejects
             if not args.json:
                 print("\n[REJECTS] every leg the evidence contains, by the gate that stopped it")
                 print(
                     f"  {'gate':<22}{'legs':>6}{'graded':>7}{'W-L':>11}{'flat ROI':>10}"
                     f"{'hit':>6}{'mean price':>12}"
                 )
                 for cell in rejects.get("census") or []:
                     roi = f"{cell['flat_roi']:+.1%}" if cell["flat_roi"] is not None else "-"
                     hit = f"{cell['hit_rate']:.0%}" if cell["hit_rate"] is not None else "-"
@@ -724,21 +769,21 @@ def main(argv: Optional[List[str]] = None) -> int:
                             f"  {row['stratum']:<22}{row['tickets']:>8}{row['delta_tickets']:>+10}"
                             f"{roi:>10}{row['mean_daily_log_growth_diff']:>+13.5f}{ci_txt:>22}"
                             f"{p_txt:>6}{row['paired_days']:>4}  {row['verdict']}"
                         )
                     print(
                         "  reading: the leg census is the unit the gate operates on, so it carries the"
                         " n; the day bootstrap is the same test at ticket level and is underpowered."
                     )
                 print(f"[REJECTS] {rejects.get('low_sample_flag')}")
         if args.sweep:
-            sweep = card_ranking_sweep(localdata, permutations=args.sweep_permutations)
+            sweep = card_ranking_sweep(localdata, permutations=args.sweep_permutations, stake_frac=stake_frac_cli)
             report["sweep"] = sweep
             if not args.json:
                 base = sweep["baseline"]
                 print("\n[SWEEP] is the card's book a result, or an artefact of the order it was built in?")
                 print(f"  {'ordering':<20}{'tickets':>8}{'W-L':>9}{'flat ROI':>10}{'log g/day':>12}{'vs production':>15}  same book")
                 rows = sorted(
                     sweep["rankings"],
                     key=lambda row: -(row["mean_log_growth_per_day"] or -1e9),
                 )
                 for row in rows:
@@ -908,21 +953,21 @@ def main(argv: Optional[List[str]] = None) -> int:
         if args.json:
             print(json.dumps(report, indent=2, sort_keys=True))
             return 0
         return 0
 
     if args.freezes and not (
         args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
         or args.permutations is not None
     ):
         hours = [float(part) for part in args.freezes.split(",") if part.strip()]
-        sweep = card_freeze_sweep(localdata, hours=hours)
+        sweep = card_freeze_sweep(localdata, hours=hours, stake_frac=stake_frac_cli)
         report["freezes"] = sweep
         if not args.json:
             print("\n[FREEZES] an extra slot between the afternoon and prime freeze, measured as a whole schedule")
             print(f"  {'slot':<8}{'freezes':>8}{'budget/freeze':>14}{'tickets':>8}{'flat ROI':>10}{'log g/day':>12}{'bank':>9}{'d log g':>10}")
             for row in sweep["rows"]:
                 slot = "none" if row["pre_evening_hour"] is None else f"{row['pre_evening_hour']:g}"
                 delta = row.get("delta_log_growth")
                 print(
                     f"  {slot:<8}{row['freezes']:>8}{row['budget_per_freeze']:>13.2%}"
                     f"{row['tickets']:>8}{row['flat_roi']:>+10.1%}"
@@ -941,21 +986,21 @@ def main(argv: Optional[List[str]] = None) -> int:
             )
         if args.json:
             print(json.dumps(report, indent=2, sort_keys=True))
             return 0
         return 0
 
     if args.permutations is not None and not (
         args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
     ):
         report["permutations"] = card_permutation_report(
-            localdata, permutations=args.permutations
+            localdata, permutations=args.permutations, stake_frac=stake_frac_cli
         )
         if not args.json:
             print("\n[PERMUTE] every ordering, on every pool the card could be handed — including the legs the gate refused")
             for arm in report["permutations"]["arms"]:
                 base = arm["baseline"]
                 print(
                     f"\n  arm: {arm['arm']} — {base['tickets']} tickets, {base['flat_roi']:+.1%} flat,"
                     f" log g/day {base['mean_log_growth_per_day']:+.5f}"
                 )
                 print(f"    {'ordering':<14}{'tickets':>8}{'W-L':>9}{'flat ROI':>10}{'log g/day':>12}{'rank':>6}")
@@ -997,20 +1042,92 @@ def main(argv: Optional[List[str]] = None) -> int:
             print(
                 "\n  reading: the production pool is itself a selection, so an ordering that wins there"
                 " may be winning because the bad prices were never on the board. Every permutation is a"
                 " distribution of N seeded shuffles, not an enumeration."
             )
         if args.json:
             print(json.dumps(report, indent=2, sort_keys=True))
             return 0
         return 0
 
+    if args.bank_check:
+        check = bank_check(localdata, days)
+        if args.json:
+            print(json.dumps(check, indent=2, sort_keys=True))
+            return 0 if check["ok"] else 1
+        print("\n[BANKS] real = the published ledger; settled = the receipts' own stakes graded here; today = today's staking rule on every date")
+        print(f"  {'lane':<16}{'bets':>5}{'real':>9}{'bets':>7}{'settled':>9}{'match':>7}{'stake rule':>12}{'bets':>7}{'today':>9}{'worst drop':>12}")
+        for row in check["lanes"]:
+            wrong = len(row["rule_mismatches"])
+            rule = f"{row['rule_checked'] - wrong}/{row['rule_checked']}"
+            print(f"  {row['lane']:<16}{row['real_settled']:>5}{row['real_bank']:>9.2f}{row['harness_settled']:>7}{row['harness_bank']:>9.2f}{'yes' if row['settle_ok'] else 'NO':>7}{rule:>12}{row['today_settled']:>7}{row['today_bank']:>9.2f}{row['today_max_drawdown']:>12.1%}")
+            for bad in row["rule_mismatches"]:
+                print(f"    {bad['date']}: real {bad['real']} harness {bad['harness']}")
+        print(f"\n[BANKS] {'every lane matches' if check['ok'] else 'MISMATCH'}")
+        return 0 if check["ok"] else 1
+    if args.closing:
+        closing = closing_report(localdata, days)
+        if args.json:
+            print(json.dumps(closing, indent=2, sort_keys=True))
+            return 0
+        if not closing["legs_on_file"]:
+            print("\n[CLOSING] no closing odds on file yet: scripts/clv_report.py writes localdata/_closing/ in the daily run")
+            return 0
+        print(f"\n[CLOSING] {closing['legs_on_file']} legs with closing odds on file; lanes: legs the model prefers, cards: every leg; only where a price was quoted after ours")
+        print(f"  {'legs':<22}{'lane':<16}{'legs':>6}{'games':>7}{'for us':>8}{'against':>9}{'same line':>11}{'mean CLV':>10}")
+        for row in closing["rows"]:
+            clv = "-" if row["mean_clv"] is None else f"{row['mean_clv']:+.2%}"
+            print(f"  {row['group']:<22}{row['lane']:<16}{row['legs']:>6}{row['games']:>7}{row['moved_for']:>8}{row['moved_against']:>9}{row['same_line']:>11}{clv:>10}")
+        return 0
+    if args.lane_sweep:
+        sweep = lane_knob_sweep(days)
+        if args.json:
+            print(json.dumps(sweep, indent=2, sort_keys=True))
+            return 0
+        print(f"\n[LANE SWEEP] return per 1u ticket, {sweep['settings_tried']} settings tried one at a time in each lane; {sweep['min_tickets']}+ settled tickets to be ranked")
+
+        def _cell(row: Dict[str, Any]) -> str:
+            roi = "-" if row["flat_roi"] is None else f"{row['flat_roi']:+.1%}"
+            return f"{row['settled']:>4} bets {row['wins']:>3} won {row['flat_profit']:>+8.2f}u {roi:>8}"
+
+        for row in sweep["lanes"]:
+            print(f"  {row['lane']:<16}{'as it runs today':<28}{_cell(row)}")
+            ranked = [setting for setting in row["settings"] if setting["rankable"]]
+            for setting in ranked[: args.top]:
+                print(f"  {'':<16}{setting['setting']:<28}{_cell(setting)}")
+            if not ranked:
+                print(f"  {'':<16}no other setting has {sweep['min_tickets']} settled tickets")
+        print("\n  all lanes pooled")
+        pooled = sweep["all_lanes"]
+        for label in sorted(pooled, key=lambda name: -(pooled[name]["flat_roi"] or -9.0)):
+            print(f"  {'':<16}{label:<28}{_cell(pooled[label])}")
+        print("\n  does picking each lane's best setting so far work on the next day?")
+        print(f"  {'':<16}{'best so far':<28}{_cell(sweep['chosen_on_earlier_days'])}")
+        print(f"  {'':<16}{'as it runs today':<28}{_cell(sweep['production_same_days'])}")
+        print(f"  {sweep['chosen_on_earlier_days']['days_that_differed']} day(s) differed; {sweep['note']}")
+        return 0
+    if args.ev_floors:
+        floors = ev_floor_report(localdata, days, stake_frac=stake_frac_cli)
+        if args.json:
+            print(json.dumps(floors, indent=2, sort_keys=True))
+            return 0
+        print(f"\n[EV FLOORS] every leg must be above the floor; growth per day at {stake_frac_cli:.0%}, paired by day with the surface as it runs today")
+        print(f"  {'surface':<32}{'floor':>7}{'tickets':>9}{'won':>5}{'flat':>9}{'ROI':>9}{'d log g':>10}{'95% CI':>22}{'p better':>10}")
+        for row in floors["rows"]:
+            floor = "none" if row["floor"] is None else f"{row['floor']:.0%}"
+            roi = "-" if row["flat_roi"] is None else f"{row['flat_roi']:+.1%}"
+            ci = "-" if row["ci95"] is None else f"[{row['ci95'][0]:+.4f}, {row['ci95'][1]:+.4f}]"
+            p = "-" if row["p_better"] is None else f"{row['p_better']:.1%}"
+            print(f"  {row['surface']:<32}{floor:>7}{row['settled']:>9}{row['wins']:>5}{row['flat_profit']:>+9.2f}{roi:>9}{row['mean']:>+10.5f}{ci:>22}{p:>10}")
+        print("  trailing-book legs: admitted although the book out-predicts the model; EDGE is its current rule on every date")
+        print(f"  {floors['note']}")
+        return 0
     if args.barbell and not (args.card or args.oppcost or args.split or args.rejects or args.sweep):
         report["barbell"] = lane_barbell_report(days, include_admitted=True)
         if not args.json:
             rows = report["barbell"]["lanes"]
             print("\n[BARBELL] every lane under its own ranking and under a barbell — same days, same staking")
             print(f"  {'lane':<16}{'days':>5}{'bank':>10}{'barbell':>10}{'delta':>10}{'tickets':>10}  flat ROI -> barbell")
             for row in rows:
                 base_roi = f"{row['base_flat_roi']:+.1%}" if row["base_flat_roi"] is not None else "-"
                 alt_roi = f"{row['barbell_flat_roi']:+.1%}" if row["barbell_flat_roi"] is not None else "-"
                 print(
@@ -1106,32 +1223,42 @@ def main(argv: Optional[List[str]] = None) -> int:
                 ci = ab.get("ci95") or [0,0]
                 print(f"\n[A/B] status={status} days={ab.get('comparable_days')} settled={ab.get('settled_days')}{flag}")
                 # The dict stores mean(A - B) and P(A > B); print those, not their
                 # mirror images. Both labels were flipped here, which read as
                 # "B is worse" whenever B was better.
                 print(f"  Δ mean log growth (A-B): {ab.get('mean_daily_log_growth_diff',0):+.4f}/day 95% CI [{ci[0]:+.4f}, {ci[1]:+.4f}] p(A>B)={ab.get('p_a_better',0):.2%}")
     else:
         spec = parse_variant(args.variant, base)
         res = replay(days, spec)
         report["replay"] = res
+        # An option that changes nothing must say so: four of them were accepted
+        # and dropped, and the output looked like a measurement of the setting.
+        plain = replay(days, base) if args.variant and spec != base else None
+        no_op = plain is not None and all(
+            plain[k] == res[k] for k in ("tickets_settled", "flat_profit", "total_wealth", "max_drawdown")
+        )
+        if args.variant:
+            report["variant_changed_nothing"] = no_op or spec == base
         report["spec"] = {**spec.__dict__}
         if not args.json:
             flag = res["low_sample_flag"]
             # thorough summary
             print(f"\n[REPLAY] {args.variant or 'live'} mode={report['mode']} settled_days={res['settled_days']} pending={res['pending_days']} no_ticket={res['no_ticket_days']} {flag}")
             if res["settled_days"] == 0:
                 print("  0 settled replayable days — wait for pool-equipped receipts to settle.")
             else:
                 print(f"  Record: {res['wins']}W-{res['losses']}L-{res['pushes']}P ({_fmt_rate(res['hit_rate']):>6s})  Flat: {res['flat_profit']:+.2f}u / {res['flat_staked']:.0f}u ({_fmt_pct(res['flat_roi']):>7s})")
                 print(f"  Wealth: bank={res['final_bank']:.1f} vault={res['skimmed_vault']:.1f} total={res['total_wealth']:.1f} peak={res['peak_wealth']:.1f} maxDD={res['max_drawdown']*100:+.1f}%")
                 print(f"  Growth: mean_log_g={res['mean_daily_log_growth']:+.4f}/day")
                 print(f"  Note: {res['note']}")
+                if report.get("variant_changed_nothing"):
+                    print(f"  NO EFFECT: {args.variant} gives the same tickets, stakes and bank as the run without it")
                 if args.slots_breakdown:
                     _print_slots_and_bands(res)
         if args.kelly_sweep:
             sweep = kelly_sweep(days, spec)
             report["kelly_sweep"] = sweep
             if not args.json:
                 print("\n[KELLY / DAILY DEPLOYMENT SWEEP]")
                 if not sweep or sweep[0]["settled_days"] == 0:
                     print("  0 settled replayable days.")
                 else:
diff --git a/src/bullion/clv.py b/src/bullion/clv.py
index 0344b6a..210e403 100644
--- a/src/bullion/clv.py
+++ b/src/bullion/clv.py
@@ -37,20 +37,21 @@ printed them; it reported zero closes forever and looked healthy.)
 There is no peeking rule inside the code. ``gate_met`` is reported per lane at
 ``CLOSE_GATE_N`` legs; quoting a verdict before that is a decision about the
 number, not something a reader should enforce by hiding it.
 """
 
 from __future__ import annotations
 
 import json
 import statistics
 from dataclasses import dataclass
+from datetime import timedelta
 from pathlib import Path
 from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
 
 from .models import BookQuote, parse_utc
 from .store import Store
 from .tickets import latest_quotes
 
 #: Legs with a real pre-tip close before a lane's medians are worth quoting.
 CLOSE_GATE_N = 30
 
@@ -386,10 +387,170 @@ def analyse(
     report: Dict[str, Any] = {
         "gate_n": CLOSE_GATE_N,
         "legs_total": len(rows),
         "games_queried": len(quotes_cache),
         "lanes": {lane: _summarise(lane_rows) for lane, lane_rows in sorted(by_lane.items())},
         "totals": _summarise(rows),
     }
     if detail:
         report["legs"] = [row.to_dict() for row in rows]
     return report
+
+
+# --- closing odds for every priced leg ----------------------------------------
+#
+# ``analyse`` reads the legs that were on settled lane tickets: about one priced leg
+# in twenty-five, and hardly any of the Bullion card's. A gate cannot be tuned on
+# the legs it let through alone, and closing odds live only in the warehouse, so they
+# are written out for every leg a receipt priced. One file per date, written once,
+# after the last fixture on it has tipped.
+
+CLOSING_DIR = "_closing"
+
+
+def closing_path(localdata: Path, date: str) -> Path:
+    return Path(localdata) / CLOSING_DIR / f"closing_{date}.json"
+
+
+def leg_key(league: Any, game_id: Any, market: Any, selection: Any, line: Any) -> Tuple[str, str, str, str, Optional[float]]:
+    """How a closing row is matched to a leg: by the bet itself, not by who picked it."""
+    return (
+        str(league or "").lower(),
+        str(game_id or ""),
+        normalise_market(market),
+        str(selection or "").lower(),
+        None if line is None else float(line),
+    )
+
+
+def priced_legs(localdata: Path) -> Dict[str, List[Dict[str, Any]]]:
+    """date -> every distinct leg the lane receipts of that date priced."""
+    out: Dict[str, Dict[tuple, Dict[str, Any]]] = {}
+    paths = sorted(Path(localdata).glob("*/auto_tickets_*_decision.json"))
+    paths += sorted(Path(localdata).glob("*/auto_tickets_*_no_bet.json"))
+    for path in paths:
+        try:
+            receipt = json.loads(path.read_text(encoding="utf-8"))
+        except (OSError, ValueError):
+            continue
+        for leg in receipt.get("candidate_pool") or []:
+            evidence = leg.get("price_evidence") or {}
+            price = evidence.get("selected_decimal_price") or (leg.get("book") or {}).get("selected_decimal_price")
+            if price is None or not leg.get("scheduled_utc"):
+                continue
+            league = str(leg.get("league") or path.parent.name).lower()
+            key = leg_key(league, leg.get("game_id"), leg.get("market"), leg.get("selection"), leg.get("line"))
+            out.setdefault(str(receipt.get("date")), {}).setdefault(
+                key,
+                {
+                    "league": league,
+                    "game_id": key[1],
+                    "market": key[2],
+                    "selection": str(leg.get("selection") or ""),
+                    "line": leg.get("line"),
+                    "book": evidence.get("book"),
+                    "frozen": price,
+                    "tip_utc": leg["scheduled_utc"],
+                },
+            )
+    return {date: list(legs.values()) for date, legs in out.items()}
+
+
+def _final_board(leg: Dict[str, Any], quotes: Sequence[BookQuote]) -> Tuple[Optional[float], Optional[float]]:
+    """The book's last pre-tip line and price for this side, wherever the line ended.
+
+    A total taken at 221.5 that closed at 218.5 has no close at its own number, and
+    that move is the most informative thing about it.
+    """
+    cutoff = parse_utc(leg["tip_utc"])
+    board = [
+        q for q in quotes
+        if q.pre_match and q.market == leg["market"] and parse_utc(q.observed_utc) < cutoff
+    ]
+    last = _prefer_book(sorted(latest_quotes(board), key=lambda q: not q.main_line), leg["selection"], leg.get("book"))
+    return (None, None) if last is None else (last.line, _price(last, leg["selection"]))
+
+
+def _odds(value: Optional[float]) -> Optional[float]:
+    return None if value is None else round(float(value), 4)
+
+
+def closing_rows(store: Store, legs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
+    cache: Dict[str, List[BookQuote]] = {}
+    rows: List[Dict[str, Any]] = []
+    for leg in legs:
+        if leg["game_id"] not in cache:
+            cache[leg["game_id"]] = store.quotes_for_game(leg["game_id"])
+        quotes = cache[leg["game_id"]]
+        row = leg_clv(leg, quotes)
+        last_line, last_price = _final_board(leg, quotes)
+        rows.append(
+            {
+                "league": row.league,
+                "game_id": row.game_id,
+                "market": row.market,
+                "selection": row.selection,
+                "line": row.line,
+                "open": _odds(row.open_price),
+                "close": _odds(row.close_price),
+                "close_utc": row.close_utc,
+                "last_line": last_line,
+                "last_price": _odds(last_price),
+                "status": row.status,
+            }
+        )
+    return rows
+
+
+def write_closing(store: Store, localdata: Path, now: str, *, max_dates: int = 5) -> List[str]:
+    """Write the dates that are over and not on file. Returns the dates written.
+
+    Over means noon UTC the next day as well as every known fixture tipped: a lane
+    that freezes in the evening has no receipt yet when the afternoon's games end.
+
+    ``max_dates`` bounds one tick; a backlog drains over the next few.
+    """
+    written: List[str] = []
+    for date, legs in sorted(priced_legs(localdata).items()):
+        path = closing_path(localdata, date)
+        if len(written) >= max_dates:
+            break
+        over = parse_utc(f"{date}T12:00:00Z") + timedelta(days=1)
+        if path.exists() or parse_utc(now) < over or any(parse_utc(leg["tip_utc"]) >= parse_utc(now) for leg in legs):
+            continue
+        rows = closing_rows(store, legs)
+        if not any(row["status"] == "with_close" for row in rows):
+            continue  # a cold warehouse must not leave a permanent empty file
+        path.parent.mkdir(parents=True, exist_ok=True)
+        body = ",\n".join(json.dumps(row, separators=(",", ":")) for row in rows)
+        path.write_text(f'{{"date":"{date}","captured_utc":"{now}","legs":[\n{body}\n]}}\n', encoding="utf-8")
+        written.append(date)
+    return written
+
+
+def market_move(leg_market: str, selection: str, line: Optional[float], price: float, row: Dict[str, Any]) -> Tuple[str, Optional[float]]:
+    """Which way the market went after we took a price: (for/against/flat, CLV).
+
+    CLV only exists where the book closed on the same line. Where the line itself
+    moved, the direction is read off the line; spread lines are home-oriented.
+    """
+    last_line = row.get("last_line")
+    if line is not None and last_line is not None and abs(float(last_line) - float(line)) > 1e-9:
+        up = float(last_line) > float(line)
+        wants_up = selection == "over" if leg_market == "total" else selection == "away"
+        return ("for" if up == wants_up else "against"), None
+    close = row.get("last_price") or row.get("close")
+    if not close:
+        return "unknown", None
+    clv = float(price) / float(close) - 1.0
+    return ("for" if clv > 1e-4 else "against" if clv < -1e-4 else "flat"), clv
+
+
+def read_closing(localdata: Path) -> Dict[tuple, Dict[str, Any]]:
+    """(date, *leg_key) -> closing row, over every date on file."""
+    out: Dict[tuple, Dict[str, Any]] = {}
+    for path in sorted((Path(localdata) / CLOSING_DIR).glob("closing_*.json")):
+        payload = json.loads(path.read_text(encoding="utf-8"))
+        for row in payload.get("legs") or []:
+            key = leg_key(row["league"], row["game_id"], row["market"], row["selection"], row["line"])
+            out[(payload["date"], *key)] = row
+    return out
diff --git a/src/bullion/replay.py b/src/bullion/replay.py
index 79b04d6..6bcab25 100644
--- a/src/bullion/replay.py
+++ b/src/bullion/replay.py
@@ -22,21 +22,21 @@ Thorough staking mirrors Ma_Golide Satellites forecasting/replay.py:
 """
 
 from __future__ import annotations
 
 import json
 import math
 import random
 import re
 from dataclasses import dataclass, replace
 from pathlib import Path
-from typing import Any, Dict, List, Optional, Sequence, Tuple
+from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
 
 from .calibration import DEFAULT_BRIER_CAP_2WAY
 from .tickets import (
     MAX_LEG_ODDS,
     MIN_LEG_ODDS,
     NO_BET_SCHEMA,
     ODDS_BANDS,
     PRICE_WEIGHT,
     RANKING_METRIC_BLEND,
     TICKET_SCHEMA,
@@ -69,34 +69,47 @@ class ReplaySpec:
     price_weight: Optional[float] = None
     min_combined_odds: Optional[float] = None
     max_combined_odds: Optional[float] = None
     ranking_metric: Optional[str] = None
     admit_refused: Optional[bool] = None
     max_claimed_edge: Optional[float] = None
     min_claimed_edge: Optional[float] = None
     edge_flag_threshold: Optional[float] = None
     forbid_alt_line_reuse: Optional[bool] = None
     forbid_opposing: Optional[bool] = None  # alias for forbid_conflicting_game_sides
+    #: ``False`` drops every leg that was let in past a gate because its lane was
+    #: cold. ``True`` cannot add legs a receipt refused, so it is the same as None.
     allow_provisional: Optional[bool] = None
+    #: ``False`` drops only the legs let in although the book out-predicts the
+    #: model on their market (``worse_than_book`` moved to provisional).
+    admit_trailing_book: Optional[bool] = None
     markets: Tuple[str, ...] = ()
     exclude_markets: Tuple[str, ...] = ()
     leagues: Tuple[str, ...] = ()
     allow_single_fallback: bool = True
     include_derived: bool = False
     stake_mode: str = "flat"
     stake_frac: float = 0.25
     daily_pct: Optional[float] = None  # alias for stake_frac
     kelly_frac: float = 0.25
     kelly_fraction: Optional[float] = None  # alias
     weights: Tuple[float, ...] = ()
     skim: float = 0.0
-    slots: int = 3
+    #: Equal shares the day's money is cut into. ``None`` is the card's own limit,
+    #: which is what the live allocator uses; a share nothing claims is not bet.
+    slots: Optional[int] = None
+    #: ``True`` puts money on tickets the sizing dial priced at zero.
+    fund_refused: bool = False
+    #: The runner's sibling rule: a position that could not pay for the ones beside
+    #: it is not bet. ``None`` applies it to receipts written under it, ``True`` to
+    #: every date, ``False`` to none.
+    sibling_cover: Optional[bool] = None
 
     def __post_init__(self) -> None:
         # alias resolution — daily_pct overrides stake_frac if explicitly set
         eff_stake_frac = self.stake_frac
         if self.daily_pct is not None:
             eff_stake_frac = float(self.daily_pct)
         eff_kelly_frac = self.kelly_frac
         if self.kelly_fraction is not None:
             eff_kelly_frac = float(self.kelly_fraction)
         # normalise stake_mode lower
@@ -317,84 +330,94 @@ def policy_limits(day: DayEvidence, spec: ReplaySpec) -> Dict[str, Any]:
         if spec.price_weight is not None
         else float(policy.get("price_weight") or PRICE_WEIGHT),
         "min_combined_odds": spec.min_combined_odds
         if spec.min_combined_odds is not None
         else policy.get("min_combined_odds"),
         "max_combined_odds": spec.max_combined_odds
         if spec.max_combined_odds is not None
         else policy.get("max_combined_odds"),
         "forbid_conflicting": bool(policy.get("forbid_conflicting_game_sides", True)) if spec.forbid_opposing is None else bool(spec.forbid_opposing),
         "require_disjoint_games": bool(policy.get("require_disjoint_games", False)),
-        "allow_provisional": spec.allow_provisional if spec.allow_provisional is not None else bool(policy.get("allow_provisional", True)),
     }
 
 
+def trails_book(row: Dict[str, Any]) -> bool:
+    """True when a leg was admitted although the book out-predicts the model on it."""
+    return "worse_than_book" in ((row.get("eligibility") or {}).get("provisional_reasons") or [])
+
+
 def _filter_pool(pool: Sequence[Dict[str, Any]], spec: ReplaySpec) -> List[Dict[str, Any]]:
-    if not spec.markets and not spec.exclude_markets and not spec.leagues and spec.min_leg_prob is None and not spec.include_derived:
+    if not spec.markets and not spec.exclude_markets and not spec.leagues and spec.min_leg_prob is None and not spec.include_derived and spec.allow_provisional is not False and spec.admit_trailing_book is not False:
         return list(pool)
     out: List[Dict[str, Any]] = []
     for row in pool:
         market = str(row.get("market") or "").lower()
         league = str(row.get("league") or "").lower()
         if spec.leagues and league and league not in spec.leagues:
             continue
         if spec.markets and market not in spec.markets:
             continue
         if spec.exclude_markets and market in spec.exclude_markets:
             continue
         if spec.min_leg_prob is not None:
             p = row.get("calibrated_probability")
             if p is None:
                 p = row.get("raw_probability")
             if p is None or float(p) < float(spec.min_leg_prob):
                 continue
+        if spec.allow_provisional is False and (row.get("eligibility") or {}).get("provisional_reasons"):
+            continue
+        if spec.admit_trailing_book is False and trails_book(row):
+            continue
         # derived rows disabled by default — Bullion does not mint derived spread rows,
         # but Satellites does; keep parity: when include_derived is False, drop them.
         if not spec.include_derived and row.get("derived"):
             continue
         out.append(row)
     return out
 
 
 ZERO_STAKE_CARD_DROPPED_FROM = 9
 """First receipt schema written by a runner that refuses an all-zero card.
 
 Commit e49cca1 (2026-12-15) added the refusal and bumped the receipt schema
 from 8 to 9 in the same change, so the stamp on a receipt says which rule
 produced it. Before that, a card where the dial sized every position at zero was
 published -- nhl 2026-12-14 holds one position at 0.000000 units -- and the
 rebuild has to keep it.
 """
 
 
 def _published_positions(
-    day: DayEvidence, positions: List[Dict[str, Any]]
+    day: DayEvidence, positions: List[Dict[str, Any]], *, fund_refused: bool = False
 ) -> List[Dict[str, Any]]:
     """Return the positions the runner would actually have published.
 
     The runner's test is the whole card, not each position: if every position on
     it weighs zero it publishes nothing, stamps the receipt
     ``no_position_may_carry_a_stake`` and leaves the per-row stake reason on the
     pool (``runner.run_lane``). Most zeros are not vetoes -- ``no_edge_after_record``,
     ``refused_before_sizing`` and ``trails_closing_line`` all size a leg at zero
     with ``admission_stake_vetoed_by`` left ``None`` -- so a per-position veto
     test cannot see them. That was the first shape of this fix: it read the veto
     field, missed the dialled-to-zero card, and left 2026-12-16 cfb rebuilding
     three singles against an empty receipt.
 
     ``_dial_weights`` is the same authority the runner uses, so "the card can
     carry no money" is decided once. ``None`` from it means the legs predate the
     field and no card was ever dialled -- no opinion, not no stake -- and those
     positions stay.
     """
     if not positions:
         return positions
+    if fund_refused:
+        return positions
     weights = _dial_weights(positions)
     if weights is None or any(weight > 0 for weight in weights):
         return positions
     schema = int(day.receipt.get("receipt_schema_version") or 0)
     return [] if schema >= ZERO_STAKE_CARD_DROPPED_FROM else positions
 
 
 def select_tickets(day: DayEvidence, spec: ReplaySpec = ReplaySpec()) -> List[Dict[str, Any]]:
     # league filter at evidence level: if spec.leagues defined and this day's league not in it, skip
     if spec.leagues and str(day.league).lower() not in spec.leagues:
@@ -420,34 +443,34 @@ def select_tickets(day: DayEvidence, spec: ReplaySpec = ReplaySpec()) -> List[Di
             distinct = len({str(r.get("game_id")) for r in rows})
             if distinct < int(limits["min_legs"]):
                 def _rank(row):
                     try:
                         imp = 1.0 / float(row.get("book", {}).get("selected_decimal_price") or 999)
                     except Exception:
                         imp = 999
                     return float(row.get("calibrated_probability") or 0) - imp
                 ranked = sorted(rows, key=_rank, reverse=True)
                 singles = []
-                for idx, row in enumerate(ranked[: min(3, len(ranked))]):
+                for idx, row in enumerate(ranked[: min(3, int(limits["limit"]))]):
                     price = float(row.get("book", {}).get("selected_decimal_price") or 0)
                     prob = float(row.get("calibrated_probability") or 0)
                     prov = bool((row.get("eligibility") or {}).get("provisional_sample_gate_bypassed"))
                     singles.append({
                         "acca_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                         "ticket_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                         "leg_count": 1,
                         "legs": [row],
                         "combined_decimal_odds": price,
                         "estimated_joint_win_probability": prob,
                         "provisional_sample_gate_bypassed": prov,
                     })
-                return _published_positions(day, singles)
+                return _published_positions(day, singles, fund_refused=spec.fund_refused)
         return []
     tickets = build_accas(
         rows,
         min_legs=limits["min_legs"],
         max_legs=limits["max_legs"],
         limit=limits["limit"],
         price_weight=limits["price_weight"],
         ranking_metric=limits["ranking_metric"],
         min_leg_odds=limits["min_leg_odds"],
         max_leg_odds=limits["max_leg_odds"],
@@ -464,35 +487,35 @@ def select_tickets(day: DayEvidence, spec: ReplaySpec = ReplaySpec()) -> List[Di
         distinct = len({str(r.get("game_id")) for r in rows})
         if distinct < int(limits["min_legs"]):
             def _rank(row):
                 try:
                     imp = 1.0 / float(row.get("book", {}).get("selected_decimal_price") or 999)
                 except Exception:
                     imp = 999
                 return float(row.get("calibrated_probability") or 0) - imp
             ranked = sorted(rows, key=_rank, reverse=True)
             singles = []
-            for idx, row in enumerate(ranked[: min(3, len(ranked))]):
+            for idx, row in enumerate(ranked[: min(3, int(limits["limit"]))]):
                 price = float(row.get("book", {}).get("selected_decimal_price") or 0)
                 prob = float(row.get("calibrated_probability") or 0)
                 prov = bool((row.get("eligibility") or {}).get("provisional_sample_gate_bypassed"))
                 singles.append({
                     "acca_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                     "ticket_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                     "leg_count": 1,
                     "legs": [row],
                     "combined_decimal_odds": price,
                     "estimated_joint_win_probability": prob,
                     "provisional_sample_gate_bypassed": prov,
                 })
-            return _published_positions(day, singles)
-    return _published_positions(day, tickets)
+            return _published_positions(day, singles, fund_refused=spec.fund_refused)
+    return _published_positions(day, tickets, fund_refused=spec.fund_refused)
 
 
 def _signature(
     tickets: Sequence[Dict[str, Any]], *, with_id: bool = True
 ) -> List[Tuple[str, ...]]:
     signatures: List[Tuple[str, ...]] = []
     for ticket in tickets:
         legs = tuple(str(leg.get("forecast_id")) for leg in ticket.get("legs") or [])
         if with_id:
             signatures.append((str(ticket.get("acca_id") or ticket.get("ticket_id")), *legs))
@@ -643,44 +666,81 @@ def _position_result(ticket: Dict[str, Any], outcomes: Dict[str, str]) -> Option
             continue
         price = row_price(leg)
         if price is None:
             return None
         effective *= price
     if all(outcome == "push" for outcome in leg_outcomes):
         return {"status": "push", "profit_odds": 1.0, "effective_odds": 1.0}
     return {"status": "win", "effective_odds": effective, "profit_odds": effective}
 
 
+#: First receipt schema written with the runner's sibling rule in force.
+SIBLING_COVER_FROM_SCHEMA = 9
+
+
+def staked_tickets(day: DayEvidence, spec: ReplaySpec) -> List[Dict[str, Any]]:
+    """The day's card without the tickets that would carry no money.
+
+    ``select_tickets`` rebuilds what was published, and a published ticket whose
+    legs the dial sized at zero is not a bet. Replaying them as bets is how the
+    harness came to count 114 lane tickets where 102 were staked. Legs the lane
+    refused were never sized for the card, so a replay that admits them funds them.
+    """
+    tickets = select_tickets(day, spec)
+    if not (spec.fund_refused or spec.admit_refused):
+        weights = _dial_weights(tickets)
+        if weights is not None:  # None: frozen before the dial existed
+            tickets = [ticket for ticket, weight in zip(tickets, weights) if weight > 0]
+    cover = spec.sibling_cover
+    if cover is None:
+        cover = int(day.receipt.get("receipt_schema_version") or 0) >= SIBLING_COVER_FROM_SCHEMA
+    if cover and tickets:
+        # Imported here: the runner owns the rule, and pulls in every provider.
+        from .runner import _enforce_day_coverage
+
+        accas = [t for t in tickets if len(t.get("legs") or []) > 1]
+        singles = [t for t in tickets if len(t.get("legs") or []) <= 1]
+        kept = _enforce_day_coverage(accas, singles, limit=int(policy_limits(day, spec)["limit"]))
+        tickets = [*kept[0], *kept[1]]
+    return tickets
+
+
+def _slots(day: DayEvidence, spec: ReplaySpec, n: int) -> int:
+    return max(int(spec.slots or policy_limits(day, spec)["limit"]), n)
+
+
 def _allocate_stakes(
     tickets: Sequence[Dict[str, Any]],
     *,
     bank: float,
     spec: ReplaySpec,
+    slots: int = 0,
 ) -> List[float]:
+    """Stakes for one card. ``daily_pct`` is the live rule: equal shares of the day."""
     n = len(tickets)
     if n == 0 or bank <= 0:
         return [0.0] * n
     if spec.stake_mode == "flat":
         return [1.0] * n
     if spec.stake_mode == "skim":
         return [0.1] * n
     if spec.stake_mode == "daily_pct":
         budget = bank * float(spec.stake_frac)
         if spec.weights:
             raw_w = [
                 float(spec.weights[i] if i < len(spec.weights) else spec.weights[-1])
                 for i in range(n)
             ]
             total_w = sum(raw_w)
             if total_w > 0:
                 return [budget * (w / total_w) for w in raw_w]
-        return [budget / n] * n
+        return [budget / max(slots, n)] * n
     if spec.stake_mode == "per_acca_pct":
         raw = [bank * float(spec.stake_frac)] * n
         cap = bank * 0.95
         total = sum(raw)
         if total > cap and total > 0:
             scale = cap / total
             return [s * scale for s in raw]
         return raw
     # kelly — shrunk fractional Kelly capped at stake_frac
     fracs: List[float] = []
@@ -696,48 +756,20 @@ def _allocate_stakes(
             continue
         full_k = edge / (odds - 1.0)
         fracs.append(float(spec.kelly_frac) * full_k)
     total_f = sum(fracs)
     if total_f > float(spec.stake_frac) and total_f > 0:
         scale = float(spec.stake_frac) / total_f
         fracs = [f * scale for f in fracs]
     return [bank * f for f in fracs]
 
 
-def _stake(
-    spec: ReplaySpec, ticket: Dict[str, Any], bank: float, slots: int
-) -> float:
-    # legacy per-ticket helper kept for _day_growth parity — delegates to list allocator for consistency
-    # slots is legacy Bullion cap; thorough allocator uses actual n, so we mimic single-ticket daily split
-    if spec.stake_mode == "flat":
-        return 1.0
-    if spec.stake_mode == "skim":
-        return 0.1
-    if spec.stake_mode == "daily_pct":
-        # if slots provided, use bank*stake_frac/slots legacy; else 1-ticket => bank*frac
-        # thorough path uses _allocate_stakes; this helper is for single-ticket day growth
-        return bank * float(spec.stake_frac) / max(slots, 1)
-    if spec.stake_mode == "per_acca_pct":
-        return bank * float(spec.stake_frac)
-    # kelly
-    probability = float(ticket.get("estimated_joint_win_probability") or 0.0)
-    price = float(ticket.get("combined_decimal_odds") or 1.0)
-    if probability <= 0 or price <= 1.0:
-        return 0.0
-    edge = probability * price - 1.0
-    if edge <= 0:
-        return 0.0
-    kelly = edge / (price - 1.0)
-    bank_slice = bank * float(spec.stake_frac) / max(slots, 1)
-    return min(bank * kelly * float(spec.kelly_frac), bank_slice, bank)
-
-
 def replay(
     days: Sequence[DayEvidence],
     spec: ReplaySpec = ReplaySpec(),
     *,
     starting_bank: float = 100.0,
 ) -> Dict[str, Any]:
     """Thorough replay — mirrors Satellites forecasting/replay.replay.
 
     Tracks vault/skim, peak/drawdown, slot and odds-band breakdowns, and
     flat staking baselines alongside the requested staking.
@@ -757,39 +789,39 @@ def replay(
     tickets_settled = 0
     no_ticket_days = 0
     daily_records: List[Dict[str, Any]] = []
     slot_stats: Dict[int, Dict[str, Any]] = {}
     band_stats: Dict[str, Dict[str, Any]] = {
         label: {"wins": 0, "losses": 0, "pushes": 0, "staked": 0.0, "profit": 0.0}
         for label, _, _ in ODDS_BANDS
     }
     # For backward compat keys
     for day in days:
-        tickets = select_tickets(day, spec)
+        tickets = staked_tickets(day, spec)
         if not tickets:
             no_ticket_days += 1
             continue
         tickets_rebuilt += len(tickets)
         graded = [_position_result(t, day.outcomes_by_fid) for t in tickets]
         settled = [
             (t, g)
             for t, g in zip(tickets, graded)
             if g is not None and g["status"] in {"win", "loss", "push"}
         ]
         pending_here = sum(1 for g in graded if g is None)
         if pending_here:
             pending_days += 1
         if not settled:
             continue
         # allocate stakes for settled tickets only (pending not staked)
         settled_tickets = [t for t, _ in settled]
-        stakes = _allocate_stakes(settled_tickets, bank=bank, spec=spec)
+        stakes = _allocate_stakes(settled_tickets, bank=bank, spec=spec, slots=_slots(day, spec, len(tickets)))
         day_profit = 0.0
         day_flat_pl = 0.0
         day_staked = sum(stakes)
         day_returned = 0.0
         day_ticket_ids: List[str] = []
         for idx, ((ticket, result), stake) in enumerate(zip(settled, stakes), 1):
             day_ticket_ids.append(str(ticket.get("ticket_id") or ticket.get("acca_id") or idx))
             status = result["status"]
             eff = float(result["effective_odds"]) if status == "win" else 1.0
             # thorough flat baseline per position (1u)
@@ -970,22 +1002,22 @@ def compare_variants(
     spec_b: ReplaySpec,
     *,
     iterations: int = 2000,
     seed: int = 20261126,
 ) -> Dict[str, Any]:
     """Paired day-block bootstrap over the daily log-growth difference."""
     diffs: List[float] = []
     identical = 0
     comparable = 0
     for day in days:
-        tickets_a = select_tickets(day, spec_a)
-        tickets_b = select_tickets(day, spec_b)
+        tickets_a = staked_tickets(day, spec_a)
+        tickets_b = staked_tickets(day, spec_b)
         if not tickets_a and not tickets_b:
             continue
         comparable += 1
         if _signature(tickets_a, with_id=False) == _signature(tickets_b, with_id=False):
             identical += 1
         result_a = _day_growth(tickets_a, day, spec_a)
         result_b = _day_growth(tickets_b, day, spec_b)
         # A day one arm declines to bet is a FLAT day for that arm (log growth
         # 0.0), not a day that drops out of the comparison. Skipping it excludes
         # exactly the days a filter earns its keep by sitting out — the floor's
@@ -1000,20 +1032,21 @@ def compare_variants(
             continue
         diffs.append(result_a - result_b)
     if comparable and identical == comparable:
         # also check sizing same — if only sizing differs, not a no-op (Satellites logic)
         sizing_same = (
             spec_a.stake_mode == spec_b.stake_mode
             and spec_a.stake_frac == spec_b.stake_frac
             and spec_a.kelly_frac == spec_b.kelly_frac
             and spec_a.weights == spec_b.weights
             and spec_a.skim == spec_b.skim
+            and spec_a.slots == spec_b.slots
         )
         if sizing_same:
             return {
                 "status": "no_op",
                 "reason": "variants select identical tickets on every comparable day",
                 "comparable_days": comparable,
             }
     if not diffs:
         return {
             "status": "insufficient",
@@ -1034,21 +1067,21 @@ def compare_variants(
     }
 
 
 def _day_growth(
     tickets: Sequence[Dict[str, Any]], day: DayEvidence, spec: ReplaySpec
 ) -> Optional[float]:
     if not tickets:
         return None
     bank = 100.0
     # use thorough allocator for single day
-    stakes = _allocate_stakes(tickets, bank=bank, spec=spec)
+    stakes = _allocate_stakes(tickets, bank=bank, spec=spec, slots=_slots(day, spec, len(tickets)))
     profit = 0.0
     settled = 0
     for ticket, stake in zip(tickets, stakes):
         result = _position_result(ticket, day.outcomes_by_fid)
         if result is None:
             return None
         if result["status"] == "loss":
             profit -= stake
         elif result["status"] == "win":
             profit += stake * (float(result["effective_odds"]) - 1.0)
@@ -1171,57 +1204,67 @@ def replay_autobet(
         "record": record,
         "implausible_filtered": implausible,
         "low_sample": total_settled < 30,
         "low_sample_flag": "[LOW SAMPLE: n < 30]" if total_settled < 30 else "sample >= 30 settled bet-days",
         "note": "paper replay only; not a forecast of future returns",
         "wins": total_wins,
         "losses": total_losses,
     }
 
 
-def _card_day_series(
-    record: Sequence[Dict[str, Any]], key: str
-) -> List[Tuple[str, float, float, int, int, int, int]]:
-    """(date, settled profit, settled stake, settled n, pending n) for one card.
+#: (date, profit, stake, settled, pending, won, lost, flat profit) for one card-day.
+CardDay = Tuple[str, float, float, int, int, int, int, float]
+
+
+def ticket_flat_profit(ticket: Dict[str, Any]) -> float:
+    """A settled ticket's result per 1u staked on it."""
+    stake = float(ticket.get("stake") or 0.0)
+    return float(ticket.get("profit") or 0.0) / stake if stake else 0.0
+
+
+def _card_day_series(record: Sequence[Dict[str, Any]], key: str) -> List[CardDay]:
+    """One row per date for one card.
 
-    ``profit`` is returned in the card's own staked units, which is what the
-    published bank is denominated in; a flat unit-per-ticket reading divides it
-    by ``stake`` at the summary, never here.
+    ``profit`` is in the card's own staked units, which is what the published bank
+    is denominated in. Flat profit is summed ticket by ticket here because it
+    cannot be recovered later: a day's profit over its stake is that day's average
+    return, and tickets in one day carry different stakes.
     """
-    out: List[Tuple[str, float, float, int, int, int, int]] = []
+    out: List[CardDay] = []
     for row in record:
         tickets: List[Dict[str, Any]] = []
         if key == "all":
             for card in (row.get("cards") or {}).values():
                 tickets.extend(card.get("tickets") or [])
         else:
             tickets = list((row.get("cards") or {}).get(key, {}).get("tickets") or [])
         settled = [t for t in tickets if t.get("profit") is not None]
         stake = sum(float(t.get("stake") or 0.0) for t in settled)
         profit = sum(float(t.get("profit") or 0.0) for t in settled)
         won = sum(1 for t in settled if float(t.get("profit") or 0.0) > 0.0)
         out.append(
             (
                 str(row.get("date")),
                 profit,
                 stake,
                 len(settled),
                 len(tickets) - len(settled),
                 won,
                 len(settled) - won,
+                sum(ticket_flat_profit(t) for t in settled),
             )
         )
     return out
 
 
 def _card_summary(
-    series: Sequence[Tuple[str, float, float, int, int, int, int]],
+    series: Sequence[CardDay],
     *,
     starting_bank: float,
 ) -> Dict[str, Any]:
     """The same shape the lane replay reports, so the card can sit beside lanes."""
     bets = [row for row in series if row[3]]
     if not bets:
         return {
             "bet_days": 0,
             "tickets": sum(row[4] for row in series),
             "settled": 0,
@@ -1235,28 +1278,30 @@ def _card_summary(
             "max_drawdown": None,
             "low_sample": True,
             "low_sample_flag": "[LOW SAMPLE: n < 30]",
         }
     bank = float(starting_bank)
     peak = bank
     max_dd = 0.0
     growths: List[float] = []
     flat_profit = 0.0
     flat_staked = 0.0
-    for _date, profit, stake, n, _pending, _won, _lost in bets:
+    for _date, profit, _stake, n, _pending, _won, _lost, flat in bets:
         growths.append(math.log(max((bank + profit) / bank, 1e-9)))
         bank += profit
         peak = max(peak, bank)
         if peak > 0:
             max_dd = min(max_dd, bank / peak - 1.0)
         flat_staked += float(n)
-        flat_profit += (profit / stake) if stake else 0.0
+        # Used to add profit / stake for the whole day, i.e. one day's average, and
+        # then divide by tickets: a sum of 13 averages over 80 tickets.
+        flat_profit += flat
     mean_growth = sum(growths) / len(growths)
     return {
         "bet_days": len(bets),
         # tickets counts every ticket the card issued, open ones included, so it
         # can be checked against the card print (62 = 56 settled + 6 open).
         "tickets": sum(row[3] for row in series) + sum(row[4] for row in series),
         "settled": sum(row[3] for row in series),
         "wins": sum(row[5] for row in bets),
         "losses": sum(row[6] for row in bets),
         "pending": sum(row[4] for row in series),
@@ -1299,21 +1344,21 @@ def card_report(
     )
     record = base.get("record") or []
     cards: Dict[str, Any] = {}
     for key in ("edge", "model", "banker", "all"):
         if key != "all" and key not in (base.get("cards") or {}):
             continue
         series = _card_day_series(record, key)
         summary = _card_summary(series, starting_bank=starting_bank)
         if record:
             loo = []
-            for date, _p, _s, n, _pending, _won, _lost in series:
+            for date, _p, _s, n, _pending, _won, _lost, _flat in series:
                 if not n:
                     continue
                 without = [row for row in series if row[0] != date]
                 reduced = _card_summary(without, starting_bank=starting_bank)
                 loo.append(
                     {
                         "date": date,
                         "flat_roi": reduced["flat_roi"],
                         "mean_log_growth_per_day": reduced["mean_log_growth_per_day"],
                     }
@@ -1348,33 +1393,33 @@ CARD_RULE_VARIANTS: Tuple[Tuple[str, Dict[str, Any]], ...] = (
     ("league cap off (max_per_league 1->5)", {"max_per_league": 5}),
     ("more tickets (per_freeze 3->6)", {"tickets_per_freeze": 6}),
     ("odds floor off (min_leg_odds 1.30->1.00)", {"min_leg_odds": 1.00}),
     ("combined cap off (5.0->20.0)", {"max_combined": 20.0}),
     ("proven-lane legs 2->1", {"proven_lane_legs": 1}),
     ("EV bar off (min_ev 2%->0%)", {"min_ev": 0.0}),
 )
 
 
 def _card_daily_growth(
-    series: Sequence[Tuple[str, float, float, int, int, int, int]],
+    series: Sequence[CardDay],
     *,
     starting_bank: float,
 ) -> Dict[str, Optional[float]]:
     """date -> log growth for that bet-day, or None where the day has open tickets.
 
     ``None`` means unknown, not flat: a day whose tickets have not settled
     cannot be paired with anything, and treating it as a zero would pull every
     comparison toward "no difference".
     """
     out: Dict[str, Optional[float]] = {}
     bank = float(starting_bank)
-    for date, profit, _stake, n, pending, _won, _lost in series:
+    for date, profit, _stake, n, pending, _won, _lost, _flat in series:
         if pending:
             out[date] = None
             continue
         if not n:
             out[date] = 0.0  # bet no ticket that day: flat by construction
             continue
         out[date] = math.log(max((bank + profit) / bank, 1e-9))
         bank += profit
     return out
 
@@ -2303,21 +2348,21 @@ def card_ranking_sweep(
     for row in sorted(
         distinct,
         key=lambda cell: -(
             cell["mean_log_growth_per_day"]
             if cell["mean_log_growth_per_day"] is not None
             else -1e9
         ),
     )[:3]:
         series = series_by_label.get(row["label"]) or []
         drops = []
-        for date, _profit, _stake, n, _pending, _won, _lost in series:
+        for date, _profit, _stake, n, _pending, _won, _lost, _flat in series:
             if not n:
                 continue
             reduced = _card_summary(
                 [entry for entry in series if entry[0] != date], starting_bank=starting_bank
             )
             drops.append(
                 {
                     "date": date,
                     "flat_roi": reduced["flat_roi"],
                     "mean_log_growth_per_day": reduced["mean_log_growth_per_day"],
@@ -2631,21 +2676,21 @@ def market_capability_audit(localdata: Path, *, probe_path: Optional[Path] = Non
         },
         "answers": {
             "getting_all_prices": False,
             "replay_sees_new_markets": False,
             "new_markets_bettable": False,
             "why": (
                 "the pool carries three markets because nothing yet prices the rest: the board is "
                 "now swept every tick and its labelled rows are counted in prop_board_quotes, but "
                 "coverage still counts named-book quotes only, so a board price cannot admit a "
                 "market; BTTS rows on that board carry no side label and are dropped rather than "
-                "guessed, and the freeze holds until the 22nd"
+                "guessed, and the settings freeze holds until the 2027-01-03 review"
             ),
         },
         "note": (
             "can_bet is priced AND admitted; either alone is not a bet, and a market absent from "
             "prices_in_pool cannot be measured by any replay regardless of what it is allowed to do"
         ),
     }
 
 
 def lane_score_census(localdata: Path, *, soccer_only: bool = True) -> Dict[str, Any]:
@@ -2979,20 +3024,405 @@ def lane_barbell_report(
                 else None
             ),
         },
         "note": (
             "each lane is its own 100u paper bank, so banks are not comparable across lanes; "
             "the paired delta within a lane is the measurement"
         ),
     }
 
 
+#: First receipt schema whose stakes are equal shares of the card's slots. Schema 4
+#: split the whole day over the tickets it had; schema 8 was written under both.
+EQUAL_SLOTS_FROM_SCHEMA = 9
+
+
+def bank_check(localdata: Path, days: Sequence[DayEvidence]) -> Dict[str, Any]:
+    """Is the harness's money the real money?
+
+    ``check_parity`` proves the tickets and prices. This proves the other half:
+
+    * ``settle`` — each receipt's own stakes, graded by the harness, reach the bank
+      the performance ledger publishes;
+    * ``rule`` — on receipts written under today's staking rule, the harness's own
+      allocator at the real bank gives the receipt's stakes.
+
+    ``today`` is a different number on purpose: the lane replayed under today's
+    rule on every date, including those staked under an older one.
+    """
+    rows: List[Dict[str, Any]] = []
+    for lane in sorted({day.lane for day in days}):
+        ledger = _read_json(Path(localdata) / lane / "auto_tickets_performance.json") or {}
+        real_profit = float(ledger.get("profit_units") or 0.0)
+        real_n = int(ledger.get("settled_positions") or 0)
+        bank = 100.0
+        settled = 0
+        checked = 0
+        off: List[Dict[str, Any]] = []
+        lane_days = sorted((day for day in days if day.lane == lane), key=lambda day: day.date)
+        for day in lane_days:
+            booked = {
+                str(t.get("ticket_id") or t.get("acca_id")): float(t.get("stake_units") or 0.0)
+                for t in [*(day.receipt.get("accas") or []), *(day.receipt.get("singles") or [])]
+            }
+            before = bank
+            for ticket in select_tickets(day, ReplaySpec()):
+                stake = booked.get(str(ticket.get("ticket_id") or ticket.get("acca_id")), 0.0)
+                result = _position_result(ticket, day.outcomes_by_fid)
+                if stake <= 0 or result is None:
+                    continue
+                settled += 1
+                bank += {"win": stake * (float(result["effective_odds"]) - 1.0), "loss": -stake}.get(result["status"], 0.0)
+            if int(day.receipt.get("receipt_schema_version") or 0) < EQUAL_SLOTS_FROM_SCHEMA or not booked:
+                continue
+            spec = ReplaySpec(stake_mode="daily_pct", stake_frac=float(day.selection_policy.get("stake_frac") or 0.25))
+            tickets = staked_tickets(day, spec)
+            stakes = _allocate_stakes(tickets, bank=before, spec=spec, slots=_slots(day, spec, len(tickets)))
+            mine = sorted(round(s, 3) for s in stakes)
+            real = sorted(round(s, 3) for s in booked.values() if s > 0)
+            checked += 1
+            if len(mine) != len(real) or any(abs(x - y) > 0.01 for x, y in zip(mine, real)):
+                off.append({"date": day.date, "real": real, "harness": mine})
+        today = replay(lane_days, ReplaySpec(stake_mode="daily_pct"))
+        rows.append(
+            {
+                "lane": lane,
+                "real_settled": real_n,
+                "real_bank": round(100.0 + real_profit, 3),
+                "harness_settled": settled,
+                "harness_bank": round(bank, 3),
+                "settle_ok": settled == real_n and abs(bank - 100.0 - real_profit) < 0.01,
+                "rule_checked": checked,
+                "rule_mismatches": off,
+                "today_settled": today["tickets_settled"],
+                "today_bank": round(today["final_bank"], 3),
+                "today_max_drawdown": today["max_drawdown"],
+            }
+        )
+    return {"mode": "bank_check", "lanes": rows, "ok": all(r["settle_ok"] and not r["rule_mismatches"] for r in rows)}
+
+
+#: Smallest step above zero, so a 0 % floor refuses a leg priced at exactly zero.
+_ABOVE_ZERO = 1e-9
+
+
+def closing_report(localdata: Path, days: Sequence[DayEvidence]) -> Dict[str, Any]:
+    """Did the market move toward our picks after we took them?
+
+    A result is mostly luck; the closing price is a second opinion on every leg,
+    won or lost, so it can tell a good setting from a lucky one on far fewer bets.
+    Only legs the model prefers (EV above zero) and only prices quoted again after
+    ours was taken: the rest have no movement to read.
+    """
+    from .clv import leg_key, market_move, read_closing
+    from .placed import placed_tickets, read_log
+
+    closing = read_closing(localdata)
+    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
+
+    def add(group: str, lane: str, date: str, leg: Dict[str, Any]) -> None:
+        row = closing.get((date, *leg_key(leg["league"], leg["game_id"], leg["market"], leg["selection"], leg["line"])))
+        if row is None or not row.get("close_utc") or not leg["taken_utc"] or row["close_utc"] <= leg["taken_utc"]:
+            return
+        move, clv = market_move(str(leg["market"]), str(leg["selection"]).lower(), leg["line"], leg["price"], row)
+        if move != "unknown":
+            groups.setdefault((group, lane), []).append({"move": move, "clv": clv, "game": leg["game_id"]})
+
+    for day in days:
+        bet = {str(leg.get("forecast_id")) for t in staked_tickets(day, ReplaySpec()) for leg in t["legs"]}
+        for leg in day.candidate_pool:
+            price = row_price(leg)
+            p = leg.get("calibrated_probability")
+            p = leg.get("raw_probability") if p is None else p
+            if price is None or p is None or float(p) * price <= 1.0:
+                continue
+            if str(leg.get("forecast_id")) in bet:
+                group = "bet by the lanes"
+            elif (leg.get("eligibility") or {}).get("acca_eligible"):
+                group = "admitted, not bet"
+            else:
+                group = "refused"
+            book = leg.get("book") or {}
+            seen = {
+                "league": str(leg.get("league") or day.lane),
+                "game_id": leg.get("game_id"),
+                "market": leg.get("market"),
+                "selection": leg.get("selection"),
+                "line": leg.get("line"),
+                "price": price,
+                "taken_utc": book.get("observed_utc") or day.frozen_at,
+            }
+            add(group, "all", day.date, seen)
+            add(group, day.lane, day.date, seen)
+    for ticket in placed_tickets(read_log(localdata), {}):
+        for leg in ticket["legs"]:
+            add(f"{ticket['card'].upper()} card", "all", ticket["date"], {**leg, "game_id": leg["game"], "taken_utc": leg["cutoff"]})
+
+    rows = []
+    for (group, lane), legs in sorted(groups.items(), key=lambda kv: (kv[0][1] != "all", kv[0])):
+        clvs = [leg["clv"] for leg in legs if leg["clv"] is not None]
+        rows.append(
+            {
+                "group": group,
+                "lane": lane,
+                "legs": len(legs),
+                "games": len({leg["game"] for leg in legs}),
+                "moved_for": sum(leg["move"] == "for" for leg in legs),
+                "moved_against": sum(leg["move"] == "against" for leg in legs),
+                "same_line": len(clvs),
+                "mean_clv": round(sum(clvs) / len(clvs), 6) if clvs else None,
+            }
+        )
+    return {"mode": "closing", "legs_on_file": len(closing), "rows": rows}
+
+
+#: Every setting ``--lane-sweep`` tries, one at a time. Fixed here so a setting
+#: cannot be added because it won. A setting can only drop or re-combine legs the
+#: lane admitted: what the gates refused was never on the card at any setting.
+LANE_KNOBS: Tuple[Tuple[str, Dict[str, Any]], ...] = (
+    ("1 ticket a day", {"limit": 1}),
+    ("2 tickets a day", {"limit": 2}),
+    ("2 legs only", {"legs": 2}),
+    ("3 legs only", {"legs": 3}),
+    ("no singles", {"allow_single_fallback": False}),
+    ("leg odds from 1.40", {"min_leg_odds": 1.40}),
+    ("leg odds from 1.60", {"min_leg_odds": 1.60}),
+    ("leg odds from 1.80", {"min_leg_odds": 1.80}),
+    ("leg odds to 2.00", {"max_leg_odds": 2.00}),
+    ("leg odds to 2.50", {"max_leg_odds": 2.50}),
+    ("ticket odds to 3.00", {"max_combined_odds": 3.0}),
+    ("ticket odds to 4.00", {"max_combined_odds": 4.0}),
+    ("ticket odds to 8.00", {"max_combined_odds": 8.0}),
+    ("leg EV above 0%", {"min_claimed_edge": _ABOVE_ZERO}),
+    ("leg EV above 2%", {"min_claimed_edge": 0.02 + _ABOVE_ZERO}),
+    ("leg EV above 4%", {"min_claimed_edge": 0.04 + _ABOVE_ZERO}),
+    ("leg EV above 6%", {"min_claimed_edge": 0.06 + _ABOVE_ZERO}),
+    ("leg EV to 5%", {"max_claimed_edge": 0.05}),
+    ("leg EV to 10%", {"max_claimed_edge": 0.10}),
+    ("no moneyline", {"exclude_markets": ("moneyline",)}),
+    ("no spread", {"exclude_markets": ("spread",)}),
+    ("no total", {"exclude_markets": ("total",)}),
+    ("trailing-book legs out", {"admit_trailing_book": False}),
+    ("cold-start legs out", {"allow_provisional": False}),
+    ("rank by price blend", {"ranking_metric": "probability_price_blend"}),
+    ("rank by barbell", {"ranking_metric": "price_barbell"}),
+    ("dial off", {"fund_refused": True}),
+    ("sibling rule off", {"sibling_cover": False}),
+    ("sibling rule on every date", {"sibling_cover": True}),
+)
+
+
+def _lane_arm(days: Sequence[DayEvidence], spec: ReplaySpec) -> Dict[str, Tuple[float, ...]]:
+    """date -> flat result of each settled staked ticket."""
+    out: Dict[str, Tuple[float, ...]] = {}
+    for day in days:
+        results = [_position_result(t, day.outcomes_by_fid) for t in staked_tickets(day, spec)]
+        flat = tuple(
+            float(r["effective_odds"]) - 1.0 if r["status"] == "win" else -1.0 if r["status"] == "loss" else 0.0
+            for r in results
+            if r is not None
+        )
+        if flat:
+            out[day.date] = flat
+    return out
+
+
+def _flat(arm: Dict[str, Tuple[float, ...]], dates: Optional[Iterable[str]] = None) -> Tuple[int, float]:
+    picked = [x for d, xs in arm.items() if dates is None or d in dates for x in xs]
+    return len(picked), sum(picked)
+
+
+def lane_knob_sweep(
+    days: Sequence[DayEvidence],
+    *,
+    knobs: Sequence[Tuple[str, Dict[str, Any]]] = LANE_KNOBS,
+    min_tickets: int = 5,
+) -> Dict[str, Any]:
+    """Which setting returned most per ticket in each lane, and whether that carries.
+
+    Return per 1u ticket, so stake size and slots cannot win. With a few dozen
+    settings on a handful of tickets something always looks good, so the second
+    half asks the question the first cannot: on each day, take the setting that had
+    been best in that lane on EARLIER days only, and see what it returned next.
+    A setting needs ``min_tickets`` settled to be ranked at all.
+    """
+    rows: List[Dict[str, Any]] = []
+    chosen: List[float] = []
+    production: List[float] = []
+    pooled: Dict[str, List[float]] = {}
+    changed_days = 0
+    for lane in sorted({day.lane for day in days}):
+        lane_days = sorted((day for day in days if day.lane == lane), key=lambda day: day.date)
+        base = _lane_arm(lane_days, ReplaySpec())
+        arms = {label: _lane_arm(lane_days, ReplaySpec(**setting)) for label, setting in knobs}
+        n0, u0 = _flat(base)
+        for label, arm in (("as it runs today", base), *arms.items()):
+            pooled.setdefault(label, []).extend(x for xs in arm.values() for x in xs)
+        ranked = []
+        for label, arm in arms.items():
+            if arm == base:
+                continue
+            n, units = _flat(arm)
+            if not n:
+                continue
+            ranked.append(
+                {
+                    "setting": label,
+                    "settled": n,
+                    "wins": sum(1 for xs in arm.values() for x in xs if x > 0),
+                    "flat_profit": round(units, 4),
+                    "flat_roi": round(units / n, 6),
+                    "rankable": n >= min_tickets,
+                }
+            )
+        ranked.sort(key=lambda row: (not row["rankable"], -row["flat_roi"]))
+        rows.append(
+            {
+                "lane": lane,
+                "settled": n0,
+                "wins": sum(1 for xs in base.values() for x in xs if x > 0),
+                "flat_profit": round(u0, 4),
+                "flat_roi": round(u0 / n0, 6) if n0 else None,
+                "settings": ranked,
+                "no_effect": sorted(label for label, arm in arms.items() if arm == base),
+            }
+        )
+        everything = {"as it runs today": base, **arms}
+        for day in lane_days:
+            before = {d.date for d in lane_days if d.date < day.date}
+            scores = {}
+            for label, arm in everything.items():
+                n, units = _flat(arm, before)
+                if n >= min_tickets:
+                    scores[label] = units / n
+            if "as it runs today" not in scores:
+                continue  # no record to choose from yet
+            # ties go to the setting that is already live
+            pick = max(scores, key=lambda label: (scores[label], label == "as it runs today"))
+            got = everything[pick].get(day.date, ())
+            live = base.get(day.date, ())
+            chosen.extend(got)
+            production.extend(live)
+            changed_days += got != live
+
+    def cell(values: Sequence[float]) -> Dict[str, Any]:
+        n = len(values)
+        return {
+            "settled": n,
+            "wins": sum(1 for x in values if x > 0),
+            "flat_profit": round(sum(values), 4),
+            "flat_roi": round(sum(values) / n, 6) if n else None,
+        }
+
+    return {
+        "mode": "lane_knob_sweep",
+        "min_tickets": min_tickets,
+        "settings_tried": len(knobs),
+        "lanes": rows,
+        "all_lanes": {label: cell(values) for label, values in pooled.items()},
+        "chosen_on_earlier_days": {**cell(chosen), "days_that_differed": changed_days},
+        "production_same_days": cell(production),
+        "note": "the best of many settings on a few tickets is expected to look good; the forward test is the evidence",
+    }
+
+
+#: Leg EV floors for ``--ev-floors``. ``None`` is the card as it is; 0.0 means
+#: "strictly above zero". Fixed here so a floor cannot be re-drawn until it wins.
+EV_FLOORS: Tuple[Optional[float], ...] = (None, 0.0, 0.02, 0.04, 0.06, 0.08, 0.10)
+
+
+def _paired(diffs: Sequence[float]) -> Dict[str, Any]:
+    if not any(abs(d) > 1e-12 for d in diffs):
+        return {"mean": 0.0, "ci95": None, "p_better": None, "paired_days": len(diffs)}
+    boot = _bootstrap_mean(list(diffs), iterations=2000, seed=20261223)
+    return {"mean": boot["mean"], "ci95": boot["ci95"], "p_better": boot["p_positive"], "paired_days": len(diffs)}
+
+
+def ev_floor_report(
+    localdata: Path,
+    days: Sequence[DayEvidence],
+    *,
+    floors: Sequence[Optional[float]] = EV_FLOORS,
+    stake_frac: float = 0.25,
+) -> Dict[str, Any]:
+    """What each minimum leg EV would have done, to the lanes and to the cards.
+
+    Lanes run twice: on the legs they admitted, and with the legs whose book
+    out-predicts the model removed. EDGE runs under the rule in force from
+    ``EDGE_OBSERVED_FROM`` applied to every date, because its committed record on
+    earlier dates is a card that placed nothing. Every arm is paired by day with
+    its surface as it runs today, on log growth at ``stake_frac``.
+    """
+    mod = _autobet_module()
+    rows: List[Dict[str, Any]] = []
+
+    def add(surface: str, floor: Optional[float], n: int, won: int, flat: float, growth: Dict[Any, Optional[float]], base: Dict[Any, Optional[float]]) -> None:
+        diffs = [
+            (growth.get(k, 0.0) or 0.0) - (base.get(k, 0.0) or 0.0)
+            for k in sorted(set(growth) | set(base))
+            if growth.get(k, 0.0) is not None and base.get(k, 0.0) is not None
+        ]
+        rows.append(
+            {
+                "surface": surface,
+                "floor": floor,
+                "settled": n,
+                "wins": won,
+                "flat_profit": round(flat, 6),
+                "flat_roi": round(flat / n, 6) if n else None,
+                **_paired(diffs),
+            }
+        )
+
+    bases: Dict[str, Dict[Any, Optional[float]]] = {}
+    for surface, trailing in (("lanes", None), ("lanes, trailing-book legs out", False)):
+        for floor in floors:
+            spec = ReplaySpec(
+                stake_mode="daily_pct",
+                stake_frac=stake_frac,
+                min_claimed_edge=None if floor is None else floor + _ABOVE_ZERO,
+                admit_trailing_book=trailing,
+            )
+            result = replay(days, spec)
+            growth: Dict[Any, Optional[float]] = {}
+            for day in days:
+                tickets = staked_tickets(day, spec)
+                if tickets:  # a lane-day neither arm bet is not a pair, as in ``--ab``
+                    growth[(day.date, day.lane)] = _day_growth(tickets, day, spec)
+            # Every lane arm is paired with the lanes as they are, so the second
+            # block also prices removing the trailing-book legs.
+            base = bases.setdefault("lanes", growth)
+            add(surface, floor, result["tickets_settled"], result["wins"], result["flat_profit"], growth, base)
+
+    pool, _ = mod.load_pool(Path(localdata), mod.Rule())
+    since = min(pool) if pool else None
+    for key, knob in (("edge", "min_ev"), ("model", "model_min_ev")):
+        # EDGE always has a bar, so its reference arm is the bar it runs with.
+        grid = floors if key == "model" else (mod.Rule.min_ev, *(f for f in floors if f not in (None, mod.Rule.min_ev)))
+        for floor in grid:
+            value = 0.0 if floor is None else floor + _ABOVE_ZERO
+            rule = mod.Rule(**{knob: value, **({"edge_observed_from": since} if key == "edge" else {})})
+            arm_pool, _ = mod.load_pool(Path(localdata), rule)
+            record = mod.walk_forward(arm_pool, rule, stake_frac=stake_frac) if arm_pool else []
+            series = _card_day_series(record, key)
+            summary = _card_summary(series, starting_bank=100.0)
+            growth = dict(_card_daily_growth(series, starting_bank=100.0))
+            base = bases.setdefault(key, growth)
+            add(key, floor, summary["settled"], summary["wins"], summary["flat_profit"], growth, base)
+    return {
+        "mode": "ev_floors",
+        "stake_frac": stake_frac,
+        "rows": rows,
+        "note": "paper replay; the best of many floors is a lead, not a finding",
+    }
+
+
 def kelly_sweep(
     days: Sequence[DayEvidence],
     base_spec: ReplaySpec,
     *,
     fractions: Sequence[float] = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40),
 ) -> List[Dict[str, Any]]:
     """Sweep daily deployment fractions — mirrors Satellites kelly_sweep."""
     rows: List[Dict[str, Any]] = []
     for frac in fractions:
         spec = replace(base_spec, stake_mode="daily_pct", stake_frac=float(frac), daily_pct=float(frac))
diff --git a/tests/test_bullion_edge_observed.py b/tests/test_bullion_edge_observed.py
new file mode 100644
index 0000000..76ba861
--- /dev/null
+++ b/tests/test_bullion_edge_observed.py
@@ -0,0 +1,126 @@
+"""EDGE bets on a cell's observed edge, forward-only.
+
+Its bar used to be held against the shrunk edge, which no cell could reach, so the
+card never placed a ticket. The bar is unchanged; what it reads is not.
+"""
+
+from __future__ import annotations
+
+import importlib.util
+from pathlib import Path
+
+import pytest
+
+
+def _autobet():
+    path = Path(__file__).resolve().parents[1] / "scripts" / "bullion_autobet.py"
+    spec = importlib.util.spec_from_file_location("bullion_autobet_edge_test", path)
+    module = importlib.util.module_from_spec(spec)
+    spec.loader.exec_module(module)
+    return module
+
+
+BEFORE, FROM = "2026-12-23", "2026-12-24"
+
+
+def _leg(date=FROM, league="nba", game="a", **extra):
+    return {
+        "date": date, "league": league, "market": "moneyline", "game": game,
+        "home": "H", "away": "A", "selection": "home", "line": None, "book": "DraftKings",
+        "p": 0.55, "p_market": 0.50, "edge": 5.0, "price": 1.909,
+        "cutoff": f"{date}T10:00:00Z", "tip": f"{date}T18:00:00Z",
+        "grade": None, "is_fallback": False, **extra,
+    }
+
+
+def _stat(m, raw, shrunk=0.5, n=40):
+    """A cell that is flat overall and ``raw`` ahead on the side the model prefers."""
+    def cell(raw_pp, shrunk_pp):
+        return m.CellStat(n=n, games=n, class_edge_pp=shrunk_pp, raw_class_edge_pp=raw_pp,
+                          raw_class_edge_se=8.0, raw_slope=0.0, market_p=0.5)
+
+    stat = cell(0.0, 0.0)
+    stat.preferred = cell(raw, shrunk)
+    return stat
+
+
+def _edge(m, legs, stats):
+    spec = next(s for s in m.CARDS if s.key == "edge")
+    return [leg["game"] for leg in m.compose(legs, stats, m.Rule(), spec)[0]]
+
+
+def test_a_leading_cell_is_bet_from_the_effective_date_and_not_before():
+    m = _autobet()
+    stats = {("nba", "moneyline"): _stat(m, raw=6.0)}
+    assert m.EDGE_OBSERVED_FROM == FROM
+    assert _edge(m, [_leg(BEFORE)], stats) == []
+    assert _edge(m, [_leg(FROM)], stats) == ["a"]
+
+
+@pytest.mark.parametrize("raw, bets", [(3.0, False), (4.0, True), (-6.0, False)])
+def test_the_bar_is_still_two_per_cent_after_the_vig(raw, bets):
+    """At 1.909 on a 50% market, 3 pp is +1.2% and 4 pp is +3.1%."""
+    m = _autobet()
+    assert bool(_edge(m, [_leg()], {("nba", "moneyline"): _stat(m, raw=raw)})) is bets
+
+
+def test_a_cell_without_enough_legs_has_no_lead_to_follow():
+    m = _autobet()
+    assert _edge(m, [_leg()], {}) == []
+    thin = _stat(m, raw=30.0, shrunk=0.0, n=m._MIN_CELL_LEGS - 1)
+    assert _edge(m, [_leg()], {("nba", "moneyline"): thin}) == []
+
+
+def test_better_evidence_outranks_a_bigger_noisy_lead():
+    m = _autobet()
+    stats = {
+        ("nba", "moneyline"): _stat(m, raw=6.0, shrunk=1.4, n=72),
+        ("eng.1", "moneyline"): _stat(m, raw=9.5, shrunk=0.4, n=10),
+    }
+    legs = [_leg(league="eng.1", game="noisy"), _leg(league="nba", game="evidenced")]
+    assert _edge(m, legs, stats) == ["evidenced", "noisy"]
+
+
+def test_a_single_sided_price_is_still_refused():
+    m = _autobet()
+    stats = {("nba", "moneyline"): _stat(m, raw=6.0)}
+    assert _edge(m, [_leg(is_fallback=True)], stats) == []
+
+
+def test_the_header_describes_the_rule_the_date_ran_under():
+    m = _autobet()
+    spec = next(s for s in m.CARDS if s.key == "edge")
+    for date, proven in ((BEFORE, True), (FROM, False)):
+        record = m.walk_forward({date: [_leg(date)]}, m.Rule())
+        text = "\n".join(m._card_block(record, m.Rule(), spec))
+        assert ("proven an edge over the market" in text) is proven
+        assert ("nothing proven yet" in text) is proven
+
+
+def test_the_side_the_model_rates_below_the_market_is_never_bet():
+    m = _autobet()
+    stats = {("nba", "moneyline"): _stat(m, raw=6.0)}
+    against = _leg(p=0.45, selection="away", price=2.4)
+    assert _edge(m, [against], stats) == []
+    spec = next(s for s in m.CARDS if s.key == "edge")
+    chosen, _, _ = m.compose([against, _leg()], stats, m.Rule(), spec)
+    assert [leg["selection"] for leg in chosen] == ["home"]
+
+
+def test_a_lead_made_by_the_other_side_does_not_qualify_the_cell():
+    """ger.1 spreads: ahead overall, behind on the side the model picked."""
+    m = _autobet()
+    stat = _stat(m, raw=-23.0)
+    stat.raw_class_edge_pp = 6.0
+    assert _edge(m, [_leg()], {("nba", "moneyline"): stat}) == []
+
+
+def test_both_sides_of_a_game_cancel_in_the_cell_but_not_in_its_preferred_record():
+    m = _autobet()
+    legs = []
+    for i in range(12):
+        legs.append(_leg(BEFORE, game=str(i), grade=1.0))
+        legs.append(_leg(BEFORE, game=str(i), grade=0.0, p=0.45, selection="away"))
+    stat = m.cell_stats(legs, 4.0)[("nba", "moneyline")]
+    assert stat.raw_class_edge_pp == pytest.approx(0.0)
+    assert (stat.preferred.n, stat.preferred.raw_class_edge_pp) == (12, pytest.approx(50.0))
diff --git a/tests/test_bullion_model_floor.py b/tests/test_bullion_model_floor.py
index e9a2803..d19b412 100644
--- a/tests/test_bullion_model_floor.py
+++ b/tests/test_bullion_model_floor.py
@@ -179,21 +179,21 @@ def test_the_census_does_not_mutate_the_record_it_describes(tmp_path):
                "freezes": {}}]
     snapshot = [(leg.get("model_ev"), leg.get("field_games"), leg.get("field_rank")) for leg in legs]
     m.facets(record, {"2026-12-19": legs}, rule)
     assert [(leg.get("model_ev"), leg.get("field_games"), leg.get("field_rank")) for leg in legs] == snapshot
 
 
 def _edge_record(profits):
     """One EDGE ticket per value, one per date, settled."""
     record = []
     for i, profit in enumerate(profits):
-        date = f"2026-12-{9 + i:02d}"
+        date = f"d{i:03d}"
         legs = [{"league": "nba", "market": "total", "grade": 1.0 if profit > 0 else 0.0,
                  "price": 1.909, "p_market": 0.5, "edge": 0.0, "game": f"g{i}", "model_ev": 0.01}]
         record.append({
             "date": date,
             "pool": 1,
             "cards": {"edge": {"tickets": [{"freeze": "night", "legs": legs, "combined": 1.909,
                                             "profit": profit}]},
                       "model": {"tickets": []},
                       "banker": {"tickets": []}},
             "freezes": {},
@@ -201,26 +201,45 @@ def _edge_record(profits):
     return record
 
 
 def test_the_bar_sweep_anchors_on_the_card_and_calls_an_empty_arm_no_evidence():
     """The anchor is the record itself, so it cannot drift from the card it sweeps."""
     m = _autobet()
     rule = _rule(m, min_ev=0.02)
     record = _edge_record([1.0, 1.2, 0.8, 1.1, 0.9])
     text = m.bar_sweep(record, {"2026-12-09": []}, rule, arms=(0.02, 0.0))
     anchor_line, wider_line = text.splitlines()[3:5]
-    assert anchor_line.endswith("CANDIDATE")
+    assert anchor_line.endswith("LOW SAMPLE")       # five good days are not a candidate
     assert anchor_line.split()[1] == "5"            # the record's own five tickets
     assert wider_line.endswith("NO EVIDENCE")       # the wider arm bet nothing here
     assert "No paired test" in text
 
 
+def test_the_bar_sweep_verdict_needs_thirty_days_and_the_right_sign():
+    m = _autobet()
+    rule = _rule(m, min_ev=0.02)
+
+    def verdict(profits):
+        return m.bar_sweep(_edge_record(profits), {}, rule, arms=(0.02,)).splitlines()[3]
+
+    assert verdict([1.0, 1.2] * 14).endswith("LOW SAMPLE")
+    assert verdict([1.0, 1.2] * 15).endswith("CANDIDATE")
+    assert verdict([-1.0, -0.8] * 15).endswith("LOSING")
+
+
+def test_sweep_units_are_per_one_unit_not_per_card_stake():
+    m = _autobet()
+    record = _edge_record([1.0])
+    record[0]["cards"]["edge"]["tickets"][0].update(profit=4.0, stake=2.0)
+    assert m._daily_units(record, "edge") == [2.0]
+
+
 def test_a_one_day_arm_is_refused_an_interval_rather_than_given_a_wide_one():
     m = _autobet()
     rule = _rule(m, min_ev=0.02)
     text = m.bar_sweep(_edge_record([3.894]), {"2026-12-09": []}, rule, arms=(0.02,))
     row = text.splitlines()[3]
     assert row.endswith("SINGLE DAY")
     assert "n/a" in row
 
 
 def test_pending_tickets_are_not_counted_as_profit():
diff --git a/tests/test_harness_card.py b/tests/test_harness_card.py
index 0d68ddd..300fae2 100644
--- a/tests/test_harness_card.py
+++ b/tests/test_harness_card.py
@@ -16,76 +16,90 @@ from __future__ import annotations
 import sys
 from pathlib import Path
 
 import pytest
 
 ROOT = Path(__file__).resolve().parents[1]
 for path in (str(ROOT / "src"), str(ROOT / "scripts")):
     if path not in sys.path:
         sys.path.insert(0, path)
 
-from bullion.replay import _card_summary, card_report  # noqa: E402
+from bullion.replay import _card_day_series, _card_summary, card_report  # noqa: E402
 
 
 def test_summary_counts_tickets_not_days() -> None:
     """Three tickets on one day are 2W-1L, not one winning day."""
-    series = [("2026-12-12", 1.5, 3.0, 3, 0, 2, 1)]
+    series = [("2026-12-12", 1.5, 3.0, 3, 0, 2, 1, 1.5)]
     out = _card_summary(series, starting_bank=100.0)
     assert (out["wins"], out["losses"], out["settled"]) == (2, 1, 3)
     assert out["bet_days"] == 1
 
 
 def test_flat_roi_is_one_unit_per_ticket() -> None:
-    """Profit is in staked units; flat divides by stake, so stake size cannot flatter it."""
-    series = [("2026-12-12", 27.5, 25.0, 3, 0, 2, 1)]
-    out = _card_summary(series, starting_bank=100.0)
+    """Three tickets on 1u, 1u and 2u: +2u, -1u, -2u staked is -1u flat over 3.
+
+    Summing the day's profit over its stake (-0.25) and dividing by three tickets
+    is the reading this replaces: it shrinks every return towards zero by the
+    number of tickets a day holds.
+    """
+    tickets = [
+        {"profit": 2.0, "stake": 1.0},
+        {"profit": -1.0, "stake": 1.0},
+        {"profit": -2.0, "stake": 2.0},
+        {"profit": None, "stake": 5.0},
+    ]
+    record = [{"date": "2026-12-12", "cards": {"model": {"tickets": tickets}}}]
+    out = _card_summary(_card_day_series(record, "model"), starting_bank=100.0)
     assert out["flat_staked"] == 3.0
-    assert out["flat_profit"] == pytest.approx(1.1)
-    assert out["flat_roi"] == pytest.approx(1.1 / 3.0)
+    assert out["flat_profit"] == pytest.approx(0.0)
+    tickets[0]["profit"] = 5.0
+    out = _card_summary(_card_day_series(record, "model"), starting_bank=100.0)
+    assert out["flat_profit"] == pytest.approx(3.0)
+    assert out["flat_roi"] == pytest.approx(1.0)
 
 
 def test_log_growth_is_per_bet_day_and_compounds() -> None:
     series = [
-        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0),
-        ("2026-12-13", -10.0, 25.0, 1, 0, 0, 1),
+        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0, 0.4),
+        ("2026-12-13", -10.0, 25.0, 1, 0, 0, 1, -0.4),
     ]
     out = _card_summary(series, starting_bank=100.0)
     # log(110/100) and log(100/110) average to zero, not to the day-1 gain
     assert out["mean_log_growth_per_day"] == pytest.approx(0.0, abs=1e-9)
     assert out["final_bank"] == pytest.approx(100.0)
 
 
 def test_drawdown_tracks_the_card_bank() -> None:
     series = [
-        ("2026-12-12", 20.0, 25.0, 1, 0, 1, 0),
-        ("2026-12-13", -12.0, 25.0, 1, 0, 0, 1),
+        ("2026-12-12", 20.0, 25.0, 1, 0, 1, 0, 0.8),
+        ("2026-12-13", -12.0, 25.0, 1, 0, 0, 1, -0.48),
     ]
     out = _card_summary(series, starting_bank=100.0)
     # signed the way the lane replay signs it: bank sits 12u under its 120u peak
     assert out["max_drawdown"] == pytest.approx(-0.10)
     assert out["final_bank"] == pytest.approx(108.0)
     assert out["low_sample"] is True
 
 
 def test_open_tickets_count_as_issued_but_not_as_staked() -> None:
     """The card print says 62 tickets, 6 open; a ticket you hold is a ticket issued."""
-    series = [("2026-12-12", 10.0, 25.0, 3, 2, 2, 1)]
+    series = [("2026-12-12", 10.0, 25.0, 3, 2, 2, 1, 1.2)]
     out = _card_summary(series, starting_bank=100.0)
     assert (out["tickets"], out["settled"], out["pending"]) == (5, 3, 2)
     assert out["flat_staked"] == 3.0
 
 
 def test_no_bets_is_not_a_zero_effect_day() -> None:
     """Days the card did not bet are absent from the mean, not flat days inside it."""
     series = [
-        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0),
-        ("2026-12-13", 0.0, 0.0, 0, 0, 0, 0),
+        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0, 0.4),
+        ("2026-12-13", 0.0, 0.0, 0, 0, 0, 0, 0.0),
     ]
     out = _card_summary(series, starting_bank=100.0)
     assert out["bet_days"] == 1
     assert out["mean_log_growth_per_day"] == pytest.approx(0.09531018, abs=1e-8)
 
 
 @pytest.mark.parametrize("key", ["model", "banker", "all"])
 def test_the_published_card_accounts_for_every_ticket(key: str) -> None:
     """The card's arithmetic, not its totals.
 
@@ -155,23 +169,23 @@ def test_card_ranks_below_its_best_lane() -> None:
 
 from bullion.replay import (  # noqa: E402
     _bootstrap_mean,
     _card_daily_growth,
     card_opportunity_cost,
 )
 
 
 def test_daily_growth_treats_open_tickets_as_unknown_not_flat() -> None:
     series = [
-        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0),
-        ("2026-12-13", 0.0, 0.0, 0, 3, 0, 0),
-        ("2026-12-14", -5.0, 25.0, 1, 0, 0, 1),
+        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0, 0.4),
+        ("2026-12-13", 0.0, 0.0, 0, 3, 0, 0, 0.0),
+        ("2026-12-14", -5.0, 25.0, 1, 0, 0, 1, -0.2),
     ]
     growth = _card_daily_growth(series, starting_bank=100.0)
     assert growth["2026-12-12"] == pytest.approx(0.09531018, abs=1e-8)
     assert growth["2026-12-13"] is None
     # the pending day does not move the bank: 110 -> 105, not 100 -> 95
     assert growth["2026-12-14"] == pytest.approx(-0.04652002, abs=1e-8)
 
 
 def test_bootstrap_reports_nothing_for_identical_arms() -> None:
     out = _bootstrap_mean([0.0, 0.0, 0.0], iterations=200, seed=1)
diff --git a/tests/test_harness_options.py b/tests/test_harness_options.py
new file mode 100644
index 0000000..1b443fd
--- /dev/null
+++ b/tests/test_harness_options.py
@@ -0,0 +1,90 @@
+"""An option the harness accepts has to do something, or say that it did not.
+
+``stake_frac=0.04`` ran at 25 %, ``kelly_frac`` and ``allow_provisional`` were
+dropped, and ``--card --until`` printed the whole record. None of them failed.
+"""
+
+from __future__ import annotations
+
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+import bullion_autobet as autobet  # noqa: E402
+import replay_harness as harness  # noqa: E402
+from bullion.replay import ReplaySpec, _filter_pool, compare_variants, ev_floor_report, load_evidence, replay  # noqa: E402
+
+BASE = ReplaySpec(stake_mode="daily_pct", stake_frac=0.25, daily_pct=0.25, kelly_frac=0.25, kelly_fraction=0.25)
+
+
+@pytest.mark.parametrize("key", ["stake_frac", "daily_pct"])
+def test_either_name_sets_the_stake(key: str) -> None:
+    spec = harness.parse_variant(f"{key}=0.04", BASE)
+    assert (spec.stake_frac, spec.daily_pct) == (0.04, 0.04)
+
+
+@pytest.mark.parametrize("key", ["kelly_frac", "kelly_fraction"])
+def test_either_name_sets_kelly(key: str) -> None:
+    spec = harness.parse_variant(f"{key}=0.1", BASE)
+    assert (spec.kelly_frac, spec.kelly_fraction) == (0.1, 0.1)
+
+
+def test_two_names_that_disagree_are_refused() -> None:
+    with pytest.raises(SystemExit):
+        harness.parse_variant("stake_frac=0.04,daily_pct=0.25", BASE)
+    with pytest.raises(SystemExit):
+        harness.main(["--stake-frac", "0.04", "--daily-pct", "0.25"])
+
+
+def test_provisional_and_trailing_book_filters_drop_what_they_name() -> None:
+    clean = {"forecast_id": "a", "eligibility": {"acca_eligible": True, "provisional_reasons": []}}
+    cold = {"forecast_id": "b", "eligibility": {"acca_eligible": True, "provisional_reasons": ["prior_roi_insufficient_sample"]}}
+    trails = {"forecast_id": "c", "eligibility": {"acca_eligible": True, "provisional_reasons": ["worse_than_book"]}}
+    pool = [clean, cold, trails]
+    assert _filter_pool(pool, ReplaySpec()) == pool
+    assert _filter_pool(pool, harness.parse_variant("admit_trailing_book=false", BASE)) == [clean, cold]
+    assert _filter_pool(pool, harness.parse_variant("allow_provisional=false", BASE)) == [clean]
+    with pytest.raises(SystemExit):
+        harness.parse_variant("allow_provisional=true", BASE)
+
+
+@pytest.mark.parametrize("flag", ["--lane=nba", "--since=2026-12-12", "--until=2026-12-12"])
+def test_a_filter_the_card_cannot_honour_is_refused(flag: str) -> None:
+    with pytest.raises(SystemExit):
+        harness.main(["--card", flag])
+
+
+def test_a_variant_that_changes_nothing_says_so(capsys) -> None:
+    harness.main(["--stake-mode", "daily_pct", "--variant", "slots=3"])  # the live card's own limit
+    assert "NO EFFECT" in capsys.readouterr().out
+    harness.main(["--stake-mode", "daily_pct", "--variant", "stake_frac=0.04"])
+    assert "NO EFFECT" not in capsys.readouterr().out
+
+
+def test_ev_floor_rows_match_the_replay_they_summarise() -> None:
+    days = load_evidence(ROOT / "localdata")
+    rows = ev_floor_report(ROOT / "localdata", days, floors=(None, 0.02), stake_frac=0.04)["rows"]
+    by = {(row["surface"], row["floor"]): row for row in rows}
+    plain = replay(days, ReplaySpec(stake_mode="daily_pct", stake_frac=0.04))
+    assert by[("lanes", None)]["flat_profit"] == pytest.approx(plain["flat_profit"], abs=1e-5)
+    assert by[("lanes", None)]["mean"] == 0.0
+    ab = compare_variants(
+        days,
+        ReplaySpec(stake_mode="daily_pct", stake_frac=0.04, min_claimed_edge=0.02),
+        ReplaySpec(stake_mode="daily_pct", stake_frac=0.04),
+    )
+    assert by[("lanes", 0.02)]["mean"] == pytest.approx(ab["mean_daily_log_growth_diff"], abs=1e-6)
+    assert by[("lanes", 0.02)]["settled"] <= by[("lanes", None)]["settled"]
+    assert by[("lanes, trailing-book legs out", None)]["settled"] < by[("lanes", None)]["settled"]
+    assert by[("edge", 0.02)]["mean"] == 0.0
+
+
+def test_rehearsing_edge_early_does_not_move_the_committed_switch() -> None:
+    assert autobet.edge_observed_from(autobet.Rule()) == autobet.EDGE_OBSERVED_FROM
+    assert autobet.edge_observed_from(autobet.Rule(edge_observed_from="2026-12-09")) == "2026-12-09"
diff --git a/tests/test_lane_money.py b/tests/test_lane_money.py
new file mode 100644
index 0000000..0d6ebbe
--- /dev/null
+++ b/tests/test_lane_money.py
@@ -0,0 +1,97 @@
+"""The harness's lane money has to be the lanes' real money.
+
+It replayed 114 settled lane tickets where 102 were staked, and spread a day's
+stake over whatever was on the card. ``--parity`` passed throughout, because it
+compares tickets and prices, not stakes.
+"""
+
+from __future__ import annotations
+
+import sys
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+sys.path.insert(0, str(ROOT / "src"))
+
+from bullion.replay import (  # noqa: E402
+    DayEvidence,
+    ReplaySpec,
+    bank_check,
+    lane_knob_sweep,
+    load_evidence,
+    replay,
+    staked_tickets,
+)
+from bullion.tickets import _allocate_live_stakes, _dial_weights  # noqa: E402
+import bullion.replay as replay_module  # noqa: E402
+
+DAILY = ReplaySpec(stake_mode="daily_pct", stake_frac=0.25)
+
+
+def _ticket(name: str, odds: float, dial, legs: int = 2) -> dict:
+    eligibility = {} if dial is None else {"admission_stake": dial}
+    leg = {"forecast_id": name, "eligibility": eligibility, "book": {"selected_decimal_price": odds ** (1 / legs)}}
+    return {"ticket_id": name, "leg_count": legs, "legs": [dict(leg) for _ in range(legs)], "combined_decimal_odds": odds}
+
+
+def _day(monkeypatch, tickets, *, schema: int = 9, date: str = "2026-12-20", outcomes=None) -> DayEvidence:
+    monkeypatch.setattr(replay_module, "select_tickets", lambda day, spec=ReplaySpec(): list(tickets))
+    return DayEvidence(
+        date=date, lane="nba", league="nba", decision_id="d", frozen_at=f"{date}T00:00:00Z",
+        receipt={"receipt_schema_version": schema}, candidate_pool=[{}], selection_policy={"limit": 3},
+        outcomes_by_fid=outcomes or {t["ticket_id"]: "win" for t in tickets},
+    )
+
+
+def test_every_lane_reproduces_its_published_record_and_bank() -> None:
+    check = bank_check(ROOT / "localdata", load_evidence(ROOT / "localdata"))
+    assert [row["lane"] for row in check["lanes"] if not row["settle_ok"]] == []
+    assert [row["rule_mismatches"] for row in check["lanes"] if row["rule_mismatches"]] == []
+    assert sum(row["rule_checked"] for row in check["lanes"]) >= 21
+    for row in check["lanes"]:
+        assert row["today_settled"] == row["real_settled"], row["lane"]
+
+
+def test_a_ticket_sized_at_zero_is_not_a_bet_and_its_share_is_not_spent(monkeypatch) -> None:
+    tickets = [_ticket("a", 4.0, 0.01), _ticket("b", 4.0, 0.0), _ticket("c", 4.0, 0.02)]
+    result = replay([_day(monkeypatch, tickets)], DAILY)
+    assert (result["tickets_settled"], result["wins"], result["flat_profit"]) == (2, 2, pytest.approx(6.0))
+    live = _allocate_live_stakes(tickets, 100.0, "daily_pct", 0.25, 0.25, _dial_weights(tickets), 0.0, slots=3)
+    assert result["final_bank"] == pytest.approx(100.0 + sum(live) * 3.0)
+
+
+def test_cards_from_before_the_dial_keep_every_ticket(monkeypatch) -> None:
+    tickets = [_ticket("a", 4.0, None), _ticket("b", 1.5, None, legs=1)]
+    assert len(staked_tickets(_day(monkeypatch, tickets, schema=4), ReplaySpec())) == 2
+
+
+def test_the_sibling_rule_applies_from_its_own_receipts_unless_told_otherwise(monkeypatch) -> None:
+    """eng.1 2026-12-21: singles at 1.57 and 2.40, neither able to cover a card of three."""
+    tickets = [_ticket("a", 1.57, 0.04, legs=1), _ticket("b", 2.40, 0.01, legs=1)]
+    new, old = _day(monkeypatch, tickets), _day(monkeypatch, tickets, schema=8)
+    assert staked_tickets(new, ReplaySpec()) == []
+    assert len(staked_tickets(new, ReplaySpec(sibling_cover=False))) == 2
+    assert len(staked_tickets(old, ReplaySpec())) == 2
+    assert staked_tickets(old, ReplaySpec(sibling_cover=True)) == []
+
+
+def test_the_forward_choice_uses_earlier_days_only(monkeypatch) -> None:
+    """The setting that wins only on the last day must not be picked for that day."""
+    book = {
+        ("live", "2026-12-20"): ("w", "w"), ("late", "2026-12-20"): ("w", "l"),
+        ("live", "2026-12-21"): ("l",), ("late", "2026-12-21"): ("w",),
+    }
+
+    def tickets(day, spec=ReplaySpec()):
+        arm = "late" if spec.limit == 1 else "live"
+        return [_ticket(f"{kind}{i}", 3.0, 0.01) for i, kind in enumerate(book[(arm, day.date)])]
+
+    outcomes = {f"{kind}{i}": {"w": "win", "l": "loss"}[kind] for kind in "wl" for i in range(2)}
+    days = [_day(monkeypatch, [], date=date, outcomes=outcomes) for date in ("2026-12-20", "2026-12-21")]
+    monkeypatch.setattr(replay_module, "select_tickets", tickets)
+    sweep = lane_knob_sweep(days, knobs=(("late", {"limit": 1}),), min_tickets=2)
+    assert sweep["production_same_days"]["settled"] == 1
+    assert sweep["chosen_on_earlier_days"]["flat_profit"] == pytest.approx(-1.0)
+    assert sweep["lanes"][0]["settings"][0]["settled"] == 3
diff --git a/tests/test_permutations.py b/tests/test_permutations.py
index fd9b9a1..7ff214b 100644
--- a/tests/test_permutations.py
+++ b/tests/test_permutations.py
@@ -89,29 +89,32 @@ def test_permutation_report_covers_every_arm_and_pairs_by_ordering() -> None:
         assert arm["orderings"]
         assert arm["best_ordering"] in {row["label"] for row in arm["orderings"]}
         assert arm["permutations"]["variants"] == 2
     assert report["comparison"]
     for cell in report["comparison"]:
         assert cell["delta_log_growth"] == pytest.approx(
             (cell["arm_log_growth"] or 0.0) - cell["production_log_growth"], abs=1e-8
         )
 
 
-def test_barbell_wins_only_on_the_pool_that_never_showed_it_the_bad_prices() -> None:
-    """The finding: barbell's edge is an artefact of the gate's own selection."""
+def test_each_arm_names_its_own_best_ordering() -> None:
+    """``best_ordering`` is the arm's own maximum, whatever the vault says today.
+
+    This used to pin the finding itself: barbell best on production's pool only.
+    That was true of twelve dates and stopped being true as the vault grew, so it
+    failed on data and not on code. The finding is dated in the reports; the test
+    checks the arithmetic that produced it.
+    """
     report = card_permutation_report(ROOT / "localdata", permutations=0, grid=())
-    production, wider, widest = report["arms"]
-    assert production["best_ordering"] == "barbell"
-    assert wider["best_ordering"] != "barbell"
-    assert widest["best_ordering"] != "barbell"
-    assert production["barbell"]["mean_log_growth_per_day"] > 0
-    assert wider["barbell"]["mean_log_growth_per_day"] < 0
+    for arm in report["arms"]:
+        growth = {row["label"]: row["mean_log_growth_per_day"] for row in arm["orderings"]}
+        assert growth[arm["best_ordering"]] == max(g for g in growth.values() if g is not None)
 
 
 def test_lane_report_can_price_the_admitted_pool_too() -> None:
     days = load_evidence(ROOT / "localdata")
     totals = lane_barbell_report(days, include_admitted=True)["totals"]
     admitted = totals["admitted_pooled"]
     assert admitted is not None
     assert admitted["flat_roi"] is not None and admitted["barbell_flat_roi"] is not None
     assert admitted["barbell_flat_roi"] < admitted["flat_roi"]
 
diff --git a/tests/test_tuning_evidence.py b/tests/test_tuning_evidence.py
new file mode 100644
index 0000000..edb4961
--- /dev/null
+++ b/tests/test_tuning_evidence.py
@@ -0,0 +1,178 @@
+"""What a later tuning pass needs has to be on file, and has to stay as written.
+
+A rule change on 2026-12-14 rewrote five days of the Bullion card's record, and
+closing odds were kept for lane tickets only: 1 of BANKER's 27 legs had one.
+"""
+
+from __future__ import annotations
+
+import copy
+import json
+import sys
+from datetime import datetime, timezone
+from pathlib import Path
+
+import pytest
+
+ROOT = Path(__file__).resolve().parents[1]
+for path in (str(ROOT / "src"), str(ROOT / "scripts")):
+    if path not in sys.path:
+        sys.path.insert(0, path)
+
+import bullion_autobet as autobet  # noqa: E402
+import receipt_integrity as integrity  # noqa: E402
+from bullion.clv import market_move, read_closing, write_closing  # noqa: E402
+from bullion.models import BookQuote  # noqa: E402
+from bullion.placed import append_log, card_totals, log_path, placed_tickets, read_log  # noqa: E402
+from bullion.store import Store  # noqa: E402
+
+DATA = ROOT / "localdata"
+
+
+def _record():
+    pool, _ = autobet.load_pool(DATA, autobet.Rule())
+    return autobet.walk_forward(pool, autobet.Rule())
+
+
+def test_the_log_holds_the_cards_as_they_were_published() -> None:
+    """MODEL's 2026-12-13 card printed 39 tickets, 8 won, 31 lost, bank 85.257."""
+    log = [row for row in read_log(DATA) if row["date"] <= "2026-12-13"]
+    outcomes = {(d.date, str(f)): g for d in autobet.load_evidence(DATA) for f, g in d.outcomes_by_fid.items()}
+    totals = card_totals(placed_tickets(log, outcomes), "model")
+    assert (totals["tickets"], totals["won"], totals["lost"]) == (39, 8, 31)
+    assert totals["units"] == pytest.approx(85.257 - 100.0, abs=0.01)
+
+
+def test_a_rule_change_cannot_touch_a_freeze_on_file(tmp_path) -> None:
+    record = _record()
+    late = datetime(2027, 1, 1, tzinfo=timezone.utc)
+    rows = autobet.placed_rows(record, autobet.Rule(), late)
+    assert append_log(tmp_path, rows) == len(rows) > 0
+    before = log_path(tmp_path).read_bytes()
+    changed = copy.deepcopy(rows)
+    for row in changed:
+        row["cards"]["model"] = []
+    assert append_log(tmp_path, changed) == 0
+    assert log_path(tmp_path).read_bytes() == before
+
+
+def test_a_freeze_is_logged_only_once_it_has_passed() -> None:
+    record = _record()[-1:]
+    date = datetime.fromisoformat(record[0]["date"]).replace(tzinfo=timezone.utc)
+    rows = autobet.placed_rows(record, autobet.Rule(), date.replace(hour=15, minute=16))
+    assert [row["freeze"] for row in rows] == ["midday", "afternoon"]
+
+
+def test_every_logged_pick_carries_the_numbers_behind_it() -> None:
+    rows = autobet.placed_rows(_record(), autobet.Rule(), datetime(2027, 1, 1, tzinfo=timezone.utc))
+    legs = [leg for row in rows for tickets in row["cards"].values() for t in tickets for leg in t["legs"]]
+    assert legs
+    for leg in legs:
+        assert None not in (leg["forecast_id"], leg["price"], leg["p"], leg["p_market"], leg["cutoff"], leg["tip"])
+    assert any(leg["cell_observed_edge_pp"] is not None for leg in legs)
+    assert rows[0]["rule"]["min_ev"] == autobet.Rule.min_ev
+    json.dumps(rows)
+
+
+def test_a_pushed_leg_drops_out_and_an_open_one_keeps_the_ticket_open() -> None:
+    log = [{"date": "d", "freeze": "f", "cards": {"model": [
+        {"stake": 2.0, "combined": 4.0, "legs": [{"forecast_id": "a", "price": 2.0}, {"forecast_id": b, "price": 2.0}]}
+        for b in ("push", "open", "loss")
+    ]}}]
+    tickets = placed_tickets(log, {("d", "a"): "win", ("d", "push"): "push", ("d", "loss"): "loss"})
+    assert [t["flat"] for t in tickets] == [1.0, None, -1.0]
+
+
+def test_the_card_says_so_when_todays_rules_rebuild_a_different_past() -> None:
+    record, spec = _record(), next(s for s in autobet.CARDS if s.key == "banker")
+    same = [t for r in record for t in r["cards"]["banker"]["tickets"]]
+    won = sum(t["profit"] is not None and t["profit"] > 0 for t in same)
+    lost = sum(t["profit"] is not None and t["profit"] <= 0 for t in same)
+    totals = {"tickets": len(same), "won": won, "lost": lost, "open": 0, "units": 1.0}
+    assert autobet._as_placed_line(spec, record, {"banker": totals}) is None
+    assert "AS PLACED" in autobet._as_placed_line(spec, record, {"banker": {**totals, "tickets": len(same) + 1}})
+
+
+def test_the_audit_allows_lines_added_to_the_log_and_nothing_else(monkeypatch) -> None:
+    def audit(before: str, after: str, status: str = "M"):
+        monkeypatch.setattr(integrity, "_changes", lambda *a: [(status, integrity.PLACED_LOG, None)])
+        monkeypatch.setattr(integrity, "_content", lambda repo, ref, path: before if ref == "base" else after)
+        monkeypatch.setattr(integrity, "purge_marker", lambda *a: (False, "none"))
+        return integrity.audit(Path("."), "base", "head")[0]
+
+    assert audit("a\n", "a\nb\n") == []
+    assert audit("a\n", "c\nb\n")
+    assert audit("a\n", "", "D")
+
+
+# --- closing odds ---------------------------------------------------------------
+
+TIP = "2026-12-20T20:00:00Z"
+
+
+def _leg(selection: str, line, eligible: bool) -> dict:
+    return {
+        "forecast_id": f"{selection}{line}", "league": "nba", "game_id": "g1", "market": "total", "selection": selection,
+        "line": line, "scheduled_utc": TIP, "calibrated_probability": 0.6, "eligibility": {"acca_eligible": eligible},
+        "book": {"selected_decimal_price": 1.9}, "price_evidence": {"book": "DraftKings", "selected_decimal_price": 1.9},
+    }
+
+
+def _world(tmp_path):
+    lane = tmp_path / "nba"
+    lane.mkdir()
+    pool = [_leg("over", 221.5, True), _leg("under", 221.5, False)]
+    (lane / "auto_tickets_2026-12-20_no_bet.json").write_text(json.dumps({"date": "2026-12-20", "candidate_pool": pool}))
+    store = Store(tmp_path / "bullion.db")
+    store.record_quotes(
+        [
+            BookQuote("g1", "DraftKings", "total", seen, {"over": over, "under": 1.95}, line=line, pre_match=seen < TIP)
+            for seen, line, over in (
+                ("2026-12-20T10:00:00Z", 221.5, 1.95),
+                ("2026-12-20T18:00:00Z", 221.5, 1.80),
+                ("2026-12-20T19:30:00Z", 224.5, 1.90),
+                ("2026-12-20T20:30:00Z", 230.5, 1.10),
+            )
+        ],
+        "nba",
+    )
+    return store
+
+
+def test_refused_legs_get_closing_odds_too_and_never_a_price_from_after_the_tip(tmp_path) -> None:
+    store = _world(tmp_path)
+    assert write_closing(store, tmp_path, "2026-12-21T12:16:00Z") == ["2026-12-20"]
+    rows = read_closing(tmp_path)
+    assert {key[4] for key in rows} == {"over", "under"}
+    over = rows[("2026-12-20", "nba", "g1", "total", "over", 221.5)]
+    assert (over["open"], over["close"], over["last_line"], over["last_price"]) == (1.95, 1.80, 224.5, 1.90)
+
+
+def test_a_date_waits_until_it_is_over_and_is_written_once(tmp_path) -> None:
+    store = _world(tmp_path)
+    assert write_closing(store, tmp_path, "2026-12-20T21:16:00Z") == []  # evening lanes have not frozen yet
+    assert write_closing(store, tmp_path, "2026-12-21T12:16:00Z") == ["2026-12-20"]
+    assert write_closing(store, tmp_path, "2026-12-22T12:16:00Z") == []
+
+
+def test_an_empty_warehouse_leaves_no_file(tmp_path) -> None:
+    _world(tmp_path)
+    assert write_closing(Store(tmp_path / "cold.db"), tmp_path, "2026-12-21T12:16:00Z") == []
+
+
+@pytest.mark.parametrize(
+    ("market", "side", "line", "last_line", "last_price", "move"),
+    [
+        ("total", "over", 221.5, 224.5, 1.9, "for"),
+        ("total", "under", 221.5, 224.5, 1.9, "against"),
+        ("spread", "home", -3.5, -5.5, 1.9, "for"),  # home-oriented: we hold the cheaper number
+        ("spread", "away", -3.5, -5.5, 1.9, "against"),
+        ("moneyline", "home", None, None, 1.8, "for"),
+        ("moneyline", "home", None, None, 2.1, "against"),
+        ("moneyline", "home", None, None, 1.9, "flat"),
+    ],
+)
+def test_which_way_the_market_moved(market, side, line, last_line, last_price, move) -> None:
+    got, clv = market_move(market, side, line, 1.9, {"last_line": last_line, "last_price": last_price})
+    assert got == move
+    assert (clv is None) == (line != last_line)
````
