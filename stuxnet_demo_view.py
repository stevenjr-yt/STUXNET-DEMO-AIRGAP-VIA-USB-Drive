#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Viewer kokpit SCADA STUXNET (tampilan ori, jendela terminal terpisah).

Proses inti (server remote + sync domain) berjalan di background via
pythonw.exe --headless. Script ini menampilkan kokpit SCADA yang sama
seperti run_victim_cockpit_realtime() asli dengan data live dari /api/status.
Menutup jendela ini (X / Alt+F4 / Q) tidak mematikan sesi; Windows shell
langsung muncul dan remote tetap aktif.
"""
import json
import os
import time
import urllib.request

if os.name == "nt":
    try:
        os.system("color")
    except Exception:
        pass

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

PORTS = [8080, 8082, 8000, 8888, 5000]
_cache = {"port": None}
DOMAIN_FIXED = "https://stuxnet.cysecdarmajaya.my.id"


def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")


def status():
    ports = ([_cache["port"]] if _cache["port"] else []) + [
        p for p in PORTS if p != _cache["port"]
    ]
    for p in ports:
        try:
            url = "http://127.0.0.1:%d/api/status" % p
            with urllib.request.urlopen(url, timeout=0.7) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            if isinstance(d, dict) and "freq" in d:
                _cache["port"] = p
                return p, d
        except Exception:
            continue
    return None, None


def quit_pressed():
    if os.name != "nt":
        return False
    try:
        import msvcrt
        if msvcrt.kbhit():
            return msvcrt.getch().decode(errors="ignore").lower() in ("q", "0", "\x1b")
    except Exception:
        pass
    return False


def render(d, tick):
    hz = int(d.get("freq", 1064) or 1064)
    spoof = bool(d.get("spoof", False))
    compromised = bool(d.get("compromised", True))
    rpm = int(d.get("rpm", hz * 60) or hz * 60)
    pressure = (hz / 1064.0) * 1.20
    stress_pct = int((hz / 1064.0) * 100)

    pulse = "●" if (tick % 2 == 0) else "○"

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

    if spoof and compromised:
        scada_disp = f"{CLR_GREEN}{CLR_BOLD}[LAYAR OPERATOR: HIJAU NORMAL (1.064 Hz - 63.840 RPM)]{CLR_RESET}"
        operator_status = f"{CLR_GRAY}Teknisi tidak tahu mesin fisik meledak karena sensor MitM mereplay rekaman aman!{CLR_RESET}"
    else:
        scada_disp = f"{CLR_RED}{CLR_BOLD}[LAYAR OPERATOR: ALARM MERAH MENYALA! ({hz} Hz DETECTED)]{CLR_RESET}"
        operator_status = f"{CLR_RED}{CLR_BOLD}Kedok terbongkar! Sirine bahaya berbunyi di seluruh fasilitas pabrik!{CLR_RESET}"

    ips = d.get("local_ips") or []
    if not isinstance(ips, list):
        ips = []
    primary_ip = ips[0] if ips else "127.0.0.1"
    port_disp = d.get("port") or 8080
    pub_url = d.get("public_url", "") or ""
    tunnel_status = d.get("tunnel_status", "Menghubungkan...") or "Menghubungkan..."

    print(f"{CLR_BLUE}{CLR_BOLD}========================================================================================{CLR_RESET}")
    print(f"{CLR_CYAN}{CLR_BOLD}   [TARGET SCADA PROYEKTOR] FASILITAS SENTRIFUGAL NUKLIR NATANZ — KELOMPOK 3          {CLR_RESET}")
    print(f"{CLR_WHITE}   Status Sistem: {CLR_RED}{CLR_BOLD}TERINFEKSI WORM STUXNET (PLC SIEMENS S7-300 TERBAJAK){CLR_RESET}   {CLR_CYAN}[Live {pulse}]{CLR_RESET}")
    print(f"{CLR_BLUE}========================================================================================{CLR_RESET}")
    print(f"{CLR_YELLOW}{CLR_BOLD}   🔒 KONTROL LOKAL DIKUNCI! SISTEM INI DIKENDALIKAN SEPENUHNYA DARI JARAK JAUH:{CLR_RESET}")
    print(f"{CLR_GREEN}{CLR_BOLD}      👉 1. Kokpit Remote & Sabotase:  http://{primary_ip}:{port_disp} {CLR_RESET}")
    print(f"{CLR_CYAN}{CLR_BOLD}      👉 2. Remote Desktop & Kursor :  http://{primary_ip}:{port_disp}/desktop {CLR_RESET}")
    print(f"{CLR_YELLOW}{CLR_BOLD}      👉 3. NAS Dadakan (Drive C:/D:) :  http://{primary_ip}:{port_disp}/nas {CLR_RESET}")
    if pub_url:
        print(f"{CLR_MAGENTA}{CLR_BOLD}      🌐 4. Akses Web Publik (Internet): {pub_url} {CLR_RESET}")
    else:
        print(f"{CLR_GRAY}      🌐 4. Akses Web Publik (Internet): {tunnel_status}{CLR_RESET}")
    print(f"{CLR_CYAN}{CLR_BOLD}      🔗 5. Domain Tetap Server     : {DOMAIN_FIXED} {CLR_RESET}")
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
    vol = d.get("volume", "NORMAL")
    bright = d.get("brightness", 100)
    siren = bool(d.get("siren", False))
    wall = d.get("wallpaper", "Default")
    print(f"   • Volume Speaker Laptop   : {CLR_YELLOW}{CLR_BOLD}{vol}{CLR_RESET}")
    print(f"   • Kecerahan Layar Laptop  : {CLR_CYAN}{CLR_BOLD}{bright}%{CLR_RESET}")
    print(f"   • Sirine Darurat Looping  : {CLR_RED if siren else CLR_GRAY}{CLR_BOLD}{'🚨 AKTIF (BERBUNYI LOOPING)' if siren else 'SENYAP'}{CLR_RESET}")
    print(f"   • Wallpaper Desktop Aktif : {CLR_GREEN}{CLR_BOLD}{wall}{CLR_RESET}")
    print(f"\n{CLR_BLUE}----------------------------------------------------------------------------------------{CLR_RESET}")
    last_action = d.get("last_action", "-") or "-"
    source = d.get("source", "-") or "-"
    print(f"{CLR_CYAN}{CLR_BOLD}LOG TERAKHIR DARI REMOTE HP / NAS:{CLR_RESET} {CLR_WHITE}{last_action}{CLR_RESET}")
    print(f"{CLR_GRAY}Sumber Instruksi: {source} | Auto-Refresh: Realtime Aktif (Tekan 'Q' untuk keluar){CLR_RESET}")
    print(f"{CLR_BLUE}========================================================================================{CLR_RESET}")


def main():
    tick = 0
    missing = 0
    ever_connected = False
    while True:
        if quit_pressed():
            break
        port, d = status()
        clear_screen()
        if not d:
            # Sebelum inti pernah terjangkau, jangan tutup viewer sendiri:
            # startup inti (runtime dari flashdisk) bisa lambat.
            if ever_connected:
                missing += 1
                if missing >= 8:
                    print("Koneksi sesi ditutup. Menutup jendela viewer...")
                    time.sleep(1.0)
                    break
            print("%s   Menunggu proses inti (STUXNET_CORE.exe --headless) di port 8080 ...%s" % (CLR_YELLOW, CLR_RESET))
        else:
            ever_connected = True
            missing = 0
            render(d, tick)
            tick += 1
        time.sleep(0.6)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
