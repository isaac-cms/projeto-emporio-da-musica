"""Loads and normalises the CSV data. Pure functions, no LLM involved."""
import csv
import json
import re
import unicodedata
from functools import lru_cache

from .config import DATA_DIR

PREFIX = "desafio_tecnico_ai_eng - "


def norm(text: str) -> str:
    """Lowercase + strip accents, for forgiving matching."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def _read(name: str) -> list[dict]:
    with open(DATA_DIR / f"{PREFIX}{name}.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def load() -> dict:
    categories = {int(r["category_id"]): r for r in _read("categories")}

    products = {}
    for r in _read("products"):
        try:
            specs = json.loads(r["specs"]) if r["specs"] else {}
        except json.JSONDecodeError:
            specs = {}
        pid = int(r["product_id"])
        products[pid] = {
            "id": pid,
            "name": r["name"].strip(),
            "price": float(r["price_brl"]),
            "category_id": int(r["category_id"]),
            "category": categories[int(r["category_id"])]["name"],
            "description": r["description"],
            "stock": int(r["stock_quantity"] or 0),
            "status": r["status"],  # active | discontinued | coming_soon
            "specs": specs,
        }

    # Only promotions flagged active count; the rest are expired (policy 7.3).
    promos = {}
    for r in _read("promotions"):
        if r["is_active"] == "1":
            promos[int(r["product_id"])] = {
                "percent": float(r["discount_percent"]),
                "name": r["description"],
            }

    customers = {int(r["customer_id"]): r for r in _read("customers")}

    items: dict[int, list[dict]] = {}
    for r in _read("order_items"):
        items.setdefault(int(r["order_id"]), []).append(
            {"product_id": int(r["product_id"]), "quantity": int(r["quantity"])}
        )

    orders = {int(r["order_id"]): r for r in _read("orders")}
    return {
        "categories": categories,
        "products": products,
        "promos": promos,
        "customers": customers,
        "items": items,
        "orders": orders,
    }
