"""Structure: the AlphaFold model, its confidence at the residue, and AlphaMissense.

There is no folding of the mutant protein. AlphaFold and ESMFold are not built to predict
the effect of a single substitution, so a "mutant structure" would look like evidence
without being any.
"""
from __future__ import annotations

import logging

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from backend.cache.store import cached_fetch, variant_key
from backend.pipeline.genes import curated_functional_site
from shared.schemas import StructuralAnalysis, VariantInput, VEPAnnotation


log = logging.getLogger(__name__)

AF_API = "https://alphafold.ebi.ac.uk/api/prediction/{acc}"
ALPHAMISS_API = "https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-aa-substitutions.csv"


def af_pdb_url(accession: str, version: int = 6) -> str:
    return f"https://alphafold.ebi.ac.uk/files/AF-{accession}-F1-model_v{version}.pdb"


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _af_meta(accession: str) -> dict:
    """Fetches the AF-EBI prediction metadata; returns the first model entry (or {})."""
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(AF_API.format(acc=accession))
        r.raise_for_status()
        data = r.json()
        return data[0] if isinstance(data, list) and data else {}


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=6), reraise=True)
async def _af_pdb_via_meta(accession: str) -> tuple[str, str]:
    """Returns (pdb_text, pdb_url) using the latest version reported by the API."""
    meta = await _af_meta(accession)
    url = meta.get("pdbUrl") or af_pdb_url(accession, meta.get("latestVersion") or 6)
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(url)
        r.raise_for_status()
        return r.text, url


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _alphamissense_lookup(accession: str, change: str) -> dict:
    """The row for `change` (e.g. "Y1043C") in the AlphaFold DB substitution table.

    CSV columns: protein_variant, am_pathogenicity, am_class (LBen, Amb or LPath). The
    reference residue has to match too: a table numbered on another isoform must not
    answer for ours.
    """
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(ALPHAMISS_API.format(acc=accession))
        if r.status_code == 404:
            return {"score": None, "class": None}
        r.raise_for_status()
    for line in r.text.splitlines():
        parts = line.strip().split(",")
        if len(parts) >= 3 and parts[0] == change:
            return {"score": float(parts[1]), "class": parts[2].strip()}
    return {"score": None, "class": None}


def _plddt_from_pdb(pdb_text: str, target_residue: int | None = None) -> tuple[float | None, float | None]:
    """Returns (mean_plddt, residue_plddt). residue_plddt is None unless target_residue
    is provided and present in the PDB. AlphaFold encodes pLDDT in the B-factor column."""
    vals: list[float] = []
    seen_residues: set[tuple[str, int]] = set()
    target: float | None = None
    for line in pdb_text.splitlines():
        if not line.startswith("ATOM"):
            continue
        if line[12:16].strip() != "CA":
            continue
        chain = line[21]
        try:
            resnum = int(line[22:26])
            b = float(line[60:66])
        except ValueError:
            continue
        key = (chain, resnum)
        if key in seen_residues:
            continue
        seen_residues.add(key)
        vals.append(b)
        if target_residue is not None and resnum == target_residue and target is None:
            target = round(b, 1)
    mean = round(sum(vals) / len(vals), 1) if vals else None
    return mean, target


def _plddt_band(plddt: float | None) -> str | None:
    """AlphaFold pLDDT confidence bands (DeepMind 2021 specification)."""
    if plddt is None:
        return None
    if plddt >= 90:
        return "very high"
    if plddt >= 70:
        return "confident"
    if plddt >= 50:
        return "low"
    return "very low"


async def analyse_structure(
    v: VariantInput,
    ann: VEPAnnotation | None,
    uniprot: dict | None,
    interpro: dict | None,
) -> StructuralAnalysis:
    aa = (ann.aa_change if ann else None) or {}
    position, ref_aa, alt_aa = aa.get("position"), aa.get("ref1letter"), aa.get("alt1letter")
    accession = ann.uniprot_accession if ann else None
    out = StructuralAnalysis(
        uniprot_accession=accession,
        alphamissense_score=ann.alphamissense if ann else None,
        alphamissense_class=ann.alphamissense_class if ann else None,
    )

    # Curated sites are numbered on the MANE transcript, so they do not depend on UniProt.
    site = curated_functional_site(ann.gene_symbol if ann else None, position)
    if site and alt_aa not in site.get("tolerated", []):
        out.functional_site = f"{site['name']} ({site['basis']})"
        out.functional_site_source = site["source"]
    if not accession:
        return out

    sequence = (uniprot or {}).get("sequence") or ""
    if position and sequence and sequence[position - 1:position] != ref_aa:
        out.numbering_mismatch = True
        return out

    if position:
        out.domain_at_position = _domain_at(interpro, position)
        if out.functional_site is None and alt_aa:
            hit = next((s for s in (uniprot or {}).get("active_sites") or []
                        if s["begin"] <= position <= s["end"]), None)
            if hit:
                span = str(hit["begin"]) if hit["begin"] == hit["end"] else f"{hit['begin']}-{hit['end']}"
                out.functional_site = f"{hit['type'].lower()} (residue {span}): {hit['description']}"
                out.functional_site_source = f"UniProt {accession}"
        # A disulfide's begin and end are its two cysteines, not a range.
        out.in_disulfide_bond = ref_aa == "C" and any(
            position in (d["begin"], d["end"]) for d in (uniprot or {}).get("disulfides") or [])

    key = variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly)

    async def fetch_model() -> dict:
        pdb, url = await _af_pdb_via_meta(accession)
        return {"pdb": pdb, "url": url}

    # A missing model or score should not hide the site annotation found above.
    try:
        model = await cached_fetch(variant_key_str=key, source="af_ref", fetcher=fetch_model)
        out.af_pdb_url = model.get("url")
        out.af_mean_plddt, out.variant_residue_plddt = _plddt_from_pdb(model.get("pdb") or "", position)
        out.variant_residue_plddt_band = _plddt_band(out.variant_residue_plddt)
    except Exception as exc:
        log.warning("AlphaFold model unavailable: %s", exc)

    if out.alphamissense_score is None and ann.consequence == "missense_variant" and alt_aa:
        try:
            am = await cached_fetch(
                variant_key_str=key, source="alphamissense",
                fetcher=lambda: _alphamissense_lookup(accession, f"{ref_aa}{position}{alt_aa}"),
            )
            out.alphamissense_score, out.alphamissense_class = am.get("score"), am.get("class")
        except Exception as exc:
            log.warning("AlphaMissense unavailable: %s", exc)
    return out


def _domain_at(interpro: dict | None, position: int) -> str | None:
    for entry in (interpro or {}).get("entries") or []:
        if (entry.get("type") or "").lower() != "domain":
            continue
        for frag in entry["fragments"]:
            if frag["start"] and frag["end"] and frag["start"] <= position <= frag["end"]:
                return entry.get("name")
    return None
