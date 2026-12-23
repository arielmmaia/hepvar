"use client";
import clsx from "clsx";
import type { ACMGCriterion, ACMGResult } from "@/lib/types";

export function AcmgChecklist({ acmg }: { acmg: ACMGResult }) {
  const counted = acmg.criteria.filter((c) => c.applied);
  const leads = acmg.criteria.filter((c) => !c.applied);
  return (
    <div className="space-y-5 text-[13px] leading-snug">
      <Group title="Counted">
        {counted.map((c) => <Criterion key={c.code} c={c} />)}
        {counted.length === 0 && <p className="text-muted">No criterion could be applied from public data.</p>}
      </Group>
      {leads.length > 0 && (
        <Group title="For you to check, not counted">
          {leads.map((c) => <Criterion key={c.code} c={c} />)}
        </Group>
      )}
      {(acmg.notes?.length ?? 0) > 0 && (
        <Group title="Notes">
          <ul className="list-disc pl-4 space-y-1.5 text-ink2">{acmg.notes!.map((n) => <li key={n}>{n}</li>)}</ul>
        </Group>
      )}
      <details className="group">
        <summary className="cursor-pointer font-semibold text-ink hover:text-oxblood">
          What only the patient or the family can answer ({acmg.not_assessed?.length ?? 0})
        </summary>
        <dl className="mt-2 grid grid-cols-[84px_1fr] gap-x-3 gap-y-1.5 text-ink2">
          {acmg.not_assessed?.map((n) => (
            <div key={n.code} className="contents">
              <dt className="font-mono text-ink">{n.code}</dt>
              <dd>{n.reason}</dd>
            </div>
          ))}
        </dl>
      </details>
    </div>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="font-semibold text-ink mb-2">{title}</h3>
      <div className="space-y-2">{children}</div>
    </section>
  );
}

function Criterion({ c }: { c: ACMGCriterion }) {
  const harmful = c.weight > 0;
  return (
    <div className={clsx("rounded-xl border hairline px-3 py-2",
      !c.applied ? "border-dashed" : harmful ? "bg-oxblood/[0.04]" : "bg-teal/[0.05]")}>
      <div className="flex items-baseline justify-between">
        <span><span className="font-mono font-semibold text-ink">{c.code}</span> <span className="text-muted">{c.strength?.toLowerCase()}</span></span>
        {c.applied && (
          <span className={clsx("font-mono", harmful ? "text-oxblood" : "text-teal")}>{harmful ? "+" : ""}{c.weight}</span>
        )}
      </div>
      <p className="text-ink2 mt-1">{c.rationale}</p>
    </div>
  );
}
