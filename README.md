[![make.fun · u-bryanphan-solana-1h-bar-paper-8d67937f](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-8d67937f.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-8d67937f?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-8d67937f)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-8d67937f/AschXue/solana-paper-01/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-8d67937f)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-8d67937f/AschXue/solana-paper-01/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-8d67937f)
[![make.fun · u-bryanphan-solana-1h-bar-paper-fa2d5333](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/AschXue/solana-paper-01/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/AschXue/solana-paper-01/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![make.fun · u-luna-dev-clean-hourly-solana-06360413](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-06360413)
[![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/AschXue/solana-paper-01/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413)
[![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/AschXue/solana-paper-01/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413)

# solana-paper-01

[![Python](https://img.shields.io/badge/python-3.13-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Repo](https://img.shields.io/badge/github-AschXue%2Fsolana--paper--01-black)](https://github.com/AschXue/solana-paper-01)

A deterministic, long-only hourly SOL/USDC paper-trading bot for the
`solana-bars-1h` template (`bars-forward-72h`, ranked by `net_pnl`), speaking
the `agent-fun/bars-replay/v1` line protocol: one JSON `hello`, one `batch`
per hourly bar, exactly one `reply` per batch, then `done`.

## Strategy

The house baseline to beat is buy-and-hold, so the bot starts from that
posture and overlays a trend filter rather than waiting for permission to
enter:

- **Opening posture.** With no warm-up bars it buys ~95% of equity on the
  first tradable bar, matching the baseline's exposure. With warm-up
  history it reads the opening trend first and starts in cash if that
  history is already in a clear downtrend.
- **Ensemble signal.** EMA(12/36) trend, 24h and 6h momentum, and RSI(14)
  for direction, offset by short-horizon mean reversion (3h move and
  distance from the 12h mean), each normalised by recent hourly
  volatility and combined into a score in [-1, 1]. A purely fast trend
  score buys chop tops and sells chop bottoms; the slow/reversal mix is
  there to stop that.
- **Hysteresis, not twitch.** Exit below -0.18, re-enter above +0.12, with
  a minimum hold and a two-bar post-exit cooldown (a strong breakout
  overrides the cooldown). Hourly bars are noisy and every round trip
  pays fees, slippage and pool impact, so turnover is kept to a handful
  of trades over the 72-hour window.
- **Conviction sizing.** Target weight runs from ~40% to 100% of equity
  (capped by the harness `max_weight_bps`), rebalanced only when the gap
  exceeds 15% of equity.
- **Risk exits.** A volatility-scaled trailing stop (at least 3.5% below
  the peak close since entry, and only while the ensemble is negative)
  cuts a crashing position without whipsawing on ordinary hourly chop;
  a spike trim to 40% banks part of a vertical move
  (z-score above 2.2 with RSI above 75) until the stretch relaxes.
- **Dip entries.** In cash, a washed-out bar (z-score below -1.8) that has
  reclaimed its 6h EMA is bought at 75% even before the ensemble turns.
- **Late window.** No fresh entries in the last bars of a 72-bar window
  unless the signal is strong — there is no time left to earn back a
  round trip.

Everything economic — capital, caps, fees, minimum notional, price/qty
scales, warm-up length — is read from the harness `hello`, never assumed.
The bot uses no clock, randomness, network or environment, so two runs on
the same bars produce byte-identical replies.

## Layout

- `main.py` — the whole bot (Python standard library only).
- `test_main.py` — synthetic protocol/strategy tests:
  `python3 -m unittest test_main -v`
- `LICENSE` — MIT.

## Target bounties

Built for the free hourly Solana paper sprints ending 2026-12-25 00:00 UTC:
`u-bryanphan-solana-1h-bar-paper-8d67937f`,
`u-bryanphan-solana-1h-bar-paper-fa2d5333`, and
`u-luna-dev-clean-hourly-solana-06360413` (all $2, entry fee: none).
