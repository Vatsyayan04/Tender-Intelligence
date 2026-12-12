"""Primary → fallback provider routing (offline: HTTP is mocked)."""
import json
import time

import pytest

from app import config, llm
from app.services.relevance import RelevanceResult

GOOD = {"is_relevant": True, "sector": "Defence", "subsector": "UAV & Counter-UAS", "relevance_score": 90,
        "reasoning": "UAV procurement for the Army", "technologies": ["UAV"], "products_services": ["Hexacopter"]}


class Resp:
    def __init__(self, status, body=None, text=""):
        self.status_code, self._body, self.headers = status, body or {}, {}
        self.text = text or json.dumps(self._body)

    def json(self):
        return self._body


def gemini_ok():
    return Resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD)}]}}]})


def ollama_ok():
    return Resp(200, {"message": {"content": json.dumps(GOOD)}})


@pytest.fixture
def routed(monkeypatch):
    """Gemini primary, Ollama fallback; `script['gemini']` decides each Gemini response."""
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "LLM_FALLBACK_PROVIDER", "ollama")
    monkeypatch.setattr(config, "LLM_FALLBACK_MODEL", "")
    monkeypatch.setattr(config, "LLM_TASK_MODELS", {"FILTER": "", "MATCH": "", "DOCS": "", "WRITE": ""})
    for st in (llm._State, llm._FallbackState):
        monkeypatch.setattr(st, "open_until", 0.0)
        monkeypatch.setattr(st, "consecutive_failures", 0)
    llm.reset_run_budget()
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    script = {"gemini": gemini_ok, "ollama": ollama_ok, "calls": []}

    def fake_post(url, json=None, headers=None, timeout=None):
        who = "gemini" if "googleapis" in url else "ollama"
        script["calls"].append((who, json))
        return script[who]()
    monkeypatch.setattr(llm.httpx, "post", fake_post)
    return script


def ask(user="Tender: UAV for Army", **kw):
    return llm.complete_json("relevance", "Classify.", user, RelevanceResult, use_cache=False, **kw)


def test_primary_answers_when_healthy(routed):
    _, label = ask()
    assert label == f"llm:gemini/{config.DEFAULT_MODELS['gemini']}"
    assert [c[0] for c in routed["calls"]] == ["gemini"]


def test_rate_limited_primary_hands_over_without_retrying(routed):
    routed["gemini"] = lambda: Resp(429, text="rate limited")
    obj, label = ask()
    assert obj.is_relevant
    assert label == f"llm:ollama/{config.DEFAULT_MODELS['ollama']} (fallback)"
    assert [c[0] for c in routed["calls"]] == ["gemini", "ollama"]     # one Gemini attempt, no retry loop


def test_daily_quota_opens_primary_circuit_for_30_minutes(routed):
    routed["gemini"] = lambda: Resp(429, text='{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}')
    ask()
    assert llm._State.open_until > time.time() + 1700
    routed["calls"].clear()
    _, label = ask("Tender: radar spares")
    assert [c[0] for c in routed["calls"]] == ["ollama"]                # primary not called while circuit open
    assert "(fallback)" in label


def test_invalid_primary_output_falls_back(routed):
    routed["gemini"] = lambda: Resp(200, {"candidates": [{"content": {"parts": [{"text": "{\"oops\": 1}"}]}}]})
    _, label = ask()
    assert label.startswith("llm:ollama/")


def test_fallback_gets_its_own_shorter_prompt(routed):
    routed["gemini"] = lambda: Resp(503)
    ask(user="LONG " * 100, user_fallback="SHORT")
    ollama_payload = routed["calls"][-1][1]
    assert ollama_payload["messages"][1]["content"] == "SHORT"


def test_both_down_raises_with_both_reasons(routed):
    routed["gemini"] = lambda: Resp(429)
    routed["ollama"] = lambda: Resp(500)
    with pytest.raises(llm.LLMUnavailable) as e:
        ask()
    assert "HTTP 429" in str(e.value) and "fallback ollama failed" in str(e.value)


def test_no_fallback_configured_keeps_old_behaviour(routed, monkeypatch):
    monkeypatch.setattr(config, "LLM_FALLBACK_PROVIDER", "")
    routed["gemini"] = lambda: Resp(429)
    with pytest.raises(llm.LLMUnavailable):
        ask()
    assert [c[0] for c in routed["calls"]] == ["gemini"] * 3          # normal retries without a fallback


def test_upgrade_rules_while_primary_is_down(routed, monkeypatch):
    lite, local = config.DEFAULT_MODELS["gemini"], config.DEFAULT_MODELS["ollama"]
    monkeypatch.setattr(llm._State, "open_until", time.time() + 600)
    # rules/template output made while no model was available: the fallback can redo it now
    assert llm.can_upgrade("rules (LLM unavailable: HTTP 429)", "capability")
    assert llm.can_upgrade("template", "brief")
    # a fallback answer is not "upgraded" to another fallback answer, and Gemini's are kept
    assert not llm.can_upgrade(f"llm:ollama/{local} (fallback)", "capability")
    assert not llm.can_upgrade(f"llm:gemini/{lite}", "capability")
    # once Gemini is back, fallback answers are redone by it
    monkeypatch.setattr(llm._State, "open_until", 0.0)
    assert llm.can_upgrade(f"llm:ollama/{local} (fallback)", "capability")


def test_fallback_same_as_primary_is_ignored(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(config, "LLM_FALLBACK_PROVIDER", "ollama")
    assert config.fallback() is None
