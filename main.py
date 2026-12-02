"""Dip-buy bot for make.fun "Race a tokenized stock trading bot live for 24 hours".

Trades NVDAX / QQQX / SPYX / TSLAX on 1-minute bars, long only, from $1,000
of paper money. Two layers, both decided only on closes seen so far:

1. Quiet core: $250 of QQQX and $250 of SPYX bought on the first tradable
   batch and held to the end. Their 1-minute moves are too small (a few bps)
   to ever clear a ~40 bps round trip, so they are never traded tactically;
   they harvest the slow drift, and each carries a -150 bps stop against its
   own fee-inclusive average cost in case the day turns against them.
2. Dip layer on the volatile pair: when NVDAX is 90 bps (TSLAX 55 bps)
   below its trailing 60-bar high and it holds no position, buy 40% of
   equity (capped by cash on hand and by the 50% weight cap). Sell the whole
   position at +120 bps over its fee-inclusive average cost, at -110 bps
   under it, or after 360 bars held.

Circuit breakers (race-window insurance; neither fires on the dev window):
two consecutive stop-losses on one symbol pause it for 120 bars, and an
equity drawdown over 4% from the running peak pauses all new entries for
240 bars.

All arithmetic is integer (prices are price_scale 7, quantities qty_scale 8,
money quote_scale 6). No clock, no environment, no randomness: the same
bars always produce the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

BPS = 10_000

# --- tunables (chosen by grid search on the frozen dev window) ---
CORE_SYMBOLS = ("QQQX", "SPYX")
CORE_NOTIONAL = 250_000_000          # $250 in quote units (1 USDC = 1e6)
CORE_STOP_BPS = 150                  # sell the core if it falls this far under cost
DIP_SYMBOLS = ("NVDAX", "TSLAX")
DIP_BPS = {"NVDAX": 90, "TSLAX": 55}  # buy when the close is this far under the 60-bar high
LOOKBACK = 60                        # bars of closes behind the dip trigger
BUY_FRACTION_BPS = 4000              # buy 40% of equity per dip
TAKE_PROFIT_BPS = 120
STOP_LOSS_BPS = 110
MAX_HOLD_BARS = 300
MAX_SLIPPAGE_BPS = 500
SL_PAUSE_BARS = 120                  # pause a symbol after 2 consecutive stop-losses
DRAWDOWN_PAUSE_BPS = 400             # pause all entries past this drawdown from peak
DRAWDOWN_PAUSE_BARS = 240


class DipBot:
    def __init__(self):
        self.closes = {s: [] for s in DIP_SYMBOLS}
        self.entry_bar = {}          # symbol -> seq the current position first appeared
        self.seen_positions = set()
        self.core_done = False
        self.stop_count = {s: 0 for s in DIP_SYMBOLS}
        self.paused_until = {s: -1 for s in DIP_SYMBOLS}
        self.peak_equity = 0
        self.entries_paused_until = -1

    def avg_price(self, state, symbol):
        """Fee-inclusive average cost per token, in price units (integer)."""
        holding = state.positions.get(symbol)
        if holding is None or holding.qty <= 0:
            return None
        # cost (quote units) -> price units: cost * 10^(qty+price) / (qty * 10^quote)
        quote_scale = state.hello["capital"]["quote_scale"]
        qty_scale = state.symbols[symbol]["qty_scale"]
        price_scale = state.symbols[symbol]["price_scale"]
        return holding.cost * 10 ** (qty_scale + price_scale) // (
            holding.qty * 10 ** quote_scale
        )

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        seq = state.seq
        orders = []

        # Track positions as they appear, so entry bars are the fill bars.
        for symbol in list(state.positions):
            if symbol not in self.seen_positions:
                self.seen_positions.add(symbol)
                self.entry_bar[symbol] = seq
        for symbol in list(self.seen_positions):
            if symbol not in state.positions:
                self.seen_positions.discard(symbol)
                self.entry_bar.pop(symbol, None)

        # Drawdown breaker on the running equity peak.
        if state.equity > self.peak_equity:
            self.peak_equity = state.equity
        if self.peak_equity > 0:
            drop_bps = (self.peak_equity - state.equity) * BPS // self.peak_equity
            if drop_bps >= DRAWDOWN_PAUSE_BPS and seq >= self.entries_paused_until:
                self.entries_paused_until = seq + DRAWDOWN_PAUSE_BARS

        # --- layer 1: quiet core, bought once on the first tradable batch ---
        if not self.core_done:
            self.core_done = True
            for symbol in CORE_SYMBOLS:
                if state.close(symbol) is not None and state.cash >= CORE_NOTIONAL:
                    orders.append({
                        "side": "buy", "symbol": symbol,
                        "notional_quote_units": CORE_NOTIONAL,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    })
        # Core stop: sell a core position that fell far under its own cost.
        for symbol in CORE_SYMBOLS:
            holding = state.positions.get(symbol)
            if holding is None:
                continue
            avg = self.avg_price(state, symbol)
            close = state.close(symbol)
            if avg is not None and close is not None:
                if close * BPS <= avg * (BPS - CORE_STOP_BPS):
                    orders.append({
                        "side": "sell", "symbol": symbol, "qty": holding.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    })

        # --- layer 2: dip buys on the volatile pair ---
        entries_paused = seq < self.entries_paused_until
        for symbol in DIP_SYMBOLS:
            close = state.close(symbol)
            if close is None:
                continue
            history = self.closes[symbol]
            history.append(close)
            if len(history) > LOOKBACK:
                history.pop(0)
            holding = state.positions.get(symbol)
            if holding is not None:
                avg = self.avg_price(state, symbol)
                if avg is None:
                    continue
                hit_tp = close * BPS >= avg * (BPS + TAKE_PROFIT_BPS)
                hit_sl = close * BPS <= avg * (BPS - STOP_LOSS_BPS)
                held_long = seq - self.entry_bar.get(symbol, seq) >= MAX_HOLD_BARS
                if hit_tp or hit_sl or held_long:
                    if hit_sl:
                        self.stop_count[symbol] += 1
                        if self.stop_count[symbol] >= 2:
                            self.paused_until[symbol] = seq + SL_PAUSE_BARS
                            self.stop_count[symbol] = 0
                    else:
                        self.stop_count[symbol] = 0
                    orders.append({
                        "side": "sell", "symbol": symbol, "qty": holding.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    })
                continue
            if entries_paused or seq < self.paused_until[symbol]:
                continue
            if len(history) < LOOKBACK:
                continue
            high = max(history)
            if (high - close) * BPS < DIP_BPS[symbol] * high:
                continue
            notional = state.equity * BUY_FRACTION_BPS // BPS
            notional = min(notional, state.cash, state.weight_room(symbol))
            if notional < 1_000_000:  # below the $1 minimum notional
                continue
            orders.append({
                "side": "buy", "symbol": symbol,
                "notional_quote_units": notional,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
        return orders


def main():
    bot = DipBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
