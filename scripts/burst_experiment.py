"""Is the explorer's 429 caused by the consensus burst? (docs/V3-DESIGN.md §7 step 1)

On studio-dev: one round on one explorer, then trials that alternate between a leader-only
adjudicate (one node, one fetch) and a full-consensus adjudicate (every node fetches), at the
same moments. Prints one line per trial and a summary. No contract change.

    ~/.venvs/genlayer/bin/python scripts/burst_experiment.py [pairs=6] [explorer_api]
"""
import base64
import json
import re
import sys
import time

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet
from genlayer_py.transactions import is_successful

PAIRS = int(sys.argv[1]) if len(sys.argv) > 1 else 6
API = sys.argv[2] if len(sys.argv) > 2 else "https://eth.blockscout.com/api"
ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent
MARK = re.compile(rb"\[(EXPECTED|EXTERNAL|TRANSIENT|LLM_ERROR)\][^\x00\"]*")

owner = create_account()
c = create_client(chain=studio_devnet, account=owner)


def retry(fn):
    for i in range(10):
        try:
            return fn()
        except Exception as e:
            if i == 9 or not any(w in str(e) for w in ("Rate limit", "Internal error", "resolve", "Connection", "timed out")):
                raise
            time.sleep(30)


def fees():
    e = retry(lambda: c.estimate_transaction_fees())
    return {k: e[k] for k in ("distribution", "feeValue")}


def error_text(obj) -> str:
    stack, seen = [obj], set()
    while stack:
        v = stack.pop()
        if isinstance(v, (dict, list)):
            if id(v) in seen:
                continue
            seen.add(id(v))
            stack.extend(v.values() if isinstance(v, dict) else v)
        elif isinstance(v, str):
            for raw in (v.encode(), _b64(v)):
                m = raw and MARK.search(raw)
                if m:
                    return m.group(0).decode()
    return ""


def _b64(v):
    try:
        return base64.b64decode(v, validate=True) if 8 <= len(v) < 4000 else b""
    except Exception:
        return b""


def send(acct, fn, args, leader_only=False):
    tx = c.write_contract(account=acct, address=addr, function_name=fn, args=args, fees=fees(), leader_only=leader_only)
    r = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000, retries=90))
    return tx, r


tx = c.deploy_contract(account=owner, code=(ROOT / "contracts/recount.py").read_text(), args=[], fees=fees())
addr = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000))["data"]["contract_address"]
now = retry(lambda: c.read_contract(address=addr, function_name="get_time", args=[], account=owner))
cfg = {"title": "burst", "mode": "registry", "criteria": [{"id": "a", "text": "Any activity."}],
       "tiers": [{"id": "b", "amount": "1", "description": "Any."}],
       "sources": [{"chain": "probe", "explorer_api": API, "snapshot_block": 20_000_000}],
       "exclusion_url": "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}",
       "max_txs": 10, "min_tx_count": 1, "filing_bond": "0",
       "filing_ends": now + 6 * 3600, "adjudication_ends": now + 6 * 3600, "claims_duration": 60}
assert is_successful(send(owner, "open_round", [json.dumps(cfg)])[1])
print("contract", addr, "explorer", API, flush=True)

results = []
for i in range(PAIRS):
    for mode in (("leader_only", "full") if i % 2 == 0 else ("full", "leader_only")):   # alternate the order too
        claimant = create_account()
        _, r = send(claimant, "file_appeal", [1, "a", "probe"])
        aid = retry(lambda: c.read_contract(address=addr, function_name="get_appeal_of", args=[1, claimant.address.lower()], account=owner))
        t0 = time.time()
        tx, r = send(claimant, "adjudicate", [aid], leader_only=(mode == "leader_only"))
        ok = is_successful(r)
        why = "" if ok else (error_text(r) or str(r.get("result_name") or r.get("tx_execution_result_name")))
        results.append((mode, ok, why))
        print(f"{time.strftime('%H:%M:%S')} pair {i + 1} {mode:11} {'OK' if ok else 'FAIL'} {why} ({time.time() - t0:.0f}s) {tx}", flush=True)
        time.sleep(20)

for mode in ("leader_only", "full"):
    rows = [r for r in results if r[0] == mode]
    print(f"SUMMARY {mode:11} ok {sum(r[1] for r in rows)}/{len(rows)}  429s {sum('429' in r[2] for r in rows)}", flush=True)
