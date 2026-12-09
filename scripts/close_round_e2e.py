"""close_round alone on studio-dev (about 65 minutes: the claim delay is at least 1 h).

Opens a payout round with no appeals, waits until claims end, closes it and checks the whole
reserve went back to the project and the contract holds nothing. payout_e2e.py covers the
full path; this isolates its last step after studio-dev dropped that send twice.
"""
import json
import pathlib
import time

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet
from genlayer_py.transactions import is_successful

from payout_fees import FEE_KEYS, transfer_fees

ROOT = pathlib.Path(__file__).resolve().parent.parent
GEN = 10**18
RESERVE = GEN // 5
project = create_account()
c = create_client(chain=studio_devnet, account=project)
TRANSIENT = ("Rate limit", "Internal error", "Connection", "timed out", "Max retries")


def retry(fn, tries=80):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            if i == tries - 1 or not any(w in str(e) for w in TRANSIENT):
                raise
            time.sleep(60)


def view(fn, *a):
    return retry(lambda: c.read_contract(address=addr, function_name=fn, args=list(a), account=project))


def bal(a):
    return int(retry(lambda: c.w3.eth.get_balance(c.w3.to_checksum_address(a))))


def send(fn, args, value=0, pays=False, landed=None):
    for attempt in range(5):
        if pays:
            f = retry(lambda: transfer_fees(c, project.address))
        else:
            est = retry(lambda: c.estimate_transaction_fees())
            f = {k: est[k] for k in FEE_KEYS if k in est}
        try:
            tx = c.write_contract(account=project, address=addr, function_name=fn, args=args, value=value, fees=f)
            break
        except Exception as e:
            if landed is None or "Connection" not in str(e) or attempt == 4:
                raise
            print(fn, "send dropped, checking chain:", e, flush=True)
            time.sleep(90)
            if retry(landed):
                print(fn, "had landed", flush=True)
                return
    r = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, wait_until="finalized", interval=10000, retries=120))
    print(fn, tx, "OK" if is_successful(r) else "FAILED", flush=True)
    if not is_successful(r):
        raise SystemExit(f"{fn} failed")


retry(lambda: c.fund_account(project.address, 3 * GEN))
est = retry(lambda: c.estimate_transaction_fees())
tx = c.deploy_contract(account=project, code=(ROOT / "contracts/recount.py").read_text(), args=[],
                       fees={k: est[k] for k in FEE_KEYS if k in est})
addr = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000))["data"]["contract_address"]
print("contract", addr, flush=True)
ends = view("get_time") + 120
cfg = {"title": "Close check", "mode": "payout",
       "criteria": [{"id": "open", "text": "Every address qualifies."}],
       "tiers": [{"id": "base", "amount": str(GEN // 10), "description": "Any address."}],
       "sources": [{"chain": "ethereum", "snapshot_block": 20_000_000, "explorer_apis": ["https://eth.blockscout.com/api"]}],
       "exclusion_url": "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}",
       "max_txs": 10, "filing_bond": str(GEN // 100), "filing_ends": ends, "adjudication_ends": ends,
       "claim_delay": 3600, "claims_duration": 60}
send("open_round", [json.dumps(cfg)], RESERVE)
print("CHECK deposit", "PASS" if bal(addr) == RESERVE else "FAIL", bal(addr), flush=True)
while view("get_time") < ends + 3660:
    time.sleep(60)
before = bal(project.address)
send("close_round", [1], pays=True, landed=lambda: view("get_round", 1)["closed"])
for _ in range(12):
    if bal(addr) == 0:
        break
    time.sleep(15)
r = view("get_round", 1)
print("round", {k: r[k] for k in ("reserve", "paid_out", "swept", "bonds_held", "closed")}, flush=True)
delta = bal(project.address) - before
print("CHECK close_round", "PASS" if bal(addr) == 0 and r["closed"] and r["swept"] == RESERVE else "FAIL",
      "contract", bal(addr), "project delta", delta, flush=True)
