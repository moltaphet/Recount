// GenLayer access for Recount (genlayer-js 2.0.0, Consensus v0.6).
//
// Rules this file follows (genlayer-dev skills / Studio v0.123 announcement):
// - every write carries fees from estimateTransactionFeesForWrite;
// - a transaction counts as done only when isSuccessful(tx): status
//   ACCEPTED/FINALIZED and execution FINISHED_WITH_RETURN;
// - time comes from the contract's get_time() view, never the local clock.

import { createAccount, createClient, encodeExternalMessageFeeParams, generatePrivateKey, isSuccessful } from "genlayer-js";
import { studioDevnet, studionet } from "genlayer-js/chains";

export const CONTRACT = import.meta.env.VITE_RECOUNT_ADDRESS as `0x${string}`;
export const GEN = 10n ** 18n;
export const NETWORK = (import.meta.env.VITE_RECOUNT_NETWORK as string) === "studio-dev" ? "studio-dev" : "studionet";
const CHAIN = NETWORK === "studio-dev" ? studioDevnet : studionet;
export const EXPLORER = NETWORK === "studio-dev" ? "https://explorer-studio-dev.genlayer.com" : "https://explorer-studio.genlayer.com";

const BURNER_KEY = "recount.burnerKey";

type Client = ReturnType<typeof createClient>;
export type WalletKind = "metamask" | "temporary";

export interface Wallet {
  kind: WalletKind;
  address: `0x${string}`;
  client: Client;
}

// A read-only client with a throwaway account (readContract wants one).
const reader = createClient({ chain: CHAIN, account: createAccount(generatePrivateKey()) });

declare global {
  interface Window {
    ethereum?: { request: (args: { method: string; params?: unknown[] }) => Promise<unknown> };
  }
}

export function hasInjectedWallet(): boolean {
  return typeof window !== "undefined" && !!window.ethereum;
}

export async function connectMetaMask(): Promise<Wallet> {
  if (!window.ethereum) throw new Error("No browser wallet found. Install MetaMask or use a temporary account.");
  const accounts = (await window.ethereum.request({ method: "eth_requestAccounts" })) as string[];
  const address = accounts[0] as `0x${string}`;
  const client = createClient({ chain: CHAIN, account: address, provider: window.ethereum as never });
  await client.connect(NETWORK === "studio-dev" ? "studioDevnet" as never : "studionet");
  return { kind: "metamask", address, client };
}

export function openTemporaryAccount(): Wallet {
  let key = localStorage.getItem(BURNER_KEY) as `0x${string}` | null;
  if (!key) {
    key = generatePrivateKey();
    localStorage.setItem(BURNER_KEY, key);
  }
  const account = createAccount(key);
  return { kind: "temporary", address: account.address, client: createClient({ chain: CHAIN, account }) };
}

export function forgetTemporaryAccount(): void {
  localStorage.removeItem(BURNER_KEY);
}

// ---------------------------------------------------------------- reads

async function read<T>(functionName: string, args: unknown[] = []): Promise<T> {
  return (await reader.readContract({
    address: CONTRACT,
    functionName,
    args: args as never,
  })) as T;
}

export interface Tier { id: string; amount: string; description: string }
export interface Criterion { id: string; text: string }
export interface Source { chain: string; explorer_apis: string[]; snapshot_block: number }
export type Mode = "payout" | "registry";
export interface Round {
  id: number; title: string; mode: Mode; project: string; criteria: Criterion[]; tiers: Tier[];
  sources: Source[]; governance_time: number; exclusion_url: string; filing_bond: bigint;
  filing_ends: number; adjudication_ends: number; claims_start: number; claims_end: number;
  reserve: bigint; bonds_held: bigint; total_awarded: bigint; paid_out: bigint; closed: boolean;
  merkle_root: string; merkle_leaves: number; appeal_count: number; min_tx_count: number; min_active_months: number;
}
export interface RoundSummary {
  id: number; title: string; mode: Mode; reserve: bigint; filing_ends: number; adjudication_ends: number;
  appeal_count: number; sealed: boolean; chains: string[];
}
export interface Facts {
  tx_count: number; truncated: boolean; contract_creations: number; first_tx_date: string; last_tx_date: string;
  active_days: number; active_months: number; first_funder: string;
  // v3: provider-stable (docs/V3-DESIGN.md §3.1)
  sent_count?: number; received_count?: number; distinct_senders?: number;
  // v2 rounds still on the older contract
  distinct_counterparties?: number;
}
export interface Governance { votes: number; spaces: number; first_vote_date: string; last_vote_date: string }
export interface Evidence {
  exclusion: { allocation: number; reason: string };
  facts: { chains: Record<string, Facts>; total: Facts; governance?: Governance } | Record<string, never>;
}
export interface Appeal {
  id: number; round_id: number; claimant: string; criterion_id: string; statement: string;
  bond: bigint; status: "FILED" | "APPROVED" | "REJECTED" | "REFUNDED" | "CLAIMED";
  outcome_kind: string; outcome_code: string; tier: string; award: bigint; payout: bigint;
  evidence: Evidence | null; reasons: string[]; filed_at: number;
  providers?: Record<string, string>; // v3: which provider the leader reached, per chain
}

// Calldata maps come back as Map in genlayer-js; normalise to plain objects.
function plain(value: unknown): unknown {
  if (value instanceof Map) return Object.fromEntries([...value.entries()].map(([k, v]) => [k, plain(v)]));
  if (Array.isArray(value)) return value.map(plain);
  return value;
}
const big = (v: unknown) => (typeof v === "bigint" ? v : BigInt(String(v ?? 0)));
const num = (v: unknown) => Number(v ?? 0);

export async function getTime(): Promise<number> {
  return num(await read("get_time"));
}

export async function getRound(id: number): Promise<Round> {
  const r = plain(await read("get_round", [id])) as Record<string, unknown>;
  return {
    ...(r as unknown as Round),
    id: num(r.id), governance_time: num(r.governance_time), filing_bond: big(r.filing_bond),
    filing_ends: num(r.filing_ends), adjudication_ends: num(r.adjudication_ends),
    claims_start: num(r.claims_start), claims_end: num(r.claims_end),
    reserve: big(r.reserve), bonds_held: big(r.bonds_held), total_awarded: big(r.total_awarded),
    paid_out: big(r.paid_out), appeal_count: num(r.appeal_count), min_tx_count: num(r.min_tx_count),
    min_active_months: num(r.min_active_months), merkle_leaves: num(r.merkle_leaves),
    sources: ((r.sources as Record<string, unknown>[]) ?? []).map((s) => ({
      chain: String(s.chain), snapshot_block: num(s.snapshot_block),
      // v3 lists several providers; v2 rounds have a single explorer_api.
      explorer_apis: Array.isArray(s.explorer_apis) ? (s.explorer_apis as unknown[]).map(String) : [String(s.explorer_api)],
    })),
  };
}

export async function roundCount(): Promise<number> {
  return num(await read("round_count"));
}

export async function listRounds(offset = 0, limit = 50): Promise<RoundSummary[]> {
  const rows = plain(await read("list_rounds", [offset, limit])) as Record<string, unknown>[];
  return rows.map((r) => ({
    id: num(r.id), title: String(r.title), mode: r.mode as Mode, reserve: big(r.reserve),
    filing_ends: num(r.filing_ends), adjudication_ends: num(r.adjudication_ends),
    appeal_count: num(r.appeal_count), sealed: Boolean(r.sealed), chains: (r.chains as string[]) ?? [],
  }));
}

export async function approvedLeaves(id: number): Promise<{ address: `0x${string}`; amount: bigint }[]> {
  const rows = plain(await read("approved_leaves", [id])) as Record<string, unknown>[];
  return rows.map((r) => ({ address: String(r.address) as `0x${string}`, amount: big(r.amount) }));
}

export async function getAppeal(id: number): Promise<Appeal> {
  const a = plain(await read("get_appeal", [id])) as Record<string, unknown>;
  return {
    ...(a as unknown as Appeal),
    id: num(a.id), round_id: num(a.round_id), bond: big(a.bond), award: big(a.award),
    payout: big(a.payout), filed_at: num(a.filed_at),
  };
}

export async function getAppealOf(address: string, id: number): Promise<number> {
  return num(await read("get_appeal_of", [id, address.toLowerCase()]));
}

export async function listAppeals(id: number): Promise<Appeal[]> {
  const ids = (plain(await read("list_appeals", [id, 0, 100])) as unknown[]).map(num);
  return Promise.all(ids.map(getAppeal));
}

export async function previewPayout(appealId: number): Promise<bigint> {
  return big(await read("preview_payout", [appealId]));
}

export async function getBalance(address: string): Promise<bigint> {
  return (await reader.getBalance({ address: address as `0x${string}` })) as bigint;
}

// ---------------------------------------------------------------- writes

export type Stage = "estimating" | "signing" | "deciding" | "done";

export interface WriteResult {
  ok: boolean;
  hash: string;
  feeQuoted: bigint;
  error?: string;
}

// These methods send GEN with Account.emit_transfer: an external message paid from the
// transaction's message budget. Without an allocation the VM stops with `fee below_minimum`.
// All three pay the caller. Unused budget is refunded.
const PAYS_CALLER = new Set(["withdraw_unjudged", "claim", "close_round"]);
const TRANSFER_GAS = 100_000n;

async function transferOptions(client: Client, recipient: `0x${string}`) {
  const { policy } = await client.estimateTransactionFees();
  const maxGasPrice = (BigInt(policy.receiptGasPrice) * 12n) / 10n; // 20% over the live price
  const budget = TRANSFER_GAS * maxGasPrice;
  return {
    totalMessageFees: budget,
    messageAllocations: [{
      messageType: 0, // External
      onAcceptance: false,
      recipient,
      budget,
      feeParams: encodeExternalMessageFeeParams({ gasLimit: TRANSFER_GAS, maxGasPrice }),
    }],
  };
}

export async function write(
  wallet: Wallet,
  functionName: string,
  args: unknown[],
  value: bigint,
  onStage: (s: Stage) => void,
): Promise<WriteResult> {
  onStage("estimating");
  const options = PAYS_CALLER.has(functionName) ? await transferOptions(wallet.client, wallet.address) : {};
  let estimate;
  try {
    // Best quote: Studio simulates this exact call and sizes the deposit for it.
    estimate = await wallet.client.estimateTransactionFeesForWrite({
      address: CONTRACT,
      functionName,
      args: args as never,
      value,
      ...(options as object),
    });
  } catch (err) {
    // Studio's simulator sometimes fails on nondeterministic writes with a server error
    // (-32603 "Internal error", seen on studio-dev 2026-11-26). Fall back to the network's
    // generic preset, as the CLI does: it is a larger deposit and the unused part is refunded.
    // Contract errors ([EXPECTED] ...) are not server errors and still stop the write.
    if (!/internal error|-32603/i.test(String(err))) throw err;
    estimate = await wallet.client.estimateTransactionFees(options as never);
  }
  onStage("signing");
  const hash = (await wallet.client.writeContract({
    address: CONTRACT,
    functionName,
    args: args as never,
    value,
    fees: {
      distribution: estimate.distribution,
      feeValue: estimate.feeValue,
      ...(estimate.messageAllocations ? { messageAllocations: estimate.messageAllocations } : {}),
    } as never,
  })) as string;
  onStage("deciding");
  const tx = await wallet.client.waitForTransactionReceipt({
    hash: hash as never,
    waitUntil: "decided",
    interval: 3000,
    retries: 100,
  });
  onStage("done");
  const ok = isSuccessful(tx);
  return { ok, hash, feeQuoted: estimate.feeValue, error: ok ? undefined : describeFailure(tx) };
}

const MARKER = /\[(EXPECTED|EXTERNAL|TRANSIENT|LLM_ERROR)\][^\u0000"]*/;

/** Find the contract's own error text in a receipt. The leader's result is a 1-byte tag plus the
 *  message, base64-encoded, nested somewhere under consensus_data; search rather than hard-code the path. */
function contractError(tx: unknown): string | null {
  const seen = new Set<unknown>();
  const stack: unknown[] = [tx];
  while (stack.length) {
    const v = stack.pop();
    if (v === null || typeof v !== "object" || seen.has(v)) {
      if (typeof v === "string") {
        const plainHit = v.match(MARKER);
        if (plainHit) return plainHit[0];
        if (v.length >= 8 && v.length < 4000 && /^[A-Za-z0-9+/=]+$/.test(v)) {
          try { const hit = atob(v).match(MARKER); if (hit) return hit[0]; } catch { /* not base64 */ }
        }
      }
      continue;
    }
    seen.add(v);
    for (const child of Object.values(v as Record<string, unknown>)) stack.push(child);
  }
  return null;
}

function describeFailure(tx: unknown): string {
  const t = tx as Record<string, unknown>;
  const status = String(t.statusName ?? t.status_name ?? "");
  if (status === "UNDETERMINED") return "Validators could not agree. Nothing changed; you can try again.";
  const err = contractError(tx);
  if (err?.startsWith("[TRANSIENT]")) {
    return `An evidence source was busy (${err.replace("[TRANSIENT] ", "")}). Validators agreed to stop without a verdict, so nothing changed and your appeal is still open. Try again in a minute.`;
  }
  if (err) return `The contract refused: ${err.replace(/^\[\w+\] /, "")}. Nothing changed.`;
  return "The network accepted the transaction, but the contract rejected it. Nothing changed.";
}

// Studio test networks fund accounts on request (sim_fundAccount). Test GEN only.
export async function addTestGen(address: string, amount = 2n * GEN): Promise<void> {
  await reader.request({ method: "sim_fundAccount", params: [address, Number(amount)] } as never);
}

/** Turn a simulation error into the contract's own message when possible. */
export function explain(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err);
  const m = text.match(/\[(EXPECTED|EXTERNAL|TRANSIENT|LLM_ERROR)\][^"\\]*/);
  if (m) return m[0];
  if (/user rejected|denied/i.test(text)) return "You cancelled the signature.";
  if (/rate limit|-32029|-32429|\b429\b/i.test(text)) {
    // Studio limits requests per IP (seen: 30 per minute, 500 per hour). The limit can hit while
    // waiting for a result, after the transaction was already sent, so don't invite a blind resend.
    return "GenLayer Studio is limiting requests from your connection right now. If your request was already sent, it will still be processed: wait a minute, then reload this page to see where it stands before trying again.";
  }
  return text.length > 220 ? text.slice(0, 220) + "…" : text;
}
