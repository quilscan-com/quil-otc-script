from contextlib import suppress
import signal
import unittest

import test_inclusion
import test_seller
from test_seller import UNITS, coin


class ShieldInterruptTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose
    state = test_inclusion.InclusionTests.state
    shield_all = test_inclusion.InclusionTests.shield_all

    def interrupt_after_result(self, *, lang, mode, result, action, line):
        terminal = self.start(legacy=(10, 20), lang=lang,
                              chain={"shield_plan": [mode, "ok"], "inclusion": [result]},
                              env={**test_inclusion.FAST, "TMPDIR": ".", "FAKE_HOLD_RESULT": action})
        if lang == "en":
            self.choose(terminal)
            self.shield_all(terminal, 2, 30)
        else:
            terminal.answer("n + 回车 = 看别的选项：", "")
            terminal.wait("已选 0 笔，共 0 QUIL")
            terminal.write(" ")
            terminal.wait("已选 2 笔，共 30 QUIL")
            terminal.write("\n")
            terminal.answer("n + 回车 = 这次不 shield：", "")

        while terminal.remaining():
            with suppress(FileNotFoundError):
                if any(line in file.read_bytes() for file in self.home.glob("quil-otc-output.*")):
                    break
            terminal.read(0.02)
        else:
            self.fail(f"fake qclient did not write {line!r}")
        terminal.process.send_signal(signal.SIGINT)
        while terminal.remaining() and terminal.process.poll() is None:
            if len(self.calls("shield")) > 1:
                break
            terminal.read(0.02)
        self.assertEqual([call[2] for call in self.calls("shield")], [coin(101)])
        output = terminal.finish(130)

        if result == "rejected":
            self.assertEqual(self.state(), [])
            log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
            self.assertIn(f"state: {coin(101)} drop (0x{'d' * 64})", log.read_text())
            self.assertIn("The network rejected this shield.", output)
        else:
            operation = "0x" + "d" * 64 if action == "shield" else self.calls("inclusion")[0][2]
            self.assertEqual(self.state(), [[coin(101), str(10 * UNITS), operation, "confirmed"]])
            self.assertIn("已 shield 1 笔（共 2 笔）。" if lang == "zh" else "Shielded 1 of 2 coin(s).", output)
        if lang == "zh":
            self.assertIn("脚本已停止。本批次还有 1 笔未发起。重新运行脚本可继续。", output)
        else:
            self.assertIn("Stopped. Coins left to shield in this batch: 1. Run the script again to continue.", output)
        return output

    def test_interrupt_after_first_shield_rejection(self):
        self.interrupt_after_result(lang="en", mode="rejected", result="rejected", action="shield",
                                    line=b"was rejected by the global commit")

    def test_interrupt_after_first_shield_confirmation(self):
        self.interrupt_after_result(lang="zh", mode="ok", result="confirmed", action="shield",
                                    line=b"committed in GLOBAL frame 1134945.")

    def test_interrupt_after_first_inclusion_confirmation(self):
        self.interrupt_after_result(lang="en", mode="exit", result="confirmed", action="inclusion",
                                    line=b"The operation committed in GLOBAL frame 1134950.")
