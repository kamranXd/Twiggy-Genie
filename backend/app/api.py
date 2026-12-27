"""REST endpoints: auth, catalog, cart, orders, eval token and Genie chat."""
from __future__ import annotations

import asyncio
import json
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import agent, commerce, rules
from .auth import create_token, get_bearer_token, get_current_user, hash_password, verify_password
from .database import get_db
from .models import User
from .schemas import (
    CartAddRequest,
    ChatRequest,
    EvalTokenRequest,
    LoginRequest,
    PlaceOrderRequest,
    PreviewRequest,
    ProfileUpdate,
    SignupRequest,
)

router = APIRouter(prefix="/api")


def _profile(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "diet": user.diet,
        "allergens": user.allergens,
        "city": user.city,
        "address": user.address,
        "lat": user.lat,
        "lng": user.lng,
        "default_budget": user.default_budget,
    }


def _create_user(
    db: Session,
    *,
    email: str,
    password: str,
    name: str = "",
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    address: str = "",
    lat: float | None = None,
    lng: float | None = None,
    default_budget: float | None = None,
) -> User:
    city = rules.normalize_city(city) or "Bengaluru"
    center_lat, center_lng = rules.city_coords(city)
    user = User(
        email=email.strip().lower(),
        password_hash=hash_password(password),
        name=name,
        diet=rules.normalize_diet(diet),
        allergens=rules.normalize_allergens(allergens),
        city=city,
        address=address or f"Delivery address, {city}",
        lat=lat if lat is not None else center_lat,
        lng=lng if lng is not None else center_lng,
        default_budget=float(default_budget) if default_budget is not None else 500.0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# ---------------------------------------------------------------- auth

@router.post("/auth/signup")
def signup(body: SignupRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, detail={"code": "INVALID_EMAIL", "message": "Enter a valid email."})
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, detail={"code": "EMAIL_TAKEN", "message": "This email is already registered."})
    try:
        user = _create_user(
            db,
            email=email,
            password=body.password,
            name=body.name,
            diet=body.diet,
            allergens=body.allergens,
            city=body.city,
            address=body.address,
            lat=body.lat,
            lng=body.lng,
            default_budget=body.default_budget,
        )
    except rules.RuleError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code, "message": exc.message})
    return {"token": create_token(user), "user": _profile(user)}


@router.post("/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, detail={"code": "BAD_CREDENTIALS", "message": "Wrong email or password."})
    return {"token": create_token(user), "user": _profile(user)}


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return _profile(user)


@router.put("/auth/me")
def update_me(body: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.diet is not None:
        user.diet = rules.normalize_diet(body.diet)
    if body.allergens is not None:
        user.allergens = rules.normalize_allergens(body.allergens)
    if body.city is not None:
        user.city = rules.normalize_city(body.city) or user.city
    if body.name is not None:
        user.name = body.name
    if body.address is not None:
        user.address = body.address
    if body.lat is not None and body.lng is not None:
        user.lat, user.lng = body.lat, body.lng
    if body.default_budget is not None:
        user.default_budget = body.default_budget
    db.commit()
    return _profile(user)


@router.post("/eval/token")
def eval_token(body: EvalTokenRequest, db: Session = Depends(get_db)):
    """Exact automated-test contract: fresh user + profile + bearer token."""
    try:
        user = _create_user(
            db,
            email=f"eval-{uuid.uuid4().hex[:16]}@eval.twiggy.local",
            password=secrets.token_urlsafe(16),
            name="Eval User",
            diet=body.diet,
            allergens=body.allergens,
            city=body.city or "Bengaluru",
            address=f"Eval address, {rules.normalize_city(body.city) or 'Bengaluru'}",
            default_budget=body.budget if body.budget is not None else 500,
        )
    except rules.RuleError as exc:
        raise HTTPException(422, detail={"code": exc.code, "message": exc.message})
    return {"token": create_token(user)}


# ---------------------------------------------------------------- catalog

@router.get("/restaurants")
def restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool = False,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    max_price: float | None = None,
    open_only: bool = False,
    limit: int = 20,
    db: Session = Depends(get_db),
):
    return commerce.search_restaurants(
        db,
        city=city,
        cuisine=cuisine,
        veg_only=veg,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        max_price=max_price,
        open_only=open_only,
        limit=min(max(limit, 1), 120),
    )


@router.get("/restaurants/{restaurant_id}/menu")
def menu(
    restaurant_id: str,
    veg: bool = False,
    max_price: float | None = None,
    max_spice: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return commerce.get_menu(db, restaurant_id, user=user, veg_only=veg, max_price=max_price, max_spice=max_spice)


@router.get("/restaurants/{restaurant_id}")
def restaurant(restaurant_id: str, db: Session = Depends(get_db)):
    return commerce.get_menu(db, restaurant_id)


# ---------------------------------------------------------------- cart

@router.get("/cart")
def cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.view_cart(db, user)


@router.post("/cart/items")
def cart_add(body: CartAddRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.add_to_cart(db, user, body.dish_id, body.quantity, body.replace_quantity)


@router.delete("/cart/items/{dish_id}")
def cart_remove(dish_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.add_to_cart(db, user, dish_id, quantity=0)


# ---------------------------------------------------------------- orders

@router.post("/orders/preview")
def orders_preview(body: PreviewRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.preview_order(db, user, budget=body.budget, allow_over_budget=body.allow_over_budget)


@router.post("/orders")
def orders_place(body: PlaceOrderRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.place_order(db, user, body.confirmation_id, body.confirm_high_value)


@router.get("/orders")
def orders_list(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"orders": commerce.list_orders(db, user)}


@router.get("/orders/{order_id}")
def orders_track(order_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
def orders_cancel(order_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.cancel_order(db, user, order_id)


# ---------------------------------------------------------------- genie chat

@router.post("/chat")
async def chat(
    body: ChatRequest,
    user: User = Depends(get_current_user),
    token: str = Depends(get_bearer_token),
    db: Session = Depends(get_db),
):
    """One Genie turn. Send back session_id on the next turn to keep context."""
    return await agent.handle_message(db, user, token, body.message, session_id=body.session_id)


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    user: User = Depends(get_current_user),
    token: str = Depends(get_bearer_token),
    db: Session = Depends(get_db),
):
    """Same as /api/chat, sent as Server-Sent Events: tool_call, tool_result, message, done."""
    queue: asyncio.Queue = asyncio.Queue()

    async def on_event(event: dict) -> None:
        await queue.put(event)

    async def runner() -> None:
        try:
            result = await agent.handle_message(
                db, user, token, body.message, session_id=body.session_id, on_event=on_event
            )
            await queue.put({"type": "done", **result})
        except rules.RuleError as exc:
            await queue.put({"type": "error", "code": exc.code, "message": exc.message})
        except Exception:
            await queue.put({"type": "error", "code": "INTERNAL_ERROR", "message": "Something went wrong."})
        finally:
            await queue.put(None)

    task = asyncio.create_task(runner())

    async def events():
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
