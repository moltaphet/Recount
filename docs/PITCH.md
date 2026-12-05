# Recount: the pitch

**One line:** an appeals court for airdrops. Wrongly excluded wallets ask for a recount, and GenLayer validators decide against the project's own published rules.

## The problem

Every airdrop runs a sybil filter, and every filter has false positives. The people it wrongly cuts are often the project's most engaged users, and they find out with no reason and no recourse. Projects can't fix this by hand: reviewing thousands of appeals costs more than the airdrop's goodwill is worth, and any decision they make about their own exclusions looks self-serving.

## The solution

The project publishes its rules once and fixes where the evidence comes from: which chains, up to which block, and its own record of why each wallet was cut. Excluded users appeal with a statement and a small bond. Every GenLayer validator then does the same work on its own:

- fetches the wallet's history;
- computes the same facts;
- asks an LLM whether those facts meet the rules.

A verdict exists only when validators agree, and it settles one of two ways:

- **Payout rounds** pay approved wallets in GEN from a reserve the project locked up front.
- **Registry rounds** seal a Merkle root that any EVM chain can verify, so the project pays its own token with a standard distributor.

## Why only GenLayer can do this

| Option | Why it fails |
|---|---|
| Project reviews appeals itself | Slow, expensive, and the judge is the defendant |
| A deterministic smart contract | Can't read "active in 3 different months" or "funded organically" |
| One AI model behind an API | One operator, one opinion, nothing to verify |
| **GenLayer** | Many validators fetch the web, reason in natural language, and must agree. The verdict is on-chain with its reasons. |

## What makes it credible

- **Facts are exact, judgment is bounded.** Validators must produce identical facts before their decisions are even compared. The LLM interprets those facts; it never invents them.
- **No claimant links, no injection.**
  - Evidence comes only from sources the round fixed.
  - The user's statement is quoted as data.
  - A prompt-injection attempt in the integration tests was rejected under real consensus.
- **Failures don't become verdicts.** A rate limit or an outage is a retry, never a rejection. This came from measurement: Studio's shared egress gets rate-limited by explorers. v3 therefore uses only fields every explorer reports the same way, with up to three fallback explorers per chain.
- **Fair money.**
  - Nothing pays before decisions close.
  - An oversubscribed reserve pays pro rata.
  - Bonds of unjudged appeals come back.
  - The project recovers only what nobody can claim.

## Status

- Live at [moltaphet.github.io/Recount](https://moltaphet.github.io/Recount/) on GenLayer Studio. v2 is also deployed on Testnet Bradbury.
- 64 direct tests, plus integration tests with real validator consensus.
- GEN payouts verified end to end with exact balances.
- Every write is priced with Consensus v0.6 fees, and the costs were measured on Studio.

## Who it is for

- **Projects running airdrops** that want a credible, cheap appeal process instead of a support backlog.
- **Users** who were cut by mistake and want a fair hearing with a public answer.
- **Ecosystems** that want airdrop disputes settled by rules rather than by whoever is loudest.

## What's next

- Per-project dashboards with appeal volume and approval rate by rule.
- More evidence sources: bridges, GitHub, Farcaster.
- A drop-in "Appeal on Recount" link for airdrop checker pages.
