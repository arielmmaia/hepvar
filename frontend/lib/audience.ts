// Who the report is written for: the choice, and the rewritten texts.

import { useEffect, useState, useCallback } from "react";
import { streamText } from "./api";

export type AudienceMode = "technical" | "clinician" | "patient";
const KEY = "hepvar.audience";
const DEFAULT: AudienceMode = "technical";

export function getAudience(): AudienceMode {
  if (typeof window === "undefined") return DEFAULT;
  const v = window.localStorage.getItem(KEY);
  if (v === "technical" || v === "clinician" || v === "patient") return v;
  return DEFAULT;
}

export function setAudience(mode: AudienceMode): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(KEY, mode);
  // Notify same-tab listeners (storage event only fires for *other* tabs).
  window.dispatchEvent(new CustomEvent("hepvar:audience", { detail: mode }));
}

export function useAudience(): [AudienceMode, (m: AudienceMode) => void] {
  const [mode, setMode] = useState<AudienceMode>(DEFAULT);
  useEffect(() => {
    setMode(getAudience());
    const onChange = () => setMode(getAudience());
    window.addEventListener("hepvar:audience", onChange as EventListener);
    window.addEventListener("storage", onChange);
    return () => {
      window.removeEventListener("hepvar:audience", onChange as EventListener);
      window.removeEventListener("storage", onChange);
    };
  }, []);
  const update = useCallback((m: AudienceMode) => setAudience(m), []);
  return [mode, update];
}

// Finished rewrites of this browser tab, so that switching back is instant.
const finished = new Map<string, string>();

/** The text rewritten for `mode`, or "" in technical mode, where the original is shown. */
export function useTranslated(
  jobId: string | null,
  target: "synthesis" | "card",
  mode: AudienceMode,
  card?: string,
  enabled: boolean = true,
): { text: string; loading: boolean; error: string | null } {
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const key = `${jobId}:${target}:${mode}:${card ?? ""}`;
    const active = enabled && !!jobId && mode !== "technical";
    const known = active ? finished.get(key) ?? "" : "";
    setText(known);
    setError(null);
    setLoading(active && !known);
    if (!active || known) return;

    let cancelled = false;
    let buffer = "";
    streamText(`/api/jobs/${jobId}/translate`, { target, mode, card }, (delta) => {
      buffer += delta;
      if (!cancelled) setText(buffer);
    })
      .then(() => {
        finished.set(key, buffer);
        if (!cancelled) setLoading(false);
      })
      .catch((e: Error) => {
        if (cancelled) return;
        setError(e.message);
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [jobId, target, mode, card, enabled]);

  return { text, loading, error };
}
