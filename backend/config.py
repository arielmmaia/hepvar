from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parent.parent


def _hepvar(name: str, default):
    """A setting read from HEPVAR_<NAME>, in the environment or in .env."""
    return Field(default, validation_alias=AliasChoices(f"HEPVAR_{name.upper()}", name))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str | None = None
    ncbi_api_key: str | None = None
    ncbi_email: str = "hepvar@example.com"
    alphagenome_api_key: str | None = None

    demo_mode: bool = _hepvar("demo_mode", False)
    persist_fixtures: bool = _hepvar("persist_fixtures", False)
    cache_dir: str = _hepvar("cache_dir", str(REPO_ROOT / ".cache"))
    log_level: str = _hepvar("log_level", "INFO")
    opus_model: str = _hepvar("model", "claude-opus-4-7")
    allowed_origin: str = "http://localhost:3000"

    fixtures_dir: str = str(REPO_ROOT / "evidence" / "fixtures")
    gene_panel_path: str = str(REPO_ROOT / "backend" / "data" / "gene_panel.json")

    @staticmethod
    def _looks_real(value: str | None) -> bool:
        """Reject obvious placeholders like 'sk-ant-...', '...', 'CHANGEME', empty."""
        v = (value or "").strip()
        return bool(v) and v not in ("...", "CHANGEME") and not v.endswith("...")


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    """Clear the lru_cache and re-read .env. Call after `.env` is modified
    (e.g. by the setup wizard's POST /api/setup/keys endpoint) so subsequent
    requests see the new key values without restarting uvicorn."""
    get_settings.cache_clear()
    return get_settings()
