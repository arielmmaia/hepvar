"use client";
import { motion } from "framer-motion";
import { StatusDot } from "./StatusDot";
import type { EvidenceStatus } from "@/lib/types";

export function EvidenceCard({
  title, status, children, accent,
}: {
  title: string;
  status: EvidenceStatus;
  children?: React.ReactNode;
  accent?: "oxblood" | "teal" | "amber" | "leaf";
}) {
  const accentClass = {
    oxblood: "before:bg-oxblood",
    teal: "before:bg-teal",
    amber: "before:bg-amber",
    leaf: "before:bg-leaf",
  }[accent ?? "oxblood"];

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }}
      className={
        "relative rounded-2xl bg-surface border hairline shadow-card p-5 overflow-hidden " +
        "before:absolute before:left-0 before:top-0 before:bottom-0 before:w-[3px] " + accentClass
      }
    >
      <h2 className="flex items-center gap-2.5 font-display text-[19px] text-ink leading-snug mb-3">
        <StatusDot status={status} />
        {title}
      </h2>
      <div className="text-[14px] text-ink2 leading-relaxed">{children}</div>
    </motion.div>
  );
}
