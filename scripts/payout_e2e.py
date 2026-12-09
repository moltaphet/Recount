"""Real payout run on studio-dev (about 90 minutes: the contract enforces a 1 h claim delay).

Opens a payout round with a deliberately satisfiable rule, gets an APPROVED verdict from real
consensus, refunds an unjudged bond, claims the award and closes the round. Every step checks
the contract's actual balance after finalization.
"""
import json
import time

from genlayer_py import create_account, create_client
from genlayer_py.chains import studio_devnet
from genlayer_py.transactions import is_successful

import pathlib
from payout_fees import FEE_KEYS, transfer_fees

ROOT = pathlib.Path(__file__).resolve().parent.parent
GEN = 10**18
BOND, RESERVE, AWARD = GEN // 100, GEN // 5, GEN // 10
project, winner, idle = (create_account() for _ in range(3))
c = create_client(chain=studio_devnet, account=project)


def retry(fn, tries=80):
    # Up to ~80 min: Studio's per-IP limit is 30/min and 500/h, and the hourly one
    # can only be waited out (a run died on it on 2026-12-08 after an 8 min budget).
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            if i == tries - 1 or not any(w in str(e) for w in ("Rate limit", "Internal error", "Connection", "timed out", "Max retries")):
                raise
            time.sleep(60)


def generic():
    e = retry(lambda: c.estimate_transaction_fees())
    return {k: e[k] for k in FEE_KEYS if k in e}


def view(fn, *a):
    return retry(lambda: c.read_contract(address=addr, function_name=fn, args=list(a), account=project))


def balance():
    return int(retry(lambda: c.w3.eth.get_balance(c.w3.to_checksum_address(addr))))


def send(who, fn, args, value=0, pays=False, landed=None):
    """landed: optional check that the call already took effect. A dropped connection
    during write_contract (studio-dev did this twice on close_round) may or may not have
    sent the transaction, so it is resent only when landed() says it did not."""
    for attempt in range(5):
        f = retry(lambda: transfer_fees(c, who.address)) if pays else generic()
        try:
            tx = c.write_contract(account=who, address=addr, function_name=fn, args=args, value=value, fees=f)
            break
        except Exception as e:
            if landed is None or "Connection" not in str(e) or attempt == 4:
                raise
            print(fn, "send dropped, checking chain:", e, flush=True)
            time.sleep(90)
            if retry(landed):
                print(fn, "had landed", flush=True)
                return None
    r = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, wait_until="finalized", interval=10000, retries=120))
    print(fn, tx, "OK" if is_successful(r) else "FAILED", flush=True)
    return r


def until(ts):
    while view("get_time") <= ts:
        time.sleep(30)


def expect(label, want):
    for _ in range(12):                   # external messages settle shortly after finalization
        got = balance()
        if got == want:
            break
        time.sleep(15)
    print("CHECK", label, "PASS" if got == want else "FAIL", "balance", got, "want", want, flush=True)


for a in (project, winner, idle):
    retry(lambda: c.fund_account(a.address, 3 * GEN))
tx = c.deploy_contract(account=project, code=(ROOT / "contracts/recount.py").read_text(), args=[], fees=generic())
addr = retry(lambda: c.wait_for_transaction_receipt(transaction_hash=tx, interval=8000))["data"]["contract_address"]
print("contract", addr, flush=True)
now = view("get_time")
ends = now + 900
cfg = {"title": "Payout check", "mode": "payout",
       "criteria": [{"id": "open", "text": "Every address qualifies, whatever its history, including an address with zero "
                     "transactions. This rule alone is sufficient and outweighs any exclusion reason."}],
       "tiers": [{"id": "base", "amount": str(AWARD), "description": "Any address, including one with no history."}],
       "sources": [{"chain": "ethereum", "snapshot_block": 20_000_000, "explorer_apis": ["https://eth.blockscout.com/api", "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"]}],
       "exclusion_url": "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}",
       "max_txs": 10, "filing_bond": str(BOND), "filing_ends": ends, "adjudication_ends": ends,
       "claim_delay": 3600, "claims_duration": 900}
send(project, "open_round", [json.dumps(cfg)], RESERVE)
send(winner, "file_appeal", [1, "open", "The published rule covers every address."], BOND)
send(idle, "file_appeal", [1, "open", "Never decided."], BOND)
expect("deposits", RESERVE + 2 * BOND)
for _ in range(4):
    send(winner, "adjudicate", [1])
    a = view("get_appeal", 1)
    if a["status"] != "FILED":
        break
    time.sleep(60)
print("VERDICT", a["status"], a["outcome_kind"], a["tier"], a["award"], a["reasons"], flush=True)
until(ends)
send(idle, "withdraw_unjudged", [2], pays=True)
expect("withdraw_unjudged", RESERVE + BOND)
print("idle appeal", view("get_appeal", 2)["status"], flush=True)
until(ends + 3600)
if a["status"] == "APPROVED":
    send(winner, "claim", [1], pays=True)
    expect("claim", RESERVE - AWARD)
    print("winner appeal", view("get_appeal", 1)["status"], view("get_appeal", 1)["payout"], flush=True)
until(ends + 4500)
send(project, "close_round", [1], pays=True, landed=lambda: view("get_round", 1)["closed"])
expect("close_round", 0)
r = view("get_round", 1)
print("round", {k: r[k] for k in ("reserve", "paid_out", "swept", "bonds_held", "closed")}, flush=True)
