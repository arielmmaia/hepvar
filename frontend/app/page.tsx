"use client";
import { useEffect, useState } from "react";
import { VariantInput } from "@/components/VariantInput";
import { SetupWizard } from "@/components/SetupWizard";
import { getSetupStatus, type SetupStatus } from "@/lib/setup";

export default function Home() {
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showSetup, setShowSetup] = useState(false);

  async function load() {
    setError(null);
    try {
      const s = await getSetupStatus();
      setStatus(s);
      setShowSetup(!s.ready);
    } catch (e: any) {
      setError(e.message);
    }
  }
  useEffect(() => { void load(); }, []);

  if (!status) {
    return (
      <main className="max-w-[640px] mx-auto px-6 pt-32 text-[16px] leading-relaxed text-ink2">
        {error ? (
          <>
            <h1 className="font-display text-3xl text-ink mb-3">HepVar is not running</h1>
            <p>The page is open, but the server behind it does not answer. Start it from the project folder:</p>
            <pre className="my-4 rounded-xl bg-ink text-surface px-4 py-3 text-[14px] overflow-x-auto">uvicorn backend.api.main:app --port 8000</pre>
            <button onClick={load} className="rounded-xl bg-oxblood text-surface px-4 py-2">Try again</button>
          </>
        ) : <p className="text-muted">Loading…</p>}
      </main>
    );
  }

  if (showSetup) {
    return <SetupWizard initialStatus={status} onComplete={() => { setShowSetup(false); void getSetupStatus().then(setStatus).catch(() => {}); }} />;
  }

  return (
    <main className="max-w-[1180px] mx-auto px-6 md:px-10 pt-12 md:pt-20 pb-24">
      <header className="flex items-center justify-between">
        <span className="font-display text-2xl tracking-tightest font-semibold text-oxblood">HepVar</span>
        <nav className="flex items-center gap-6 text-[14px] text-ink2">
          <button onClick={() => setShowSetup(true)} className="hover:text-oxblood transition">Keys</button>
          <a className="hover:text-oxblood transition" href="https://github.com/arielmmaia/hepvar" target="_blank" rel="noreferrer">GitHub</a>
          <a className="hover:text-oxblood transition" href="#about">About</a>
        </nav>
      </header>

      <section className="mt-16 md:mt-20">
        <h1 className="font-display font-light text-[48px] md:text-[80px] leading-[0.95] tracking-tightest text-ink">
          The clinician&apos;s<br />
          <span className="serif-italic text-oxblood">interpretation layer</span><br />
          for rare liver disease.
        </h1>
        <p className="mt-7 max-w-[62ch] text-[17px] leading-relaxed text-ink2">
          A patient&apos;s exome comes back with a missense variant in <span className="font-mono">ABCB4</span>, and the report
          says &ldquo;uncertain significance&rdquo;. HepVar collects what public databases and papers in five languages know about
          that exact variant, scores it with the ACMG rules, explains the result, and names what would settle the question.
        </p>
      </section>

      <div className="mt-12"><VariantInput /></div>
      {!status.ready && (
        <p className="mt-4 text-[14px] text-ink2">
          No Anthropic key is set, so reports come without the written explanation and the chat.{" "}
          <button onClick={() => setShowSetup(true)} className="underline hover:text-oxblood">Add a key</button>
        </p>
      )}

      <section id="about" className="mt-24 grid md:grid-cols-3 gap-8 text-[15px] leading-relaxed">
        <Pillar title="Gaps are shown, not hidden">
          Variant databases were built mostly from people of European ancestry. For every population HepVar shows how many
          alleles were actually sequenced, so &ldquo;never seen&rdquo; is not mistaken for &ldquo;does not occur&rdquo;.
        </Pillar>
        <Pillar title="Papers beyond English">
          Case reports in Portuguese, Spanish, Italian and French often never reach ClinVar. HepVar searches for them, marks
          those that name the variant, and reads the abstracts in the original language.
        </Pillar>
        <Pillar title="What would settle it">
          An uncertain result is only useful if it says what to do next. HepVar lists the evidence that only the patient or
          the family can give, and what each piece would change.
        </Pillar>
      </section>

      <footer className="mt-24 border-t hairline pt-6 text-[13px] leading-relaxed text-muted">
        <p>Research use only. HepVar is not a medical device and does not give a diagnosis.</p>
        <p>Ariel Maia · CPBMF / INCT-TB · Porto Alegre, Brazil · free for non-commercial use</p>
      </footer>
    </main>
  );
}

function Pillar({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-t-2 border-oxblood pt-5">
      <h2 className="font-display text-[22px] leading-tight text-ink">{title}</h2>
      <p className="mt-3 text-ink2">{children}</p>
    </div>
  );
}
