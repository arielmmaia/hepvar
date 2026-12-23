"""The setup assistant. It knows which keys are set, never their values."""
from __future__ import annotations

from typing import AsyncIterator

from backend.reasoning import claude
from backend.reasoning.prompts import SETUP_SYSTEM


async def stream_setup_chat(history: list[dict], question: str, status: dict[str, str]) -> AsyncIterator[str]:
    keys = ", ".join(f"{name}: {state}" for name, state in status.items())
    turns = [{"role": m["role"], "content": m["content"]} for m in history if m["content"].strip()]
    while turns and turns[0]["role"] != "user":  # the API wants a user turn first
        turns.pop(0)
    turns.append({"role": "user", "content": f"<key_status>{keys}</key_status>\n\n{question}"})
    async for kind, text in claude.stream(
        system=SETUP_SYSTEM, messages=turns, max_tokens=4_000, effort="low", purpose="setup chat",
    ):
        if kind == "text":
            yield text
