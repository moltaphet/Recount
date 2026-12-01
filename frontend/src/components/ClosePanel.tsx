import { useState } from "react";
import type { Round, Stage, Wallet } from "../lib/genlayer";
import { explain, write } from "../lib/genlayer";
import { gen } from "../lib/format";

/** Only the project sees this, once claims are over: take back what the round did not pay out. */
export default function ClosePanel({ round, now, wallet, onChanged }: {
  round: Round; now: number; wallet: Wallet | null; onChanged: () => Promise<void>;
}) {
  const [stage, setStage] = useState<Stage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isProject = wallet?.address.toLowerCase() === round.project.toLowerCase();
  if (!wallet || !isProject || round.closed || now < round.claims_end) return null;
  const left = round.reserve - round.paid_out;

  async function close() {
    if (!wallet) return;
    setError(null);
    try {
      const res = await write(wallet, "close_round", [round.id], 0n, setStage);
      if (!res.ok) setError(res.error ?? "The round was not closed.");
      await onChanged();
    } catch (e) {
      setError(explain(e));
    } finally {
      setStage(null);
    }
  }

  return (
    <section aria-labelledby="close-title">
      <h2 id="close-title">Close this round</h2>
      <p className="muted">Claims are over. Closing returns {gen(left, 4)} to your wallet. Bonds that belong to claimants stay claimable.</p>
      <button className="btn btn-primary" disabled={stage !== null} onClick={close}>{stage ? "Closing…" : "Close the round"}</button>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
