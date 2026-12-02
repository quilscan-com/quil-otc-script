import re
import tempfile
import unicodedata
import unittest

import test_scan_retry
import test_seller
import test_transfer


class ScanProgressTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm
    ready = test_transfer.TransferTests.ready
    send = test_transfer.TransferTests.send
    send_transfer = test_scan_retry.ScanRetryTests.send_transfer

    def finish_balance(self, terminal, lang="en", *, stderr_terminal=True):
        if stderr_terminal:
            terminal.wait("退出脚本）：\r\n" if lang == "zh" else "(q + Enter = quit the script):\r\n")
            terminal.answer("> ", "q")
        else:
            terminal.wait("第 5 步（共 6 步）" if lang == "zh" else "counts toward that order.")
            terminal.write("q\n")
        return terminal.finish()

    def log_text(self):
        return next((self.home / "quil-otc-backup/logs").glob("run-*.log")).read_text()

    def assert_balance_progress_in_terminal(self, lang):
        terminal = self.start(coins=(200,), lang=lang, env={"FAKE_DELAY": "balance=1.5"},
                              chain={"scan_progress": {"balance": [[(2.1, 64, 7040, "coins")]]}})
        if lang == "zh":
            terminal.answer("n + 回车 = 看别的选项：", "")
            waiting = "qclient 还在运行，已等 "
            progress = "qclient 正在扫描全网 coins（币记录）：已读 7,040 条（64 页）· 已等 "
        else:
            self.choose(terminal)
            waiting = "qclient is still working · "
            progress = "qclient is scanning the network: 7,040 coins read (64 pages) · "
        terminal.wait(waiting)
        terminal.wait(progress)
        output = self.finish_balance(terminal, lang)
        self.assertNotIn("\ufffd", output)
        self.assertEqual(self.log_text().count("confidential scan: 64 pages, 7040 coins"), 1)
        return output

    def test_scan_tty_replaces_elapsed_only_with_progress_in_both_languages(self):
        for lang in ("en", "zh"):
            with self.subTest(lang=lang):
                self.assert_balance_progress_in_terminal(lang)

    def test_scan_non_tty_prints_only_changed_counts_as_plain_lines(self):
        for lang, waiting, prefix, rows in (
            ("en", "n + Enter = see other options: ", "qclient is scanning the network:",
             (r"7,040 records read \(1,024 pages\) · \d+s elapsed", r"8,000 records read \(1,088 pages\) · \d+s elapsed")),
            ("zh", "n + 回车 = 看别的选项：", "qclient 正在扫描全网 escrows（托管记录）：",
             (r"已读 7,040 条（1,024 页）· 已等 \d+ 秒", r"已读 8,000 条（1,088 页）· 已等 \d+ 秒")),
        ):
            with self.subTest(lang=lang), tempfile.TemporaryFile() as stderr:
                progress = [(0, 1024, 7040, "escrows"), (0, 1024, 7040, "escrows"), (0, 1088, 8000, "escrows")]
                terminal = self.start(coins=(200,), lang=lang, chain={"scan_progress": {"balance": [progress]}},
                                      stderr=stderr.fileno())
                terminal.answer(waiting, "")
                self.finish_balance(terminal, lang, stderr_terminal=False)
                stderr.seek(0)
                lines = [line for line in stderr.read().decode().splitlines() if line.startswith(prefix)]
                self.assertEqual(len(lines), 2)
                for line, row in zip(lines, rows):
                    self.assertRegex(line[len(prefix):].lstrip(), "^" + row + "$")
                self.assertEqual(self.log_text().count("confidential scan:"), 2)

    def test_chinese_transfer_preparation_displays_the_record_type(self):
        terminal = self.start(coins=(200,), lang="zh", env={
            "FAKE_TRANSFER_MODE": "confirmed", "FAKE_TRANSFER_DELAY": "prepare=2.2",
        }, chain={"scan_progress": {"transfer": [[(0, 128, 8192, "coins")]]}})
        self.send_transfer(terminal, "zh")
        terminal.wait("准备转账：扫描钱包、在本机生成证明 · 已读 8,192 条 coins（128 页）")
        terminal.finish()

    def test_balance_retry_clears_progress_and_shows_attempt_number(self):
        terminal = self.start(coins=(200,), env={"FAKE_DELAY": "balance=2.0"}, chain={
            "scan_failure_action": "balance", "scan_failures": ["pin"],
            "scan_progress": {"balance": [[(0, 128, 8250, "coins")], [(2.1, 64, 4096, "coins")]]},
        })
        self.choose(terminal)
        terminal.wait("8,250 coins read (128 pages)")
        terminal.wait("Attempt 2 · qclient is still working")
        terminal.wait("Attempt 2 · qclient is scanning the network: 4,096 coins read (64 pages)")
        output = self.finish_balance(terminal)
        self.assertNotIn("8,250", output[output.index("Attempt 2 ·"):])

    def test_narrow_scan_progress_stays_on_one_line(self):
        for lang in ("en", "zh"):
            with self.subTest(lang=lang):
                terminal = self.start(coins=(200,), lang=lang, size=(20, 50), env={"FAKE_DELAY": "balance=1.3"}, chain={
                    "scan_progress": {"balance": [[(0, 64, 7040, "coins"), (1.4, 128, 8192, "coins")]]},
                })
                terminal.answer("n + 回车 = 看别的选项：" if lang == "zh" else "n + Enter = see other options: ", "")
                output = self.finish_balance(terminal, lang)
                for count in ("7,040", "8,192"):
                    frame = next(frame for frame in re.split(r"\r|\x1b\[K", output) if count in frame)
                    columns = sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in frame)
                    self.assertLess(columns, 50, frame)

    def test_transfer_progress_updates_only_during_preparation(self):
        with tempfile.TemporaryFile() as stderr:
            terminal = self.ready(stderr=stderr.fileno(), chain={
                "scan_progress": {
                    "transfer": [[(0, 128, 8250, "coins")]],
                    "transfer:witnesses": [[(0, 64, 4001, "coins")]],
                    "transfer:rebuilding": [[(0, 64, 4002, "coins")]],
                    "transfer:submitted": [[(0, 64, 4003, "coins")]],
                },
            })
            self.send(terminal)
            output = terminal.finish()
            stderr.seek(0)
            errors = stderr.read().decode()
        self.assertEqual(output.count("Transfer confirmed on-chain"), 1)
        self.assertIn("Preparing transfer: scanning the wallet and building the proof locally · 8,250 coins read (128 pages)", errors)
        after_preparing = errors[errors.index("Waiting for the node to prepare spend data"):]
        self.assertNotIn("coins read", after_preparing)
        self.assertEqual(self.log_text().count("confidential scan:"), 1)
