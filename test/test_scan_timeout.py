import unittest

import test_seller


class ScanTimeoutTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm

    def start_failed_scan(self, action, mode="alone", **kwargs):
        return self.start(
            coins=(25, 25, 25, 25, 25),
            chain={"scan_failure_action": action, "scan_failure_mode": mode},
            **kwargs,
        )

    def assert_scan_timeout(self, terminal, action):
        output = terminal.finish(1)
        self.assertIn(f"Step: {action}", output)
        self.assertIn("coin scan snapshot unavailable or expired", output)
        self.assertIn("Your coins are safe. This scan took longer than usual and did not finish within the node's 60-minute limit.", output)
        self.assertIn("Wait a little while, then run the script again. If it still fails, email the full diagnostics above to support@quilscan.com.", output)
        self.assertNotIn("Avoid repeated retries", output)
        self.assertNotIn("Run the script again. If it still fails", output)
        self.assertEqual(len(self.calls(action)), 1)

    def test_balance_snapshot_timeout(self):
        terminal = self.start_failed_scan("balance")
        self.choose(terminal)
        self.assert_scan_timeout(terminal, "balance")

    def test_balance_snapshot_timeout_suggests_retry_in_chinese(self):
        terminal = self.start_failed_scan("balance", lang="zh")
        terminal.answer("n + 回车 = 看别的选项：", "")
        output = terminal.finish(1)
        self.assertIn("你的币没有丢。这次扫描比平时慢，没在节点限定的 60 分钟内扫完。", output)
        self.assertIn("过一会儿再运行一次脚本。如果还失败，把上面的诊断信息整段发到 support@quilscan.com。", output)
        self.assertNotIn("不要反复重跑", output)
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        self.assertIn("next: Wait a little while, then run the script again.", log.read_text())

    def test_balance_snapshot_timeout_with_inline_reward_error(self):
        terminal = self.start_failed_scan("balance", "combined")
        self.choose(terminal)
        self.assert_scan_timeout(terminal, "balance")
        self.assertIn(b'q-prover-key', terminal.transcript)

    def test_balance_snapshot_timeout_with_separate_reward_error(self):
        terminal = self.start_failed_scan("balance", "separate")
        self.choose(terminal)
        self.assert_scan_timeout(terminal, "balance")
        self.assertIn(b'q-prover-key', terminal.transcript)

    def test_legacy_snapshot_timeout(self):
        terminal = self.start_failed_scan("legacy")
        self.choose(terminal)
        self.assert_scan_timeout(terminal, "legacy")

    def test_coins_snapshot_timeout(self):
        terminal = self.start_failed_scan("coins")
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "110")
        self.confirm(terminal)
        self.assert_scan_timeout(terminal, "coins")

    def test_early_snapshot_error_offers_more_retries_after_three_attempts(self):
        terminal = self.start_failed_scan("balance", "early")
        self.choose(terminal)
        terminal.answer("Type y and press Enter for 3 more attempts, or press Enter to quit: ", "")
        terminal.finish()
        self.assertEqual(len(self.calls("balance")), 3)

    def test_reward_error_alone_keeps_valid_balance(self):
        terminal = self.start(coins=(200,), reward_error=True)
        self.choose(terminal)
        terminal.wait("✓ Balance: 200 QUIL shielded")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        terminal.finish()
        self.assertEqual(len(self.calls("balance")), 1)
