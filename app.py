"""Aplikasi Pre-Order Katering / Nasi Kotak DAPOER MAMO (Flask + SQLite)."""
import logging
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from functools import wraps

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

WIB = timezone(timedelta(hours=7))
STATUS = ["Menunggu", "Diproses", "Selesai", "Dibatalkan"]
STATUS_BAYAR = ["Belum Bayar", "Menunggu Verifikasi", "DP Lunas", "Lunas", "Ditolak"]
METODE_BAYAR = {
    "Transfer Bank": "BRI 373601027202532 a.n. Romlah",
    "QRIS": "QRIS WAROENG MAMO (Scan kode QR di bawah)",
}
JENIS_BAYAR = ("dp", "penuh")
GAMBAR_BAWAAN = {
    "ayam-bakar.jpg": "Nasi Kotak Ayam Bakar",
    "rendang.jpg": "Nasi Kotak Rendang",
    "ayam-geprek.jpg": "Nasi Kotak Ayam Geprek",
    "ayam-goreng.jpg": "Paket Nasi Ayam Goreng",
    "tutug-oncom.jpg": "Nasi Tutug Oncom",
    "paket-spesial.jpg": "Paket Nasi Kuning / Spesial",
}
GAMBAR_DEFAULT_MENU = {
    "Nasi Kotak Ayam Bakar": "ayam-bakar.jpg",
    "Nasi Kotak Rendang": "rendang.jpg",
    "Nasi Kotak Ayam Geprek": "ayam-geprek.jpg",
    "Paket Nasi Ayam Goreng": "ayam-goreng.jpg",
    "Paket Nasi Kuning": "paket-spesial.jpg",
    "Nasi Tutug Oncom": "tutug-oncom.jpg",
}
NAMA_UPLOAD_RE = re.compile(r"^[a-f0-9]{24}\.(png|jpg|webp)$")
MIN_PORSI, MAX_PORSI, MIN_HARI = 10, 1000, 2
MAKS_GAGAL, MENIT_KUNCI = 5, 5


def wajib_env(nama):
    """Secret hanya dibaca dari environment variable, tidak ditulis di kode."""
    nilai = os.environ.get(nama)
    if not nilai:
        raise RuntimeError(f"Environment variable {nama} belum diisi")
    return nilai


app = Flask(__name__)
app.config.update(
    SECRET_KEY=wajib_env("SECRET_KEY"),
    DATABASE=os.environ.get("DATABASE", "data/katering.db"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)
UPLOAD_DIR = os.path.join(os.path.dirname(app.config["DATABASE"]) or ".", "uploads")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# ---------- Database ----------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def tutup_db(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def tambah_kolom_jika_belum_ada(conn, tabel, kolom, definisi):
    kolom_ada = {row[1] for row in conn.execute(f"PRAGMA table_info({tabel})").fetchall()}
    if kolom not in kolom_ada:
        conn.execute(f"ALTER TABLE {tabel} ADD COLUMN {kolom} {definisi}")


def init_db():
    os.makedirs(os.path.dirname(app.config["DATABASE"]) or ".", exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','user')));
    CREATE TABLE IF NOT EXISTS menu(
        id INTEGER PRIMARY KEY, nama TEXT NOT NULL, deskripsi TEXT NOT NULL,
        harga INTEGER NOT NULL CHECK(harga > 0), aktif INTEGER NOT NULL DEFAULT 1,
        gambar TEXT NOT NULL DEFAULT 'paket-spesial.jpg');
    CREATE TABLE IF NOT EXISTS pesanan(
        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
        menu_nama TEXT NOT NULL, harga INTEGER NOT NULL, jumlah INTEGER NOT NULL,
        tanggal_kirim TEXT NOT NULL, alamat TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'Menunggu',
        metode_bayar TEXT NOT NULL DEFAULT '',
        ref_bayar TEXT NOT NULL DEFAULT '',
        bukti_bayar TEXT NOT NULL DEFAULT '',
        jenis_bayar TEXT NOT NULL DEFAULT '',
        terbayar INTEGER NOT NULL DEFAULT 0,
        bayar_terakhir INTEGER NOT NULL DEFAULT 0,
        status_bayar TEXT NOT NULL DEFAULT 'Belum Bayar',
        waktu_bayar TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS log_keamanan(
        id INTEGER PRIMARY KEY, waktu TEXT NOT NULL, username TEXT,
        ip TEXT, kejadian TEXT NOT NULL);
    """)
    # Migrasi aman bila volume SQLite lama sudah ada sebelum fitur gambar/pembayaran
    tambah_kolom_jika_belum_ada(conn, "menu", "gambar", "TEXT NOT NULL DEFAULT 'paket-spesial.jpg'")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "metode_bayar", "TEXT NOT NULL DEFAULT ''")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "ref_bayar", "TEXT NOT NULL DEFAULT ''")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "bukti_bayar", "TEXT NOT NULL DEFAULT ''")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "jenis_bayar", "TEXT NOT NULL DEFAULT ''")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "terbayar", "INTEGER NOT NULL DEFAULT 0")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "bayar_terakhir", "INTEGER NOT NULL DEFAULT 0")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "status_bayar", "TEXT NOT NULL DEFAULT 'Belum Bayar'")
    tambah_kolom_jika_belum_ada(conn, "pesanan", "waktu_bayar", "TEXT NOT NULL DEFAULT ''")
    conn.execute("UPDATE pesanan SET terbayar=harga*jumlah WHERE status_bayar='Lunas' AND terbayar=0")

    for username, env, role in [("admin", "ADMIN_PASSWORD", "admin"),
                                ("pelanggan", "USER_PASSWORD", "user")]:
        if len(wajib_env(env)) < 8:
            raise RuntimeError(f"{env} minimal 8 karakter")
        conn.execute("INSERT OR IGNORE INTO users(username,password_hash,role) VALUES(?,?,?)",
                     (username, generate_password_hash(wajib_env(env)), role))
    if not conn.execute("SELECT 1 FROM menu").fetchone():
        conn.executemany("INSERT INTO menu(nama,deskripsi,harga,gambar) VALUES(?,?,?,?)", [
            ("Nasi Kotak Ayam Bakar", "Nasi, ayam bakar, tahu tempe, lalapan, sambal", 25000, "ayam-bakar.jpg"),
            ("Nasi Kotak Rendang", "Nasi, rendang sapi, sayur daun singkong, sambal ijo", 32000, "rendang.jpg"),
            ("Nasi Kotak Ayam Geprek", "Nasi, ayam geprek, lalapan, kerupuk", 20000, "ayam-geprek.jpg"),
        ])
    else:
        for nama_menu, file_gbr in GAMBAR_DEFAULT_MENU.items():
            conn.execute(
                "UPDATE menu SET gambar=? WHERE nama=? AND (gambar='' OR gambar='paket-spesial.jpg')",
                (file_gbr, nama_menu),
            )
    conn.commit()
    conn.close()


def catat(kejadian, username=None):
    """Monitoring: simpan kejadian keamanan ke database dan log container."""
    username = username or session.get("username", "-")
    waktu = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S")
    db().execute("INSERT INTO log_keamanan(waktu,username,ip,kejadian) VALUES(?,?,?,?)",
                 (waktu, username, request.remote_addr, kejadian))
    db().commit()
    app.logger.info("user=%r ip=%s event=%s", username, request.remote_addr, kejadian)


# ---------- Keamanan ----------
@app.before_request
def muat_user_dan_cek_csrf():
    # Zero Trust: identitas dan role diverifikasi ulang dari database di setiap request
    g.user = None
    if "uid" in session:
        g.user = db().execute("SELECT id,username,role FROM users WHERE id=?",
                              (session["uid"],)).fetchone()
    if request.method == "POST":
        token = session.get("csrf", "")
        if not token or not secrets.compare_digest(
                token.encode(), request.form.get("csrf", "").encode()):
            abort(400)


def url_gambar(nilai):
    if nilai and nilai.startswith("upload/") and NAMA_UPLOAD_RE.match(nilai[7:]):
        return url_for("media_menu", nama=nilai[7:])
    if nilai in GAMBAR_BAWAAN:
        return url_for("static", filename=f"images/{nilai}")
    return url_for("static", filename="images/paket-spesial.jpg")


@app.context_processor
def data_template():
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(32)
        return session["csrf"]
    return {"csrf_token": csrf_token, "user": g.get("user"), "url_gambar": url_gambar}


@app.after_request
def header_keamanan(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = "default-src 'self'"
    resp.headers["Referrer-Policy"] = "same-origin"
    if g.get("user"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def butuh_role(*roles):
    """Authentication (sudah login?) lalu Authorization (role boleh?)."""
    def dekorator(fungsi):
        @wraps(fungsi)
        def bungkus(*args, **kwargs):
            if not g.user:
                flash("Silakan login terlebih dahulu.")
                return redirect(url_for("login"))
            if g.user["role"] not in roles:
                catat(f"ACCESS DENIED {request.path}")
                abort(403)
            return fungsi(*args, **kwargs)
        return bungkus
    return dekorator


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def halaman_error(e):
    pesan = {400: "Permintaan tidak valid. Muat ulang halaman lalu coba lagi.",
             403: "ACCESS DENIED: Anda tidak memiliki hak akses ke halaman ini.",
             404: "Halaman tidak ditemukan.",
             413: "Ukuran file terlalu besar (maksimal 2 MB)."}
    return render_template("error.html", kode=e.code, pesan=pesan[e.code]), e.code


# ---------- Authentication ----------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()[:30]
        password = request.form.get("password", "")
        batas = (datetime.now(WIB) - timedelta(minutes=MENIT_KUNCI)).strftime("%Y-%m-%d %H:%M:%S")
        gagal = db().execute(
            "SELECT COUNT(*) FROM log_keamanan WHERE username=? AND ip=? "
            "AND kejadian='LOGIN GAGAL' AND waktu>?",
            (username, request.remote_addr, batas)).fetchone()[0]
        if gagal >= MAKS_GAGAL:
            flash(f"Terlalu banyak percobaan. Coba lagi {MENIT_KUNCI} menit lagi.")
            return render_template("login.html"), 429
        akun = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if akun and check_password_hash(akun["password_hash"], password):
            session.clear()  # cegah session fixation
            session.permanent = True
            session["uid"], session["username"] = akun["id"], akun["username"]
            catat("LOGIN BERHASIL")
            return redirect(url_for("dashboard"))
        catat("LOGIN GAGAL", username)
        flash("Username atau password salah.")
        return render_template("login.html"), 401
    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if not (3 <= len(username) <= 30 and username.isalnum()):
            flash("Username 3-30 karakter, hanya huruf dan angka.")
        elif len(password) < 8 or password.isalpha() or password.isdigit():
            flash("Password minimal 8 karakter, kombinasi huruf dan angka.")
        else:
            try:
                # role selalu 'user', tidak pernah diambil dari form
                db().execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'user')",
                             (username, generate_password_hash(password)))
                db().commit()
                catat("REGISTRASI", username)
                flash("Registrasi berhasil, silakan login.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Username sudah dipakai.")
    return render_template("register.html")


@app.post("/logout")
def logout():
    if g.user:
        catat("LOGOUT")
    session.clear()
    return redirect(url_for("login"))


# ---------- Dashboard & Menu ----------
@app.route("/")
@butuh_role("admin", "user")
def dashboard():
    sql = "SELECT * FROM menu" + ("" if g.user["role"] == "admin" else " WHERE aktif=1")
    return render_template("dashboard.html", menu=db().execute(sql).fetchall())


@app.route("/media/<nama>")
@butuh_role("admin", "user")
def media_menu(nama):
    if not NAMA_UPLOAD_RE.match(nama):
        abort(404)
    if not db().execute("SELECT 1 FROM menu WHERE gambar=?", (f"upload/{nama}",)).fetchone():
        abort(404)
    return send_from_directory(UPLOAD_DIR, nama)


def simpan_gambar_upload(berkas):
    if not berkas or not berkas.filename:
        return None
    isi = berkas.read(2 * 1024 * 1024 + 1)
    if not isi or len(isi) > 2 * 1024 * 1024:
        flash("Ukuran gambar maksimal 2 MB.")
        return "INVALID"
    if isi.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif isi.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif len(isi) >= 12 and isi[:4] == b"RIFF" and isi[8:12] == b"WEBP":
        ext = "webp"
    else:
        flash("Format gambar harus PNG, JPG, atau WEBP yang valid.")
        return "INVALID"
    nama_file = f"{secrets.token_hex(12)}.{ext}"
    with open(os.path.join(UPLOAD_DIR, nama_file), "wb") as f:
        f.write(isi)
    return f"upload/{nama_file}"


def baca_form_menu(gambar_lama="paket-spesial.jpg"):
    nama = request.form.get("nama", "").strip()
    deskripsi = request.form.get("deskripsi", "").strip()
    try:
        harga = int(request.form.get("harga", ""))
    except ValueError:
        harga = 0
    if not (0 < len(nama) <= 80 and 0 < len(deskripsi) <= 200 and 0 < harga <= 1_000_000):
        flash("Isi nama, deskripsi, dan harga (1 - 1.000.000) dengan benar.")
        return None

    hasil_upload = simpan_gambar_upload(request.files.get("gambar_upload"))
    if hasil_upload == "INVALID":
        return None
    if hasil_upload:
        gambar = hasil_upload
    else:
        pilihan = request.form.get("gambar_bawaan", "paket-spesial.jpg")
        if pilihan == "keep" and gambar_lama.startswith("upload/"):
            gambar = gambar_lama
        elif pilihan in GAMBAR_BAWAAN:
            gambar = pilihan
        else:
            gambar = "paket-spesial.jpg"
    return nama, deskripsi, harga, 1 if request.form.get("aktif") else 0, gambar


@app.route("/admin/menu/tambah", methods=["GET", "POST"])
@butuh_role("admin")
def tambah_menu():
    if request.method == "POST" and (data := baca_form_menu()):
        db().execute("INSERT INTO menu(nama,deskripsi,harga,aktif,gambar) VALUES(?,?,?,?,?)", data)
        db().commit()
        catat(f"TAMBAH MENU {data[0]}")
        return redirect(url_for("dashboard"))
    return render_template("menu_form.html", item=None, gambar_bawaan=GAMBAR_BAWAAN)


@app.route("/admin/menu/<int:id>/ubah", methods=["GET", "POST"])
@butuh_role("admin")
def ubah_menu(id):
    item = db().execute("SELECT * FROM menu WHERE id=?", (id,)).fetchone() or abort(404)
    if request.method == "POST" and (data := baca_form_menu(item["gambar"])):
        db().execute(
            "UPDATE menu SET nama=?,deskripsi=?,harga=?,aktif=?,gambar=? WHERE id=?",
            (*data, id),
        )
        db().commit()
        catat(f"UBAH MENU id={id}")
        return redirect(url_for("dashboard"))
    return render_template("menu_form.html", item=item, gambar_bawaan=GAMBAR_BAWAAN)


@app.post("/admin/menu/<int:id>/hapus")
@butuh_role("admin")
def hapus_menu(id):
    db().execute("DELETE FROM menu WHERE id=?", (id,))
    db().commit()
    catat(f"HAPUS MENU id={id}")
    return redirect(url_for("dashboard"))


# ---------- Pesanan & Pembayaran ----------
@app.route("/pesan/<int:id>", methods=["GET", "POST"])
@butuh_role("user")
def pesan(id):
    item = db().execute("SELECT * FROM menu WHERE id=? AND aktif=1", (id,)).fetchone() or abort(404)
    minimal = datetime.now(WIB).date() + timedelta(days=MIN_HARI)
    if request.method == "POST":
        alamat = request.form.get("alamat", "").strip()
        try:
            jumlah = int(request.form.get("jumlah", ""))
            tanggal = date.fromisoformat(request.form.get("tanggal", ""))
        except ValueError:
            jumlah, tanggal = 0, None
        if (MIN_PORSI <= jumlah <= MAX_PORSI and tanggal and tanggal >= minimal
                and 10 <= len(alamat) <= 200):
            # harga diambil dari database, bukan dari browser
            cur = db().execute(
                "INSERT INTO pesanan(user_id,menu_nama,harga,jumlah,tanggal_kirim,alamat) "
                "VALUES(?,?,?,?,?,?)",
                (g.user["id"], item["nama"], item["harga"], jumlah, tanggal.isoformat(), alamat),
            )
            db().commit()
            catat(f"BUAT PESANAN menu={id} jumlah={jumlah}")
            flash("Pre-order berhasil dibuat. Silakan lanjutkan konfirmasi pembayaran.")
            return redirect(url_for("bayar_pesanan", id=cur.lastrowid))
        flash(f"Periksa lagi: {MIN_PORSI}-{MAX_PORSI} kotak, kirim paling cepat {minimal}, "
              "alamat 10-200 karakter.")
    return render_template("pesan.html", item=item, minimal=minimal.isoformat(),
                           min_porsi=MIN_PORSI, max_porsi=MAX_PORSI)


@app.route("/pesanan/<int:id>/bayar", methods=["GET", "POST"])
@butuh_role("user")
def bayar_pesanan(id):
    # cek kepemilikan di query: user tidak bisa membayar/mengakses pesanan orang lain (IDOR)
    row = db().execute("SELECT * FROM pesanan WHERE id=? AND user_id=?",
                       (id, g.user["id"])).fetchone()
    if not row:
        catat(f"BAYAR DITOLAK pesanan={id}")
        abort(403)
    if row["status"] == "Dibatalkan" or row["status_bayar"] not in ("Belum Bayar", "DP Lunas", "Ditolak"):
        flash("Pesanan ini tidak memerlukan pembayaran saat ini.")
        return redirect(url_for("daftar_pesanan"))

    total = row["harga"] * row["jumlah"]
    terbayar = row["terbayar"]
    sisa = max(0, total - terbayar)
    nominal_dp = total // 2

    if request.method == "POST":
        metode = request.form.get("metode", "")
        catatan = request.form.get("referensi", "").strip()[:60]
        if terbayar > 0:
            jenis_label = "Pelunasan"
            nominal = sisa
            jenis_valid = True
        else:
            jenis_kode = request.form.get("jenis_bayar", "dp")
            jenis_valid = jenis_kode in JENIS_BAYAR
            if jenis_kode == "dp":
                jenis_label, nominal = "DP 50%", nominal_dp
            else:
                jenis_label, nominal = "Bayar Penuh", total

        bukti_path = simpan_gambar_upload(request.files.get("bukti_bayar"))
        if bukti_path is None:
            flash("Silakan upload foto bukti pembayaran (PNG/JPG/WEBP).")
        elif bukti_path != "INVALID" and metode in METODE_BAYAR and jenis_valid and nominal > 0:
            waktu = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S")
            db().execute(
                "UPDATE pesanan SET metode_bayar=?, ref_bayar=?, bukti_bayar=?, jenis_bayar=?, "
                "bayar_terakhir=?, status_bayar='Menunggu Verifikasi', waktu_bayar=? "
                "WHERE id=? AND user_id=? AND status!='Dibatalkan' "
                "AND status_bayar IN ('Belum Bayar','DP Lunas','Ditolak')",
                (metode, catatan, bukti_path, jenis_label, nominal, waktu, id, g.user["id"]),
            )
            db().commit()
            catat(f"KONFIRMASI BAYAR pesanan={id} metode={metode} jenis={jenis_label} nominal={nominal}")
            flash(f"Bukti {jenis_label} sebesar Rp{nominal:,}".replace(",", ".") + " terkirim. Menunggu verifikasi admin.")
            return redirect(url_for("daftar_pesanan"))
        elif bukti_path != "INVALID":
            flash("Pilih metode (Transfer Bank BRI / QRIS) dan jenis pembayaran yang valid.")
    return render_template("bayar.html", p=row, metode_bayar=METODE_BAYAR,
                           total=total, terbayar=terbayar, sisa=sisa, nominal_dp=nominal_dp)


@app.route("/pesanan/<int:id>/bukti")
@butuh_role("admin", "user")
def bukti_bayar_file(id):
    # Least privilege & anti-IDOR: hanya pemilik pesanan atau admin yang bisa melihat foto bukti
    row = db().execute("SELECT user_id, bukti_bayar FROM pesanan WHERE id=?", (id,)).fetchone()
    if not row or not row["bukti_bayar"]:
        abort(404)
    if g.user["role"] != "admin" and row["user_id"] != g.user["id"]:
        catat(f"BUKTI DITOLAK pesanan={id}")
        abort(403)
    if not row["bukti_bayar"].startswith("upload/") or not NAMA_UPLOAD_RE.match(row["bukti_bayar"][7:]):
        abort(404)
    return send_from_directory(UPLOAD_DIR, row["bukti_bayar"][7:])


@app.route("/pesanan")
@butuh_role("admin", "user")
def daftar_pesanan():
    sql = "SELECT p.*, u.username FROM pesanan p JOIN users u ON u.id=p.user_id"
    args = ()
    if g.user["role"] != "admin":  # least privilege: user hanya melihat miliknya
        sql, args = sql + " WHERE p.user_id=?", (g.user["id"],)
    rows = db().execute(sql + " ORDER BY p.id DESC", args).fetchall()
    return render_template("pesanan.html", pesanan=rows, status=STATUS, status_bayar=STATUS_BAYAR)


@app.post("/pesanan/<int:id>/batal")
@butuh_role("user")
def batal_pesanan(id):
    # cek kepemilikan di query: user tidak bisa membatalkan pesanan orang lain (IDOR)
    hasil = db().execute(
        "UPDATE pesanan SET status='Dibatalkan' "
        "WHERE id=? AND user_id=? AND status='Menunggu' AND status_bayar IN ('Belum Bayar','Ditolak')",
        (id, g.user["id"]),
    )
    db().commit()
    if not hasil.rowcount:
        catat(f"BATAL DITOLAK pesanan={id}")
        abort(403)
    catat(f"BATAL PESANAN id={id}")
    return redirect(url_for("daftar_pesanan"))


@app.post("/admin/pesanan/<int:id>/status")
@butuh_role("admin")
def ubah_status(id):
    status = request.form.get("status")
    if status not in STATUS:
        abort(400)
    db().execute("UPDATE pesanan SET status=? WHERE id=?", (status, id))
    db().commit()
    catat(f"UBAH STATUS pesanan={id} -> {status}")
    return redirect(url_for("daftar_pesanan"))


@app.post("/admin/pesanan/<int:id>/bayar")
@butuh_role("admin")
def verifikasi_bayar(id):
    status_bayar = request.form.get("status_bayar")
    if status_bayar not in STATUS_BAYAR:
        abort(400)
    row = db().execute("SELECT harga, jumlah, terbayar, bayar_terakhir FROM pesanan WHERE id=?",
                       (id,)).fetchone() or abort(404)
    total = row["harga"] * row["jumlah"]
    terbayar = row["terbayar"]
    bayar_terakhir = row["bayar_terakhir"]

    if status_bayar == "Lunas":
        terbayar, bayar_terakhir = total, 0
    elif status_bayar == "DP Lunas":
        terbayar = min(total, terbayar + bayar_terakhir) if bayar_terakhir > 0 else max(terbayar, total // 2)
        bayar_terakhir = 0
    elif status_bayar == "Belum Bayar":
        terbayar, bayar_terakhir = 0, 0
    elif status_bayar == "Ditolak":
        bayar_terakhir = 0

    db().execute(
        "UPDATE pesanan SET status_bayar=?, terbayar=?, bayar_terakhir=? WHERE id=?",
        (status_bayar, terbayar, bayar_terakhir, id),
    )
    db().commit()
    catat(f"VERIFIKASI BAYAR pesanan={id} -> {status_bayar} (terbayar={terbayar})")
    return redirect(url_for("daftar_pesanan"))


@app.route("/admin")
@butuh_role("admin")
def admin():
    logs = db().execute("SELECT * FROM log_keamanan ORDER BY id DESC LIMIT 100").fetchall()
    return render_template("admin.html", logs=logs)


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
