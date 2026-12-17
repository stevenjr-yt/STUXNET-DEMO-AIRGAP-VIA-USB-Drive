#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Viewer kokpit STUXNET (jendela terminal terpisah).

Proses inti (server remote + sync domain) berjalan di background via
pythonw.exe --headless. Script ini HANYA menampilkan status lewat API lokal.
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

C = {
    "r": "\033[0m", "b": "\033[1m",
    "blue": "\033[38;5;39m", "cyan": "\033[38;5;51m",
    "green": "\033[38;5;48m", "yellow": "\033[38;5;220m",
    "red": "\033[38;5;196m", "gray": "\033[38;5;244m",
}
PORTS = [8080, 8082, 8000, 8888, 5000]
_cache = {"port": None}


def clear():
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


def bar(pct, width=40):
    n = max(0, min(width, int(width * pct / 100)))
    return "#" * n + "." * (width - n)


def main():
    tick = 0
    missing = 0
    while True:
        if quit_pressed():
            break
        port, d = status()
        if not d:
            missing += 1
            if missing >= 8:
                clear()
                print("Koneksi sesi ditutup. Menutup jendela viewer...")
                time.sleep(1.0)
                break
        else:
            missing = 0
        clear()
        line = "=" * 88
        print("%s%s%s" % (C["blue"], line, C["r"]))
        print("%s%s   STUXNET DEMO - KOKPIT PROYEKTOR (viewer)                              %s" % (C["cyan"], C["b"], C["r"]))
        print("%s%s%s" % (C["blue"], line, C["r"]))
        if not d:
            print("%s   Menunggu proses inti (pythonw --headless) di port 8080 ...%s" % (C["yellow"], C["r"]))
        else:
            hz = int(d.get("freq", 1064) or 1064)
            rpm = int(d.get("rpm", hz * 60) or hz * 60)
            stress = int(d.get("stress", 0) or 0)
            spoof = bool(d.get("spoof", False))
            siren = bool(d.get("siren", False))
            act = d.get("last_action", "-") or "-"
            pulse = "*" if tick % 2 == 0 else "+"
            print("%s   [%s] LIVE  port=%s  refresh=1s   Tekan Q / tutup X = kembali ke shell%s" % (C["green"], pulse, port, C["r"]))
            print()
            print("   %sFREKUENSI   : %s%d Hz%s" % (C["gray"], C["yellow"], hz, C["r"]))
            print("   %sRPM         : %s%d%s" % (C["gray"], C["yellow"], rpm, C["r"]))
            print("   %sSTRESS      : %s%s%s %d%%%s" % (C["gray"], C["cyan"], bar(stress), C["r"], stress, C["r"]))
            print("   %sSPOOFING    : %s%s%s" % (C["gray"], C["red"] if spoof else C["green"], "AKTIF" if spoof else "NONAKTIF", C["r"]))
            print("   %sSIREN       : %s%s%s" % (C["gray"], C["red"] if siren else C["green"], "ON" if siren else "OFF", C["r"]))
            print("   %sAKSI TERAKHIR: %s%s%s" % (C["gray"], C["magenta"] if "magenta" in C else C["cyan"], act, C["r"]))
        print("%s%s%s" % (C["blue"], line, C["r"]))
        tick += 1
        time.sleep(1.0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
