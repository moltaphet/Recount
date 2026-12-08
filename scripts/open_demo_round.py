"""Open the "try it" demo round on the live demo contract (studio-dev).

Usage:  ~/.venvs/genlayer/bin/python scripts/open_demo_round.py

The other demo rounds require at least one transaction, so a visitor with a
temporary account is always stopped by code before any model is asked. This
round sets the minimums to zero and has two rules:

- newcomer: a brand-new wallet qualifies for a small welcome tier unless the
  project's exclusion record ties it to farming. Validators must weigh the
  exclusion reason against the facts, so a temporary account can be approved.
- active: activity in 3 different months. A temporary account invoking it is
  rejected by the validators' judgment, with reasons.

Uses the demo project key from `.env` (git-ignored); every write carries
estimated fees and is checked with `is_successful`.
"""

import json
import pathlib

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet
from genlayer_py.transactions import is_successful

ROOT = pathlib.Path(__file__).resolve().parent.parent
GEN = 10**18
FEE_KEYS = ("distribution", "messageAllocations", "feeValue")
EXCLUSION = "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}"
ETHEREUM = ["https://eth.blockscout.com/api", "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"]
RESERVE = 20 * GEN


def setting(path: pathlib.Path, name: str) -> str:
    for line in path.read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"{name} missing from {path}")


def main() -> None:
    address = setting(ROOT / "frontend" / ".env.production", "VITE_RECOUNT_ADDRESS")
    acct = create_account(setting(ROOT / ".env", "RECOUNT_DEMO_PROJECT_KEY"))
    client = create_client(chain=studio_devnet, account=acct)
    client.fund_account(acct.address, RESERVE + 5 * GEN)

    now = client.read_contract(address=address, function_name="get_time", args=[], account=acct)
    cfg = {
        "title": "Try it: an appeal the validators must judge",
        "mode": "payout",
        "criteria": [
            {"id": "newcomer", "text": "A brand-new wallet, with no transactions before the snapshot, qualifies for the welcome tier, "
                                       "unless the project's exclusion record ties it to a farming cluster or to wallets it copies."},
            {"id": "active", "text": "Was active on Ethereum mainnet in at least 3 different months before the snapshot."},
        ],
        "tiers": [
            {"id": "welcome", "amount": str(GEN // 5), "description": "Brand-new wallet, excluded only for having no history."},
            {"id": "active", "amount": str(GEN), "description": "Active on Ethereum in 3 or more different months before the snapshot."},
        ],
        "sources": [{"chain": "ethereum", "snapshot_block": 21_000_000, "explorer_apis": ETHEREUM}],
        "exclusion_url": EXCLUSION,
        "max_txs": 500,
        "min_tx_count": 0,        # no hard gate: every case reaches the validators' judgment
        "min_active_months": 0,
        "filing_bond": str(GEN // 10),
        "filing_ends": now + 21 * 86400,
        "adjudication_ends": now + 23 * 86400,
        "claim_delay": 3600,
        "claims_duration": 14 * 86400,
    }
    args = [json.dumps(cfg)]
    est = client.estimate_transaction_fees_for_write(address=address, function_name="open_round",
                                                     account=acct, args=args, value=RESERVE)
    fees = {k: est[k] for k in FEE_KEYS if k in est}
    tx = client.write_contract(account=acct, address=address, function_name="open_round", args=args,
                               value=RESERVE, fees=fees)
    receipt = client.wait_for_transaction_receipt(transaction_hash=tx, interval=8000, retries=60)
    assert is_successful(receipt), f"open_round failed: {receipt}"
    rid = client.read_contract(address=address, function_name="round_count", args=[], account=acct)
    print("opened round", rid, "on", address, "tx", tx)


if __name__ == "__main__":
    main()
