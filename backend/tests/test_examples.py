"""The example variants, from saved database answers to classification, without network.

The expected results are written down so that a change in the rules shows up here and has
to be a decision.
"""
import httpx
import pytest

from backend.cache import store
from backend.config import get_settings
from backend.pipeline.orchestrator import gather_evidence
from backend.pipeline.variant import VariantError
from shared.schemas import VariantInput


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    async def refuse(*args, **kwargs):
        raise httpx.ConnectError("the tests must not use the network")
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    monkeypatch.setattr(get_settings(), "cache_dir", str(tmp_path))
    monkeypatch.setattr(store, "_cache", None)


async def analyse(text: str):
    chrom, pos, ref, alt = text.split()

    async def emit(event):
        pass
    return await gather_evidence(VariantInput(chrom=chrom, pos=int(pos), ref=ref, alt=alt), emit)


@pytest.mark.parametrize("variant, name, label, points, clinvar", [
    ("chr7 87408188 T C", "ABCB4 p.Tyr1043Cys", "VUS", 5, "no_assertion"),
    ("chr13 51944145 G T", "ATP7B p.His1069Gln", "Likely Pathogenic", 6, "agrees"),
    ("chr7 96189371 TCATA T", "SLC25A13 p.Met285ProfsTer2", "Likely Pathogenic", 8, "agrees"),
    ("chr14 94378610 C T", "SERPINA1 p.Glu366Lys", "VUS", 0, "disagrees"),
    ("chr6 26092913 G A", "HFE p.Cys282Tyr", "VUS", 2, "disagrees"),
    ("chr2 168973818 A G", "ABCB11 p.Val444Ala", "Benign", -9, "agrees"),
    ("chr22 43928847 C G", "PNPLA3 p.Ile148Met", "Benign", -8, "disagrees"),
    ("chr7 87452957 T C", "ABCB4 p.Thr175Ala", "VUS", -1, "disagrees"),
    ("chr13 51944145 G A", "ATP7B p.His1069=", "Likely Benign", -1, "agrees"),
])
async def test_example(variant, name, label, points, clinvar):
    ev = await analyse(variant)
    assert f"{ev.annotation.gene_symbol} {ev.annotation.hgvs_p.split(':')[1]}" == name
    assert (ev.acmg.label, ev.acmg.score, ev.acmg.clinvar_agreement) == (label, points, clinvar)
    assert [s.name for s in ev.sources if s.status in ("error", "partial")] == []


async def test_a_wrong_reference_base_is_refused():
    """The genome has T here. Ensembl does not object; it describes T>G instead."""
    with pytest.raises(VariantError, match="probably T>C"):
        await analyse("chr7 87452957 A G")
