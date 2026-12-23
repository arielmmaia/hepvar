"""Liver context: the curated gene panel and disease spectrum, GTEx liver expression, pathways."""
from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache
from pathlib import Path

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from backend.cache.store import cached_fetch, variant_key
from backend.pipeline.genes import panel_entry
from shared.schemas import DiseaseEntity, LiverContext, VariantInput


@lru_cache
def _disease_spectrum() -> dict[str, list[dict]]:
    p = Path(__file__).resolve().parent.parent / "data" / "disease_spectrum.json"
    raw = json.loads(p.read_text())
    return {k: v for k, v in raw.items() if not k.startswith("_")}


log = logging.getLogger(__name__)


GTEX = "https://gtexportal.org/api/v2"


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _gtex_median(gene_symbol: str) -> float | None:
    """Median liver expression in TPM (GTEx v8).

    The expression endpoint only accepts GENCODE ids with a version, so look that up first.
    """
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(f"{GTEX}/reference/gene", params={
            "geneId": gene_symbol, "gencodeVersion": "v26", "genomeBuild": "GRCh38/hg38"})
        r.raise_for_status()
        gene = next((g for g in r.json().get("data") or [] if g.get("geneSymbol") == gene_symbol), None)
        if gene is None:
            return None
        r = await c.get(f"{GTEX}/expression/medianGeneExpression", params={
            "gencodeId": gene["gencodeId"], "tissueSiteDetailId": "Liver", "datasetId": "gtex_v8"})
        r.raise_for_status()
        rows = r.json().get("data") or []
    return rows[0].get("median") if rows else None


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _reactome_pathways(accession: str) -> list[str]:
    url = f"https://reactome.org/ContentService/data/mapping/UniProt/{accession}/pathways"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(url, params={"species": 9606})
        if r.status_code == 404:  # Reactome's way of saying the protein is in no pathway
            return []
        r.raise_for_status()
        return [p["displayName"].strip() for p in r.json() if p.get("displayName")][:8]


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _kegg_pathways(gene_symbol: str) -> list[str]:
    async with httpx.AsyncClient(timeout=15) as c:
        async def rows(path: str) -> list[list[str]]:
            r = await c.get(f"https://rest.kegg.jp/{path}")
            r.raise_for_status()
            return [line.split("\t") for line in r.text.splitlines() if "\t" in line]

        # A row looks like "hsa:5244<TAB>ABCB4, MDR3, PGY3; ATP binding cassette ...". The
        # search is free text, so insist that the symbol is one of the gene's own names.
        gene_id = None
        for row in await rows(f"find/hsa/{gene_symbol}"):
            names = [n.strip() for n in row[-1].split(";")[0].split(",")]
            if gene_symbol in names:
                gene_id = row[0]
                break
        if not gene_id:
            return []
        ids = [r[1].replace("path:", "") for r in await rows(f"link/pathway/{gene_id}")]
        names = {r[0].replace("path:", ""): r[1] for r in await rows("list/pathway/hsa")}
    return [names.get(i, i).replace(" - Homo sapiens (human)", "") for i in ids][:8]


async def fetch_liver_context(v: VariantInput, gene_symbol: str | None, accession: str | None) -> LiverContext:
    if not gene_symbol:
        return LiverContext()
    entry = panel_entry(gene_symbol)

    async def fetcher() -> dict:
        lookups = {
            "gtex": _gtex_median(gene_symbol),
            "reactome": _reactome_pathways(accession) if accession else None,
            "kegg": _kegg_pathways(gene_symbol),
        }
        wanted = {k: c for k, c in lookups.items() if c is not None}
        results = dict(zip(wanted, await asyncio.gather(*wanted.values(), return_exceptions=True)))
        # Background information only: one failing source must not hide the others.
        failed = {k: str(r) for k, r in results.items() if isinstance(r, Exception)}
        for name, why in failed.items():
            log.warning("%s unavailable for %s: %s", name, gene_symbol, why)
        out = {k: (None if k in failed else r) for k, r in results.items()}
        if failed:
            out["error"] = ", ".join(sorted(failed))  # keeps a partial answer out of the cache
        return out

    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="liver_context", fetcher=fetcher,
    )
    symbol = entry["symbol"] if entry else gene_symbol
    return LiverContext(
        in_panel=entry is not None,
        panel_entry=entry,
        gtex_liver_tpm=raw.get("gtex"),
        reactome_pathways=raw.get("reactome") or [],
        kegg_pathways=raw.get("kegg") or [],
        disease_spectrum=[DiseaseEntity(**d) for d in _disease_spectrum().get(symbol, [])],
    )
