from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sse_starlette.sse import EventSourceResponse

from backend.api.sse import Question, text_stream
from backend.reasoning.setup_chat import stream_setup_chat
from backend.setup.keystore import current_status


router = APIRouter()


@router.post("/setup/chat")
async def setup_chat(req: Question) -> EventSourceResponse:
    status = current_status()
    if status["anthropic"] != "configured":
        raise HTTPException(425, "The setup assistant needs the Anthropic key first.")
    return text_stream(stream_setup_chat([m.model_dump() for m in req.history], req.question, status))
