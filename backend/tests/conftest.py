"""Test configuration: isolated temp database, LLM disabled (deterministic), no scheduler.
Fixtures are genuine public GeM data captured from bidplus.gem.gov.in."""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="ans-test-")
os.environ["ANS_DATA_DIR"] = _tmp
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
os.environ["LLM_PROVIDER"] = "none"
os.environ["LLM_FALLBACK_PROVIDER"] = ""   # tests never depend on the local .env fallback
os.environ["SCHEDULER_ENABLED"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db():
    from app.db import SessionLocal, init_db
    init_db()
    s = SessionLocal()
    yield s
    s.close()
