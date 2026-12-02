import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shlex
import signal
import struct
import subprocess
import tempfile
import termios
import time
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "quilscan-otc-sell-quil.sh"
UNITS = 8_000_000_000
KEY = "123456789abcdef0" * 14 + "1234"
ADDRESS = "514354334144" + "ab" * 4838 + "ab8765432100"
SITE = "https://site.invalid"
SYSTEM_WALLET_FOLDERS = (
    "/Library/Application Support/quilibrium/.config",
    "/root/ceremonyclient/node/.config",
)


def fixture_system_wallet(home, path):
    return home / "system-wallets" / path.lstrip("/")


def coin(index):
    return f"0x{index:064x}"


class Terminal:
    def __init__(self, home, lang, extra, stderr=None, size=(20, 100)):
        self.transcript = b""
        self.cursor = 0
        self.deadline = time.monotonic() + 15
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
        env = {
            "HOME": str(home),
            "PATH": f"{HERE / 'bin'}:{os.environ['PATH']}",
            "TERM": "xterm",
            "LC_ALL": "en_US.UTF-8",
            **extra,
        }
        script = home / SCRIPT.name
        source = SCRIPT.read_text()
        for path in SYSTEM_WALLET_FOLDERS:
            source = source.replace(f"'{path}'", shlex.quote(str(fixture_system_wallet(home, path))))
        script.write_text(source)
        try:
            self.process = subprocess.Popen(
                ["/bin/bash", str(script), *(["--lang", lang] if lang else []), "--site", SITE],
                stdin=slave,
                stdout=slave,
                stderr=slave if stderr is None else stderr,
                cwd=home,
                env=env,
                start_new_session=True,
            )
        finally:
            os.close(slave)
        os.set_blocking(self.master, False)

    def close(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=2)
        os.close(self.master)

    def remaining(self):
        return max(0, self.deadline - time.monotonic())

    def read(self, timeout=None):
        if timeout is None:
            timeout = self.remaining()
        if not select.select([self.master], [], [], timeout)[0]:
            return False
        try:
            chunk = os.read(self.master, 65536)
        except OSError as err:
            if err.errno != errno.EIO:
                raise
            return False
        self.transcript += chunk
        return bool(chunk)

    def write(self, text):
        data = text.encode()
        while data and self.remaining():
            readable, writable, _ = select.select([self.master], [self.master], [], self.remaining())
            if readable and not self.read(0):
                break
            if writable:
                try:
                    data = data[os.write(self.master, data[:512]):]
                except BlockingIOError:
                    pass
        if data:
            raise AssertionError("timed out writing to pty")

    def wait(self, expected):
        target = expected.encode()
        while target not in self.transcript[self.cursor:]:
            if not self.read():
                raise AssertionError(f"Missing {expected!r}\n{self.transcript[-3600:]!r}")
        self.cursor = self.transcript.index(target, self.cursor) + len(target)

    def answer(self, prompt, text):
        self.wait(prompt)
        self.write(text + "\n")

    def finish(self, status=0):
        while self.read():
            pass
        actual = self.process.wait(timeout=max(0.1, self.remaining()))
        if actual != status:
            raise AssertionError(f"Expected exit {status}, got {actual}\n{self.transcript[-3600:]!r}")
        return self.transcript.decode(errors="replace")


class SellerTests(unittest.TestCase):
    def start(self, *, config=True, moved=False, legacy=(), coins=(), failure=None,
              lang="en", env=None, reward_error=False, version="2.1.0.25.122", restored=False,
              stderr=None, chain=None, shield_state=(), size=(20, 100)):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.wallet = self.home / (
            "wallet folder" if moved else ".quilibrium/configs/my-wallet"
        )
        if config:
            self.wallet.mkdir(parents=True)
            (self.wallet / "config.yml").write_text(
                f"profile: some-wallet-config-content\np2p:\n  peerPrivKey: {KEY}\n"
            )
            (self.wallet / "keys.yml").write_text("q-onion-key: initialized\n")
        if restored:
            folder = self.home / ".quilibrium/configs/otc-restore-2"
            folder.mkdir(parents=True)
            (folder / "config.yml").write_text(f"p2p:\n  peerPrivKey: {KEY}\n")
        state = {
            "failure": failure,
            "version": version,
            "reward_error": reward_error,
            "legacy": {coin(index): value * UNITS for index, value in enumerate(legacy, 101)},
            "coins": {coin(index): value * UNITS for index, value in enumerate(coins, 1)},
        }
        state.update(chain or {})
        (self.home / "chain.json").write_text(json.dumps(state))
        if shield_state:
            backup = self.home / "quil-otc-backup"
            backup.mkdir(exist_ok=True)
            (backup / "shield-state.tsv").write_text("".join(
                f"{self.wallet.resolve()}\t{address}\t{units * UNITS}\t0x{op * 64}\t{status}\t2026-11-29T00:00:00Z\n"
                for address, units, op, status in shield_state))
        terminal = Terminal(self.home, lang, env or {}, stderr, size)
        self.addCleanup(terminal.close)
        return terminal

    def calls(self, action):
        file = self.home / "calls.jsonl"
        if not file.exists():
            return []
        return [
            call[1:] for line in file.read_text().splitlines()
            if (call := json.loads(line))[1:3] == ["token", action]
        ]

    def choose(self, terminal):
        terminal.answer("n + Enter = see other options: ", "")

    def pick(self, terminal, downs=0):
        terminal.wait("(Press ↑↓ to move, Enter to choose)")
        terminal.wait("Quit the script\r\n")
        terminal.write("\x1b[B" * downs + "\n")

    def order(self, terminal):
        self.assertEqual(len(ADDRESS), 9700)
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", ADDRESS)
        terminal.wait(ADDRESS[:12] + "…" + ADDRESS[-12:])
        terminal.answer("Enter only = paste again: ", "y")

    def amount(self, terminal, value):
        if value in ("a", "q"):
            self.pick(terminal, 0 if value == "a" else 2)
        else:
            self.pick(terminal, 1)
            terminal.answer('Enter only = go back to "How much do you want to sell?": ', value)

    def confirm(self, terminal):
        terminal.answer("Enter only = do not send, choose the amount again: ", "y")

    def continue_to_order(self, terminal):
        self.pick(terminal, 0)

    def test_private_key_only_hides_input_and_creates_private_backup(self):
        terminal = self.start(config=False, legacy=(20,), reward_error=True)
        terminal.wait("No wallet was found on this computer")
        self.pick(terminal, 0)
        terminal.wait("(nothing shows while you paste; this is normal): ")
        time.sleep(0.3)
        terminal.write(f'peerPrivKey: "0x{KEY}"\n')
        terminal.answer("Enter only = quit the script (you can run it again later): ", "y")
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write("\n")
        output = terminal.finish()
        self.assertNotIn(KEY, output)
        self.assertNotIn(KEY[:114], output)
        self.assertIn(KEY[114:], self.calls("legacy")[0])
        folder = self.home / ".quilibrium/configs/otc-restore"
        backup, = (self.home / "quil-otc-backup").glob("otc-wallet.*")
        for filename in ("config.yml", "keys.yml"):
            self.assertEqual((folder / filename).read_bytes(), (backup / filename).read_bytes())
            self.assertEqual((backup / filename).stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.calls("shield"))

    def test_manual_config_path_and_empty_wallet(self):
        terminal = self.start(moved=True)
        terminal.wait("No wallet was found on this computer")
        self.pick(terminal, 1)
        prompt = "paste its location, then press Enter: "
        terminal.answer(prompt, "~/missing")
        terminal.wait("That is not a wallet folder: there is no config.yml inside.")
        self.pick(terminal, 1)
        terminal.answer(prompt, "~/wallet\\ folder ")
        terminal.wait("Wallet selected: wallet folder, at ~/wallet folder")
        terminal.wait("there is nothing to sell.")
        terminal.finish()
        self.assertIn(str(self.wallet.resolve()), self.calls("balance")[0])

    def test_legacy_wallet_selects_one_coin_with_arrow_and_space(self):
        terminal = self.start(legacy=(45, 80))
        self.choose(terminal)
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write("\x1b[B")
        terminal.wait("> [ ] Coin 1: 45 QUIL")
        terminal.write(" ")
        terminal.wait("1 selected, 45 QUIL · at least 15 min")
        terminal.write("\n")
        terminal.answer("n + Enter = do not shield now: ", "")
        terminal.wait("Shielded 1 of 1 coin(s).")
        self.continue_to_order(terminal)
        terminal.wait("(q + Enter = quit the script):\r\n")
        terminal.answer("> ", "q")
        terminal.finish()
        shield, = self.calls("shield")
        self.assertEqual(shield[2:4], [coin(101), str(45 * UNITS)])

    def test_shielded_wallet_pastes_long_address_and_transfers(self):
        terminal = self.start(coins=(200,), reward_error=True, lang="fr")
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "0.000000000001")
        terminal.wait("in steps of 0.000000000125 QUIL")
        self.amount(terminal, "75.5")
        terminal.wait("About 1.51 USDT")
        terminal.wait("deposits total at least 10,000 QUIL")
        self.confirm(terminal)
        terminal.wait("Transfer confirmed on-chain: ")
        terminal.finish()
        transfer, = self.calls("transfer")
        self.assertEqual(transfer[2:4], [ADDRESS, str(int(75.5 * UNITS))])
        self.assertFalse(self.calls("shield"))
        requests = (self.home / "curl.log").read_text().splitlines()
        self.assertEqual([line.split()[-1] for line in requests],
                         [f"{SITE}/otc/seller/latest.json", "https://api-otc.quilscan.com/otc/api/quote"])

    def sell_and_read(self, value, env=None):
        terminal = self.start(coins=(30000,), env=env)
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, value)
        self.confirm(terminal)
        terminal.wait("Transfer confirmed on-chain: ")
        return terminal.finish()

    def test_minimum_hint_follows_quote_min_quil(self):
        for value, shown in (("9999", True), ("10000", False)):
            with self.subTest(value=value):
                output = self.sell_and_read(value)
                self.assertEqual("deposits total at least 10,000 QUIL" in output, shown)

    def test_minimum_hint_uses_20000_when_quote_says_so(self):
        output = self.sell_and_read("15000", env={"QUOTE_MIN": "20000"})
        self.assertIn("deposits total at least 20,000 QUIL", output)

    def test_minimum_hint_falls_back_to_10000_without_quote(self):
        output = self.sell_and_read("9999", env={"QUOTE": "down"})
        self.assertIn("The quote is unavailable right now.", output)
        self.assertIn("deposits total at least 10,000 QUIL", output)

    def test_insufficient_balance_returns_to_picker_and_all_shields_per_coin(self):
        terminal = self.start(legacy=(10, 20), coins=(50,))
        self.choose(terminal)
        self.continue_to_order(terminal)
        self.order(terminal)
        self.amount(terminal, "80")
        terminal.wait("cannot cover this amount")
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write(" ")
        terminal.wait("2 selected, 30 QUIL · at least 30 min")
        terminal.write("\n")
        terminal.answer("n + Enter = do not shield now: ", "")
        terminal.wait("Shielded 1 of 2 coin(s).")
        terminal.wait("Shielded 2 of 2 coin(s).")
        self.amount(terminal, "q")
        terminal.finish()
        self.assertEqual([call[2] for call in self.calls("shield")], [coin(101), coin(102)])
        self.assertFalse(self.calls("transfer"))

    def test_input_limit_merges_only_necessary_coins_then_retries_with_confirmation(self):
        terminal = self.start(coins=(60, 55, 50, 45, 40, 35, 30, 25))
        self.choose(terminal)
        self.order(terminal)
        self.amount(terminal, "240")
        self.confirm(terminal)
        terminal.wait("merge your 2 largest coins into 1 coin")
        terminal.answer("n + Enter = do not merge, choose the amount again: ", "")
        self.amount(terminal, "240")
        self.confirm(terminal)
        terminal.wait("Transfer confirmed on-chain: ")
        terminal.finish()
        merge, = self.calls("merge")
        self.assertEqual(merge[2:merge.index("--wait")], [coin(1), coin(2)])
        self.assertEqual(len(self.calls("transfer")), 2)

    def test_fee_can_make_an_amount_equal_to_balance_insufficient(self):
        terminal = self.start(legacy=(20,), coins=(50,))
        self.choose(terminal)
        self.continue_to_order(terminal)
        self.order(terminal)
        self.amount(terminal, "50")
        self.confirm(terminal)
        terminal.wait("cannot cover this amount")
        terminal.wait("0 selected, 0 QUIL · at least 0 min")
        terminal.write("\n")
        self.amount(terminal, "q")
        terminal.finish()
        self.assertEqual(len(self.calls("transfer")), 1)
        self.assertFalse(self.calls("shield"))

    def test_version_check_stops_newer_script_before_qclient(self):
        terminal = self.start(env={"LATEST": "0.2.0"})
        terminal.wait("A newer version of this script (0.2.0) is available")
        terminal.finish()
        self.assertFalse((self.home / "calls.jsonl").exists())

    def test_wallet_list_names_folder_first_and_marks_restored_wallet(self):
        terminal = self.start(restored=True)
        terminal.wait("Step 2 of 6: Choose the wallet to sell from")
        terminal.wait("Found 2 wallets on this computer")
        terminal.wait("> my-wallet\r\n")
        terminal.wait("    ~/.quilibrium/configs/my-wallet")
        terminal.wait("  otc-restore-2 (restored from your private key)")
        terminal.wait("    ~/.quilibrium/configs/otc-restore-2")
        terminal.wait("Quit the script\r\n")
        terminal.write("\x1b[B" * 4 + "\n")
        terminal.finish()
        self.assertFalse(self.calls("legacy"))

    def test_single_wallet_can_open_other_choices(self):
        terminal = self.start()
        terminal.wait("Found one wallet on this computer: my-wallet, at ~/.quilibrium/configs/my-wallet.")
        terminal.answer("n + Enter = see other options: ", "n")
        self.pick(terminal, 0)
        terminal.wait("Wallet selected: my-wallet, at ~/.quilibrium/configs/my-wallet")
        terminal.wait("there is nothing to sell.")
        terminal.finish()

    def test_unreachable_version_and_old_client_require_install_consent(self):
        terminal = self.start(env={"LATEST": "down"}, lang="zh", version="2.1.0.25.96")
        terminal.wait("暂时查不到有没有新版本")
        terminal.wait("第 1 步（共 6 步）：检查 qclient")
        terminal.answer("n + 回车 = 退出脚本：", "n")
        terminal.finish()
        self.assertEqual(len((self.home / "curl.log").read_text().splitlines()), 1)

    def test_diagnostics_keep_real_error_shape_and_exclude_wallet_material(self):
        terminal = self.start(failure="balance")
        self.choose(terminal)
        terminal.wait("The operation did not complete")
        output = terminal.finish(1)
        for value in ("qclient: 2.1.0.25.122", "Script: 0.1.23", "Step: balance",
                      "System:", "Error: balance incomplete: confidential coins unavailable: node is unavailable",
                      "support@quilscan.com", "[redacted]"):
            self.assertIn(value, output)
        for forbidden in (KEY, KEY[:114], "peerPrivKey", "some-wallet-config-content"):
            self.assertNotIn(forbidden, output)

    def test_ambiguous_submission_is_not_retried_or_merged(self):
        for failure in ("after-submit", "only-submitted"):
            with self.subTest(failure=failure):
                terminal = self.start(coins=(200,), failure=failure)
                self.choose(terminal)
                self.order(terminal)
                self.amount(terminal, "a")
                terminal.wait("will send 199.9 QUIL")
                self.confirm(terminal)
                terminal.wait("The transfer result is unclear")
                output = terminal.finish(1)
                transfer, = self.calls("transfer")
                self.assertEqual(transfer[3], str(199 * UNITS + 7_200_000_000))
                self.assertFalse(self.calls("merge"))
                self.assertNotIn("Transfer confirmed on-chain", output)
