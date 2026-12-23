"""The written report and its sections."""
from __future__ import annotations

import re
from typing import AsyncIterator, Literal

from backend.reasoning import claude
from backend.reasoning.prompts import SYSTEM_REPORT, report_messages
from shared.schemas import EvidencePacket, SynthesisSection


SECTIONS = {
    "VERDICT": "verdict",
    "EVIDENCE SYNTHESIS": "evidence_synthesis",
    "CONFLICT RESOLUTION": "conflict_resolution",
    "EVIDENCE GAPS": "evidence_gaps",
    "CLINICAL RECOMMENDATION": "clinical_recommendation",
}
_HEADING = re.compile(rf"^#{{1,3}}\s*\**({'|'.join(SECTIONS)})\**\s*:?\s*$", re.IGNORECASE | re.MULTILINE)


def stream_synthesis(ev: EvidencePacket) -> AsyncIterator[tuple[Literal["thinking", "text"], str]]:
    return claude.stream(system=SYSTEM_REPORT, messages=report_messages(ev), max_tokens=20_000, effort="high",
                         purpose="report")


def parse_sections(markdown: str) -> SynthesisSection:
    parts = _HEADING.split(markdown)  # [before, heading, text, heading, text, ...]
    return SynthesisSection(**{SECTIONS[h.upper()]: text.strip() for h, text in zip(parts[1::2], parts[2::2])
                               if text.strip()})
