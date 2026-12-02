import os
import signal
import subprocess
import tempfile
import unittest

import test_seller
from test_seller import SCRIPT, Terminal, coin

SHIELD_OK = "The shield to this wallet (f46612b1fa40) committed in GLOBAL frame 1134945."
OPERATION = "0x" + "d" * 64
PREPARING = "Preparing shield: building the proof locally"
SUBMITTED = f"Submitted, operation ID {OPERATION}. Waiting for network confirmation"
SUBMITTED_TTY = f"Operation {OPERATION[:10]}…{OPERATION[-6:]} submitted. Awaiting confirmation"
SAFE_CLOSE = "This shield has been sent. Closing this window will not cancel it."
KEEP_OPEN = "Do not close this window or press Ctrl-C."


def committed(action, output):
    probe = ('eval "$(sed -n \'/^committed() {/,/^}/p\' "$1")"; OUTPUT=$3; committed "$2"')
    return subprocess.run(["/bin/bash", "-c", probe, "probe", str(SCRIPT), action, output]).returncode == 0


class ShieldTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose

    def test_two_shields_with_real_qclient_success_line_continue(self):
        terminal = self.start(legacy=(10, 20))
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write(" ")
        terminal.wait("2 selected, 30 QUIL · at least 30 min")
        terminal.write("\n")
        terminal.answer("n + Enter = do not shield now: ", "")
        terminal.wait("Shielded 1 of 2 coin(s).")
        terminal.wait("Shielded 2 of 2 coin(s).")
        terminal.wait("Step 5 of 6: Enter the order deposit address")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        output = terminal.finish()
        self.assertNotIn("✗", output)
        self.assertNotIn("was not confirmed", output)
        self.assertEqual([call[2] for call in self.calls("shield")], [coin(101), coin(102)])
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        self.assertEqual(log.read_text().count("  | " + SHIELD_OK), 2)

    def test_committed_matches_real_shield_lines_only_for_shield(self):
        verbose = "The shield of 80000000000 base units to my-wallet committed in GLOBAL frame 1138400."
        self.assertTrue(committed("shield", SHIELD_OK))
        self.assertTrue(committed("shield", f"noise\n{verbose}\n"))
        self.assertFalse(committed("shield", "The shield to this wallet committed in GLOBAL frame x."))
        self.assertFalse(committed("merge", SHIELD_OK))
        self.assertTrue(committed("merge", "The merge committed in GLOBAL frame 7."))
        self.assertTrue(committed("transfer", "The transfer committed in GLOBAL frame 7."))
        self.assertFalse(committed("transfer", "The merge committed in GLOBAL frame 7."))


class ShieldProgressTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose

    def ready(self, delays, *, legacy=(10,), notice="2", **kwargs):
        terminal = self.start(legacy=legacy, env={
            "FAKE_SHIELD_DELAY": delays, "OTC_CHAIN_NOTICE_SECONDS": notice, "TMPDIR": ".",
        }, **kwargs)
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write(" ")
        terminal.wait(f"{len(legacy)} selected, {sum(legacy)} QUIL")
        terminal.write("\n")
        terminal.answer("n + Enter = do not shield now: ", "")
        return terminal

    def quit_at_order(self, terminal):
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.write("q\n")
        return terminal.finish()

    def test_tty_shield_progress_numbers_coins_and_suppresses_warning_after_submission(self):
        terminal = self.ready("prepare=1.2,submitted=2.2", legacy=(10, 20))
        for index in (1, 2):
            terminal.wait(f"Coin {index} of 2 · {PREPARING} · ")
            terminal.wait(SAFE_CLOSE)
            terminal.wait(f"Operation ID: {OPERATION}")
            terminal.wait(f"Coin {index} of 2 · {SUBMITTED_TTY} · ")
            terminal.wait(f"Shielded {index} of 2 coin(s).")
        output = self.quit_at_order(terminal)
        self.assertEqual(output.count(SAFE_CLOSE), 2)
        for submission in output.split(SAFE_CLOSE)[1:]:
            self.assertNotIn(KEEP_OPEN, submission.split("Shielded ", 1)[0])

    def test_interrupt_after_id_checks_saved_shield_when_same_wallet_is_selected(self):
        terminal = self.ready("submitted=5", chain={"inclusion": ["confirmed"]})
        terminal.wait(SAFE_CLOSE)
        os.killpg(terminal.process.pid, signal.SIGINT)
        output = terminal.finish(130)
        self.assertIn("Run it again and select the same wallet to check this shield first.", output)
        self.assertNotIn("No operation ID", output)
        self.assertFalse(list(self.home.glob("quil-otc-output.*")))
        journal = self.home / "quil-otc-backup/shield-state.tsv"
        self.assertIn(f"\t{OPERATION}\tsubmitted\t", journal.read_text())
        restarted = Terminal(self.home, "en", {})
        self.addCleanup(restarted.close)
        self.choose(restarted)
        restarted.wait("This shield is confirmed on-chain.")
        restarted.finish()
        self.assertEqual([call[2] for call in self.calls("inclusion")], [OPERATION])
        self.assertIn(f"\t{OPERATION}\tconfirmed\t", journal.read_text())

    def test_unknown_output_without_id_keeps_generic_progress_and_warning(self):
        terminal = self.ready("prepare=1.1,unknown=2.2")
        terminal.wait(PREPARING)
        terminal.wait("qclient is still working")
        output = terminal.finish(1)
        self.assertIn(KEEP_OPEN, output)
        self.assertIn("No operation ID is available.", output)
        self.assertNotIn(SAFE_CLOSE, output)
        self.assertNotIn("Awaiting confirmation", output)
        self.assertIn("\t-\tpending\t", (self.home / "quil-otc-backup/shield-state.tsv").read_text())

    def test_non_tty_shield_progress_prints_each_stage_once(self):
        with tempfile.TemporaryFile() as errors:
            terminal = self.ready("prepare=1.1,witnesses=0,rebuild=0,submitted=1.8", stderr=errors.fileno())
            output = self.quit_at_order(terminal)
            errors.seek(0)
            progress = errors.read().decode()
        stages = (
            PREPARING, "Waiting for the node to prepare spend data",
            "The network fee changed. Rebuilding the proof", SUBMITTED,
        )
        self.assertTrue(all(progress.count(stage) == 1 for stage in stages), progress)
        self.assertEqual(sorted(stages, key=progress.index), list(stages))
        self.assertNotIn(KEEP_OPEN, progress)
        self.assertNotIn("\r", progress)
        self.assertNotIn("\x1b[K", progress)
        self.assertEqual(output.count(SAFE_CLOSE), 1)


if __name__ == "__main__":
    unittest.main()
