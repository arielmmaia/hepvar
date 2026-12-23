"""The curated liver gene panel, looked up by current or former gene symbol."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from backend.config import get_settings


@lru_cache
def _index() -> dict[str, dict]:
    raw = json.loads(Path(get_settings().gene_panel_path).read_text())
    out: dict[str, dict] = {}
    for gene in raw["genes"]:
        for symbol in (gene["symbol"], *gene.get("aliases", [])):
            out[symbol.upper()] = gene
    return out


def panel_entry(symbol: str | None) -> dict | None:
    return _index().get(symbol.upper()) if symbol else None


@lru_cache
def _functional_residues() -> dict[str, list[dict]]:
    p = Path(__file__).resolve().parent.parent / "data" / "functional_residues.json"
    return json.loads(p.read_text())["genes"]


def curated_functional_site(symbol: str | None, position: int | None) -> dict | None:
    """A hand-curated critical residue: {name, source} or None."""
    for site in _functional_residues().get(symbol or "", []):
        if position in site["residues"]:
            return site
    return None
