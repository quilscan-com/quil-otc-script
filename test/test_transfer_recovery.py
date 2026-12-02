from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import test_seller
import test_transfer as transfer
from test_seller import ADDRESS, HERE, Terminal
from test_transfer import OPERATION, UNKNOWN_PROMPT

RECENT_WARNING = "The previous transfer may already have been sent, and your coins may be on the way."

class TransferRecoveryTests(unittest.TestCase):
    start = transfer.TransferTests.start
    calls = transfer.TransferTests.calls
    choose = transfer.TransferTests.choose
    pick = transfer.TransferTests.pick
    order = transfer.TransferTests.order
    amount = transfer.TransferTests.amount
    confirm = transfer.TransferTests.confirm
    restart = transfer.TransferTests.restart
    ready = transfer.TransferTests.ready
    send = transfer.TransferTests.send
    journal = transfer.TransferTests.journal

    def complete(self, mode, status=0, **kwargs):
        terminal = self.ready(mode=mode, **kwargs)
        self.send(terminal)
        return terminal.finish(status)

    def test_orphaned_qclient_blocks_even_after_recovery_window(self):
        first = self.ready(delays="prepare=30")
        self.send(first, 10)
        pid_file = self.home / "qclient.pid"
        while not pid_file.exists() or not pid_file.read_text().strip():
            self.assertGreater(first.remaining(), 0, "qclient did not start")
            time.sleep(0.025)
        child = int(pid_file.read_text())
        try:
            row = self.journal.read_text().rstrip("\n").split("\t")
            fault = self.home / "parent-loss.sh"
            fault.write_text(
                "kill() {\n"
                '  if [[ $1 = -0 && $2 = "$DEAD_PARENT_PID" ]]; then return 1; fi\n'
                '  builtin kill "$@"\n'
                "}\n"
                "date() {\n"
                '  if [[ $* = "+%s" ]]; then printf "%s\\n" "$LATER_EPOCH"; '
                'else command date "$@"; fi\n'
                "}\n"
            )
            retry = Terminal(self.home, "en", {"BASH_ENV": str(fault),
                                               "DEAD_PARENT_PID": str(first.process.pid),
                                               "LATER_EPOCH": str(int(time.time()) + 7200)})
            self.addCleanup(retry.close)
            retry.wait("qclient is still running the previous transfer.")
            output = retry.finish()
            os.kill(child, 0)
            self.assertEqual(int(row[8]), os.getpgid(child))
            self.assertNotIn(UNKNOWN_PROMPT, output)
            self.assertEqual(len(self.calls("transfer")), 1)
            self.assertEqual(self.journal.read_text().rstrip("\n").split("\t"), row)
        finally:
            if first.process.poll() is None:
                first.deadline = time.monotonic() + 8
                os.killpg(first.process.pid, signal.SIGINT)
                first.finish(1)

    def test_unknown_transfer_uses_recorded_site_and_shows_details(self):
        with patch("test_seller.SITE", "https://first.invalid"):
            self.complete("no-id", 1)
        stamp = self.journal.read_text().split("\t")[5]
        with patch("test_seller.SITE", "https://second.invalid"):
            retry = self.restart()
            retry.wait("https://first.invalid/otc/status")
            output = retry.finish()
        self.assertIn("https://first.invalid/otc/status", output)
        self.assertNotIn("https://second.invalid/otc/status", output)
        self.assertIn(stamp, output)
        self.assertIn("50 QUIL", output)
        self.assertIn(ADDRESS[:12] + "…" + ADDRESS[-12:], output)

    def test_old_seven_column_pending_requires_manual_site_verification(self):
        self.complete("no-id", 1)
        row = self.journal.read_text().split("\t")[:7]
        self.journal.write_text("\t".join(row).rstrip("\n") + "\n")
        output = self.restart().finish()
        self.assertIn(RECENT_WARNING, output)
        self.assertNotIn(UNKNOWN_PROMPT, output)
        row[5] = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.journal.write_text("\t".join(row).rstrip("\n") + "\n")
        fault = self.home / "no-qclient-process.sh"
        fault.write_text("pgrep() { return 1; }\n")
        retry = self.restart(BASH_ENV=str(fault))
        retry.wait("The original site is unknown.")
        retry.wait("An older script left this record without a qclient process group.")
        retry.wait("pgrep -fl ")
        retry.answer(UNKNOWN_PROMPT, "")
        output = retry.finish()
        self.assertNotIn(f"{test_seller.SITE}/otc/status", output)
        self.assertIn("\tpending\t", self.journal.read_text())
        retry = self.restart(BASH_ENV=str(fault))
        retry.answer(UNKNOWN_PROMPT, "y")
        retry.wait("Step 2 of 6: Choose the wallet to sell from")
        self.choose(retry)
        self.order(retry)
        self.amount(retry, "q")
        retry.finish()
        self.assertEqual(self.journal.read_text(), "")
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_legacy_manual_check_is_independent_of_host_qclient(self):
        process = subprocess.Popen(
            [str(HERE / "bin/qclient"), "30"], executable="/bin/sleep",
        )
        try:
            matches = subprocess.check_output(
                ["/usr/bin/pgrep", "-f", r"(^|[[:space:]/])[q]client([[:space:]]|$)"],
                text=True, timeout=2,
            )
            self.assertIn(str(process.pid), matches.splitlines())
            self.test_old_seven_column_pending_requires_manual_site_verification()
        finally:
            process.terminate()
            process.wait(timeout=2)

    def test_legacy_seven_columns_cannot_retry_with_an_orphan(self):
        first = self.ready(delays="prepare=30")
        self.send(first, 10)
        pid_file = self.home / "qclient.pid"
        try:
            while not pid_file.exists() or not pid_file.read_text().strip():
                self.assertGreater(first.remaining(), 0, "qclient did not start")
                time.sleep(0.025)
            child = int(pid_file.read_text())
            row = self.journal.read_text().split("\t")[:7]
            row[5] = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
            row = "\t".join(row) + "\n"
            self.journal.write_text(row)
            fault = self.home / "parent-loss.sh"
            fault.write_text('kill() { if [[ $1 = -0 && $2 = "$DEAD_PARENT_PID" ]]; then return 1; fi; builtin kill "$@"; }\n')
            retry = Terminal(self.home, "en", {"BASH_ENV": str(fault), "DEAD_PARENT_PID": str(first.process.pid)})
            self.addCleanup(retry.close)
            retry.wait("An older script left this record without a qclient process group.")
            output = retry.finish()
            os.kill(child, 0)
            self.assertIn("A qclient process is still running. Wait for it to finish and run the script again.", output)
            self.assertNotIn(UNKNOWN_PROMPT, output)
            self.assertEqual(self.journal.read_text(), row)
            self.assertEqual(len(self.calls("transfer")), 1)
        finally:
            if first.process.poll() is None:
                first.deadline = time.monotonic() + 8
                os.killpg(first.process.pid, signal.SIGINT)
                first.finish(1)

    def test_pending_recovery_blocks_before_5400_seconds_and_enter_keeps_old_record(self):
        self.complete("no-id", 1)
        row = self.journal.read_text().split("\t")
        now = 1_800_000_000
        fault = self.home / "fixed-now.sh"
        fault.write_text('date() { if [[ $* = "+%s" ]]; then printf "%s\\n" "$FIXED_NOW"; else command date "$@"; fi; }\n')
        for seconds in (5399, 5400):
            with self.subTest(seconds=seconds):
                row[5] = datetime.fromtimestamp(now - seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                self.journal.write_text("\t".join(row))
                retry = Terminal(self.home, "en", {"BASH_ENV": str(fault), "FIXED_NOW": str(now)})
                self.addCleanup(retry.close)
                if seconds == 5400:
                    retry.answer(UNKNOWN_PROMPT, "")
                output = retry.finish()
                self.assertEqual(RECENT_WARNING in output, seconds < 5400)
                self.assertEqual(UNKNOWN_PROMPT in output, seconds >= 5400)
                if seconds < 5400:
                    deadline = datetime.fromtimestamp(now + 1, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.assertIn(deadline, output)
                self.assertNotIn("Step 2 of 6", output)
                self.assertEqual(self.journal.read_text(), "\t".join(row))
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_missing_wallet_retains_submitted_record_without_querying(self):
        self.complete("timeout", chain={"inclusion": ["confirmed"]})
        saved = self.journal.read_text()
        original = self.wallet.resolve()
        original.rename(original.with_name("renamed"))
        output = self.restart().finish()
        self.assertIn(f"The recorded wallet folder is missing: {original}", output)
        self.assertIn(f"Operation ID: {OPERATION}", output)
        self.assertNotIn("still awaiting confirmation", output)
        self.assertEqual(self.journal.read_text(), saved)
        check, = self.calls("inclusion")
        self.assertEqual(check[check.index("--wait") + 1], "3600")

    def test_confirmed_configuration_error_reports_recorded_wallet(self):
        self.complete("timeout", chain={"inclusion": ["config-error"]})
        saved = self.journal.read_text()
        output = self.restart().finish()
        self.assertIn(f"Could not verify the transfer with the wallet at {self.wallet.resolve()}", output)
        self.assertIn("Restore the original wallet folder at that path", output)
        self.assertIn(f"Operation ID: {OPERATION}", output)
        self.assertNotIn("still awaiting confirmation", output)
        self.assertEqual(self.journal.read_text(), saved)

    def test_inclusion_failures_keep_record_and_ask_to_check_later(self):
        self.complete("timeout", chain={"inclusion": ["noanswer", "network-error", "unknown-output", "confirmed"]})
        saved = self.journal.read_text()
        for outcome in ("noanswer", "network-error", "unknown-output"):
            with self.subTest(outcome=outcome):
                output = self.restart().finish()
                self.assertIn("Could not check the transfer result. Try again later. Your transfer record is still saved.", output)
                self.assertIn(f"Operation ID: {OPERATION}", output)
                self.assertNotIn("Restore the original wallet folder", output)
                self.assertEqual(self.journal.read_text(), saved)
        self.assertIn("Your previous transfer is confirmed", self.restart().finish())
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertEqual(len(self.calls("inclusion")), 5)

    def test_startup_shows_confirmed_and_rejected_before_wallet_selection(self):
        cases = (("confirmed", 0, "Your previous transfer is confirmed on-chain."),
                 ("rejected", 1, "No coins were spent and no fee was charged."))
        for mode, status, message in cases:
            with self.subTest(mode=mode):
                self.complete(mode, status)
                retry = self.restart()
                retry.wait("Choose the wallet to sell from")
                self.choose(retry)
                self.order(retry)
                self.amount(retry, "q")
                output = retry.finish()
                self.assertIn(message, output)
                self.assertLess(output.index(message), output.index("Choose the wallet to sell from"))
                self.assertIn(f"Operation ID: {OPERATION}", output)
                if mode == "confirmed":
                    self.assertIn("My orders:", output)
                check, = self.calls("inclusion")
                self.assertEqual(check[check.index("--wait") + 1], "3600")

    def test_exec_failure_restores_previous_terminal_row(self):
        self.complete("confirmed")
        saved = self.journal.read_text()
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "qclient"
            shutil.copy2(HERE / "bin/qclient", fake)
            shutil.copy2(HERE / "bin/scan_failures.py", fake.parent)
            path = f"{fake.parent}:{HERE / 'bin'}:{os.environ['PATH']}"
            chosen = subprocess.check_output(["/bin/bash", "-c", "command -v qclient"],
                                             env={**os.environ, "PATH": path}, text=True).strip()
            self.assertEqual(chosen, str(fake))
            retry = Terminal(self.home, "en", {"PATH": path})
            self.addCleanup(retry.close)
            self.choose(retry)
            self.order(retry)
            self.amount(retry, "50")
            retry.wait("Enter only = do not send, choose the amount again: ")
            fake.rename(fake.with_name("unavailable"))
            retry.write("y\n")
            output = retry.finish(1)
        self.assertEqual(self.journal.read_text(), saved)
        self.assertIn("qclient could not start. This transfer was not sent.", output)
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_started_qclient_returning_127_keeps_uncertain_row(self):
        output = self.complete("exit-127", 1)
        self.assertIn(transfer.UNCLEAR, output)
        self.assertIn("\tpending\t", self.journal.read_text())
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_registration_failure_restores_only_its_own_reservation(self):
        self.complete("confirmed")
        previous = self.journal.read_text()
        fault = self.home / "fail-registration.sh"
        fault.write_text('''mv() {
          if [[ $4 = */transfer-state.tsv ]]; then
            if awk -F '\\t' '$5 == "pending" && $9 != "-" { hit=1 } END { exit !hit }' "$3"; then
              if [[ $REGISTRATION_FAULT = replace ]]; then printf '%s\\n' 'another row' > "$4"; fi
              return 1
            fi
            if [[ $REGISTRATION_FAULT = rollback ]] && grep -Fq $'\\tpending\\t' "$4"; then return 1; fi
          fi
          command mv "$@"
        }
        ''')
        for failure in ("registration", "replace", "rollback"):
            with self.subTest(failure=failure):
                self.journal.write_text(previous)
                retry = Terminal(self.home, "en", {"BASH_ENV": str(fault), "REGISTRATION_FAULT": failure})
                self.addCleanup(retry.close)
                self.choose(retry)
                self.order(retry)
                self.amount(retry, "50")
                self.send(retry)
                output = retry.finish(1)
                if failure == "replace":
                    self.assertIn("could not read or update the transfer record", output)
                    self.assertEqual(self.journal.read_text(), "another row\n")
                elif failure == "rollback":
                    self.assertIn("could not read or update the transfer record", output)
                    row = self.journal.read_text().rstrip("\n").split("\t")
                    self.assertEqual((row[3:5], row[8]), (["-", "pending"], "-"))
                else:
                    self.assertIn("qclient could not start. This transfer was not sent.", output)
                    self.assertEqual(self.journal.read_text(), previous)
                self.assertNotIn(transfer.UNCLEAR, output)
                self.assertEqual(len(self.calls("transfer")), 1)

    def test_concurrent_checks_wait_for_busy_write_lock(self):
        self.complete("timeout", chain={"inclusion": ["confirmed"]})
        lock = self.journal.with_suffix(".tsv.lock")
        lock.mkdir()
        attempted = self.home / "lock-attempted"
        fault = self.home / "observe-lock.sh"
        fault.write_text('''mkdir() {
          command mkdir "$@" && return 0
          if [[ ${!#} = */transfer-state.tsv.lock ]]; then : > "$HOME/lock-attempted"; fi
          return 1
        }
        ''')
        retry = Terminal(self.home, "en", {"BASH_ENV": str(fault)})
        self.addCleanup(retry.close)
        try:
            while not attempted.exists():
                self.assertGreater(retry.remaining(), 0, "no competing write")
                time.sleep(0.025)
            self.journal.write_text(self.journal.read_text().replace("\tsubmitted\t", "\tconfirmed\t"))
        finally:
            lock.rmdir()
        output = retry.finish()
        self.assertIn("Your previous transfer is confirmed", output)
        self.assertNotIn("Transfer journal write lock", output)
        self.assertIn("\tconfirmed\t", self.journal.read_text())
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertEqual(len(self.calls("inclusion")), 2)

    def test_recovery_reports_lock_only_if_it_stays_busy(self):
        self.complete("timeout", chain={"inclusion": ["confirmed"]})
        saved = self.journal.read_text()
        lock = self.journal.with_suffix(".tsv.lock")
        lock.mkdir()
        retry = self.restart()
        retry.wait("Checking your previous transfer")
        start = time.monotonic()
        output = retry.finish(1)
        self.assertGreaterEqual(time.monotonic() - start, 1.5)
        self.assertIn("Transfer journal write lock", output)
        self.assertEqual(self.journal.read_text(), saved)
        self.assertTrue(lock.is_dir())

    def test_concurrent_checks_accept_matching_terminal_result(self):
        self.complete("timeout", chain={"inclusion": ["confirmed"]})
        slower = Terminal(self.home, "en", {"FAKE_DELAY": "inclusion=3"})
        self.addCleanup(slower.close)
        slower.wait("Checking your previous transfer")
        self.assertIn("Your previous transfer is confirmed", self.restart().finish())
        self.assertIn("Your previous transfer is confirmed", slower.finish())
        self.assertIn("\tconfirmed\t", self.journal.read_text())
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertEqual(len(self.calls("inclusion")), 3)

    def test_concurrent_check_blocks_if_record_is_for_another_operation(self):
        self.complete("timeout", chain={"inclusion": ["confirmed"]})
        slower = Terminal(self.home, "en", {"FAKE_DELAY": "inclusion=2"})
        self.addCleanup(slower.close)
        slower.wait("Checking your previous transfer")
        newer = self.journal.read_text().replace(OPERATION, "0x" + "f" * 64)
        self.journal.write_text(newer)
        output = slower.finish(1)
        self.assertIn("could not read or update the transfer record", output)
        self.assertEqual(self.journal.read_text(), newer)
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_batched_stages_all_log_but_tty_only_draws_last(self):
        output = self.complete("confirmed", delays="submitted=1.3",
                               env={"FAKE_TRANSFER_BATCH": "1"})
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        stages = [line.split("transfer stage: ")[1].split(" after")[0]
                  for line in log.read_text().splitlines() if "transfer stage: " in line]
        self.assertEqual(stages, ["preparing", "witnesses", "rebuilding", "submitted", "confirmed"])
        for stage in (transfer.WITNESSES, transfer.REBUILD):
            self.assertNotIn(f"\r\x1b[K  {stage} · ", output)
