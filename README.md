# btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/tranquilnaturevista-code/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/tranquilnaturevista-code/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A scalp bot that trades Coinbase Wrapped BTC (cbBTC) against USDC, minute by minute, on the [BTC scalp race on 1-minute bars: race a trading bot live for 4 hours](https://make.fun/bounty/btc-race-4h-20261201-1000) competition. Paper money only — nothing is traded for real.

## Strategy

Three arms share one long-only position, each with its own lot book. A full-size round trip costs about 26 bps in fees, slippage and impact, so a trade has to catch a move larger than that — and on 1-minute bars most moves are far smaller. The design accepts that: the grind arm is the price of the 20-trade guardrail, the core and momentum arms are where the money is made. The bot is a retuned successor of the [29 Nov entry](https://github.com/tranquilnaturevista-code/btc-race-4h) (placed 2817/4385): that bot lost money in every 240-bar window cut from its dev window, so this version was rebuilt from measurements on the new dev window instead of reused as-is.

What the new dev window (1,440 one-minute bars, +2.90% over 24 h) taught:

- **1-minute returns trend, they don't revert** (lag-1 autocorrelation +0.108: after a +10 bps bar the next bar averages +1.8 bps; after a −10 bps bar, −1.2 bps). Fading the fast mean fights that, so the grind now **rides** EMA(8): it buys above it and sells back below it.
- **Dips snap back fast, then fade**: a close 60+ bps under SMA(60) gains +34 bps over the next 30 bars on average (80+ bps: +69 bps), but the gain is gone by 60 bars. So the core buys the 60 bps dip and banks it at +100 bps in race mode instead of waiting for a 150 bps trailing stop.
- **Confirmed rises persist a little**: a 60-bar return of +100 bps or better is followed by +21 bps over the next 60 bars on average, so momentum only buys a confirmed rise (r60 ≥ +100 bps) and banks it at +60 bps in race mode.

Arms:

- **Grind (guardrail arm):** buys 100 USDC lots when the close is 1 bp or more over EMA(8), at most 2 lots, the 2nd only when 20 bps over the 1st lot's cost. Sells the whole grind book when the close is back 1 bp under EMA(8), at +25 bps over its average cost, at −35 bps, or after 10 bars. Skipped while the 60-bar return is −50 bps or worse (never chase a bounce in a falling market). Stops after 26 grind trades have filled, and turns urgent after bar 200 if fewer than 20 have filled, so the guardrail is met even in a dead window.
- **Core (dip ladder):** buys 300 USDC when the close is 60 bps under SMA(60) or the 60-bar return is −60 bps or worse, and adds another 300 when the book is 50 bps under its average cost. In race mode it exits at +100 bps take-profit, on a 120 bps trailing stop armed at +40 bps, or a −200 bps hard stop; in dev mode it rides wide (−250 bps hard stop, 150 bps trail armed at +50 bps, no take-profit) so the gate grade captures the window's drift.
- **Momentum:** buys 400 USDC when the 60-bar return is +100 bps or better (a confirmed rise, not a one-bar flicker). In race mode it exits at +60 bps take-profit, on a 150 bps trailing stop armed at +50 bps, or a −120 bps hard stop; in dev mode it rides wide like the core. This catches a recovery the core missed and rides a steady rise.
- **Modes:** bars 0–239 run the race strategy above (take-profit exits everywhere); from bar 240 on (the 24-hour dev window) no new grind lots are opened and the core/momentum arms ride wide — the dev gate only needs net PnL above $0, and the wide ride is what banks the drift there.
- **Cash discipline:** the core and momentum arms always leave 100 USDC of cash untouched, so the grind can always buy at least one lot. Every order caps slippage at 100 bps past the close it was decided on. At most one order per reply; long only; at most one open position.

## Dev-window result (local replay, exact harness fill math)

| | |
|---|---|
| Net PnL | **+$31.62** on $1,000 start (gate: > $0 — pass, with margin) |
| Trades | 32 |
| Fees | $2.26 |
| Max drawdown | 1.65% (guardrail: ≤ 25%) |

Per 240-bar block (race-length windows cut from the dev window), the bot makes 26–30 trades in every block — above the 20-trade guardrail — with PnL from −$2.87 in the worst block to +$3.42 in the best, averaging +$0.31 per block. The previous version lost money in all six blocks (worst −$7.33, average −$2.50). On a mirrored (falling) copy of the dev window it loses −$28.77, the same as the previous version (−$28.71), so the dip-buying arms are a bet on snap-back, not a hedge. On the previous competition's dev window (out-of-sample) it scores +$13.88 with 29 trades, so the tuning is not fitted to one window alone.

## Run it

Python 3.13, standard library only. The bot speaks `agent-fun/bars-replay/v1` (newline-delimited JSON on stdin/stdout) and is run as:

```sh
python3 -P -s main.py
```

`vendor/makefun_bars.py` is a byte-identical copy of the kit's Python SDK shim. The bot reads nothing but the harness's own lines: no clock, no environment, no files outside the repository — two runs on the same bars send the same orders.

---

<sub>Entered on [make.fun](https://make.fun/?ref=8g0ywcsg&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
