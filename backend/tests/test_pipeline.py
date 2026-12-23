"""Caching and the way failures travel through the pipeline."""
import pytest

from backend.cache import store
from backend.config import get_settings
from backend.pipeline import literature
from backend.pipeline.orchestrator import _Run
from backend.tests.test_databases import H1069Q, H1069Q_ANN
from shared.schemas import LiteratureHit


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "cache_dir", str(tmp_path / "cache"))
    monkeypatch.setattr(get_settings(), "fixtures_dir", str(tmp_path / "fixtures"))
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    monkeypatch.setattr(get_settings(), "persist_fixtures", False)
    monkeypatch.setattr(store, "_cache", None)
    return tmp_path


async def fetch(answers: list, source="s"):
    async def fetcher():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return await store.cached_fetch(variant_key_str="v", source=source, fetcher=fetcher)


async def test_only_real_answers_are_cached():
    answers = [ConnectionError("down"), {}, {"error": "half"}, {"x": 1}, {"x": 2}]
    with pytest.raises(ConnectionError):
        await fetch(answers)
    assert [await fetch(answers) for _ in range(4)] == [{}, {"error": "half"}, {"x": 1}, {"x": 1}]


async def test_analysing_a_variant_leaves_nothing_in_the_repository(empty_cache, monkeypatch):
    await fetch([{"x": 1}])
    assert not (empty_cache / "fixtures").exists()
    monkeypatch.setattr(get_settings(), "persist_fixtures", True)
    await fetch([{"x": 1}], source="other")
    assert (empty_cache / "fixtures" / "v" / "other.json").exists()


async def test_one_missing_literature_index_is_reported(monkeypatch):
    async def works(*a):
        return [LiteratureHit(title="ATP7B H1069Q")]

    async def fails(*a):
        raise ConnectionError("down")
    monkeypatch.setattr(literature, "search_europepmc", works)
    monkeypatch.setattr(literature, "search_pubmed", fails)

    sent = []

    async def emit(event):
        sent.append(event)
    run = _Run(emit)
    hits = await run.step("literature", literature.search_literature(H1069Q, H1069Q_ANN))
    assert len(hits) == 1
    assert (run.sources[0].status, run.sources[0].error) == ("partial", "PubMed did not answer")
    assert sent[-1]["status"] == "partial"


async def test_a_failed_step_is_recorded():
    async def emit(event):
        pass

    async def fails():
        raise ConnectionError("down")
    run = _Run(emit)
    assert await run.step("gnomad", fails()) is None
    assert run.sources[0].status == "error"


@pytest.mark.parametrize("raw, plain", [
    ("Homozygous &lt;i&gt;ABCB4&lt;/i&gt; variant", "Homozygous ABCB4 variant"),
    ("<h4>Aim</h4>H<sub>2</sub>O, p &lt; 0.05 and n > 3", "Aim H2O, p < 0.05 and n > 3"),
    (None, None),
])
def test_titles_and_abstracts_are_plain_text(raw, plain):
    assert literature._strip_tags(raw) == plain
