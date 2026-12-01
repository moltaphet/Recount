"""Deploy and drive Recount on Testnet Bradbury through the GenLayer Chain RPC.

    ~/.venvs/genlayer/bin/python scripts/testnet.py deploy | open <mode> | file <round> | adjudicate <appeal>
                                                | withdraw_unjudged <appeal> | claim <appeal> | close_round <round> | show

Bradbury has no public GenLayer node RPC (2026-12-01), so `gen_call` reads, schema and per-call
fee simulation are unavailable. Writes go to the consensus contract; outcomes are read on-chain.
Each hash is recorded in deployments/bradbury.json before waiting. Signs with
RECOUNT_DEMO_PROJECT_KEY from .env (git-ignored).
"""
import json
import pathlib
import sys
import time

from genlayer_py import create_account, create_client
from genlayer_py.chains import testnet_bradbury
from genlayer_py.transactions import is_successful
from web3 import Web3

from payout_fees import transfer_fees

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "deployments" / "bradbury.json"
GEN = 10**18
PAYS = ("withdraw_unjudged", "claim", "close_round")   # these send GEN to the caller
GENESIS = "17d89764d4f4f963158fc4c5e8f2cb670c2837740b35f37081c12860c3df97e4"
MANAGER = "0x0192C6C9482251790965B7136352B26234d81d79"
EXCLUSION = "https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}"
EXPLORER = "https://scan.testnet-chain.genlayer.com"

key = next(l.split("=", 1)[1].strip() for l in (ROOT / ".env").read_text().splitlines()
           if l.startswith("RECOUNT_DEMO_PROJECT_KEY="))
acct = create_account(key)
client = create_client(chain=testnet_bradbury, account=acct)
w3 = client.w3
state = json.loads(STATE.read_text()) if STATE.exists() else {"network": "testnet-bradbury", "chain_id": 4221, "txs": []}


def save():
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")


_request = client.provider.make_request
_label = {"now": ""}


def _make_request(method, params, *a, **k):
    if method == "eth_estimateGas":
        # genlayer-py 0.19.1/0.19.2 sends chainId as a number; this RPC accepts only hex quantities.
        params = [{**params[0], "chainId": hex(params[0]["chainId"])}]
    if method == "eth_sendRawTransaction":
        # Record the hash before broadcasting, so an interrupted run can never double-send unnoticed.
        state.setdefault("evm", []).append(
            {"label": _label["now"], "hash": "0x" + bytes(Web3.keccak(hexstr=params[0])).hex()})
        save()
    return _request(method, params, *a, **k)


client.provider.make_request = _make_request


def check_network():
    assert w3.eth.get_block(0).hash.hex().removeprefix("0x") == GENESIS, "wrong genesis: stop"
    abi = [{"name": "getAddress", "type": "function", "stateMutability": "view",
            "inputs": [{"name": "n", "type": "string"}], "outputs": [{"type": "address"}]}]
    am = w3.eth.contract(address=Web3.to_checksum_address(MANAGER), abi=abi)
    assert am.functions.getAddress("ConsensusMain").call() == testnet_bradbury.consensus_main_contract["address"], \
        "SDK consensus address is stale: stop"


def fees():
    e = client.estimate_transaction_fees()
    return {k: e[k] for k in ("distribution", "messageAllocations", "feeValue") if k in e}


def settle(label, tx, **extra):
    tx = tx if isinstance(tx, str) else "0x" + bytes(tx).hex()
    rec = {"label": label, "hash": tx, **extra}
    state["txs"].append(rec)
    save()
    print(label, "sent", tx, flush=True)
    r = client.wait_for_transaction_receipt(transaction_hash=tx, interval=6000, retries=150)
    rec["status"], rec["result"] = str(r.get("lifecycle")), str(r.get("result_name"))
    rec["execution"] = str(r.get("tx_execution_result_name"))
    rec["ok"] = bool(is_successful(r))
    rec["recipient"] = r.get("recipient")
    save()
    print(json.dumps(rec, indent=1))
    return r, rec


def write(fn, args, value=0):
    return settle(fn, client.write_contract(account=acct, address=state["contract"], function_name=fn,
                                            args=args, value=value,
                                            fees=transfer_fees(client, acct.address) if fn in PAYS else fees()))


def open_round(mode):
    now = w3.eth.get_block("latest").timestamp   # chain time, not the local clock
    cfg = {"title": f"Bradbury {mode} round, season 1", "mode": mode,
           "criteria": [{"id": "active", "text": "Was active on Ethereum in at least 3 different months before the snapshot."}],
           "tiers": [{"id": "base", "amount": str(GEN // 2 if mode == "payout" else 500 * GEN), "description": "Meets the rule."}],
           "sources": [{"chain": "ethereum", "explorer_api": "https://eth.blockscout.com/api", "snapshot_block": 21_000_000}],
           "governance_time": 0, "exclusion_url": EXCLUSION, "max_txs": 100, "min_tx_count": 1,
           "min_active_months": 0, "filing_bond": str(GEN // 100), "filing_ends": now + 14 * 86400,
           "adjudication_ends": now + 16 * 86400, "claim_delay": 3600, "claims_duration": 7 * 86400}
    write("open_round", [json.dumps(cfg)], GEN if mode == "payout" else 0)


def main():
    cmd = sys.argv[1]
    check_network()
    before = w3.eth.get_balance(acct.address)
    _label["now"] = " ".join(sys.argv[1:])
    if cmd == "deploy":
        assert not any(t["label"] == "deploy" for t in state["txs"] + state.get("evm", [])), "a deploy was already sent: see deployments/bradbury.json"
        code = (ROOT / "contracts" / "recount.py").read_text()
        _, rec = settle("deploy", client.deploy_contract(account=acct, code=code, args=[], fees=fees()))
        if rec["ok"]:
            state["contract"] = rec["recipient"]
            save()
    elif cmd == "open":
        open_round(sys.argv[2])
    elif cmd == "file":
        write("file_appeal", [int(sys.argv[2]), "active", "I used Ethereum before the snapshot."], GEN // 100)
    elif cmd == "adjudicate":
        write("adjudicate", [int(sys.argv[2])])
    elif cmd in PAYS:
        write(cmd, [int(sys.argv[2])])
    elif cmd == "show":
        for t in state["txs"]:
            r = client.get_transaction(transaction_hash=t["hash"])
            print(t["label"], t["hash"], r.get("lifecycle"), r.get("result_name"), r.get("tx_execution_result_name"))
    print("balance", before / GEN, "->", w3.eth.get_balance(acct.address) / GEN)


if __name__ == "__main__":
    main()
