"use client";
import { Markdown } from "./Markdown";
import { useTranslated, type AudienceMode } from "@/lib/audience";

export function ReasoningPane({ markdown, thinking, jobId, audience, ready, error, stopped }: {
  markdown: string;
  thinking: string;
  jobId: string;
  audience: AudienceMode;
  ready: boolean;
  error?: string | null;
  stopped: boolean;
}) {
  const rewritten = useTranslated(jobId, "synthesis", audience, undefined, ready && !!markdown);
  const text = rewritten.text || (rewritten.loading ? "" : markdown);
  const problem = error || rewritten.error;

  return (
    <div className="rounded-3xl bg-surface border hairline shadow-card overflow-hidden">
      <div className="px-7 py-4 border-b hairline">
        <h2 className="font-display text-[20px] font-semibold text-oxblood">Explanation</h2>
        <p className="text-[12px] text-muted">
          Written by Claude from the evidence on this page{audience !== "technical" && `, for a ${audience}`}. It can make mistakes.
        </p>
      </div>

      {thinking && (
        <details className="border-b hairline bg-bg/40 text-[12px]">
          <summary className="px-7 py-2.5 cursor-pointer text-muted hover:text-oxblood">How Claude reasoned</summary>
          <pre className="px-7 pb-4 text-ink2 whitespace-pre-wrap font-mono leading-relaxed max-h-[280px] overflow-y-auto">{thinking}</pre>
        </details>
      )}

      <div className="px-7 py-6 prose-clinical">
        {problem && <p className="!text-coral !mt-0">{problem}</p>}
        {text ? <Markdown>{text}</Markdown> : !problem && (
          <p className="text-muted">
            {rewritten.loading ? `Writing this for a ${audience}…`
              : stopped ? "No explanation was written."
              : thinking ? "Claude is weighing the evidence…" : "Starts once the evidence is complete."}
          </p>
        )}
      </div>
    </div>
  );
}
