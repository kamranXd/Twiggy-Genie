"""Agent tests: real MCP server + real tool loop, with a scripted fake Gemini model.

The fake model only chooses which tool to call. Every tool call runs over real
MCP with the real bearer token, so these tests check the loop, multi-turn
history, cart edits, and the confirmation gate without spending API credits.
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

import httpx
import jwt
import pytest
from google.genai import types
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from conftest import bearer, eval_user
from app import agent
from app.models import ChatSession, Order, User

BACKEND = Path(__file__).resolve().parent.parent
PORT = 8766
BASE = f"http://127.0.0.1:{PORT}"
MCP_URL = f"{BASE}/mcp"
SECRET = "test-secret-that-is-at-least-32-bytes-long"
DB_FILE = BACKEND / "test_agent.db"


@pytest.fixture(scope="module")
def sessions():
    DB_FILE.unlink(missing_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": "sqlite:///./test_agent.db",
            "AUTH_SECRET": SECRET,
            "ORDER_STEP_SECONDS": "60",
            "MCP_BASE_URL": BASE,
            "GEMINI_API_KEY": "",
        }
    )
    log_file = tempfile.NamedTemporaryFile(delete=False, suffix=".log")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
        cwd=str(BACKEND),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    for _ in range(150):
        try:
            if httpx.get(f"{BASE}/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    else:
        proc.kill()
        pytest.fail("Agent test server did not start")
    if proc.poll() is not None:
        log_file.close()
        pytest.fail("Agent test server crashed: " + Path(log_file.name).read_text(errors="replace"))

    engine = create_engine("sqlite:///./test_agent.db", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    yield SessionLocal
    engine.dispose()
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    log_file.close()
    for path in (Path(log_file.name), DB_FILE):
        try:
            path.unlink(missing_ok=True)
        except PermissionError:
            pass


def _make_user(SessionLocal, **profile) -> tuple[str, int]:
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    body.update(profile)
    r = httpx.post(f"{BASE}/api/eval/token", json=body)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    user_id = int(jwt.decode(token, SECRET, algorithms=["HS256"])["sub"])
    return token, user_id


def _run_turn(SessionLocal, token, user_id, message, model, session_id=None) -> dict:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        return asyncio.run(
            agent.handle_message(
                db, user, token, message, session_id=session_id, model=model, mcp_url=BASE
            )
        )


def _turn(*calls, text=None) -> agent.ModelTurn:
    parts = []
    if text:
        parts.append(types.Part.from_text(text=text))
    for name, args in calls:
        parts.append(types.Part.from_function_call(name=name, args=args))
    return agent.turn_from_content(types.Content(role="model", parts=parts))


class FakeModel:
    """Returns scripted model turns and records the contents it received."""

    def __init__(self, steps):
        self.steps = deque(steps)
        self.seen: list[list[types.Content]] = []

    async def generate(self, *, contents, tools, system_instruction):
        self.seen.append(list(contents))
        assert self.steps, "FakeModel ran out of scripted steps"
        step = self.steps.popleft()
        if callable(step):
            step = step(contents, system_instruction)
        return step


def _tool_response(contents, name):
    for content in reversed(contents):
        for part in reversed(content.parts or []):
            response = getattr(part, "function_response", None)
            if response is not None and response.name == name:
                return response.response
    return None


def _orders_count(SessionLocal, user_id) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id))


# ---------------------------------------------------------------- multi-turn cart edits


def test_agent_multi_turn_make_it_two_and_swap(sessions):
    token, user_id = _make_user(sessions, diet="veg", budget=2000)
    model = FakeModel(
        [
            _turn(("search_restaurants", {"city": "Bengaluru", "cuisine": "South Indian", "open_only": True})),
            _turn(text="R001 is a good open South Indian pick."),
            _turn(("add_to_cart", {"dish_id": "D0001", "quantity": 1})),
            _turn(text="Added 1 x Mysore Masala Dosa."),
            _turn(("view_cart", {}), ("add_to_cart", {"dish_id": "D0001", "quantity": 2, "replace_quantity": True})),
            _turn(text="Updated to 2 x Mysore Masala Dosa."),
            _turn(("add_to_cart", {"dish_id": "D0001", "quantity": 0}), ("add_to_cart", {"dish_id": "D0004", "quantity": 1})),
            _turn(text="Swapped to 1 x Rava Upma."),
        ]
    )

    r1 = _run_turn(sessions, token, user_id, "Find a South Indian place in Bengaluru", model)
    sid = r1["session_id"]
    assert sid and r1["tool_calls"][0]["name"] == "search_restaurants" and r1["tool_calls"][0]["ok"]

    _run_turn(sessions, token, user_id, "Add one Mysore Masala Dosa from R001", model, sid)

    r3 = _run_turn(sessions, token, user_id, "make it two", model, sid)
    assert [t["name"] for t in r3["tool_calls"]] == ["view_cart", "add_to_cart"]
    assert all(t["ok"] for t in r3["tool_calls"])
    assert r3["tool_calls"][1]["result"]["items"][0]["quantity"] == 2

    r4 = _run_turn(sessions, token, user_id, "swap the dosa for Rava Upma", model, sid)
    assert r4["session_id"] == sid and "Swapped" in r4["reply"]

    # The cart, checked over real MCP, must hold only the swapped dish.
    async def view():
        from mcp import Client
        from mcp.client.oauth import BearerAuth

        async with Client(MCP_URL, auth=BearerAuth(token)) as client:
            return (await client.call_tool("view_cart", {})).structured_content

    cart = asyncio.run(view())
    assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [("D0004", 1)]

    # Multi-turn context: the "make it two" turn received the earlier messages and replies.
    history_contents = model.seen[4]
    texts = [p.text for c in history_contents for p in (c.parts or []) if getattr(p, "text", None)]
    assert texts == [
        "Find a South Indian place in Bengaluru",
        "R001 is a good open South Indian pick.",
        "Add one Mysore Masala Dosa from R001",
        "Added 1 x Mysore Masala Dosa.",
        "make it two",
    ]
    with sessions() as db:
        saved = db.get(ChatSession, sid)
        assert saved is not None and len(saved.history) == 8
        assert saved.history[-2] == {"role": "user", "text": "swap the dosa for Rava Upma"}


# ---------------------------------------------------------------- explicit confirmation gate


def test_agent_blocks_place_order_until_clear_yes_in_later_turn(sessions):
    token, user_id = _make_user(sessions, diet="veg", budget=500)

    # Turn 1: the model tries to preview and place in the same turn, with the real id.
    def place_in_same_turn(contents, _system):
        cid = _tool_response(contents, "preview_order")["confirmation_id"]
        return _turn(("place_order", {"confirmation_id": cid}))

    model1 = FakeModel(
        [
            _turn(("add_to_cart", {"dish_id": "D0001"})),
            _turn(("preview_order", {})),
            place_in_same_turn,
            _turn(text="Your total is Rs 373. Shall I place this order?"),
        ]
    )
    r1 = _run_turn(sessions, token, user_id, "Order one Mysore Masala Dosa", model1)
    place_call = [t for t in r1["tool_calls"] if t["name"] == "place_order"][0]
    assert place_call["ok"] is False and place_call["blocked"] is True
    assert "created in this same turn" in place_call["error"]
    assert _orders_count(sessions, user_id) == 0
    assert r1["pending_confirmation"]["confirmation_id"]
    cid = r1["pending_confirmation"]["confirmation_id"]

    # Turn 2: user says yes but also asks for a change -> not a clear yes.
    model2 = FakeModel(
        [
            _turn(("place_order", {"confirmation_id": cid})),
            _turn(text="Should I add a coke first, or place this order as it is?"),
        ]
    )
    r2 = _run_turn(sessions, token, user_id, "yes, add a coke first", model2, r1["session_id"])
    place_call = [t for t in r2["tool_calls"] if t["name"] == "place_order"][0]
    assert place_call["ok"] is False and place_call["blocked"] is True
    assert _orders_count(sessions, user_id) == 0

    # Turn 3: clear yes -> place_order is allowed and creates the order once.
    model3 = FakeModel(
        [
            _turn(("place_order", {"confirmation_id": cid})),
            _turn(text="Order placed."),
        ]
    )
    r3 = _run_turn(sessions, token, user_id, "yes, place it", model3, r1["session_id"])
    place_call = [t for t in r3["tool_calls"] if t["name"] == "place_order"][0]
    assert place_call["ok"] is True and place_call["blocked"] is False
    assert place_call["result"]["status"] == "PLACED"
    assert place_call["result"]["total"] == 373
    assert r3["pending_confirmation"] is None
    assert _orders_count(sessions, user_id) == 1


def test_agent_high_value_order_needs_extra_confirmation(sessions):
    token, user_id = _make_user(sessions, diet="nonveg", budget=5000)
    model1 = FakeModel(
        [
            _turn(("add_to_cart", {"dish_id": "D0001", "quantity": 7})),  # 7 * 343 = 2401
            _turn(("preview_order", {})),
            _turn(text="Total is Rs 2431, above Rs 2000. Please confirm again."),
        ]
    )
    r1 = _run_turn(sessions, token, user_id, "Order 7 Mysore Masala Dosas", model1)
    pending = r1["pending_confirmation"]
    assert pending["needs_extra_confirmation"] is True and pending["total"] == 2431
    cid = pending["confirmation_id"]

    # User says yes. The model first calls place_order without confirm_high_value,
    # gets EXTRA_CONFIRMATION_REQUIRED from the backend, then passes it.
    model2 = FakeModel(
        [
            _turn(("place_order", {"confirmation_id": cid})),
            _turn(("place_order", {"confirmation_id": cid, "confirm_high_value": True})),
            _turn(text="Order placed with your extra confirmation."),
        ]
    )
    r2 = _run_turn(sessions, token, user_id, "yes, confirm", model2, r1["session_id"])
    calls = [t for t in r2["tool_calls"] if t["name"] == "place_order"]
    assert calls[0]["ok"] is False and "EXTRA_CONFIRMATION_REQUIRED" in calls[0]["error"]
    assert calls[1]["ok"] is True and calls[1]["result"]["total"] == 2431
    assert _orders_count(sessions, user_id) == 1


def test_model_error_is_rule_error_not_exception_group(sessions):
    """A Gemini failure must surface as MODEL_ERROR (502), not a raw ExceptionGroup (500)."""
    token, user_id = _make_user(sessions)

    class FailingModel:
        async def generate(self, **_):
            raise RuntimeError("quota exceeded")

    with pytest.raises(agent.RuleError) as err:
        _run_turn(sessions, token, user_id, "hello", FailingModel())
    assert err.value.code == "MODEL_ERROR" and err.value.status == 502


# ---------------------------------------------------------------- helpers


def test_is_explicit_confirmation():
    for text in ["yes", "Yes, please place the order", "confirm", "go ahead", "ok place it", "haan ji"]:
        assert agent.is_explicit_confirmation(text), text
    for text in [
        "no",
        "not yet",
        "yes, add a coke",
        "yes but make it two",
        "wait",
        "cancel that",
        "thanks",
        "what is the ETA?",
        "",
    ]:
        assert not agent.is_explicit_confirmation(text), text


def test_schema_conversion_for_gemini():
    raw = {
        "type": "object",
        "title": "Args",
        "additionalProperties": False,
        "$defs": {"City": {"type": "string", "title": "City"}},
        "properties": {
            "city": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "City", "description": "City name", "default": None},
            "kind": {"$ref": "#/$defs/City"},
            "limit": {"type": "integer", "minimum": 1},
        },
    }
    out = agent._clean_schema(raw, raw)
    assert out["type"] == "object"
    assert out["properties"]["city"] == {"type": "string", "nullable": True, "description": "City name"}
    assert out["properties"]["kind"] == {"type": "string"}
    assert out["properties"]["limit"] == {"type": "integer", "minimum": 1}
    assert "title" not in out and "additionalProperties" not in out and "$defs" not in out

    class NoArgTool:
        name = "view_cart"
        description = "Show the cart"
        input_schema = {"type": "object", "properties": {}}

    decl = agent.build_gemini_tools([NoArgTool()])[0].function_declarations[0]
    assert decl.name == "view_cart"
    assert decl.parameters is None and decl.parameters_json_schema is None


# ---------------------------------------------------------------- REST guard


def test_chat_api_auth_session_ownership_and_missing_key(client):
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401

    token_a, me_a = eval_user(client, diet="veg")
    token_b, _ = eval_user(client, diet="veg")
    with __import__("app.database", fromlist=["SessionLocal"]).SessionLocal() as db:
        db.add(ChatSession(id="session-of-a", user_id=me_a["id"], history=[], state={}))
        db.commit()

    # User B cannot use user A's session.
    r = client.post("/api/chat", json={"message": "hi", "session_id": "session-of-a"}, headers=bearer(token_b))
    assert r.status_code == 404 and r.json()["detail"]["code"] == "SESSION_NOT_FOUND"

    # No GEMINI_API_KEY in tests: clear error, no session row created.
    r = client.post("/api/chat", json={"message": "hi"}, headers=bearer(token_a))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "AGENT_NOT_CONFIGURED"

    # The streaming endpoint reports the same error as an SSE error event.
    stream = client.post("/api/chat/stream", json={"message": "hi"}, headers=bearer(token_a))
    assert stream.status_code == 200 and "AGENT_NOT_CONFIGURED" in stream.text
    assert stream.headers["content-type"].startswith("text/event-stream")
