from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import signal
import tempfile
import time
import unittest

import test_transfer
from test_transfer import UNCLEAR, UNKNOWN_PROMPT
from test_transfer_recovery import RECENT_WARNING


class TransferSafetyTests(unittest.TestCase):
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

    def wait_marker(self, terminal, name):
        while not (self.home / name).exists():
            self.assertGreater(terminal.remaining(), 0, f"fixture did not reach {name}")
            time.sleep(0.02)

    def test_recent_unknown_transfer_blocks_without_confirming(self):
        first = self.ready(mode="no-id")
        self.send(first)
        first.finish(1)
        previous = self.journal.read_text()
        output = self.restart().finish()
        self.assertIn(RECENT_WARNING, output)
        self.assertNotIn(UNKNOWN_PROMPT, output)
        self.assertNotIn("Choose the wallet to sell from", output)
        self.assertEqual(self.journal.read_text(), previous)
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_recent_unidentified_submission_blocks_then_allows_order_check(self):
        for mode in ("id-hard", "label", "quiet"):
            with self.subTest(mode=mode):
                first = self.ready(mode=mode)
                self.send(first)
                self.wait_marker(first, "accepted")
                child = int((self.home / "qclient.pid").read_text())
                if mode == "id-hard":
                    os.kill(first.process.pid, signal.SIGSTOP)
                    try:
                        (self.home / "print-id").touch()
                        self.wait_marker(first, "printed-id")
                        os.kill(first.process.pid, signal.SIGKILL)
                    finally:
                        if first.process.poll() is None:
                            os.kill(first.process.pid, signal.SIGCONT)
                    first.finish(-signal.SIGKILL)
                    while True:
                        try:
                            os.kill(child, 0)
                        except ProcessLookupError:
                            break
                        self.assertGreater(first.remaining(), 0, "fake qclient did not exit")
                        time.sleep(0.02)
                else:
                    os.kill(first.process.pid, signal.SIGINT)
                    first.finish(1)
                row = self.journal.read_text().split("\t")
                self.assertEqual(row[3:5], ["-", "pending"])
                before = self.journal.read_text()
                output = self.restart().finish()
                self.assertIn("The previous transfer may already have been sent", output)
                self.assertNotIn(UNKNOWN_PROMPT, output)
                self.assertEqual(len(self.calls("transfer")), 1)
                self.assertEqual(self.journal.read_text(), before)
                row[5] = (datetime.now(timezone.utc) - timedelta(minutes=91)).strftime("%Y-%m-%dT%H:%M:%SZ")
                self.journal.write_text("\t".join(row))
                retry = self.restart()
                retry.answer(UNKNOWN_PROMPT, "y")
                retry.wait("Choose the wallet to sell from")
                os.kill(retry.process.pid, signal.SIGINT)
                retry.finish(130)
                self.assertEqual(self.journal.read_text(), "")
                self.assertEqual(len(self.calls("transfer")), 1)

    def test_interrupt_after_scan_progress_keeps_unproven_pending(self):
        terminal = self.ready(env={"FAKE_DELAY": "transfer=30"}, chain={
            "scan_progress": {"transfer": [[(0, 64, 7040, "coins")]]},
        })
        self.send(terminal)
        terminal.wait("7,040 coins read (64 pages)")
        os.kill(terminal.process.pid, signal.SIGINT)
        output = terminal.finish(1)
        self.assertIn(UNCLEAR, output)
        self.assertNotIn("Your coins did not move", output)
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertIn("\t-\tpending\t", self.journal.read_text())

    def test_send_rpc_error_with_lost_pin_keeps_pending(self):
        terminal = self.ready(chain={"scan_failure_action": "transfer", "scan_failures": ["pin-transport"]})
        self.send(terminal)
        output = terminal.finish(1)
        self.assertIn("send rpc:", output)
        self.assertIn(UNCLEAR, output)
        self.assertNotIn("Your coins did not move", output)
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertIn("\t-\tpending\t", self.journal.read_text())

    def test_partial_capture_with_scan_failure_keeps_pending(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        fault = Path(directory.name) / "truncate-capture.sh"
        fault.write_text(
            'cat() {\n'
            '  if [[ ${!#} = "$WAIT_FILE" ]] && grep -Fq "Confidential transfer submitted." "$WAIT_FILE"; then\n'
            '    head -n 3 "$WAIT_FILE"\n'
            '    touch "$HOME/capture-read-failed"\n'
            '    return 1\n'
            '  fi\n'
            '  command cat "$@"\n'
            '}\n'
        )
        terminal = self.ready(env={"BASH_ENV": str(fault)}, chain={
            "scan_failure_action": "transfer", "scan_failures": ["early-partial"],
        })
        self.send(terminal)
        output = terminal.finish(1)
        self.assertTrue((self.home / "capture-read-failed").exists())
        self.assertIn(UNCLEAR, output)
        self.assertNotIn("Your coins did not move", output)
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertIn("\t-\tpending\t", self.journal.read_text())
