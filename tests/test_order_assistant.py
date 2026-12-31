import csv
import json
from pathlib import Path

import pytest

from bot.catalog import Catalog, format_rupiah, load_catalog
from bot.config import load_settings
from bot.exporter import COLUMNS, export_orders, write_csv, write_xlsx
from bot.handlers import BotService
from bot.storage import OrderItem, Storage

CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "catalog.example.json"
ADMIN = 999
CUSTOMER = 111


@pytest.fixture
def catalog() -> Catalog:
    return load_catalog(CATALOG_PATH)


@pytest.fixture
def storage() -> Storage:
    return Storage(":memory:")


@pytest.fixture
def service(tmp_path, storage, catalog) -> BotService:
    settings = load_settings(
        {
            "BOT_TOKEN": "test",
            "ADMIN_IDS": str(ADMIN),
            "EXPORT_DIR": str(tmp_path / "exports"),
            "SHOP_NAME": "Kebab Contoh",
        }
    )
    return BotService(settings, storage, catalog)


def texts(replies) -> str:
    return "\n".join(r.text for r in replies)


def place_order(service: BotService, user_id: int = CUSTOMER, code: str = "K2", qty: str = "2") -> str:
    service.handle(user_id, "/pesan")
    service.handle(user_id, code)
    service.handle(user_id, qty)
    service.handle(user_id, "Budi Santoso")
    service.handle(user_id, "0812-3456-7890")
    service.handle(user_id, "Jl. Contoh No. 1, Gresik")
    return texts(service.handle(user_id, "YA"))


# ---------------------------------------------------------------- config
def test_admin_ids_parsing():
    s = load_settings({"ADMIN_IDS": "1, 2;3"})
    assert s.admin_ids == frozenset({1, 2, 3})
    assert s.is_admin(2)
    assert not s.is_admin(4)
    assert not s.is_admin(None)


def test_admin_ids_invalid():
    with pytest.raises(ValueError):
        load_settings({"ADMIN_IDS": "abc"})


# ---------------------------------------------------------------- catalog
def test_catalog_loads_products_and_faq(catalog):
    assert catalog.find("k2").name == "Kebab Cheese"
    assert catalog.find("ZZ") is None
    assert len(catalog.available_products) == len(catalog.products) - 1
    assert catalog.match_faq("Kak jam buka sampai jam berapa?").question == "Jam buka?"
    assert catalog.match_faq("halo") is None


def test_catalog_rejects_duplicate_codes(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"products": [{"code": "A", "name": "x", "price": 1}, {"code": "a", "name": "y", "price": 2}]}))
    with pytest.raises(ValueError):
        load_catalog(path)


def test_format_rupiah():
    assert format_rupiah(15000) == "Rp15.000"
    assert format_rupiah(1250000) == "Rp1.250.000"


# ---------------------------------------------------------------- storage
def test_create_and_get_order(storage):
    order = storage.create_order(CUSTOMER, "Budi", "081234567890", "Gresik", [OrderItem("K1", "Kebab Original", 15000, 3)])
    assert order.id == 1
    assert order.total == 45000
    assert order.status == "baru"
    fetched = storage.get_order(1)
    assert fetched.items[0].qty == 3
    assert storage.orders_for_user(CUSTOMER)[0].id == 1


def test_create_order_requires_items(storage):
    with pytest.raises(ValueError):
        storage.create_order(CUSTOMER, "Budi", "0812", "Gresik", [])
    with pytest.raises(ValueError):
        storage.create_order(CUSTOMER, "Budi", "0812", "Gresik", [OrderItem("K1", "K", 1, 0)])


def test_status_update_and_customer_cancel(storage):
    storage.create_order(CUSTOMER, "Budi", "0812", "Gresik", [OrderItem("K1", "K", 1000, 1)])
    assert storage.update_status(1, "diproses")
    assert storage.get_order(1).status == "diproses"
    with pytest.raises(ValueError):
        storage.update_status(1, "hilang")
    assert not storage.update_status(42, "selesai")
    # already being processed -> customer cannot cancel
    assert not storage.cancel_order(1, CUSTOMER)
    storage.create_order(CUSTOMER, "Budi", "0812", "Gresik", [OrderItem("K1", "K", 1000, 1)])
    assert not storage.cancel_order(2, 222)  # someone else's order
    assert storage.cancel_order(2, CUSTOMER)


def test_summary_excludes_cancelled(storage):
    storage.create_order(CUSTOMER, "A", "0812", "x", [OrderItem("K1", "Kebab Original", 15000, 2)])
    storage.create_order(CUSTOMER, "B", "0812", "x", [OrderItem("K2", "Kebab Cheese", 18000, 1)])
    storage.update_status(2, "dibatalkan")
    s = storage.summary()
    assert s["total_orders"] == 2
    assert s["revenue"] == 30000
    assert s["top_products"] == [("Kebab Original", 2)]


def test_storage_persists_to_file(tmp_path):
    db = tmp_path / "nested" / "orders.db"
    s1 = Storage(db)
    s1.create_order(CUSTOMER, "Budi", "0812", "Gresik", [OrderItem("K1", "K", 1000, 1)])
    s2 = Storage(db)
    assert s2.get_order(1).customer_name == "Budi"


# ---------------------------------------------------------------- order flow
def test_start_and_catalog(service):
    assert "Kebab Contoh" in texts(service.handle(CUSTOMER, "/start"))
    catalog_text = texts(service.handle(CUSTOMER, "/katalog"))
    assert "K1. Kebab Original - Rp15.000" in catalog_text
    assert "(habis)" in catalog_text


def test_full_order_flow(service, storage):
    service.handle(CUSTOMER, "/pesan")
    assert storage.get_draft(CUSTOMER).step == "code"
    assert "Kebab Cheese" in texts(service.handle(CUSTOMER, "k2"))
    service.handle(CUSTOMER, "2")
    service.handle(CUSTOMER, "Budi Santoso")
    service.handle(CUSTOMER, "0812-3456-7890")
    confirm = texts(service.handle(CUSTOMER, "Jl. Contoh No. 1"))
    assert "Total: Rp36.000" in confirm
    replies = service.handle(CUSTOMER, "ya")
    done = texts(replies)
    assert "Pesanan #1" in done
    assert replies[0].notify_admins and "Pesanan baru" in replies[0].notify_admins[0]
    assert storage.get_draft(CUSTOMER) is None
    order = storage.get_order(1)
    assert order.phone == "081234567890"
    assert order.total == 36000
    assert order.user_id == CUSTOMER


def test_order_with_code_argument(service, storage):
    reply = texts(service.handle(CUSTOMER, "/pesan K1"))
    assert "Mau pesan berapa" in reply
    assert storage.get_draft(CUSTOMER).code == "K1"


def test_order_flow_validation(service, storage):
    service.handle(CUSTOMER, "/pesan")
    assert "tidak ditemukan" in texts(service.handle(CUSTOMER, "XX"))
    assert "habis" in texts(service.handle(CUSTOMER, "M2"))
    service.handle(CUSTOMER, "K1")
    for bad in ("0", "abc", "101", "-2"):
        assert "Jumlah harus" in texts(service.handle(CUSTOMER, bad))
    service.handle(CUSTOMER, "1")
    assert "Nama harus" in texts(service.handle(CUSTOMER, "A"))
    service.handle(CUSTOMER, "Siti")
    assert "tidak valid" in texts(service.handle(CUSTOMER, "telepon saya"))
    service.handle(CUSTOMER, "+62 812 3456 7890")
    assert "Alamat harus" in texts(service.handle(CUSTOMER, "x"))
    service.handle(CUSTOMER, "ambil di tempat")
    assert "Ketik YA" in texts(service.handle(CUSTOMER, "nanti dulu"))
    assert storage.list_orders() == []
    assert "tercatat" in texts(service.handle(CUSTOMER, "YA"))
    assert len(storage.list_orders()) == 1


def test_cancel_draft(service, storage):
    service.handle(CUSTOMER, "/pesan")
    assert "dibatalkan" in texts(service.handle(CUSTOMER, "/batal"))
    assert storage.get_draft(CUSTOMER) is None
    assert "Tidak ada" in texts(service.handle(CUSTOMER, "/batal"))


def test_faq_auto_response(service):
    assert "10.00-21.00" in texts(service.handle(CUSTOMER, "jam buka?"))
    assert "ongkir" in texts(service.handle(CUSTOMER, "/faq")).lower()
    assert "belum mengerti" in texts(service.handle(CUSTOMER, "asdf qwerty"))


def test_customer_orders_and_cancel(service, storage):
    place_order(service)
    assert "Pesanan #1 [baru]" in texts(service.handle(CUSTOMER, "/pesanan"))
    assert "belum punya pesanan" in texts(service.handle(222, "/pesanan"))
    replies = service.handle(CUSTOMER, "/batalkan 1")
    assert "dibatalkan" in texts(replies)
    assert replies[0].notify_admins
    assert storage.get_order(1).status == "dibatalkan"


def test_command_with_bot_username(service):
    assert "Katalog" in texts(service.handle(CUSTOMER, "/katalog@KebabBot"))


# ---------------------------------------------------------------- admin
def test_admin_commands_blocked_for_customers(service):
    for cmd in ("/rekap", "/ekspor", "/daftar", "/status 1 selesai"):
        assert "hanya untuk admin" in texts(service.handle(CUSTOMER, cmd))


def test_admin_status_and_list(service, storage):
    place_order(service)
    assert "diproses" in texts(service.handle(ADMIN, "/status 1 diproses"))
    assert storage.get_order(1).status == "diproses"
    assert "#1 [diproses]" in texts(service.handle(ADMIN, "/daftar diproses"))
    assert "tidak ditemukan" in texts(service.handle(ADMIN, "/status 77 selesai"))
    assert "Format" in texts(service.handle(ADMIN, "/status abc"))
    assert "Ringkasan penjualan" in texts(service.handle(ADMIN, "/rekap"))
    assert "Perintah admin" in texts(service.handle(ADMIN, "/bantuan"))


# ---------------------------------------------------------------- export
def test_csv_export(service, storage, tmp_path):
    place_order(service, qty="2")
    place_order(service, user_id=222, code="K1", qty="1")
    path = write_csv(storage.list_orders(), tmp_path / "out.csv")
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == COLUMNS
    assert len(rows) == 3
    first = dict(zip(COLUMNS, rows[1]))
    assert first["produk"] == "Kebab Cheese"
    assert first["jumlah"] == "2"
    assert first["subtotal"] == "36000"
    assert first["nama_pelanggan"] == "Budi Santoso"


def test_xlsx_export(service, storage, tmp_path):
    from openpyxl import load_workbook

    place_order(service)
    path = write_xlsx(storage.list_orders(), tmp_path / "out.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames == ["Pesanan", "Ringkasan"]
    ws = wb["Pesanan"]
    assert [c.value for c in ws[1]] == COLUMNS
    assert ws.max_row == 2
    assert wb["Ringkasan"]["A2"].value == "baru"


def test_admin_export_command_creates_file(service):
    place_order(service)
    for fmt, ext in (("csv", ".csv"), ("xlsx", ".xlsx")):
        replies = service.handle(ADMIN, f"/ekspor {fmt}")
        doc = replies[0].document
        assert doc is not None and doc.suffix == ext and doc.exists()
        assert "1 pesanan" in replies[0].text


def test_export_orders_filter_and_bad_format(service, storage, tmp_path):
    place_order(service)
    path, count = export_orders(storage, tmp_path, fmt="csv", status="selesai")
    assert count == 0 and path.exists()
    with pytest.raises(ValueError):
        export_orders(storage, tmp_path, fmt="pdf")


def test_cli_export(tmp_path, monkeypatch, capsys):
    from bot.main import main

    db = tmp_path / "orders.db"
    s = Storage(db)
    s.create_order(CUSTOMER, "Budi", "0812", "Gresik", [OrderItem("K1", "Kebab Original", 15000, 1)])
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    assert main(["export", "--format", "xlsx"]) == 0
    out = capsys.readouterr().out
    assert "1 pesanan diekspor" in out
    assert list((tmp_path / "exports").glob("*.xlsx"))
