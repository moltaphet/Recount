"""Ask validators to decide appeals that are still FILED on the live demo contract.

Usage:  ~/.venvs/genlayer/bin/python scripts/decide_appeals.py 3 6 1

`adjudicate` is open to anyone (the claimant need not be the caller), so the
demo project key from `.env` can settle cases whose claimants left. Each write
is priced with Studio's estimate first; if Studio's simulator answers with a
server error, the network's generic preset is used, as the frontend does.
Success = status ACCEPTED/FINALIZED and FINISHED_WITH_RETURN. A [TRANSIENT]
outcome (an explorer was rate-limited) leaves the appeal FILED, to retry later.
"""

import pathlib
import sys
import time

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet
from genlayer_py.transactions import is_successful

ROOT = pathlib.Path(__file__).resolve().parent.parent
FEE_KEYS = ("distribution", "messageAllocations", "feeValue")


def setting(path: pathlib.Path, name: str) -> str:
    for line in path.read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"{name} missing from {path}")


def main(ids: list[int]) -> None:
    address = setting(ROOT / "frontend" / ".env.production", "VITE_RECOUNT_ADDRESS")
    acct = create_account(setting(ROOT / ".env", "RECOUNT_DEMO_PROJECT_KEY"))
    c = create_client(chain=studio_devnet, account=acct)
    view = lambda fn, *a: c.read_contract(address=address, function_name=fn, args=list(a), account=acct)

    for aid in ids:
        before = view("get_appeal", aid)["status"]
        if before != "FILED":
            print(f"appeal {aid}: already {before}, skipped")
            continue
        try:
            est = c.estimate_transaction_fees_for_write(address=address, function_name="adjudicate", account=acct, args=[aid])
        except Exception as e:
            if "Internal error" not in str(e) and "-32603" not in str(e):
                raise
            est = c.estimate_transaction_fees()
        tx = c.write_contract(account=acct, address=address, function_name="adjudicate", args=[aid],
                              fees={k: est[k] for k in FEE_KEYS if k in est})
        receipt = c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000, retries=60)
        a = view("get_appeal", aid)
        print(f"appeal {aid}: {'ok' if is_successful(receipt) else 'not successful'} -> {a['status']}"
              f" {a.get('outcome_kind', '')} {a.get('providers', {})} tx {tx}")
        time.sleep(20)  # stay well under Studio's per-IP limits


if __name__ == "__main__":
    main([int(x) for x in sys.argv[1:]])
