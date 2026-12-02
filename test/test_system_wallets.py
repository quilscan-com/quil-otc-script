import json
import os
from pathlib import Path
import platform
import shlex
import subprocess
import tempfile
import unittest

import test_seller
from test_seller import SCRIPT, SYSTEM_WALLET_FOLDERS, Terminal, fixture_system_wallet


class QclientFlagsTests(unittest.TestCase):
    start = test_seller.SellerTests.start
    choose = test_seller.SellerTests.choose

    def test_every_qclient_call_passes_signature_check_and_sets_custom_rpc(self):
        terminal = self.start(coins=(1,))
        self.choose(terminal)
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        terminal.finish()
        calls = [json.loads(line) for line in (self.home / "calls.jsonl").read_text().splitlines()]
        self.assertEqual([call[1] for call in calls], ["--version", "config", "token", "token"])
        self.assertEqual(calls[1][1:], ["config", "set-custom-rpc", "public.quilscan.com:443"])
        self.assertTrue(all(call[0] == "--signature-check=false" for call in calls))
        self.assertTrue(all(call.count("--signature-check=false") == 1 for call in calls))


class SystemWalletTests(unittest.TestCase):
    pick = test_seller.SellerTests.pick
    choose = test_seller.SellerTests.choose

    def start(self, path, unreadable=False):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.wallet = fixture_system_wallet(self.home, path) if path.startswith("/") else self.home / path
        self.wallet.mkdir(parents=True)
        (self.wallet / "config.yml").write_text("fixture: true\n")
        keys = self.wallet / "keys.yml"
        keys.write_text("q-onion-key: initialized\n")
        if unreadable:
            keys.chmod(0)
        (self.home / "chain.json").write_text(json.dumps({"legacy": {}, "coins": {}}))
        terminal = Terminal(self.home, "en", {})
        self.addCleanup(terminal.close)
        return terminal

    def test_system_wallet_candidate_is_discovered(self):
        paths = (
            SYSTEM_WALLET_FOLDERS[:1] if platform.system() == "Darwin"
            else (*SYSTEM_WALLET_FOLDERS[1:], "ceremonyclient/node/.config")
        )
        for path in paths:
            with self.subTest(path=path):
                terminal = self.start(path)
                terminal.wait("Found one wallet on this computer")
                terminal.wait(str(self.wallet.relative_to(self.home)))
                self.choose(terminal)
                terminal.wait("there is nothing to sell.")
                terminal.finish()
                calls = [json.loads(line) for line in (self.home / "calls.jsonl").read_text().splitlines()]
                self.assertIn(str(self.wallet.resolve()), calls[-1])

    @unittest.skipIf(os.geteuid() == 0, "root can read a mode-000 keys.yml")
    def test_unreadable_system_wallet_gives_owner_guidance(self):
        path = SYSTEM_WALLET_FOLDERS[0 if platform.system() == "Darwin" else 1]
        terminal = self.start(path, unreadable=True)
        terminal.wait("The current account cannot read this wallet:")
        terminal.wait(str(self.wallet.relative_to(self.home)))
        terminal.wait("ask an administrator to handle it as the wallet owner.")
        self.pick(terminal, 2)
        output = terminal.finish()
        self.assertNotIn("sudo bash", output)
        self.assertNotIn("Wallet selected", output)

    def test_balance_hint_quotes_path_and_adds_sudo_only_outside_home(self):
        probe = ('eval "$(sed -n \'/^check_command() {/,/^}/p\' "$1")"; '
                 'HOME=$2; LOG_HOME_P=$3; WALLET=$4; check_command')
        for path, prefix in (
            ("/tmp/home with spaces/.config", []),
            ("/private/tmp/home with spaces/.config", []),
            (SYSTEM_WALLET_FOLDERS[0], ["sudo"]),
            ("/tmp/home with spaces-sibling/.config", ["sudo"]),
        ):
            with self.subTest(path=path):
                result = subprocess.check_output(
                    ["/bin/bash", "-c", probe, "probe", str(SCRIPT),
                     "/tmp/home with spaces", "/private/tmp/home with spaces", path],
                    text=True,
                )
                self.assertEqual(shlex.split(result), [
                    *prefix, "qclient", "--signature-check=false", "token", "balance",
                    "--config", path, "--public-rpc",
                ])
