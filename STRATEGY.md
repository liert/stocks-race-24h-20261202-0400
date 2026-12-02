# Strategy: dip-buy the volatile pair, hold the quiet pair

## The dev window (2026-12-01 04:01 UTC → 2026-12-02 04:00 UTC, 1,440 1-minute bars)

| symbol | total return | 1m return stdev | flat bars | max 1m move |
|--------|-------------|----------------|-----------|-------------|
| NVDAX  | +0.15%      | 9.4 bps        | 15.8%     | +78 / −60 bps |
| TSLAX  | +1.33%      | 5.0 bps        | 36.2%     | +56 / −42 bps |
| QQQX   | +0.51%      | 2.1 bps        | 68.6%     | +16 / −22 bps |
| SPYX   | +0.22%      | 1.4 bps        | 52.1%     | +12 / −12 bps |

The window is a hard one: NVDAX jumps +3.78% in its second 4-hour block,
then grinds down in every later block (−0.74%, −0.79%, −1.37%). The whole
profit of every tested strategy comes from the first half; the second half
loses money for every dip-buying variant. A full-size round trip costs
about 37–42 bps (10 bps fee + 5 bps slippage each way, plus ~3–7 bps of
constant-product impact on a $250–400 trade), so a trade must catch a move
well above ~40 bps to pay.

## What was tested (all on the exact fill model, integer replay)

Every family below was run through a replay that implements the RULES fill
model exactly (fee 10 bps, slippage 5 bps, impact 1 + a/D with pool-walking,
fills at the next bar's open, flatten at the last close), then the final bot
was re-verified by driving the real `main.py` through the same replay and by
the kit's own `grade-local`.

| family | best dev net PnL | trades | verdict |
|--------|-----------------|--------|---------|
| buy-and-hold $250 × 4 | ~+$2.5 (est.) | 4 | fails the ≥20-trade guardrail |
| dip-buy NVDAX/TSLAX, 60/120/120, 25% equity | +$0.64 | 24 | barely positive |
| dip-buy, 40% equity, core $250 QQQX/SPYX | +$8.50 | 24 | strong; size + cash cap do the work |
| dip-buy, per-symbol dips (NVDAX 90, TSLAX 55), 40%, core $250, hold 300 | **+$9.32** | 24 | **chosen** |
| dip-buy, fixed $150–300 sizes | +$1.83 … +$4.47 | 22–24 | worse than % of equity |
| dip-buy, scale-in second tranche | −$2.17 … −$8.19 | 20–29 | averaging down into the grind loses |
| breakout above trailing high | −$2.81 … −$7.52 | 20–30 | buys the top, pays the round trip |
| momentum ride (trailing-return entry) | — | <20 | almost never trades |
| dip-buy + 240-bar trend filter | −$5.27 … −$10.07 | 20–22 | filter removes the good dips |
| dip-buy + $250×4 core merged | −$3.54 … −$5.78 | 23–30 | core sold by dip exits: churn |

Reference scores on the same replay: hold-cash $0.00 (0 trades). Every
frequently-trading baseline loses heavily on 1-minute bars: on the
previous day's window the kit's ema-cross baseline scored −$54.62 (158
trades) and momentum −$54.90 (91 trades) — the round-trip cost eats
trend-following alive.

## The chosen strategy

1. **Core (QQQX, SPYX):** on the first tradable batch, buy $250 of each
   and hold to the end, with a −150 bps stop against their fee-inclusive
   average cost (never fired on dev; pure race-window insurance). Their
   1-minute moves (stdev 1.4–2.1 bps, max ~22 bps) can never clear a ~40 bps
   round trip, so they are never traded tactically; they harvest the slow
   drift and add two guaranteed trades toward the 20-trade bar. The $500
   of core also caps dip sizing through the cash constraint: with only
   ~$500 cash left, at most one full-size dip position can be open at a
   time, which is what keeps the second-half grind from doing more damage.
2. **Dip layer (NVDAX, TSLAX):** when a symbol has no position and its
   close is at least 90 bps (NVDAX) or 55 bps (TSLAX) below its trailing
   60-bar high, buy 40% of equity (capped by cash and by the 50% weight
   cap). Sell the whole position when the close is +120 bps over its
   average cost (fees included), −110 bps under it, or after 300 bars
   held.
3. **Circuit breakers (never fired on dev, pure race-window insurance):**
   two consecutive stop-losses on one symbol pause it for 120 bars; an
   equity drawdown over 4% from its peak pauses all new entries for 240
   bars.

Dev-window result (real `main.py`, exact integer replay, confirmed twice
with identical action logs, and by the kit's `grade-local`):
**net PnL +$9.32, 24 trades, max drawdown 1.15%, fees $7.72, win rate
50%**. First half +$15.9, second half −$6.6 — the strategy wins in the
rally block and gives part of it back in the grind, as any long-only dip
strategy must. At 2× fees the dev net PnL is still +$1.74.

## Robustness and risks

* Parameter neighbourhood: at 40% size and $250 core, the box NVDAX dip
  70–90 / TSLAX dip 55 / TP 110–120 / SL 110–130 holds 39 of 81 configs
  profitable, with the top cluster at +$7.0 … +$8.5; the chosen point
  (+$9.32 at hold 300) sits at the top of that cluster, so treat the dev
  number as a favourable draw, not a promise. The family as a whole is
  positive on this window but its profit is concentrated in one rally
  block — a race window without such a block will likely score near zero
  or negative.
* The race window is unseen. If it trends down steadily, dip-buying will
  stop out repeatedly; the breakers cap that churn (120-bar pause after
  two stops, 240-bar pause past a 4% drawdown), but a down day can still
  lose money. If it is much quieter than dev, dip signals may fall below
  20 trades even with the 2 core buys — the main residual guardrail risk.
* No lookahead: every signal uses closes up to and including the current
  bar; fills happen at the next bar's open. No clock, no environment, no
  randomness — two runs on the same data produce byte-identical action logs.
