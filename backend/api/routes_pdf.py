"""The report as a PDF, or as HTML for a quick look at the layout."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response
from jinja2 import ChainableUndefined, Environment, FileSystemLoader
from markdown_it import MarkdownIt
from markupsafe import Markup

from backend.api.jobs import require_report
from backend.config import get_settings


router = APIRouter()

# Raw HTML and images stay off: the text comes from a model that has read outside material.
_markdown = MarkdownIt("commonmark", {"html": False}).enable("table").disable(["image", "html_inline", "html_block"])

_env = Environment(
    loader=FileSystemLoader(Path(__file__).resolve().parent / "templates"),
    autoescape=True,
    undefined=ChainableUndefined,  # an absent section prints nothing instead of failing the whole report
)
_env.filters["markdown"] = lambda text: Markup(_markdown.render(text or ""))


def render_html(report: dict) -> str:
    return _env.get_template("report.html.j2").render(
        ev=report["evidence"],
        entered=report["variant"],
        synthesis=report.get("synthesis") or {},
        synthesis_error=report.get("synthesis_error"),
        model=get_settings().opus_model,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    )


@router.get("/jobs/{job_id}/pdf")
async def report_pdf(job_id: str) -> Response:
    _, report = require_report(job_id)
    from weasyprint import HTML  # needs system libraries, so only this route depends on it

    html = render_html(report)
    pdf = await asyncio.to_thread(lambda: HTML(string=html).write_pdf())
    v = report["evidence"]["variant"]
    name = f"hepvar_{v['chrom']}_{v['pos']}_{v['ref'][:20]}_{v['alt'][:20]}.pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/jobs/{job_id}/preview")
async def report_preview(job_id: str) -> HTMLResponse:
    return HTMLResponse(render_html(require_report(job_id)[1]))
