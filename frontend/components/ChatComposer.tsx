"use client";
import { useState } from "react";
import { streamChat, type ChatTurn } from "@/lib/api";
import type { AudienceMode } from "@/lib/audience";
import { Markdown } from "./Markdown";

const SUGGESTIONS: Record<AudienceMode, string[]> = {
  technical: [
    "Which criterion is the weakest here, and why?",
    "What single result would change the classification?",
    "How much does the lack of Latin-American data matter for this variant?",
  ],
  clinician: [
    "What should I look for in the patient's history?",
    "Which family members should be tested, and for what?",
    "Which laboratory results would support this gene as the cause?",
  ],
  patient: [
    "What does this result mean?",
    "Could my children inherit this?",
    "What should I ask my doctor at the next appointment?",
  ],
};

export function ChatComposer({ jobId, ready, audience }: { jobId: string; ready: boolean; audience: AudienceMode }) {
  const [history, setHistory] = useState<ChatTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [partial, setPartial] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send(question: string) {
    if (!question.trim() || busy || !ready) return;
    setBusy(true);
    setError(null);
    setDraft("");
    setPartial("");
    const before = history;
    setHistory([...before, { role: "user", content: question }]);
    let answer = "";
    try {
      await streamChat(jobId, before, question, audience, (delta) => { answer += delta; setPartial(answer); });
      setHistory([...before, { role: "user", content: question }, { role: "assistant", content: answer }]);
    } catch (e: any) {
      // Give the question back so it can be sent again; a failed answer must not enter the history.
      setHistory(before);
      setDraft(question);
      setError(e.message);
    } finally {
      setPartial("");
      setBusy(false);
    }
  }

  return (
    <div className="rounded-3xl bg-surface border hairline shadow-card overflow-hidden flex flex-col">
      <h2 className="px-6 py-4 border-b hairline font-display text-[18px] font-semibold text-ink">Ask about this report</h2>

      <div className="overflow-y-auto px-6 py-4 space-y-4 max-h-[440px]" aria-live="polite">
        {history.length === 0 && (
          <ul className="space-y-2">
            {SUGGESTIONS[audience].map((s) => (
              <li key={s}>
                <button disabled={!ready} onClick={() => send(s)} className="text-left text-[14px] text-ink2 hover:text-oxblood transition disabled:opacity-50">
                  {s}
                </button>
              </li>
            ))}
          </ul>
        )}
        {history.map((m, i) => m.role === "user" ? (
          <div key={i} className="ml-auto w-fit max-w-[88%] bg-oxblood text-surface rounded-2xl rounded-br-sm px-4 py-2.5 text-[14px]">{m.content}</div>
        ) : (
          <div key={i} className="text-[14px] prose-clinical"><Markdown>{m.content}</Markdown></div>
        ))}
        {busy && (
          <div className="text-[14px] prose-clinical">
            <Markdown>{partial}</Markdown>
            <span className="inline-block w-2 h-4 bg-oxblood dot-pulse align-baseline" />
          </div>
        )}
        {error && <p className="text-[13px] text-coral">{error}</p>}
      </div>

      <form onSubmit={(e) => { e.preventDefault(); send(draft); }} className="border-t hairline px-4 py-3 flex gap-2">
        <input
          value={draft} onChange={(e) => setDraft(e.target.value)} disabled={!ready || busy} aria-label="Your question"
          placeholder={ready ? "Your question" : "Available when the report is ready"}
          className="flex-1 min-w-0 rounded-xl border hairline bg-bg/40 px-3 py-2 text-[14px] focus:border-oxblood focus:outline-none"
        />
        <button type="submit" disabled={!ready || busy || !draft.trim()} className="rounded-xl bg-oxblood text-surface px-4 py-2 text-[14px] disabled:opacity-50 transition">
          Send
        </button>
      </form>
    </div>
  );
}
