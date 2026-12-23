"""Rewrites the report, or explains one evidence card, for a clinician or a patient."""
from __future__ import annotations

import json
from typing import AsyncIterator

from backend.reasoning import claude
from backend.reasoning.prompts import REWRITE_SYSTEM


CARD_TASK = """Explain what this card of the report means, in one paragraph of one to four sentences. The reader sees the numbers next to your text, so say what they mean rather than repeating them. No heading, no list. If the data are empty or a lookup failed, say that nothing can be concluded from it."""
REPORT_TASK = "Rewrite this report for the reader."


async def stream_translate(
    *, mode: str, source_text: str, card_name: str | None, context: dict,
) -> AsyncIterator[str]:
    """`card_name` None means the whole report."""
    card = card_name is not None
    prompt = (
        f"# The variant and its classification, for orientation\n\n{json.dumps(context, ensure_ascii=False)}\n\n"
        f"# Task\n\n{CARD_TASK if card else REPORT_TASK}\n\n"
        f"# Source{f': card {card_name}' if card else ''}\n\n{source_text}"
    )
    async for kind, text in claude.stream(
        system=REWRITE_SYSTEM[mode], messages=[{"role": "user", "content": prompt}],
        max_tokens=4_000 if card else 16_000, effort="low" if card else "medium",
        purpose=f"rewrite for {mode}: {card_name or 'report'}",
    ):
        if kind == "text":
            yield text
