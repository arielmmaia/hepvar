"""Population and clinical databases: gnomAD v4, ClinVar, UniProt and InterPro.

Each function takes a GRCh38 variant. If a source cannot be reached the function raises,
so that the report can say "unavailable" and never mistakes silence for "no record".
"""
from __future__ import annotations

import logging
import math
import re
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from backend.cache.store import cached_fetch, variant_key
from backend.config import get_settings
from backend.pipeline.annotate import parse_hgvs_p
from backend.pipeline.variant import bare_chrom, matches_spdi, trim
from shared.schemas import (
    ClinVarNeighbour, ClinVarRecord, GnomadFreq, PopulationCount, VariantInput, VEPAnnotation,
)


log = logging.getLogger(__name__)


# ---------- gnomAD ----------

GNOMAD_URL = "https://gnomad.broadinstitute.org/api"

GNOMAD_QUERY = """
query VariantInfo($variantId: String!, $datasetId: DatasetId!) {
  variant(variantId: $variantId, dataset: $datasetId) {
    variant_id
    rsid
    exome { ac an af populations { id ac an } homozygote_count hemizygote_count flags }
    genome { ac an af populations { id ac an } homozygote_count hemizygote_count flags }
  }
}
"""

COVERAGE_QUERY = """
query Coverage($chrom: String!, $pos: Int!) {
  region(chrom: $chrom, start: $pos, stop: $pos, reference_genome: GRCh38) {
    coverage(dataset: gnomad_r4) { exome { pos over_20 } genome { pos over_20 } }
  }
}
"""

# The continental groups ClinGen names for BA1 (Ghosh 2018, PMID 30311383). Founder
# populations (Finnish, Ashkenazi, Amish) are left out: drift can push a truly
# pathogenic allele to a high frequency there.
CONTINENTAL = ("afr", "amr", "eas", "nfe", "sas")
MIN_ALLELES = 2000  # the same paper's minimum sample for a frequency to count


def faf95(ac: int, an: int) -> float:
    """Lower 95% confidence bound of an allele frequency (Whiffin 2017, PMID 28518168).

    One carrier among a few thousand people says very little about the true frequency;
    this stops a single allele in a small group from looking common.
    """
    if ac <= 0 or an <= 0:
        return 0.0

    def p_at_least_ac(lam: float) -> float:
        # Poisson P(X >= ac), summed in log space so large counts do not overflow.
        below = sum(math.exp(k * math.log(lam) - lam - math.lgamma(k + 1)) for k in range(ac))
        return 1 - below

    if ac > 500:  # normal approximation; the exact sum is slow and the difference negligible
        return max(0.0, (ac - 1.645 * math.sqrt(ac)) / an)
    lo, hi = 1e-9, float(ac)
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if p_at_least_ac(mid) < 0.05 else (lo, mid)
    return lo / an


@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=8), reraise=True)
async def _gnomad_post(query: str, variables: dict) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(GNOMAD_URL, json={"query": query, "variables": variables})
        r.raise_for_status()
        return r.json()


async def _gnomad_variant(v: VariantInput) -> dict:
    chrom = bare_chrom(v.chrom)
    body = await _gnomad_post(
        GNOMAD_QUERY, {"variantId": f"{chrom}-{v.pos}-{v.ref}-{v.alt}", "datasetId": "gnomad_r4"})
    if not (body.get("data") or {}).get("variant"):
        messages = [str(e.get("message", "")) for e in body.get("errors") or []]
        if not any("not found" in m.lower() for m in messages):
            raise RuntimeError(f"gnomAD query failed: {'; '.join(messages) or 'empty response'}")
        # "Never seen" only means "rare" if people were actually sequenced here.
        try:
            body["covered"] = coverage_at(await _gnomad_post(COVERAGE_QUERY, {"chrom": chrom, "pos": v.pos}), v.pos)
        except Exception as exc:
            log.warning("gnomAD coverage lookup failed: %s", exc)
            body["error"] = "coverage could not be read"  # keeps the incomplete answer out of the cache
    return body


def coverage_at(body: dict, pos: int) -> float:
    """The better covered of exomes and genomes. gnomAD returns a window around the position."""
    coverage = body["data"]["region"]["coverage"]
    return max((b["over_20"] or 0 for which in ("exome", "genome") for b in coverage.get(which) or []
                if b["pos"] == pos), default=0.0)


async def fetch_gnomad(v: VariantInput) -> GnomadFreq:
    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="gnomad",
        fetcher=lambda: _gnomad_variant(v),
    )
    return summarise_gnomad((raw.get("data") or {}).get("variant"), raw.get("covered"))


def summarise_gnomad(var: dict | None, covered: float | None = None) -> GnomadFreq:
    if not var:
        return GnomadFreq(covered=covered, notes=(
            "Whether gnomAD sequenced this position well enough to have seen it could not be checked."
            if covered is None else f"{covered:.0%} of people in gnomAD were read at least 20 times at this position."
        ))

    counts: dict[str, list[int]] = {}
    ac = an = hom = hemi = 0
    flags: list[str] = []
    for which in ("exome", "genome"):
        block = var.get(which) or {}
        ac += block.get("ac") or 0
        an += block.get("an") or 0
        hom += block.get("homozygote_count") or 0
        hemi += block.get("hemizygote_count") or 0
        for p in block.get("populations") or []:
            # Skip sex splits ("nfe_XX", "XY") and the small HGDP/1000 Genomes subsets.
            if re.search(r"[_:]|^X[XY]$", p["id"]):
                continue
            total = counts.setdefault(p["id"], [0, 0])
            total[0] += p.get("ac") or 0
            total[1] += p.get("an") or 0
        flags.extend(f for f in block.get("flags") or [] if f not in flags)

    pops = [PopulationCount(id=k, ac=c, an=n, af=c / n, faf95=faf95(c, n)) for k, (c, n) in counts.items() if n]
    eligible = [p for p in pops if p.id in CONTINENTAL and p.an >= MIN_ALLELES]
    top = max(eligible, key=lambda p: p.af, default=None)
    amr = next((p for p in pops if p.id == "amr"), None)

    if amr is None:
        notes = "No Latin-American chromosomes were sequenced at this position in gnomAD."
    elif amr.ac == 0:
        notes = f"Not seen in any of the {amr.an:,} Latin-American alleles in gnomAD."
    else:
        notes = None

    return GnomadFreq(
        found=True, ac=ac, an=an,
        af_global=ac / an if an else None,
        af_populations={p.id: p.af for p in pops},
        populations=pops,
        grpmax_population=top.id if top else None,
        grpmax_af=top.af if top else None,
        grpmax_faf95=max((p.faf95 for p in eligible), default=None),
        homozygote_count=hom,
        hemizygote_count=hemi,
        flags=flags,
        has_amr=amr is not None,
        amr_ac=amr.ac if amr else None,
        amr_an=amr.an if amr else None,
        notes=notes,
    )


# ---------- ClinVar via NCBI E-utilities ----------

NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

STARS = {
    "practice guideline": 4,
    "reviewed by expert panel": 3,
    "criteria provided, multiple submitters, no conflicts": 2,
    "criteria provided, multiple submitters": 2,
    "criteria provided, conflicting classifications": 1,
    "criteria provided, conflicting interpretations": 1,
    "criteria provided, single submitter": 1,
    "no assertion criteria provided": 0,
    "no classification provided": 0,
    "no classification for the single variant": 0,
}


@retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=1, max=8), reraise=True)
async def ncbi_get(path: str, params: dict[str, Any]) -> dict:
    s = get_settings()
    params = {"retmode": "json", "tool": "hepvar", "email": s.ncbi_email, **params}
    if s._looks_real(s.ncbi_api_key):
        params["api_key"] = s.ncbi_api_key
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{NCBI_BASE}/{path}", params=params)
        if r.is_error:
            # httpx puts the full URL, API key included, in its own error message.
            raise RuntimeError(f"NCBI answered with HTTP {r.status_code}")
        return r.json()


def _slim_clinvar(doc: dict) -> dict:
    germ = doc.get("germline_classification") or {}
    return {
        "accession": doc.get("accession"),
        "title": doc.get("title"),
        "significance": germ.get("description"),
        "review_status": germ.get("review_status") or "",
        "last_evaluated": (germ.get("last_evaluated") or "").split(" ")[0].replace("/", "-") or None,
        "conditions": list(dict.fromkeys(
            t["trait_name"] for t in germ.get("trait_set") or []
            if t.get("trait_name") not in (None, "", "not provided", "not specified"))),
        "spdis": [x.get("canonical_spdi") for x in doc.get("variation_set") or []],
    }


async def _clinvar_near(v: VariantInput) -> dict:
    """Every ClinVar record in the few bases around the variant (enough to cover its codon)."""
    m = trim(v.pos, v.ref, v.alt)
    low, high = max(1, m.pos - 2), m.pos + max(len(m.ref), 1) + 1
    term = f"{bare_chrom(v.chrom)}[chr] AND {low}:{high}[chrpos38]"
    found = (await ncbi_get("esearch.fcgi", {"db": "clinvar", "term": term, "retmax": 200}))["esearchresult"]
    if found.get("ERROR"):
        raise RuntimeError(f"ClinVar search failed: {found['ERROR']}")
    ids = found.get("idlist") or []
    if not ids:
        return {"records": []}
    docs = (await ncbi_get("esummary.fcgi", {"db": "clinvar", "id": ",".join(ids)}))["result"]
    return {"records": [_slim_clinvar(docs[i]) for i in ids if i in docs]}


async def fetch_clinvar(v: VariantInput, ann: VEPAnnotation | None) -> ClinVarRecord:
    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="clinvar",
        fetcher=lambda: _clinvar_near(v),
    )
    return select_clinvar(raw["records"], v, ann)


def _stars(rec: dict) -> int | None:
    return STARS.get(rec["review_status"].lower().strip())


def select_clinvar(records: list[dict], v: VariantInput, ann: VEPAnnotation | None) -> ClinVarRecord:
    """The record for exactly this allele, plus other variants at the same amino acid."""
    single = [r for r in records if len(r["spdis"]) == 1]  # leave out haplotypes
    exact = [r for r in single if matches_spdi(v, r["spdis"][0])]
    # One allele can have more than one record. Prefer the best reviewed, then the oldest.
    exact.sort(key=lambda r: (-(_stars(r) or 0), r["accession"] or ""))

    neighbours: list[ClinVarNeighbour] = []
    ours = ann.aa_change if ann else None
    if ours and ours.get("alt") and ours["alt"] != "Ter":
        for r in single:
            if r in exact:
                continue
            theirs = parse_hgvs_p(r["title"])
            if not theirs or not theirs["alt"] or theirs["alt"] == "Ter":
                continue
            if (theirs["ref"], theirs["position"]) != (ours["ref"], ours["position"]):
                continue
            neighbours.append(ClinVarNeighbour(
                accession=r["accession"], title=r["title"],
                hgvs_p=f"p.{theirs['ref']}{theirs['position']}{theirs['alt']}",
                clinical_significance=r["significance"], star_rating=_stars(r),
                same_amino_acid_change=theirs["alt"] == ours["alt"],
            ))

    if not exact:
        return ClinVarRecord(same_residue=neighbours)
    best = exact[0]
    return ClinVarRecord(
        clinical_significance=best["significance"],
        review_status=best["review_status"],
        star_rating=_stars(best),
        conditions=best["conditions"],
        last_evaluated=best["last_evaluated"],
        accession=best["accession"],
        title=best["title"],
        same_residue=neighbours,
    )


# ---------- UniProt features ----------

@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=6), reraise=True)
async def _uniprot_get(accession: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"https://rest.uniprot.org/uniprotkb/{accession}.json")
        r.raise_for_status()
        return r.json()


def _span(feature: dict) -> tuple[int | None, int | None]:
    loc = feature.get("location") or {}
    return (loc.get("start") or {}).get("value"), (loc.get("end") or {}).get("value")


async def fetch_uniprot(v: VariantInput, accession: str | None) -> dict:
    if not accession:
        return {}
    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="uniprot",
        fetcher=lambda: _uniprot_get(accession),
    )
    features = raw.get("features") or []

    def of(*types: str) -> list[dict]:
        out = []
        for f in features:
            begin, end = _span(f)
            if f.get("type") in types and begin and end:
                ligand = (f.get("ligand") or {}).get("name")
                label = f.get("description") or (f"{ligand} binding" if ligand else f["type"].lower())
                out.append({"type": f["type"], "description": label, "begin": begin, "end": end})
        return out

    return {
        "accession": accession,
        "name": (raw.get("proteinDescription") or {}).get("recommendedName", {}).get("fullName", {}).get("value"),
        "length": (raw.get("sequence") or {}).get("length"),
        "sequence": (raw.get("sequence") or {}).get("value"),
        "domains": of("Domain", "Region", "Motif"),
        "active_sites": of("Active site", "Binding site"),
        "disulfides": of("Disulfide bond"),
        "function": next((c.get("texts", [{}])[0].get("value") for c in raw.get("comments") or []
                          if c.get("commentType") == "FUNCTION"), None),
    }


# ---------- InterPro ----------

@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _interpro_get(accession: str) -> dict:
    url = f"https://www.ebi.ac.uk/interpro/api/entry/all/protein/UniProt/{accession}/"
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(url, params={"page_size": 100})
        if r.status_code == 404:
            return {"results": []}
        r.raise_for_status()
        return r.json()


async def fetch_interpro(v: VariantInput, accession: str | None) -> dict:
    if not accession:
        return {}
    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="interpro",
        fetcher=lambda: _interpro_get(accession),
    )
    out = []
    for entry in raw.get("results") or []:
        meta = entry.get("metadata") or {}
        out.append({
            "accession": meta.get("accession"),
            "name": meta.get("name"),
            "type": meta.get("type"),
            "source_database": meta.get("source_database"),
            "fragments": [
                {"start": frag.get("start"), "end": frag.get("end")}
                for prot in entry.get("proteins") or []
                for loc in prot.get("entry_protein_locations") or []
                for frag in loc.get("fragments") or []
            ],
        })
    return {"entries": out}
