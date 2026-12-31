"""Entry points.

Run the bot:            python -m bot.main
Export without Telegram: python -m bot.main export --format xlsx
Try the flow in a terminal (no token needed): python -m bot.main demo
"""

from __future__ import annotations

import argparse
import logging
import sys

from .catalog import load_catalog
from .config import Settings, load_settings
from .exporter import export_orders
from .handlers import BotService
from .storage import STATUSES, Storage

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("order-assistant")


def build_service(settings: Settings) -> BotService:
    storage = Storage(settings.db_path)
    catalog = load_catalog(settings.catalog_path)
    return BotService(settings, storage, catalog)


def run_bot(settings: Settings) -> int:
    if not settings.bot_token:
        print("BOT_TOKEN belum diisi. Salin .env.example menjadi .env lalu isi token dari @BotFather.", file=sys.stderr)
        return 2
    try:
        from telegram import Update
        from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters
    except ImportError:
        print("Library python-telegram-bot belum terpasang. Jalankan: pip install -r requirements.txt", file=sys.stderr)
        return 2

    service = build_service(settings)

    async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.effective_message
        user = update.effective_user
        if message is None or user is None or message.text is None:
            return
        replies = service.handle(user.id, message.text, user.username, user.full_name)
        for reply in replies:
            await message.reply_text(reply.text)
            if reply.document is not None:
                with reply.document.open("rb") as fh:
                    await message.reply_document(document=fh, filename=reply.document.name)
            for note in reply.notify_admins:
                for admin_id in settings.admin_ids:
                    if admin_id != user.id:
                        try:
                            await context.bot.send_message(chat_id=admin_id, text=note)
                        except Exception:  # admin may not have started the bot yet
                            log.warning("Gagal mengirim notifikasi ke admin %s", admin_id)

    app = Application.builder().token(settings.bot_token).build()
    app.add_handler(CommandHandler(
        ["start", "bantuan", "help", "katalog", "menu", "faq", "pesan", "batal", "pesanan", "batalkan",
         "rekap", "ekspor", "daftar", "status"],
        on_text,
    ))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot berjalan. Tekan Ctrl+C untuk berhenti.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


def run_export(settings: Settings, fmt: str, status: str | None) -> int:
    storage = Storage(settings.db_path)
    path, count = export_orders(storage, settings.export_dir, fmt=fmt, status=status)
    print(f"{count} pesanan diekspor ke {path}")
    return 0


def run_demo(settings: Settings) -> int:
    """Interactive terminal session that uses the same logic as the Telegram bot."""
    service = build_service(settings)
    user_id = next(iter(settings.admin_ids), 1)
    print("Mode demo (ketik /keluar untuk berhenti). Kamu berperan sebagai admin." if settings.admin_ids
          else "Mode demo (ketik /keluar untuk berhenti). Set ADMIN_IDS agar perintah admin aktif.")
    for reply in service.handle(user_id, "/start"):
        print(reply.text)
    while True:
        try:
            text = input("\n> ")
        except (EOFError, KeyboardInterrupt):
            break
        if text.strip() in ("/keluar", "/quit", "/exit"):
            break
        for reply in service.handle(user_id, text):
            print(reply.text)
            if reply.document:
                print(f"[file] {reply.document}")
            for note in reply.notify_admins:
                print(f"[notifikasi admin] {note}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Telegram Order Assistant")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="jalankan bot Telegram (default)")
    exp = sub.add_parser("export", help="ekspor pesanan ke CSV/Excel tanpa Telegram")
    exp.add_argument("--format", choices=["csv", "xlsx"], default="csv")
    exp.add_argument("--status", choices=list(STATUSES))
    sub.add_parser("demo", help="coba alur bot di terminal tanpa token")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.command == "export":
        return run_export(settings, args.format, args.status)
    if args.command == "demo":
        return run_demo(settings)
    return run_bot(settings)


if __name__ == "__main__":
    raise SystemExit(main())
