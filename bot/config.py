"""Configuration loaded from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CATALOG = BASE_DIR / "data" / "catalog.example.json"


def _parse_admin_ids(raw: str) -> frozenset[int]:
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError as exc:
            raise ValueError(f"ADMIN_IDS berisi nilai yang bukan angka: {part!r}") from exc
    return frozenset(ids)


@dataclass(frozen=True)
class Settings:
    bot_token: str = ""
    admin_ids: frozenset[int] = field(default_factory=frozenset)
    db_path: Path = BASE_DIR / "orders.db"
    catalog_path: Path = DEFAULT_CATALOG
    export_dir: Path = BASE_DIR / "exports"
    shop_name: str = "Toko Saya"

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.admin_ids


def read_env_file(path: str | Path) -> dict[str, str]:
    """Minimal .env reader (KEY=VALUE lines, '#' comments). No extra dependency needed."""
    values: dict[str, str] = {}
    path = Path(path)
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if value[:1] not in ("\"", "'") and " #" in value:
            value = value.split(" #", 1)[0].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_settings(env: dict[str, str] | None = None) -> Settings:
    if env is None:
        # Real environment variables win over values from .env
        env = {**read_env_file(BASE_DIR / ".env"), **os.environ}

    def path(key: str, default: Path) -> Path:
        value = env.get(key, "").strip()
        return Path(value).expanduser() if value else default

    return Settings(
        bot_token=env.get("BOT_TOKEN", "").strip(),
        admin_ids=_parse_admin_ids(env.get("ADMIN_IDS", "")),
        db_path=path("DB_PATH", BASE_DIR / "orders.db"),
        catalog_path=path("CATALOG_PATH", DEFAULT_CATALOG),
        export_dir=path("EXPORT_DIR", BASE_DIR / "exports"),
        shop_name=env.get("SHOP_NAME", "").strip() or "Toko Saya",
    )
