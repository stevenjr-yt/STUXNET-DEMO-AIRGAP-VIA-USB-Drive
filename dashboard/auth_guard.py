import hashlib
import hmac
import html
import os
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


def _secret():
    return (ENV.get("SESSION_SECRET") or "stuxnet-fallback-secret").encode("utf-8")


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


def verify_credentials(username: str, password: str) -> bool:
    if not username or not password:
        return False
    last_err = None
    for attempt in range(3):
        conn = None
        try:
            conn = pymysql.connect(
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
            with conn.cursor() as cur:
                cur.execute("SELECT id, password_hash FROM users WHERE username = %s LIMIT 1", (username,))
                row = cur.fetchone()
                if not row:
                    return False
                uid, pw_hash = row
                if verify_scrypt(password, pw_hash):
                    cur.execute("UPDATE users SET last_login = NOW() WHERE id = %s", (uid,))
                    conn.commit()
                    return True
                return False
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
    return False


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
