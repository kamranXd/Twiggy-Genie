from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    email: str
    password: str = Field(min_length=6, max_length=128)
    name: str = ""
    diet: str = "veg"
    allergens: list[str] = []
    city: str = "Bengaluru"
    address: str = ""
    lat: float | None = None
    lng: float | None = None
    default_budget: float | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdate(BaseModel):
    name: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    city: str | None = None
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    default_budget: float | None = None


class EvalTokenRequest(BaseModel):
    diet: str = "veg"
    allergens: list[str] = []
    city: str = "Bengaluru"
    budget: float | None = 500


class CartAddRequest(BaseModel):
    dish_id: str
    quantity: int = 1
    replace_quantity: bool = False


class PreviewRequest(BaseModel):
    budget: float | None = None
    allow_over_budget: bool = False


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
