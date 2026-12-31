# Telegram Order Assistant

Bot Telegram ringan untuk UMKM dan penjual online: pelanggan melihat katalog, membuat pesanan terstruktur, dan mendapat jawaban FAQ otomatis. Semua pesanan tersimpan di SQLite, dan pemilik toko bisa mengunduh laporan penjualan ke CSV atau Excel dengan satu perintah.

*A lightweight Telegram bot for small businesses and online sellers: catalog browsing, structured order intake, automatic FAQ answers, SQLite storage, and one-command CSV/Excel sales export.*

Contoh katalog di repo ini memakai menu kebab, terinspirasi dari kebutuhan pencatatan pesanan usaha makanan kecil.

## Fitur

- **Katalog produk** dari file JSON (`/katalog`), termasuk penanda produk yang habis.
- **Pemesanan terstruktur** (`/pesan`): bot menanyakan kode produk, jumlah, nama, nomor HP, dan alamat satu per satu, lalu meminta konfirmasi `YA`. Setiap jawaban divalidasi.
- **Proses pemesanan tersimpan di database**, jadi tidak hilang kalau bot di-restart.
- **FAQ otomatis** (`/faq`), dan bot juga menjawab pesan biasa yang mengandung kata kunci seperti "jam buka" atau "ongkir".
- **Riwayat pesanan pelanggan** (`/pesanan`) dan pembatalan pesanan yang masih `baru` (`/batalkan <nomor>`).
- **Notifikasi admin** setiap ada pesanan baru atau pesanan dibatalkan pelanggan.
- **Perintah admin**: `/daftar`, `/status`, `/rekap`, `/ekspor csv`, `/ekspor xlsx`.
- **Ekspor CSV dan Excel (.xlsx)** lewat perintah bot atau command line. File Excel punya sheet ringkasan per status.
- **Mode demo terminal** untuk mencoba alur bot tanpa token Telegram.
- **25 tes otomatis** (pytest) untuk penyimpanan, alur pemesanan, hak akses admin, dan ekspor.

## Struktur proyek

```
telegram-order-assistant/
├── bot/
│   ├── __init__.py
│   ├── __main__.py      # python -m bot
│   ├── catalog.py       # baca katalog & FAQ dari JSON
│   ├── config.py        # pengaturan dari environment / .env
│   ├── exporter.py      # ekspor CSV & XLSX, ringkasan penjualan
│   ├── handlers.py      # logika percakapan (tanpa dependensi Telegram)
│   ├── main.py          # koneksi ke Telegram + CLI (run/export/demo)
│   └── storage.py       # SQLite: pelanggan, pesanan, item, draft
├── data/
│   └── catalog.example.json
├── tests/
│   ├── conftest.py
│   └── test_order_assistant.py
├── .env.example
├── .gitignore
├── LICENSE
├── requirements.txt
└── requirements-dev.txt
```

## Arsitektur

```
Telegram  ──►  bot/main.py  ──►  bot/handlers.py (BotService)
                                      │
                    ┌─────────────────┼──────────────────┐
                    ▼                 ▼                  ▼
             bot/catalog.py    bot/storage.py     bot/exporter.py
             (produk & FAQ)    (SQLite)           (CSV / XLSX)
```

Logika percakapan di `BotService.handle(user_id, text)` hanya menerima teks dan mengembalikan daftar balasan. Lapisan Telegram di `main.py` hanya meneruskan pesan dan mengirim balasan, termasuk file ekspor dan notifikasi ke admin. Karena itu seluruh alur bisa dites tanpa token dan tanpa koneksi internet.

## Quick start

Butuh Python 3.10 atau lebih baru.

```bash
git clone https://github.com/seventeen2007/telegram-order-assistant.git
cd telegram-order-assistant
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Coba dulu tanpa token di terminal:

```bash
python -m bot.main demo
```

Untuk menjalankan bot sungguhan:

1. Buat bot lewat [@BotFather](https://t.me/BotFather) dan salin tokennya.
2. Isi `BOT_TOKEN` di `.env`.
3. Isi `ADMIN_IDS` dengan ID Telegram pemilik toko (cek lewat [@userinfobot](https://t.me/userinfobot)).
4. Sesuaikan produk dan FAQ di `data/catalog.example.json`, atau arahkan `CATALOG_PATH` ke file katalog lain.
5. Jalankan:

```bash
python -m bot.main
```

## Perintah

| Perintah | Siapa | Fungsi |
|---|---|---|
| `/start` | Pelanggan | Pesan sambutan |
| `/bantuan` | Pelanggan | Daftar perintah |
| `/katalog` | Pelanggan | Lihat produk dan harga |
| `/pesan [KODE]` | Pelanggan | Mulai pemesanan |
| `/batal` | Pelanggan | Batalkan proses pemesanan yang sedang berjalan |
| `/pesanan` | Pelanggan | Lihat 5 pesanan terakhir |
| `/batalkan <nomor>` | Pelanggan | Batalkan pesanan milik sendiri yang masih `baru` |
| `/faq` | Pelanggan | Pertanyaan umum |
| `/daftar [status]` | Admin | Daftar pesanan |
| `/status <nomor> <status>` | Admin | Ubah status: `baru`, `diproses`, `selesai`, `dibatalkan` |
| `/rekap` | Admin | Ringkasan jumlah pesanan, nilai, dan produk terlaris |
| `/ekspor [csv\|xlsx] [status]` | Admin | Kirim file laporan penjualan |

## Ekspor laporan

Dari Telegram, admin cukup mengirim `/ekspor csv` atau `/ekspor xlsx`. Dari server:

```bash
python -m bot.main export --format csv
python -m bot.main export --format xlsx --status selesai
```

Contoh isi CSV (data demo):

```csv
order_id,tanggal_utc,status,nama_pelanggan,telepon,alamat,kode_produk,produk,harga_satuan,jumlah,subtotal,total_pesanan,catatan,telegram_user_id
1,2026-12-31T06:19:58+00:00,diproses,Budi Santoso,081234567890,"Jl. Contoh No. 1, Gresik",K2,Kebab Cheese,18000,2,36000,36000,,1
2,2026-12-31T06:19:58+00:00,baru,Siti,085712345678,ambil di tempat,K1,Kebab Original,15000,1,15000,15000,,1
```

CSV ditulis dengan UTF-8 BOM supaya langsung terbaca rapi saat dibuka di Excel. Satu baris mewakili satu item pesanan, jadi mudah difilter atau di-pivot per produk.

## Menjalankan tes

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Hasil terakhir: `25 passed`.

## Batasan

- Satu pesanan berisi satu jenis produk (dengan jumlah bebas). Keranjang multi-produk belum didukung.
- Bot memakai long polling, cocok untuk dijalankan di VPS atau komputer toko.
- Pembayaran tidak diproses di dalam bot; konfirmasi pembayaran dilakukan admin.

## Lisensi

[MIT](LICENSE) © 2026 Alfin Nafiis Nasrullah
