"""Product catalog and FAQ loaded from a JSON file, so a shop can edit them without code."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Product:
    code: str
    name: str
    price: int
    description: str = ""
    available: bool = True


@dataclass(frozen=True)
class FaqEntry:
    question: str
    answer: str
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class Catalog:
    products: tuple[Product, ...]
    faq: tuple[FaqEntry, ...]

    def find(self, code: str) -> Product | None:
        code = code.strip().upper()
        for product in self.products:
            if product.code == code:
                return product
        return None

    @property
    def available_products(self) -> tuple[Product, ...]:
        return tuple(p for p in self.products if p.available)

    def match_faq(self, text: str) -> FaqEntry | None:
        """Return the FAQ entry whose keyword appears in the customer's message."""
        lowered = " ".join(text.lower().split())
        if not lowered:
            return None
        for entry in self.faq:
            for keyword in entry.keywords:
                if keyword.lower() in lowered:
                    return entry
        return None


def load_catalog(path: str | Path) -> Catalog:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    products: list[Product] = []
    seen: set[str] = set()
    for item in raw.get("products", []):
        code = str(item["code"]).strip().upper()
        if not code or code in seen:
            raise ValueError(f"Kode produk kosong atau duplikat: {code!r}")
        price = int(item["price"])
        if price < 0:
            raise ValueError(f"Harga produk {code} tidak boleh negatif")
        seen.add(code)
        products.append(
            Product(
                code=code,
                name=str(item["name"]).strip(),
                price=price,
                description=str(item.get("description", "")).strip(),
                available=bool(item.get("available", True)),
            )
        )
    if not products:
        raise ValueError("Katalog tidak berisi produk")
    faq = tuple(
        FaqEntry(
            question=str(entry["question"]).strip(),
            answer=str(entry["answer"]).strip(),
            keywords=tuple(str(k).strip() for k in entry.get("keywords", []) if str(k).strip()),
        )
        for entry in raw.get("faq", [])
    )
    return Catalog(products=tuple(products), faq=faq)


def format_rupiah(amount: int) -> str:
    return "Rp" + f"{amount:,}".replace(",", ".")
