"""End-to-end MCP tests against a real uvicorn server, using the official SDK client."""
import asyncio
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest
from mcp import Client
from mcp.client.oauth import BearerAuth

BACKEND = Path(__file__).resolve().parent.parent
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
MCP_URL = f"{BASE}/mcp"
TOOL_NAMES = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


@pytest.fixture(scope="module")
def server():
    db_file = BACKEND / "test_mcp.db"
    db_file.unlink(missing_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": "sqlite:///./test_mcp.db",
            "AUTH_SECRET": "test-secret-that-is-at-least-32-bytes-long",
            "ORDER_STEP_SECONDS": "60",
            "MCP_BASE_URL": BASE,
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
        pytest.fail("MCP test server did not start")
    if proc.poll() is not None:
        log_file.close()
        pytest.fail("MCP test server crashed: " + Path(log_file.name).read_text(errors="replace"))
    yield BASE
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    log_file.close()
    for path in (Path(log_file.name), db_file):
        try:
            path.unlink(missing_ok=True)
        except PermissionError:
            pass  # Windows releases the handle a moment after the process exits


def _scalar(sql: str):
    with sqlite3.connect(BACKEND / "test_mcp.db") as conn:
        return conn.execute(sql).fetchone()[0]


def _token(**profile) -> str:
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    body.update(profile)
    r = httpx.post(f"{BASE}/api/eval/token", json=body)
    assert r.status_code == 200, r.text
    return r.json()["token"]


async def _call(token: str, name: str, arguments: dict | None = None):
    async with Client(MCP_URL, auth=BearerAuth(token)) as client:
        return await client.call_tool(name, arguments or {})


def call(token: str, name: str, arguments: dict | None = None, expect_error: bool = False):
    result = asyncio.run(_call(token, name, arguments))
    if expect_error:
        assert result.is_error, f"expected error from {name}, got {result.content}"
    else:
        assert not result.is_error, f"{name} failed: {[c.text for c in result.content]}"
    return result


def text(result) -> str:
    return " ".join(getattr(c, "text", "") for c in result.content)


# ---------------------------------------------------------------- transport and auth

def test_mcp_requires_bearer_token(server):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    no_auth = httpx.post(MCP_URL, json=body)
    assert no_auth.status_code == 401
    bad_token = httpx.post(MCP_URL, json=body, headers={"Authorization": "Bearer not-a-real-token"})
    assert bad_token.status_code == 401


def test_tools_list_has_eight_typed_tools(server):
    token = _token()

    async def run():
        async with Client(MCP_URL, auth=BearerAuth(token)) as client:
            return await client.list_tools()

    tools = asyncio.run(run()).tools
    names = {t.name for t in tools}
    assert names == TOOL_NAMES
    for t in tools:
        assert t.input_schema and t.input_schema.get("type") == "object"
        assert t.output_schema and t.output_schema.get("type") == "object"
        assert t.description
    # Typed inputs: expected parameter names exist in the input schema.
    by_name = {t.name: t for t in tools}
    assert {"city", "cuisine", "veg_only", "max_eta_minutes"} <= set(by_name["search_restaurants"].input_schema["properties"])
    assert {"dish_id", "quantity"} <= set(by_name["add_to_cart"].input_schema["properties"])
    assert {"confirmation_id", "confirm_high_value"} <= set(by_name["place_order"].input_schema["properties"])
    assert {"order_id"} <= set(by_name["track_order"].input_schema["properties"])


# ---------------------------------------------------------------- full flow

def test_full_ordering_flow_over_mcp(server):
    token = _token(diet="veg", allergens=["peanuts"], city="Bangalore", budget=500)

    search = call(token, "search_restaurants", {"city": "Bengaluru", "cuisine": "South Indian", "open_only": True})
    hits = search.structured_content["restaurants"]
    assert search.structured_content["count"] > 0 and all(r["is_open"] for r in hits)

    menu = call(token, "get_menu", {"restaurant_id": "R001"})
    dishes = menu.structured_content["dishes"]
    assert len(dishes) == 25
    d1 = next(d for d in dishes if d["id"] == "D0001")
    assert d1["allowed_for_user"] is True

    cart = call(token, "add_to_cart", {"dish_id": "D0001"})
    assert cart.structured_content["items"][0]["dish_id"] == "D0001"
    view = call(token, "view_cart")
    assert view.structured_content["total"] == d1["price"] + 30

    preview = call(token, "preview_order", {})
    p = preview.structured_content
    assert p["confirmation_id"] and p["total"] == view.structured_content["total"]
    assert p["needs_extra_confirmation"] is False

    placed = call(token, "place_order", {"confirmation_id": p["confirmation_id"]})
    order = placed.structured_content
    assert order["status"] == "PLACED" and order["items"][0]["dish_id"] == "D0001"
    order_id = order["id"]

    # Replay the same confirmation id: rejected and reported as a tool error.
    replay = call(token, "place_order", {"confirmation_id": p["confirmation_id"]}, expect_error=True)
    assert "CONFIRMATION_USED" in text(replay)

    tracked = call(token, "track_order", {"order_id": order_id})
    assert tracked.structured_content["status"] == "PLACED"
    assert tracked.structured_content["remaining_minutes"] >= 0

    cancelled = call(token, "cancel_order", {"order_id": order_id})
    assert cancelled.structured_content["status"] == "CANCELLED"
    again = call(token, "cancel_order", {"order_id": order_id}, expect_error=True)
    assert "ALREADY_CANCELLED" in text(again)


# ---------------------------------------------------------------- guardrails over MCP

def test_allergen_and_diet_guardrails_over_mcp(server):
    # Peanut-allergic non-veg user cannot add a dish that lists peanut.
    peanut_dish = _scalar("SELECT id FROM dishes WHERE allergens LIKE '%peanut%' LIMIT 1")
    token = _token(diet="nonveg", allergens=["peanut"])
    r = call(token, "add_to_cart", {"dish_id": peanut_dish}, expect_error=True)
    assert "ALLERGEN_CONFLICT" in text(r)

    # Veg user cannot add a non-veg dish.
    nonveg_dish = _scalar("SELECT id FROM dishes WHERE veg_type = 'nonveg' LIMIT 1")
    veg_token = _token(diet="veg")
    r = call(veg_token, "add_to_cart", {"dish_id": nonveg_dish}, expect_error=True)
    assert "DIET_VIOLATION" in text(r)

    # Closed restaurant rejects orders.
    closed_dish = _scalar("SELECT id FROM dishes WHERE restaurant_id = 'R013' LIMIT 1")
    r = call(veg_token, "add_to_cart", {"dish_id": closed_dish}, expect_error=True)
    assert "RESTAURANT_CLOSED" in text(r)


def test_cross_user_order_access_is_blocked_over_mcp(server):
    token_a = _token(diet="nonveg", budget=1000)
    token_b = _token(diet="nonveg", budget=1000)
    call(token_a, "add_to_cart", {"dish_id": "D0001"})
    cid = call(token_a, "preview_order", {}).structured_content["confirmation_id"]

    # User B cannot use user A's confirmation id.
    r = call(token_b, "place_order", {"confirmation_id": cid}, expect_error=True)
    assert "INVALID_CONFIRMATION" in text(r)

    order_id = call(token_a, "place_order", {"confirmation_id": cid}).structured_content["id"]

    # User B cannot track or cancel user A's order.
    r = call(token_b, "track_order", {"order_id": order_id}, expect_error=True)
    assert "ORDER_NOT_FOUND" in text(r)
    r = call(token_b, "cancel_order", {"order_id": order_id}, expect_error=True)
    assert "ORDER_NOT_FOUND" in text(r)

    # Unknown dish and unknown restaurant give clear errors.
    r = call(token_a, "add_to_cart", {"dish_id": "D9999"}, expect_error=True)
    assert "DISH_NOT_FOUND" in text(r)
    r = call(token_a, "get_menu", {"restaurant_id": "R999"}, expect_error=True)
    assert "RESTAURANT_NOT_FOUND" in text(r)
