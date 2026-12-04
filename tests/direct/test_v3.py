"""Recount v3: several providers per chain, and facts that do not depend on which one answered."""

import json

from conftest import (CONTRACT, GEN, T0_TS, SNAPSHOT, iso, warp, round_config, make_txs, mock_chain,
                      mock_judgment, mock_sources, file)

BLOCKSCOUT = r"eth\.blockscout\.com"
ROUTESCAN = r"api\.routescan\.io"
TWO_PROVIDERS = [{"chain": "ethereum", "snapshot_block": SNAPSHOT, "explorer_apis": [
    "https://eth.blockscout.com/api", "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"]}]


def _deploy(direct_vm, direct_deploy, direct_owner, **cfg):
    warp(direct_vm, iso(T0_TS))
    contract = direct_deploy(CONTRACT)
    warp(direct_vm, iso(T0_TS))
    direct_vm.sender = direct_owner
    direct_vm.value = 100 * GEN
    rid = contract.open_round(json.dumps(round_config(**cfg)))
    direct_vm.value = 0
    return contract, rid


def as_blockscout(txs):
    """Blockscout's shape, as measured: `to` often empty, gasUsed/methodId differ."""
    return [{**t, "to": "", "gasUsed": "4918", "methodId": "0x"} for t in txs]


def as_routescan(txs):
    """Routescan's shape, as measured: `to` filled, and isError contradicting Blockscout."""
    return [{**t, "to": t.get("to") or "0x808fbf2d0774ff976e3409e65c8c906a1564bd3f", "gasUsed": "25918",
             "methodId": "0x5b620186", "isError": "1", "txreceipt_status": "0"} for t in txs]


# ------------------------------------------------------------------ provider-stable facts

def test_facts_identical_from_both_provider_shapes(direct_vm, direct_deploy, direct_owner, direct_alice):
    """The core v3 property: honest validators reading different providers compute the same facts."""
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, sources=TWO_PROVIDERS, min_tx_count=0)
    aid = file(direct_vm, contract, direct_alice, rid)
    me = contract.get_appeal(aid)["claimant"].lower()
    txs = make_txs(me, ["2024-01", "2024-02", "2024-03"])

    mock_sources(direct_vm, txs=as_blockscout(txs))
    mock_judgment(direct_vm, True, "base")
    contract.adjudicate(aid)
    leader = contract.get_appeal(aid)
    assert leader["providers"] == {"ethereum": "eth.blockscout.com"}

    # Replay the validator against the other provider, with Blockscout rate-limited.
    direct_vm.clear_mocks()
    mock_sources(direct_vm, explorer_status=429, explorer_body={})
    mock_chain(direct_vm, ROUTESCAN, as_routescan(txs))
    mock_judgment(direct_vm, True, "base")
    assert direct_vm.run_validator() is True


def test_validator_still_disagrees_when_providers_differ_on_stable_data(direct_vm, direct_deploy, direct_owner, direct_alice):
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, sources=TWO_PROVIDERS, min_tx_count=0)
    aid = file(direct_vm, contract, direct_alice, rid)
    txs = make_txs(contract.get_appeal(aid)["claimant"].lower(), ["2024-01", "2024-02", "2024-03"])
    mock_sources(direct_vm, txs=txs)
    mock_judgment(direct_vm, True, "base")
    contract.adjudicate(aid)

    direct_vm.clear_mocks()
    mock_sources(direct_vm, explorer_status=503, explorer_body={})
    mock_chain(direct_vm, ROUTESCAN, txs[:-1])         # a lagging index: one tx missing
    mock_judgment(direct_vm, True, "base")
    assert direct_vm.run_validator() is False           # a stall, never a wrong verdict


def test_v3_facts_ignore_to_and_is_error(direct_vm, direct_deploy, direct_owner, direct_alice):
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, min_tx_count=0)
    aid = file(direct_vm, contract, direct_alice, rid)
    me = contract.get_appeal(aid)["claimant"].lower()
    txs = make_txs(me, ["2024-01", "2024-02"])
    txs.append({**txs[1], "hash": "0xcc", "blockNumber": "300", "to": "", "contractAddress": "0x" + "ab" * 20})
    mock_sources(direct_vm, txs=as_routescan(txs))
    mock_judgment(direct_vm, False)
    contract.adjudicate(aid)
    f = contract.get_appeal(aid)["evidence"]["facts"]["total"]
    assert f["contract_creations"] == 1 and f["sent_count"] == 3 and f["received_count"] == 1
    assert "failed_count" not in f and "distinct_counterparties" not in f


# ------------------------------------------------------------------ fallback

def test_falls_back_on_rate_limit_and_records_the_provider(direct_vm, direct_deploy, direct_owner, direct_alice):
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, sources=TWO_PROVIDERS, min_tx_count=0)
    aid = file(direct_vm, contract, direct_alice, rid)
    mock_sources(direct_vm, explorer_status=429, explorer_body={})
    mock_chain(direct_vm, ROUTESCAN, make_txs(contract.get_appeal(aid)["claimant"].lower(), ["2024-01"]))
    mock_judgment(direct_vm, False)
    contract.adjudicate(aid)
    a = contract.get_appeal(aid)
    assert a["status"] == "REJECTED"
    assert a["providers"] == {"ethereum": "api.routescan.io"}


def test_falls_back_on_provider_404(direct_vm, direct_deploy, direct_owner, direct_alice):
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, sources=TWO_PROVIDERS)
    aid = file(direct_vm, contract, direct_alice, rid)
    mock_sources(direct_vm, explorer_status=404, explorer_body={})
    mock_chain(direct_vm, ROUTESCAN, [])
    contract.adjudicate(aid)
    assert contract.get_appeal(aid)["outcome_code"] == "min_tx_count"


def test_every_provider_failing_is_transient_and_names_each(direct_vm, direct_deploy, direct_owner, direct_alice):
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, sources=TWO_PROVIDERS)
    aid = file(direct_vm, contract, direct_alice, rid)
    mock_sources(direct_vm, explorer_status=429, explorer_body={})
    mock_chain(direct_vm, ROUTESCAN, status=503, body={})
    with direct_vm.expect_revert("[TRANSIENT] explorer ethereum: every provider failed "
                                 "(eth.blockscout.com: returned 429; api.routescan.io: returned 503)"):
        contract.adjudicate(aid)
    assert contract.get_appeal(aid)["status"] == "FILED"


# ------------------------------------------------------------------ truncation

def test_full_page_drops_its_last_block(direct_vm, direct_deploy, direct_owner, direct_alice):
    """Providers may order one block's txs differently; a page cut mid-block must not change facts."""
    contract, rid = _deploy(direct_vm, direct_deploy, direct_owner, max_txs=4, min_tx_count=0)
    aid = file(direct_vm, contract, direct_alice, rid)
    me = contract.get_appeal(aid)["claimant"].lower()
    base = make_txs(me, ["2024-01", "2024-02"])                           # blocks 100, 200, 201
    tail = {**base[-1], "blockNumber": "500", "timeStamp": base[-1]["timeStamp"]}
    page = base + [{**tail, "hash": "0xd1"}]                              # 4 rows: a full page ending in block 500
    mock_sources(direct_vm, txs=page)
    mock_judgment(direct_vm, False)
    contract.adjudicate(aid)
    f = contract.get_appeal(aid)["evidence"]["facts"]["total"]
    assert f["truncated"] is True
    assert f["tx_count"] == 3                                             # block 500 dropped

    # The other provider returns a different tx from block 500 at the cut: same facts.
    direct_vm.clear_mocks()
    mock_sources(direct_vm, txs=base + [{**tail, "hash": "0xd2"}])
    mock_judgment(direct_vm, False)
    assert direct_vm.run_validator() is True


# ------------------------------------------------------------------ config

def test_config_validation_for_providers(direct_vm, direct_deploy, direct_owner):
    warp(direct_vm, iso(T0_TS))
    contract = direct_deploy(CONTRACT)
    warp(direct_vm, iso(T0_TS))
    direct_vm.sender = direct_owner
    bad = [
        ([{"chain": "eth", "snapshot_block": 1, "explorer_apis": []}], "explorer_apis: 1-3"),
        ([{"chain": "eth", "snapshot_block": 1, "explorer_apis": ["https://a.x/api"] * 2}], "duplicate provider URL"),
        ([{"chain": "eth", "snapshot_block": 1, "explorer_apis": [f"https://{i}.x/api" for i in range(4)]}], "explorer_apis: 1-3"),
        ([{"chain": "eth", "snapshot_block": 1, "explorer_apis": ["http://a.x/api"]}], "must be https"),
    ]
    for sources, msg in bad:
        direct_vm.value = GEN
        with direct_vm.expect_revert(msg):
            contract.open_round(json.dumps(round_config(sources=sources)))
    direct_vm.value = GEN
    rid = contract.open_round(json.dumps(round_config()))        # v2 shape: one explorer_api
    direct_vm.value = 0
    assert contract.get_round(rid)["sources"][0]["explorer_apis"] == ["https://eth.blockscout.com/api"]
