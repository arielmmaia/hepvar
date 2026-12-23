"""Rewrites the report or explains one card for a clinician or a patient. Finished texts are kept."""
from __future__ import annotations

import json
from typing import AsyncIterator, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from backend.api.jobs import require_report
from backend.api.sse import text_stream
from backend.reasoning.prompts import evidence_json
from backend.reasoning.translate import stream_translate


router = APIRouter()

# Card name -> where its data sits in the evidence packet.
CARDS: dict[str, tuple[str, ...]] = {
    "aa_substitution": ("annotation", "aa_substitution"),
    "gnomad": ("gnomad",),
    "clinvar": ("clinvar",),
    "uniprot": ("uniprot",),
    "alphagenome": ("alphagenome",),
    "structure": ("structure",),
    "sequence_context": ("sequence_context",),
    "literature": ("literature",),
    "liver_context": ("liver_context",),
    "disease_spectrum": ("liver_context", "disease_spectrum"),
}


class TranslateRequest(BaseModel):
    target: Literal["synthesis", "card"]
    mode: Literal["clinician", "patient"]
    card: str | None = None


def _card_source(evidence: dict, card: str) -> str | None:
    node = evidence if card == "sequence_context" else json.loads(evidence_json(evidence))
    for key in CARDS[card]:
        node = (node or {}).get(key)
    return json.dumps(node, ensure_ascii=False) if node else None


def _context(evidence: dict) -> dict:
    ann, acmg = evidence.get("annotation") or {}, evidence.get("acmg") or {}
    return {k: v for k, v in {
        "gene": ann.get("gene_symbol"), "hgvs_c": ann.get("hgvs_c"), "hgvs_p": ann.get("hgvs_p"),
        "consequence": ann.get("consequence"), "hepvar_classification": acmg.get("label"),
        "clinvar": acmg.get("clinvar_message"),
    }.items() if v}


@router.post("/jobs/{job_id}/translate")
async def translate(job_id: str, req: TranslateRequest) -> EventSourceResponse:
    job, report = require_report(job_id)
    card = req.card if req.target == "card" else None
    if req.target == "card":
        if card not in CARDS:
            raise HTTPException(404, f"There is no card called {card!r}.")
        source = _card_source(report["evidence"], card)
    else:
        source = report.get("raw_synthesis_markdown")
    if not source:
        raise HTTPException(404, "There is nothing to rewrite here.")

    key = (req.mode, card)
    if key in job.rewrites:
        async def stored() -> AsyncIterator[str]:
            yield job.rewrites[key]
        return text_stream(stored())

    return text_stream(
        stream_translate(mode=req.mode, source_text=source, card_name=card, context=_context(report["evidence"])),
        on_complete=lambda text: job.rewrites.__setitem__(key, text),
    )
