"use client";
import { Markdown } from "./Markdown";
import { useTranslated, type AudienceMode } from "@/lib/audience";

/** One paragraph above a card's data that says what it means, for clinicians and patients. */
export function CardNarrative({ jobId, card, mode, ready }: {
  jobId: string; card: string; mode: AudienceMode; ready: boolean;
}) {
  const { text, loading, error } = useTranslated(jobId, "card", mode, card, ready);
  if (!text && !loading && !error) return null;
  return (
    <div className="mb-3 px-3 py-2 rounded-lg bg-bg/60 border-l-2 border-oxblood/40 text-[13px] leading-relaxed text-ink2 prose-clinical">
      {text && <Markdown>{text}</Markdown>}
      {loading && !text && <span className="text-muted">Writing this for a {mode}…</span>}
      {error && <span className="text-coral">{error}</span>}
    </div>
  );
}
