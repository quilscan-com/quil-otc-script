import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

import test_seller
import test_seller_regressions
from test_seller import HERE, SCRIPT, Terminal, UNITS, coin


class BundleTests(unittest.TestCase):
    def test_standalone_script_matches_sources(self):
        subprocess.run([sys.executable, str(HERE.parent / "bundle.py"), "--check"], check=True, timeout=5)


class JournalSafetyTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose
    calls = test_seller.SellerTests.calls
    select_first = test_seller_regressions.ShieldJournalTests.select_first

    @property
    def journal(self):
        return self.home / "quil-otc-backup/shield-state.tsv"

    def assert_locked_after_rename(self):
        before = self.journal.read_bytes()
        self.wallet.rename(self.wallet.with_name("renamed wallet"))
        terminal = Terminal(self.home, "en", {})
        self.addCleanup(terminal.close)
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL")
        terminal.write(" ")
        terminal.wait("1 selected, 20 QUIL")
        terminal.write(" \n")
        terminal.finish()
        self.assertEqual(self.journal.read_bytes(), before)

    def test_wallet_rename_keeps_legacy_tsv_row(self):
        terminal = self.start(legacy=(10, 20))
        self.journal.parent.mkdir(exist_ok=True)
        self.journal.write_text(f"{self.wallet.resolve()}\t{coin(101)}\t{10 * UNITS}\t-\tpending\n")
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL")
        terminal.write("\n")
        terminal.finish()
        self.assert_locked_after_rename()
        self.assertFalse(self.calls("shield"))

    def test_wallet_rename_keeps_newly_written_tsv_row(self):
        terminal = self.start(legacy=(10, 20), chain={"shield_plan": ["no-id"]})
        self.select_first(terminal)
        terminal.write("\n")
        terminal.finish(1)
        self.assertIn("\tpending\t", self.journal.read_text())
        self.assert_locked_after_rename()
        self.assertEqual(len(self.calls("shield")), 1)

    def test_confirmed_row_blocks_a_second_process_with_a_stale_selection(self):
        first = self.start(legacy=(10,))
        self.select_first(first)
        second = Terminal(self.home, "en", {})
        self.addCleanup(second.close)
        self.select_first(second)
        first.write("\n")
        first.answer("> ", "q")
        first.finish()
        second.write("\n")
        try:
            second.wait("already has a shield record. Skipping it.")
        finally:
            self.assertEqual(len(self.calls("shield")), 1)
        second.answer("> ", "q")
        second.finish()
        self.assertIn("\tconfirmed\t", self.journal.read_text())

    def test_log_directory_becomes_unwritable_after_start(self):
        terminal = self.start(legacy=(10,))
        self.select_first(terminal)
        logs = self.journal.parent / "logs"
        logs.rename(logs.with_name("previous-logs"))
        logs.write_text("Replaces the log directory after the log was opened")
        terminal.write("\n")
        terminal.wait("could not write the diagnostic log")
        terminal.answer("> ", "q")
        terminal.finish()
        self.assertEqual(len(self.calls("shield")), 1)
        self.assertIn("\tconfirmed\t", self.journal.read_text())

    def test_output_temp_failure_leaves_no_journal_row(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        wrapper = Path(directory.name) / "mktemp"
        wrapper.write_text(
            '#!/bin/bash\n'
            'if [[ $1 == *quil-otc-output.* && -e "$HOME/fail-output" ]]; then exit 1; fi\n'
            'exec /usr/bin/mktemp "$@"\n'
        )
        wrapper.chmod(0o700)
        terminal = self.start(legacy=(10,), env={"PATH": f"{HERE / 'bin'}:{directory.name}:{os.environ['PATH']}"})
        self.select_first(terminal)
        (self.home / "fail-output").touch()
        terminal.write("\n")
        terminal.wait("The script could not create a temporary file.")
        terminal.finish(1)
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.calls("shield"))

    def test_residual_lock_reports_path_and_manual_removal_in_both_languages(self):
        for lang, wallet, selected, confirm, check in (
            ("en", "n + Enter = see other options: ", "0 selected, 0 QUIL",
             "n + Enter = do not shield now: ", "Verify that no other seller script or qclient is running"),
            ("zh", "n + 回车 = 看别的选项：", "已选 0 笔",
             "n + 回车 = 这次不 shield：", "确认没有其他卖币脚本或 qclient 在运行"),
        ):
            with self.subTest(lang=lang):
                terminal = self.start(legacy=(10,), lang=lang)
                terminal.answer(wallet, "")
                terminal.wait(selected)
                terminal.write(" \n")
                lock = self.journal.with_suffix(".tsv.lock")
                lock.mkdir(parents=True, exist_ok=True)
                terminal.answer(confirm, "")
                output = terminal.finish(1)
                self.assertEqual(output.count(str(lock)), 2, output)
                self.assertIn(check, output)
                self.assertIn("ps -axww -o pid,ppid,command", output)
                self.assertIn("rmdir -- " + shlex.quote(str(lock)), output)
                self.assertTrue(lock.is_dir())
                self.assertFalse(self.calls("shield"))


class BalanceHintHomeTests(unittest.TestCase):
    def check_paths(self, symlink_home):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            physical_home = base / "physical home"
            physical_home.mkdir()
            home = physical_home
            if symlink_home:
                home = base / "home alias"
                home.symlink_to(physical_home, target_is_directory=True)
            probe = (
                'eval "$(sed -n \'/^check_command() {/,/^}/p\' "$1")"; '
                'eval "$(sed -n \'/^  LOG_HOME_P=\$(cd /{p;n;p;}\' "$1")"; '
                'WALLET=$2; check_command'
            )
            for outside in (False, True):
                with self.subTest(outside=outside):
                    wallet = (base if outside else physical_home) / "wallet"
                    result = subprocess.check_output(
                        ["/bin/bash", "-c", probe, "probe", str(SCRIPT), str(wallet)],
                        env={**os.environ, "HOME": str(home)}, text=True,
                    )
                    self.assertEqual(shlex.split(result)[:1], ["sudo" if outside else "qclient"])
                    position = 1 if outside else 0
                    self.assertEqual(shlex.split(result)[position:position + 2],
                                     ["qclient", "--signature-check=false"])
                    self.assertIn(str(wallet), shlex.split(result))

    def test_physical_home_balance_hint(self):
        self.check_paths(False)

    def test_symlink_home_balance_hint(self):
        self.check_paths(True)
