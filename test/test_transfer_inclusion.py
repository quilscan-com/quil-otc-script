import json
import os
import signal
import unittest

import test_transfer
from test_seller import UNITS
from test_transfer import OPERATION, UNCLEAR


class TransferInclusionTests(unittest.TestCase):
    start = test_transfer.TransferTests.start
    calls = test_transfer.TransferTests.calls
    choose = test_transfer.TransferTests.choose
    pick = test_transfer.TransferTests.pick
    order = test_transfer.TransferTests.order
    amount = test_transfer.TransferTests.amount
    confirm = test_transfer.TransferTests.confirm
    journal = test_transfer.TransferTests.journal
    ready = test_transfer.TransferTests.ready
    restart = test_transfer.TransferTests.restart
    send = test_transfer.TransferTests.send

    def assert_journal(self, operation, status):
        self.assertEqual(self.journal.read_text().split("\t")[3:5], [operation, status])

    def assert_one_transfer(self, waits):
        transfer, = self.calls("transfer")
        self.assertEqual(transfer[transfer.index("--wait") + 1], "0")
        checks = self.calls("inclusion")
        self.assertEqual([call[2] for call in checks], [OPERATION] * len(waits))
        self.assertEqual([call[call.index("--wait") + 1] for call in checks], waits)

    def test_balance_then_transfer_then_inclusion_for_both_amount_choices(self):
        for choice, units in (("50", 50 * UNITS), ("a", 200 * UNITS - 800_000_000)):
            with self.subTest(choice=choice):
                terminal = self.start(coins=(200,))
                self.choose(terminal)
                terminal.wait("Step 3 of 6: Check the balance")
                terminal.wait("Balance: 200 QUIL shielded")
                self.order(terminal)
                self.amount(terminal, choice)
                self.assertFalse(self.calls("transfer"))
                self.send(terminal)
                output = terminal.finish()
                self.assertIn("Transfer confirmed on-chain", output)
                self.assertIn("Check the deposit and payout status in My orders", output)
                self.assert_journal(OPERATION, "confirmed")
                self.assert_one_transfer(["3600"])
                calls = [json.loads(line)[1:3] for line in (self.home / "calls.jsonl").read_text().splitlines()]
                self.assertEqual([call[1] for call in calls if call[0] == "token"],
                                 ["legacy", "balance", "transfer", "inclusion"])
                self.assertEqual(self.calls("transfer")[0][3], str(units))

    def test_pending_timeout_retains_id_and_checks_again_without_resending(self):
        terminal = self.ready(mode="timeout", chain={"inclusion": ["pending-current", "pending-no-head", "confirmed"]})
        self.send(terminal)
        self.assertIn("This transfer is still awaiting confirmation.", terminal.finish())
        saved = self.journal.read_text()
        self.assert_journal(OPERATION, "submitted")
        for _ in range(2):
            self.assertIn("This transfer is still awaiting confirmation.", self.restart().finish())
            self.assertEqual(self.journal.read_text(), saved)
        self.assertIn("Your previous transfer is confirmed on-chain", self.restart().finish())
        self.assert_journal(OPERATION, "confirmed")
        self.assert_one_transfer(["3600", "0", "0", "0"])

    def test_query_failures_retain_id_and_check_again_without_resending(self):
        for kind in ("noanswer", "malformed"):
            with self.subTest(kind=kind):
                terminal = self.ready(chain={"transfer_inclusion": [kind], "inclusion": ["confirmed"]})
                self.send(terminal)
                output = terminal.finish(1)
                self.assertIn(UNCLEAR, output)
                self.assertIn(f"Operation ID: {OPERATION}", output)
                self.assert_journal(OPERATION, "submitted")
                self.assertIn("Your previous transfer is confirmed on-chain", self.restart().finish())
                self.assert_journal(OPERATION, "confirmed")
                self.assert_one_transfer(["3600", "0"])

    def test_pre_submit_funding_errors_restore_previous_record(self):
        for coins, amount, prompt in (
            ((200,), "200", "cannot cover this amount plus the network fee"),
            ((50, 50, 50, 50, 50), "240", "n + Enter = do not merge, choose the amount again: "),
        ):
            with self.subTest(amount=amount):
                terminal = self.start(coins=coins)
                self.choose(terminal)
                self.order(terminal)
                self.amount(terminal, "50")
                self.send(terminal)
                terminal.finish()
                previous = self.journal.read_text()

                terminal = self.restart()
                self.choose(terminal)
                self.order(terminal)
                self.amount(terminal, amount)
                self.send(terminal)
                terminal.wait(prompt)
                self.assertEqual(self.journal.read_text(), previous)
                if len(coins) > 1:
                    terminal.write("n\n")
                self.amount(terminal, "q")
                terminal.finish()
                self.assertEqual(len(self.calls("transfer")), 2)
                self.assertEqual(len(self.calls("inclusion")), 1)
                self.assertFalse(self.calls("merge"))
                self.assertEqual(len(self.calls("balance")), 2 if len(coins) > 1 else 3)

    def test_interruption_during_inclusion_keeps_id_and_checks_again(self):
        terminal = self.ready(env={"FAKE_DELAY": "inclusion=30"})
        self.send(terminal)
        while not self.calls("inclusion"):
            self.assertGreater(terminal.remaining(), 0, "inclusion did not start")
            terminal.read(0.05)
        self.assert_journal(OPERATION, "submitted")
        os.killpg(terminal.process.pid, signal.SIGINT)
        output = terminal.finish(130)
        self.assertIn(f"Operation ID: {OPERATION}", output)
        self.assertIn("Run the script again to check this transfer.", output)
        self.assert_journal(OPERATION, "submitted")
        self.assertIn("Your previous transfer is confirmed on-chain", self.restart().finish())
        self.assert_one_transfer(["3600", "0"])
