"""Streams Claude's text to the browser as `delta`, `done` and `error` events."""
from __future__ import annotations

import json
import logging
from typing import AsyncIterator, Callable, Literal

from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from backend.reasoning.claude import ClaudeError


log = logging.getLogger(__name__)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Question(BaseModel):
    history: list[ChatTurn] = []
    question: str = Field(min_length=1, max_length=8000)


def _event(kind: str, text: str = "") -> dict:
    return {"data": json.dumps({"type": kind, "text": text})}


def text_stream(pieces: AsyncIterator[str], on_complete: Callable[[str], None] | None = None) -> EventSourceResponse:
    """`on_complete` gets the full text, and only if the answer finished without an error."""
    async def events() -> AsyncIterator[dict]:
        full: list[str] = []
        try:
            async for piece in pieces:
                full.append(piece)
                yield _event("delta", piece)
        except ClaudeError as exc:
            yield _event("error", str(exc))
            return
        except Exception:
            log.exception("text stream failed")
            yield _event("error", "Something went wrong inside HepVar. The details are in the server log.")
            return
        if on_complete:
            on_complete("".join(full))
        yield _event("done")

    return EventSourceResponse(events())
