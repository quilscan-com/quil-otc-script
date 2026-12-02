# Quilscan OTC seller script

The seller script guides you through sending QUIL to the deposit address for
your order on [Quilscan OTC](https://otc.quilscan.com). It uses the official
Quilibrium qclient to read your wallet balance, shield legacy coins when
needed, and sign and send the transfer.

## Requirements

- An Apple silicon Mac or a 64-bit Linux computer (x86 or ARM).
- An interactive terminal with Bash 3.2 or later, `curl`, and internet access.
- qclient 2.1.0.25.122 or later. If needed, the script asks before running the
  official installer. On macOS, that installation requires Homebrew's
  `openssl@3`.
- A local qclient wallet or the private key for a legacy wallet you want to
  restore.

## Run

Open a terminal in the directory that contains the script.

```sh
bash quilscan-otc-sell-quil.sh
```

At the language prompt, press Enter for English or type `2` and press Enter
for Chinese. To skip the prompt, pass `--lang en` or `--lang zh`. Run
`bash quilscan-otc-sell-quil.sh --help` to see all options.

When the script asks for a deposit address, paste it from your OTC order and
compare the first and last 12 characters with the order page before
confirming. After on-chain confirmation, check the deposit in **My orders**.

## Safety

The script uses only the official qclient for wallet and transaction
operations. qclient signs locally. Your private key stays on your computer.
Wallet restoration hides your input and stores the key in the local wallet
configuration. The script uses the network to check for updates, look up OTC
quotes and limits, download the official installer if needed, and query or
submit transactions through Quilscan's public RPC.

For help, contact support@quilscan.com.

## Build and test

From this directory, run the following commands with Python 3.9 or later.
`bundle.py` assembles the shell sources in `lib/` into
`quilscan-otc-sell-quil.sh`. The tests use simulated wallet and network commands.

```sh
python3 -B bundle.py
python3 -B bundle.py --check
python3 -B -m unittest discover -s test
```
