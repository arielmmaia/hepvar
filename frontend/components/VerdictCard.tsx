"use client";
import { motion } from "framer-motion";
import clsx from "clsx";
import { API_BASE } from "@/lib/api";
import type { ACMGResult } from "@/lib/types";

const LABEL_COLOR: Record<string, string> = {
  Pathogenic: "bg-coral text-surface",
  "Likely Pathogenic": "bg-oxblood text-surface",
  VUS: "bg-amber text-surface",
  "Likely Benign": "bg-leaf/80 text-surface",
  Benign: "bg-teal text-surface",
};

/** HepVar's own result and ClinVar's, one above the other: they rest on different evidence. */
export function VerdictCard({ acmg, jobId, ready, failed }: {
  acmg: ACMGResult | null | undefined; jobId: string; ready: boolean; failed: boolean;
}) {
  if (!acmg) {
    return (
      <div className="rounded-3xl border-2 border-dashed hairline p-8 text-center text-muted">
        <span className="font-display italic">{failed ? "No classification" : "Collecting the evidence…"}</span>
      </div>
    );
  }
  return (
    <motion.section
      initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
      className="rounded-3xl bg-surface border hairline shadow-verdict overflow-hidden"
    >
      <div className={clsx("px-7 py-6 flex items-center justify-between gap-4", LABEL_COLOR[acmg.label])}>
        <div>
          <p className="text-[12px] opacity-90">HepVar, from public evidence only</p>
          <h2 className="font-display text-[34px] leading-none mt-1.5 tracking-tightest">
            {acmg.label === "VUS" ? "Uncertain significance" : acmg.label}
          </h2>
          {acmg.points_to_next && <p className="text-[13px] mt-2 opacity-95">{acmg.points_to_next}</p>}
        </div>
        <div className="text-right shrink-0">
          <p className="text-[34px] leading-none font-mono font-semibold">{acmg.score > 0 ? "+" : ""}{acmg.score}</p>
          <p className="text-[12px] opacity-90 mt-1">ACMG points</p>
        </div>
      </div>

      <div className={clsx("px-7 py-4 border-b hairline text-[13.5px] leading-relaxed",
        acmg.clinvar_agreement === "disagrees" ? "bg-coral/10 text-ink" : "bg-teal/[0.06] text-ink2")}>
        <p className="font-semibold text-ink">
          ClinVar{acmg.clinvar_agreement === "agrees" ? " agrees" : acmg.clinvar_agreement === "disagrees" ? " differs" : ""}
        </p>
        <p>{acmg.clinvar_message}</p>
      </div>

      <div className="px-7 py-4 text-[13px] text-ink2 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-[42ch]">
          <span className="font-semibold text-ink">{acmg.confidence} confidence in this category.</span> {acmg.confidence_reason}
        </p>
        {ready && (
          <a
            href={`${API_BASE}/api/jobs/${jobId}/pdf`} target="_blank" rel="noreferrer"
            className="rounded-full border hairline px-4 py-1.5 text-ink2 hover:border-oxblood hover:text-oxblood transition"
          >
            Download PDF
          </a>
        )}
      </div>
    </motion.section>
  );
}
