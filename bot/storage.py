"""SQLite persistence for customers, orders, order items, and in-progress order drafts."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

STATUSES = ("baru", "diproses", "selesai", "dibatalkan")

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    user_id     INTEGER PRIMARY KEY,
    username    TEXT,
    full_name   TEXT,
    first_seen  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    customer_name  TEXT NOT NULL,
    phone          TEXT NOT NULL,
    address        TEXT NOT NULL,
    note           TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'baru',
    total          INTEGER NOT NULL,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    code        TEXT NOT NULL,
    name        TEXT NOT NULL,
    price       INTEGER NOT NULL,
    qty         INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
    user_id     INTEGER PRIMARY KEY,
    step        TEXT NOT NULL,
    code        TEXT,
    qty         INTEGER,
    name        TEXT,
    phone       TEXT,
    address     TEXT,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class OrderItem:
    code: str
    name: str
    price: int
    qty: int

    @property
    def subtotal(self) -> int:
        return self.price * self.qty


@dataclass
class Order:
    id: int
    user_id: int
    customer_name: str
    phone: str
    address: str
    note: str
    status: str
    total: int
    created_at: str
    items: list[OrderItem]


@dataclass
class Draft:
    user_id: int
    step: str
    code: str | None = None
    qty: int | None = None
    name: str | None = None
    phone: str | None = None
    address: str | None = None


class Storage:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._memory_conn: sqlite3.Connection | None = None
        if self.db_path == ":memory:":
            self._memory_conn = self._connect()
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = self._memory_conn or self._connect()
        try:
            with conn:
                yield conn
        finally:
            if self._memory_conn is None:
                conn.close()

    # ---------- customers ----------
    def remember_customer(self, user_id: int, username: str | None, full_name: str | None) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO customers (user_id, username, full_name, first_seen)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET username = excluded.username,
                                                  full_name = excluded.full_name
                """,
                (user_id, username, full_name, utc_now()),
            )

    # ---------- drafts (order intake in progress) ----------
    def get_draft(self, user_id: int) -> Draft | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM drafts WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            return None
        return Draft(row["user_id"], row["step"], row["code"], row["qty"], row["name"], row["phone"], row["address"])

    def save_draft(self, draft: Draft) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO drafts (user_id, step, code, qty, name, phone, address, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET step = excluded.step, code = excluded.code,
                    qty = excluded.qty, name = excluded.name, phone = excluded.phone,
                    address = excluded.address, updated_at = excluded.updated_at
                """,
                (draft.user_id, draft.step, draft.code, draft.qty, draft.name, draft.phone, draft.address, utc_now()),
            )

    def delete_draft(self, user_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM drafts WHERE user_id = ?", (user_id,))
            return cur.rowcount > 0

    # ---------- orders ----------
    def create_order(
        self,
        user_id: int,
        customer_name: str,
        phone: str,
        address: str,
        items: list[OrderItem],
        note: str = "",
    ) -> Order:
        if not items:
            raise ValueError("Pesanan harus berisi minimal satu produk")
        for item in items:
            if item.qty <= 0:
                raise ValueError("Jumlah produk harus lebih dari 0")
        total = sum(item.subtotal for item in items)
        created_at = utc_now()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO orders (user_id, customer_name, phone, address, note, status, total, created_at)
                VALUES (?, ?, ?, ?, ?, 'baru', ?, ?)
                """,
                (user_id, customer_name, phone, address, note, total, created_at),
            )
            order_id = int(cur.lastrowid)
            conn.executemany(
                "INSERT INTO order_items (order_id, code, name, price, qty) VALUES (?, ?, ?, ?, ?)",
                [(order_id, i.code, i.name, i.price, i.qty) for i in items],
            )
        order = self.get_order(order_id)
        assert order is not None
        return order

    def _items_for(self, conn: sqlite3.Connection, order_id: int) -> list[OrderItem]:
        rows = conn.execute(
            "SELECT code, name, price, qty FROM order_items WHERE order_id = ? ORDER BY id", (order_id,)
        ).fetchall()
        return [OrderItem(r["code"], r["name"], r["price"], r["qty"]) for r in rows]

    def _to_order(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Order:
        return Order(
            id=row["id"],
            user_id=row["user_id"],
            customer_name=row["customer_name"],
            phone=row["phone"],
            address=row["address"],
            note=row["note"],
            status=row["status"],
            total=row["total"],
            created_at=row["created_at"],
            items=self._items_for(conn, row["id"]),
        )

    def get_order(self, order_id: int) -> Order | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._to_order(conn, row) if row else None

    def orders_for_user(self, user_id: int, limit: int = 5) -> list[Order]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
            ).fetchall()
            return [self._to_order(conn, r) for r in rows]

    def list_orders(self, status: str | None = None, since: str | None = None) -> list[Order]:
        query = "SELECT * FROM orders"
        clauses: list[str] = []
        params: list[object] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if since:
            clauses.append("created_at >= ?")
            params.append(since)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id"
        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._to_order(conn, r) for r in rows]

    def update_status(self, order_id: int, status: str) -> bool:
        if status not in STATUSES:
            raise ValueError(f"Status tidak dikenal: {status}. Pilihan: {', '.join(STATUSES)}")
        with self._conn() as conn:
            cur = conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
            return cur.rowcount > 0

    def cancel_order(self, order_id: int, user_id: int) -> bool:
        """Customers may cancel only their own orders that are still 'baru'."""
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status = 'dibatalkan' WHERE id = ? AND user_id = ? AND status = 'baru'",
                (order_id, user_id),
            )
            return cur.rowcount > 0

    def summary(self) -> dict[str, object]:
        with self._conn() as conn:
            by_status = {
                r["status"]: r["n"]
                for r in conn.execute("SELECT status, COUNT(*) AS n FROM orders GROUP BY status")
            }
            revenue = conn.execute(
                "SELECT COALESCE(SUM(total), 0) AS s FROM orders WHERE status != 'dibatalkan'"
            ).fetchone()["s"]
            top = conn.execute(
                """
                SELECT i.name, SUM(i.qty) AS qty
                FROM order_items i JOIN orders o ON o.id = i.order_id
                WHERE o.status != 'dibatalkan'
                GROUP BY i.code, i.name ORDER BY qty DESC, i.name LIMIT 5
                """
            ).fetchall()
        return {
            "total_orders": sum(by_status.values()),
            "by_status": by_status,
            "revenue": int(revenue),
            "top_products": [(r["name"], int(r["qty"])) for r in top],
        }
