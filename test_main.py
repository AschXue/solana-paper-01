"""Synthetic tests: protocol shape, warm-up silence, and regime behaviour.

The simulator fills an order decided on bar k at bar k+1's price with a
5 bps fee, mirroring the harness latency closely enough to check that the
strategy keeps up-trends, leaves down-trends, and stays deterministic.
"""

import json
import math
import subprocess
import sys
import unittest

from main import Bot

HELLO = {
    "type": "hello", "protocol": "agent-fun/bars-replay/v1", "seed": "1",
    "symbols": [{"symbol": "SOL", "mint": "x", "price_scale": 6, "qty_scale": 9}],
    "capital": {"quote": "USDC", "quote_scale": 6, "quote_units": "1000000000"},
    "bar_interval": "1h", "first_close_ms": 0,
    "caps": {"max_open_positions": 1, "max_orders_per_bar": 16,
             "max_weight_bps": 10000, "shorts": False, "leverage": False},
    "fees": {"fee_bps": 5, "slippage_bps": 2, "min_notional_quote_units": "1000000"},
    "latency_bars": 1,
}
FEE = 0.0005


def simulate(prices, warmup=0):
    hello = dict(HELLO, warmup_bars=warmup) if warmup else HELLO
    bot = Bot(hello)
    cash, qty, pending = 1000.0, 0.0, []
    trades = 0
    for seq, price in enumerate(prices):
        for order in pending:  # fills at this bar, decided on the previous
            trades += 1
            if order["side"] == "buy":
                spend = min(cash, int(order["notional_quote_units"]) / 1e6)
                qty += spend * (1 - FEE) / price
                cash -= spend
            else:
                sell = min(qty, int(order["qty"]) / 1e9)
                cash += sell * price * (1 - FEE)
                qty -= sell
        pending = bot.orders_for({
            "type": "batch", "seq": seq, "t": seq * 3600000,
            "bars": [{"symbol": "SOL", "t": seq * 3600000,
                      "o": str(int(price * 1e6)), "h": str(int(price * 1e6)),
                      "l": str(int(price * 1e6)), "c": str(int(price * 1e6)),
                      "v": None, "o_depth": ["100000000000"], "c_depth": ["100000000000"]}],
            "fills": [],
            "account": {"cash_quote_units": str(int(cash * 1e6)),
                        "positions": ([{"symbol": "SOL", "qty": str(int(qty * 1e9)),
                                        "cost_quote_units": "0"}] if qty > 0 else []),
                        "equity_quote_units": str(int((cash + qty * price) * 1e6))},
        })
    return cash + qty * prices[-1] * (1 - FEE), trades


def path(step, n=72, start=100.0):
    return [start * (1 + step) ** i for i in range(n)]


class Strategy(unittest.TestCase):
    def test_uptrend_keeps_most_of_buy_and_hold(self):
        prices = path(0.004)
        final, trades = simulate(prices)
        hold = 1000 * prices[-1] / prices[1]
        self.assertGreater(final, 1000 * 1.20)
        self.assertGreater(final, hold * 0.97)
        self.assertLessEqual(trades, 12)

    def test_downtrend_exits_and_beats_buy_and_hold(self):
        prices = path(-0.004)
        final, _ = simulate(prices)
        hold = 1000 * prices[-1] / prices[1]
        self.assertGreater(final, hold + 80)
        self.assertGreater(final, 900)

    def test_v_shape_reenters(self):
        prices = path(-0.005, 30) + path(0.006, 42, 100 * 0.995 ** 29)
        final, trades = simulate(prices)
        self.assertGreater(final, 1000)
        self.assertGreaterEqual(trades, 3)

    def test_chop_does_not_churn(self):
        prices = [100 + 2 * math.sin(i / 3) for i in range(72)]
        final, trades = simulate(prices)
        # A clean sine wave is adversarial for any trend filter; the
        # requirement is bounded whipsaw, not profit.
        self.assertGreater(final, 850)
        self.assertLessEqual(trades, 16)

    def test_warmup_bars_are_silent(self):
        bot = Bot(dict(HELLO, warmup_bars=24))
        for seq in range(24):
            orders = bot.orders_for({
                "type": "batch", "seq": seq, "t": seq,
                "bars": [{"symbol": "SOL", "c": "100000000"}],
                "fills": [],
                "account": {"cash_quote_units": "1000000000", "positions": [],
                            "equity_quote_units": "1000000000"},
            })
            self.assertEqual(orders, [])


class Protocol(unittest.TestCase):
    def run_bot(self):
        lines = [json.dumps(HELLO)]
        for seq, price in enumerate(path(0.003)):
            lines.append(json.dumps({
                "type": "batch", "seq": seq, "t": seq,
                "bars": [{"symbol": "SOL", "c": str(int(price * 1e6))}],
                "fills": [],
                "account": {"cash_quote_units": "1000000000", "positions": [],
                            "equity_quote_units": "1000000000"},
            }))
        lines.append(json.dumps({"type": "done", "seq": 72, "reason": "end_of_data",
                                 "account": {"cash_quote_units": "1000000000",
                                             "positions": [],
                                             "equity_quote_units": "1000000000"}}))
        proc = subprocess.run([sys.executable, "main.py"], input="\n".join(lines),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_one_reply_per_batch_and_deterministic(self):
        first, second = self.run_bot(), self.run_bot()
        self.assertEqual(first, second)
        replies = [json.loads(line) for line in first.splitlines()]
        self.assertEqual([r["seq"] for r in replies], list(range(72)))
        self.assertEqual(replies[0]["orders"][0]["side"], "buy")


if __name__ == "__main__":
    unittest.main()
