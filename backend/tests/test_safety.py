"""Essential checks for auth, guardrails, confirmation security and order lifecycle."""
from conftest import bearer, eval_user


def _some_dishes(**filters):
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import Dish

    stmt = select(Dish)
    for key, value in filters.items():
        stmt = stmt.where(getattr(Dish, key) == value)
    with SessionLocal() as db:
        return db.scalars(stmt).all()


# ---------------------------------------------------------------- auth

def test_eval_token_creates_profile(client):
    token, me = eval_user(client, diet="veg", allergens=["peanuts"], city="Bangalore", budget=450)
    assert me["diet"] == "veg"
    assert me["allergens"] == ["peanut"]
    assert me["city"] == "Bengaluru"
    assert me["default_budget"] == 450


def test_signup_login_and_duplicate_email(client):
    body = {"email": "Asha@Example.com", "password": "secret123", "name": "Asha"}
    r = client.post("/api/auth/signup", json=body)
    assert r.status_code == 200, r.text
    assert client.post("/api/auth/signup", json=body).status_code == 409
    r = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "secret123"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong"}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers=bearer("not-a-token")).status_code == 401


# ---------------------------------------------------------------- guardrails

def test_veg_user_cannot_add_nonveg_dish(client):
    token, _ = eval_user(client, diet="veg")
    dish = _some_dishes(veg_type="nonveg")[0]
    r = client.post("/api/cart/items", json={"dish_id": dish.id}, headers=bearer(token))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "DIET_VIOLATION"


def test_allergen_dish_is_rejected(client):
    token, _ = eval_user(client, diet="nonveg", allergens=["peanut"])
    dish = [d for d in _some_dishes() if "peanut" in d.allergens][0]
    r = client.post("/api/cart/items", json={"dish_id": dish.id}, headers=bearer(token))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "ALLERGEN_CONFLICT"


def test_jain_requires_jain_friendly_veg(client):
    token, _ = eval_user(client, diet="jain")
    not_jain = [d for d in _some_dishes(veg_type="veg") if not d.jain_friendly][0]
    jain = _some_dishes(jain_friendly=True, veg_type="veg")[0]
    r = client.post("/api/cart/items", json={"dish_id": not_jain.id}, headers=bearer(token))
    assert r.status_code == 400 and r.json()["detail"]["code"] == "DIET_VIOLATION"
    r = client.post("/api/cart/items", json={"dish_id": jain.id}, headers=bearer(token))
    assert r.status_code == 200


def test_closed_restaurant_rejects_orders(client):
    token, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R013")[0]  # R013 is closed in the dataset
    r = client.post("/api/cart/items", json={"dish_id": dish.id}, headers=bearer(token))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "RESTAURANT_CLOSED"


def test_cart_is_single_restaurant(client):
    token, _ = eval_user(client, diet="nonveg")
    a = _some_dishes(restaurant_id="R001")[0]
    b = _some_dishes(restaurant_id="R002")[0]
    assert client.post("/api/cart/items", json={"dish_id": a.id}, headers=bearer(token)).status_code == 200
    r = client.post("/api/cart/items", json={"dish_id": b.id}, headers=bearer(token))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "CART_RESTAURANT_MISMATCH"


def test_budget_exceeded_blocks_preview(client):
    token, _ = eval_user(client, diet="nonveg", budget=150)
    dish = [d for d in _some_dishes(restaurant_id="R001") if d.price > 130][0]
    client.post("/api/cart/items", json={"dish_id": dish.id}, headers=bearer(token))
    r = client.post("/api/orders/preview", json={}, headers=bearer(token))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "BUDGET_EXCEEDED"
    # Explicit approval lets the preview pass, and the confirmation is flagged.
    r = client.post("/api/orders/preview", json={"allow_over_budget": True}, headers=bearer(token))
    assert r.status_code == 200
    assert r.json()["needs_extra_confirmation"] is True


# ---------------------------------------------------------------- confirmation security

def _add_one(client, token, dish_id, quantity=1):
    r = client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": quantity}, headers=bearer(token))
    assert r.status_code == 200, r.text


def test_preview_then_place_clears_cart(client):
    token, _ = eval_user(client, diet="nonveg", budget=1000)
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token, dish.id, 2)
    preview = client.post("/api/orders/preview", json={}, headers=bearer(token)).json()
    assert preview["total"] == dish.price * 2 + 30
    r = client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=bearer(token))
    assert r.status_code == 200, r.text
    order = r.json()
    assert order["status"] == "PLACED"
    assert order["items"][0]["quantity"] == 2
    assert client.get("/api/cart", headers=bearer(token)).json()["empty"] is True


def test_confirmation_is_single_use(client):
    token, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token, dish.id)
    cid = client.post("/api/orders/preview", json={}, headers=bearer(token)).json()["confirmation_id"]
    assert client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token)).status_code == 200
    # Replay the same confirmation id: rejected.
    _add_one(client, token, dish.id)
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CONFIRMATION_USED"


def test_confirmation_cannot_be_used_by_other_user(client):
    token_a, _ = eval_user(client, diet="nonveg")
    token_b, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token_a, dish.id)
    cid = client.post("/api/orders/preview", json={}, headers=bearer(token_a)).json()["confirmation_id"]
    _add_one(client, token_b, dish.id)
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token_b))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "INVALID_CONFIRMATION"


def test_cart_change_after_preview_is_rejected(client):
    token, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token, dish.id)
    cid = client.post("/api/orders/preview", json={}, headers=bearer(token)).json()["confirmation_id"]
    _add_one(client, token, dish.id)  # cart changed: now 2 items
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CART_CHANGED"


def test_place_without_confirmation_is_rejected(client):
    token, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token, dish.id)
    r = client.post("/api/orders", json={"confirmation_id": "made-up-id"}, headers=bearer(token))
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "INVALID_CONFIRMATION"


def test_high_value_order_needs_extra_confirmation(client):
    token, _ = eval_user(client, diet="nonveg", budget=10000)
    # Pick the priciest dish in R001 and order enough to cross Rs 2000.
    dish = max(_some_dishes(restaurant_id="R001"), key=lambda d: d.price)
    qty = int(2000 // dish.price) + 1
    _add_one(client, token, dish.id, qty)
    preview = client.post("/api/orders/preview", json={}, headers=bearer(token)).json()
    assert preview["total"] > 2000 and preview["needs_extra_confirmation"] is True
    r = client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=bearer(token))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "EXTRA_CONFIRMATION_REQUIRED"
    r = client.post(
        "/api/orders",
        json={"confirmation_id": preview["confirmation_id"], "confirm_high_value": True},
        headers=bearer(token),
    )
    assert r.status_code == 200


def test_expired_confirmation_is_rejected(client):
    from datetime import timedelta

    from app.database import SessionLocal
    from app.models import Confirmation, utcnow

    token, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token, dish.id)
    cid = client.post("/api/orders/preview", json={}, headers=bearer(token)).json()["confirmation_id"]
    with SessionLocal() as db:
        conf = db.get(Confirmation, cid)
        conf.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    r = client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"


# ---------------------------------------------------------------- lifecycle and isolation

def test_order_isolation_and_cancel(client):
    token_a, _ = eval_user(client, diet="nonveg")
    token_b, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token_a, dish.id)
    cid = client.post("/api/orders/preview", json={}, headers=bearer(token_a)).json()["confirmation_id"]
    order_id = client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token_a)).json()["id"]

    # User B cannot track or cancel user A's order.
    assert client.get(f"/api/orders/{order_id}", headers=bearer(token_b)).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", headers=bearer(token_b)).status_code == 404
    assert client.get("/api/orders", headers=bearer(token_b)).json()["orders"] == []

    r = client.post(f"/api/orders/{order_id}/cancel", headers=bearer(token_a))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    r = client.post(f"/api/orders/{order_id}/cancel", headers=bearer(token_a))
    assert r.status_code == 409


def test_order_status_simulator_reaches_delivered(client):
    import time

    token, _ = eval_user(client, diet="nonveg")
    dish = _some_dishes(restaurant_id="R001")[0]
    _add_one(client, token, dish.id)
    cid = client.post("/api/orders/preview", json={}, headers=bearer(token)).json()["confirmation_id"]
    order_id = client.post("/api/orders", json={"confirmation_id": cid}, headers=bearer(token)).json()["id"]
    # ORDER_STEP_SECONDS=1 in tests: 4 steps -> DELIVERED.
    time.sleep(4.2)
    order = client.get(f"/api/orders/{order_id}", headers=bearer(token)).json()
    assert order["status"] == "DELIVERED"
    assert [e["status"] for e in order["events"]] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    r = client.post(f"/api/orders/{order_id}/cancel", headers=bearer(token))
    assert r.status_code == 409


# ---------------------------------------------------------------- catalog

def test_search_and_menu(client):
    r = client.get("/api/restaurants", params={"city": "Bangalore", "cuisine": "South Indian", "veg": True, "open_only": True})
    assert r.status_code == 200
    data = r.json()
    assert data["count"] > 0
    assert all(x["city"] == "Bengaluru" and x["is_open"] for x in data["restaurants"])

    menu = client.get("/api/restaurants/R001").json()
    assert menu["id"] == "R001" and len(menu["dishes"]) == 25
    assert client.get("/api/restaurants/R999").status_code == 404
