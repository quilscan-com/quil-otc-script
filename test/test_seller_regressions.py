import os
import signal
import unittest

import test_inclusion
import test_seller
from test_seller import Terminal, UNITS, coin


class ShieldJournalTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose
    calls = test_seller.SellerTests.calls
    state = test_inclusion.InclusionTests.state

    def select_first(self, terminal):
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL")
        terminal.write("\x1b[B")
        terminal.wait("> [ ] Coin 1: 10 QUIL")
        terminal.write(" ")
        terminal.wait("1 selected, 10 QUIL")
        terminal.write("\n")
        terminal.wait("n + Enter = do not shield now: ")

    def assert_locked_on_restart(self):
        terminal = Terminal(self.home, "en", {})
        self.addCleanup(terminal.close)
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL")
        terminal.write(" ")
        terminal.wait("1 selected, 20 QUIL")
        terminal.write(" \n")
        output = terminal.finish()
        self.assertIn("Check the on-chain result before retrying", output)
        self.assertEqual([call[2] for call in self.calls("shield")], [coin(101)])
        self.assertFalse(self.calls("inclusion"))
        self.assertEqual(self.state(), [[coin(101), str(10 * UNITS), "-", "pending"]])

    def paused_shield(self, mode):
        terminal = self.start(legacy=(10, 20), chain={"shield_plan": [mode]})
        self.select_first(terminal)
        terminal.write("\n")
        marker = self.home / "shield-submitted.pid"
        while terminal.remaining() and not marker.exists():
            terminal.read(0.05)
        if not marker.exists():
            self.fail("fake qclient did not reach the submission")
        group = int(marker.read_text())
        self.addCleanup(self.stop_group, group)
        return terminal, group

    @staticmethod
    def stop_group(group):
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def test_hard_stop_after_submit_keeps_coin_locked(self):
        terminal, group = self.paused_shield("pause-before-id")
        terminal.process.kill()
        terminal.finish(-signal.SIGKILL)
        self.stop_group(group)
        self.assert_locked_on_restart()

    def test_no_operation_id_keeps_coin_locked(self):
        terminal = self.start(legacy=(10, 20), chain={"shield_plan": ["no-id"]})
        self.select_first(terminal)
        terminal.write("\n")
        output = terminal.finish(1)
        self.assert_locked_on_restart()
        self.assertIn("No operation ID", output)
        self.assertNotIn("you can shield it again", output)

    def test_read_only_state_directory_prevents_submission(self):
        terminal = self.start(legacy=(10,), lang="en")
        self.select_first(terminal)
        directory = self.home / "quil-otc-backup"
        directory.chmod(0o500)
        self.addCleanup(directory.chmod, 0o700)
        terminal.write("\n")
        terminal.wait("The shield could not be recorded and was not started.")
        output = terminal.finish(1)
        self.assertNotIn("saved this shield", output)
        self.assertFalse(self.calls("shield"))

    def test_operation_id_is_saved_while_qclient_waits(self):
        terminal, _ = self.paused_shield("pause-after-id")
        terminal.wait("submitted. Awaiting confirmation")
        self.assertIsNone(terminal.process.poll())
        self.assertEqual(self.state(), [[coin(101), str(10 * UNITS), "0x" + "d" * 64, "submitted"]])
        terminal.process.send_signal(signal.SIGTERM)
        terminal.wait("The script saved this shield")
        terminal.finish(130)

    def test_sigterm_without_operation_id_keeps_coin_locked(self):
        terminal, _ = self.paused_shield("pause-before-id")
        terminal.process.send_signal(signal.SIGTERM)
        terminal.wait("No operation ID")
        terminal.finish(130)
        self.assert_locked_on_restart()

    def test_failed_id_write_displays_id_and_preserves_pending_row(self):
        terminal, _ = self.paused_shield("pause-before-id")
        directory = self.home / "quil-otc-backup"
        directory.chmod(0o500)
        self.addCleanup(directory.chmod, 0o700)
        (self.home / "resume-shield").touch()
        terminal.wait("Operation ID: 0x" + "d" * 64)
        terminal.wait("The script could not update the shield record.")
        output = terminal.finish(1)
        self.assertNotIn("saved this shield", output)
        directory.chmod(0o700)
        self.assert_locked_on_restart()

    def test_unreadable_existing_state_is_not_replaced(self):
        rows = ((coin(999), 5, "a", "submitted"),)
        terminal = self.start(legacy=(10,), shield_state=rows, chain={"inclusion": ["pending0"]})
        self.select_first(terminal)
        journal = self.home / "quil-otc-backup/shield-state.tsv"
        original = journal.read_bytes()
        journal.chmod(0)
        self.addCleanup(journal.chmod, 0o600)
        terminal.write("\n")
        terminal.wait("The shield could not be recorded and was not started.")
        terminal.finish(1)
        journal.chmod(0o600)
        self.assertEqual(journal.read_bytes(), original)
        self.assertFalse(self.calls("shield"))


class AmountGroupingTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose
    calls = test_seller.SellerTests.calls
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm

    def test_rejects_invalid_thousands_grouping(self):
        terminal = self.start(coins=(20_000,))
        self.choose(terminal)
        self.order(terminal)
        for amount in ("1,5", "1,50", "15,00"):
            self.amount(terminal, amount)
            terminal.wait("Commas must separate groups of three digits")
        self.amount(terminal, "q")
        terminal.finish()
        self.assertFalse(self.calls("transfer"))

    def test_accepts_grouped_integer_and_decimal(self):
        for amount, expected in (("1,500", 1_500 * UNITS), ("15,000.5", 15_000 * UNITS + UNITS // 2)):
            with self.subTest(amount=amount):
                terminal = self.start(coins=(20_000,), env={"QUOTE_MIN": "1000"})
                self.choose(terminal)
                self.order(terminal)
                self.amount(terminal, amount)
                terminal.wait(f"The script will send {amount} QUIL")
                self.assertFalse(self.calls("transfer"))
                self.confirm(terminal)
                terminal.finish()
                self.assertEqual([int(call[3]) for call in self.calls("transfer")], [expected])
