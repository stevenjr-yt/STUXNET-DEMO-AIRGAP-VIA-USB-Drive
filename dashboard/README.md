# STUXNET Dashboard — Source Code Web Console

Source code server dashboard web **DCSC Cyber Ops Console** untuk domain
`https://stuxnet.cysecdarmajaya.my.id` (multi-session remote dashboard, remote desktop,
NAS dadakan, Monitor Wall, sirine/alert lockdown, dan relay perintah ke laptop target).

## Isi Folder

- `app.py` — HTTP server utama (port `8093` di belakang nginx reverse proxy).
  - Halaman: `/`, `/login`, `/multi`, `/desktop`, `/nas`, `/account` (ganti password
    sendiri + tambah user + daftar user)
  - API klien: `/api/sync`, `/api/frame`, `/api/frame/stream`, `/api/remote/result`
  - API web: `/api/sessions`, `/api/session`, `/api/status`, `/api/remote/command`,
    `/api/action`, `/api/telemetry`, `/api/health`, `/api/session?hb=1`
  - Multi-session per `sid` unik perangkat (`<hostname>-<token12>`), fallback klien lama
    `auto-<sha1(ip)[:10]>`.
  - Closed Connection: command `close_connection` + `/api/sync {closed:true}` langsung
    menghapus sesi dari Monitor Wall.
- `auth_guard.py` — Login web (DB `stuxnet_auth`, password hash scrypt), session cookie
  HMAC-SHA256, idle auto-logout 60 detik, heartbeat activity, proteksi anti-rightclick/F12,
  manajemen akun (ganti password sendiri & tambah user) lewat halaman `/account`
  yang wajib login (bukan endpoint `/api/*` terbuka).
- `web/` — Frontend HTML/CSS/JS:
  - `index.html` (Dashboard SCADA), `desktop.html` (Remote Desktop stream),
    `nas.html` (NAS Dadakan), `multi.html` (Monitor Wall + tombol Closed Connection),
    `assets/session_common.js` (Logout + tab Akun + idle auto-logout + header).
- `vendor/pymysql` — library PyMySQL yang dibundel (tanpa install pip).
- `.env.example` — contoh konfigurasi environment (salin jadi `.env` lalu isi).
- `schema.sql` — contoh skema tabel user login.

## Konfigurasi `.env`

Salin `.env.example` menjadi `.env` lalu isi kredensial asli (jangan commit `.env` ke git):

```env
DB_HOST=127.0.0.1
DB_PORT=3307
DB_USER=stuxnet_user
DB_PASS=isi_password_db
DB_NAME=stuxnet_auth
SESSION_SECRET=isi_random_secret_panjang
STUXNET_IDLE_TTL=60
```

## Menjalankan

```bash
cd dashboard
cp .env.example .env   # edit isinya
python3 app.py         # default listen 0.0.0.0:8093
```

Di server produksi berjalan di container `stuxnet-dashboard` (mount `/opt/stuxnet-dashboard`
ke `/app`, command `python3 app.py`), dengan nginx reverse proxy + HTTPS untuk domain stuxnet.
Endpoint `/api/*` sengaja bebas auth agar klien laptop bisa sync; halaman web dilindungi login.

## Catatan Keamanan

- File `.env` asli **tidak** disertakan di repo (rahasia DB & `SESSION_SECRET`).
- Password user disimpan sebagai hash `scrypt` di tabel `users` database `stuxnet_auth`.
- Ganti password & tambah user dilakukan lewat form web `/account` yang diproteksi
  session login; tidak ada endpoint `/api/*` baru yang membuka operasi akun tanpa auth.
- Aplikasi ini dibuat untuk simulasi edukasi di lingkungan terkendali.

## Endpoint baru (additive)

- `POST /api/keylog` — relay log aktivitas/ketikan dari laptop (tanpa auth, seperti `/api/sync`).
- `GET /api/keylog?sid=...` — baca log; **membutuhkan cookie login web**.
- `POST /api/keylog/delete` — hapus log per sesi / semua; **admin only**.
- `GET /api/ldu` — Last Deployed Update: versi aktif + perintah rollback.
- `POST /api/ldu` — admin only, `{"action":"deploy","version":"..."}` atau `{"action":"rollback"}`.

Log disimpan di `dashboard/keylog_store.jsonl`, state LDU di `dashboard/ldu_state.json`.
Keduanya sengaja di luar repo git dan tidak memuat rahasia.

Rollback nyata:
- `GET /api/ldu/rollback?target=before_keylogger` → manifest + checksum + perintah restore (admin).
- `GET /api/ldu/package?target=before_keylogger` → unduh ZIP dashboard dari commit `0a92e14` (admin).
- `POST /api/ldu {"action":"rollback","target":"before_keylogger"}` → catat state + sertakan manifest.
