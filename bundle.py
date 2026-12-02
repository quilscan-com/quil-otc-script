import argparse
from pathlib import Path
import tempfile


def main():
    parser = argparse.ArgumentParser(description="Assemble the standalone OTC seller script.")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    target = root / "quilscan-otc-sell-quil.sh"
    sources = (
        "terminal.sh", "client-and-amount.sh", "scan-progress.sh", "scan-retry.sh", "wallet.sh", "shield-journal.sh",
        "shield-picker.sh", "transfer-journal.sh", "transfer-progress.sh", "transfer.sh", "main.sh",
    )
    script = b"".join((root / "lib" / name).read_bytes() for name in sources)
    if args.check:
        if not target.exists() or script != target.read_bytes():
            parser.exit(1, "Regenerate the seller script with python3 tools/otc-seller/bundle.py\n")
        return
    with tempfile.TemporaryDirectory(dir=root) as directory:
        staged = Path(directory) / target.name
        staged.write_bytes(script)
        staged.chmod(0o755)
        staged.replace(target)


if __name__ == "__main__":
    main()
