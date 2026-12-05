// Dev-only page for scripts/showcase: the 3D scene alone, full window, with
// its phase and clock driven from outside through window.__scene.
import { useEffect, useState } from "react";
import AirdropScene, { type ScenePhase } from "./scene/AirdropScene";

export default function Capture() {
  const [phase, setPhase] = useState<ScenePhase>("idle");
  useEffect(() => {
    const w = window as unknown as { __setPhase?: (p: ScenePhase) => void };
    w.__setPhase = setPhase;
    return () => { delete w.__setPhase; };
  }, []);
  return <div style={{ position: "fixed", inset: 0 }}><AirdropScene phase={phase} capture /></div>;
}
