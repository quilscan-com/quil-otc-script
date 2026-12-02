from pathlib import Path
import subprocess
import tempfile
import unittest

import test_transfer_recovery as recovery
from test_seller import HERE, Terminal
from test_transfer import OPERATION, UNCLEAR


class JournalLockTests(unittest.TestCase):
    def test_released_lock_is_reacquired_but_storage_errors_still_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.tsv"
            lock = state.with_suffix(".tsv.lock")
            lock.mkdir()
            writer = r'''
                source "$1"
                STATE_FILE=$2
                mkdir() {
                  command mkdir "$@" && return 0
                  [ "$2" != "$STATE_FILE.lock" ] || command rmdir -- "$2"
                  return 1
                }
                state_write printf '%s\n' saved
            '''
            args = ["/bin/bash", "-c", writer, "bash", str(HERE.parent / "lib/shield-journal.sh")]
            result = subprocess.run([*args, str(state)], capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertEqual(state.read_text(), "saved\n")
            self.assertFalse(lock.exists())
            blocked = state.with_name("blocked.tsv")
            blocked.with_suffix(".tsv.lock").touch()
            result = subprocess.run([*args, str(blocked)], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(blocked.exists())


class TransferStartAndLockTests(unittest.TestCase):
    start = recovery.TransferRecoveryTests.start
    calls = recovery.TransferRecoveryTests.calls
    choose = recovery.TransferRecoveryTests.choose
    pick = recovery.TransferRecoveryTests.pick
    order = recovery.TransferRecoveryTests.order
    amount = recovery.TransferRecoveryTests.amount
    confirm = recovery.TransferRecoveryTests.confirm
    ready = recovery.TransferRecoveryTests.ready
    send = recovery.TransferRecoveryTests.send
    journal = recovery.TransferRecoveryTests.journal
    complete = recovery.TransferRecoveryTests.complete

    def test_lock_still_held_after_matching_terminal_record_is_published(self):
        for status, message in (
            ("confirmed", "Your previous transfer is confirmed on-chain."),
            ("rejected", "The network rejected this transfer."),
        ):
            with self.subTest(status=status):
                self.complete("timeout", chain={"inclusion": [status]})
                published = self.journal.read_text().replace("\tsubmitted\t", f"\t{status}\t")
                (self.home / "published.tsv").write_text(published)
                lock = self.journal.with_suffix(".tsv.lock")
                lock.mkdir()
                fault = self.home / "publish-on-contention.sh"
                fault.write_text(r'''mkdir() {
                  command mkdir "$@" && return 0
                  if [[ ${!#} = */transfer-state.tsv.lock && -f "$HOME/published.tsv" ]]; then
                    command mv "$HOME/published.tsv" "${2%.lock}"
                  fi
                  return 1
                }
                ''')
                retry = Terminal(self.home, "en", {"BASH_ENV": str(fault)})
                self.addCleanup(retry.close)
                output = retry.finish()
                self.assertIn(message, output)
                self.assertIn(f"Operation ID: {OPERATION}", output)
                self.assertNotIn("Transfer journal write lock", output)
                self.assertEqual(self.journal.read_text(), published)
                self.assertTrue(lock.is_dir())
                self.assertEqual(len(self.calls("transfer")), 1)
                self.assertEqual(len(self.calls("inclusion")), 2)

    def test_registration_and_failure_marker_fault_keep_transfer_unsent(self):
        with tempfile.TemporaryDirectory() as directory:
            fault = Path(directory) / "start-fault.sh"
            fault.write_text(r'''mktemp() {
              case "$1" in
                */transfer-state.tsv.*)
                  if [ -s "${1%.*}" ]; then return 1; fi ;;
                */quil-otc-output.*)
                  local made
                  made=$(command mktemp "$@") || return $?
                  if grep -Fq $'\tpending\t' "$HOME/quil-otc-backup/transfer-state.tsv" 2>/dev/null; then
                    mkdir "$made.not-started" || return $?
                  fi
                  printf '%s\n' "$made"
                  return 0 ;;
              esac
              command mktemp "$@"
            }
            ''')
            run = self.ready(env={"BASH_ENV": str(fault), "TMPDIR": directory})
            self.send(run)
            output = run.finish(1)
        self.assertEqual(self.calls("transfer"), [])
        self.assertIn("\t-\tpending\t", self.journal.read_text())
        self.assertIn("qclient could not start. This transfer was not sent.", output)
        self.assertIn("could not read or update the transfer record", output)
        self.assertNotIn(UNCLEAR, output)
