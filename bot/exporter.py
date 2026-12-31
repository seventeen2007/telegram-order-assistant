"""Export orders to CSV (stdlib) and Excel .xlsx (openpyxl)."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from .catalog import format_rupiah
from .storage import Order, Storage

COLUMNS = [
    "order_id",
    "tanggal_utc",
    "status",
    "nama_pelanggan",
    "telepon",
    "alamat",
    "kode_produk",
    "produk",
    "harga_satuan",
    "jumlah",
    "subtotal",
    "total_pesanan",
    "catatan",
    "telegram_user_id",
]


def order_rows(orders: list[Order]) -> list[list[object]]:
    """One row per order item, so the sheet can be filtered or pivoted by product."""
    rows: list[list[object]] = []
    for order in orders:
        for item in order.items:
            rows.append(
                [
                    order.id,
                    order.created_at,
                    order.status,
                    order.customer_name,
                    order.phone,
                    order.address,
                    item.code,
                    item.name,
                    item.price,
                    item.qty,
                    item.subtotal,
                    order.total,
                    order.note,
                    order.user_id,
                ]
            )
    return rows


def write_csv(orders: list[Order], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig keeps Indonesian text and Excel happy when the file is double-clicked.
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        writer.writerows(order_rows(orders))
    return path


def write_xlsx(orders: list[Order], path: str | Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Pesanan"
    ws.append(COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in order_rows(orders):
        ws.append(row)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    summary = wb.create_sheet("Ringkasan")
    summary.append(["status", "jumlah_pesanan", "total_nilai"])
    for cell in summary[1]:
        cell.font = Font(bold=True)
    by_status: dict[str, list[int]] = {}
    for order in orders:
        bucket = by_status.setdefault(order.status, [0, 0])
        bucket[0] += 1
        bucket[1] += order.total
    for status in sorted(by_status):
        summary.append([status, *by_status[status]])
    active = [o for o in orders if o.status != "dibatalkan"]
    summary.append([])
    summary.append(["total (tanpa dibatalkan)", len(active), sum(o.total for o in active)])

    for sheet in (ws, summary):
        for idx, column in enumerate(sheet.columns, start=1):
            width = max((len(str(c.value)) for c in column if c.value is not None), default=8)
            sheet.column_dimensions[get_column_letter(idx)].width = min(max(width + 2, 10), 45)

    wb.save(path)
    return path


def export_orders(
    storage: Storage,
    export_dir: str | Path,
    fmt: str = "csv",
    status: str | None = None,
) -> tuple[Path, int]:
    """Write an export file and return (path, number of orders exported)."""
    fmt = fmt.lower()
    if fmt not in ("csv", "xlsx"):
        raise ValueError("Format ekspor harus csv atau xlsx")
    orders = storage.list_orders(status=status)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    suffix = f"-{status}" if status else ""
    path = Path(export_dir) / f"pesanan{suffix}-{stamp}.{fmt}"
    if fmt == "csv":
        write_csv(orders, path)
    else:
        write_xlsx(orders, path)
    return path, len(orders)


def summary_text(storage: Storage) -> str:
    s = storage.summary()
    lines = [
        "Ringkasan penjualan",
        f"Total pesanan: {s['total_orders']}",
    ]
    by_status: dict[str, int] = s["by_status"]  # type: ignore[assignment]
    for status in ("baru", "diproses", "selesai", "dibatalkan"):
        lines.append(f"- {status}: {by_status.get(status, 0)}")
    lines.append(f"Nilai pesanan (tanpa dibatalkan): {format_rupiah(int(s['revenue']))}")  # type: ignore[arg-type]
    top: list[tuple[str, int]] = s["top_products"]  # type: ignore[assignment]
    if top:
        lines.append("Produk terlaris:")
        lines.extend(f"- {name}: {qty} pcs" for name, qty in top)
    return "\n".join(lines)
