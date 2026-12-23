from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

from backend.api.jobs import require_report
from backend.api.sse import Question, text_stream
from backend.reasoning.chat import stream_chat


router = APIRouter()


class ChatRequest(Question):
    jobId: str
    mode: Literal["technical", "clinician", "patient"] = "technical"


@router.post("/chat")
async def chat(req: ChatRequest) -> EventSourceResponse:
    _, report = require_report(req.jobId)
    return text_stream(stream_chat(
        evidence=report["evidence"], report_markdown=report.get("raw_synthesis_markdown"),
        history=[m.model_dump() for m in req.history], question=req.question, mode=req.mode,
    ))
