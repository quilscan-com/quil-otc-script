import os
from pathlib import Path
import re
import tempfile
import unittest

import test_seller
from test_seller import ADDRESS, SCRIPT, SITE, Terminal, UNITS


class ShellUtf8Tests(unittest.TestCase):
    start = test_seller.SellerTests.start

    def test_named_shell_expansions_before_non_ascii_are_braced(self):
        pattern = re.compile(rb"\$[A-Za-z_][A-Za-z0-9_]*[^ -~]")
        matches = [(number, line) for number, line in enumerate(SCRIPT.read_bytes().split(b"\n"), 1)
                   if pattern.search(line)]
        self.assertEqual(matches, [])

    def test_pending_transfer_shows_full_chinese_timestamp_in_utf8(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "chain.json").write_text("{}")
            backup = home / "quil-otc-backup"
            backup.mkdir()
            stamp = "2026-12-01T07:24:00Z"
            row = (str(home / "wallet"), ADDRESS, str(50 * UNITS), "-", "pending",
                   stamp, str(os.getpid()), SITE, "-")
            (backup / "transfer-state.tsv").write_text("\t".join(row) + "\n")
            terminal = Terminal(home, "zh", {"LC_ALL": "en_US.UTF-8"})
            try:
                terminal.finish()
                output = terminal.transcript.decode("utf-8")
                self.assertIn("上次转账结果未明，没有操作编号。", output)
                self.assertIn(f"记录时间 {stamp}（UTC）。", output)
                self.assertNotIn("\ufffd", output)
            finally:
                terminal.close()

    def test_chinese_working_progress_keeps_message_before_elapsed_time(self):
        terminal = self.start(legacy=(10,), lang="zh", env={"FAKE_SHIELD_DELAY": "unknown=3"})
        terminal.answer("n + 回车 = 看别的选项：", "")
        terminal.wait("已选 0 笔，共 0 QUIL")
        terminal.write(" ")
        terminal.wait("已选 1 笔，共 10 QUIL")
        terminal.write("\n")
        terminal.answer("n + 回车 = 这次不 shield：", "")
        terminal.finish(1)
        output = terminal.transcript.decode("utf-8")
        self.assertRegex(output, r"qclient 还在运行，已等 [0-9]+ 秒")
        self.assertNotIn("\ufffd", output)
