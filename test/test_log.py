import os
from pathlib import Path
import re
import signal
import unittest

import test_seller
from test_seller import ADDRESS, KEY, SCRIPT

CONFIG = "some-wallet-config-content"
EMAIL = re.search(r'^CONTACT_EMAIL="([^"]+)"', SCRIPT.read_text(), re.M).group(1)


class LogTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose
    calls = test_seller.SellerTests.calls
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm
    continue_to_order = test_seller.SellerTests.continue_to_order

    def log(self):
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)
        return log

    def assert_tail(self, output, log):
        hint = f"Stuck or have questions? Email the log file ~/quil-otc-backup/logs/{log.name} and the text in this window to {EMAIL}."
        self.assertIn(hint, output[output.rindex("\n", 0, len(output) - 2):])
        self.assertGreaterEqual(output.count(hint), 2)

    def assert_clean(self, text, log=True):
        for forbidden in (KEY, KEY[:114], KEY[114:], "peerPrivKey:", "q-onion-key: initialized",
                          CONFIG, ADDRESS, ADDRESS[12:-12]):
            self.assertNotIn(forbidden, text)
        if log:
            self.assertNotIn("peerPrivKey", text)
            self.assertNotIn(str(self.home), text)
            self.assertNotIn(str(self.home.resolve()), text)

    def test_normal_end_logs_steps_menu_and_qclient_without_secrets(self):
        terminal = self.start(coins=(200,))
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "75.5")
        self.confirm(terminal)
        terminal.wait("Transfer confirmed on-chain: ")
        output = terminal.finish()
        log = self.log()
        text = log.read_text()
        self.assert_tail(output, log)
        self.assert_clean(text)
        for value in ("quil-OTC seller script 0.1.23", "system: ", "qclient: 2.1.0.25.122",
                      "step 1/6 start: Check qclient", "step 6 end (",
                      "menu: How much do you want to sell? -> option 2",
                      "qclient scan balance: exit 0,", "qclient chain transfer: exit 0,",
                      "  | Confidential transfer submitted; the node's GLOBAL head was frame 1134940.",
                      "qclient transfer-check inclusion: exit 0,", "  | The operation committed in GLOBAL frame 1134950.",
                      f"  |   operation:   0x{'d' * 64}", f"deposit address confirmed: {ADDRESS[:12]}…{ADDRESS[-12:]}",
                      "amount: typed 75.5 QUIL", "exit 0 after"):
            self.assertIn(value, text)

    def test_fail_prints_log_path_and_hides_key_error_lines(self):
        terminal = self.start(failure="balance")
        self.choose(terminal)
        terminal.wait("What happened: Checking the balance failed.")
        output = terminal.finish(1)
        log = self.log()
        text = log.read_text()
        self.assert_tail(output, log)
        self.assert_clean(text)
        self.assert_clean(output, log=False)
        for value in ("qclient scan balance: exit 1,",
                      "  | Error: balance incomplete: confidential coins unavailable: node is unavailable",
                      "  | Error: raw value [redacted]", "  | Error line hidden (it looked like key material)",
                      "FAIL during balance: Checking the balance failed.", "exit 1 after"):
            self.assertIn(value, text)
        self.assertIn("Error line hidden (it looked like key material)", output)

    def test_chinese_balance_retry_logs_english_and_hides_secrets(self):
        terminal = self.start(lang="zh", restored=True, failure="balance", chain={
            "scan_failure_action": "balance", "scan_failures": ["pin"],
            "scan_progress": {"balance": [[(0, 128, 8250, "coins")], [(0, 64, 4096, "coins")]]},
        })
        terminal.wait("退出脚本\r\n")
        terminal.write("\x1b[B\n")
        output = terminal.finish(1)
        self.assertIn("otc-restore-2（之前用 Private Key 恢复的）", output)
        self.assertIn("发生了什么：查余额失败。", output)
        self.assertIn("已隐去一行 Error（它可能含有钥匙内容）", output)
        self.assert_clean(output, log=False)
        text = self.log().read_text()
        self.assert_clean(text)
        self.assertNotRegex(text, r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]")
        for value in (
            "menu: Which wallet do you want to sell from? -> option 2",
            "wallet: otc-restore-2 at ~/.quilibrium/configs/otc-restore-2, restored=1",
            "qclient scan balance: Attempt 2 · confidential scan: 64 pages, 4096 coins",
            "FAIL during balance: Checking the balance failed.",
            f"next: Run the script again. If it still fails, send the diagnostics above to {EMAIL}.",
            "  | Error: raw value [redacted]",
            "  | Error line hidden (it looked like key material)",
        ):
            self.assertIn(value, text)

    def test_chinese_shield_tail_is_localized_on_screen_and_english_in_log(self):
        terminal = self.start(lang="zh", legacy=(10,), chain={"shield_plan": ["exit"], "stale": True},
                              env={"OTC_INCLUSION_WAIT_SECONDS": "2", "OTC_INCLUSION_POLL_SECONDS": "1"})
        terminal.answer("n + 回车 = 看别的选项：", "")
        terminal.wait("已选 0 笔")
        terminal.write(" \n")
        terminal.answer("n + 回车 = 这次不 shield：", "")
        output = terminal.finish()
        self.assertIn("已隐去一行（它可能含有钥匙内容）", output)
        self.assert_clean(output, log=False)
        text = self.log().read_text()
        self.assertIn("  ~ Line hidden (it looked like key material)", text)
        self.assertNotRegex(text, r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]")
        self.assert_clean(text)

    def test_ctrl_c_prints_log_path(self):
        terminal = self.start(coins=(200,), env={"FAKE_DELAY": "balance=30"})
        self.choose(terminal)
        terminal.wait("qclient is still working · 1s elapsed")
        os.killpg(terminal.process.pid, signal.SIGINT)
        terminal.wait("Stopped. You can run the script again.")
        output = terminal.finish(130)
        log = self.log()
        text = log.read_text()
        self.assert_tail(output, log)
        self.assertIn("qclient scan balance: interrupted after", text)
        self.assertIn("exit 130 after", text)

    def test_ctrl_c_at_a_prompt_prints_log_path(self):
        terminal = self.start(coins=(200,))
        self.choose(terminal)
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.wait("> ")
        os.killpg(terminal.process.pid, signal.SIGINT)
        terminal.wait("Stopped. You can run the script again.")
        output = terminal.finish(130)
        log = self.log()
        self.assert_tail(output, log)
        self.assertIn("interrupted (Ctrl-C or window closed) during address", log.read_text())

    def test_shield_errors_reach_screen_and_log(self):
        lines = {
            "shield-rejected": ("Error: the shield was rejected by the global commit in GLOBAL frame 5: "
                                "input coin already spent; it spent and created nothing", "网络拒绝了这笔 shield"),
            "shield-pending": ("Error: the shield is not committed after 3600 s (GLOBAL head 9): no decision yet. "
                               f"Check again with: qclient token inclusion 0x{'d' * 64} --public-rpc "
                               "--config ~/.quilibrium/configs/my-wallet --wait 600", "这笔 shield 还没有结果"),
        }
        for failure, (line, screen) in lines.items():
            with self.subTest(failure=failure):
                terminal = self.start(legacy=(45,), failure=failure, lang="zh")
                terminal.answer("n + 回车 = 看别的选项：", "")
                terminal.wait("已选 0 笔")
                terminal.write(" \n")
                terminal.answer("n + 回车 = 这次不 shield：", "")
                terminal.wait(screen)
                if failure == "shield-rejected":
                    terminal.wait("已选 0 笔")
                    terminal.write("\n")
                output = terminal.finish(0)
                log = self.log()
                text = log.read_text()
                self.assertIn("  | " + line, text)
                self.assertIn("  | Waiting up to 3600 s for the global commit to decide it...", text)
                self.assertIn("  | Confidential shield submitted; the node's GLOBAL head was frame 4.", text)
                self.assertIn("qclient chain shield: exit 1,", text)
                self.assertNotIn("application:", text)
                self.assert_clean(text)
                self.assert_clean(output, log=False)
                self.assertEqual(self.calls("inclusion"), [])


if __name__ == "__main__":
    unittest.main()
