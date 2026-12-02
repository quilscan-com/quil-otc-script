import subprocess
import unittest

import test_seller
from test_seller import KEY, coin

FAST = {"OTC_INCLUSION_WAIT_SECONDS": "30", "OTC_INCLUSION_POLL_SECONDS": "1"}


class InclusionTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    calls = test_seller.SellerTests.calls
    choose = test_seller.SellerTests.choose
    pick = test_seller.SellerTests.pick

    def state(self):
        file = self.home / "quil-otc-backup/shield-state.tsv"
        return [line.split("\t")[1:5] for line in file.read_text().splitlines()] if file.exists() else []

    def shield_all(self, terminal, count, total):
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write(" ")
        terminal.wait(f"{count} selected, {total} QUIL")
        terminal.write("\n")
        terminal.answer("n + Enter = do not shield now: ", "")

    def test_exit_without_outcome_is_confirmed_by_inclusion_and_continues(self):
        terminal = self.start(legacy=(10, 20), env=FAST,
                              chain={"shield_plan": ["exit"], "inclusion": ["pending0", "confirmed"]})
        self.choose(terminal)
        self.shield_all(terminal, 2, 30)
        terminal.wait("qclient ended before it reported a result.")
        terminal.wait("Shielded 1 of 2 coin(s).")
        terminal.wait("Shielded 2 of 2 coin(s).")
        terminal.wait("Step 5 of 6: Enter the order deposit address")
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        output = terminal.finish()
        self.assertNotIn(KEY, output)
        self.assertEqual(len(self.calls("inclusion")), 2)
        self.assertEqual(self.calls("inclusion")[0][2], self.calls("inclusion")[1][2])
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        text = log.read_text()
        self.assertIn("qclient ended without a result line; last lines:", text)
        self.assertIn("  ~ thread 'main' panicked at src/stream.rs:88:5:", text)
        self.assertIn("  ~ Line hidden (it looked like key material)", text)
        self.assertNotIn(KEY, text)
        self.assertEqual([(row[0], row[3]) for row in self.state()],
                         [(coin(101), "confirmed"), (coin(102), "confirmed")])

    def test_rejected_returns_coin_to_picker(self):
        terminal = self.start(legacy=(10,), env=FAST,
                              chain={"shield_plan": ["exit"], "inclusion": ["rejected"], "stale": True})
        self.choose(terminal)
        self.shield_all(terminal, 1, 10)
        terminal.wait("The network rejected this shield. No coins were spent and no fee was charged.")
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write(" ")
        terminal.wait("1 selected, 10 QUIL")
        terminal.write(" \n")
        terminal.finish()
        self.assertEqual(self.state(), [])

    def test_wait_limit_saves_shield_and_exits(self):
        terminal = self.start(legacy=(10,), env={**FAST, "OTC_INCLUSION_WAIT_SECONDS": "2"},
                              chain={"shield_plan": ["exit"], "inclusion": ["pending0"], "stale": True})
        self.choose(terminal)
        self.shield_all(terminal, 1, 10)
        terminal.wait("After 2 seconds, the outcome of this shield is still unknown.")
        terminal.wait("Last lines from qclient:")
        terminal.wait("Run the script again in about 30 minutes.")
        output = terminal.finish()
        self.assertNotIn(KEY, output)
        self.assertIn("Line hidden (it looked like key material)", output)
        (address, units, op, status), = self.state()
        self.assertEqual((address, units, status), (coin(101), str(10 * test_seller.UNITS), "submitted"))
        self.assertEqual(op, self.calls("inclusion")[0][2])

    def test_qclient_without_inclusion_asks_to_upgrade(self):
        terminal = self.start(legacy=(10,), env=FAST, chain={"shield_plan": ["exit"], "stale": True})
        self.choose(terminal)
        self.shield_all(terminal, 1, 10)
        terminal.wait("cannot look up a result by operation ID")
        terminal.wait("Upgrade qclient to")
        terminal.finish()
        self.assertEqual(len(self.calls("inclusion")), 1)
        self.assertEqual(self.state()[0][3], "submitted")

    def test_rerun_locks_submitted_and_confirmed_and_keeps_stale_entry(self):
        rows = ((coin(101), 10, "1", "submitted"), (coin(102), 20, "2", "confirmed"), (coin(999), 5, "9", "confirmed"))
        terminal = self.start(legacy=(10, 20, 30), coins=(5,), shield_state=rows, chain={"inclusion": ["pending0"]})
        self.choose(terminal)
        terminal.wait("A shield from your last run (10 QUIL) has no result yet. Checking it first…")
        terminal.wait("No result yet.")
        terminal.wait("1 more coin(s) are shielded and confirmed on-chain.")
        terminal.wait("1 more coin(s) are locked while their shield results are being checked.")
        self.pick(terminal, 1)
        terminal.wait("[~]: shield result needs checking")
        terminal.wait("To go back, press Enter with nothing selected (or press Esc).")
        terminal.wait("0 selected, 0 QUIL")
        terminal.write(" ")
        terminal.wait("1 selected, 30 QUIL")
        terminal.write("\x1b[B")
        terminal.wait("> [~] Coin 1: 10 QUIL")
        terminal.write(" ")
        terminal.wait("1 selected, 30 QUIL")
        terminal.write("\x1b")
        self.pick(terminal, 2)
        output = terminal.finish()
        self.assertIn("[~] Coin 1: 10 QUIL", output)
        self.assertIn("[✓] Coin 2: 20 QUIL", output)
        self.assertEqual(self.calls("inclusion")[0][2], "0x" + "1" * 64)
        self.assertEqual([row[0] for row in self.state()], [coin(101), coin(102), coin(999)])

    def test_confirmed_but_not_in_balance_offers_two_choices(self):
        for downs, ends_at_order in ((0, True), (1, False)):
            with self.subTest(downs=downs):
                terminal = self.start(legacy=(10,), coins=(5,), env=FAST,
                                      chain={"shield_plan": ["exit"], "inclusion": ["confirmed"], "stale": True})
                self.choose(terminal)
                self.pick(terminal, 1)
                self.shield_all(terminal, 1, 10)
                terminal.wait("The balance can take up to about 1 hour to show newly shielded coins.")
                terminal.wait("The script remembers these shields\r\n")
                terminal.write("\x1b[B" * downs + "\n")
                if ends_at_order:
                    terminal.wait("Step 5 of 6")
                    terminal.wait("(q + Enter = quit the script):\r\n")
                    terminal.answer("> ", "q")
                terminal.finish()
                self.assertEqual(self.state()[0][3], "confirmed")


class LanguageTests(unittest.TestCase):
    start = test_seller.SellerTests.start

    PROMPT = (
        "Language: English\r\n"
        "Press Enter to continue in English, or type 2 and press Enter to switch to 中文.\r\n"
        "直接回车继续使用英文；输入 2 再回车切换为中文。\r\n"
    )
    WALLET_PROMPTS = {
        "en": "n + Enter = see other options: ",
        "zh": "n + 回车 = 看别的选项：",
    }

    def check_language(self, terminal, lang, *, prompted):
        terminal.answer(self.WALLET_PROMPTS[lang], "")
        output = terminal.finish()
        self.assertEqual(output.count(self.PROMPT), int(prompted), output)
        if prompted:
            self.assertTrue(output.startswith(self.PROMPT), output)
        log, = (self.home / "quil-otc-backup/logs").glob("run-*.log")
        selection = " (chosen at start)" if prompted else ""
        self.assertIn(f"language: {lang}{selection}, site: ", log.read_text())

    def choose_language(self, keys, lang):
        terminal = self.start(lang=None)
        terminal.wait(self.PROMPT)
        terminal.write(keys)
        self.check_language(terminal, lang, prompted=True)

    def test_enter_defaults_to_english(self):
        self.choose_language("\n", "en")

    def test_two_switches_to_chinese_with_optional_whitespace(self):
        for keys in ("2\n", "   2  \t\n"):
            with self.subTest(keys=keys):
                self.choose_language(keys, "zh")

    def test_other_input_defaults_to_english_without_reprompting(self):
        self.choose_language("fr\n", "en")

    def test_eof_defaults_to_english(self):
        self.choose_language("\x04", "en")

    def test_explicit_zh_skips_prompt(self):
        self.check_language(self.start(lang="zh"), "zh", prompted=False)

    def test_explicit_en_skips_prompt(self):
        self.check_language(self.start(lang="en"), "en", prompted=False)

    def test_help_explains_prompt_and_override(self):
        result = subprocess.run(
            ["/bin/bash", str(test_seller.SCRIPT), "--help"],
            capture_output=True, text=True, encoding="utf-8", timeout=5, check=True,
        )
        self.assertIn("--lang zh|en     Set the language and skip the prompt.", result.stdout)
        self.assertIn(
            "Without --lang, press Enter for English or type 2 to switch to Chinese.",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
