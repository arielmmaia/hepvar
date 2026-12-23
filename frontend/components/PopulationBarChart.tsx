"use client";
import type { GnomadFreq } from "@/lib/types";

const NAMES: Record<string, string> = {
  nfe: "European (non-Finnish)", fin: "Finnish", amr: "Latin American", afr: "African", eas: "East Asian",
  sas: "South Asian", mid: "Middle Eastern", asj: "Ashkenazi Jewish", ami: "Amish", remaining: "Other",
};

/** Frequency per group, always with the number of alleles sequenced: "0 of 900" is not "0 of 900,000". */
export function PopulationBarChart({ gnomad }: { gnomad: GnomadFreq }) {
  const groups = [...(gnomad.populations ?? [])].sort((a, b) => b.af - a.af || b.an - a.an);
  const max = Math.max(...groups.map((g) => g.af), 0);
  return (
    <div>
      <table className="w-full text-[12.5px]">
        <thead className="text-muted text-left">
          <tr><th className="font-normal pb-1">Group</th><th /><th className="font-normal text-right pb-1">Frequency</th><th className="font-normal text-right pb-1 pl-3">Alleles</th></tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <tr key={g.id}>
              <td className="py-1 pr-3 whitespace-nowrap text-ink2">{NAMES[g.id] ?? g.id}</td>
              <td className="w-full"><div className="h-2.5 rounded-sm bg-bg/70"><div className="h-full rounded-sm bg-teal/70" style={{ width: max ? `${(g.af / max) * 100}%` : 0 }} /></div></td>
              <td className="pl-3 text-right font-mono text-ink">{g.ac ? percent(g.af) : "0"}</td>
              <td className="pl-3 text-right font-mono text-muted whitespace-nowrap">{g.ac.toLocaleString("en")} / {g.an.toLocaleString("en")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {gnomad.notes && <p className="mt-3 text-[13px] text-ink2 border-l-2 border-amber pl-3">{gnomad.notes}</p>}
    </div>
  );
}

export function percent(af: number): string {
  const p = af * 100;
  return p >= 1 ? `${p.toFixed(1)}%` : p >= 0.001 ? `${Number(p.toPrecision(2))}%` : "< 0.001%";
}
