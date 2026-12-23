"""Ensembl VEP annotation: gene, transcript, HGVS names, consequence and predictor scores.

Works on GRCh38 only. GRCh37 input is converted first (see liftover.py).
"""
from __future__ import annotations

import logging
import re

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from backend.cache.store import cached_fetch, variant_key
from backend.pipeline.aa_properties import compare as aa_compare
from backend.pipeline.genes import panel_entry
from backend.pipeline.variant import (
    VariantError, bare_chrom, check_reference, left_align, reverse_complement, trim, vep_region,
)
from shared.schemas import (
    SpliceAIScores, TranscriptConsequence, TranscriptStructure, VariantInput, VEPAnnotation,
)


log = logging.getLogger(__name__)

ENSEMBL = "https://rest.ensembl.org"

THREE_TO_ONE = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C",
    "Gln": "Q", "Glu": "E", "Gly": "G", "His": "H", "Ile": "I",
    "Leu": "L", "Lys": "K", "Met": "M", "Phe": "F", "Pro": "P",
    "Ser": "S", "Thr": "T", "Trp": "W", "Tyr": "Y", "Val": "V",
    "Ter": "*", "Sec": "U", "Pyl": "O",
}


def parse_hgvs_p(hgvs_p: str | None) -> dict | None:
    """Residue and position from a protein name.

    `alt` is None for frameshifts, in-frame indels and anything else that is not one
    residue replacing another: "p.Met285ProfsTer2" is not a Met-to-Pro substitution.
    """
    m = re.search(r"p\.\(?([A-Z][a-z]{2})(\d+)([^)]*)", hgvs_p or "")
    if not m or m.group(3) in ("", "=", "%3D"):
        return None
    ref3, change = m.group(1), m.group(3)
    alt3 = "Ter" if change == "*" else change if change in THREE_TO_ONE else None
    return {
        "ref": ref3,
        "alt": alt3,
        "position": int(m.group(2)),
        "ref1letter": THREE_TO_ONE.get(ref3, "X"),
        "alt1letter": THREE_TO_ONE.get(alt3) if alt3 else None,
    }


@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=8), reraise=True)
async def _vep_call(region: str, allele: str) -> list:
    url = f"{ENSEMBL}/vep/human/region/{region}/{allele}"
    params = {
        "hgvs": 1, "uniprot": 1, "domains": 1, "canonical": 1, "mane": 1,
        "CADD": 1, "AlphaMissense": 1, "SpliceAI": 1, "numbers": 1, "protein": 1,
        "transcript_version": 1,
    }
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(url, params=params, headers={"Accept": "application/json"})
        r.raise_for_status()
        return r.json()


@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=8), reraise=True)
async def _sequence(chrom: str, start: int, end: int) -> str:
    url = f"{ENSEMBL}/sequence/region/human/{chrom}:{start}..{end}:1"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(url, headers={"Accept": "text/plain"})
        r.raise_for_status()
        return r.text.strip()


async def normalise_indel(v: VariantInput) -> VariantInput:
    """Check an indel against the genome and write it the way gnomAD does (left-aligned)."""
    if len(v.ref) == len(v.alt):
        return v
    flank = 200
    start = max(1, v.pos - flank)

    async def fetcher() -> dict:
        return {"start": start, "sequence": await _sequence(bare_chrom(v.chrom), start, v.pos + len(v.ref) - 1)}

    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="reference_sequence", fetcher=fetcher,
    )
    seq = raw["sequence"].upper()
    genome_ref = seq[v.pos - raw["start"]:]
    if genome_ref != v.ref:
        raise VariantError(
            f"The reference allele does not match the {v.assembly} genome: at {v.chrom}:{v.pos} the genome "
            f"has {genome_ref}, but you entered {v.ref}. Check the position, the alleles and the genome build. "
            "No report was produced, because it would describe a different variant."
        )
    m = trim(v.pos, v.ref, v.alt)
    return left_align(v, seq[: m.pos - raw["start"]])


# Ensembl's severity order, most severe first. Used when a transcript lists several terms.
_SEVERITY = [
    "transcript_ablation", "splice_acceptor_variant", "splice_donor_variant", "stop_gained",
    "frameshift_variant", "stop_lost", "start_lost", "transcript_amplification", "inframe_insertion",
    "inframe_deletion", "missense_variant", "protein_altering_variant", "splice_donor_5th_base_variant",
    "splice_region_variant", "splice_donor_region_variant", "splice_polypyrimidine_tract_variant",
    "incomplete_terminal_codon_variant", "start_retained_variant", "stop_retained_variant",
    "synonymous_variant", "coding_sequence_variant", "mature_miRNA_variant", "5_prime_UTR_variant",
    "3_prime_UTR_variant", "non_coding_transcript_exon_variant", "intron_variant",
    "NMD_transcript_variant", "non_coding_transcript_variant", "upstream_gene_variant",
    "downstream_gene_variant",
]
_RANK = {term: i for i, term in enumerate(_SEVERITY)}


def _worst_term(tx: dict) -> str | None:
    terms = tx.get("consequence_terms") or []
    return min(terms, key=lambda t: _RANK.get(t, len(_RANK))) if terms else None


def _outside_gene(tx: dict) -> bool:
    return _worst_term(tx) in (None, "upstream_gene_variant", "downstream_gene_variant")


def pick_transcript(txs: list[dict]) -> dict:
    """The transcript the report is about.

    First the gene: one the variant lies in rather than beside, a liver-panel gene over
    others, then the gene with the most severe effect. Then, within that gene, MANE
    Select, then Ensembl canonical, then protein-coding.
    """
    if not txs:
        return {}

    def gene_key(t: dict):
        rank = _RANK.get(_worst_term(t) or "", len(_RANK))
        return (_outside_gene(t), panel_entry(t.get("gene_symbol")) is None, not t.get("gene_symbol"), rank)

    best = min(txs, key=gene_key)
    same_gene = [t for t in txs if t.get("gene_id") == best.get("gene_id")]
    return min(same_gene, key=lambda t: (
        not t.get("mane_select"), not t.get("canonical"), t.get("biotype") != "protein_coding",
    ))


def _splice_scores(tx: dict) -> SpliceAIScores | None:
    raw = {k.upper(): v for k, v in (tx.get("spliceai") or {}).items()}
    deltas = [raw.get(k) for k in ("DS_AG", "DS_AL", "DS_DG", "DS_DL")]
    known = [d for d in deltas if d is not None]
    if not known:
        return None
    return SpliceAIScores(
        max_delta=max(known), acceptor_gain=deltas[0], acceptor_loss=deltas[1],
        donor_gain=deltas[2], donor_loss=deltas[3],
    )


async def annotate_variant(v: VariantInput) -> VEPAnnotation:
    """Annotate a GRCh38 variant. Raises VariantError when the reference allele is wrong."""
    region, allele = vep_region(v)
    payload = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="vep",
        fetcher=lambda: _vep_call(region, allele),
    )
    record = (payload[0] if isinstance(payload, list) else payload) if payload else {}
    if not record:
        raise RuntimeError("Ensembl returned no annotation for this position")

    # VEP never objects to a wrong reference allele. It quietly annotates whatever change
    # leads from the real genome to the alternate allele, so we have to check.
    check_reference(v, (record.get("allele_string") or "").split("/")[0])

    txs = record.get("transcript_consequences") or []
    main = pick_transcript(txs)
    hgvs_p = main.get("hgvsp")
    aa_change = parse_hgvs_p(hgvs_p)

    # The same genomic change can have different numbering in each isoform, so the
    # dashboard lists every transcript of the reported gene.
    transcripts: list[TranscriptConsequence] = []
    for t in txs:
        if not t.get("transcript_id") or (main.get("gene_id") and t.get("gene_id") != main.get("gene_id")):
            continue
        p = parse_hgvs_p(t.get("hgvsp"))
        transcripts.append(TranscriptConsequence(
            transcript_id=t.get("transcript_id"),
            transcript_biotype=t.get("biotype"),
            gene_symbol=t.get("gene_symbol"),
            canonical=bool(t.get("canonical")),
            mane_select=t.get("mane_select") or t.get("mane_plus_clinical"),
            refseq_match=t.get("refseq_match"),
            hgvs_c=t.get("hgvsc"),
            hgvs_p=t.get("hgvsp"),
            consequence=_worst_term(t),
            impact=t.get("impact"),
            aa_position=p.get("position") if p else None,
            aa_ref=p.get("ref1letter") if p else None,
            aa_alt=p.get("alt1letter") if p else None,
        ))
    transcripts.sort(key=lambda x: (
        x.transcript_id != main.get("transcript_id"), not x.mane_select, not x.canonical, x.transcript_id or "",
    ))

    strand = main.get("strand")
    reverse = strand == -1
    rs_id = next((cv["id"] for cv in record.get("colocated_variants") or []
                  if cv.get("id", "").startswith("rs") and _has_allele(cv, v)), None)

    raw_accession = (main.get("swissprot") or [None])[0]
    # VEP returns versioned accessions like "P21439.229"; UniProt REST redirects on those.
    accession = raw_accession.split(".")[0].split("-")[0] if raw_accession else None
    am = main.get("alphamissense") or {}

    structure = None
    if _worst_term(main) in TRUNCATING and main.get("transcript_id"):
        structure = await fetch_structure(v, main["transcript_id"])

    return VEPAnnotation(
        structure=structure,
        gene_symbol=main.get("gene_symbol"),
        transcript_id=main.get("transcript_id"),
        hgvs_c=main.get("hgvsc"),
        hgvs_p=hgvs_p,
        consequence=_worst_term(main),
        impact=main.get("impact"),
        rs_id=rs_id,
        uniprot_accession=accession,
        sift={"score": main.get("sift_score"), "prediction": main.get("sift_prediction")},
        polyphen={"score": main.get("polyphen_score"), "prediction": main.get("polyphen_prediction")},
        cadd=main.get("cadd_phred"),
        alphamissense=am.get("am_pathogenicity"),
        alphamissense_class=am.get("am_class"),
        spliceai=_splice_scores(main),
        exon=main.get("exon"),
        intron=main.get("intron"),
        aa_change=aa_change,
        aa_substitution=aa_compare(aa_change["ref1letter"], aa_change["alt1letter"]) if aa_change else None,
        transcripts=transcripts,
        gene_strand=strand,
        genomic_ref=v.ref,
        genomic_alt=v.alt,
        coding_ref=reverse_complement(v.ref) if reverse else v.ref,
        coding_alt=reverse_complement(v.alt) if reverse else v.alt,
    )


# Only these need the exon structure (see PVS1 in acmg.py).
TRUNCATING = {"stop_gained", "frameshift_variant", "splice_donor_variant", "splice_acceptor_variant"}


@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=8), reraise=True)
async def _transcript_lookup(transcript_id: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as c:
        # This endpoint does not take the version number ("ENST00000242839.10").
        r = await c.get(f"{ENSEMBL}/lookup/id/{transcript_id.split('.')[0]}", params={"expand": 1}, headers={"Accept": "application/json"})
        r.raise_for_status()
        t = r.json()
    return {"strand": t["strand"], "cds": [t["Translation"]["start"], t["Translation"]["end"]],
            "exons": [[e["start"], e["end"]] for e in t["Exon"]]}


def transcript_structure(raw: dict) -> TranscriptStructure:
    """From genome coordinates to lengths along the transcript."""
    low, high = raw["cds"]
    before = coding = 0
    for start, end in raw["exons"]:
        coding += max(0, min(end, high) - max(start, low) + 1)
        before += max(0, min(end, low - 1) - start + 1) if raw["strand"] == 1 else max(0, end - max(start, high + 1) + 1)
    return TranscriptStructure(
        exon_lengths=[end - start + 1 for start, end in raw["exons"]], cds_start=before, cds_length=coding)


async def fetch_structure(v: VariantInput, transcript_id: str) -> TranscriptStructure | None:
    try:
        raw = await cached_fetch(
            variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly), source="exons",
            fetcher=lambda: _transcript_lookup(transcript_id))
        return transcript_structure(raw)
    except Exception as exc:  # the classifier then falls back to a lower strength
        log.warning("exon lookup for %s failed: %s", transcript_id, exc)
        return None


def _has_allele(colocated: dict, v: VariantInput) -> bool:
    """dbSNP groups every change at a position under one rsID; ours must be in the list."""
    m = trim(v.pos, v.ref, v.alt)
    alleles = (colocated.get("allele_string") or "").split("/")
    return len(v.ref) != len(v.alt) or m.alt in alleles[1:]
