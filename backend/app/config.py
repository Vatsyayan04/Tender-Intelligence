"""Runtime configuration. All secrets are read from the environment / .env on the
server side only; nothing here is ever sent to the frontend except the
non-sensitive values exposed by /api/settings (provider name, model, schedule)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
load_dotenv(ROOT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


DATA_DIR = Path(_env("ANS_DATA_DIR", str(ROOT_DIR / "data")))
DOCS_DIR = DATA_DIR / "documents"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = _env("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'ans_tender.db').as_posix()}")

# ── LLM ──────────────────────────────────────────────────────────────────────
# provider: ollama | openai | gemini | anthropic | none
LLM_PROVIDER = _env("LLM_PROVIDER", "ollama").lower()
LLM_MODEL = _env("LLM_MODEL", "")
OLLAMA_BASE_URL = _env("OLLAMA_BASE_URL", "http://localhost:11434")
OPENAI_API_KEY = _env("OPENAI_API_KEY")
OPENAI_BASE_URL = _env("OPENAI_BASE_URL", "https://api.openai.com/v1")
GEMINI_API_KEY = _env("GEMINI_API_KEY")
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")
LLM_TIMEOUT = float(_env("LLM_TIMEOUT", "90"))
OLLAMA_NUM_CTX = int(_env("OLLAMA_NUM_CTX", "4096"))
LLM_MAX_CALLS_PER_RUN = int(_env("LLM_MAX_CALLS_PER_RUN", "500"))
FILTER_LLM_MAX_PER_RUN = int(_env("FILTER_LLM_MAX_PER_RUN", "150"))
MATCH_LLM_MAX_PER_RUN = int(_env("MATCH_LLM_MAX_PER_RUN", "150"))

DEFAULT_MODELS = {
    "ollama": "qwen3-vl:4b-instruct",
    "openai": "gpt-4o-mini",
    # Flash-Lite: ~2-6 s per structured call in testing (Dec 2026); full Flash took 25-80 s.
    "gemini": "gemini-3.5-flash-lite",
    "anthropic": "claude-haiku-5-5",
    "none": "",
}
# Optional fallback provider, used only while the primary is rate-limited or failing (e.g. a local
# Ollama model while the Gemini free-tier quota is spent). Its answers are labelled with its own model,
# so they are redone by the primary once it is available again.
LLM_FALLBACK_PROVIDER = _env("LLM_FALLBACK_PROVIDER", "").lower()
LLM_FALLBACK_MODEL = _env("LLM_FALLBACK_MODEL", "")


def fallback() -> tuple[str, str] | None:
    p = LLM_FALLBACK_PROVIDER
    if p in ("", "none") or p == LLM_PROVIDER or LLM_PROVIDER in ("", "none"):
        return None
    return p, LLM_FALLBACK_MODEL or DEFAULT_MODELS.get(p, "")


# Gemini 3.x thinking level for structured tasks ("low" keeps latency down); empty = model default.
GEMINI_THINKING_LEVEL = _env("GEMINI_THINKING_LEVEL", "low").lower()
# Characters of bid-document text sent to the LLM; 0 = auto (small for local models, larger for hosted).
LLM_DOC_CONTEXT_CHARS = int(_env("LLM_DOC_CONTEXT_CHARS", "0"))

# Optional per-step model override (same provider), e.g. LLM_MODEL_WRITE=gemini-3.5-flash
TASK_GROUPS = {"relevance": "FILTER", "capability": "MATCH", "doc_analysis": "DOCS", "doc_qa": "DOCS", "brief": "WRITE"}
LLM_TASK_MODELS = {g: _env(f"LLM_MODEL_{g}") for g in ("FILTER", "MATCH", "DOCS", "WRITE")}


def task_group(task: str) -> str:
    return "WRITE" if task.startswith("draft_") else TASK_GROUPS.get(task, "")


def llm_model(task: str | None = None) -> str:
    if task and LLM_TASK_MODELS.get(task_group(task)):
        return LLM_TASK_MODELS[task_group(task)]
    return LLM_MODEL or DEFAULT_MODELS.get(LLM_PROVIDER, "")


def doc_context_chars(provider: str | None = None) -> int:
    if LLM_DOC_CONTEXT_CHARS > 0 and provider in (None, LLM_PROVIDER):
        return LLM_DOC_CONTEXT_CHARS
    return 5000 if (provider or LLM_PROVIDER) == "ollama" else 20000


# ── GeM connector ────────────────────────────────────────────────────────────
GEM_HEADLESS = _env("GEM_HEADLESS", "true").lower() != "false"
GEM_REQUEST_DELAY = float(_env("GEM_REQUEST_DELAY", "2.0"))
GEM_PAGES_PER_KEYWORD = int(_env("GEM_PAGES_PER_KEYWORD", "2"))
GEM_MAX_DOCS_PER_RUN = int(_env("GEM_MAX_DOCS_PER_RUN", "12"))
GEM_SEARCH_KEYWORDS = [k.strip() for k in _env(
    "GEM_SEARCH_KEYWORDS",
    "drone,unmanned aerial,UAV,avionics,radar,aircraft spares,helicopter,"
    "carbon fibre,composite,night vision,thermal imager,antenna,satellite,"
    "electronic warfare,sonar,missile,ammunition,precision machining,"
    "Hindustan Aeronautics,Bharat Electronics,DRDO,ISRO",
).split(",") if k.strip()]

# ── Scheduler ────────────────────────────────────────────────────────────────
DIGEST_HOUR = int(_env("DIGEST_HOUR", "8"))
DIGEST_MINUTE = int(_env("DIGEST_MINUTE", "0"))
SCHEDULER_ENABLED = _env("SCHEDULER_ENABLED", "true").lower() != "false"
AUTO_RUN_AGENT_WITH_DIGEST = _env("AUTO_RUN_AGENT_WITH_DIGEST", "false").lower() == "true"

CORS_ORIGINS = [o.strip() for o in _env(
    "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
