# DAPOER MAMO — Secure Containerized Pre-Order Katering

Aplikasi web pre-order katering/nasi kotak **DAPOER MAMO** berbasis **Python + Flask + SQLite** yang dikemas menggunakan **Docker** dengan penerapan dasar-dasar keamanan aplikasi dan container (*Security Hardening* & *Zero Trust*).

## Fitur & Role (RBAC)

- **Admin (`admin`):**
  - Dashboard daftar seluruh menu lengkap dengan foto menu (termasuk menu nonaktif).
  - Tambah, ubah, dan hapus data menu (`/admin/menu/...`), termasuk memilih gambar bawaan atau mengunggah gambar menu baru (PNG/JPG/WEBP maks. 2 MB).
  - Melihat seluruh pesanan pelanggan, mengubah status pesanan (`Menunggu`, `Diproses`, `Selesai`, `Dibatalkan`), serta memverifikasi status pembayaran (`Belum Bayar`, `Menunggu Verifikasi`, `DP Lunas`, `Lunas`, `Ditolak`).
  - Melihat log keamanan aplikasi (`/admin`).
- **Pelanggan (`user`):**
  - Registrasi akun baru (`/register`) dan login (`/login`).
  - Melihat menu yang aktif beserta foto menu di dashboard (`/`).
  - Membuat pre-order nasi kotak (`/pesan/<id>`) dengan validasi porsi (10–1000 kotak) dan tanggal kirim (minimal H-2).
  - Melakukan konfirmasi pembayaran (`/pesanan/<id>/bayar`) via **Transfer Bank BRI (`373601027202532` a.n. Romlah)** atau **QRIS** (tanpa COD) dengan mengunggah **foto bukti pembayaran**, serta pilihan **DP 50%**, **Bayar Penuh 100%**, atau **Pelunasan Sisa** setelah DP diverifikasi.
  - Melihat daftar pesanan, foto bukti pembayaran (`/pesanan/<id>/bukti`, anti-IDOR), & status pembayaran milik sendiri (`/pesanan`), serta membatalkan pesanan miliknya yang masih `Menunggu` dan belum dibayar.

## Struktur Proyek

```text
katering/
├── app.py                  # Aplikasi Flask, RBAC, pembayaran, upload aman, CSRF, logging, SQLite
├── requirements.txt        # Dependency Python (Flask, gunicorn)
├── Dockerfile              # Image minimal python:3.13-slim + non-root user
├── .dockerignore           # Mengecualikan .env, data/, screenshots/, dll.
├── .env.example            # Template environment variable
├── .gitignore              # Mencegah .env dan database lokal masuk Git
├── templates/              # Template HTML Jinja2 (termasuk bayar.html)
├── static/                 # Stylesheet CSS & static/images/ untuk gambar menu bawaan
├── docs/
│   └── DOKUMENTASI_KEAMANAN.md  # Bahan laporan (Assessment, Audit Matrix, Zero Trust, Q&A)
└── screenshots/            # Folder bukti screenshot pengujian (untuk GitHub)
```

## Cara Menjalankan (Docker Desktop)

1. Salin `.env.example` menjadi `.env`, lalu isi `SECRET_KEY`, `ADMIN_PASSWORD`, dan `USER_PASSWORD` (password minimal 8 karakter):
   ```powershell
   Copy-Item .env.example .env
   ```
   Untuk membuat `SECRET_KEY` acak:
   ```powershell
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
2. Build Docker image:
   ```powershell
   docker build -t dapur-kotak .
   ```
3. Jalankan container dengan konfigurasi keamanan:
   ```powershell
   docker run -d --name dapur-kotak -p 127.0.0.1:5050:5000 --env-file .env -v dapur-data:/app/data --read-only --tmpfs /tmp --cap-drop=ALL --security-opt no-new-privileges dapur-kotak
   ```
   > **Catatan Port Windows:** Pada beberapa sistem Windows, port `5000` masuk dalam daftar *TCP Port Exclusion Range* sehingga bind `5000:5000` ditolak sistem. Gunakan port host `5050:5000` (lalu akses `http://localhost:5050`), atau ganti kembali ke `5000:5000` jika port `5000` tersedia di mesin Anda.
4. Buka di browser: `http://localhost:5050`
   - Login admin: username `admin`, password sesuai `ADMIN_PASSWORD` di `.env`.
   - Login pelanggan: username `pelanggan`, password sesuai `USER_PASSWORD` di `.env` (atau daftar akun baru di `/register`).

## Kontrol Keamanan yang Diterapkan

- **Authentication:** Password hash (`werkzeug.security`), pembatasan percobaan login gagal (5x per 5 menit -> HTTP 429), proteksi *session fixation* (`session.clear()`), cookie `HttpOnly` & `SameSite=Lax`.
- **Authorization (RBAC) & Least Privilege:** Dekorator `@butuh_role(...)`, pemisahan fitur `admin` vs `user` (termasuk verifikasi pembayaran khusus admin), pencegahan IDOR pada halaman bayar & pembatalan pesanan (`WHERE id=? AND user_id=?`), dan verifikasi ulang identitas ke database pada setiap request.
- **Input, Payment & Upload Security:** Proteksi CSRF pada semua request `POST`, parameterized SQL queries, total tagihan dihitung dari database (bukan dari form browser), validasi magic bytes gambar (PNG/JPG/WEBP) + nama file acak pada `/app/data/uploads` (menolak SVG/XSS), serta security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy: default-src 'self'`, `Referrer-Policy`, `Cache-Control: no-store`).
- **Secret Management:** Tidak ada kredensial hard-coded; wajib lewat environment variable (`.env` diabaikan oleh `.gitignore` dan `.dockerignore`).
- **Container Security:** Base image `python:3.13-slim`, user non-root (`appuser` UID `10001`), `--read-only` root filesystem, `--cap-drop=ALL`, `--security-opt no-new-privileges`, `--no-control-socket` pada gunicorn, dan `HEALTHCHECK`.

## Perintah Verifikasi & Pengujian

```powershell
docker images dapur-kotak
docker ps
docker exec dapur-kotak id
docker exec dapur-kotak ls -la /app
docker history dapur-kotak
docker logs dapur-kotak
```

## Berhenti / Reset Database

```powershell
docker rm -f dapur-kotak
docker volume rm dapur-data
```
Password akun awal (`admin` dan `pelanggan`) hanya dibuat saat database masih kosong. Jika `.env` diubah, hapus container dan volume `dapur-data` lalu jalankan ulang.

## Keterbatasan

Belum menggunakan HTTPS (TLS) secara langsung dan belum memiliki MFA; database menggunakan SQLite satu file untuk skala praktikum lokal; konfirmasi pembayaran masih verifikasi manual oleh admin (belum integrasi payment gateway eksternal); cookie sesi berbasis signed cookie Flask belum mendukung pencabutan token dari sisi server sebelum masa berlaku berakhir.
