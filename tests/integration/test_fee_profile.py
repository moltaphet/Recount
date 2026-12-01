"""Measure real fees for every Recount write and record them as fee-profile.json.

Run (studionet, slow polling to stay under Studio's 500 requests/hour):
    RECOUNT_EXCLUSION_URL='https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}' \\
    gltest tests/integration/test_fee_profile.py -v -s --network studionet \\
      --fee-profile frontend/fee-profile.json --fee-profile-headroom 1.5 --default-wait-interval 8000 --default-wait-retries 90

Covers (integration-tests skill: every expensive branch and every value transfer):
- deploy, open_round (payout with value, registry without), file_appeal (value = bond)
- adjudicate: the expensive branch (explorer + Snapshot + LLM)
- seal_round: Merkle root after the decision window
- withdraw_unjudged: an external value message (emit_transfer), which needs a message-fee budget
Every transaction waits for FINALIZED so fee accounting and refunds are settled.
"""

import json
import os
import pathlib
import sys
import time

import pytest
from genlayer_py.provider.provider import GenLayerProvider
from gltest import get_contract_factory
from gltest.assertions import tx_execution_succeeded

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
from payout_fees import transfer_options  # noqa: E402

GEN = 10**18
PAYS = ("withdraw_unjudged", "claim", "close_round")   # send GEN: need an external-message budget
FEE_KEYS = ("distribution", "messageAllocations", "feeValue")
WINDOW = 1800  # seconds: finalized waits plus spaced adjudicate retries must fit before it closes


NOT_REPEATABLE = ("eth_sendRawTransaction", "sim_fundAccount")
DROPPED = ("Connection aborted", "Connection reset", "timed out", "RemoteDisconnected", "Network is unreachable",
           "Network is down", "SSLError", "Broken pipe")
NEVER_SENT = ("Failed to resolve", "Failed to establish a new connection")


@pytest.fixture(autouse=True)
def survive_network_blips(monkeypatch):
    """Retry reads on any dropped connection. A request that changes state is retried only when no
    connection was ever made, so nothing can be sent twice."""
    original = GenLayerProvider.make_request

    def make_request(self, *args, **kwargs):
        for attempt in range(60):
            try:
                return original(self, *args, **kwargs)
            except Exception as e:
                method = kwargs.get("method") or (args[0] if args else "")
                lost = any(w in str(e) for w in NEVER_SENT) or (
                    method not in NOT_REPEATABLE and any(w in str(e) for w in DROPPED))
                if not lost or attempt == 59:
                    raise
                time.sleep(15)

    monkeypatch.setattr(GenLayerProvider, "make_request", make_request)


def _fees(estimate) -> dict:
    return {k: estimate[k] for k in FEE_KEYS if k in estimate}


def _failure(receipt) -> str:
    """The contract's own error text from the leader receipt (base64 of a 1-byte tag + message)."""
    import base64
    try:
        rounds = receipt["consensus_data"]["leader_receipt"]
        leader = rounds[0] if isinstance(rounds, list) else rounds
        raw = base64.b64decode(leader["result"]["raw"] if isinstance(leader["result"], dict) else leader["result"])
        return raw[1:].decode("utf-8", "replace")
    except Exception:
        return str(receipt.get("txExecutionResultName") or receipt.get("tx_execution_result_name") or "unknown")


def _round(now: int, exclusion_url: str, mode: str) -> dict:
    return {
        "title": f"Fee profile {mode}",
        "mode": mode,
        "criteria": [{"id": "active", "text": "Was active on Polygon before the snapshot."}],
        "tiers": [{"id": "base", "amount": str(GEN // 10), "description": "Meets the rule."}],
        # One source: with two, every validator must get through both, and public explorers answered 429/503
        # to consensus bursts (2026-12-01). Run with --fee-profile-headroom 1.5 to cover rounds with more chains.
        "sources": [{"chain": "polygon", "explorer_api": "https://polygon.blockscout.com/api", "snapshot_block": 55_000_000}],
        "governance_time": 1_718_000_000,
        "exclusion_url": exclusion_url,
        "max_txs": 50,
        "min_tx_count": 0,
        "min_active_months": 0,
        "filing_bond": str(GEN // 100),
        "filing_ends": now + WINDOW,
        "adjudication_ends": now + WINDOW,
        "claim_delay": 3600,
        "claims_duration": 3600,
    }


@pytest.mark.skipif(not os.environ.get("RECOUNT_EXCLUSION_URL"), reason="needs a public exclusion record URL")
def test_fee_profile_all_writes(gl_client, accounts):
    project, claimant, idle = accounts[0], accounts[1], accounts[2]
    for acct in (project, claimant, idle):
        gl_client.fund_account(acct.address, 2 * GEN)

    contract = get_contract_factory("Recount").deploy(
        args=[], account=project, fees=_fees(gl_client.estimate_transaction_fees()), wait_until="finalized")

    def estimate(who, method, args, value):
        # Studio's simulator fails on nondet writes with -32603 Internal error at times (studio-dev,
        # 2026-11-26: every adjudicate simulation failed). The profile is measured from the receipts,
        # so the quote only has to be large enough: fall back to the network's generic preset.
        options = transfer_options(gl_client, who.address) if method in PAYS else None
        try:
            return gl_client.estimate_transaction_fees_for_write(
                address=contract.address, function_name=method, account=who, args=args, value=value,
                options=options)
        except Exception as e:
            # For adjudicate, "execution failed" can be a [TRANSIENT] source outage: let the real
            # transaction (and its retry) decide. Any other failed simulation is a real error.
            if "Internal error" not in str(e) and not (method == "adjudicate" and "execution failed" in str(e)):
                raise
            return gl_client.estimate_transaction_fees(options)

    def send(who, method, args, value=0, attempts=4):
        # A [TRANSIENT] failure (e.g. an explorer answering 429 to validators) changes nothing
        # and is meant to be retried: do what a user would and try again after a pause.
        for attempt in range(attempts):
            est = estimate(who, method, args, value)
            receipt = getattr(contract.connect(who), method)(args=args).transact(
                value=value, fees=_fees(est), wait_until="finalized")
            if tx_execution_succeeded(receipt):
                return receipt
            reason = _failure(receipt)
            if not reason.startswith("[TRANSIENT]") or attempt == attempts - 1:
                raise AssertionError(f"{method} failed: {reason}")
            time.sleep(90)

    url = os.environ["RECOUNT_EXCLUSION_URL"]
    now = contract.get_time(args=[]).call()
    send(project, "open_round", [json.dumps(_round(now, url, "payout"))], value=GEN // 5)     # round 1
    send(project, "open_round", [json.dumps(_round(now, url, "registry"))])                  # round 2

    send(claimant, "file_appeal", [2, "active", "I used Polygon before the snapshot."], value=GEN // 100)
    send(idle, "file_appeal", [1, "active", "Filed and never decided."], value=GEN // 100)
    aid = contract.get_appeal_of(args=[2, claimant.address.lower()]).call()

    # Consensus makes several validators fetch at once, so public explorers rate-limit the burst (429).
    # Space the retries out until the window is nearly over, and never let that block the steps below.
    adjudicated, reason = False, ""
    while not adjudicated and contract.get_time(args=[]).call() < now + WINDOW - 300:
        try:
            send(claimant, "adjudicate", [aid], attempts=1)
            adjudicated = True
        except AssertionError as e:
            reason = str(e)
            if "[TRANSIENT]" not in reason:
                raise
            print("adjudicate deferred:", reason, flush=True)
            time.sleep(180)

    # Wait out the window on chain time, then seal and refund.
    end = now + WINDOW
    while (left := end - contract.get_time(args=[]).call()) >= 0:
        time.sleep(min(max(left, 20), 300))    # few polls: each one is a chance to hit a network drop
    send(idle, "seal_round", [2])
    unjudged = contract.get_appeal_of(args=[1, idle.address.lower()]).call()
    send(idle, "withdraw_unjudged", [unjudged])
    print("ADJUDICATED", adjudicated, flush=True)
    assert adjudicated, f"the profile understates adjudicate: it never completed ({reason})"
