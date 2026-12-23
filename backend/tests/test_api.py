"""The HTTP layer and the text layer, with Claude and the databases replaced."""
import json
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import routes_analyze, routes_chat, routes_translate
from backend.api.jobs import MAX_JOBS, create_job, require_job
from backend.api.main import app
from backend.config import get_settings
from backend.pipeline.acmg import classify
from backend.pipeline.orchestrator import PipelineError
from backend.pipeline.variant import VariantError
from backend.reasoning import claude
from backend.reasoning.prompts import chat_messages, evidence_json
from backend.reasoning.synthesizer import parse_sections
from backend.setup import keystore
from backend.tests.test_acmg import common, packet
from shared.schemas import LiteratureHit, Report, SourceResult


client = TestClient(app)
VARIANT = {"chrom": "7", "pos": 87408188, "ref": "T", "alt": "C"}


def events(response) -> list[dict]:
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:") and len(line) > 8]


def finished_job(**overrides):
    ev = packet(am=0.95, literature=[LiteratureHit(title="A & B <script>alert(1)</script>", mentions_variant=True)])
    ev.sources = [SourceResult(name="gtex", status="error", error="x")]
    ev.acmg = classify(ev)
    markdown = "## VERDICT\n\n**Uncertain** <img src=x>\n\n## EVIDENCE GAPS\n\n- one\n- two\n"
    job = create_job()
    job.report = Report(**{"job_id": job.id, "variant": ev.variant, "evidence": ev,
                           "synthesis": parse_sections(markdown), "raw_synthesis_markdown": markdown, **overrides,
                           }).model_dump(mode="json")
    job.finish()
    return job


# ---------- analysis ----------

def test_bad_input_is_explained():
    r = client.post("/api/analyze", json={**VARIANT, "ref": "-"})
    assert r.status_code == 422
    assert "as in a VCF file" in r.json()["detail"][0]["msg"]


@pytest.mark.parametrize("failure, shown", [
    (VariantError("the genome has T"), "the genome has T"),
    (PipelineError("Ensembl could not be reached"), "Ensembl could not be reached"),
    (KeyError("internal detail"), "Something went wrong inside HepVar"),
])
def test_a_failed_analysis_says_why(monkeypatch, failure, shown):
    async def fail(variant, emit):
        raise failure
    monkeypatch.setattr(routes_analyze, "run_pipeline", fail)
    job_id = client.post("/api/analyze", json=VARIANT).json()["jobId"]
    last = events(client.get(f"/api/jobs/{job_id}/stream"))[-1]
    assert last["type"] == "error" and shown in last["text"] and "internal detail" not in last["text"]


def test_reconnecting_browser_continues_after_the_last_event():
    job = create_job()
    job.events = [{"type": "step", "n": n} for n in range(4)]
    job.finish()
    r = client.get(f"/api/jobs/{job.id}/stream", headers={"Last-Event-ID": "1"})
    assert [e["n"] for e in events(r)] == [2, 3]


def test_unknown_and_unfinished_jobs():
    assert client.get("/api/jobs/nope/report").status_code == 404
    assert client.get(f"/api/jobs/{create_job().id}/report").status_code == 425


def test_old_jobs_are_dropped():
    first = create_job()
    first.finish()
    for _ in range(MAX_JOBS):
        create_job().finish()
    with pytest.raises(Exception, match="no longer available"):
        require_job(first.id)


# ---------- text ----------

def test_a_failed_chat_is_an_error_not_an_answer(monkeypatch):
    async def broken(**kw):
        yield "half an ans"
        raise claude.ClaudeError("The answer was cut off")
    monkeypatch.setattr(routes_chat, "stream_chat", broken)
    r = client.post("/api/chat", json={"jobId": finished_job().id, "question": "Why?"})
    assert [e["type"] for e in events(r)] == ["delta", "error"]


def test_only_finished_rewrites_are_kept(monkeypatch):
    calls = []

    async def rewrite(**kw):
        calls.append(kw)
        yield "text"
        if len(calls) == 1:
            raise claude.ClaudeError("no")
    monkeypatch.setattr(routes_translate, "stream_translate", rewrite)
    url, body = f"/api/jobs/{finished_job().id}/translate", {"target": "card", "mode": "patient", "card": "gnomad"}
    assert [events(client.post(url, json=body))[-1]["type"] for _ in range(3)] == ["error", "done", "done"]
    assert len(calls) == 2
    assert client.post(url, json={**body, "card": "nope"}).status_code == 404


class FakeAnthropic:
    """Stands in for anthropic.AsyncAnthropic and its message stream."""
    stop_reason, error, sent = "end_turn", None, None

    def __init__(self, **kw):
        self.messages = self

    def stream(self, **kw):
        FakeAnthropic.sent = kw
        return self

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *exc):
        return False

    async def __aiter__(self):
        for delta in (SimpleNamespace(type="thinking_delta", thinking="hmm"), SimpleNamespace(type="text_delta", text="hi")):
            yield SimpleNamespace(type="content_block_delta", delta=delta)

    async def get_final_message(self):
        usage = SimpleNamespace(input_tokens=1, cache_read_input_tokens=0, output_tokens=1)
        return SimpleNamespace(usage=usage, stop_reason=self.stop_reason)


async def run_claude(monkeypatch, *, key="sk-ant-real", **attributes):
    fake = type("Fake", (FakeAnthropic,), attributes)
    monkeypatch.setattr(claude.anthropic, "AsyncAnthropic", fake)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", key)
    return [x async for x in claude.stream(system="s", messages=[], max_tokens=10, effort="low", purpose="test")]


async def test_claude_pieces(monkeypatch):
    assert await run_claude(monkeypatch) == [("thinking", "hmm"), ("text", "hi")]


@pytest.mark.parametrize("kw, message", [
    (dict(stop_reason="max_tokens"), "cut off"),
    (dict(stop_reason="refusal"), "declined"),
    (dict(error=anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))), "could not be reached"),
    (dict(key="sk-ant-..."), "No Anthropic API key"),
])
async def test_claude_failures_are_raised(monkeypatch, kw, message):
    with pytest.raises(claude.ClaudeError, match=message):
        await run_claude(monkeypatch, **kw)


def test_sections_are_split_only_at_real_headings():
    s = parse_sections("intro\n## VERDICT\nVUS.\nNEXT STEPS are below\n\n## Evidence gaps\nSYNTHESIS of data\n")
    assert s.verdict == "VUS.\nNEXT STEPS are below" and s.evidence_gaps == "SYNTHESIS of data"
    assert s.clinical_recommendation is None


def test_evidence_for_claude_keeps_zeros_and_drops_bulk():
    ev = packet(gnomad=common(0.0), uniprot={"sequence": "M" * 2000, "name": "MDR3"})
    ev.gnomad.amr_ac = 0
    d = json.loads(evidence_json(ev))
    assert d["gnomad"]["amr_ac"] == 0 and "MMMM" not in evidence_json(ev)


def test_chat_history_becomes_real_turns():
    history = [{"role": "assistant", "content": "stray"}, {"role": "user", "content": "q1"},
               {"role": "assistant", "content": "a1"}]
    m = chat_messages(packet().model_dump(mode="json"), "report text", history, "q2")
    assert [x["role"] for x in m] == ["user", "assistant", "user"]
    assert "report text" in m[0]["content"][0]["text"] and m[0]["content"][1]["text"] == "q1"


# ---------- PDF ----------

def test_report_renders_and_escapes():
    html = client.get(f"/api/jobs/{finished_job().id}/preview").text
    assert "<strong>Uncertain</strong>" in html and "<li>one</li>" in html
    assert "<script>" not in html and "<img" not in html
    assert "Could not be fully reached: gtex" in html
    assert "Needs the patient or the family" in html


def test_report_renders_with_almost_no_evidence():
    ev = packet()
    ev.annotation = ev.structure = ev.liver_context = ev.gnomad = ev.clinvar = None
    ev.acmg = classify(ev)
    job = finished_job(evidence=ev, synthesis=None, raw_synthesis_markdown=None, synthesis_error="No key")
    html = client.get(f"/api/jobs/{job.id}/preview")
    assert html.status_code == 200 and "No key" in html.text


def test_pdf():
    pytest.importorskip("weasyprint")
    r = client.get(f"/api/jobs/{finished_job().id}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


# ---------- keys ----------

def test_saving_a_key(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("# mine\nNCBI_API_KEY=old\nHEPVAR_DEMO_MODE=1\n")
    monkeypatch.setattr(keystore, "ENV_PATH", env)
    keystore.write_key("ncbi", ' "abcdef123456" ')
    assert env.read_text() == "# mine\nNCBI_API_KEY=abcdef123456\nHEPVAR_DEMO_MODE=1\n"
    assert env.stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError):
        keystore.write_key("ncbi", "abcdef123456\nHEPVAR_CACHE_DIR=/")


def test_setup_status_needs_only_anthropic(monkeypatch):
    for name, value in (("anthropic_api_key", "sk-ant-real"), ("ncbi_api_key", None), ("alphagenome_api_key", None)):
        monkeypatch.setattr(get_settings(), name, value)
    status = client.get("/api/setup/status").json()
    assert status["ready"] and status["ncbi"] == "missing"
