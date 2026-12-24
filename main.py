#!/usr/bin/env python3
"""Deterministic hourly SOL paper-trading bot (bars-replay/v1).

Strategy, in one line: start from a buy-and-hold posture and overlay a
hysteresis trend filter, so the bot keeps most of an up-move, steps aside
in a sustained down-move, buys washed-out dips, and trims euphoric spikes.

Why this shape, for a 72-hour forward window ranked by net PnL against a
buy-and-hold house baseline:

* The baseline is long from the first fill. Any bot that waits for a long
  warm-up signal before its first buy donates the opening move to it, so
  with no warm-up history this bot buys on the first tradable bar and lets
  the filter decide when to leave, not whether to arrive. When warm-up
  bars *are* supplied, the opening posture is read off them instead: a
  clear downtrend at the open means starting in cash.
* Hourly crypto returns are noisy and a round trip costs fees, modelled
  slippage and pool impact, so the signal is an ensemble (EMA trend,
  6h/24h momentum, RSI, distance from the 12h mean) normalised by recent
  hourly volatility, and it acts through wide hysteresis bands with a
  minimum hold and a post-exit cooldown. That keeps turnover to a handful
  of round trips over three days instead of chasing every bar.
* Position size follows conviction (roughly 35%-100% of equity, capped by
  the harness weight cap) but is only rebalanced on large gaps, again to
  avoid paying the spread for cosmetic adjustments.
* A volatility-scaled trailing stop cuts a position that is falling away
  from its peak while the ensemble is no longer positive; a spike trim
  (price far above its 12h mean with RSI stretched) banks part of a
  vertical move that hourly bars tend to retrace.

The bot is long-only, uses no clock, randomness, network or environment,
and reads every economic parameter (capital, caps, fees, minimum
notional, scales, warm-up length) from the harness `hello`, so the same
code runs unchanged on any of the hourly Solana paper templates.
"""

import json
import math
import sys

MAX_SLIPPAGE_BPS = 300
ENTER_SCORE = 0.12
EXIT_SCORE = -0.18
STRONG_SCORE = 0.45


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def ema(values, period):
    """Exponential moving average of the tail, seeded with the first value."""
    if not values:
        return 0.0
    k = 2.0 / (period + 1.0)
    out = values[0]
    for v in values[1:]:
        out += k * (v - out)
    return out


def mean(values):
    return sum(values) / len(values) if values else 0.0


def stdev(values):
    if len(values) < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def rsi(closes, period=14):
    """Simple (Cutler) RSI over the last `period` changes; 50 when flat/short."""
    if len(closes) < 3:
        return 50.0
    changes = [closes[i] - closes[i - 1] for i in range(max(1, len(closes) - period), len(closes))]
    gains = mean([max(c, 0.0) for c in changes])
    losses = mean([max(-c, 0.0) for c in changes])
    if losses == 0.0:
        return 100.0 if gains > 0.0 else 50.0
    return 100.0 - 100.0 / (1.0 + gains / losses)


class Bot:
    def __init__(self, hello):
        self.hello = hello
        symbols = hello.get("symbols") or []
        picked = next((s for s in symbols if s.get("symbol") == "SOL"), symbols[0] if symbols else {})
        self.symbol = picked.get("symbol", "SOL")
        self.price_scale = int(picked.get("price_scale", 6))
        self.qty_scale = int(picked.get("qty_scale", 9))
        capital = hello.get("capital") or {}
        self.quote_scale = int(capital.get("quote_scale", 6))
        caps = hello.get("caps") or {}
        self.max_weight_bps = int(caps.get("max_weight_bps", 10000))
        fees = hello.get("fees") or {}
        self.min_notional = int(fees.get("min_notional_quote_units", 0))
        self.warmup = int(hello.get("warmup_bars") or 0)

        self.closes = []
        self.in_market = None      # hysteresis state; None until first decision
        self.peak = 0.0            # highest close since the position opened
        self.prev_qty = 0
        self.last_trade_seq = -10
        self.cooldown_until = -1
        self.order_no = 0
        self.decided_open = False
        self.trimmed = False

    # -- signal ---------------------------------------------------------

    def score(self):
        """Ensemble score in roughly [-1, 1]; also returns hourly vol and z."""
        c = self.closes
        price = c[-1]
        rets = [math.log(c[i] / c[i - 1]) for i in range(max(1, len(c) - 24), len(c)) if c[i - 1] > 0]
        vol = clamp(stdev(rets), 0.0015, 0.03)

        def mom(hours):
            if len(c) <= hours:
                return 0.0
            return math.log(price / c[-1 - hours])

        trend_gap = (ema(c[-48:], 12) - ema(c[-48:], 36)) / price
        window = c[-12:]
        sd = stdev(window)
        z = (price - mean(window)) / sd if sd > 0 else 0.0

        # Slow trend/momentum for direction; short-horizon terms lean
        # against the last few bars, which hourly SOL tends to retrace.
        # A purely fast trend score buys sine-wave tops and sells bottoms.
        score = (
            0.38 * math.tanh(trend_gap / (2.0 * vol))
            + 0.28 * math.tanh(mom(24) / (vol * math.sqrt(24)))
            + 0.16 * math.tanh(mom(6) / (1.5 * vol * math.sqrt(6)))
            + 0.10 * (rsi(c) - 50.0) / 50.0
            - 0.22 * math.tanh(mom(3) / (vol * math.sqrt(3)))
            - 0.24 * math.tanh(z / 2.0)
        )
        return clamp(score, -1.0, 1.0), vol, z

    def target_weight(self, seq, price):
        """Desired fraction of equity in SOL, 0..1 (before the harness cap)."""
        scored = seq - self.warmup
        score, vol, z = self.score()
        r = rsi(self.closes)

        if not self.decided_open:
            self.decided_open = True
            # With real warm-up history, respect it; without any, arrive
            # invested like the baseline and let the exit rules work.
            self.in_market = not (len(self.closes) >= 12 and score < EXIT_SCORE)
            if self.in_market:
                self.peak = price

        held_bars = seq - self.last_trade_seq

        if self.in_market:
            self.peak = max(self.peak, price)
            stop = max(0.035, 3.5 * vol)
            stopped = self.peak > 0 and price < self.peak * (1.0 - stop)
            if (score < EXIT_SCORE and held_bars >= 2) or (stopped and score < -0.10):
                self.in_market = False
                self.cooldown_until = seq + 2
                self.peak = 0.0
                return 0.0
            if z > 2.2 and r > 75.0:
                self.trimmed = True
            if self.trimmed:
                if z < 0.8:
                    self.trimmed = False
                else:
                    return 0.40  # bank part of a vertical spike, stay trimmed
            if len(self.closes) < 6:
                return 0.95  # opening posture: match the baseline's exposure
            return clamp(0.85 + 0.35 * score, 0.40, 1.0)

        # In cash: re-enter on a confirmed turn, or on a washed-out dip
        # that has stopped falling (price back above its 6h EMA).
        dip = z < -1.8 and price > ema(self.closes[-12:], 6)
        cooling = seq < self.cooldown_until and score < STRONG_SCORE
        if not cooling and (score > ENTER_SCORE or dip):
            if 69 <= scored <= 71 and score < STRONG_SCORE:
                return 0.0  # too late in a 72h window to pay a round trip
            self.in_market = True
            self.peak = price
            return 0.75 if dip and score <= ENTER_SCORE else clamp(0.85 + 0.35 * score, 0.55, 1.0)
        return 0.0

    # -- orders ---------------------------------------------------------

    def orders_for(self, batch):
        seq = int(batch.get("seq", 0))
        for bar in batch.get("bars") or []:
            if bar.get("symbol") == self.symbol:
                self.closes.append(int(bar["c"]) / 10 ** self.price_scale)
        if seq < self.warmup or not self.closes:
            return []
        scored = seq - self.warmup
        if scored == 71:
            return []  # an order decided on the last bar cannot fill usefully

        account = batch.get("account") or {}
        cash = int(account.get("cash_quote_units", 0))
        equity = int(account.get("equity_quote_units", cash))
        qty = 0
        for pos in account.get("positions") or []:
            if pos.get("symbol") == self.symbol:
                qty = int(pos.get("qty", 0))
        if qty > 0 and self.prev_qty == 0:
            self.peak = max(self.peak, self.closes[-1])
        self.prev_qty = qty
        if equity <= 0:
            return []

        price = self.closes[-1]
        current = qty * int(round(price * 10 ** self.price_scale)) * 10 ** self.quote_scale // 10 ** (self.qty_scale + self.price_scale)
        weight = self.target_weight(seq, price)
        cap = self.max_weight_bps / 10000.0
        target = int(equity * min(weight, cap))

        # Only trade on a material gap; small rebalances just pay fees.
        if abs(target - current) < equity * 0.15 and not (target == 0 and current > 0):
            return []

        self.order_no += 1
        client_id = f"ax{self.order_no}"
        if target > current:
            notional = min(cash, target - current)
            if notional < max(self.min_notional, 1):
                return []
            self.last_trade_seq = seq
            return [{
                "side": "buy", "client_id": client_id, "symbol": self.symbol,
                "notional_quote_units": str(notional),
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }]
        if qty <= 0:
            return []
        if target == 0:
            sell_qty = qty
        else:
            sell_qty = qty * (current - target) // current if current > 0 else qty
            sell_value = current * sell_qty // qty if qty else 0
            if sell_value < self.min_notional:
                return []
        if sell_qty <= 0:
            return []
        self.last_trade_seq = seq
        return [{
            "side": "sell", "client_id": client_id, "symbol": self.symbol,
            "qty": str(sell_qty), "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            reply = {"type": "reply", "seq": int(msg.get("seq", 0)), "orders": bot.orders_for(msg)}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
