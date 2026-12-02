import unittest

import test_seller
import test_transfer
from test_seller import ADDRESS, SITE, UNITS
from test_transfer import OPERATION, UNCLEAR


RETRY_PROMPT = "Type y and press Enter for 3 more attempts, or press Enter to quit: "


class ScanRetryTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm
    journal = test_transfer.TransferTests.journal
    restart = test_transfer.TransferTests.restart

    def start_scan_failure(self, action, failures, **kwargs):
        return self.start(coins=(200,), chain={
            "scan_failure_action": action, "scan_failures": failures,
        }, **kwargs)

    def send_transfer(self, terminal, lang):
        if lang == "zh":
            terminal.answer("n + 回车 = 看别的选项：", "")
            terminal.wait("退出脚本）：\r\n")
            terminal.answer("> ", ADDRESS)
            terminal.answer("只按回车 = 重新粘贴：", "y")
            terminal.wait("退出脚本\r\n")
            terminal.write("\x1b[B\n")
            terminal.answer("数量 + 回车 = 用这个数量；只按回车 = 回到「要卖多少？」：", "100")
            terminal.answer("y + 回车 = 开始转账；只按回车 = 不转，重新选数量：", "y")
        else:
            self.choose(terminal)
            self.order(terminal)
            self.amount(terminal, "100")
            self.confirm(terminal)

    def assert_transfer_recovers(self, failure, lang="en", *, finish_sale=False):
        terminal = self.start_scan_failure("transfer", [failure], lang=lang)
        self.journal.parent.mkdir(exist_ok=True)
        row = [str(self.wallet), ADDRESS, str(25 * UNITS), OPERATION, "confirmed", "2026-11-29T00:00:00Z", "-", SITE, "-"]
        previous = "\t".join(row) + "\n"
        self.journal.write_text(previous)
        qty = "要卖多少？" if lang == "zh" else "How much do you want to sell?"
        self.send_transfer(terminal, lang)
        terminal.wait("这笔转账没有发出，币没动" if lang == "zh" else "This transfer was not sent. Your coins did not move.")
        terminal.wait(qty)
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertEqual(self.journal.read_text(), previous)
        if finish_sale:
            terminal.wait("退出脚本\r\n" if lang == "zh" else "Quit the script\r\n")
            terminal.write("\x1b[B\n")
            if lang == "zh":
                terminal.answer("数量 + 回车 = 用这个数量；只按回车 = 回到「要卖多少？」：", "100")
                terminal.answer("y + 回车 = 开始转账；只按回车 = 不转，重新选数量：", "y")
            else:
                terminal.answer('Enter only = go back to "How much do you want to sell?": ', "100")
                self.confirm(terminal)
        else:
            terminal.wait("退出脚本\r\n" if lang == "zh" else "Quit the script\r\n")
            terminal.write("\x1b[B\x1b[B\n")
        output = terminal.finish()
        if finish_sale:
            done = "转账完成：100 QUIL" if lang == "zh" else "Transfer confirmed on-chain: 100 QUIL"
            self.assertEqual(output.count(done), 1)
            self.assertEqual(len(self.calls("transfer")), 2)
            self.assertEqual([call[2] for call in self.calls("inclusion")], [OPERATION])
        else:
            self.assertEqual(self.journal.read_text(), previous)
            self.assertFalse(self.calls("inclusion"))
        return output

    def test_transfer_bare_lost_pin_returns_to_amount(self):
        for lang in ("en", "zh"):
            with self.subTest(lang=lang):
                self.assert_transfer_recovers("pin", lang, finish_sale=True)

    def test_transfer_page_lost_pin_returns_to_amount(self):
        self.assert_transfer_recovers("pin-page")

    def test_transfer_early_expiry_returns_to_amount(self):
        self.assert_transfer_recovers("early")
        terminal = self.restart()
        self.choose(terminal)
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        terminal.finish()
        self.assertEqual(len(self.calls("transfer")), 1)

    def test_transfer_never_retries_with_any_submission_marker(self):
        for marker in ("submitted", "label", "waiting", "operation"):
            with self.subTest(marker=marker):
                terminal = self.start_scan_failure("transfer", [f"pin-{marker}"])
                self.send_transfer(terminal, "en")
                output = terminal.finish(1)
                self.assertIn('Error: status: Unavailable, message: "no node serving application', output)
                self.assertIn(UNCLEAR, output)
                self.assertNotIn("Restarting the scan and retrying the transfer", output)
                self.assertEqual(len(self.calls("transfer")), 1)
                self.assertFalse(self.calls("inclusion"))
                expected = [OPERATION, "submitted"] if marker == "operation" else ["-", "pending"]
                self.assertEqual(self.journal.read_text().split("\t")[3:5], expected)

    def assert_balance_retries(self, failures, *, confirmed_attempts=(), **kwargs):
        terminal = self.start_scan_failure("balance", failures, **kwargs)
        self.choose(terminal)
        for attempt, limit in confirmed_attempts:
            terminal.wait(RETRY_PROMPT)
            self.assertEqual(len(self.calls("balance")), attempt - 1)
            terminal.write("y\n")
            terminal.wait(f"Restarting the scan (attempt {attempt} of {limit}).")
        terminal.wait("Balance: 200 QUIL shielded")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        output = terminal.finish()
        self.assertIn("The network node interrupted the scan. Restarting the scan (attempt 2 of 3).", output)
        self.assertEqual(len(self.calls("balance")), len(failures) + 1)

    def test_balance_retries_one_lost_pin(self):
        self.assert_balance_retries(["pin"])

    def test_balance_retries_final_lost_pin_without_index_wait(self):
        self.assert_balance_retries(["index-then-pin"], env={"OTC_INDEX_WAIT_SECONDS": "1"})
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        self.assertNotIn("node still indexing: retry", log.read_text())

    def test_balance_ignores_index_log_when_final_error_is_workers_busy(self):
        terminal = self.start_scan_failure("balance", ["index-then-other"], env={"OTC_INDEX_WAIT_SECONDS": "1"})
        self.choose(terminal)
        output = terminal.finish(1)
        self.assertIn("coin scan workers busy; retry later", output)
        self.assertNotIn("The script checks again", output)
        self.assertEqual(len(self.calls("balance")), 1)

    def test_balance_retries_combined_error_and_accepts_reward_only_failure(self):
        self.assert_balance_retries(["pin-combined"], reward_error=True)

    def test_balance_retries_after_each_confirmation(self):
        for initial_failures, confirmed_attempts in ((3, ((4, 6),)), (6, ((4, 6), (7, 9)))):
            with self.subTest(initial_failures=initial_failures):
                self.assert_balance_retries(["pin"] * initial_failures, confirmed_attempts=confirmed_attempts)

    def test_balance_stops_after_three_lost_pins(self):
        terminal = self.start_scan_failure("balance", ["pin"] * 3)
        self.choose(terminal)
        terminal.answer(RETRY_PROMPT, "")
        output = terminal.finish()
        self.assertIn("The network node interrupted the scan again. Your coins did not move. Try another round?", output)
        self.assertIn("Restarting the scan (attempt 3 of 3).", output)
        self.assertEqual(output.count("Restarting the scan"), 2)
        self.assertEqual(len(self.calls("balance")), 3)
