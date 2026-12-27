# Dokumentasi Keamanan & Bahan Laporan — DAPOER MAMO

Dokumen ini disusun sesuai instruksi **Tugas Personal: Secure Containerized Application** (*Build → Containerize → Test → Secure → Document*) sebagai bahan penyusunan Laporan PDF (BAB 1–7) dan dokumentasi pendukung pada repository aplikasi **DAPOER MAMO**.

---

## 1. Security Assessment (Bagian F)

Sebelum dilakukan *security hardening*, berikut identifikasi potensi risiko keamanan pada aplikasi web pre-order katering **DAPOER MAMO** (Flask + SQLite) yang berjalan di dalam container:

| No. | Temuan | Risiko | Dampak pada Aplikasi DAPOER MAMO |
| :--- | :--- | :--- | :--- |
| 1 | Tidak ada mekanisme authentication | User tidak teridentifikasi | Siapa saja dapat mengakses dashboard, melihat daftar pesanan, membuat pesanan, dan mengirim konfirmasi pembayaran tanpa akun yang jelas. |
| 2 | Semua user memiliki hak akses yang sama | Excessive privilege | Pelanggan biasa dapat mengakses halaman pengelola menu, mengubah harga, menghapus menu, atau memverifikasi pembayaran pesanannya sendiri menjadi `Lunas`. |
| 3 | Password/secret ditulis langsung di source code | Credential leakage | `SECRET_KEY` dan password akun bawaan bocor jika source code dibagikan atau diunggah ke GitHub. |
| 4 | Container berjalan sebagai user `root` | Privilege escalation | Jika ada celah pada aplikasi/server web, penyerang memperoleh hak akses `root` di dalam container dan berpotensi memodifikasi file aplikasi. |
| 5 | Data pesanan & pembayaran orang lain dapat diakses langsung | Unauthorized access / IDOR | Pelanggan dapat membuka halaman bayar (`/pesanan/<id>/bayar`), membayar, atau membatalkan pesanan milik pelanggan lain dengan menebak ID pesanan. |
| 6 | Form `POST`, upload gambar menu, & nominal tanpa validasi ketat | CSRF, Stored XSS / Arbitrary File Upload, & Price Tampering | Situs eksternal dapat memicu aksi atas nama user; upload file SVG/HTML berbahaya berisiko XSS; manipulasi harga di form dapat membuat total tagihan lebih murah. |

---

## 2. Security Audit Matrix (Bagian H)

| No. | Asset | Threat | Vulnerability | Risk | Security Control | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Akun Pengguna (`users`) | Credential theft / Brute-force | Password plain-text atau lemah, percobaan login tanpa batas | High | Hashing password (`werkzeug.security`), kebijakan password min. 8 karakter huruf+angka, lockout 5x gagal/5 menit (HTTP 429) | Fixed |
| 2 | Database, Pesanan & Pembayaran | Unauthorized access / IDOR | Tidak ada pembatasan akses per role, kepemilikan data, dan verifikasi pembayaran | High | RBAC (`@butuh_role`) memisahkan `admin` & `user`, filter `WHERE id=? AND user_id=?` pada `/bayar` & `/batal`, verifikasi `Lunas` khusus `admin` | Fixed |
| 3 | Source Code & Konfigurasi | Secret leakage | `SECRET_KEY` dan password ditulis (*hard-code*) di kode atau ikut terbawa image | High | `wajib_env()` membaca dari environment variable (`.env`), `.env` masuk `.gitignore` dan `.dockerignore` | Fixed |
| 4 | Docker Container | Privilege escalation & tampering | Container berjalan sebagai `root` dengan filesystem writable dan seluruh Linux capabilities | Medium | Non-root user (`appuser` UID `10001`), image `python:3.13-slim`, `--read-only`, `--tmpfs /tmp`, `--cap-drop=ALL`, `--security-opt no-new-privileges` | Fixed |
| 5 | Endpoint, Pembayaran & Upload Gambar | CSRF, Price Tampering, Arbitrary File Upload | Form tanpa token CSRF, total tagihan dipercaya dari client, upload file tanpa cek isi | High | Token CSRF per sesi (`secrets.compare_digest`), tagihan dihitung ulang dari DB, validasi *magic bytes* PNG/JPG/WEBP + nama acak di `/app/data/uploads` | Fixed |
| 6 | Sesi & Header Browser | Session hijacking / XSS / Clickjacking | Cookie mudah diakses JS, tidak ada security header HTTP | Medium | `SESSION_COOKIE_HTTPONLY=True`, `SameSite="Lax"`, timeout 30 menit, `session.clear()` saat login, CSP (`default-src 'self'`), `X-Frame-Options: DENY`, `nosniff` | Fixed |

---

## 3. Zero Trust Mini Analysis (Bagian J)

Prinsip utama Zero Trust adalah **"Never trust, always verify"**. Pada aplikasi **DAPOER MAMO**, prinsip ini diterapkan pada setiap lapisan aliran permintaan pengguna:

```text
User (Browser)
  ↓
[1] Authentication (Login + Password Hash + Anti Brute-Force + Cookie HttpOnly)
  ↓
[2] Continuous Verification (muat_user_dan_cek_csrf: verifikasi ulang user & role ke DB + validasi CSRF di setiap request)
  ↓
[3] Authorization / RBAC (@butuh_role: cek apakah role 'admin' atau 'user' diizinkan pada endpoint menu/bayar/admin)
  ↓
[4] Least Privilege (User hanya lihat/bayar/batal pesanan miliknya; container berjalan sbg 'appuser' UID 10001 & read-only rootfs)
  ↓
[5] Application & Database (Parameterized SQL query, harga & total tagihan dihitung dari DB, magic-bytes upload check)
  ↓
[6] Monitoring & Logging (catat() menyimpan event login, akses ditolak, pembayaran, & upload ke log_keamanan + stdout container)
```

Pembahasan 5 komponen minimal:
1. **Authentication:** Setiap user wajib melalui `/login` sebelum mengakses dashboard, fitur pemesanan, pembayaran, maupun media menu. Password diverifikasi terhadap hash di database dan sesi lama dibersihkan (`session.clear()`) untuk mencegah *session fixation*.
2. **Authorization:** Meskipun sudah login, hak akses dibedakan tegas melalui RBAC (`admin` vs `user`) menggunakan dekorator `@butuh_role`. User biasa yang mencoba mengakses `/admin`, `/admin/menu/...`, atau `/admin/pesanan/<id>/bayar` langsung ditolak dengan status `403 ACCESS DENIED`.
3. **Least Privilege:**
   - Pada level aplikasi: `user` hanya melihat menu aktif, hanya melihat/membayar/membatalkan pesanan miliknya (`WHERE id=? AND user_id=?`), dan tidak dapat membatalkan pesanan yang sudah berstatus `Lunas`.
   - Pada level container: aplikasi dijalankan sebagai user non-root `appuser` (UID `10001`) tanpa shell login, root filesystem container berstatus `--read-only` (hanya volume `/app/data` yang dapat ditulis untuk SQLite & upload gambar), dan semua Linux capability dilepas (`--cap-drop=ALL`).
4. **Verification:** Aplikasi tidak pernah mempercayai cookie sesi, input form, maupun ekstensi file. Pada `muat_user_dan_cek_csrf()` (`@app.before_request`), setiap request mengambil ulang data `id`, `username`, dan `role` dari database serta memvalidasi CSRF. Saat pemesanan dan pembayaran, nominal tagihan selalu dihitung di server dari database, dan upload gambar diverifikasi *magic bytes*-nya (PNG/JPG/WEBP).
5. **Monitoring / Logging:** Seluruh kejadian penting (`LOGIN BERHASIL`, `LOGIN GAGAL`, `ACCESS DENIED`, `REGISTRASI`, `TAMBAH/UBAH/HAPUS MENU`, `BUAT PESANAN`, `KONFIRMASI BAYAR`, `VERIFIKASI BAYAR`, `BATAL/BAYAR DITOLAK`) dicatat melalui `catat()` ke tabel `log_keamanan` (dapat dipantau admin di `/admin`) sekaligus ke stdout container (`docker logs dapur-kotak`).

---

## 4. Hasil Pengujian Keamanan & Fungsional (Bagian I)

Pengujian telah dijalankan langsung terhadap container `dapur-kotak` (port host `127.0.0.1:5050` -> port container `5000`):

| Test | Skenario | Hasil yang Diamati | Status |
| :--- | :--- | :--- | :--- |
| **Test 1 — Login** | Login dengan username `pelanggan` & password valid | HTTP 200 ke halaman dashboard (`DAPOER MAMO`), foto menu tampil (`HTTP 200`), cookie sesi aktif + security header (`nosniff`, `DENY`, `CSP`, `no-store`) | Lulus |
| **Test 2 — Password Salah** | Login dengan username `pelanggan` & password salah | Ditolak dengan HTTP `401 Unauthorized`, kejadian `LOGIN GAGAL` tercatat di `log_keamanan` | Lulus |
| **Test 3 — User ke `/admin` & verifikasi bayar** | Akun role `user` (`pelanggan`) mengakses `GET /admin`, `/admin/menu/tambah`, dan `POST /admin/pesanan/<id>/bayar` | Ditolak dengan HTTP `403 Forbidden` (`ACCESS DENIED`), kejadian tercatat di log | Lulus |
| **Test 4 — Secret Management** | Pemeriksaan `app.py` dan `Dockerfile` | Tidak ada `SECRET_KEY`, `ADMIN_PASSWORD`, atau `USER_PASSWORD` hard-coded; dibaca melalui `wajib_env()` dan `.env` dikecualikan di `.gitignore` & `.dockerignore` | Lulus |
| **Test 5 — Container Security** | `docker exec dapur-kotak id` & `docker inspect` | Berjalan sebagai `uid=10001(appuser)`, `ReadonlyRootfs=true`, `CapDrop=[ALL]`, `SecurityOpt=[no-new-privileges]`, status `Health=healthy` | Lulus |
| **Test Tambahan — Pembayaran DP/Penuh, Foto Bukti, IDOR, CSRF & Upload** | Pre-order -> `/pesanan/<id>/bayar` (BRI `373601027202532` a.n. Romlah & gambar QRIS; `DP 50%` & pelunasan) dengan upload foto bukti; coba `COD` (ditolak); user lain akses `/bayar` atau `/pesanan/<id>/bukti` (IDOR); user batal pesanan setelah `DP Lunas`; upload `.svg` palsu vs `.png` valid | Pembayaran DP 50% → `DP Lunas` → Pelunasan → `Lunas` berjalan end-to-end; upload bukti `.svg` ditolak, bukti `.png` valid tersaji hanya untuk pemilik & admin (`/pesanan/<id>/bukti` `HTTP 200`, user lain `HTTP 403`); `COD` ditolak; batal pesanan `DP Lunas`/`Lunas` ditolak `HTTP 403`; tanpa CSRF ditolak `HTTP 400` | Lulus |

---

## 5. Jawaban Pertanyaan Analisis (Bagian O)

1. **Apa perbedaan antara authentication dan authorization pada aplikasi Anda?**
   *Authentication* memastikan identitas pengguna memang benar (proses `/login` memeriksa username dan kecocokan password terhadap `password_hash` di tabel `users`, lalu menyimpan `uid` ke sesi). *Authorization* menentukan aksi atau halaman apa yang boleh diakses oleh pengguna yang sudah terautentikasi tersebut (dilakukan oleh dekorator `@butuh_role("admin")` atau `@butuh_role("user")` serta pengecekan kepemilikan `user_id` pada pesanan dan pembayaran).

2. **(No. 33 di PDF) Mengapa aplikasi Anda membutuhkan RBAC?**
   Aplikasi **DAPOER MAMO** memiliki dua jenis aktor dengan tanggung jawab berbeda: `admin` pengelola katering dan `user` (pelanggan). Tanpa RBAC, pelanggan dapat mengubah harga menu, menghapus menu, memverifikasi pembayaran pesanannya sendiri menjadi `Lunas`, atau melihat log keamanan sistem.

3. **(No. 34 di PDF) Apa risiko jika seluruh user diberikan hak akses administrator?**
   Terjadi *excessive privilege*: setiap pengguna (termasuk yang baru mendaftar lewat `/register`) bisa memanipulasi katalog menu dan harga, menyetujui pembayaran palsu, mengakses data alamat serta pesanan seluruh pelanggan lain (kebocoran privasi), menghapus data, dan melihat log audit sistem.

4. **(No. 35 di PDF) Apa risiko jika password database ditulis langsung dalam source code?**
   Terjadi *credential leakage*: siapa pun yang membaca kode (di GitHub, ZIP tugas, atau dari layer Docker image) langsung mengetahui `SECRET_KEY` dan password akun istimewa. Dengan `SECRET_KEY` yang bocor, penyerang bahkan dapat memalsukan cookie sesi Flask untuk menyamar sebagai `admin`.

5. **(No. 36 di PDF) Apa risiko menjalankan container menggunakan user root?**
   Jika terjadi kerentanan pada aplikasi atau dependensi (RCE), penyerang memiliki hak penuh (`uid=0`) di dalam container untuk mengubah `app.py`, membaca/merusak database, memasang backdoor, atau berpotensi melakukan *container escape* jika ada celah kernel/konfigurasi.

6. **(No. 37 di PDF) Apa saja asset paling penting pada aplikasi Anda?**
   (1) Data akun & kredensial pengguna (`users`), (2) Data transaksi pre-order, pembayaran, dan alamat pengiriman pelanggan (`pesanan`), (3) Katalog menu, gambar, & harga (`menu`), (4) `SECRET_KEY` penandatangan sesi, serta (5) Catatan audit keamanan (`log_keamanan`).

7. **(No. 38 di PDF) Sebutkan minimal tiga threat yang mungkin menyerang aplikasi Anda.**
   (1) *Brute-force / credential stuffing* pada halaman login, (2) *Privilege escalation / IDOR* (user mencoba memverifikasi bayar sendiri, mengakses pembayaran, atau membatalkan pesanan orang lain), (3) *Secret leakage* dari source code/repository/image, dan (4) *Cross-Site Request Forgery (CSRF)* serta *Malicious File Upload* pada form upload menu.

8. **(No. 39 di PDF) Sebutkan minimal tiga vulnerability yang ditemukan (pada kondisi awal sebelum hardening).**
   (1) Tidak adanya mekanisme login & hashing password, (2) Tidak adanya pembatasan role (RBAC) dan validasi kepemilikan `user_id`, (3) Potensi kredensial *hard-coded* di kode atau terbawa ke Docker image, serta (4) Container default berjalan sebagai `root` dengan root filesystem yang dapat ditulis.

9. **(No. 40 di PDF) Bagaimana security control yang Anda terapkan mengurangi risiko tersebut?**
   - Password hash + lockout 5x gagal menahan serangan tebak password.
   - Dekorator `@butuh_role` dan query `WHERE id=? AND user_id=?` menutup celah akses admin ilegal dan IDOR pada pesanan maupun pembayaran.
   - `wajib_env()` + `.gitignore` + `.dockerignore` mencegah secret tersimpan di source code maupun Docker image.
   - Validasi *magic bytes* gambar + penamaan file acak menutup celah upload file berbahaya (XSS/SVG).
   - Non-root `appuser` (UID `10001`), `--read-only`, `--cap-drop=ALL`, dan `no-new-privileges` membatasi dampak jika proses aplikasi berhasil disusupi.

10. **(No. 41 di PDF) Bagaimana prinsip Zero Trust dapat diterapkan pada aplikasi Anda?**
    Dengan memverifikasi setiap request secara eksplisit (`muat_user_dan_cek_csrf` mengecek ulang status user & role ke DB dan memvalidasi token CSRF pada setiap `POST`), menerapkan RBAC + *least privilege* di level data dan container, menghitung tagihan dari DB bukan dari klien, memvalidasi file upload berdasarkan isi biner, serta mencatat seluruh peristiwa keamanan ke `log_keamanan` dan log container untuk audit.

---

## 6. Panduan Mengambil 14 Screenshot Wajib (Bagian L)

Simpan hasil tangkapan layar ke folder `katering/screenshots/` sebelum di-upload ke GitHub dan dimasukkan ke BAB 6 Laporan PDF:

1. **Source code aplikasi:** Buka `katering/app.py` di VS Code.
2. **Dockerfile:** Buka `katering/Dockerfile` di VS Code.
3. **Proses `docker build`:** Jalankan `docker build -t dapur-kotak .` di folder `katering/`.
4. **Hasil `docker images`:** Jalankan `docker images dapur-kotak`.
5. **Hasil `docker ps`:** Jalankan `docker ps`.
6. **Aplikasi berjalan melalui browser:** Buka `http://localhost:5050` setelah login (halaman menu **DAPOER MAMO** lengkap dengan gambar menu).
7. **Halaman login:** Buka `http://localhost:5050/login` (atau gunakan tab Incognito).
8. **Login berhasil:** Screenshot halaman setelah login berhasil sebagai `admin` atau `pelanggan`.
9. **Login gagal:** Masukkan password salah di `/login` hingga muncul pesan `"Username atau password salah."`.
10. **Authorization / RBAC:** Tampilkan perbedaan tampilan/fitur antara `admin` (Tambah/Ubah/Hapus menu, Verifikasi Bayar, Log Keamanan) dan `user` (Pre-Order, Halaman Bayar, Pesanan Saya).
11. **Akses yang ditolak:** Saat login sebagai `pelanggan` (`user`), akses `http://localhost:5050/admin` hingga tampil halaman `403 ACCESS DENIED`.
12. **Konfigurasi security container:** Jalankan:
    ```powershell
    docker exec dapur-kotak id
    docker exec dapur-kotak ls -la /app
    docker inspect dapur-kotak --format "User={{.Config.User}} ReadOnly={{.HostConfig.ReadonlyRootfs}} CapDrop={{.HostConfig.CapDrop}} SecOpt={{.HostConfig.SecurityOpt}}"
    ```
13. **Security assessment matrix:** Screenshot tabel Security Audit Matrix dari dokumen/laporan Anda.
14. **Hasil security testing:** Screenshot halaman `/admin` (Log Keamanan yang merekam `LOGIN BERHASIL`, `LOGIN GAGAL`, `ACCESS DENIED /admin`, `KONFIRMASI BAYAR`, `VERIFIKASI BAYAR`) dan/atau output pengujian endpoint.
