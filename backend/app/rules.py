"""All safety rules and pure calculations live here.

Both the REST API and the MCP server call these functions.
Never trust the AI model to enforce these rules.
"""
from __future__ import annotations

import hashlib
import math

from .models import Dish, User


class RuleError(Exception):
    """A request that breaks a business or safety rule."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---------------------------------------------------------------- diets

DIETS = ("veg", "jain", "eggetarian", "nonveg")

_DIET_ALIASES = {
    "veg": "veg",
    "vegetarian": "veg",
    "pure veg": "veg",
    "jain": "jain",
    "egg": "eggetarian",
    "eggitarian": "eggetarian",
    "eggetarian": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non veg": "nonveg",
    "non-vegetarian": "nonveg",
    "non vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
}


def normalize_diet(value: str | None) -> str:
    if value is None or str(value).strip() == "":
        return "veg"
    key = str(value).strip().lower()
    if key not in _DIET_ALIASES:
        raise RuleError("INVALID_DIET", f"Unsupported diet '{value}'. Use one of: {', '.join(DIETS)}.")
    return _DIET_ALIASES[key]


def diet_allows(dish: Dish, diet: str) -> bool:
    d = normalize_diet(diet)
    if d == "veg":
        return dish.veg_type == "veg"
    if d == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    if d == "jain":
        return dish.veg_type == "veg" and bool(dish.jain_friendly)
    return True  # nonveg: no restriction


# ---------------------------------------------------------------- allergens

ALLERGEN_ALIASES = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "shell fish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
}


def normalize_allergen(value: str) -> str:
    key = str(value).strip().lower().replace("-", " ")
    if key in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[key]
    return key.replace(" ", "_")


def normalize_allergens(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for v in values or []:
        n = normalize_allergen(v)
        if n and n not in out:
            out.append(n)
    return out


def allergen_conflict(dish: Dish, allergens: list[str]) -> list[str]:
    """Return the user's allergens that this dish contains."""
    if dish.allergens is None:
        # Missing info is not safe. The caller must treat None as unsafe.
        return list(allergens)
    dish_allergens = {normalize_allergen(a) for a in dish.allergens}
    return [a for a in allergens if a in dish_allergens]


# ---------------------------------------------------------------- combined dish check

def check_dish_for_user(dish: Dish, user: User) -> None:
    """Raise RuleError if the dish breaks the user's diet or allergen rules."""
    if dish.allergens is None:
        raise RuleError(
            "ALLERGEN_INFO_MISSING",
            f"'{dish.name}' has no allergen information. We cannot confirm it is safe for you.",
        )
    if not diet_allows(dish, user.diet):
        raise RuleError(
            "DIET_VIOLATION",
            f"'{dish.name}' is {dish.veg_type} and does not match your {user.diet} preference.",
        )
    conflict = allergen_conflict(dish, normalize_allergens(user.allergens))
    if conflict:
        raise RuleError(
            "ALLERGEN_CONFLICT",
            f"'{dish.name}' contains {', '.join(sorted(conflict))}, which is on your allergen list.",
        )


# ---------------------------------------------------------------- cart and budget

def cart_hash(items: list[tuple[str, int, float]]) -> str:
    """Fingerprint of cart state: (dish_id, quantity, price) rows."""
    raw = "|".join(f"{dish_id}:{qty}:{int(round(price * 100))}" for dish_id, qty, price in sorted(items))
    return hashlib.sha256(raw.encode()).hexdigest()


def check_budget(total: float, budget: float | None, allow_over_budget: bool = False) -> None:
    if budget is None:
        return
    if total > budget and not allow_over_budget:
        raise RuleError(
            "BUDGET_EXCEEDED",
            f"Order total is Rs {total:.0f}, above the budget of Rs {budget:.0f}. "
            "Ask the user to approve the extra amount, or pick cheaper items.",
        )


# ---------------------------------------------------------------- location and ETA

CITY_CENTER = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bengaluru": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "madras": "Chennai",
    "pune": "Pune",
}

RIDER_SPEED_KMH = 25.0


def normalize_city(value: str | None) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    key = str(value).strip().lower()
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    return str(value).strip().title()


def city_coords(city: str | None) -> tuple[float, float]:
    return CITY_CENTER.get(normalize_city(city) or "Bengaluru", CITY_CENTER["Bengaluru"])


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> tuple[float, int]:
    """Return (distance_km, travel_minutes) between two points."""
    km = haversine_km(lat1, lng1, lat2, lng2)
    return round(km, 2), max(1, math.ceil(km / RIDER_SPEED_KMH * 60))


def estimate_eta(prep_minutes: int, user_lat: float, user_lng: float, rest_lat: float, rest_lng: float) -> tuple[int, float]:
    """Delivery ETA = preparation time + travel time. Returns (eta_minutes, distance_km)."""
    km, travel = travel_minutes(user_lat, user_lng, rest_lat, rest_lng)
    return prep_minutes + travel, km
