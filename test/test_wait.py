import os
import signal
import tempfile
import time
import unittest

import test_seller


SCAN_WAIT = "qclient scans the whole network and usually takes about 10 minutes. A slow scan can take close to an hour. Keep this window open."


class WaitTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose
    pick = test_seller.SellerTests.pick
    order = test_seller.SellerTests.order
    amount = test_seller.SellerTests.amount
    confirm = test_seller.SellerTests.confirm

    def start_wait(self, delay, env=None, coins=(200,), **kwargs):
        return self.start(coins=coins, env={"FAKE_DELAY": delay, "TMPDIR": ".", **(env or {})}, **kwargs)

    def interrupt(self, terminal):
        os.killpg(terminal.process.pid, signal.SIGINT)

    def qclient_gone(self):
        pid = int((self.home / "qclient.pid").read_text())
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False

    def leftover_files(self):
        return list(self.home.glob("quil-otc-output.*"))

    def test_tty_shows_growing_elapsed_line_then_clears_it(self):
        terminal = self.start_wait("balance=3")
        self.choose(terminal)
        terminal.wait(SCAN_WAIT)
        terminal.wait("\r\x1b[K  qclient is still working · 1s elapsed")
        terminal.wait("\r\x1b[K  qclient is still working · 2s elapsed")
        terminal.wait("\r\x1b[K✓ Balance: 200 QUIL shielded")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        output = terminal.finish()
        self.assertNotIn("still working", output[output.index("✓ Balance"):])
        self.assertFalse(self.leftover_files())

    def test_preparing_wallet_keys_shows_scan_wait_estimate(self):
        terminal = self.start(restored=True)
        (self.home / ".quilibrium/configs/otc-restore-2/keys.yml").write_text("otc-placeholder: initialized\n")
        self.pick(terminal, 1)
        terminal.wait("qclient is preparing the keys for this wallet.")
        terminal.wait(SCAN_WAIT)
        terminal.answer("Enter only = quit the script (you can run it again later): ", "")
        terminal.finish()

    def test_non_tty_stderr_gets_no_carriage_return(self):
        handle = tempfile.TemporaryFile()
        self.addCleanup(handle.close)
        terminal = self.start_wait("balance=2", env={"OTC_SCAN_NOTICE_SECONDS": "1"}, stderr=handle.fileno())
        self.choose(terminal)
        terminal.wait("counts toward that order.")
        time.sleep(0.3)
        terminal.write("q\n")
        terminal.finish()
        handle.seek(0)
        errors = handle.read().decode().split("Paste the deposit address")[0]
        self.assertIn("Caution: This is taking longer than usual.", errors)
        self.assertNotIn("\r", errors)
        self.assertNotIn("elapsed", errors)

    def test_ctrl_c_during_scan_kills_qclient_and_removes_temp_file(self):
        terminal = self.start_wait("balance=30")
        self.choose(terminal)
        terminal.wait("qclient is still working · 1s elapsed")
        self.assertTrue(self.leftover_files())
        self.interrupt(terminal)
        terminal.wait("Stopped. You can run the script again.")
        terminal.finish(130)
        self.assertTrue(self.qclient_gone())
        self.assertFalse(self.leftover_files())

    def test_scan_notice_suggests_safe_ctrl_c(self):
        terminal = self.start_wait("balance=3", env={"OTC_SCAN_NOTICE_SECONDS": "1"})
        self.choose(terminal)
        terminal.wait("\r\x1b[KCaution: This is taking longer than usual. qclient is still scanning the network, "
                      "and a slow network can delay the scan further. The scan only reads data and does not move your coins. "
                      "To stop, press Ctrl-C and run the script again later.")
        terminal.wait("qclient is still working · 2s elapsed")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        terminal.finish()

    def test_failed_scan_keeps_original_failure_text_and_status(self):
        terminal = self.start_wait("balance=1", failure="balance")
        self.choose(terminal)
        terminal.wait("What happened: Checking the balance failed.")
        output = terminal.finish(1)
        self.assertIn("Error: balance incomplete: confidential coins unavailable", output)
        self.assertFalse(self.leftover_files())

    def test_chain_notice_and_ctrl_c_keep_may_be_submitted_failure(self):
        terminal = self.start_wait("transfer=30", env={"OTC_CHAIN_NOTICE_SECONDS": "1"})
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "50")
        self.confirm(terminal)
        terminal.wait("Warning: This is taking longer than usual. Keep waiting. Do not close this window or press Ctrl-C.")
        terminal.wait("Preparing transfer: scanning the wallet and building the proof locally · 2s elapsed")
        self.interrupt(terminal)
        terminal.wait("The transfer result is unclear. It may already have been submitted.")
        output = terminal.finish(1)
        self.assertTrue(self.qclient_gone())
        self.assertFalse(self.leftover_files())
        self.assertNotIn("Stopped. You can run the script again.", output)


if __name__ == "__main__":
    unittest.main()
