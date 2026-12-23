"""Literature search in PubMed and Europe PMC, in English and four Romance languages.

Portuguese, Spanish, Italian and French papers get their own search because case reports
from Latin America and southern Europe often appear only in regional journals and never
reach ClinVar.

Only titles and abstracts are searched. A variant that is mentioned just in a table or in
the full text will be missed, and nothing here reads what a paper concluded.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from backend.cache.store import cached_fetch, variant_key
from backend.pipeline.databases import ncbi_get
from backend.pipeline.genes import panel_entry
from shared.schemas import LiteratureHit, VariantInput, VEPAnnotation


log = logging.getLogger(__name__)


def _disease_terms(gene: str | None) -> list[str]:
    """Disease names for a panel gene, without their parenthetical suffixes."""
    diseases = (panel_entry(gene) or {}).get("diseases") or []
    clean = [re.sub(r"\s*\(.*\)\s*", "", d).strip() for d in diseases[:3]]
    return list(dict.fromkeys(d for d in clean if d))


def variant_names(ann: VEPAnnotation | None) -> list[str]:
    """The names a paper could use for this exact variant."""
    if not ann:
        return []
    names: list[str] = []
    aa = ann.aa_change
    if aa and aa.get("alt"):
        # "Ter", "X" and "*" are all in use for a stop codon.
        shorts = ["*", "X"] if aa["alt"] == "Ter" else [aa["alt1letter"]]
        names += [f"{aa['ref1letter']}{aa['position']}{x}" for x in shorts]      # Y1043C
        names.append(f"{aa['ref']}{aa['position']}{aa['alt']}")                  # Tyr1043Cys
    elif ann.hgvs_p and aa:
        names.append(ann.hgvs_p.split(":")[-1].removeprefix("p."))               # Met285ProfsTer2
    if ann.hgvs_c:
        names.append(ann.hgvs_c.split(":")[-1])                                  # c.3128A>G
    if ann.rs_id:
        names.append(ann.rs_id)
    return names


def build_queries(ann: VEPAnnotation | None) -> list[str]:
    """Searches to run, most specific first."""
    gene = ann.gene_symbol if ann else None
    if not gene:
        return []
    queries = [n if n.startswith("rs") else f'{gene} AND "{n}"' for n in variant_names(ann)]
    diseases = _disease_terms(gene)
    if diseases:
        queries.append(f"{gene} AND ({' OR '.join(f'{chr(34)}{d}{chr(34)}' for d in diseases)})")
    queries.append(f'{gene} AND ("case report" OR mutation OR variant)')
    return queries


def mentions(text: str, names: list[str]) -> bool:
    """Whole-token match, so that Y104C is not found inside Y1043C."""
    return any(re.search(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", text, re.IGNORECASE) for n in names)


_CASE_REPORT = re.compile(r"case report|caso cl[ií]nico|relato de caso|rapport de cas|cas clinique", re.IGNORECASE)
_FUNCTIONAL = re.compile(
    r"functional (?:study|studies|assay|analys[ie]s|characteri[sz]ation|impact|consequence)|"
    r"transport (?:assay|activity)|enzym(?:e|atic) activity|site-directed mutagenesis|"
    r"minigene|in vitro (?:expression|assay|study|studies)|expressed in (?:HEK|HepG2|COS|CHO|Sf9|HeLa|yeast)",
    re.IGNORECASE,
)


# ---------- Europe PMC ----------

@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=4), reraise=True)
async def _europepmc_search(query: str, page_size: int = 10) -> dict:
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    params = {
        "query": query, "format": "json", "pageSize": page_size,
        "resultType": "core",
    }
    async with httpx.AsyncClient(timeout=25) as c:
        r = await c.get(url, params=params)
        r.raise_for_status()
        return r.json()


def _hit(*, title: str, abstract: str | None, names: list[str], **fields) -> LiteratureHit:
    text = f"{title} {abstract or ''}"
    return LiteratureHit(
        title=title or "(no title)", abstract=abstract,
        mentions_variant=mentions(text, names),
        is_case_report=bool(_CASE_REPORT.search(text)),
        is_functional_study=bool(_FUNCTIONAL.search(text)),
        **fields,
    )


def _strip_tags(text: str | None) -> str | None:
    """Plain text. PubMed sends markup escaped (&lt;i&gt;), Europe PMC sends it as is."""
    if not text:
        return None
    text = re.sub(r"</?(?:i|b|em|strong|u|sub|sup)>", "", html.unescape(text), flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"</?[a-z][^<>]*>", " ", text, flags=re.I)).strip()


def _year(value) -> int | None:
    m = re.match(r"\d{4}", str(value or ""))
    return int(m.group()) if m else None


# PubMed's three-letter codes whose first two letters are not the two-letter code.
_LANG3 = {"por": "pt", "spa": "es", "fre": "fr", "chi": "zh", "ger": "de", "jpn": "ja", "pol": "pl", "tur": "tr",
          "cze": "cs", "dut": "nl", "gre": "el", "per": "fa", "rum": "ro", "slo": "sk", "swe": "sv", "ukr": "uk"}


def _language(code: str | None) -> str:
    code = (code or "eng").lower()
    return _LANG3.get(code[:3], code[:2])


async def search_europepmc(gene: str, queries: list[str], names: list[str]) -> list[LiteratureHit]:
    searches = [(q, 8) for q in queries]
    # Regional case reports in Romance languages rarely reach ClinVar, so look for them too.
    searches += [(f"{gene} AND LANG:{code}", 6) for code in ("por", "spa", "ita", "fre")]
    results = await asyncio.gather(
        *(_europepmc_search(q, page_size=n) for q, n in searches), return_exceptions=True)
    failures = [r for r in results if isinstance(r, Exception)]
    if len(failures) == len(results):
        raise RuntimeError(f"Europe PMC unavailable: {failures[0]}")
    return [
        _hit(
            title=_strip_tags(h.get("title")) or "", abstract=_strip_tags(h.get("abstractText")), names=names,
            pmid=h.get("pmid"), doi=h.get("doi"),
            journal=((h.get("journalInfo") or {}).get("journal") or {}).get("title"),
            year=_year(h.get("pubYear")), language=_language(h.get("language")), matched_aliases=[query],
        )
        for (query, _), raw in zip(searches, results) if not isinstance(raw, Exception)
        for h in (raw.get("resultList") or {}).get("result") or []
    ]


# ---------- PubMed Entrez ----------

async def search_pubmed(queries: list[str], names: list[str]) -> list[LiteratureHit]:
    """PubMed summaries carry no abstract, so these hits can only match on their title."""
    ids: dict[str, str] = {}
    for q in queries[:6]:  # one after another, to stay within NCBI's rate limit
        found = await ncbi_get("esearch.fcgi", {"db": "pubmed", "term": q, "retmax": 10})
        for i in (found.get("esearchresult") or {}).get("idlist") or []:
            ids.setdefault(i, q)
    if not ids:
        return []
    keep = list(ids)[:30]
    docs = (await ncbi_get("esummary.fcgi", {"db": "pubmed", "id": ",".join(keep)})).get("result") or {}
    return [
        _hit(
            title=_strip_tags(docs[i].get("title")) or "", abstract=None, names=names, pmid=i,
            doi=next((a["value"] for a in docs[i].get("articleids") or [] if a.get("idtype") == "doi"), None),
            journal=docs[i].get("fulljournalname") or docs[i].get("source"),
            year=_year(docs[i].get("pubdate")), language=_language((docs[i].get("lang") or ["eng"])[0]),
            matched_aliases=[ids[i]],
        )
        for i in keep if i in docs
    ]


# ---------- Ranking ----------

def _names_disease(text: str, diseases: list[str]) -> bool:
    generic = {"type", "syndrome", "disease", "deficiency", "hereditary"}
    words = {w.lower() for d in diseases for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", d)}
    return any(w in text for w in words - generic)


def rank(hits: list[LiteratureHit], gene: str, diseases: list[str]) -> list[LiteratureHit]:
    """Papers about this variant first, then papers about the gene and its liver disease."""
    out = []
    for h in hits:
        text = f"{h.title} {h.abstract or ''}".lower()
        about_gene, about_disease = gene.lower() in text, _names_disease(text, diseases)
        if not (about_gene or about_disease):
            continue  # also drops the same residue change in an unrelated protein
        h.relevance_score = round(
            10 * h.mentions_variant + 2 * h.is_functional_study + 2 * h.is_case_report
            + about_gene + about_disease + ((h.year or 0) >= 2018) * 0.5
            + min(len(h.abstract or ""), 800) / 1600, 2)
        out.append(h)
    out.sort(key=lambda h: h.relevance_score, reverse=True)
    return out[:25]


def deduplicate(hits: list[LiteratureHit]) -> list[LiteratureHit]:
    """Keep the copy with an abstract (Europe PMC comes first) and join the search terms."""
    seen: dict[str, LiteratureHit] = {}
    for h in hits:
        kept = seen.setdefault((h.pmid or h.doi or h.title).lower(), h)
        if kept is not h:
            kept.matched_aliases = list(dict.fromkeys(kept.matched_aliases + h.matched_aliases))
    return list(seen.values())


class Hits(list):
    """Search results; `incomplete` names an index that did not answer."""
    incomplete: str | None = None


async def search_literature(v: VariantInput, ann: VEPAnnotation | None) -> Hits:
    gene, queries, names = (ann.gene_symbol if ann else None), build_queries(ann), variant_names(ann)
    if not gene:
        return Hits()

    async def fetcher() -> dict:
        epmc, pubmed = await asyncio.gather(
            search_europepmc(gene, queries, names), search_pubmed(queries, names), return_exceptions=True)
        missing = [name for name, r in (("Europe PMC", epmc), ("PubMed", pubmed)) if isinstance(r, Exception)]
        if isinstance(epmc, Exception) and isinstance(pubmed, Exception):
            raise epmc
        hits = [h for r in (epmc, pubmed) if not isinstance(r, Exception) for h in r]
        ranked = rank(deduplicate(hits), gene, _disease_terms(gene))
        found = {"hits": [h.model_dump() for h in ranked]}
        return {**found, "error": f"{missing[0]} did not answer"} if missing else found

    raw = await cached_fetch(
        variant_key_str=variant_key(v.chrom, v.pos, v.ref, v.alt, v.assembly),
        source="literature", fetcher=fetcher,
    )
    hits = Hits(LiteratureHit(**h) for h in raw.get("hits") or [])
    hits.incomplete = raw.get("error")
    return hits
