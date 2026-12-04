"""Recount v3 under real consensus on studio-dev (docs/V3-DESIGN.md §7 step 4, small).

Round A: ethereum via [Blockscout, Routescan]. Round B: a first provider that always fails
(Routescan at a chain it does not serve) then Blockscout, so every node must fall back.
Each appeal is judged by contract state; the provider the leader used is printed.
"""
import json
import sys
import time

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet

N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent
BLOCKSCOUT = "https://eth.blockscout.com/api"
ROUTESCAN = "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"
BROKEN = "https://api.routescan.io/v2/network/mainnet/evm/999999/etherscan/api"   # "chain not supported"
owner = create_account()
c = create_client(chain=studio_devnet, account=owner)


def retry(fn):
    for i in range(40):
        try:
            return fn()
        except Exception as e:
            if i == 39 or not any(w in str(e) for w in ("Rate limit", "Internal error", "resolve", "Connection", "timed out")):
                raise
            time.sleep(30)


def fees():
    e = retry(lambda: c.estimate_transaction_fees())
    return {k: e[k] for k in ("distribution", "feeValue")}


def send(acct, fn, args):
    tx = c.write_contract(account=acct, address=addr, function_name=fn, args=args, fees=fees())
    try:
        c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000, retries=40)
    except Exception as e:
        print("  receipt wait gave up:", str(e)[:80], flush=True)
    return tx


def read(fn, *a):
    return retry(lambda: c.read_contract(address=addr, function_name=fn, args=list(a), account=owner))


tx = c.deploy_contract(account=owner, code=(ROOT / "contracts/recount.py").read_text(), args=[], fees=fees())
addr = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000))["data"]["contract_address"]
now = read("get_time")
for title, apis in (("A normal", [BLOCKSCOUT, ROUTESCAN]), ("B forced fallback", [BROKEN, BLOCKSCOUT])):
    cfg = {"title": title, "mode": "registry", "criteria": [{"id": "a", "text": "Any activity."}],
           "tiers": [{"id": "b", "amount": "1", "description": "Any."}],
           "sources": [{"chain": "ethereum", "explorer_apis": apis, "snapshot_block": 20_000_000}],
           "exclusion_url": "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}",
           "max_txs": 10, "min_tx_count": 1, "filing_bond": "0",
           "filing_ends": now + 6 * 3600, "adjudication_ends": now + 6 * 3600, "claims_duration": 60}
    send(owner, "open_round", [json.dumps(cfg)])
print("contract", addr, "rounds", read("round_count"), flush=True)

tally = {1: [], 2: []}
for i in range(N):
    for rid in (1, 2):
        who = create_account()
        send(who, "file_appeal", [rid, "a", "probe"])
        aid = read("get_appeal_of", rid, who.address.lower())
        if not aid:
            print(f"round {rid}: appeal did not land", flush=True)
            continue
        tx = send(who, "adjudicate", [aid])
        a = read("get_appeal", aid)
        ok = a["status"] != "FILED"
        tally[rid].append(ok)
        print(f"{time.strftime('%H:%M:%S')} round {rid} appeal {aid}: {a['status']:9} {a['outcome_code'] or '':12} "
              f"providers={a.get('providers')} {tx}", flush=True)
        time.sleep(15)
for rid, name in ((1, "A normal"), (2, "B forced fallback")):
    print(f"SUMMARY {name:18} decided {sum(tally[rid])}/{len(tally[rid])}", flush=True)
