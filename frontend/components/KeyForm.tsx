"use client";
import { useState } from "react";
import clsx from "clsx";
import { saveKey, validateExistingKey, type Provider, type ProviderStatus } from "@/lib/setup";

interface Meta {
  label: string;
  helpUrl: string;
  helpName: string;
  placeholder: string;
  why: string;
}

const PROVIDER_META: Record<Provider, Meta> = {
  anthropic: {
    label: "Anthropic API key",
    helpUrl: "https://platform.claude.com/settings/keys",
    helpName: "Anthropic Console → Settings → API Keys",
    placeholder: "sk-ant-…",
    why: "Needed for the written explanation and the chat. Paid by use.",
  },
  ncbi: {
    label: "NCBI API key",
    helpUrl: "https://account.ncbi.nlm.nih.gov",
    helpName: "NCBI Account Settings → API Key Management",
    placeholder: "letters and digits",
    why: "Optional and free. Makes PubMed and ClinVar lookups faster.",
  },
  alphagenome: {
    label: "AlphaGenome API key",
    helpUrl: "https://alphagenome.google/api",
    helpName: "AlphaGenome → Get API key",
    placeholder: "AIza…",
    why: "Optional, free for non-commercial research. Adds gene-regulation predictions that are shown but not counted.",
  },
};

export function KeyForm({
  provider,
  status,
  onChange,
}: {
  provider: Provider;
  status: ProviderStatus;
  onChange: () => void; // called after a successful save so parent can re-fetch status
}) {
  const meta = PROVIDER_META[provider];
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [reveal, setReveal] = useState(false);
  const [works, setWorks] = useState(false);
  const [replacing, setReplacing] = useState(false);

  async function retest() {
    setBusy(true);
    setErr(null);
    setWorks(false);
    try {
      const res = await validateExistingKey(provider);
      if (res.ok) setWorks(true);
      else setErr(res.error || "The key did not work.");
    } catch (ex: any) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  async function submit(e?: React.FormEvent) {
    e?.preventDefault();
    if (!value.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await saveKey(provider, value.trim());
      if (!res.ok) {
        setErr(res.error || "The key did not work.");
      } else {
        setValue("");
        setReplacing(false);
        setWorks(true);
        onChange();
      }
    } catch (ex: any) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  const ok = status === "configured";

  return (
    <div className={clsx("rounded-2xl border hairline px-5 py-4 transition", ok ? "bg-leaf/5" : "bg-surface")}>
      <div className="flex items-baseline justify-between mb-1">
        <div className="flex items-center gap-2">
          {ok ? (
            <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-leaf text-surface text-[12px] font-bold">✓</span>
          ) : (
            <span className="inline-flex items-center justify-center w-5 h-5 rounded-full border border-hairline text-muted text-[11px]">·</span>
          )}
          <span className="font-display text-[16px] text-ink">{meta.label}</span>
        </div>
        <a
          href={meta.helpUrl}
          target="_blank"
          rel="noreferrer"
          className="text-[11px] font-mono text-muted hover:text-oxblood transition"
        >
          {meta.helpName} ↗
        </a>
      </div>

      <p className="text-[13px] text-ink2 mb-2">{meta.why}</p>
      {ok && !replacing ? (
        <p className="text-[13px] text-muted">
          {works ? "The key works. " : "A key is saved. "}
          <button onClick={retest} disabled={busy} className="underline hover:text-oxblood">{busy ? "Testing…" : "Test it"}</button>{" "}
          <button onClick={() => setReplacing(true)} className="underline hover:text-oxblood">Replace it</button>
        </p>
      ) : (
        <form onSubmit={submit} className="flex gap-2 items-stretch mt-1">
          <input
            type={reveal ? "text" : "password"}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder={meta.placeholder}
            aria-label={meta.label}
            disabled={busy}
            autoComplete="off"
            spellCheck={false}
            className="flex-1 rounded-lg border hairline bg-bg/40 px-3 py-2 font-mono text-[13px] text-ink focus:border-oxblood focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setReveal((r) => !r)}
            disabled={busy}
            className="rounded-lg border hairline bg-surface px-2 text-[11px] text-muted hover:text-oxblood transition"
          >
            {reveal ? "Hide" : "Show"}
          </button>
          <button
            type="submit"
            disabled={busy || !value.trim()}
            className="rounded-lg bg-oxblood text-surface px-4 text-[13px] disabled:opacity-50 transition"
          >
            {busy ? "Testing…" : "Save"}
          </button>
        </form>
      )}
      {err && <p className="mt-2 text-[12px] text-coral">{err}</p>}
    </div>
  );
}
