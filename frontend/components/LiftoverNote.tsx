"use client";
import type { LiftoverInfo } from "@/lib/types";

export function LiftoverNote({ info, geneSymbol }: { info: LiftoverInfo; geneSymbol?: string | null }) {
  if (!info.target_pos) return null;
  const warn = info.ambiguity_warning && info.wrong_assembly_gene;
  return (
    <div className={"rounded-2xl border px-4 py-3 text-[13px] " + (warn ? "border-coral/40 bg-coral/5" : "hairline bg-bg/40")}>
      <p className="text-ink2">
        You entered {info.source_assembly} position <span className="font-mono text-ink">{info.source_pos}</span>. In {info.target_assembly} that
        is <span className="font-mono text-ink">chr{info.target_chrom?.replace(/^chr/, "")}:{info.target_pos}</span>.
      </p>
      {warn && (
        <p className="mt-2 text-coral leading-relaxed">
          Check the genome build on the laboratory report. Read as {info.target_assembly}, the number you entered falls
          in <strong className="font-mono">{info.wrong_assembly_gene}</strong>, not in {geneSymbol ?? "this gene"}.
        </p>
      )}
    </div>
  );
}
