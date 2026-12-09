<p align="center"><img src="docs/media/airdrop.gif" width="420" alt="The Recount airdrop: a parachute carries the reward crate; your coin rises, five validator lenses converge on it, and the verdict turns the straps green."></p>

<h1 align="center">Recount</h1>

<p align="center"><strong>An appeals court for airdrops, run by GenLayer validators.</strong><br>
Cut from an airdrop by mistake? Ask for a recount. Validators re-check your wallet against the project's own published rules, and agree on a verdict that either pays out or that any chain can verify.</p>

<p align="center"><a href="https://moltaphet.github.io/Recount/"><strong>Live demo</strong></a> · <a href="docs/PITCH.md">Pitch</a> · <a href="docs/ARCHITECTURE.md">Architecture</a> · <a href="docs/V3-DESIGN.md">Evidence design (v3)</a></p>

---

## The problem

Every large airdrop ships with a sybil filter, and every filter catches real users. They get excluded with no reason given and nobody to ask. The usual result is angry threads, a form nobody reads, and quiet fixes for whoever is loudest.

Projects don't refuse appeals out of malice. Reviewing thousands of claims by hand is slow and expensive, and it looks biased whichever way it goes.

## What Recount does

1. **A project opens a round.** It publishes its rules in plain English, a tier table, which chains count and up to which block, and a record of why each wallet was excluded. Then it either locks a GEN reserve or chooses to pay its own token from a Merkle root. The rules freeze when the round opens.
2. **An excluded wallet files an appeal.** It picks the rule it believes it meets, writes a short statement and posts a small bond. It submits **no links**: evidence comes only from the sources the round fixed.
3. **Validators decide.** Each GenLayer validator independently:
   - fetches the wallet's history from the round's block explorers;
   - fetches Snapshot governance votes and the project's exclusion record;
   - computes the same facts;
   - asks an LLM to judge them against the rules.

   The verdict stands only if they agree.
4. **The verdict pays.** In a payout round, approved wallets claim from the reserve, pro rata if it runs short. In a registry round, anyone seals a Merkle root in OpenZeppelin's format, and the project pays on its own chain with a standard distributor.

<table>
<tr>
<td width="50%"><img src="docs/media/home.jpg" alt="Home page: 'Cut from the airdrop by mistake? Ask for a recount.' with the 3D parachute"></td>
<td width="50%"><img src="docs/media/round.jpg" alt="A round page: Ethereum early users, season 1, with a 50.1 GEN reserve"></td>
</tr>
<tr>
<td><img src="docs/media/rules.jpg" alt="The frozen rules, tiers, evidence sources with fallback providers, and the schedule"></td>
<td><img src="docs/media/open-round.jpg" alt="The form a project uses to open a round"></td>
</tr>
</table>

### A real verdict

Recorded from a live appeal on Studio, in the "Try it" round. A brand-new wallet appeals under a rule that accepts new wallets unless the project's exclusion record ties them to farming. Each validator fetched the wallet's history and the project's record, and their LLMs weighed the exclusion reason against the rule. They agreed: eligible for the welcome tier, with reasons. The card also names the explorer that answered.

Try it yourself on the [live demo](https://moltaphet.github.io/Recount/) with a temporary account.

<table>
<tr>
<td width="62%"><img src="docs/media/verdict-hero.jpg" alt="After the verdict: your coin settles on the crate and the straps turn green"></td>
<td width="38%"><img src="docs/media/verdict.jpg" alt="The verdict card: Recounted, eligible for the welcome tier, with the validators' reasons, the exclusion record and the facts"></td>
</tr>
</table>

## Why it has to be GenLayer

The rules are written in natural language ("active in 3 different months", "funded organically, not by a farming cluster"), so a deterministic contract can't apply them. A project's own backend can't credibly judge its own exclusions either. GenLayer validators can fetch the web and use an LLM, yet still have to **agree**, so a verdict is neither the project's word nor one model's guess.

## How the verdict is made trustworthy

- **Facts are compared exactly; only the judgment is interpreted.**
  - Validators must match on every fact: transaction count, active months, distinct senders, first funder, governance votes and the exclusion record.
  - They must also agree on the decision: approved or not, which tier, and the outcome kind.
  - The LLM's reasons are recorded but never compared.
- **Provider-stable facts (v3).**
  - Facts use only fields every explorer reports the same way, such as hash, block, time, sender, value and contract creation.
  - Each chain lists up to three explorer APIs, tried in a fixed order. The one that answered is recorded and never compared.
  - This came from measuring the problem first: Blockscout rate-limits Studio's shared egress (see [V3-DESIGN](docs/V3-DESIGN.md)).
- **Errors are classified, never guessed.**
  - A 429 or 5xx is `[TRANSIENT]` and means try again later. It never becomes a rejection.
  - A rule-breaking request (a duplicate appeal, a closed window) is `[EXPECTED]`.
  - Malformed model output is `[LLM_ERROR]`, which forces another validator round.
- **Claimants can't steer the evidence.**
  - There are no claimant URLs.
  - The statement is quoted as data, and the tests include a prompt-injection attempt that validators rejected.
  - A hard gate rejects wallets below the round's minimums before any model is asked.
- **Money is safe by construction.**
  - Nothing pays out before decisions close.
  - Bonds of unjudged appeals come back.
  - When claims end, the project closes the round and takes back only what nobody can claim.
  - Every write carries Consensus v0.6 fees and counts as done only when it is `ACCEPTED`/`FINALIZED` **and** `FINISHED_WITH_RETURN`.

## Proof it works

| What | Where | Result |
|---|---|---|
| Live app (v3) | [moltaphet.github.io/Recount](https://moltaphet.github.io/Recount/) on GenLayer Studio (studio-dev), contract `0x4d6bf825Bc7C07fcf6Be1fb252f2913d797bB1Fd` | open rounds, file, decide, seal, claim, close |
| Testnet Bradbury (v2) | chain 4221, contract `0x76DF8D627AbEEe30bdA9EA40cA2Dbde6FaD2F11E` | 5 of 5 transactions accepted ([deployments/bradbury.json](deployments/bradbury.json)) |
| Direct tests | `tests/direct` (genlayer-test 0.30, GenVM v0.4 runner) | 64 passed |
| Integration, real consensus | `tests/integration` on Studio | 3 passed: two chains with two providers each, plus Snapshot, and a prompt-injection attempt rejected |
| GEN payouts end to end | `scripts/payout_e2e.py`, `scripts/close_round_e2e.py` | deposits, unjudged-bond refund, claim and `close_round` match balances to the wei on v3 |
| Measured fees | [frontend/fee-profile.json](frontend/fee-profile.json) | every write profiled on Studio with real consensus (measured on v2) |

## Run it

```bash
# contract tests (no network)
GENVM_VERSION=v0.6.0-rc14 python -m pytest tests/direct

# deploy a demo to Studio and point the frontend at it
python scripts/deploy_demo.py studio-dev
python scripts/open_demo_round.py      # adds the "Try it" round the AI must judge
cd frontend && npm install && npm run dev
```

Integration tests with real consensus (several minutes):

```bash
RECOUNT_EXCLUSION_URL='https://raw.githubusercontent.com/moltaphet/Recount/main/fixtures/exclusion.json?a={address}' \
  gltest tests/integration -v -s --network studio_devnet --default-wait-interval 8000
```

The README media is recorded from the running app by [scripts/showcase](scripts/showcase/capture.mjs) with the installed Chrome: `gif` steps the 3D scene on a fixed clock, `pages` takes the screenshots, and `case` files a real appeal and waits for the validators.

## Stack

- **Contract:** [contracts/recount.py](contracts/recount.py), a GenLayer Intelligent Contract (Python) on the GenVM v0.4 runner. It uses `gl.vm.run_nondet` with a comparative validator, web fetches and an LLM judge.
- **Frontend:** Vite + React with genlayer-js 2.0.0, three.js through react-three-fiber for the airdrop scene, and viem for Merkle proofs. It is deployed to GitHub Pages by Actions.
- **Tooling:** genlayer-py 0.19, genlayer-test 0.30 and the GenLayer CLI 0.40, built against Studio v0.123 and Consensus v0.6 fees.

## Docs

- [docs/PITCH.md](docs/PITCH.md): the one-page pitch.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): lifecycle, state machine, consensus sequence, money flow and storage.
- [docs/REVIEW.md](docs/REVIEW.md): the design review that reshaped the first sketch.
- [docs/V3-DESIGN.md](docs/V3-DESIGN.md): measuring explorer rate limits, and the provider-stable evidence that followed.
- [docs/ORIGINAL-SKETCH.md](docs/ORIGINAL-SKETCH.md): the idea as first written.
