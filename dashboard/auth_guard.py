import hashlib
import hmac
import html
import os
import re
import sys
import threading
import time
import urllib.parse
from http.cookies import SimpleCookie

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(BASE_DIR, "vendor")
if VENDOR_DIR not in sys.path:
    sys.path.insert(0, VENDOR_DIR)

import pymysql


def load_env():
    env_path = os.path.join(BASE_DIR, ".env")
    cfg = {}
    if os.path.isfile(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


ENV = load_env()
COOKIE_NAME = "stuxnet_session"
SESSION_TTL = 43200  # batas absolut cookie (12 jam)
IDLE_TTL = int(os.environ.get("STUXNET_IDLE_TTL", "60"))  # auto-logout jika idle 1 menit
_ACTIVITY = {}
_ACTIVITY_LOCK = threading.Lock()
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def _secret():
    return (ENV.get("SESSION_SECRET") or "stuxnet-fallback-secret").encode("utf-8")


def _db_connect():
    return pymysql.connect(
        host=ENV.get("DB_HOST", "10.250.93.1"),
        port=int(ENV.get("DB_PORT", "3307")),
        user=ENV.get("DB_USER", "stuxnet_user"),
        password=ENV.get("DB_PASS", ""),
        database=ENV.get("DB_NAME", "stuxnet_auth"),
        connect_timeout=6,
        read_timeout=6,
        write_timeout=6,
        charset="utf8mb4",
    )


def _db_call(fn, attempts=3):
    last_err = None
    for attempt in range(attempts):
        conn = None
        try:
            conn = _db_connect()
            return fn(conn), None
        except Exception as e:
            last_err = e
            time.sleep(0.25 * (attempt + 1))
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    if last_err is not None:
        print(f"[AUTH_DB_ERR] {last_err}", flush=True)
    return None, last_err


def verify_scrypt(password: str, stored_hash: str) -> bool:
    try:
        parts = stored_hash.split(":")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt:16384:8:1:%s:%s" % (salt.hex(), dk.hex())


def validate_username(username: str):
    clean = (username or "").strip()
    if not USERNAME_RE.match(clean):
        return None, "Username harus 3-32 karakter: huruf, angka, titik, underscore, atau strip."
    return clean, None


def validate_password(password: str):
    password = password or ""
    if len(password) < MIN_PASSWORD_LENGTH:
        return "Password minimal %d karakter." % MIN_PASSWORD_LENGTH
    if len(password) > MAX_PASSWORD_LENGTH:
        return "Password maksimal %d karakter." % MAX_PASSWORD_LENGTH
    return None


def verify_credentials(username: str, password: str) -> bool:
    if not username or not password:
        return False

    def _fn(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT id, password_hash FROM users WHERE username = %s LIMIT 1", (username,))
            row = cur.fetchone()
            if not row:
                return False
            uid, pw_hash = row
            if not verify_scrypt(password, pw_hash):
                return False
            cur.execute("UPDATE users SET last_login = NOW() WHERE id = %s", (uid,))
            conn.commit()
            return True

    result, _ = _db_call(_fn)
    return bool(result)


def get_user(username: str):
    clean = (username or "").strip()
    if not clean:
        return None

    def _fn(conn):
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, role, created_at, last_login FROM users WHERE username = %s LIMIT 1",
                (clean,),
            )
            row = cur.fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "username": row[1],
            "role": row[2],
            "created_at": row[3],
            "last_login": row[4],
        }

    result, _ = _db_call(_fn)
    return result


def list_users():
    def _fn(conn):
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, role, created_at, last_login FROM users ORDER BY id ASC"
            )
            rows = cur.fetchall()
        return [
            {
                "id": r[0],
                "username": r[1],
                "role": r[2],
                "created_at": r[3],
                "last_login": r[4],
            }
            for r in rows
        ]

    result, _ = _db_call(_fn)
    return result or []


def create_user(username: str, password: str):
    clean, err = validate_username(username)
    if err:
        return False, err
    err = validate_password(password)
    if err:
        return False, err

    def _fn(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE username = %s LIMIT 1", (clean,))
            if cur.fetchone():
                return False, "Username sudah dipakai."
            try:
                cur.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
                    (clean, hash_password(password), "admin"),
                )
                conn.commit()
            except pymysql.err.IntegrityError:
                conn.rollback()
                return False, "Username sudah dipakai."
        return True, None

    result, db_err = _db_call(_fn)
    if db_err is not None:
        return False, "Gagal mengakses database. Coba lagi."
    return result or (False, "Gagal menambah user.")


def change_password(username: str, current_password: str, new_password: str):
    if not current_password:
        return False, "Password saat ini wajib diisi."
    err = validate_password(new_password)
    if err:
        return False, err

    def _fn(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT id, password_hash FROM users WHERE username = %s LIMIT 1", (username,))
            row = cur.fetchone()
            if not row:
                return False, "User tidak ditemukan."
            uid, pw_hash = row
            if not verify_scrypt(current_password, pw_hash):
                return False, "Password saat ini salah."
            cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(new_password), uid))
            conn.commit()
        return True, None

    result, db_err = _db_call(_fn)
    if db_err is not None:
        return False, "Gagal mengakses database. Coba lagi."
    return result or (False, "Gagal mengganti password.")


def create_session_token(username: str) -> str:
    exp = int(time.time()) + SESSION_TTL
    payload = f"{username}|{exp}"
    sig = hmac.new(_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    token = f"{payload}|{sig}"
    with _ACTIVITY_LOCK:
        _ACTIVITY[token] = time.time()
    return token


def verify_session_cookie(cookie_header: str, touch: bool = True):
    if not cookie_header:
        return None
    try:
        c = SimpleCookie()
        c.load(cookie_header)
        if COOKIE_NAME not in c:
            return None
        val = c[COOKIE_NAME].value
        parts = val.split("|")
        if len(parts) != 3:
            return None
        username, exp_s, sig = parts
        now = time.time()
        if int(exp_s) < int(now):
            return None
        expected = hmac.new(_secret(), f"{username}|{exp_s}".encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        with _ACTIVITY_LOCK:
            last = _ACTIVITY.get(val)
            if last is not None and (now - last) > IDLE_TTL:
                # Jangan dihapus dari map: kalau dihapus, request berikutnya
                # dianggap token lama tanpa catatan dan malah hidup lagi.
                return None
            if touch or last is None:
                _ACTIVITY[val] = now
            if len(_ACTIVITY) > 2000:
                for k in [k for k, ts in _ACTIVITY.items() if (now - ts) > SESSION_TTL]:
                    _ACTIVITY.pop(k, None)
        return username
    except Exception:
        return None


ANTI_RIGHTCLICK_SCRIPT = b"""<script>
(function(){
  document.addEventListener('contextmenu', function(e){ e.preventDefault(); }, false);
  document.addEventListener('keydown', function(e){
    if (e.key === 'F12' ||
        (e.ctrlKey && e.shiftKey && ['I','J','C','i','j','c'].indexOf(e.key) !== -1) ||
        (e.ctrlKey && (e.key === 'u' || e.key === 'U'))) {
      e.preventDefault();
      return false;
    }
  }, false);
})();
</script>"""


def inject_anti_rightclick(data: bytes) -> bytes:
    if b"contextmenu" in data:
        return data
    idx = data.lower().rfind(b"</body>")
    if idx != -1:
        return data[:idx] + ANTI_RIGHTCLICK_SCRIPT + data[idx:]
    return data + ANTI_RIGHTCLICK_SCRIPT


def render_login_html(error_msg: str = "") -> bytes:
    err_block = f'<div class="err">{html.escape(error_msg)}</div>' if error_msg else ""
    page = f'''<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <title>STUXNET // Access Gate</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; }}
    html, body {{
      margin: 0; padding: 0; height: 100%;
      background: #0a0c0f; color: #e6edf3;
      font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      display: flex; align-items: center; justify-content: center;
      user-select: none; -webkit-user-select: none;
    }}
    .card {{
      width: 100%; max-width: 380px; margin: 16px;
      background: #11151c; border: 1px solid #242c37;
      border-radius: 10px; padding: 32px 28px;
      box-shadow: 0 20px 50px rgba(0,0,0,0.55);
    }}
    .badge {{
      display: inline-flex; align-items: center; gap: 8px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase;
      color: #10b981; margin-bottom: 14px;
    }}
    .dot {{ width: 7px; height: 7px; border-radius: 50%; background: #10b981; }}
    h1 {{ margin: 0 0 6px; font-size: 22px; font-weight: 600; letter-spacing: -0.02em; }}
    p.sub {{ margin: 0 0 24px; font-size: 13px; color: #8b949e; }}
    label {{ display: block; font-size: 12px; color: #9aa4b2; margin-bottom: 6px; font-weight: 500; }}
    input {{
      width: 100%; padding: 11px 12px; margin-bottom: 16px;
      background: #0a0c0f; border: 1px solid #2b3440; border-radius: 6px;
      color: #f0f6fc; font-size: 14px; outline: none;
      transition: border-color 150ms ease;
    }}
    input:focus {{ border-color: #10b981; }}
    button {{
      width: 100%; padding: 11px 14px; margin-top: 4px;
      background: #10b981; color: #05130e; border: 0; border-radius: 6px;
      font-size: 14px; font-weight: 600; cursor: pointer;
      transition: background 150ms ease;
    }}
    button:hover {{ background: #34d399; }}
    .err {{
      background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.4);
      color: #fca5a5; font-size: 13px; padding: 10px 12px;
      border-radius: 6px; margin-bottom: 16px;
    }}
    .foot {{
      margin-top: 20px; text-align: center;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 11px; color: #525d6b;
    }}
  </style>
</head>
<body>
  <main class="card">
    <div class="badge"><span class="dot"></span>Restricted Console</div>
    <h1>Stuxnet Dashboard</h1>
    <p class="sub">Autentikasi diperlukan untuk mengakses panel simulasi.</p>
    {err_block}
    <form method="POST" action="/login" autocomplete="off">
      <label for="username">Username</label>
      <input id="username" name="username" type="text" required autofocus>
      <label for="password">Password</label>
      <input id="password" name="password" type="password" required>
      <button type="submit">Masuk</button>
    </form>
    <div class="foot">DCSC // ID-ONLY ACCESS GATE</div>
  </main>
</body>
</html>'''
    return inject_anti_rightclick(page.encode("utf-8"))


def _fmt_ts(value):
    if not value:
        return "-"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)


def render_account_html(current_user, users, notice="", error=""):
    me = (current_user or {}).get("username", "")
    notice_block = f'<div class="notice">{html.escape(notice)}</div>' if notice else ""
    err_block = f'<div class="err">{html.escape(error)}</div>' if error else ""
    me_lower = str(me).lower()
    rows = []
    for u in users or []:
        uname = str(u.get("username") or "")
        is_me = uname.lower() == me_lower
        badge = '<span class="badge-me">ANDA</span>' if is_me else ""
        role = html.escape(str(u.get("role") or "user"))
        created = html.escape(_fmt_ts(u.get("created_at")))
        last = html.escape(_fmt_ts(u.get("last_login")))
        rows.append(
            '<div class="user-item">'
            f'<div class="user-id"><span class="user-name">{html.escape(uname)}</span>{badge}'
            f'<span class="user-role">{role}</span></div>'
            f'<div class="user-meta">Dibuat: {created} &bull; Login terakhir: {last}</div>'
            '</div>'
        )
    if not rows:
        rows.append('<div class="user-item"><div class="user-meta">Belum ada user.</div></div>')
    users_html = "".join(rows)
    total_users = len(users or [])
    page = f'''<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="robots" content="noindex, nofollow">
  <title>DCSC Cyber Ops Console &mdash; Akun &amp; Pengguna</title>
  <style>
    :root {{
      --bg-base: #050a14;
      --bg-panel: #0b1220;
      --bg-elevated: #111a2e;
      --border-subtle: rgba(56, 189, 248, 0.16);
      --border-strong: rgba(56, 189, 248, 0.4);
      --accent: #38bdf8;
      --accent-deep: #0284c7;
      --text-primary: #f8fafc;
      --text-muted: #94a3b8;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    body {{ background: radial-gradient(circle at top right, #0c1b36 0%, var(--bg-base) 55%); color: var(--text-primary); padding: 16px; min-height: 100vh; }}
    .container {{ width: 100%; max-width: 980px; margin: 0 auto; }}
    .topbar {{ display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px; padding: 14px 16px; background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; }}
    .brand-wrap {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; }}
    .brand-left {{ display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1; }}
    .brand-left > div {{ min-width: 0; flex: 1; }}
    .brand-logo {{ width: 44px; height: 44px; border-radius: 10px; background: #f8fafc; padding: 4px; object-fit: contain; flex-shrink: 0; box-shadow: 0 2px 10px rgba(56, 189, 248, 0.25); }}
    .brand-title {{ font-size: 14.5px; font-weight: 900; letter-spacing: 0.03em; color: var(--text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .brand-title span {{ color: var(--accent); }}
    .brand-sub {{ font-size: 11.5px; color: var(--text-muted); margin-top: 2px; }}
    .live-pill {{ display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.35); color: #34d399; font-size: 11px; font-weight: 800; flex-shrink: 0; }}
    .live-dot {{ width: 7px; height: 7px; border-radius: 50%; background: #10b981; animation: pulse-dot 1.4s infinite; }}
    @keyframes pulse-dot {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}
    .top-nav {{ display: flex; flex-wrap: wrap; gap: 8px; width: 100%; }}
    .tab-btn {{ flex: 1 1 auto; text-align: center; white-space: nowrap; padding: 10px 12px; border-radius: 10px; font-weight: 800; font-size: 12.5px; text-decoration: none; color: #fff; transition: background 0.15s ease, transform 0.1s ease; }}
    .tab-active {{ background: linear-gradient(135deg, var(--accent-deep), #0369a1); box-shadow: 0 4px 14px rgba(2, 132, 199, 0.35); }}
    .tab-inactive {{ background: var(--bg-elevated); color: var(--text-muted); border: 1px solid rgba(148, 163, 184, 0.12); }}
    .tab-inactive:hover {{ color: #fff; border-color: var(--border-strong); }}
    .grid {{ display: grid; grid-template-columns: 1fr; gap: 14px; margin-bottom: 14px; }}
    .card {{ background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; padding: 16px; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35); }}
    .card-title {{ font-size: 12.5px; font-weight: 900; color: var(--accent); text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 4px; }}
    .card-sub {{ font-size: 12px; color: var(--text-muted); margin-bottom: 14px; line-height: 1.5; }}
    .card-sub b {{ color: #e2e8f0; }}
    label {{ display: block; font-size: 12px; color: #cbd5e1; font-weight: 700; margin-bottom: 6px; }}
    input {{ width: 100%; padding: 11px 12px; margin-bottom: 12px; background: var(--bg-elevated); border: 1px solid #334155; border-radius: 9px; color: #f8fafc; font-size: 14px; outline: none; transition: border-color 150ms ease, box-shadow 150ms ease; }}
    input:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.12); }}
    .btn-primary {{ width: 100%; padding: 11px 14px; border: 0; border-radius: 9px; background: linear-gradient(135deg, #0284c7, #0369a1); color: #fff; font-size: 13.5px; font-weight: 800; cursor: pointer; box-shadow: 0 4px 14px rgba(2, 132, 199, 0.3); transition: filter 150ms ease; }}
    .btn-primary:hover {{ filter: brightness(1.08); }}
    .hint {{ font-size: 11px; color: #64748b; margin-top: 8px; line-height: 1.45; }}
    .notice {{ background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.4); color: #6ee7b7; font-size: 13px; padding: 10px 12px; border-radius: 9px; margin-bottom: 14px; font-weight: 700; }}
    .err {{ background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.4); color: #fca5a5; font-size: 13px; padding: 10px 12px; border-radius: 9px; margin-bottom: 14px; font-weight: 700; }}
    .user-list {{ display: flex; flex-direction: column; gap: 8px; }}
    .user-item {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 12px; background: var(--bg-elevated); border: 1px solid #1e293b; border-radius: 9px; }}
    .user-id {{ display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }}
    .user-name {{ font-size: 13.5px; font-weight: 800; color: #f8fafc; overflow-wrap: anywhere; }}
    .badge-me {{ font-size: 9.5px; font-weight: 900; letter-spacing: 0.05em; padding: 2px 6px; border-radius: 999px; background: rgba(56, 189, 248, 0.16); color: #7dd3fc; border: 1px solid rgba(56, 189, 248, 0.35); }}
    .user-role {{ font-size: 10px; font-weight: 800; text-transform: uppercase; padding: 2px 6px; border-radius: 6px; background: rgba(148, 163, 184, 0.12); color: #94a3b8; border: 1px solid rgba(148, 163, 184, 0.2); }}
    .user-meta {{ font-size: 11px; color: var(--text-muted); overflow-wrap: anywhere; }}
    @media (min-width: 760px) {{
      body {{ padding: 22px 28px; }}
      .topbar {{ flex-direction: row; align-items: center; justify-content: space-between; padding: 14px 20px; }}
      .top-nav {{ width: auto; }}
      .grid {{ grid-template-columns: 1fr 1fr; gap: 16px; }}
    }}
  </style>
</head>
<body>
<div class="container">
  <div class="topbar">
    <div class="brand-wrap">
      <div class="brand-left">
        <img src="/assets/logo_dcsc.svg" alt="DCSC Logo" class="brand-logo">
        <div>
          <div class="brand-title"><span>DCSC</span> CYBER OPS CONSOLE</div>
          <div class="brand-sub">Manajemen Akun &amp; Pengguna</div>
        </div>
      </div>
      <div class="live-pill"><span class="live-dot"></span><span>LOGIN: {html.escape(me)}</span></div>
    </div>
    <div class="top-nav">
      <a href="/" class="tab-btn tab-inactive">⚡ Sabotase SCADA</a>
      <a href="/desktop" class="tab-btn tab-inactive">🖥️ Remote Desktop</a>
      <a href="/nas" class="tab-btn tab-inactive">📁 NAS Dadakan</a>
      <a href="/multi" class="tab-btn tab-inactive" id="tab-multi">🖥️ Multi Session</a>
      <a href="/account" class="tab-btn tab-active" id="tab-account">🔐 Akun</a>
    </div>
  </div>

  {notice_block}
  {err_block}

  <div class="grid">
    <section class="card">
      <div class="card-title">🔑 Ganti Password Sendiri</div>
      <div class="card-sub">Akun aktif: <b>{html.escape(me)}</b>. Masukkan password saat ini untuk verifikasi.</div>
      <form method="POST" action="/account/password" autocomplete="off">
        <label for="current_password">Password saat ini</label>
        <input id="current_password" name="current_password" type="password" required autocomplete="current-password">
        <label for="new_password">Password baru</label>
        <input id="new_password" name="new_password" type="password" required minlength="8" maxlength="128" autocomplete="new-password">
        <label for="confirm_password">Ulangi password baru</label>
        <input id="confirm_password" name="confirm_password" type="password" required minlength="8" maxlength="128" autocomplete="new-password">
        <button type="submit" class="btn-primary">Simpan Password</button>
        <div class="hint">Minimal 8 karakter. Password disimpan sebagai hash scrypt.</div>
      </form>
    </section>

    <section class="card">
      <div class="card-title">➕ Tambah User Baru</div>
      <div class="card-sub">User baru bisa login ke dashboard dengan akunnya sendiri (multi-login didukung).</div>
      <form method="POST" action="/account/users" autocomplete="off">
        <label for="new_username">Username</label>
        <input id="new_username" name="username" type="text" required minlength="3" maxlength="32" pattern="[A-Za-z0-9_.-]{{3,32}}" autocomplete="off">
        <label for="user_password">Password</label>
        <input id="user_password" name="password" type="password" required minlength="8" maxlength="128" autocomplete="new-password">
        <label for="user_confirm_password">Ulangi password</label>
        <input id="user_confirm_password" name="confirm_password" type="password" required minlength="8" maxlength="128" autocomplete="new-password">
        <button type="submit" class="btn-primary">Tambah User</button>
        <div class="hint">Username 3-32 karakter: huruf, angka, titik, underscore, atau strip. Password minimal 8 karakter.</div>
      </form>
    </section>
  </div>

  <section class="card">
    <div class="card-title">👥 Daftar User</div>
    <div class="card-sub">Total {total_users} user terdaftar.</div>
    <div class="user-list">{users_html}</div>
  </section>
</div>
<script src="/assets/session_common.js?v=5"></script>
</body>
</html>'''
    return page.encode("utf-8")
