# stocks-race-24h-20261202-0400

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/liert/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/liert/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)

Dip-buying bot for the make.fun race "Race a tokenized stock trading bot
live for 24 hours": it trades the tokenized stocks NVDAX, QQQX, SPYX and
TSLAX on 1-minute bars, long only, starting from $1,000 paper money.

Strategy in one line: hold $250 each of QQQX/SPYX for the drift, and buy
60–90 bps dips in NVDAX/TSLAX (40% of equity) with a +120/−110 bps
take-profit/stop-loss and a 300-bar max hold. See `STRATEGY.md` for the dev
data, every strategy family tested, and the risks.

## Layout

- `main.py` — the bot (Python 3.13, standard library only). Speaks
  `agent-fun/bars-replay/v1` on stdin/stdout via the vendored SDK shim.
- `vendor/makefun_bars.py` — the kit's Python SDK shim, byte for byte
  (the kit explicitly allows vendoring it under `vendor/`).
- `STRATEGY.md` — what was tested and why this configuration was chosen.
- `LICENSE` — MIT.

## Local verification

The kit lives next to this repository in the build workspace; the commands
below assume it at `../kit` (adjust the path if you keep it elsewhere).
The verification replay (`work/driver.py`) is a build-time tool, not part
of this repository: it implements the RULES fill model in exact integer
arithmetic, spawns the bot, and reports net PnL, trades and max drawdown.

```sh
# 1. Drive the real bot through the exact replay (dev window)
python3 work/driver.py bot-repo/main.py
#    net PnL +$9.32, 24 trades, max drawdown 1.15% (run twice: the action
#    log sha256 must be identical — determinism check)

# 2. The kit's own grader (needs python3.13 on PATH)
cd kit
node cli/makefun.mjs grade-local --kit . --bot ../bot-repo --driver process
#    net PnL 9.318043 USDC, 24 trades, max drawdown 0.011531763,
#    guardrails met, L1 regrade reproduced byte for byte
```

## Rules the bot follows

- One reply per batch, echoing its `seq`; at most 16 orders per reply.
- Buys sized at 40% of equity, never past the 50% weight cap or the cash
  on hand; sells always empty the whole position (never under the $1
  minimum notional).
- `max_slippage_bps` 500 on every order; the dev window's open/close gaps
  average ~1 bp, so this never binds in practice.
- No network, no wall clock, no environment reads, no randomness: the same
  bars always yield the same orders.
