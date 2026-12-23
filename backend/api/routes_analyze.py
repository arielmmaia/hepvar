from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Header, Request
from sse_starlette.sse import EventSourceResponse

from backend.api.jobs import Job, create_job, require_job, require_report
from backend.pipeline.orchestrator import PipelineError, run_pipeline
from backend.pipeline.variant import VariantError
from shared.schemas import VariantInput


log = logging.getLogger(__name__)
router = APIRouter()


@router.post("/analyze")
async def analyze(variant: VariantInput, background_tasks: BackgroundTasks) -> dict:
    job = create_job()
    background_tasks.add_task(_run_job, job, variant)
    return {"jobId": job.id}


async def _run_job(job: Job, variant: VariantInput) -> None:
    try:
        report = await run_pipeline(variant, job.emit)
        report.job_id = job.id
        job.report = report.model_dump(mode="json")
        await job.emit({"type": "done", "data": job.report})
    except (VariantError, PipelineError) as exc:
        await job.emit({"type": "error", "text": str(exc)})
    except Exception:
        log.exception("analysis failed")
        await job.emit({"type": "error",
                        "text": "Something went wrong inside HepVar. The details are in the server log."})
    finally:
        job.finish()


@router.get("/jobs/{job_id}/stream")
async def stream(
    job_id: str,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> EventSourceResponse:
    """Progress events. A browser that reconnects sends the last id it saw and continues after it."""
    job = require_job(job_id)
    start = int(last_event_id) + 1 if last_event_id and last_event_id.isdigit() else 0

    async def events() -> AsyncIterator[dict]:
        cursor = start
        while not await request.is_disconnected():
            changed = job.changed
            while cursor < len(job.events):
                yield {"id": str(cursor), "data": json.dumps(job.events[cursor])}
                cursor += 1
            if job.finished:
                return
            try:
                await asyncio.wait_for(changed.wait(), timeout=15)
            except asyncio.TimeoutError:
                yield {"event": "ping", "data": "{}"}

    return EventSourceResponse(events())


@router.get("/jobs/{job_id}/report")
async def report(job_id: str) -> dict:
    return require_report(job_id)[1]
