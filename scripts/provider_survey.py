"""Which explorers can Studio's validators actually reach? (docs/V3-DESIGN.md §7 step 2)

One round per provider on studio-dev, then cycles that try every provider once with a leader-only
adjudicate (one fetch), interleaved so all providers share the same time window. Each trial is paired
with one plain request from this machine to the same provider, as a control.

    ~/.venvs/genlayer/bin/python scripts/provider_survey.py [cycles=4]
"""
import base64
import json
import re
import sys
import time
import urllib.request

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet
from genlayer_py.transactions import is_successful

CYCLES = int(sys.argv[1]) if len(sys.argv) > 1 else 4
SKIP = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else set()   # providers to leave out
PROVIDERS = [  # (label, explorer api, snapshot block)
    ("eth-blockscout", "https://eth.blockscout.com/api", 20_000_000),
    ("eth-routescan", "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api", 20_000_000),
    ("op-explorer", "https://explorer.optimism.io/api", 120_000_000),
    ("op-blockscout", "https://optimism.blockscout.com/api", 120_000_000),
    ("arbitrum", "https://arbitrum.blockscout.com/api", 220_000_000),
    ("polygon", "https://polygon.blockscout.com/api", 55_000_000),
    ("zksync", "https://zksync.blockscout.com/api", 35_000_000),
]
UA = "Mozilla/5.0 (compatible; Recount/2; +https://github.com/moltaphet/Recount)"   # same as the contract
ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent
MARK = re.compile(rb"\[(EXPECTED|EXTERNAL|TRANSIENT|LLM_ERROR)\][^\x00\"]*")
owner = create_account()
c = create_client(chain=studio_devnet, account=owner)


def retry(fn):
    for i in range(40):            # up to 20 min: this machine has lost DNS for several minutes at a time
        try:
            return fn()
        except Exception as e:
            if i == 39 or not any(w in str(e) for w in ("Rate limit", "Internal error", "resolve", "Connection", "timed out")):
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
            if id(v) not in seen:
                seen.add(id(v))
                stack.extend(v.values() if isinstance(v, dict) else v)
        elif isinstance(v, str):
            raw = v.encode()
            try:
                raw += b" " + base64.b64decode(v, validate=True) if 8 <= len(v) < 4000 else b""
            except Exception:
                pass
            m = MARK.search(raw)
            if m:
                return m.group(0).decode()
    return ""


def send(acct, fn, args, leader_only=False):
    tx = c.write_contract(account=acct, address=addr, function_name=fn, args=args, fees=fees(), leader_only=leader_only)
    try:   # bounded: on 2026-12-02 a receipt wait hung for 20 min after the tx had already executed
        return c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000, retries=30)
    except Exception as e:
        return {"receipt_unavailable": str(e)[:120]}


def appeal_status(aid):
    return retry(lambda: c.read_contract(address=addr, function_name="get_appeal", args=[aid], account=owner))["status"]


def from_here(api, block):
    url = f"{api}?module=account&action=txlist&address=0x{'00' * 19}01&startblock=0&endblock={block}&page=1&offset=10&sort=asc"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=25) as r:
            return str(r.status)
    except urllib.error.HTTPError as e:
        return str(e.code)
    except Exception as e:
        return type(e).__name__


tx = c.deploy_contract(account=owner, code=(ROOT / "contracts/recount.py").read_text(), args=[], fees=fees())
addr = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000))["data"]["contract_address"]
now = retry(lambda: c.read_contract(address=addr, function_name="get_time", args=[], account=owner))
for label, api, block in PROVIDERS:
    cfg = {"title": label, "mode": "registry", "criteria": [{"id": "a", "text": "Any activity."}],
           "tiers": [{"id": "b", "amount": "1", "description": "Any."}],
           "sources": [{"chain": label, "explorer_api": api, "snapshot_block": block}],
           "exclusion_url": "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}",
           "max_txs": 10, "min_tx_count": 1, "filing_bond": "0",
           "filing_ends": now + 8 * 3600, "adjudication_ends": now + 8 * 3600, "claims_duration": 60}
    assert is_successful(send(owner, "open_round", [json.dumps(cfg)])), label
print("contract", addr, flush=True)

stats = {p[0]: {"studio": 0, "here": 0, "n": 0, "why": []} for p in PROVIDERS}
appeal = 0
for cycle in range(CYCLES):
    for rid, (label, api, block) in enumerate(PROVIDERS, start=1):
        if label in SKIP:
            continue
        claimant = create_account()
        send(claimant, "file_appeal", [rid, "a", "probe"])
        appeal = retry(lambda: c.read_contract(address=addr, function_name="get_appeal_of",
                                               args=[rid, claimant.address.lower()], account=owner))
        if not appeal:
            print(f"{label}: file_appeal did not land, skipped", flush=True)
            continue
        r = send(claimant, "adjudicate", [appeal], leader_only=True)
        here = from_here(api, block)
        status = appeal_status(appeal)        # the contract's state is the ground truth, not the receipt
        ok = status != "FILED"
        why = "" if ok else (error_text(r) or r.get("receipt_unavailable", "failed") if isinstance(r, dict) else "failed")
        s = stats[label]
        s["n"] += 1; s["studio"] += ok; s["here"] += here == "200"
        if why:
            s["why"].append(why.split(" returned ")[-1] if " returned " in why else why)
        print(f"{time.strftime('%H:%M:%S')} cycle {cycle + 1} {label:15} studio {'OK  ' if ok else 'FAIL'} here {here}  {why}", flush=True)

print("\nSUMMARY  provider         studio  here   studio failures")
for label, s in stats.items():
    print(f"SUMMARY  {label:15} {s['studio']}/{s['n']}     {s['here']}/{s['n']}    {', '.join(s['why'])}")
