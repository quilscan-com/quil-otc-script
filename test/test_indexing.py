import unittest

import test_seller

FAST = {"OTC_INDEX_WAIT_SECONDS": "1"}


class IndexingTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose

    def log_text(self):
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        return log.read_text()

    def test_balance_indexing_twice_then_continues(self):
        terminal = self.start(coins=(200,), env={**FAST, "FAKE_INDEXING": "balance=2"})
        self.choose(terminal)
        terminal.wait("The Quilibrium network servers were recently upgraded and are reindexing their data.")
        terminal.wait("This step only reads data. Your coins did not move.")
        terminal.wait("The script checks again in 1 second (retry 1 of 5).")
        terminal.wait("To quit, press Ctrl-C. You can run the script again later.")
        terminal.wait("Checking again in 1 second…")
        terminal.wait("(retry 2 of 5)")
        terminal.wait("✓ Balance: 200 QUIL shielded")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        output = terminal.finish()
        self.assertNotIn("retry 3 of 5", output)
        self.assertEqual(len(self.calls("balance")), 3)
        text = self.log_text()
        for value in ("node still indexing: retry 1 of 5 in 1s", "node still indexing: retry 2 of 5 now"):
            self.assertIn(value, text)

    def test_legacy_indexing_once_then_continues(self):
        terminal = self.start(legacy=(45,), env={**FAST, "FAKE_INDEXING": "legacy=1"})
        self.choose(terminal)
        terminal.wait("(retry 1 of 5)")
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write("\n")
        terminal.finish()
        self.assertEqual(len(self.calls("legacy")), 2)

    def test_indexing_five_retries_fails_with_plain_text(self):
        terminal = self.start(coins=(200,), env={**FAST, "FAKE_INDEXING": "balance=always"})
        terminal.deadline += 15
        self.choose(terminal)
        terminal.wait("(retry 5 of 5)")
        terminal.wait("What happened: The Quilibrium network servers are still reindexing their data. "
                      "The script checked again 5 times and still could not see your coins. Your coins did not move.")
        terminal.wait("What to do next: Run the script again in 30 minutes.")
        output = terminal.finish(1)
        self.assertEqual(len(self.calls("balance")), 6)
        self.assertEqual(output.count("3x Unavailable: coin scan: this node is still indexing"), 1)
        self.assertNotIn("1x Unavailable", output)
        self.assertIn("node still indexing after 5 retries", self.log_text())

    def test_unknown_error_still_fails_without_retry(self):
        terminal = self.start(coins=(200,), failure="unknown", env=FAST)
        self.choose(terminal)
        terminal.wait("What happened: Checking the balance failed.")
        output = terminal.finish(1)
        self.assertNotIn("retry 1 of 5", output)
        self.assertEqual(len(self.calls("balance")), 1)

    def test_prover_key_line_alone_still_passes(self):
        terminal = self.start(coins=(200,), reward_error=True, env=FAST)
        self.choose(terminal)
        terminal.wait("✓ Balance: 200 QUIL shielded")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        output = terminal.finish()
        self.assertNotIn("retry 1 of 5", output)
        self.assertEqual(len(self.calls("balance")), 1)


if __name__ == "__main__":
    unittest.main()
