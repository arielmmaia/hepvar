from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import routes_analyze, routes_chat, routes_pdf, routes_setup, routes_setup_chat, routes_translate
from backend.config import get_settings


def create_app() -> FastAPI:
    s = get_settings()
    logging.basicConfig(level=getattr(logging, s.log_level.upper(), logging.INFO))
    # At INFO, httpx prints full URLs, and NCBI takes its API key in the URL.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    app = FastAPI(title="HepVar API", version="0.2.0",
                  description="Gathers, scores and explains public evidence on variants in liver genes.")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list({s.allowed_origin, "http://localhost:3000", "http://127.0.0.1:3000"}),
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    for module in (routes_analyze, routes_chat, routes_pdf, routes_setup, routes_setup_chat, routes_translate):
        app.include_router(module.router, prefix="/api")

    @app.get("/health")
    async def health() -> dict:
        now = get_settings()  # keys can change while the server runs
        return {
            "ok": True,
            "demo_mode": now.demo_mode,
            "model": now.opus_model,
            "anthropic_configured": now._looks_real(now.anthropic_api_key),
            "alphagenome_configured": now._looks_real(now.alphagenome_api_key),
            "ncbi_key_configured": now._looks_real(now.ncbi_api_key),
        }

    return app


app = create_app()
