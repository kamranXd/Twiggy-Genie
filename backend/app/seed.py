"""Create tables and import the Twiggy dataset.

Run: python -m app.seed
"""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .database import Base, SessionLocal, engine
from .models import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "twiggy_genie_v1"


def seed(db: Session, data_dir: Path = DATA_DIR) -> dict:
    restaurants = json.loads((data_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((data_dir / "dishes.json").read_text(encoding="utf-8"))

    # Simple and repeatable: replace catalog rows. Users, carts and orders stay.
    db.execute(delete(Dish))
    db.execute(delete(Restaurant))
    db.flush()

    db.add_all(
        Restaurant(
            id=r["id"],
            name=r["name"],
            city=r["city"],
            cuisine=r["cuisine"],
            description=r["description"],
            lat=float(r["lat"]),
            lng=float(r["lng"]),
            rating=float(r["rating"]),
            open_hours=r["open_hours"],
            is_open=bool(r["is_open"]),
            price_band=int(r["price_band"]),
        )
        for r in restaurants
    )
    db.flush()
    db.add_all(
        Dish(
            id=d["id"],
            restaurant_id=d["restaurant_id"],
            name=d["name"],
            veg_type=d["veg_type"],
            jain_friendly=bool(d["jain_friendly"]),
            spice_level=int(d["spice_level"]),
            allergens=list(d["allergens"]) if d.get("allergens") is not None else None,
            price=float(d["price"]),
            prep_minutes=int(d["prep_minutes"]),
            rating=float(d["rating"]),
        )
        for d in dishes
    )
    db.commit()
    return {"restaurants": len(restaurants), "dishes": len(dishes)}


def seed_if_empty(db: Session) -> dict | None:
    if db.scalar(select(func.count()).select_from(Restaurant)):
        return None
    return seed(db)


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        counts = seed(db)
    print(f"Seeded {counts['restaurants']} restaurants and {counts['dishes']} dishes.")


if __name__ == "__main__":
    main()
