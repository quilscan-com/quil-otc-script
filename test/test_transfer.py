import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import signal
import tempfile
import time
import unittest

import test_seller
from test_seller import ADDRESS, HERE, KEY, UNITS, Terminal


OPERATION = "0x" + "d" * 64
PREPARING = "Preparing transfer: scanning the wallet and building the proof locally"
WITNESSES = "Waiting for the node to prepare spend data"
REBUILD = "The network fee changed. Rebuilding the proof"
SUBMITTED = f"Submitted, operation ID {OPERATION}. Waiting for network confirmation"
SUBMITTED_TTY = f"Operation {OPERATION[:10]}…{OPERATION[-6:]} submitted. Awaiting confirmation"
SAFE_CLOSE = "This transfer has been sent. You can close this window"
UNCLEAR = "The transfer result is unclear. It may already have been submitted."
ACTIVE = f"Another seller script is waiting for this transfer (operation ID {OPERATION})."
UNKNOWN_PROMPT = "y + Enter = it did not arrive, clear the record and continue; Enter only = keep the record and quit: "
DELAYED_STAGES = "prepare=1.2,witnesses=1.2,rebuild=1.2,submitted=1.5"


class TransferTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm

    @property
    def journal(self):
        return self.home / "quil-otc-backup/transfer-state.tsv"

    def restart(self, **env):
        terminal = Terminal(self.home, "en", env)
        self.addCleanup(terminal.close)
        return terminal

    def ready(self, *, mode="confirmed", delays="", env=None, **kwargs):
        terminal = self.start(coins=(200,), env={
            "FAKE_TRANSFER_MODE": mode, "FAKE_TRANSFER_DELAY": delays, **(env or {}),
        }, **kwargs)
        self.choose(terminal)
        if kwargs.get("stderr") is None:
            self.order(terminal)
        else:
            terminal.wait("(q + Enter = quit the script):\r\n")
            while b"> " not in os.pread(kwargs["stderr"], 1024, 0):
                self.assertGreater(terminal.remaining(), 0, "missing readline prompt on stderr")
                time.sleep(0.02)
            terminal.write(ADDRESS + "\n")
            terminal.answer("Enter only = paste again: ", "y")
        self.amount(terminal, "50")
        return terminal

    def send(self, terminal, timeout=7):
        self.confirm(terminal)
        terminal.deadline = time.monotonic() + timeout

    def test_tty_shows_each_transfer_stage(self):
        terminal = self.ready(delays=DELAYED_STAGES)
        self.send(terminal)
        for stage in (PREPARING, WITNESSES, REBUILD):
            terminal.wait(f"\r\x1b[K  {stage} · ")
        terminal.wait(SAFE_CLOSE)
        terminal.wait(f"\r\x1b[K  {SUBMITTED_TTY} · ")
        terminal.wait("Transfer confirmed on-chain")
        output = terminal.finish()
        self.assertIn(f"Operation ID: {OPERATION}", output)
        self.assertIn("\tconfirmed\t", self.journal.read_text())

    def test_non_tty_prints_each_stage_once(self):
        with tempfile.TemporaryFile() as errors:
            terminal = self.ready(delays=DELAYED_STAGES, stderr=errors.fileno())
            before_transfer = os.fstat(errors.fileno()).st_size
            self.send(terminal)
            terminal.finish()
            errors.seek(before_transfer)
            output = errors.read().decode()
        stages = (PREPARING, WITNESSES, REBUILD, SUBMITTED)
        self.assertTrue(all(output.count(stage) == 1 for stage in stages), output)
        self.assertEqual(sorted(stages, key=output.index), list(stages))
        self.assertNotIn("\r", output)
        self.assertNotIn("\x1b", output)

    def test_no_keep_open_warning_after_submission(self):
        terminal = self.ready(delays="submitted=3.2", env={"OTC_CHAIN_NOTICE_SECONDS": "2"})
        self.send(terminal)
        output = terminal.finish()
        self.assertIn(SAFE_CLOSE, output)
        after_submission = output.split(SAFE_CLOSE, 1)[1]
        self.assertNotIn("Do not close this window", after_submission)
        self.assertNotIn("Keep this window open", output[output.index(PREPARING):])

    def interrupt_and_restart(self, result):
        terminal = self.ready(env={"FAKE_HOLD_RESULT": "transfer"}, chain={"inclusion": [result]})
        self.send(terminal)
        terminal.wait(SAFE_CLOSE)
        terminal.wait(SUBMITTED_TTY)
        terminal.process.send_signal(signal.SIGINT)
        output = terminal.finish(130)
        self.assertIn("Run the script again to check this transfer.", output)
        self.assertNotIn(UNCLEAR, output)
        wallet, address, units, op, status, *_ = self.journal.read_text().strip().split("\t")
        self.assertEqual((wallet, address, units, op, status),
                         (str(self.wallet.resolve()), ADDRESS, str(50 * UNITS), OPERATION, "submitted"))
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.home / "qclient.pid").read_text()), 0)
        return self.restart()

    def test_interrupted_submission_rechecks_confirmed(self):
        terminal = self.interrupt_and_restart("confirmed")
        terminal.wait("Your previous transfer is confirmed on-chain.")
        terminal.wait("Check the deposit and payout status in My orders:")
        terminal.finish()
        self.assertEqual([call[2] for call in self.calls("inclusion")], [OPERATION])
        self.assertIn("\tconfirmed\t", self.journal.read_text())

    def test_interrupted_submission_rechecks_rejected(self):
        terminal = self.interrupt_and_restart("rejected")
        terminal.wait("The network rejected this transfer. No coins were spent and no fee was charged.")
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "q")
        terminal.finish()
        self.assertEqual([call[2] for call in self.calls("inclusion")], [OPERATION])
        self.assertIn("\trejected\t", self.journal.read_text())

    def test_interrupted_submission_rechecks_pending(self):
        terminal = self.interrupt_and_restart("pending0")
        terminal.wait("This transfer is still awaiting confirmation. The script will check it again next time.")
        output = terminal.finish()
        self.assertNotIn("How much do you want to sell?", output)
        self.assertEqual([call[2] for call in self.calls("inclusion")], [OPERATION])
        self.assertIn("\tsubmitted\t", self.journal.read_text())

    def test_interrupted_submission_prompts_to_upgrade_unsupported_qclient(self):
        terminal = self.interrupt_and_restart("unsupported")
        terminal.wait("it has no token inclusion command.")
        terminal.finish()
        self.assertIn("\tsubmitted\t", self.journal.read_text())

    def test_no_id_requires_explicit_confirmation_before_continuing(self):
        terminal = self.ready(mode="no-id")
        self.send(terminal)
        terminal.wait(UNCLEAR)
        terminal.finish(1)
        self.assertIn("\t-\tpending\t", self.journal.read_text())
        row = self.journal.read_text().rstrip("\n").split("\t")
        row[5] = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.journal.write_text("\t".join(row) + "\n")
        terminal = self.restart()
        terminal.answer(UNKNOWN_PROMPT, "")
        terminal.finish()
        self.assertIn("\t-\tpending\t", self.journal.read_text())
        terminal = self.restart()
        terminal.answer(UNKNOWN_PROMPT, "y")
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "q")
        terminal.finish()
        self.assertEqual(self.journal.read_text(), "")
        self.assertFalse(self.calls("inclusion"))
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_output_temp_failure_rolls_back_prepared_transfer(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        wrapper = Path(directory.name) / "mktemp"
        wrapper.write_text(
            '#!/bin/bash\n'
            'if [[ $1 == *quil-otc-output.* && -e "$HOME/fail-output" ]]; then\n'
            '  cat "$HOME/quil-otc-backup/transfer-state.tsv" > "$HOME/before-output-failure"\n'
            '  exit 1\n'
            'fi\n'
            'exec /usr/bin/mktemp "$@"\n'
        )
        wrapper.chmod(0o700)
        terminal = self.ready(env={"PATH": f"{HERE / 'bin'}:{directory.name}:{os.environ['PATH']}"})
        (self.home / "fail-output").touch()
        self.send(terminal)
        terminal.wait("The script could not create a temporary file.")
        terminal.finish(1)
        self.assertIn("\t-\tpending\t", (self.home / "before-output-failure").read_text())
        self.assertFalse(self.journal.exists() and self.journal.read_text())
        self.assertFalse(self.calls("transfer"))

    def test_second_script_sees_submitted_transfer(self):
        first = self.ready(delays="submitted=6")
        self.send(first, 10)
        first.wait(SAFE_CLOSE)
        second = self.restart()
        second.wait(ACTIVE)
        secondary_output = second.finish()
        first.finish()
        self.assertNotIn("How much do you want to sell?", secondary_output)
        self.assertEqual(len(self.calls("transfer")), 1)
        check, = self.calls("inclusion")
        self.assertEqual(check[check.index("--wait") + 1], "3600")

    def test_stale_confirmation_cannot_start_another_transfer(self):
        first = self.ready()
        second = self.restart()
        self.choose(second)
        self.order(second)
        self.amount(second, "50")
        second.wait("Enter only = do not send, choose the amount again: ")
        self.send(first)
        first.finish()
        second.write("y\n")
        second.wait("Your previous transfer is confirmed on-chain.")
        second.finish()
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_transfer_stages_and_elapsed_times_are_logged(self):
        terminal = self.ready(delays=DELAYED_STAGES)
        self.send(terminal)
        terminal.finish()
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        text = log.read_text()
        stages = [line.split("transfer stage: ", 1)[1].split(" after ")
                  for line in text.splitlines() if "transfer stage: " in line]
        self.assertEqual([stage for stage, _ in stages],
                         ["preparing", "witnesses", "rebuilding", "submitted", "confirmed"])
        timings = [int(elapsed.removesuffix("s")) for _, elapsed in stages]
        self.assertEqual(timings[0], 0)
        self.assertEqual(timings, sorted(timings))
        self.assertGreater(timings[3], 0)
        self.assertNotIn(KEY, text)

    def test_timeout_preserves_submitted_transfer(self):
        terminal = self.ready(mode="timeout")
        self.send(terminal)
        terminal.wait("This transfer is still awaiting confirmation.")
        terminal.finish()
        self.assertIn("\tsubmitted\t", self.journal.read_text())

    def test_rejection_records_that_nothing_was_spent(self):
        terminal = self.ready(mode="rejected")
        self.send(terminal)
        terminal.wait("No coins were spent and no fee was charged.")
        terminal.finish(1)
        self.assertIn("\trejected\t", self.journal.read_text())

    def test_unrecognized_pre_submit_failure_keeps_pending_record(self):
        terminal = self.ready(mode="pre-submit-failure")
        self.send(terminal)
        terminal.wait(UNCLEAR)
        output = terminal.finish(1)
        self.assertNotIn(SAFE_CLOSE, output)
        self.assertIn("\t-\tpending\t", self.journal.read_text())

    def assert_scan_interruption_returns_to_amount(self, mode, *, after_limit=False):
        terminal = self.ready(chain={"scan_failure_action": "transfer", "scan_failure_mode": mode})
        self.send(terminal)
        self.amount(terminal, "q")
        output = terminal.finish()
        self.assertIn("This transfer was not sent. Your coins did not move. qclient stopped while scanning coins.", output)
        self.assertEqual("The scan took longer than usual. You can try again in a little while." in output, after_limit)
        self.assertNotIn(UNCLEAR, output)
        self.assertEqual(self.journal.read_text(), "")
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_transfer_scan_interruption_rolls_back_reservation(self):
        self.assert_scan_interruption_returns_to_amount("other")

    def test_transfer_scan_timeout_suggests_trying_again_later(self):
        self.assert_scan_interruption_returns_to_amount("alone", after_limit=True)

    def test_transfer_scan_interruption_with_operation_keeps_submitted_record(self):
        terminal = self.ready(chain={"scan_failure_action": "transfer", "scan_failure_mode": "operation"})
        self.send(terminal)
        output = terminal.finish(1)
        self.assertIn("scan stopped at page 381", output)
        self.assertIn(UNCLEAR, output)
        self.assertNotIn("This transfer was not sent", output)
        self.assertIn(f"\t{OPERATION}\tsubmitted\t", self.journal.read_text())

    def test_script_version_0_1_22(self):
        terminal = self.start()
        terminal.wait("Quilscan OTC · Sell QUIL · 0.1.22")
        self.choose(terminal)
        terminal.finish()
