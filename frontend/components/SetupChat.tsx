"use client";
import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { Markdown } from "./Markdown";
import type { ChatTurn as Msg } from "@/lib/api";
import { streamSetupChat } from "@/lib/setup";

export interface ParsedReady {
  mode?: "technical" | "clinician" | "patient";
  variant?: { chrom: string; pos: number; ref: string; alt: string };
}

// Detect "READY: mode=clinician, variant=chr7:87408188 T>C" line in the latest assistant text.
export function parseReadyLine(text: string): ParsedReady | null {
  const m = text.match(/READY:\s*mode=(technical|clinician|patient)\s*,\s*variant=(chr(?:\d{1,2}|X|Y)):(\d+)\s+([ACGTacgt]+)\s*>\s*([ACGTacgt]+)/i);
  if (!m) return null;
  return {
    mode: m[1].toLowerCase() as any,
    variant: {
      chrom: m[2],
      pos: parseInt(m[3], 10),
      ref: m[4].toUpperCase(),
      alt: m[5].toUpperCase(),
    },
  };
}

export function SetupChat({
  enabled,
  onReady,
}: {
  enabled: boolean;
  onReady?: (ready: ParsedReady) => void;
}) {
  const [history, setHistory] = useState<Msg[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [partial, setPartial] = useState("");
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  // Auto-scroll on new content
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [history, partial]);

  async function send(question: string) {
    if (!question.trim() || streaming || !enabled) return;
    setStreaming(true);
    setPartial("");
    setError(null);
    setDraft("");
    const before = history;
    const asked: Msg[] = [...before, { role: "user", content: question }];
    setHistory(asked);
    let answer = "";
    try {
      await streamSetupChat(before, question, (delta) => { answer += delta; setPartial(answer); });
      setHistory([...asked, { role: "assistant", content: answer }]);
      const ready = parseReadyLine(answer);
      if (ready) onReady?.(ready);
    } catch (e: any) {
      setHistory(before);
      setDraft(question);
      setError(e.message);
    } finally {
      setPartial("");
      setStreaming(false);
    }
  }

  return (
    <div className="rounded-3xl bg-surface border hairline shadow-card flex flex-col h-full overflow-hidden">
      <div className="px-5 py-3 border-b hairline flex items-baseline justify-between">
        <span className="font-display text-[17px] font-semibold text-ink">Setup assistant</span>
        <span className="text-[12px] text-muted">cannot see your keys</span>
      </div>
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-5 py-4 space-y-4 max-h-[440px]">
        {!enabled && (
          <div className="text-[14px] text-muted">
            Once the Anthropic key is saved, you can ask here how to get the others or how to start an analysis.
          </div>
        )}
        {enabled && history.length === 0 && !partial && (
          <button onClick={() => send("What do I do next?")} className="text-[14px] text-ink2 hover:text-oxblood">What do I do next?</button>
        )}
        {history.map((m, i) => (
          <motion.div key={i} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}>
            {m.role === "user" ? (
              <div className="ml-auto max-w-[88%] bg-oxblood text-surface rounded-2xl rounded-br-sm px-4 py-2.5 text-[14px] whitespace-pre-wrap">
                {m.content}
              </div>
            ) : (
              <div className="mr-auto max-w-[92%] text-[14px] text-ink2 leading-relaxed prose-clinical">
                <Markdown>{m.content}</Markdown>
              </div>
            )}
          </motion.div>
        ))}
        {streaming && (
          <div className="text-[14px] text-ink2 leading-relaxed prose-clinical">
            <Markdown>{partial || ""}</Markdown>
            <span className="inline-block w-2 h-4 bg-oxblood dot-pulse align-baseline" />
          </div>
        )}
        {error && <p className="text-[13px] text-coral">{error}</p>}
      </div>
      <form
        onSubmit={(e) => { e.preventDefault(); send(draft); }}
        className="border-t hairline px-3 py-3 flex gap-2 items-stretch"
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={enabled ? "Your question" : "Needs the Anthropic key first"}
          disabled={!enabled || streaming}
          className="flex-1 rounded-xl border hairline bg-bg/40 px-3 py-2 text-[14px] focus:border-oxblood focus:outline-none"
        />
        <button
          type="submit"
          disabled={!enabled || streaming || !draft.trim()}
          className="rounded-xl bg-oxblood text-surface px-4 py-2 text-[14px] disabled:opacity-50 transition"
        >
          Send
        </button>
      </form>
    </div>
  );
}
