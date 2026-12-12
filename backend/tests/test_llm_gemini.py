"""Gemini request shape, fallback and per-step model routing (offline: HTTP is mocked)."""
import json

import pytest

from app import config, llm
from app.services.relevance import RelevanceResult

GOOD = {"is_relevant": True, "sector": "Defence", "subsector": "UAV & Counter-UAS", "relevance_score": 90,
        "reasoning": "UAV procurement for the Army", "technologies": ["UAV"], "products_services": ["Hexacopter"]}


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "GEMINI_THINKING_LEVEL", "low")
    monkeypatch.setattr(config, "LLM_TASK_MODELS", {"FILTER": "", "MATCH": "", "DOCS": "", "WRITE": "gemini-test-write"})
    monkeypatch.setattr(llm._State, "open_until", 0.0)
    llm.reset_run_budget()
    calls = []

    def fake_post(url, payload, headers=None):
        calls.append({"url": url, "payload": payload, "headers": headers})
        return {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "internal reasoning", "thought": True},
            {"text": json.dumps(GOOD)}]}}]}
    monkeypatch.setattr(llm, "_post", fake_post)
    return calls


def _valid_relevance_schema_fields() -> set:
    return set(RelevanceResult.model_json_schema()["properties"])


def test_gemini_sends_schema_and_thinking_level(gemini):
    obj, label = llm.complete_json("relevance", "sys", "Hexacopter UAV", RelevanceResult, use_cache=False)
    assert obj.is_relevant and obj.relevance_score == 90
    assert label == f"llm:gemini/{config.DEFAULT_MODELS['gemini']}"
    call = gemini[0]
    gen = call["payload"]["generationConfig"]
    assert gen["responseMimeType"] == "application/json"
    assert set(gen["responseJsonSchema"]["properties"]) == _valid_relevance_schema_fields()
    assert gen["thinkingConfig"] == {"thinkingLevel": "low"}
    assert call["headers"] == {"x-goog-api-key": "test-key"}   # key in header, never in the URL
    assert "test-key" not in call["url"]


def test_per_step_model_override(gemini):
    llm.complete_json("draft_email", "sys", "write", RelevanceResult, use_cache=False)
    llm.complete_json("capability", "sys", "judge", RelevanceResult, use_cache=False)
    assert "/models/gemini-test-write:" in gemini[0]["url"]
    assert f"/models/{config.DEFAULT_MODELS['gemini']}:" in gemini[1]["url"]


def test_gemini_400_falls_back_to_plain_json(monkeypatch, gemini):
    payloads = []

    def picky_post(url, payload, headers=None):
        payloads.append(payload)
        if "responseJsonSchema" in payload["generationConfig"]:
            raise llm.LLMUnavailable("HTTP 400: Thinking level LOW is not supported for this model")
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD)}]}}]}
    monkeypatch.setattr(llm, "_post", picky_post)
    obj, _ = llm.complete_json("relevance", "sys", "UAV", RelevanceResult, use_cache=False)
    assert obj.sector == "Defence"
    assert len(payloads) == 2 and "thinkingConfig" not in payloads[1]["generationConfig"]


def test_gemini_empty_response_is_invalid_not_stored(monkeypatch, gemini):
    monkeypatch.setattr(llm, "_post", lambda *a, **k: {"candidates": [{"finishReason": "SAFETY"}]})
    with pytest.raises(llm.LLMUnavailable, match="invalid structured output"):
        llm.complete_json("relevance", "sys", "UAV", RelevanceResult, use_cache=False)


def test_is_current_detects_results_from_other_models(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "LLM_MODEL", "")
    monkeypatch.setattr(config, "LLM_TASK_MODELS", {"FILTER": "", "MATCH": "", "DOCS": "", "WRITE": "gemini-3.5-flash"})
    lite = config.DEFAULT_MODELS["gemini"]
    assert llm.is_current(f"llm:gemini/{lite}", "relevance")
    assert llm.is_current(f"rules+llm:gemini/{lite} (cached)", "capability")
    assert not llm.is_current("llm:ollama/qwen3-vl:4b-instruct", "relevance")
    assert not llm.is_current("rules+llm:ollama/qwen3-vl:4b-instruct (cached)", "capability")
    # exact model comparison: a prefix of the configured model name is a different model
    assert not llm.is_current("llm:gemini/gemini-3.5-flash", "relevance")
    assert llm.is_current("llm:gemini/gemini-3.5-flash", "draft_email")
    assert not llm.is_current(f"llm:gemini/{lite}", "brief")
    # rules / template output and missing labels are never "stale"
    for label in ("rules", "template", "", None):
        assert llm.is_current(label, "relevance")


def test_doc_context_budget_by_provider(monkeypatch):
    monkeypatch.setattr(config, "LLM_DOC_CONTEXT_CHARS", 0)
    monkeypatch.setattr(config, "LLM_PROVIDER", "ollama")
    assert config.doc_context_chars() == 5000
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    assert config.doc_context_chars() == 20000


def test_cache_only_mode_makes_no_provider_calls(gemini):
    with llm.cache_only():
        with pytest.raises(llm.LLMUnavailable, match="cache-only"):
            llm.complete_json("capability", "sys", "never asked before", RelevanceResult)
    assert gemini == []          # provider never contacted
    llm.complete_json("capability", "sys", "asked once", RelevanceResult)          # populates the cache
    with llm.cache_only():
        _, label = llm.complete_json("capability", "sys", "asked once", RelevanceResult)
    assert label.endswith("(cached)") and len(gemini) == 1


def test_cached_answers_are_served_while_circuit_is_open(monkeypatch, gemini):
    import time
    llm.complete_json("capability", "sys", "seen before", RelevanceResult)
    monkeypatch.setattr(llm._State, "open_until", time.time() + 300)       # provider failing: circuit open
    _, label = llm.complete_json("capability", "sys", "seen before", RelevanceResult)
    assert label.endswith("(cached)")
    with pytest.raises(llm.LLMUnavailable, match="circuit open"):
        llm.complete_json("capability", "sys", "new prompt", RelevanceResult)
    assert len(gemini) == 1                                                 # no call while open


def test_can_upgrade_template_and_fallback_output_only_when_llm_available(monkeypatch, gemini):
    import time
    lite = config.DEFAULT_MODELS["gemini"]
    assert llm.can_upgrade("template", "brief")
    assert llm.can_upgrade("rules (LLM unavailable: HTTP 429)", "capability")
    assert llm.can_upgrade("llm:ollama/qwen3-vl:4b-instruct", "relevance")
    assert not llm.can_upgrade(f"llm:gemini/{lite}", "relevance")
    assert not llm.can_upgrade("rules", "capability")                     # rules by design stay
    monkeypatch.setattr(llm._State, "open_until", time.time() + 300)
    assert not llm.can_upgrade("template", "brief")                       # nothing to upgrade with


def test_document_reread_only_for_unavailable_or_other_model(monkeypatch, gemini):
    import time
    from types import SimpleNamespace as A
    from app.agent.orchestrator import _doc_upgradable
    lite = config.DEFAULT_MODELS["gemini"]
    assert _doc_upgradable(A(method="rules (LLM unavailable: circuit open after repeated failures: HTTP 429)"))
    assert _doc_upgradable(A(method="rules+llm:ollama/qwen3-vl:4b-instruct"))
    assert not _doc_upgradable(A(method=f"rules+llm:gemini/{lite}"))      # already current
    assert not _doc_upgradable(A(method="rules"))                          # LLM off or scanned PDF: final
    monkeypatch.setattr(llm._State, "open_until", time.time() + 300)
    assert not _doc_upgradable(A(method="rules (LLM unavailable: HTTP 429)"))  # still unavailable
