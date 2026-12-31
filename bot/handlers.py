"""Conversation logic, independent of Telegram.

`BotService.handle()` takes a user id and the text of one message and returns the
replies to send. Keeping it free of the Telegram library makes the whole order
flow testable without a bot token or network access.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import Catalog, format_rupiah
from .config import Settings
from .exporter import export_orders, summary_text
from .storage import STATUSES, Draft, Order, OrderItem, Storage

MAX_QTY = 100
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-]{7,17}[0-9]$")


@dataclass
class Reply:
    text: str
    document: Path | None = None
    notify_admins: list[str] = field(default_factory=list)


def _split_command(text: str) -> tuple[str | None, list[str]]:
    text = text.strip()
    if not text.startswith("/"):
        return None, text.split()
    parts = text.split()
    command = parts[0][1:].split("@", 1)[0].lower()
    return command, parts[1:]


class BotService:
    def __init__(self, settings: Settings, storage: Storage, catalog: Catalog):
        self.settings = settings
        self.storage = storage
        self.catalog = catalog

    # ------------------------------------------------------------------ entry
    def handle(
        self,
        user_id: int,
        text: str,
        username: str | None = None,
        full_name: str | None = None,
    ) -> list[Reply]:
        self.storage.remember_customer(user_id, username, full_name)
        text = (text or "").strip()
        command, args = _split_command(text)

        if command is not None:
            return self._handle_command(user_id, command, args)

        draft = self.storage.get_draft(user_id)
        if draft is not None:
            return self._handle_draft_step(draft, text)

        faq = self.catalog.match_faq(text)
        if faq is not None:
            return [Reply(f"{faq.question}\n{faq.answer}")]

        return [Reply("Maaf, saya belum mengerti pesan itu. Ketik /bantuan untuk melihat daftar perintah.")]

    # --------------------------------------------------------------- commands
    def _handle_command(self, user_id: int, command: str, args: list[str]) -> list[Reply]:
        public = {
            "start": self._cmd_start,
            "bantuan": self._cmd_help,
            "help": self._cmd_help,
            "katalog": self._cmd_catalog,
            "menu": self._cmd_catalog,
            "faq": self._cmd_faq,
            "pesan": self._cmd_order,
            "batal": self._cmd_cancel_draft,
            "pesanan": self._cmd_my_orders,
            "batalkan": self._cmd_cancel_order,
        }
        admin = {
            "rekap": self._admin_summary,
            "ekspor": self._admin_export,
            "daftar": self._admin_list,
            "status": self._admin_status,
        }
        if command in public:
            return public[command](user_id, args)
        if command in admin:
            if not self.settings.is_admin(user_id):
                return [Reply("Perintah ini hanya untuk admin toko.")]
            return admin[command](user_id, args)
        return [Reply("Perintah tidak dikenal. Ketik /bantuan untuk melihat daftar perintah.")]

    def _cmd_start(self, user_id: int, args: list[str]) -> list[Reply]:
        shop = self.settings.shop_name
        return [
            Reply(
                f"Halo! Selamat datang di {shop}.\n\n"
                "Saya asisten pemesanan otomatis. Kamu bisa:\n"
                "/katalog - lihat produk dan harga\n"
                "/pesan - buat pesanan baru\n"
                "/pesanan - lihat pesananmu\n"
                "/faq - pertanyaan yang sering diajukan\n"
                "/bantuan - semua perintah"
            )
        ]

    def _cmd_help(self, user_id: int, args: list[str]) -> list[Reply]:
        lines = [
            "Perintah pelanggan:",
            "/katalog - lihat produk dan harga",
            "/pesan [KODE] - mulai pesanan (boleh langsung dengan kode produk)",
            "/batal - batalkan proses pemesanan yang sedang berjalan",
            "/pesanan - lihat 5 pesanan terakhirmu",
            "/batalkan <nomor> - batalkan pesanan yang masih berstatus 'baru'",
            "/faq - daftar pertanyaan umum",
            "",
            "Kamu juga bisa langsung mengetik pertanyaan, misalnya \"jam buka\" atau \"ongkir\".",
        ]
        if self.settings.is_admin(user_id):
            lines += [
                "",
                "Perintah admin:",
                "/daftar [status] - daftar pesanan",
                "/status <nomor> <status> - ubah status (baru, diproses, selesai, dibatalkan)",
                "/rekap - ringkasan penjualan",
                "/ekspor [csv|xlsx] [status] - unduh laporan penjualan",
            ]
        return [Reply("\n".join(lines))]

    def _catalog_text(self) -> str:
        lines = [f"Katalog {self.settings.shop_name}:"]
        for p in self.catalog.products:
            mark = "" if p.available else " (habis)"
            desc = f" - {p.description}" if p.description else ""
            lines.append(f"{p.code}. {p.name} - {format_rupiah(p.price)}{mark}{desc}")
        lines.append("")
        lines.append("Untuk memesan, ketik /pesan lalu kirim kode produk.")
        return "\n".join(lines)

    def _cmd_catalog(self, user_id: int, args: list[str]) -> list[Reply]:
        return [Reply(self._catalog_text())]

    def _cmd_faq(self, user_id: int, args: list[str]) -> list[Reply]:
        if not self.catalog.faq:
            return [Reply("Belum ada FAQ.")]
        blocks = [f"{i}. {f.question}\n{f.answer}" for i, f in enumerate(self.catalog.faq, start=1)]
        return [Reply("\n\n".join(blocks))]

    def _cmd_order(self, user_id: int, args: list[str]) -> list[Reply]:
        draft = Draft(user_id=user_id, step="code")
        self.storage.save_draft(draft)
        if args:
            return self._handle_draft_step(draft, args[0])
        return [Reply("Siap! Kirim kode produk yang ingin dipesan.\n\n" + self._catalog_text())]

    def _cmd_cancel_draft(self, user_id: int, args: list[str]) -> list[Reply]:
        if self.storage.delete_draft(user_id):
            return [Reply("Proses pemesanan dibatalkan.")]
        return [Reply("Tidak ada proses pemesanan yang sedang berjalan.")]

    def _cmd_my_orders(self, user_id: int, args: list[str]) -> list[Reply]:
        orders = self.storage.orders_for_user(user_id)
        if not orders:
            return [Reply("Kamu belum punya pesanan. Ketik /pesan untuk mulai.")]
        return [Reply("\n\n".join(self._order_text(o) for o in orders))]

    def _cmd_cancel_order(self, user_id: int, args: list[str]) -> list[Reply]:
        if not args or not args[0].lstrip("#").isdigit():
            return [Reply("Format: /batalkan <nomor pesanan>. Contoh: /batalkan 12")]
        order_id = int(args[0].lstrip("#"))
        if self.storage.cancel_order(order_id, user_id):
            return [
                Reply(
                    f"Pesanan #{order_id} dibatalkan.",
                    notify_admins=[f"Pelanggan membatalkan pesanan #{order_id}."],
                )
            ]
        return [Reply(f"Pesanan #{order_id} tidak bisa dibatalkan. Hanya pesanan milikmu yang masih 'baru' yang bisa dibatalkan.")]

    # ------------------------------------------------------------ order draft
    def _handle_draft_step(self, draft: Draft, text: str) -> list[Reply]:
        step = draft.step
        if step == "code":
            product = self.catalog.find(text)
            if product is None:
                return [Reply("Kode produk tidak ditemukan. Kirim kode yang ada di /katalog, atau /batal.")]
            if not product.available:
                return [Reply(f"Maaf, {product.name} sedang habis. Pilih produk lain, atau /batal.")]
            draft.code = product.code
            draft.step = "qty"
            self.storage.save_draft(draft)
            return [Reply(f"{product.name} ({format_rupiah(product.price)}). Mau pesan berapa? Kirim jumlahnya, contoh: 2")]

        if step == "qty":
            if not text.isdigit() or not (1 <= int(text) <= MAX_QTY):
                return [Reply(f"Jumlah harus angka antara 1 dan {MAX_QTY}. Coba lagi, atau /batal.")]
            draft.qty = int(text)
            draft.step = "name"
            self.storage.save_draft(draft)
            return [Reply("Atas nama siapa pesanan ini?")]

        if step == "name":
            name = " ".join(text.split())
            if not (2 <= len(name) <= 80):
                return [Reply("Nama harus 2-80 karakter. Coba lagi, atau /batal.")]
            draft.name = name
            draft.step = "phone"
            self.storage.save_draft(draft)
            return [Reply("Nomor HP/WhatsApp yang bisa dihubungi?")]

        if step == "phone":
            phone = text.strip()
            if not PHONE_RE.match(phone):
                return [Reply("Nomor HP tidak valid. Contoh: 081234567890. Coba lagi, atau /batal.")]
            draft.phone = re.sub(r"[\s\-]", "", phone)
            draft.step = "address"
            self.storage.save_draft(draft)
            return [Reply("Alamat pengiriman atau tulis \"ambil di tempat\"?")]

        if step == "address":
            address = " ".join(text.split())
            if not (3 <= len(address) <= 300):
                return [Reply("Alamat harus 3-300 karakter. Coba lagi, atau /batal.")]
            draft.address = address
            draft.step = "confirm"
            self.storage.save_draft(draft)
            return [Reply(self._draft_summary(draft) + "\n\nKetik YA untuk konfirmasi, atau /batal untuk membatalkan.")]

        if step == "confirm":
            if text.lower() not in ("ya", "iya", "yes", "ok", "oke"):
                return [Reply("Ketik YA untuk konfirmasi, atau /batal untuk membatalkan.")]
            product = self.catalog.find(draft.code or "")
            if product is None or draft.qty is None or not draft.name or not draft.phone or not draft.address:
                self.storage.delete_draft(draft.user_id)
                return [Reply("Data pesanan tidak lengkap. Silakan mulai lagi dengan /pesan.")]
            order = self.storage.create_order(
                user_id=draft.user_id,
                customer_name=draft.name,
                phone=draft.phone,
                address=draft.address,
                items=[OrderItem(product.code, product.name, product.price, draft.qty)],
            )
            self.storage.delete_draft(draft.user_id)
            admin_note = "Pesanan baru masuk!\n" + self._order_text(order)
            return [
                Reply(
                    f"Terima kasih! Pesananmu tercatat.\n\n{self._order_text(order)}\n\n"
                    "Kami akan menghubungimu untuk konfirmasi. Ketik /pesanan untuk melihat status.",
                    notify_admins=[admin_note],
                )
            ]

        self.storage.delete_draft(draft.user_id)
        return [Reply("Terjadi kesalahan pada proses pemesanan. Silakan mulai lagi dengan /pesan.")]

    def _draft_summary(self, draft: Draft) -> str:
        product = self.catalog.find(draft.code or "")
        assert product is not None and draft.qty is not None
        return "\n".join(
            [
                "Mohon cek pesananmu:",
                f"Produk: {product.name} x {draft.qty}",
                f"Total: {format_rupiah(product.price * draft.qty)}",
                f"Nama: {draft.name}",
                f"HP: {draft.phone}",
                f"Alamat: {draft.address}",
            ]
        )

    @staticmethod
    def _order_text(order: Order) -> str:
        items = ", ".join(f"{i.name} x {i.qty}" for i in order.items)
        return "\n".join(
            [
                f"Pesanan #{order.id} [{order.status}]",
                f"Produk: {items}",
                f"Total: {format_rupiah(order.total)}",
                f"Nama: {order.customer_name}",
                f"HP: {order.phone}",
                f"Alamat: {order.address}",
            ]
        )

    # ------------------------------------------------------------------ admin
    def _admin_summary(self, user_id: int, args: list[str]) -> list[Reply]:
        return [Reply(summary_text(self.storage))]

    def _admin_export(self, user_id: int, args: list[str]) -> list[Reply]:
        fmt = "csv"
        status = None
        for arg in args:
            a = arg.lower()
            if a in ("csv", "xlsx", "excel"):
                fmt = "xlsx" if a in ("xlsx", "excel") else "csv"
            elif a in STATUSES:
                status = a
            else:
                return [Reply("Format: /ekspor [csv|xlsx] [baru|diproses|selesai|dibatalkan]")]
        path, count = export_orders(self.storage, self.settings.export_dir, fmt=fmt, status=status)
        if count == 0:
            return [Reply("Belum ada pesanan yang cocok untuk diekspor.", document=path)]
        return [Reply(f"Ekspor {fmt.upper()} selesai: {count} pesanan.", document=path)]

    def _admin_list(self, user_id: int, args: list[str]) -> list[Reply]:
        status = args[0].lower() if args else None
        if status and status not in STATUSES:
            return [Reply(f"Status tidak dikenal. Pilihan: {', '.join(STATUSES)}")]
        orders = self.storage.list_orders(status=status)
        if not orders:
            return [Reply("Belum ada pesanan.")]
        lines = [
            f"#{o.id} [{o.status}] {o.customer_name} - "
            + ", ".join(f"{i.name} x{i.qty}" for i in o.items)
            + f" - {format_rupiah(o.total)}"
            for o in orders[-30:]
        ]
        return [Reply("\n".join(lines))]

    def _admin_status(self, user_id: int, args: list[str]) -> list[Reply]:
        if len(args) < 2 or not args[0].lstrip("#").isdigit():
            return [Reply("Format: /status <nomor> <baru|diproses|selesai|dibatalkan>")]
        order_id = int(args[0].lstrip("#"))
        status = args[1].lower()
        if status not in STATUSES:
            return [Reply(f"Status tidak dikenal. Pilihan: {', '.join(STATUSES)}")]
        if not self.storage.update_status(order_id, status):
            return [Reply(f"Pesanan #{order_id} tidak ditemukan.")]
        return [Reply(f"Pesanan #{order_id} sekarang berstatus '{status}'.")]
