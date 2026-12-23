"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { getSetupStatus, type SetupStatus, type Provider } from "@/lib/setup";
import { startAnalysis } from "@/lib/api";
import { setAudience, type AudienceMode } from "@/lib/audience";
import { KeyForm } from "./KeyForm";
import { SetupChat, type ParsedReady } from "./SetupChat";

const ALL_PROVIDERS: Provider[] = ["anthropic", "ncbi", "alphagenome"];

export function SetupWizard({ initialStatus, onComplete }: { initialStatus: SetupStatus; onComplete: () => void }) {
  const router = useRouter();
  const [status, setStatus] = useState<SetupStatus>(initialStatus);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const refresh = async () => {
    try {
      setStatus(await getSetupStatus());
    } catch {
      /* ignore */
    }
  };

  // Refresh when window regains focus (in case user navigated to a key page and came back).
  useEffect(() => {
    const onFocus = () => void refresh();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  async function handleReady(ready: ParsedReady) {
    if (!ready.variant) return;
    setBusy(true);
    setErr(null);
    try {
      if (ready.mode) setAudience(ready.mode as AudienceMode);
      const v = { ...ready.variant, assembly: "GRCh38" as const };
      const { jobId } = await startAnalysis(v);
      router.push(`/analyze/${jobId}`);
    } catch (e: any) {
      setErr(e.message);
      setBusy(false);
    }
  }

  const anthropicReady = status.anthropic === "configured";

  return (
    <main className="max-w-[1180px] mx-auto px-6 md:px-10 pt-12 md:pt-16 pb-24">
      <header className="flex items-center justify-between mb-10">
        <div className="flex items-baseline gap-3">
          <span className="font-display text-2xl tracking-tightest font-semibold text-oxblood">HepVar</span>
          <span className="text-[13px] text-muted">setup</span>
        </div>
        <button onClick={onComplete} className="text-[14px] text-oxblood hover:underline">
          {status.ready ? "Continue to HepVar →" : "Continue without the AI explanation →"}
        </button>
      </header>

      <motion.section initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}>
        <h1 className="font-display text-[44px] md:text-[56px] leading-[1.0] tracking-tightest text-ink mb-3">
          Set up HepVar
        </h1>
        <p className="max-w-[64ch] text-[15px] leading-relaxed text-ink2">
          The evidence and the classification work without any key. The Anthropic key adds the written explanation and
          the chat. The other two are optional. Keys are saved in the <span className="font-mono">.env</span> file next to
          HepVar on this computer, and are sent only to the service they belong to.
        </p>
      </motion.section>

      <div className="grid lg:grid-cols-2 gap-5 mt-10 items-start">
        <div className="lg:sticky lg:top-4">
          <SetupChat enabled={anthropicReady} onReady={handleReady} />
          {busy && (
            <p className="mt-3 text-[12px] text-muted ">Starting the analysis…</p>
          )}
          {err && <p className="mt-3 text-[12px] text-coral">{err}</p>}
        </div>

        <div className="space-y-3">
          {ALL_PROVIDERS.map((p) => (
            <KeyForm key={p} provider={p} status={status[p]} onChange={refresh} />
          ))}
        </div>
      </div>
    </main>
  );
}
