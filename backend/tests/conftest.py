import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

# Use a throwaway SQLite file for tests, before the app config is loaded.
os.environ["DATABASE_URL"] = "sqlite:///./test_twiggy.db"
os.environ["ORDER_STEP_SECONDS"] = "1"
os.environ["AUTH_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
# Tests use a fake model, so the real key must never be picked up from .env.
os.environ["GEMINI_API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:  # lifespan creates tables and seeds the dataset
        yield c
    engine.dispose()
    Path(BACKEND / "test_twiggy.db").unlink(missing_ok=True)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def eval_user(client, **body) -> tuple[str, dict]:
    payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    payload.update(body)
    r = client.post("/api/eval/token", json=payload)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    me = client.get("/api/auth/me", headers=bearer(token))
    assert me.status_code == 200, me.text
    return token, me.json()
