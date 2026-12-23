"""Follow-up questions about a finished report."""
from __future__ import annotations

from typing import AsyncIterator

from backend.reasoning import claude
from backend.reasoning.prompts import CHAT_AUDIENCE, CHAT_SYSTEM, chat_messages


async def stream_chat(
    *, evidence: dict, report_markdown: str | None, history: list[dict], question: str, mode: str,
) -> AsyncIterator[str]:
    async for kind, text in claude.stream(
        system=CHAT_SYSTEM + CHAT_AUDIENCE[mode],
        messages=chat_messages(evidence, report_markdown, history, question),
        max_tokens=10_000, effort="medium", purpose="chat",
    ):
        if kind == "text":
            yield text
