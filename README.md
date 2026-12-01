# STUXNET-DEMO-AIRGAP-VIA-USB-Drive

Simulasi edukatif serangan **Stuxnet** (worm jaringan & sabotase sistem SCADA/PLC sentrifugal nuklir melalui media USB / air-gap) beserta **DCSC Cyber Ops Console** berbasis web untuk keperluan demonstrasi kelas dan edukasi keamanan siber.

> [!WARNING]
> **DISCLAIMER — FOR EDUCATIONAL PURPOSES ONLY**
>
> Seluruh kode, skrip, dan materi presentasi dalam repositori ini dibuat **khusus untuk tujuan edukasi, riset akademis, dan simulasi demonstrasi keamanan siber di lingkungan terkendali** (seperti ruang kelas atau lab pribadi dengan perangkat milik sendiri).
>
> Penulis dan **Darmajaya Cyber Security Club (DCSC)** tidak bertanggung jawab atas segala bentuk penyalahgunaan. Dilarang menggunakan alat atau konsep ini pada sistem, jaringan, atau perangkat milik pihak lain tanpa izin tertulis.

---

## Fitur Utama

- **Simulator SCADA / Terminal Korban (`stuxnet_demo.py`)**
  - Visualisasi frekuensi & RPM sentrifugal (`1.064 Hz` normal, `1.410 Hz` over-speed, `2 Hz` under-speed) beserta status MitM spoofing.
- **DCSC Cyber Ops Console (Web Remote — Port `8080`)**
  - Responsif di **PC** (layout multi-kolom lebar) maupun **Smartphone** (1 kolom).
  - **Sabotase SCADA:** Mengubah frekuensi rotor, toggle spoofing sensor, dan *Emergency Purge*.
  - **Remote Hardware & Alert:** Kendali volume, sirine looping (`.wav`), alert darurat non-stop dengan efek kedip kecerahan layar & LED keyboard, kontrol kecerahan, serta penggantian wallpaper/tampilan layar.
  - **Remote Desktop Realtime (`/desktop`):** Streaming layar target dengan kontrol langsung mouse (klik kiri, klik kanan, double-klik, scroll, live cursor), tombol `⊞ Win`, serta input keyboard realtime.
  - **NAS Dadakan (`/nas`):** Penjelajah file partisi lokal (upload & download file) untuk simulasi eksfiltrasi/drop payload.
- **Materi Presentasi**
  - Tersedia slide presentasi (`Presentasi_Stuxnet_Kelompok3.pptx` / `.pdf` / `.html`) dan panduan demo (`PANDUAN_PRESENTASI_DAN_DEMO_KELOMPOK3.pdf`).

## Cara Menjalankan

### Windows
Jalankan [`START_DEMO_WINDOWS.bat`](START_DEMO_WINDOWS.bat) (atau gunakan Python 3 langsung):

```bat
python stuxnet_demo.py
```

### Linux
Jalankan [`run_demo.sh`](run_demo.sh) atau:

```bash
python3 stuxnet_demo.py
```

Setelah berjalan, buka alamat web console yang ditampilkan di terminal melalui browser di HP atau PC dalam jaringan lokal yang sama.

## Dokumentasi Tampilan

### 1. DCSC Cyber Ops Console — Sabotase SCADA (PC & HP)
| Tampilan PC | Tampilan HP |
| --- | --- |
| ![Sabotase SCADA PC](docs/web_scada_pc.png) | ![Sabotase SCADA HP](docs/web_scada_hp.png) |

### 2. Remote Desktop Realtime & NAS Dadakan (PC)
| Remote Desktop | NAS Dadakan |
| --- | --- |
| ![Remote Desktop PC](docs/web_desktop_pc.png) | ![NAS Dadakan PC](docs/web_nas_pc.png) |

### 3. Terminal Target Saat Demo Dijalankan
![Terminal Saat Flashdisk Dicolok](docs/terminal_fd_colok.png)

## Lisensi

**All Rights Reserved** — Lihat file [`LICENSE`](LICENSE).  
Dilarang menggunakan, menyalin, atau memodifikasi repositori ini tanpa **izin tertulis terlebih dahulu** dari **StevenJr (`stevenjr-yt`)**.

a