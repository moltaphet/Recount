# Recount v3: evidence that survives unreliable explorers

Status: **implemented in `contracts/recount.py` (2026-12-03), not deployed.** The deployed v2 contracts and the live site are unchanged. §3.3's "different providers, same facts" and the fallback are covered by direct tests (`tests/direct/test_v3.py`, using the field shapes measured in §2) and by the real-consensus run in §8.

## 1. The problem, measured

v2 fetches each chain's history from one public explorer. Every validator fetches it independently, which is the point of consensus, but it means each appeal sends a burst of identical requests to the same host. On 2026-12-01, real `adjudicate` transactions on studio-dev were stopped by the explorer, not by the contract:

| Explorer | Result in real consensus |
|---|---|
| eth.blockscout.com | 429 on 4 of 4 attempts in one run, passed in others |
| explorer.optimism.io | 429 |
| arbitrum.blockscout.com, zksync.blockscout.com | 429 (twice each, spaced 3 min apart) |
| base.blockscout.com | 503 on every attempt that day |

**Measured cause (2026-12-02, `scripts/burst_experiment.py`).** Twelve real `adjudicate` transactions on studio-dev against eth.blockscout.com, alternating leader-only (one fetch) and full consensus (every node fetches), next to plain requests from a developer machine at the same time:

| From | Fetches per trial | Succeeded |
|---|---|---|
| Developer machine | 1 | 8 / 8 |
| Studio, leader only | 1 | 2 / 6 |
| Studio, full consensus | every node | 1 / 6 |

A single fetch from Studio fails about as often as a full burst, while the same explorer serves other clients fine. The explorer is rate-limiting **Studio's outbound address**, which every app on Studio shares, not Recount's per-appeal burst. Six pairs is a small sample, but the leader-only result alone rules out the burst as the main cause. The earlier 3/3 from single simulations was probably luck of timing or a different egress path; it should not be relied on.

What this does not tell us: Testnet validators are independent machines with their own addresses, so they may not hit this limit at all. One Bradbury `adjudicate` (2026-12-01) fetched successfully; one sample proves little.

v2 is safe under this: a source failure is `[TRANSIENT]`, validators agree, nothing changes and the appeal stays open. The cost is liveness. A verdict can be delayed indefinitely, and the live demo round 1 (ethereum + base) could not be decided at all.

## 2. Why "just add a fallback URL" is not enough

Fallbacks only help if two providers produce the **same facts**, because validators compare facts exactly. Measured on 2026-12-02, Ethereum at block 20,000,000, three addresses, 1,156 transactions, eth.blockscout.com vs Routescan's Etherscan-compatible API:

| Field | Agrees across providers |
|---|---|
| set of tx hashes, `blockNumber`, `timeStamp`, `from`, `value`, `nonce`, `contractAddress`, `input` | yes, all 1,156 |
| `to` | no: 307 differ (Blockscout often returns empty) |
| `gasUsed`, `methodId` | no: 254 and 306 differ |
| `isError`, `txreceipt_status` | **no: 2 transactions where the providers contradict each other** |

v2 derives `incoming_count`, `distinct_counterparties`, `first_funder` and `failed_count` from `to` and `isError`. With two providers, those facts would differ between honest validators and every appeal would stall in disagreement. So v3 has to change **what** it measures before it can change **where** it measures.

Provider coverage today (checked from this machine, not from validators):

| Chain | Candidates found | Independent? |
|---|---|---|
| ethereum | eth.blockscout.com, Routescan | yes, different operators |
| optimism | explorer.optimism.io, optimism.blockscout.com | identical data; possibly the same backend, so possibly the same rate limit |
| base, arbitrum, polygon, zksync | one Blockscout instance each | no second keyless provider found (Routescan: "chain not supported" at the URL tried) |

## 3. Design

### 3.1 Provider-robust facts (contract change, needed regardless)

Compute facts only from fields that agreed across providers:

| v3 fact | Derived from | Replaces |
|---|---|---|
| `tx_count`, `first_tx_date`, `last_tx_date`, `active_days`, `active_months` | hashes, `timeStamp` | same as v2 |
| `sent_count` | `from == address` | `outgoing_count` |
| `received_count` | `from != address` (txlist only returns txs involving the address) | `incoming_count` (used `to`) |
| `distinct_senders` | distinct `from` among received txs | `distinct_counterparties` (used `to`) |
| `first_funder` | first received tx with `value > 0`, its `from` | same idea, no longer reads `to` |
| `contract_creations` | `from == address` and `contractAddress != ""` | used `to == ""` |
| (dropped) | | `failed_count`: `isError` is unreliable across providers |

Prompt wording and the frontend facts grid change to match. Criteria that need "which contracts did this wallet call" can no longer be judged from facts; that is a real loss, and it is documented in the round form.

### 3.2 Several providers per chain, tried in order

Config, per chain: `{"chain": "ethereum", "explorer_apis": ["https://…", "https://…"], "snapshot_block": N}`, up to 3 URLs, all https, fixed when the round opens (the project chooses; claimants cannot).

Inside the nondet block, each node (leader and validators alike):

1. Tries the providers in the order the project listed them.
2. On `[TRANSIENT]` (401/403/408/429/5xx, unreachable) or a provider-specific `[EXTERNAL]` (400/404/410), moves to the next one.
3. Fails `[TRANSIENT]` only if every provider failed, as v2 does today.

Because the limit sits on Studio's shared address (§1), what helps is a provider whose quota is **separate** from the one that is exhausted, not spreading one appeal's requests. An earlier draft started each node at a random provider to spread a burst; the measurement removed the reason for it, and a fixed order is easier to reason about. Retrying the same provider after a pause is also dropped: the quota is consumed by other Studio apps too, so waiting inside a transaction buys little.

### 3.3 What validators compare

Unchanged rule, sharper input: the exclusion record and the facts must be exactly equal, then the LLM decision fields must match. Which provider a node used is **not** part of the compared evidence. The leader's provider per chain is stored next to the verdict for transparency only.

A validator that reaches a provider whose data differs from the leader's disagrees. That is the safe outcome: a stall and rotation, never a wrong verdict. A leader cannot steer the result by choosing a provider: every provider comes from the round's own list, and validators check against providers they picked themselves.

### 3.4 Truncation at page boundaries

v2 caps each fetch at `max_txs` transactions, sorted ascending. When the cap falls in the middle of a block, two providers may order that block's transactions differently and return different sets. v3 drops the last, possibly partial, block of a truncated page before computing facts, and reports `truncated: true`. Both providers then see the same complete blocks.

### 3.5 Snapshot governance

hub.snapshot.org is the only provider found. It gets the same retry treatment but has no fallback. Rounds that use governance evidence accept that risk, and the form says so.

## 4. Failure points

| Failure | Effect in v3 | Mitigation |
|---|---|---|
| Providers disagree on stable fields (lagging index, missing txs) | Validators disagree, rotation, possibly UNDETERMINED. Never a wrong verdict | Recommend snapshot blocks at least a week old; surface "sources disagree" in the UI |
| All providers rate-limit | `[TRANSIENT]`, same as v2 | Fewer requests per node (§3.2), retry later |
| Every provider limits Studio's address too | `[TRANSIENT]` on Studio, as in v2 | Only providers with separate quotas help; measured per provider (§7, step 2) |
| Only one provider exists for a chain | No improvement for that chain | Form warns; ethereum and possibly optimism benefit today |
| Optimism's two hostnames share one backend | Same rate limit, no real fallback | Measure; do not count them as independent until shown |
| A provider returns wrong data for one tx | If it changes a fact, disagreement; if the field is excluded, no effect | §3.1 excludes the fields seen disagreeing |
| Losing `to`-based facts | Criteria about called contracts can't be judged | Documented; possible later source of verified call data |
| More fetches per node | Higher fee when the first provider fails | Re-measure the fee profile |
| Testnet behaves differently from Studio | v3's benefit may be large on Studio and small on testnets | Measure on Bradbury once a read RPC exists |
| Snapshot outage | Governance rounds stall | Governance stays optional |

## 5. Out of scope

- API keys for explorers: a key in round config would be public on-chain.
- A project-published activity file: stable, but it makes the project's own data the evidence, which is what Recount exists to avoid.
- Migrating v2 rounds: v3 is a new deployment; v2 rounds keep working on v2.

## 6. Changes by file

- `contracts/recount.py`: facts (§3.1), `explorer_apis` per chain and validation (§3.2), provider fallback in listed order, truncation rule (§3.4), provider recorded beside the verdict.
- `tests/direct/`: facts from both providers' real field shapes give identical results; fallback on 429/503/404; the truncation boundary; validator agrees when leader and validator used different providers with equal data, and disagrees when the data differs.
- `frontend/`: round form takes several URLs per chain, warns about single-provider chains, removes base until it answers validators; the facts grid uses the new names.

## 7. Plan, with go/no-go points

1. ~~Measure the burst~~ **Done 2026-12-02**: not the burst; the explorer limits Studio's shared address (§1). §3.2 now tries providers in order instead of spreading.
2. ~~Measure each candidate provider from Studio~~ **Done 2026-12-02** with `scripts/provider_survey.py` (leader-only adjudicate, interleaved, with a request from a developer machine as a control):

   | Provider | From Studio, 02:55 to 07:50 |
   |---|---|
   | eth.blockscout.com | 6 / 6 |
   | Routescan (Ethereum) | 6 / 6 |
   | explorer.optimism.io, optimism.blockscout.com | 5 / 5 each |
   | arbitrum, polygon, zksync (Blockscout) | 4 / 4 each |

   **Go:** Routescan is reachable from Studio, so a second Ethereum provider is usable. What the data also shows: the limit is **episodic**. The same eth.blockscout.com that passed 6 of 6 here failed 4 of 6 at 01:50 the same day, and other explorers failed for hours on 2026-12-01. None of these runs caught a bad window, so they do not yet show that Routescan stays up *while* Blockscout is limited, which is the case v3 exists for. Full-consensus trials were not repeated in these windows. base.blockscout.com was left out after failing every attempt on 2026-12-01.
3. **Implement and test** §3.1 to §3.4 in direct mode, using recorded real responses from both providers as fixtures.
4. **Integration** on studio-dev: two providers for ethereum; count verdicts reached vs `[TRANSIENT]` over at least 10 appeals, against v2 on the same days.
5. Deploy as a new contract, open new demo rounds, update the site.

## 8. Result under real consensus (2026-12-03)

`scripts/v3_consensus.py` on studio-dev, contract `0x834767761b603c36D65b493660399F6F5BB78185`, six full-consensus appeals at the same moments:

| Round | Providers | Decided | Provider the leader used |
|---|---|---|---|
| A | Blockscout, then Routescan | **3 / 3** | Blockscout once, **Routescan twice** |
| B | a provider that always fails, then Blockscout | 1 / 3 | Blockscout once |

At the two moments round A needed Routescan, round B had no working provider: both receipts read `[TRANSIENT] explorer ethereum: every provider failed (api.routescan.io: said chain not supported; eth.blockscout.com: returned 429)`, with validators in majority agreement. So the fallback decided appeals that v2 would have left open, during a real Blockscout rate-limit window, and validators reading through the fallback agreed with each other. Six appeals is a small sample; step 4's count over at least 10 appeals and several days is still open.

Not yet done: the fee profile was measured on v2 (one provider, no fallback); a fallback adds fetches, so v3's `adjudicate` can cost more. Integration tests and demo scripts still send the v2 `explorer_api` shape, which v3 accepts as a single provider.

## 9. Deployment and tests (2026-12-04)

- v3 demo contract on studio-dev: `0x4d6bf825Bc7C07fcf6Be1fb252f2913d797bB1Fd`, used by the live site (frontend/.env.production).
- Direct tests: 64 passed.
- Integration on studio-dev with real consensus (`gltest tests/integration --network studio_devnet`): 3 passed in 49 min, including adjudication over two chains with two providers each and the `providers` record.
- Browser: round pages list providers in order, a verdict shows which host answered, a round opened from the form carries `explorer_apis`, and a Studio rate limit shows a plain message. The live site has no console errors.
- Payout e2e (`scripts/payout_e2e.py`): deposits, an APPROVED verdict from real consensus, withdraw_unjudged and claim PASS with exact balances (two runs). In both, studio-dev dropped the connection during the `close_round` send (`SSLEOFError`, then `RemoteDisconnected`), so it was never sent. `send` now checks the chain after a dropped send and resends only if the call did not land.
- close_round e2e (`scripts/close_round_e2e.py`, contract `0x975dBD9D8e4792CF66ad8eFD5A124513281625E2`): a payout round with no appeals, closed after claims ended. PASS: `closed` true, `swept` equals the 0.2 GEN reserve, the contract balance is 0 and the reserve returned to the project.

## 10. Independent providers per chain (2026-12-08)

- Routescan's free API serves Ethereum (`evm/1`) only. For Optimism, Arbitrum, Polygon and zkSync it answers `chain not supported`. Etherscan and OKLink need API keys, which a contract cannot keep secret.
- So Ethereum is the only preset chain with two independent providers. Optimism's two hosts (explorer.optimism.io, optimism.blockscout.com) answered 429 at the same moment in live rounds, which fits one shared backend. Appeal #1 of the demo's round 1 stayed undecided for days for that reason; a later retry (scripts/decide_appeals.py) got an answer from explorer.optimism.io.
- The "Try it" demo round therefore uses Ethereum only, with both providers. Its first live case was answered by the second provider (api.routescan.io).
