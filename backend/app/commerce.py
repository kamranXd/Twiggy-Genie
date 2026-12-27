"""Business operations shared by the REST API and the MCP tools.

Every function takes a SQLAlchemy session and a User (for user-scoped work).
Every user-scoped query filters by user.id, so one user can never touch
another user's cart, confirmation or order.
"""
from __future__ import annotations

import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import rules
from .config import get_settings
from .models import (
    ORDER_STATUSES,
    CartItem,
    Confirmation,
    Dish,
    Order,
    OrderEvent,
    OrderItem,
    Restaurant,
    User,
    utcnow,
)
from .rules import RuleError

settings = get_settings()


# ================================================================ serializers

def _dish_dict(dish: Dish, user: User | None = None) -> dict:
    data = {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": list(dish.allergens) if dish.allergens is not None else None,
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "rating": dish.rating,
    }
    if user is not None:
        reason = None
        try:
            rules.check_dish_for_user(dish, user)
            allowed = True
        except RuleError as exc:
            allowed = False
            reason = exc.code
        data["allowed_for_user"] = allowed
        data["not_allowed_reason"] = reason
    return data


def _restaurant_dict(rest: Restaurant) -> dict:
    return {
        "id": rest.id,
        "name": rest.name,
        "city": rest.city,
        "cuisine": rest.cuisine,
        "description": rest.description,
        "rating": rest.rating,
        "open_hours": rest.open_hours,
        "is_open": rest.is_open,
        "accepts_orders": rest.is_open,
        "price_band": rest.price_band,
    }


def _order_dict(order: Order, restaurant: Restaurant | None = None) -> dict:
    can_cancel = order.status in ("PLACED", "ACCEPTED", "PREPARING")
    return {
        "id": order.id,
        "status": order.status,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": restaurant.name if restaurant else None,
        "items": [
            {
                "dish_id": i.dish_id,
                "name": i.name,
                "veg_type": i.veg_type,
                "allergens": i.allergens,
                "price": i.price,
                "quantity": i.quantity,
                "line_total": round(i.price * i.quantity, 2),
            }
            for i in order.items
        ],
        "subtotal": order.subtotal,
        "delivery_fee": order.delivery_fee,
        "total": order.total,
        "address": order.address,
        "eta_minutes": order.eta_minutes,
        "placed_at": order.created_at.isoformat(),
        "can_cancel": can_cancel,
        "events": [{"status": e.status, "at": e.created_at.isoformat()} for e in order.events],
    }


# ================================================================ catalog

def search_restaurants(
    db: Session,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    max_price: float | None = None,
    open_only: bool = False,
    limit: int = 20,
    user: User | None = None,
) -> dict:
    """Find restaurants that fit city, cuisine, rating and ETA filters.

    ETA uses the cheapest-time matching dish as the preparation time.
    """
    norm_city = rules.normalize_city(city) or (user.city if user else None)
    if user is not None:
        user_lat, user_lng = user.lat, user.lng
    else:
        user_lat, user_lng = rules.city_coords(norm_city)

    restaurants = db.scalars(select(Restaurant).order_by(Restaurant.id)).all()
    dishes = db.scalars(select(Dish)).all()
    by_rest: dict[str, list[Dish]] = {}
    for d in dishes:
        by_rest.setdefault(d.restaurant_id, []).append(d)

    results = []
    for rest in restaurants:
        if norm_city and rest.city.lower() != norm_city.lower():
            continue
        if cuisine and cuisine.strip().lower() not in rest.cuisine.lower():
            continue
        if min_rating is not None and rest.rating < min_rating:
            continue
        if open_only and not rest.is_open:
            continue

        eligible = [
            d
            for d in by_rest.get(rest.id, [])
            if (not veg_only or rules.diet_allows(d, "veg"))
            and (max_price is None or d.price <= max_price)
        ]
        if (veg_only or max_price is not None) and not eligible:
            continue

        prep = min((d.prep_minutes for d in eligible), default=20)
        eta, km = rules.estimate_eta(prep, user_lat, user_lng, rest.lat, rest.lng)
        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue

        sample = sorted(eligible or by_rest.get(rest.id, []), key=lambda d: (-d.rating, d.price))[:3]
        item = _restaurant_dict(rest)
        item.update(
            {
                "eta_minutes": eta,
                "distance_km": km,
                "matching_dishes": len(eligible),
                "sample_dishes": [{"id": d.id, "name": d.name, "price": d.price, "veg_type": d.veg_type} for d in sample],
            }
        )
        results.append(item)

    # Open restaurants first, then by rating, then by ETA.
    results.sort(key=lambda r: (not r["is_open"], -r["rating"], r["eta_minutes"]))
    total_matches = len(results)
    return {"count": total_matches, "restaurants": results[:limit]}


def get_menu(
    db: Session,
    restaurant_id: str,
    *,
    user: User | None = None,
    veg_only: bool = False,
    max_price: float | None = None,
    max_spice: int | None = None,
) -> dict:
    rest = db.get(Restaurant, restaurant_id)
    if rest is None:
        raise RuleError("RESTAURANT_NOT_FOUND", f"No restaurant with id '{restaurant_id}'.", 404)

    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)).all()
    out = []
    for d in dishes:
        if veg_only and not rules.diet_allows(d, "veg"):
            continue
        if max_price is not None and d.price > max_price:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        out.append(_dish_dict(d, user))

    data = _restaurant_dict(rest)
    data["dishes"] = out
    return data


# ================================================================ cart

def _cart_rows(db: Session, user_id: int) -> list[tuple[CartItem, Dish]]:
    rows = db.execute(
        select(CartItem, Dish).join(Dish, CartItem.dish_id == Dish.id).where(CartItem.user_id == user_id).order_by(CartItem.id)
    ).all()
    return [(item, dish) for item, dish in rows]


def view_cart(db: Session, user: User) -> dict:
    rows = _cart_rows(db, user.id)
    items = []
    subtotal = 0.0
    max_prep = 0
    restaurant = None
    for item, dish in rows:
        line_total = dish.price * item.quantity
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        restaurant = restaurant or db.get(Restaurant, dish.restaurant_id)
        items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": item.quantity,
                "unit_price": dish.price,
                "line_total": line_total,
                "veg_type": dish.veg_type,
                "spice_level": dish.spice_level,
                "allergens": list(dish.allergens) if dish.allergens is not None else None,
                "prep_minutes": dish.prep_minutes,
                "restaurant_id": dish.restaurant_id,
            }
        )

    delivery_fee = settings.delivery_fee if items else 0.0
    total = subtotal + delivery_fee
    eta = None
    if items and restaurant:
        eta, _ = rules.estimate_eta(max_prep, user.lat, user.lng, restaurant.lat, restaurant.lng)

    return {
        "items": items,
        "restaurant": _restaurant_dict(restaurant) if restaurant else None,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total": total,
        "eta_minutes": eta,
        "default_budget": user.default_budget,
        "within_budget": user.default_budget is None or total <= user.default_budget,
        "empty": not items,
    }


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_quantity: bool = False,
) -> dict:
    """Add a dish to the cart, set its quantity, or remove it (quantity 0)."""
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise RuleError("DISH_NOT_FOUND", f"No dish with id '{dish_id}'.", 404)
    if quantity < 0 or quantity > 50:
        raise RuleError("INVALID_QUANTITY", "Quantity must be between 0 and 50.")

    existing = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish_id))

    if quantity == 0:
        if existing is not None:
            db.delete(existing)
            db.commit()
        return view_cart(db, user)

    # Safety and availability checks run on every add, not only at checkout.
    rules.check_dish_for_user(dish, user)
    rest = db.get(Restaurant, dish.restaurant_id)
    if rest is None or not rest.is_open:
        raise RuleError("RESTAURANT_CLOSED", f"{rest.name if rest else dish.restaurant_id} is closed and cannot accept orders.")

    cart_rest_ids = {d.restaurant_id for _, d in _cart_rows(db, user.id)}
    other = cart_rest_ids - {dish.restaurant_id}
    if other:
        raise RuleError(
            "CART_RESTAURANT_MISMATCH",
            "Your cart has items from another restaurant. An order can only contain dishes from one restaurant. "
            "Remove those items (set quantity to 0) before adding this dish.",
        )

    new_qty = quantity if replace_quantity else (existing.quantity if existing else 0) + quantity
    if new_qty > 50:
        raise RuleError("INVALID_QUANTITY", "Quantity must be between 0 and 50.")

    if existing is None:
        db.add(CartItem(user_id=user.id, dish_id=dish_id, quantity=new_qty))
    else:
        existing.quantity = new_qty
    db.commit()
    return view_cart(db, user)


# ================================================================ preview and place

def _cart_fingerprint(db: Session, user_id: int) -> tuple[str, list[tuple[CartItem, Dish]]]:
    rows = _cart_rows(db, user_id)
    fp = rules.cart_hash([(dish.id, item.quantity, dish.price) for item, dish in rows])
    return fp, rows


def preview_order(
    db: Session,
    user: User,
    budget: float | None = None,
    allow_over_budget: bool = False,
) -> dict:
    """Stage 1: validate the cart and issue a one-time confirmation id."""
    cart = view_cart(db, user)
    if cart["empty"]:
        raise RuleError("CART_EMPTY", "Your cart is empty. Add dishes before previewing an order.")

    rows = _cart_rows(db, user.id)
    first = rows[0][1]
    rest = db.get(Restaurant, first.restaurant_id)
    if rest is None or not rest.is_open:
        raise RuleError("RESTAURANT_CLOSED", "This restaurant is closed and cannot accept orders.")

    # Re-check every dish. The profile may have changed after items were added.
    for _, dish in rows:
        rules.check_dish_for_user(dish, user)

    total = cart["total"]
    limit = budget if budget is not None else user.default_budget
    over_budget = limit is not None and total > limit
    rules.check_budget(total, limit, allow_over_budget=allow_over_budget)  # raises if over and not approved

    warnings: list[str] = []
    if over_budget:
        warnings.append(f"Total Rs {total:.0f} is above the budget of Rs {limit:.0f}. The user approved the extra amount.")

    high_value = total > settings.high_value_limit
    if high_value:
        warnings.append(f"Total is above Rs {settings.high_value_limit:.0f}. A second explicit confirmation is required.")

    needs_extra_confirmation = high_value or over_budget
    fp, _ = _cart_fingerprint(db, user.id)
    now = utcnow()
    conf = Confirmation(
        id=secrets.token_urlsafe(24),
        user_id=user.id,
        restaurant_id=rest.id,
        cart_hash=fp,
        subtotal=cart["subtotal"],
        total=total,
        budget=limit,
        needs_extra_confirmation=needs_extra_confirmation,
        expires_at=now + timedelta(minutes=settings.confirmation_ttl_minutes),
        created_at=now,
    )
    db.add(conf)
    db.commit()

    return {
        "confirmation_id": conf.id,
        "restaurant": _restaurant_dict(rest),
        "items": cart["items"],
        "subtotal": cart["subtotal"],
        "delivery_fee": cart["delivery_fee"],
        "total": total,
        "eta_minutes": cart["eta_minutes"],
        "budget": limit,
        "expires_at": conf.expires_at.isoformat(),
        "expires_in_minutes": settings.confirmation_ttl_minutes,
        "needs_extra_confirmation": needs_extra_confirmation,
        "warnings": warnings,
    }


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> dict:
    """Stage 2: consume a valid confirmation id and create the order exactly once."""
    now = utcnow()
    conf = db.execute(
        select(Confirmation).where(Confirmation.id == confirmation_id).with_for_update()
    ).scalar_one_or_none()

    # Same error for missing and foreign ids: do not leak that an id exists.
    if conf is None or conf.user_id != user.id:
        raise RuleError("INVALID_CONFIRMATION", "Unknown confirmation id. Call preview_order first.", 400)
    if conf.consumed_at is not None:
        raise RuleError("CONFIRMATION_USED", "This confirmation id was already used. Call preview_order for a new one.", 409)
    if conf.expires_at < now:
        raise RuleError("CONFIRMATION_EXPIRED", "This confirmation id has expired. Call preview_order again.", 409)

    fp, rows = _cart_fingerprint(db, user.id)
    if not rows or fp != conf.cart_hash:
        raise RuleError("CART_CHANGED", "The cart changed after the preview. Call preview_order again to confirm the new total.", 409)

    rest = db.get(Restaurant, conf.restaurant_id)
    if rest is None or not rest.is_open:
        raise RuleError("RESTAURANT_CLOSED", "The restaurant is now closed and cannot accept orders.", 409)

    # Re-check safety at the moment of ordering, even though preview already checked.
    for _, dish in rows:
        rules.check_dish_for_user(dish, user)

    if conf.needs_extra_confirmation and not confirm_high_value:
        amount = f" Rs {settings.high_value_limit:.0f}" if conf.total > settings.high_value_limit else ""
        raise RuleError(
            "EXTRA_CONFIRMATION_REQUIRED",
            f"This order needs an extra explicit confirmation (total Rs {conf.total:.0f}{' is above' + amount if amount else ' is above budget'}). "
            "Ask the user again, then call place_order with confirm_high_value=true.",
            409,
        )

    # Consume atomically. If two requests race, only one UPDATE can match consumed_at IS NULL.
    consumed = db.execute(
        update(Confirmation)
        .where(Confirmation.id == conf.id, Confirmation.consumed_at.is_(None))
        .values(consumed_at=now)
    )
    if consumed.rowcount != 1:
        db.rollback()
        raise RuleError("CONFIRMATION_USED", "This confirmation id was already used.", 409)

    max_prep = max(dish.prep_minutes for _, dish in rows)
    eta, _ = rules.estimate_eta(max_prep, user.lat, user.lng, rest.lat, rest.lng)

    order = Order(
        user_id=user.id,
        restaurant_id=rest.id,
        status="PLACED",
        subtotal=conf.subtotal,
        delivery_fee=settings.delivery_fee,
        total=conf.total,
        address=user.address,
        eta_minutes=eta,
        created_at=now,
    )
    order.items = [
        OrderItem(
            dish_id=dish.id,
            name=dish.name,
            veg_type=dish.veg_type,
            allergens=list(dish.allergens or []),
            price=dish.price,
            quantity=item.quantity,
        )
        for item, dish in rows
    ]
    order.events = [OrderEvent(status="PLACED", created_at=now)]
    db.add(order)

    # Clear the cart in the same transaction as the order.
    for item, _ in rows:
        db.delete(item)
    db.commit()
    db.refresh(order)
    return _order_dict(order, rest)


# ================================================================ order lifecycle

def simulate_order(db: Session, order: Order) -> None:
    """Move PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED over time.

    The status is computed from elapsed time, so it does not depend on a
    background timer. Each step takes ORDER_STEP_SECONDS seconds.
    """
    if order.status in ("CANCELLED", "DELIVERED"):
        return
    step = max(1, settings.order_step_seconds)
    elapsed = (utcnow() - order.created_at).total_seconds()
    target_idx = min(len(ORDER_STATUSES) - 1, int(elapsed // step))

    current_idx = ORDER_STATUSES.index(order.status) if order.status in ORDER_STATUSES else 0
    if target_idx <= current_idx:
        return
    existing = {e.status for e in order.events}
    for idx in range(current_idx + 1, target_idx + 1):
        status = ORDER_STATUSES[idx]
        if status not in existing:
            order.events.append(OrderEvent(status=status, created_at=order.created_at + timedelta(seconds=step * idx)))
    order.status = ORDER_STATUSES[target_idx]
    db.commit()
    db.refresh(order)


def _get_user_order(db: Session, user: User, order_id: int) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:
        raise RuleError("ORDER_NOT_FOUND", f"No order with id {order_id} for this user.", 404)
    return order


def track_order(db: Session, user: User, order_id: int) -> dict:
    order = _get_user_order(db, user, order_id)
    simulate_order(db, order)
    rest = db.get(Restaurant, order.restaurant_id)
    data = _order_dict(order, rest)
    data["remaining_minutes"] = max(
        0, order.eta_minutes - int((utcnow() - order.created_at).total_seconds() // 60)
    ) if order.status != "DELIVERED" else 0
    return data


def list_orders(db: Session, user: User) -> list[dict]:
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())).all()
    out = []
    for order in orders:
        simulate_order(db, order)
        out.append(_order_dict(order, db.get(Restaurant, order.restaurant_id)))
    return out


def cancel_order(db: Session, user: User, order_id: int) -> dict:
    order = _get_user_order(db, user, order_id)
    simulate_order(db, order)
    if order.status == "CANCELLED":
        raise RuleError("ALREADY_CANCELLED", "This order is already cancelled.", 409)
    if order.status not in ("PLACED", "ACCEPTED", "PREPARING"):
        raise RuleError("CANNOT_CANCEL", f"Order is {order.status} and can no longer be cancelled.", 409)
    order.status = "CANCELLED"
    order.events.append(OrderEvent(status="CANCELLED", created_at=utcnow()))
    db.commit()
    db.refresh(order)
    return _order_dict(order, db.get(Restaurant, order.restaurant_id))


def get_order(db: Session, user: User, order_id: int) -> dict:
    order = _get_user_order(db, user, order_id)
    simulate_order(db, order)
    return _order_dict(order, db.get(Restaurant, order.restaurant_id))
