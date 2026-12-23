"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { startAnalysis } from "@/lib/api";

type Assembly = "GRCh38" | "GRCh37";
interface Fields { chrom: string; pos: string; ref: string; alt: string; assembly: Assembly }

const EXAMPLES: { gene: string; disease: string; name: string; v: Fields }[] = [
  { gene: "ABCB4", disease: "LPAC / PFIC3", name: "p.Tyr1043Cys", v: { chrom: "chr7", pos: "87408188", ref: "T", alt: "C", assembly: "GRCh38" } },
  { gene: "ATP7B", disease: "Wilson disease", name: "p.His1069Gln (H1069Q)", v: { chrom: "chr13", pos: "51944145", ref: "G", alt: "T", assembly: "GRCh38" } },
  { gene: "SERPINA1", disease: "Alpha-1 antitrypsin deficiency", name: "p.Glu366Lys (Pi*Z)", v: { chrom: "chr14", pos: "94378610", ref: "C", alt: "T", assembly: "GRCh38" } },
];

/** Reads "chr7:87408188 T>C", "7-87408188-T-C" or the first columns of a VCF line. */
function parseVariant(text: string): Omit<Fields, "assembly"> | null {
  const m = text.trim().match(/^(?:chr)?(\d{1,2}|X|Y)[\s:\-]+(\d[\d,.]*)[\s:\-]+(?:\S*\s+)??([ACGT]+)\s*[>\s:\-\/]\s*([ACGT]+)\b/i);
  return m && { chrom: `chr${m[1].toUpperCase()}`, pos: m[2].replace(/[,.]/g, ""), ref: m[3].toUpperCase(), alt: m[4].toUpperCase() };
}

export function VariantInput() {
  const router = useRouter();
  const [v, setV] = useState<Fields>(EXAMPLES[0].v);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const field = (name: keyof Fields) => ({
    value: v[name],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [name]: e.target.value }),
    className: inputCls,
    spellCheck: false,
    autoComplete: "off",
  });

  function paste(e: React.ClipboardEvent) {
    const parsed = parseVariant(e.clipboardData.getData("text"));
    if (!parsed) return;
    e.preventDefault();
    setV({ ...v, ...parsed });
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const pos = Number(v.pos.replace(/[,.\s]/g, ""));
    if (!Number.isInteger(pos) || pos < 1) {
      setError("Position: enter a whole number, such as 87408188.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { jobId } = await startAnalysis({ ...v, pos });
      router.push(`/analyze/${jobId}`);
    } catch (e: any) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <motion.section
      initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}
      className="rounded-3xl bg-surface border hairline shadow-card p-6 md:p-10"
    >
      <form onSubmit={submit} onPaste={paste} className="grid grid-cols-2 md:grid-cols-12 gap-3 items-end">
        <Field label="Genome build" className="col-span-2 md:col-span-3">
          <select value={v.assembly} onChange={(e) => setV({ ...v, assembly: e.target.value as Assembly })} className={inputCls + " !px-3"}>
            <option value="GRCh38">GRCh38 / hg38</option>
            <option value="GRCh37">GRCh37 / hg19</option>
          </select>
        </Field>
        <Field label="Chromosome" className="md:col-span-2"><input {...field("chrom")} required /></Field>
        <Field label="Position" className="md:col-span-2"><input {...field("pos")} inputMode="numeric" required /></Field>
        <Field label="Reference" className="md:col-span-2"><input {...field("ref")} required /></Field>
        <Field label="Alternate" className="md:col-span-2"><input {...field("alt")} required /></Field>
        <button
          type="submit" disabled={busy} aria-label="Analyse this variant"
          className="col-span-2 md:col-span-1 h-[58px] rounded-2xl bg-oxblood text-surface font-display font-medium text-lg hover:opacity-95 disabled:opacity-50 transition"
        >
          {busy ? "…" : "→"}
        </button>
      </form>
      {error && <p role="alert" className="mt-3 text-[14px] text-coral">{error}</p>}
      <p className="mt-3 text-[13px] text-muted">
        Copy these from the VCF file or the laboratory report. You can paste a whole variant, such as
        {" "}<span className="font-mono">chr13:51944145 G&gt;T</span>, into any field. Use genomic bases, not the letters of the
        c. name: for genes on the reverse strand they differ. HepVar checks the reference base and tells you if it does not fit.
      </p>

      <div className="mt-7 pt-6 border-t hairline">
        <p className="text-[13px] text-muted mb-3">Try one of these</p>
        <div className="grid md:grid-cols-3 gap-3">
          {EXAMPLES.map((ex) => (
            <button
              key={ex.gene} type="button" onClick={() => { setV(ex.v); setError(null); }}
              className="text-left rounded-2xl border hairline px-4 py-3 hover:border-oxblood hover:bg-bg/50 transition"
            >
              <span className="font-display font-semibold text-ink">{ex.gene}</span>
              <span className="block text-[13px] text-ink2 mt-0.5">{ex.disease}</span>
              <span className="block text-[12px] text-muted mt-1">{ex.name}</span>
              <span className="block text-[12px] text-muted font-mono">{ex.v.chrom}:{ex.v.pos} {ex.v.ref}&gt;{ex.v.alt}</span>
            </button>
          ))}
        </div>
      </div>
    </motion.section>
  );
}

function Field({ label, children, className = "" }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={"flex flex-col gap-1 min-w-0 " + className}>
      <span className="text-[13px] text-muted">{label}</span>
      {children}
    </label>
  );
}

const inputCls =
  "w-full h-[58px] rounded-2xl border hairline bg-bg/40 px-4 font-mono text-[15px] text-ink focus:border-oxblood focus:outline-none transition";
