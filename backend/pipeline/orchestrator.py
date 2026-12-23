"""Runs the pipeline: annotate first, then every other source, then the ACMG rules, then the
written synthesis."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from backend.pipeline.acmg import classify
from backend.pipeline.alphagenome import predict_alphagenome
from backend.pipeline.annotate import annotate_variant, normalise_indel
from backend.pipeline.databases import fetch_clinvar, fetch_gnomad, fetch_interpro, fetch_uniprot
from backend.pipeline.liftover import build_check, to_grch38
from backend.pipeline.literature import search_literature
from backend.pipeline.liver_context import fetch_liver_context
from backend.pipeline.sequence_context import build_sequence_context
from backend.pipeline.structure import analyse_structure
from backend.pipeline.variant import VariantError
from backend.reasoning.synthesizer import stream_synthesis
from shared.schemas import (
    EvidencePacket, Report, SourceResult, SynthesisSection, VariantInput, VEPAnnotation,
)


log = logging.getLogger(__name__)
Emitter = Callable[[dict], Awaitable[None]]


class PipelineError(RuntimeError):
    """No report can be made. The message is shown to the user as it is."""


def _has_content(data: Any) -> bool:
    if hasattr(data, "model_dump"):
        ignore = {"flags", "liver_tracks_used"}
        return any(v not in (None, False, [], {}) for k, v in data.model_dump().items() if k not in ignore)
    return bool(data)


def _summarise_for_event(data: Any) -> dict:
    """JSON-native, compact payload for the live stream. The full data is in the final report."""
    if hasattr(data, "model_dump"):
        return data.model_dump(mode="json")
    if isinstance(data, list):
        return {"count": len(data), "items": [d.model_dump(mode="json") for d in data[:10]]}
    if isinstance(data, dict):
        return {k: v[:800] + "…" if isinstance(v, str) and len(v) > 800 else v for k, v in data.items()}
    return {}


class _Run:
    """Runs named steps, reports each one to the browser and remembers how it went."""

    def __init__(self, emit: Emitter):
        self.emit = emit
        self.sources: list[SourceResult] = []

    async def step(self, name: str, coro: Awaitable[Any]) -> Any:
        """The step's result, or None if it failed. The failure is recorded, never hidden."""
        started = time.time()
        await self.emit({"type": "step", "name": name, "status": "running"})
        try:
            data = await coro
        except Exception as exc:
            elapsed = int((time.time() - started) * 1000)
            log.warning("step %s failed: %s", name, exc)
            self.sources.append(SourceResult(name=name, status="error", error=str(exc), elapsed_ms=elapsed))
            await self.emit({"type": "step", "name": name, "status": "error", "error": str(exc),
                             "elapsed_ms": elapsed})
            if name == "annotate":
                raise
            return None
        elapsed = int((time.time() - started) * 1000)
        status = "ok" if _has_content(data) else "missing"
        self.sources.append(SourceResult(
            name=name, status=status, confidence="high" if status == "ok" else "missing", elapsed_ms=elapsed))
        await self.emit({"type": "step", "name": name, "status": status,
                         "data": _summarise_for_event(data), "elapsed_ms": elapsed})
        return data


async def _annotate(entered: VariantInput) -> tuple[VariantInput, VEPAnnotation]:
    """Settle which variant this is, on GRCh38, before anything is looked up about it."""
    working = await normalise_indel(await to_grch38(entered))
    return working, await annotate_variant(working)


async def gather_evidence(entered: VariantInput, emit: Emitter) -> EvidencePacket:
    """Everything except the written synthesis."""
    run = _Run(emit)
    settled: dict[str, VariantInput] = {}

    async def annotate() -> VEPAnnotation:
        settled["variant"], ann = await _annotate(entered)
        return ann

    # Without a verified gene and protein change nothing later means anything, so this
    # is the one step whose failure ends the run.
    try:
        ann: VEPAnnotation = await run.step("annotate", annotate())
    except VariantError:
        raise
    except Exception as exc:
        raise PipelineError(
            "Ensembl, which identifies the gene and the protein change, could not be reached. "
            "No report was produced. Please try again in a few minutes."
        ) from exc

    v = settled["variant"]
    ev = EvidencePacket(variant=v, annotation=ann)
    gene, accession = ann.gene_symbol, ann.uniprot_accession

    (
        ev.liftover, ev.liver_context, ev.gnomad, ev.clinvar, ev.uniprot, ev.interpro, literature, ev.alphagenome,
    ) = await asyncio.gather(
        run.step("liftover", build_check(entered, v, gene)),
        run.step("liver_context", fetch_liver_context(v, gene, accession)),
        run.step("gnomad", fetch_gnomad(v)),
        run.step("clinvar", fetch_clinvar(v, ann)),
        run.step("uniprot", fetch_uniprot(v, accession)),
        run.step("interpro", fetch_interpro(v, accession)),
        run.step("literature", search_literature(v, ann)),
        run.step("alphagenome", predict_alphagenome(v)),
    )
    ev.literature = literature or []
    ev.structure = await run.step("structure", analyse_structure(v, ann, ev.uniprot, ev.interpro))

    aa = ann.aa_change or {}
    ev.sequence_context = build_sequence_context(
        accession=accession,
        sequence=(ev.uniprot or {}).get("sequence"),
        aa_position=aa.get("position"),
        aa_ref=aa.get("ref1letter"),
        aa_alt=aa.get("alt1letter"),
        uniprot=ev.uniprot,
        interpro=ev.interpro,
    )
    if ev.sequence_context is not None:
        await emit({"type": "step", "name": "sequence_context", "status": "ok",
                    "data": ev.sequence_context.model_dump(mode="json")})

    ev.sources = run.sources
    ev.acmg = classify(ev)
    ev.sources.append(SourceResult(name="acmg", status="ok", confidence="high"))
    await emit({"type": "step", "name": "acmg", "status": "ok", "data": ev.acmg.model_dump(mode="json")})
    return ev


async def run_pipeline(variant: VariantInput, emit: Emitter) -> Report:
    """Run everything. Raises VariantError or PipelineError when no report can be made."""
    await emit({"type": "step", "name": "pipeline", "status": "running",
                "data": {"message": "HepVar pipeline started for "
                          f"{variant.chrom}:{variant.pos} {variant.ref}>{variant.alt} ({variant.assembly})"}})
    ev = await gather_evidence(variant, emit)

    synthesis = SynthesisSection()
    raw_md_parts: list[str] = []
    thinking_parts: list[str] = []
    try:
        await emit({"type": "step", "name": "synthesis", "status": "running"})
        async for chunk in stream_synthesis(ev):
            text = chunk.get("text") or ""
            if chunk["kind"] == "thinking_delta":
                thinking_parts.append(text)
                await emit({"type": "thinking_delta", "text": text})
            elif chunk["kind"] == "reasoning_delta":
                raw_md_parts.append(text)
                await emit({"type": "reasoning_delta", "text": text})
        synthesis = _parse_sections("".join(raw_md_parts))
        await emit({"type": "step", "name": "synthesis", "status": "ok"})
    except Exception as exc:
        log.warning("synthesis failed: %s", exc)
        await emit({"type": "step", "name": "synthesis", "status": "error", "error": str(exc)})

    return Report(
        job_id="",  # filled in by the route
        variant=variant,
        evidence=ev,
        synthesis=synthesis,
        raw_synthesis_markdown="".join(raw_md_parts) or None,
        thinking_log="".join(thinking_parts) or None,
    )


def _parse_sections(md: str) -> SynthesisSection:
    """Coarse heading-based parse (fallback when the model emits prose without delimiters)."""
    headings = [
        ("verdict", ["VERDICT"]),
        ("evidence_synthesis", ["EVIDENCE SYNTHESIS", "SYNTHESIS"]),
        ("conflict_resolution", ["CONFLICT RESOLUTION", "CONFLICTS"]),
        ("evidence_gaps", ["EVIDENCE GAPS", "META-COGNITION", "GAPS"]),
        ("clinical_recommendation", ["CLINICAL RECOMMENDATION", "RECOMMENDATION", "NEXT STEPS"]),
    ]
    out = SynthesisSection()
    lines = md.splitlines()
    current = None
    buf: dict[str, list[str]] = {k: [] for k, _ in headings}

    def detect(line: str) -> str | None:
        u = line.strip().lstrip("#*- ").upper().rstrip(":")
        for key, keys in headings:
            for k in keys:
                if u.startswith(k):
                    return key
        return None

    for line in lines:
        h = detect(line)
        if h:
            current = h
            continue
        if current:
            buf[current].append(line)
    for k, _ in headings:
        text = "\n".join(buf[k]).strip()
        if text:
            setattr(out, k, text)
    return out
