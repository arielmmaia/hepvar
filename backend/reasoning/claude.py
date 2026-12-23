"""The one place that calls Claude. Everything else sees text, or a ClaudeError it can show."""
from __future__ import annotations

import logging
from typing import AsyncIterator, Literal

import anthropic

from backend.config import get_settings


log = logging.getLogger(__name__)
Effort = Literal["low", "medium", "high"]


class ClaudeError(RuntimeError):
    """The answer is missing or incomplete. The message is written for the user."""


async def stream(
    *, system: str, messages: list[dict], max_tokens: int, effort: Effort, purpose: str,
) -> AsyncIterator[tuple[Literal["thinking", "text"], str]]:
    """Yield ("thinking" | "text", piece). `max_tokens` covers the thinking as well as the answer.

    Raises ClaudeError if the answer could not be produced or finished, so that a cut-off
    or failed answer is never mistaken for a complete one.
    """
    s = get_settings()
    if not s._looks_real(s.anthropic_api_key):
        raise ClaudeError("No Anthropic API key is set, so there is no written explanation. Add a key on the setup page.")

    try:
        async with anthropic.AsyncAnthropic(api_key=s.anthropic_api_key) as client:
            async with client.messages.stream(
                model=s.opus_model,
                max_tokens=max_tokens,
                # Without display="summarized" the thinking text arrives empty.
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={"effort": effort},
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=messages,
            ) as events:
                async for event in events:
                    if event.type != "content_block_delta":
                        continue
                    if event.delta.type == "thinking_delta" and event.delta.thinking:
                        yield "thinking", event.delta.thinking
                    elif event.delta.type == "text_delta" and event.delta.text:
                        yield "text", event.delta.text
                final = await events.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise ClaudeError("Anthropic did not accept the API key. Check it on the setup page.") from exc
    except anthropic.RateLimitError as exc:
        raise ClaudeError("Anthropic's rate limit was reached. Wait a minute and try again.") from exc
    except anthropic.APIConnectionError as exc:
        raise ClaudeError("Anthropic could not be reached. Check the internet connection and try again.") from exc
    except anthropic.APIStatusError as exc:
        log.warning("%s: Anthropic returned %s: %s", purpose, exc.status_code, exc.message)
        raise ClaudeError(f"Anthropic returned an error ({exc.status_code}). Try again in a few minutes.") from exc

    u = final.usage
    log.info("%s: %s input, %s cached, %s output tokens", purpose, u.input_tokens, u.cache_read_input_tokens,
             u.output_tokens)
    if final.stop_reason == "max_tokens":
        raise ClaudeError("The answer was cut off because it grew too long. What you see is incomplete.")
    if final.stop_reason == "refusal":
        raise ClaudeError("Claude declined to answer this. The evidence and the classification are not affected.")
