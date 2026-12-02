import json
import os
import sys


REWARD_ERROR = 'Error: balance incomplete: claimable rewards unavailable: not found: no key with id "q-prover-key"'
PIN_LOST = (
    "no node serving application [redacted] answered this node: "
    "the peer serving this scan is no longer pinned; restart the scan"
)
SNAPSHOT_EXPIRED = (
    "scan stopped at page 381 after 3096 coins in 380 pages: no node serving application [redacted] "
    "answered this node: 1 peer declined: 1x Unavailable: coin scan snapshot unavailable or "
    "expired; restart scan; a scan only reads, so nothing is lost: run it again"
)
SNAPSHOT_TIMEOUT = (
    "scan stopped at page 2814 after 22560 coins in 2813 pages and 60 min: no node serving application "
    "[redacted] answered this node: 1 peer declined: 1x Unavailable: coin scan snapshot unavailable or "
    "expired; restart scan (the scan is pinned to the one peer holding its snapshot, 15 attempts in "
    "60.4 s, the last for 8 coins); the node releases a scan's snapshot 60 min after the scan starts, "
    "and the application holds more coins than this scan read in that time, so running the scan again "
    "here fails the same way; nothing is lost, and your own node on faster hardware may finish it"
)


def fail_scan(args, state, state_path, operation):
    action = args[1]
    if action != state.get("scan_failure_action"):
        return False
    if "scan_failures" in state:
        if not state["scan_failures"]:
            return False
        mode = state["scan_failures"].pop(0)
        state_path.write_text(json.dumps(state))
    else:
        mode = state["scan_failure_mode"]

    if mode.startswith("index-then-"):
        print("confidential scan: a page failed (coin scan: this node is still indexing its stored records); "
              "asking again in 0 s (1/5)", file=sys.stderr)
        mode = mode.removeprefix("index-then-")

    prefix = ""
    if action == "balance":
        prefix = "balance incomplete: confidential coins unavailable: "
        if mode in {"combined", "pin-combined"}:
            prefix = REWARD_ERROR.removeprefix("Error: ") + "; confidential coins unavailable: "
        elif mode == "separate":
            print(REWARD_ERROR, file=sys.stderr)
    elif action == "transfer":
        print("Scanning coins and proving the transfer...", file=sys.stderr)
        print("Estimated fee: 0.000002000000 QUIL (16000 base units for 420 bytes of state growth; "
              "snapshot frame 320; 14545 at the snapshot plus 10% for fee-vote movement before inclusion)",
              flush=True)
        row = (state_path.parent / "quil-otc-backup/transfer-state.tsv").read_text().split("\t")
        assert row[1:5] == [*args[2:4], "-", "pending"]
        assert row[8].strip() == str(os.getpid())
        markers = {
            "operation": f"  operation:   {operation}",
            "pin-submitted": "Confidential transfer submitted; the node's GLOBAL head was frame 1134940.",
            "pin-label": "  operation:   [redacted]",
            "pin-waiting": "Waiting up to 3600 s for the global commit to decide it...",
            "pin-operation": f"  operation:   {operation}",
            "pin-transport": "The node did not take the submission (Unavailable); resending it for up to 10 s.",
        }
        if mode in markers:
            print(markers[mode], flush=True)

    if mode.startswith("pin"):
        if action == "balance" or mode == "pin-page":
            error = (f"scan stopped at page 111 after 7040 coins in 110 pages: {PIN_LOST}; "
                     "a scan only reads, so nothing is lost: run it again")
        else:
            if mode == "pin":
                print("Rebuilding spend witnesses from a full coin scan; the node is not told which coins this spends.",
                      file=sys.stderr)
            context = "send rpc: " if mode == "pin-transport" else ""
            error = (f'{context}status: Unavailable, message: "{PIN_LOST}", details: [], '
                     'metadata: MetadataMap { headers: {"content-type": "application/grpc"} }')
    elif mode in {"early", "early-partial", "operation"}:
        error = SNAPSHOT_EXPIRED
    elif mode == "other":
        error = "scan stopped at page 1 after 0 coins in 0 pages: coin scan workers busy; retry later"
    else:
        error = SNAPSHOT_TIMEOUT
    print(f"Error: {prefix}{error}", file=sys.stderr)
    if mode == "early-partial":
        print("Confidential transfer submitted.", file=sys.stderr)
    return True
