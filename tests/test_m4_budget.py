"""M4 budget guard and usage ledger. All ledgers live in a TemporaryDirectory or in memory."""
import multiprocessing as mp
import tempfile
import threading
import unittest
from pathlib import Path

import _support  # noqa: F401  (puts the repository on sys.path)

from processguard.budget import HARD_CAP_USD, SAFETY_BUFFER_USD, BudgetExceeded, Ledger, Price
from processguard.model_config import CANDIDATES


def _proc_worker(path, n, amount, q):
    led = Ledger(path)
    ok = 0
    for _ in range(n):
        try:
            led.reserve("mp", "interpret", "m", "p", amount)
            ok += 1
        except BudgetExceeded:
            pass
    q.put(ok)


class Budget(unittest.TestCase):
    def test_cap_cannot_be_raised_and_buffer_cannot_shrink(self):
        led = Ledger(":memory:", cap_usd=50, buffer_usd=0)
        self.assertEqual((led.cap, led.buffer, led.limit), (HARD_CAP_USD, SAFETY_BUFFER_USD, 9.0))
        led = Ledger(":memory:", cap_usd=2, buffer_usd=1.5)
        self.assertEqual(led.limit, 0.5)

    def test_reserve_settle_and_refuse(self):
        led = Ledger(":memory:")
        r1 = led.reserve("t", "interpret", "m", "p", 4.0)
        r2 = led.reserve("t", "explain", "m", "p", 4.0)
        with self.assertRaises(BudgetExceeded):            # 8 committed + 1.5 > 9
            led.reserve("t", "explain", "m", "p", 1.5)
        led.settle(r1, input_tokens=1000, output_tokens=200, reasoning_tokens=0, cost_usd=0.001, cost_basis="usage",
                   latency_ms=10, outcome="ok", http_status=200)
        self.assertAlmostEqual(led.totals()["committed_usd"], 4.001)
        led.reserve("t", "explain", "m", "p", 1.5)       # the settled call released its unused reservation
        led.settle(r2, input_tokens=None, output_tokens=None, reasoning_tokens=None, cost_usd=4.0,
                   cost_basis="worst_case_unknown_usage", latency_ms=30000, outcome="timeout", http_status=None)
        t = led.totals()
        self.assertEqual(t["open_reservations"], 1)
        self.assertAlmostEqual(t["committed_usd"], 0.001 + 4.0 + 1.5)
        self.assertLessEqual(t["committed_usd"], t["spendable_limit_usd"])

    def test_settle_is_idempotent(self):
        led = Ledger(":memory:")
        r = led.reserve("t", "interpret", "m", "p", 0.01)
        for cost in (0.002, 5.0):   # the second settle must not overwrite the first
            led.settle(r, input_tokens=1, output_tokens=1, reasoning_tokens=0, cost_usd=cost, cost_basis="usage",
                       latency_ms=1, outcome="ok", http_status=200)
        self.assertAlmostEqual(led.totals()["committed_usd"], 0.002)

    def test_concurrent_threads_never_overspend(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.sqlite"
            Ledger(path)
            ok, lock = [], threading.Lock()

            def worker():
                led = Ledger(path)                       # separate connections, as separate requests would have
                for _ in range(10):
                    try:
                        led.reserve("thr", "interpret", "m", "p", 0.25)
                        with lock:
                            ok.append(1)
                    except BudgetExceeded:
                        pass
            ts = [threading.Thread(target=worker) for _ in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(len(ok), 36)               # 9.00 / 0.25 exactly, from 80 attempts
            self.assertAlmostEqual(Ledger(path).totals()["committed_usd"], 9.0)

    def test_concurrent_processes_never_overspend(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "ledger.sqlite")
            Ledger(path)
            ctx = mp.get_context("spawn")
            q = ctx.Queue()
            ps = [ctx.Process(target=_proc_worker, args=(path, 10, 0.5, q)) for _ in range(4)]
            [p.start() for p in ps]
            [p.join(60) for p in ps]
            total = sum(q.get(timeout=5) for _ in ps)
            self.assertEqual(total, 18)                  # 9.00 / 0.50, from 40 attempts in 4 processes
            self.assertAlmostEqual(Ledger(path).totals()["committed_usd"], 9.0)

    def test_missing_directory_is_refused_not_created(self):
        with self.assertRaises(FileNotFoundError):
            Ledger("/nonexistent-dir-for-pg-test/ledger.sqlite")

    def test_prices_are_conservative(self):
        for spec in CANDIDATES.values():
            self.assertGreaterEqual(spec.budget_price.input_per_m, spec.catalogue_price.input_per_m)
            self.assertGreaterEqual(spec.budget_price.output_per_m, spec.catalogue_price.output_per_m)
        self.assertEqual(CANDIDATES["deepseek"].budget_price, Price(0.05, 0.27))
        self.assertAlmostEqual(Price(0.06, 0.36).cost(1_000_000, 1_000_000), 0.42)


if __name__ == "__main__":
    unittest.main()
