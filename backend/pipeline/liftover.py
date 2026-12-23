"""GRCh37 and GRCh38: conversion, and a check for positions read on the wrong build."""
from __future__ import annotations

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from backend.cache.store import cached_fetch, variant_key
from backend.pipeline.variant import VariantError, bare_chrom, reverse_complement
from shared.schemas import LiftoverInfo, VariantInput


@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=6), reraise=True)
async def _ensembl_map(chrom: str, start: int, end: int, source: str, target: str) -> dict:
    url = f"https://rest.ensembl.org/map/human/{source}/{bare_chrom(chrom)}:{start}..{end}:1/{target}"
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(url, headers={"Accept": "application/json"})
        r.raise_for_status()
        return r.json()


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _gene_at(chrom: str, pos: int) -> str | None:
    """The gene at a GRCh38 position, protein-coding genes first."""
    url = f"https://rest.ensembl.org/overlap/region/human/{bare_chrom(chrom)}:{pos}-{pos}"
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(url, params={"feature": "gene"}, headers={"Accept": "application/json"})
        r.raise_for_status()
        genes = r.json() or []
    genes.sort(key=lambda g: g.get("biotype") != "protein_coding")
    return genes[0].get("external_name") if genes else None


async def to_grch38(v: VariantInput) -> VariantInput:
    """Convert a GRCh37 variant to GRCh38, the build every later step works in."""
    if v.assembly == "GRCh38":
        return v
    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="to_grch38",
        fetcher=lambda: _ensembl_map(v.chrom, v.pos, v.pos + len(v.ref) - 1, "GRCh37", "GRCh38"),
    )
    mapped = [m["mapped"] for m in raw.get("mappings") or []]
    mapped = [m for m in mapped if m["seq_region_name"] == bare_chrom(v.chrom)]
    if len(mapped) != 1 or mapped[0]["end"] - mapped[0]["start"] != len(v.ref) - 1:
        raise VariantError(
            f"{v.chrom}:{v.pos} (GRCh37) has no single equivalent position in GRCh38, so it cannot be "
            "analysed. Please convert it by hand and enter the GRCh38 coordinates."
        )
    m = mapped[0]
    flipped = m["strand"] == -1
    if flipped and len(v.ref) != len(v.alt):
        raise VariantError(
            f"{v.chrom}:{v.pos} lies in a stretch that is inverted between GRCh37 and GRCh38. "
            "Please enter this insertion or deletion with its GRCh38 coordinates."
        )
    return VariantInput(
        chrom=v.chrom, pos=m["start"], assembly="GRCh38",
        ref=reverse_complement(v.ref) if flipped else v.ref,
        alt=reverse_complement(v.alt) if flipped else v.alt,
    )


async def build_check(entered: VariantInput, working: VariantInput, gene_symbol: str | None) -> LiftoverInfo:
    """The same variant in the other build, and what the typed number would mean in it.

    A position copied from a report made on one build and read on the other usually
    lands in a different gene. We show that gene, so that a mix-up is easy to spot.
    """
    key = variant_key(entered.chrom, entered.pos, entered.ref, entered.alt, entered.assembly)
    other = "GRCh37" if entered.assembly == "GRCh38" else "GRCh38"

    async def fetcher() -> dict:
        if entered.assembly == "GRCh38":
            there = await _ensembl_map(entered.chrom, entered.pos, entered.pos, "GRCh38", "GRCh37")
            other_pos = next((m["mapped"]["start"] for m in there.get("mappings") or []), None)
            # Reading the typed number as GRCh37 means looking up where that number is in GRCh38.
            misread = await _ensembl_map(entered.chrom, entered.pos, entered.pos, "GRCh37", "GRCh38")
            misread_pos = next((m["mapped"]["start"] for m in misread.get("mappings") or []), None)
        else:
            other_pos, misread_pos = working.pos, entered.pos
        gene = await _gene_at(entered.chrom, misread_pos) if misread_pos else None
        return {"target_pos": other_pos, "wrong_assembly_gene": gene}

    raw = await cached_fetch(variant_key_str=key, source="liftover", fetcher=fetcher)
    wrong_gene = raw.get("wrong_assembly_gene")
    return LiftoverInfo(
        source_assembly=entered.assembly,
        source_pos=entered.pos,
        target_assembly=other,
        target_pos=raw.get("target_pos"),
        target_chrom=entered.chrom,
        wrong_assembly_gene=wrong_gene,
        ambiguity_warning=bool(gene_symbol and wrong_gene and wrong_gene.upper() != gene_symbol.upper()),
    )
