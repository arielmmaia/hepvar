"""How does HepVar score variants whose classification is already agreed on?

    python -m backend.scripts.benchmark [variants per class] [seed]

Draws a random sample from ClinVar (panel genes, two or more laboratories, no conflict),
scores each variant without looking at its own ClinVar record, and writes the comparison
to evidence/benchmark/. The draw is seeded, but ClinVar changes, so later runs may differ.
"""
from __future__ import annotations

import asyncio
import csv
import json
import random
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from backend.config import REPO_ROOT, get_settings
from backend.pipeline.acmg import classify
from backend.pipeline.annotate import _sequence
from backend.pipeline.databases import fetch_clinvar, fetch_gnomad, fetch_uniprot, ncbi_get
from backend.pipeline.orchestrator import _annotate
from backend.pipeline.structure import analyse_structure
from shared.schemas import EvidencePacket, VariantInput

OUT = REPO_ROOT / "evidence" / "benchmark"
CLASSES = {"pathogenic": ("clinsig pathogenic", "clinsig likely path"), "benign": ("clinsig benign", "clinsig likely benign")}
AGREED = '"criteria provided, multiple submitters, no conflicts"[Review status]'
CHROMOSOMES = {f"NC_{i:06d}": str(i) for i in range(1, 23)} | {"NC_000023": "X", "NC_000024": "Y"}
LABELS = ["Pathogenic", "Likely Pathogenic", "VUS", "Likely Benign", "Benign"]


async def sample(kind: str, n: int, rng: random.Random) -> list[dict]:
    genes = " OR ".join(f"{g['symbol']}[gene]" for g in json.loads(Path(get_settings().gene_panel_path).read_text())["genes"])
    wanted = " OR ".join(f'"{p}"[Properties]' for p in CLASSES[kind])
    found = await ncbi_get("esearch.fcgi", {
        "db": "clinvar", "term": f"({genes}) AND ({wanted}) AND {AGREED}", "retmax": 10000, "retmode": "json"})
    ids = sorted(found["esearchresult"]["idlist"], key=int)
    # Draw spares: large deletions and records without an exact allele are passed over.
    drawn = rng.sample(ids, min(len(ids), n * 2))
    docs: dict = {}
    for i in range(0, len(drawn), 100):
        docs |= (await ncbi_get("esummary.fcgi", {"db": "clinvar", "id": ",".join(drawn[i:i + 100])}))["result"]
    out = []
    for i in drawn:
        v = await to_vcf(docs.get(i) or {})
        verdict = ((docs[i].get("germline_classification") or {}).get("description") or "") if i in docs else ""
        if v and re.fullmatch(r"(Likely )?pathogenic|Pathogenic/Likely pathogenic|(Likely )?benign|Benign/Likely benign",
                              verdict, re.I):
            out.append({"variant": v, "kind": kind, "clinvar": verdict, "accession": docs[i]["accession"],
                        "title": docs[i]["title"]})
        if len(out) == n:
            break
    print(f"{kind}: {len(ids)} agreed records, {len(out)} drawn")
    return out


async def to_vcf(doc: dict) -> VariantInput | None:
    spdi = ((doc.get("variation_set") or [{}])[0]).get("canonical_spdi") or ""
    m = re.fullmatch(r"(NC_\d{6})\.\d+:(\d+):([ACGT]*):([ACGT]*)", spdi)
    if not m or m[1] not in CHROMOSOMES or max(len(m[3]), len(m[4])) > 50:
        return None
    chrom, start, ref, alt = CHROMOSOMES[m[1]], int(m[2]), m[3], m[4]
    if ref and alt:
        return VariantInput(chrom=chrom, pos=start + 1, ref=ref, alt=alt)
    before = await _sequence(chrom, start, start)
    return VariantInput(chrom=chrom, pos=start, ref=before + ref, alt=before + alt)


async def score(row: dict) -> dict:
    v, ann = await _annotate(row["variant"])
    ev = EvidencePacket(variant=v, annotation=ann)
    ev.gnomad, ev.clinvar, ev.uniprot = await asyncio.gather(
        fetch_gnomad(v), fetch_clinvar(v, ann), fetch_uniprot(v, ann.uniprot_accession))
    ev.structure = await analyse_structure(v, ann, ev.uniprot, None)
    r = classify(ev)
    return {
        "variant": f"{v.chrom}:{v.pos} {v.ref}>{v.alt}", "title": row["title"], "consequence": ann.consequence,
        "accession": row["accession"], "clinvar": row["clinvar"], "kind": row["kind"],
        "hepvar": r.label, "points": r.score,
        "criteria": " ".join(f"{c.code}({c.weight:+d})" for c in r.criteria if c.applied),
    }


async def main(n: int, seed: int) -> None:
    rng = random.Random(seed)
    rows = [r for kind in CLASSES for r in await sample(kind, n, rng)]
    limit, failed = asyncio.Semaphore(4), []

    async def one(row: dict) -> dict | None:
        async with limit:
            try:
                return await score(row)
            except Exception as exc:
                failed.append(f"{row['accession']}: {type(exc).__name__}: {exc}")
                return None

    done = [r for r in await asyncio.gather(*map(one, rows)) if r]
    done.sort(key=lambda r: (r["kind"], -r["points"], r["variant"]))
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "clinvar_sample.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(done[0]))
        w.writeheader()
        w.writerows(done)

    lines = [f"ClinVar sample scored on {date.today()}: {len(done)} variants, {len(failed)} could not be scored.", "",
             "| ClinVar | " + " | ".join(LABELS) + " |", "|---|" + "---|" * len(LABELS)]
    for kind in CLASSES:
        got = Counter(r["hepvar"] for r in done if r["kind"] == kind)
        lines.append(f"| {kind} | " + " | ".join(str(got[label]) for label in LABELS) + " |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join([*lines, "", *failed]))


if __name__ == "__main__":
    args = [int(a) for a in sys.argv[1:]]
    asyncio.run(main(*(args + [60, 2026][len(args):])))
