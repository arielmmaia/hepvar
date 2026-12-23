import type { StreamEvent, VariantInput } from "./types";
import type { AudienceMode } from "./audience";

// The browser talks to FastAPI directly: the Next.js proxy buffers event streams.
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

const OFFLINE = "HepVar's server is not answering. Check that it is running, then try again.";
const FIELD_NAMES: Record<string, string> = { chrom: "Chromosome", pos: "Position", ref: "Reference", alt: "Alternate" };

/** What the server says went wrong, as a sentence. */
async function explain(r: Response): Promise<string> {
  const body = await r.json().catch(() => null);
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: any) => {
        const field = FIELD_NAMES[d.loc?.[1]];
        const text = String(d.msg).replace(/^Value error, /, "");
        return field ? `${field}: ${text}` : text;
      })
      .join(". ");
  }
  return `The server returned an error (${r.status}).`;
}

export async function request(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(`${API_BASE}${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error(OFFLINE);
  }
  if (!r.ok) throw new Error(await explain(r));
  return r;
}

export async function startAnalysis(v: VariantInput): Promise<{ jobId: string }> {
  return (await request("/api/analyze", v)).json();
}

/** Follows an analysis. After a lost connection the browser resumes where it stopped. */
export function streamJob(jobId: string, onEvent: (e: StreamEvent) => void): () => void {
  const es = new EventSource(`${API_BASE}/api/jobs/${jobId}/stream`);
  let finished = false;
  es.onmessage = (m) => {
    if (finished || !m.data) return;
    const ev = JSON.parse(m.data) as StreamEvent;
    if (ev.type === "done" || ev.type === "error") {
      finished = true;
      es.close();
    }
    onEvent(ev);
  };
  es.onerror = () => {
    // CLOSED means the browser gave up, for example because the job no longer exists.
    if (finished || es.readyState !== EventSource.CLOSED) return;
    finished = true;
    request(`/api/jobs/${jobId}/report`)
      .then(async (r) => onEvent({ type: "done", data: await r.json() }))
      .catch((e: Error) => onEvent({ type: "error", text: e.message }));
  };
  return () => {
    finished = true;
    es.close();
  };
}

/** Streams text to `onDelta`. Rejects if the answer failed or is incomplete. */
export async function streamText(path: string, body: unknown, onDelta: (text: string) => void): Promise<void> {
  const r = await request(path, body);
  const reader = r.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) throw new Error("The connection was lost before the answer was complete.");
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split(/\r?\n\r?\n/);
    buffer = events.pop() ?? "";
    for (const event of events) {
      const data = event.split(/\r?\n/).find((l) => l.startsWith("data:"))?.slice(5).trim();
      if (!data) continue;
      const { type, text } = JSON.parse(data) as { type?: string; text: string };
      if (type === "delta") onDelta(text);
      else if (type === "error") throw new Error(text);
      else if (type === "done") return;
    }
  }
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export function streamChat(jobId: string, history: ChatTurn[], question: string, mode: AudienceMode, onDelta: (t: string) => void) {
  return streamText("/api/chat", { jobId, history, question, mode }, onDelta);
}
