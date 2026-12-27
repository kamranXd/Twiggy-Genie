"""Typed output schemas for the eight MCP tools.

The MCP SDK turns these Pydantic models into JSON output schemas and returns
each result as structured_content plus a JSON text block.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


class SampleDish(_Out):
    id: str
    name: str
    price: float
    veg_type: str


class RestaurantOut(_Out):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    rating: float
    open_hours: str
    is_open: bool
    accepts_orders: bool
    price_band: int


class RestaurantHit(RestaurantOut):
    eta_minutes: int
    distance_km: float
    matching_dishes: int
    sample_dishes: list[SampleDish]


class SearchRestaurantsOutput(_Out):
    count: int
    restaurants: list[RestaurantHit]


class DishOut(_Out):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    price: float
    prep_minutes: int
    rating: float
    allowed_for_user: bool | None = None
    not_allowed_reason: str | None = None


class GetMenuOutput(RestaurantOut):
    dishes: list[DishOut]


class CartItemOut(_Out):
    dish_id: str
    name: str
    quantity: int
    unit_price: float
    line_total: float
    veg_type: str
    spice_level: int
    allergens: list[str] | None
    prep_minutes: int
    restaurant_id: str


class CartOutput(_Out):
    items: list[CartItemOut]
    restaurant: RestaurantOut | None
    subtotal: float
    delivery_fee: float
    total: float
    eta_minutes: int | None
    default_budget: float
    within_budget: bool
    empty: bool


class PreviewOrderOutput(_Out):
    confirmation_id: str
    restaurant: RestaurantOut
    items: list[CartItemOut]
    subtotal: float
    delivery_fee: float
    total: float
    eta_minutes: int
    budget: float | None
    expires_at: str
    expires_in_minutes: int
    needs_extra_confirmation: bool
    warnings: list[str]


class OrderItemOut(_Out):
    dish_id: str
    name: str
    veg_type: str
    allergens: list[str]
    price: float
    quantity: int
    line_total: float


class OrderEventOut(_Out):
    status: str
    at: str


class OrderOutput(_Out):
    id: int
    status: str
    restaurant_id: str
    restaurant_name: str | None
    items: list[OrderItemOut]
    subtotal: float
    delivery_fee: float
    total: float
    address: str
    eta_minutes: int
    placed_at: str
    can_cancel: bool
    events: list[OrderEventOut]
    remaining_minutes: int | None = None
