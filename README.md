<p align="center">
  <img src="dcsc_logo.png" alt="DCSC Logo" width="150">
</p>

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
  - **NAS Dadakan (`/nas`):** Penjelajah file partisi lokal (upload & download file) untuk simulasi eksfiltrasi/drop payload, termasuk **kunci file dan kunci folder** (`.locked`) yang bisa dibuka kembali.
- **Camera Log (`/camera-log`)**
  - Tiap **5 detik** laptop otomatis mengambil jepretan dari **kamera laptop** begitu sesi terhubung (tanpa klik) dan mengirimkannya ke `POST /api/camera-log`; server menyimpan **1 gambar terbaru per sesi** (saling menimpa). Kalau kamera tidak tersedia/ditolak, tidak ada foto yang dikirim (tidak fallback ke screenshot).
  - Capture kamera memakai VFW `avicap32` dengan pesan `WM_CAP_FILE_SAVEDIBW` (fallback ANSI `SAVEDIB`), memompa message window, mencoba window hidden -> off-screen -> on-screen kecil, lalu fallback clipboard (`WM_CAP_EDIT_COPY`). Jika driver VFW tetap gagal mengalirkan frame, dipakai fallback **WinRT `Windows.Media.Capture.MediaCapture`** via PowerShell 5.1 (JPEG langsung ke stream) dan backend yang berhasil diingat untuk jepretan berikutnya. Detail kegagalan (mis. izin Privacy > Camera, kamera dipakai aplikasi lain, driver gagal) dikirim ke server dan tampil di halaman `/camera-log` per sesi.
  - Halaman web menampilkan jepretan **per sesi** (pilih dari dropdown sesi **aktif**) atau **semua sesi aktif** sekaligus, lengkap dengan status kamera terakhir, plus tombol **Nyalakan / Matikan Jepretan** yang mengirim perintah ke sesi terpilih. Entri kamera untuk sesi yang sudah mati/di-evict/Closed Connection otomatis dibersihkan dan tidak ditampilkan lagi.
  - Endpoint web: `GET /api/camera-log?sid=...` (login wajib, berisi `shots` + `statuses`) dan `POST /api/camera-log/toggle` (login wajib).
- **Activity & Keystroke Logger**
  - Saat sesi live, `stuxnet_demo.py` merekam aplikasi aktif, judul jendela, dan ketikan ke `activity_log.jsonl` di folder demo (flashdisk). Log tetap ada sesudah Closed Connection, lalu dikirim ke dashboard saat jaringan tersedia.
  - Halaman web `/keylog` (tombol **📝 Activity Log** di navigasi) menampilkan log per sesi aktif dan menggabungkan log dari SID duplikat ke SID stabil perangkat; tombol hapus hanya untuk akun ber-role admin.
  - Endpoint: `POST /api/keylog` (relay dari laptop), `GET /api/keylog?sid=...` (login web wajib), `POST /api/keylog/delete` (admin only).
- **LDU (Last Deployed Update)**
  - `GET /api/ldu` menampilkan versi build terakhir, versi sebelumnya, dan perintah rollback. `POST /api/ldu` dengan `{"action":"deploy","version":"..."}` mencatat versi baru; `{"action":"rollback"}` memulihkan penunjang versi sebelumnya. State disimpan di `dashboard/ldu_state.json`; endpoint `/api/*` lama tidak diubah.
  - Rollback ke keadaan sebelum keylogger: `GET /api/ldu/rollback?target=before_keylogger` (manifest), `GET /api/ldu/package?target=before_keylogger` (paket dashboard dari commit `0a92e14`, SHA-256 di header `X-Package-Sha256`), dan `POST /api/ldu` dengan `{"action":"rollback","target":"before_keylogger"}`. Eksekusi final tetap di host: ekstrak paket ke `/opt/stuxnet-dashboard`, lalu restart hanya container `stuxnet-dashboard`. Tidak menyentuh `stop.flag` dan tidak menambah stop lokal.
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

## Remote lewat Domain / IP Publik (tanpa IP lokal)

Console lokal di `http://IP-LAPTOP:8080` tetap tersedia. Selain itu, selama demo berjalan,
`stuxnet_demo.py` otomatis membuka koneksi keluar ke:

```
https://stuxnet.cysecdarmajaya.my.id
```

 dan melakukan tiga hal:

1. Mengirim telemetri + screenshot desktop ke `/api/sync` dan `/api/frame` (klien terbaru mendukung stream biner `/api/frame/stream`; klien lama tetap kompatibel).
2. Mengambil antrean perintah dari server (mouse, keyboard, volume, sirine, alert, wallpaper, NAS).
3. Menjalankan perintah itu lewat API remote lokal yang sudah ada, lalu mengirim hasilnya balik.

Jadi siapa pun yang membuka domain (atau IP publik server) bisa mengendalikan sesi itu, tanpa
perlu tahu IP lokal laptop. Saat belum ada sesi, halaman menampilkan **BELUM ADA SESI**;
begitu flashdisk dicolok dan demo dimulai, status berubah menjadi **SESI AKTIF / LIVE**
dan kontrol langsung aktif.

### Alur Koneksi dari Awal sampai Closed Connection

Inti alurnya: **laptop tidak butuh IP publik / port forwarding**. Laptop yang aktif
menghubungi domain lewat HTTPS keluar, lalu dashboard menitipkan perintah di antrean
sesi; laptop mengambil perintah itu pada sync berikutnya.

```
┌──────────────────────┐        HTTPS outbound (tiap 0,5 dtk)        ┌──────────────────────────┐
│  LAPTOP DEMO         │  ─────────────────────────────────────────▶  │  SERVER / VPS            │
│  (di kelas)          │   /api/sync   : telemetri + ambil perintah   │  103.134.16.199          │
│                      │   /api/frame  : kirim screenshot (1 dtk)     │  openresty/nginx :443    │
│  STUXNET.exe         │   /api/remote/result : hasil perintah        │        │                 │
│  STUXNET_CORE.exe    │  ◀─────────────────────────────────────────  │        ▼                 │
│  STUXNET_VIEW.exe    │        balasan /api/sync berisi commands     │  app.py :8093            │
│  STUXNET_GUARD svc   │                                              │  (container dashboard)   │
└──────────────────────┘                                              └──────────▲──────────────┘
                                                                                 │ HTTPS + login
                                                                      ┌──────────┴──────────┐
                                                                      │  HP / PC admin       │
                                                                      │  browser ke domain   │
                                                                      └─────────────────────┘
```

**1. Persiapan fisik**

1. Laptop demo tersambung internet (WiFi/hotspot). Jalur utama ke dashboard lewat internet.
2. Flashdisk ter-update dicolok (isi `STUXNET UPDATE`: `STUXNET.exe` lokal, `stuxnet_demo.py`,
   `python_runtime`, `cloudflared.exe`).
3. Server dashboard online di `https://stuxnet.cysecdarmajaya.my.id` (cek `/api/health` → `ok: true`).

**2. `START_DEMO_WINDOWS.bat`**

1. Auto minta **Run as Administrator**.
2. Buka firewall TCP/UDP port **8080** (akses lokal).
3. Jaga WiFi/LAN tetap aktif (adapter/`WlanSvc` yang mati dinyalakan).
4. Cari folder demo, **jeda guard** (`HKLM\SOFTWARE\STUXNET_GUARD\Active = 0`), hapus
   `stop.flag` lama, matikan sisa proses demo lama.
5. Jalankan `STUXNET.exe`.

**3. `STUXNET.exe` lokal jalan sebagai watchdog**

1. Ekstrak payload ke `%LOCALAPPDATA%\STUXNET_DEMO\lockdown07`.
2. Jalankan `STUXNET_CORE.exe stuxnet_demo.py --headless` (inti Python tanpa console) dan
   `STUXNET_VIEW.exe` (jendela kokpit SCADA).
3. Pasang service SYSTEM `STUXNET_GUARD` dan aktifkan `Active = 1`.
4. Netguard menyalakan proteksi `DisableTaskMgr` + blokir IFEO `taskkill.exe`.
5. Worker memegang `guard.lock` dan mengawasi core; kalau dibunuh, hidup lagi.

**4. Yang dibuka `STUXNET_CORE.exe` / `stuxnet_demo.py` (3 hal paralel)**

1. **HTTP server lokal `0.0.0.0:8080`** — remote SCADA (`/`), desktop (`/desktop`),
   NAS (`/nas`). Bisa dibuka dari HP satu WiFi lewat `http://IP-LAN-laptop:8080` (opsional).
2. **Tunnel Cloudflare** (`cloudflared.exe tunnel --url http://127.0.0.1:8080`) — URL publik
   acak `https://xxxx.trycloudflare.com` agar halaman lokal bisa dibuka dari internet luar
   tanpa satu WiFi. URL/status muncul di state (`public_url`, `tunnel_status`).
3. **Relay loop ke domain** (`_sync_state_to_server`) — ini yang membuat laptop muncul di dashboard:
   - Identitas sesi deterministik dari Windows `MachineGuid` (fallback file bersama
     `%PROGRAMDATA%\STUXNET_DEMO\device_id.txt`): **`<hostname>-<token12>`** (SID), jadi
     tiap laptop jadi sesi terpisah di Multi Session walau IP publiknya sama, dan satu
     laptop tidak berubah SID hanya karena dijalankan dari folder berbeda.
   - Tiap **0,5 detik** POST `/api/sync` berisi frekuensi, status spoofing, `last_action`,
     `action_source`, siren/alert, volume, brightness, wallpaper.
   - Respons `/api/sync` bisa berisi `pending_actions` (overspeed/underspeed/normal/
     toggle_spoof/reset) dan `commands` (mouse, keyboard, hardware, scada, image, file_lock,
     NAS, `close_connection`, dll).
   - Tiap **1 detik** kirim screenshot JPEG ke `/api/frame`.
   - Tiap command dieksekusi, hasilnya dikirim balik ke `/api/remote/result`.

**5. Di server (`app.py`, port 8093 di belakang nginx)**

1. `/api/sync` dari laptop disimpan sebagai sesi per `sid`: telemetri, `last_sync`, antrean
   `pending_actions`, antrean `remote_commands`, hasil command, frame terakhir.
2. Admin buka `https://stuxnet.cysecdarmajaya.my.id` → diarahkan ke `/login`, login pakai
   akun web (cookie session, auto-logout kalau idle 60 detik).
3. Halaman yang tersedia: `/` dashboard SCADA, `/multi` **Monitor Wall** (daftar semua sesi
   + preview live + tombol **Closed Connection**), `/desktop` remote desktop
   (`/api/frame/stream`), `/nas` NAS dadakan, `/account` kelola akun.
4. Perintah dari web dimasukkan ke `remote_commands` milik sesi (`sid`) itu.
5. Laptop mengambilnya di `/api/sync` berikutnya (≤ 0,5 dtk), menjalankan aksi, lalu mengirim
   hasil ke `/api/remote/result`.
6. Sesi dianggap **aktif** kalau sync terakhir < 15 detik; kalau tidak sync > 45 detik
   disembunyikan dari Monitor Wall; data sesi dibuang setelah 6 jam.

Round-trip satu perintah:

```
Admin klik di web → server antrekan command di sesi sid
→ laptop sync berikutnya (≤0,5 dtk) ambil command
→ dieksekusi di laptop → hasil POST /api/remote/result
→ web menampilkan hasil    (total biasanya ±1 detik)
```

**6. Soal "IP luar"**

- Domain `stuxnet.cysecdarmajaya.my.id` = titik publik di server (`103.134.16.199`), bukan di laptop.
- Akses LAN (`http://192.168.x.x:8080`) hanya untuk HP yang satu WiFi dengan laptop.
- URL `trycloudflare.com` = akses darurat ke server lokal laptop dari internet; URL acak dan
  berubah tiap tunnel dijalankan.
- Laptop boleh berbagi IP publik yang sama (misal NAT hotspot) — SID deterministik dari
  Windows `MachineGuid` yang membedakan sesinya. Server juga menggabungkan sesi duplikat
  dengan hostname + IP sama ke SID terbaru (state, Camera Log, dan Activity Log ikut pindah).

**7. Urutan praktis saat presentasi**

1. Colok flashdisk, jalankan `START_DEMO_WINDOWS.bat` (atau otomatis lewat watcher).
2. Tunggu jendela kokpit SCADA muncul dan status tunnel/relay aktif. Viewer boleh ditutup;
   demo tetap jalan di background.
3. Di HP admin: buka domain → login → cek sesi laptop muncul di dashboard/Monitor Wall.
4. Lakukan aksi dari web (frekuensi, sirine, remote desktop, NAS, dll). Tunjukkan bahwa
   `taskkill` / End Task lewat Task Manager tidak mematikan demo.
5. Akhiri sesi hanya lewat **⛔ Closed Connection** di web admin:
   - Web kirim command `close_connection` ke laptop.
   - `stuxnet_demo.py` menulis `stop.flag`, matikan siren/alert, kirim `closed:true` ke
     `/api/sync`, lalu keluar.
   - Worker mendeteksi `stop.flag` → pause guard, `netguard_stop` (restore `DisableTaskMgr`
     dan IFEO `taskkill.exe`), lepas `guard.lock`, keluar.
   - Service `STUXNET_GUARD` melihat `stop.flag` → berhenti bersih, tidak respawn.
   - Sesi terhapus dari Monitor Wall; laptop kembali normal (Task Manager & taskkill bisa dipakai).

**8. Kalau di kelas tidak muncul di dashboard**

1. Cek laptop benar-benar ada internet (buka `https://stuxnet.cysecdarmajaya.my.id/api/health`).
2. Jalankan ulang dari flashdisk ter-update, tunggu ±5–10 detik.
3. Cek firewall/antivirus tidak memblokir `STUXNET_CORE.exe`/`STUXNET.exe` akses internet.
4. Cek `/multi`; kalau laptop baru sync, sesi langsung muncul. Kalau sempat hilang, tunggu
   sync berikutnya (≤ 0,5 dtk) lalu refresh.
5. Pastikan jam Windows wajar dan HTTPS tidak diblokir jaringan kampus — kalau diblokir,
   pakai hotspot HP untuk laptop dan HP admin.

### Menjalankan langsung dari Flashdisk (Windows)

1. Colok flashdisk, buka folder `STUXNET UPDATE` (atau `demo_stuxnet_kelompok3`).
2. Klik [`START_DEMO_WINDOWS.bat`](START_DEMO_WINDOWS.bat) → izinkan **Run as Administrator**.
   - Script otomatis mematikan proses demo lama, membuka port `8080` di firewall,
     lalu menjalankan inti `STUXNET_CORE.exe` tanpa console + jendela kokpit terminal.
   - Jendela terminal boleh **ditutup** — demo tetap berjalan di latar belakang.
   - BAT menjalankan **`STUXNET.exe` mode lokal** di folder yang sama (konsep sama
     seperti EXE: proses `STUXNET.exe` menjadi watchdog hidden + memasang Task
     Scheduler `STUXNET_CORE` / `STUXNET_WATCHDOG`), sehingga jika `STUXNET_CORE.exe`
     di-**End Task** atau terminalnya ditutup, sesi otomatis hidup lagi.
   - Selama sesi aktif, **Task Manager dinonaktifkan sementara** dan **`taskkill.exe`
     diblokir**; service SYSTEM `STUXNET_GUARD` menghidupkan lagi worker/intu yang
     dibunuh. Pengaturan asli dipulihkan otomatis saat sesi dihentikan lewat
     **Closed Connection** (admin) di web.
3. Buka `https://stuxnet.cysecdarmajaya.my.id` dari HP/PC mana pun (internet), lalu login memakai akun yang diberikan operator.
4. Opsional: jalankan `WATCHER_AUTO_COLOK_WINDOWS.bat` untuk auto-start saat flashdisk dicolok.

> Catatan audio: sirine & alert diputar lewat **Windows MCI** dengan cadangan `winsound`
> dan beep sistem, sekaligus otomatis membuka mute speaker. Riwayat percobaan audio
> tersimpan di `%TEMP%\stuxnet_audio.log`.

> Catatan: efek **Alert Darurat** sengaja menyertakan kedip kecerahan (100% ↔ 10%)
> sesuai simulasi asli. Matikan tombol alert untuk menghentikan blackout berkedip.
> Tombol kecerahan manual tetap aktif setelah alert dimatikan.

## Multi Session & Optimasi Web Console

### Multi Session (Monitor Wall)
- Dashboard web mendukung **banyak sesi laptop sekaligus**. Setiap sesi memiliki state sendiri
  (frekuensi/spoofing SCADA, sirine & alert, volume, kecerahan, wallpaper, frame layar,
  antrean perintah remote, dan hasil perintah) sehingga satu sesi tidak memengaruhi sesi lain.
- Jika terdapat **lebih dari 1 sesi**, tab **🖥️ Multi Session** otomatis muncul di navigasi
  Dashboard, Remote Desktop, dan NAS.
- Halaman `/multi` menampilkan **Monitor Wall** berisi preview layar tiap sesi secara live
  (label laptop, status LIVE/OFFLINE, Hz, status SCADA, indikator spoof/sirine/alert, log terakhir).
- Klik layar atau tombol pada monitor untuk memilih sesi lalu mengendalikan modulnya:
  **⚡ Dashboard**, **🖥️ Remote Desktop**, **📁 NAS Dadakan**, serta tombol cepat **📢 Alert** dan **🚨 Sirine**.
- Pilihan sesi terbawa antar halaman melalui parameter `?sid=`; endpoint API menerima `sid`
  (mis. `/api/status?sid=...`, `/api/frame?meta=1&sid=...`, `/api/remote/result?id=...&sid=...`).
- API daftar sesi: `GET /api/sessions`.
- Setiap perangkat membuat **SID unik permanen** deterministik (`<hostname>-<token12>` dari
  Windows `MachineGuid`), sehingga dua laptop dengan **IP publik yang sama** tetap tampil
  sebagai dua sesi terpisah di Multi Session dan satu laptop tidak dobel sesi/log saat
  dijalankan dari folder berbeda.
- Tombol **⛔ Closed Connection** pada tiap tile Multi Session menghentikan sesi dari jarak
  jauh: sirine/alarm dipaksa berhenti, inti keluar, watchdog/service berhenti, dan sesi
  langsung hilang dari Monitor Wall. Saat lockdown aktif, tombol stop sirine/volume biasa
  ditolak — penghentian hanya lewat **Closed Connection** (admin web; tidak ada stop
  darurat lokal) karena End Task/taskkill dikunci dan proses yang dibunuh otomatis hidup lagi.

### Optimasi Remote Desktop (sisi web)
- **Stream frame biner** lewat `/api/frame/stream` (satu koneksi persisten, format
  `[4-byte length][JPEG]`), bukan polling JSON + base64 berulang. Halaman `/desktop` membaca
  stream via `ReadableStream` dan otomatis fallback ke polling metadata ringan + JPEG mentah
  bila stream tidak tersedia.
- **Penggabungan perintah mouse** di server (coalescing `move`/`delta`) agar antrean kursor tidak menumpuk.
- Nginx untuk domain stuxnet mematikan buffering request/response pada endpoint `/api/frame*`
  dan `/api/remote/*`, sehingga frame tidak lagi ditulis ke file buffer sementara.
- Catatan: kecepatan akhir tetap bergantung pada klien yang mengirim frame; klien lama
  mengirim sekitar 1 frame/detik dan polling perintah tiap ~0,5 detik. Optimasi web memangkas
  delay tambahan di sisi server/halaman.

## Download EXE & APK

Berkas siap pakai tersedia di folder [`release/`](release/):

- [`STUXNET.exe`](release/STUXNET.exe) — EXE self-contained untuk Windows:
  default demo + watchdog; jalankan `STUXNET.exe --watcher` untuk mode auto standby
  menunggu flashdisk dicolok
- [`STUXNET_WATCHER.exe`](release/STUXNET_WATCHER.exe) — versi khusus mode auto-watcher
  (langsung standby tanpa argumen saat flashdisk dicolok/dicabut)
- `STUXNET.exe` di root repo — build **mode lokal** (208 KB) untuk dipasangkan dengan
  `START_DEMO_WINDOWS.bat` / folder `STUXNET UPDATE` di flashdisk; tanpa payload tertanam,
  menjalankan core/viewer dari folder yang sama sekaligus menjadi watchdog
- [`STUXNET.apk`](release/STUXNET.apk) — aplikasi Android kontrol via domain
- [`UNDANGAN DIGITAL.APK`](release/UNDANGAN%20DIGITAL.APK) — varian dengan nama/ikon Undangan Digital (package berbeda, bisa dipasang berdampingan)
- [`BACA_INI.txt`](release/BACA_INI.txt) — catatan singkat isi folder rilis

> [!IMPORTANT]
> Baca [`SECURITY.md`](SECURITY.md) sebelum menggunakan atau mengembangkan repositori ini. Proyek ini hanya untuk simulasi edukasi di lingkungan terkendali.



## Update Terbaru (Build lockdown05)

### EXE Aplikasi Baru (`release/STUXNET.exe`)
- **Satu proses dengan watchdog**: `STUXNET.exe` mengekstrak payload ke
  `%LOCALAPPDATA%\STUXNET_DEMO\lockdown07`, menjalankan inti
  `python_runtime\STUXNET_CORE.exe stuxnet_demo.py --headless` (tanpa console popup),
  viewer `STUXNET_VIEW.exe`, lalu proses `STUXNET.exe` itu sendiri bertugas sebagai
  **watchdog hidden**. Kalau `STUXNET_CORE.exe` di-End Task, otomatis dihidupkan lagi.
- **Auto-start prioritas tinggi**: Task Scheduler `STUXNET_CORE` (onlogon, highest)
  menjalankan watchdog dari payload `%LOCALAPPDATA%` (tidak tergantung flashdisk),
  ditambah task `STUXNET_WATCHDOG` tiap 1 menit untuk menghidupkan ulang watchdog.
- **Siren lockdown 100%**: saat sirine/alert aktif, volume dipaksa unmute + 100% terus-menerus
  dan perintah turunkan/mute suara ditolak.
- **Closed Connection**: satu-satunya cara remote menghentikan sesi; menulis `stop.flag`
  agar watchdog berhenti total lalu menghapus sesi dari server secara instan.
- **Identitas perangkat**: `sid` deterministik (`MachineGuid`) dikirim di semua request relay
  (`/api/sync`, `/api/frame`, `/api/remote/result`) + `hostname` untuk label sesi.
- **Tanpa popup console**: semua subprocess Windows (volume, kecerahan, wallpaper, sirine, dll.)
  berjalan dengan `CREATE_NO_WINDOW`.

- **Satu logic EXE untuk semua mode**: fitur auto-watcher menyatu di `STUXNET.exe`
  (jalankan dengan `--watcher`), dan tersedia lagi `STUXNET_WATCHER.exe` sebagai file
  siap-pakai yang default-nya langsung standby menunggu flashdisk dicolok.
### BAT Terminal (`START_DEMO_WINDOWS.bat` & `WATCHER_AUTO_COLOK_WINDOWS.bat`)
- Tetap gaya terminal sesuai repo asli (jendela kokpit terminal terlihat).
- Elevasi Administrator otomatis, buka firewall port 8080, hapus `stop.flag` saat mulai.
- BAT memanggil **`STUXNET.exe` mode lokal** di folder yang sama — bukan script
  PowerShell terpisah. Konsepnya sama persis dengan aplikasi EXE: proses `STUXNET.exe`
  sendiri yang menjadi **watchdog hidden** untuk `STUXNET_CORE.exe`, lalu memasang
  Task Scheduler `STUXNET_CORE` (onlogon, highest) dan `STUXNET_WATCHDOG` (cek tiap menit).
- Saat berjalan di Task Manager terlihat trio yang sama: `STUXNET.exe` (watchdog) +
  `STUXNET_CORE.exe` (inti) + `STUXNET_VIEW.exe` (viewer).
- **Auto-scan semua folder**: baik `START_DEMO_WINDOWS.bat` maupun
  `WATCHER_AUTO_COLOK_WINDOWS.bat` memakai `dir /s /b /o-d` rekursif di setiap drive
  untuk mencari `stuxnet_demo.py` (prioritas folder yang juga punya `STUXNET.exe`),
  urut dari file paling baru. Saat dijalankan dari root flashdisk, folder
  `STUXNET\STUXNET UPDATE` (build terbaru) selalu dipilih lebih dulu; `KLIK_INI_MULAI_DEMO.bat`
  di root flashdisk juga mengarah ke `STUXNET\STUXNET UPDATE\START_DEMO_WINDOWS.bat`.
  Folder lama `demo_stuxnet_kelompok3` tidak diubah, tetapi tidak lagi dipilih selama
  folder update ada.
- **Watcher auto-update**: `WATCHER_AUTO_COLOK_WINDOWS.bat` menyalin dirinya ke
  `%TEMP%\stuxnet_watcher\WATCHER_<acak>.bat` supaya aman saat flashdisk dicabut,
  lalu pada `:wait_for_usb` membandingkan salinan TEMP dengan versi terbaru di
  flashdisk (`STUXNET\STUXNET UPDATE` / root). Kalau berbeda, watcher baru diluncurkan
  dan watcher lama dihentikan; jadi colok flashdisk berisi BAT baru langsung memakai
  versi baru. Kedua BAT juga menghentikan worker/core/viewer versi lama sebelum
  memulai build baru supaya tidak ada dua sesi bercampur.
- **EXE embedded update in-place**: marker `.ok` di folder payload menyimpan
  `offset:size:mtime` payload, sehingga `STUXNET.exe` / `STUXNET_WATCHER.exe` baru
  dengan folder versi `lockdown07` yang sama tetap mengekstrak ulang payload terbaru
  (tidak tertahan marker lama).
- **Runtime portable diutamakan**: `START_DEMO_WINDOWS.bat` selalu memakai
  `python_runtime\python.exe` dari flashdisk (yang sudah bundling PIL/Pillow),
  tidak ditimpa `python` sistem; cek Pillow tidak lagi memicu `pip install` yang
  bisa menggantung — kalau PIL tidak ada, screenshot dinonaktifkan dan demo tetap jalan.
- **Tampilan kokpit SCADA ori**: `STUXNET_VIEW.exe` (`stuxnet_demo_view.py`)
  menampilkan layar yang sama dengan `run_victim_cockpit_realtime()` asli —
  IP lokal, NAS Dadakan, domain tetap `https://stuxnet.cysecdarmajaya.my.id`,
  telemetri SCADA, monitor teknisi, kontrol hardware — datanya live dari
  `/api/status` inti yang tetap jalan headless di background.
- **Watcher = jalur START yang sama**: saat flashdisk terdeteksi,
  `WATCHER_AUTO_COLOK_WINDOWS.bat` memanggil `START_DEMO_WINDOWS.bat` di folder demo
  (logika ori: sesi langsung live + terminal kokpit SCADA). Setelah itu layar watcher
  menampilkan status **SESI AKTIF**; menutup jendela kokpit tidak mematikan sesi
  (watchdog `STUXNET.exe` + `STUXNET_CORE.exe` tetap jalan di background).
- Berhenti permanen hanya lewat **Closed Connection** (`stop.flag`); tidak ada stop darurat
  lokal — Task Manager dinonaktifkan sementara, `taskkill.exe` diblokir, dan proses yang
  dibunuh dihidupkan lagi oleh watchdog + service SYSTEM `STUXNET_GUARD`.

### Jaga Internet Tetap Hidup (Netguard)
- Saat `START_DEMO_WINDOWS.bat` / `WATCHER_AUTO_COLOK_WINDOWS.bat` dan `STUXNET.exe`
  berjalan, proses hidden netguard memaksa service WLAN, adapter Wi-Fi, dan LAN card
  selalu aktif, mematikan airplane mode/radio, serta otomatis memulihkan Wi-Fi yang
  sempat dimatikan.
- Fitur untuk menonaktifkan internet dikunci sementara: halaman Settings jaringan
  (termasuk Airplane mode), `ncpa.cpl`, Device Manager, dan ikon jaringan tray
  disembunyikan/tidak bisa diakses selama demo berjalan.
- Semua pengaturan asli dipulihkan otomatis saat sesi berhenti lewat Closed Connection
  (atau saat proses demo benar-benar sudah tidak ada). Tidak ada logika demo lain yang diubah.

### Pembaruan Web Console
- Login web dilindungi DB `stuxnet_auth` (scrypt) dengan retry koneksi bila MySQL sempat timeout.
- Auto-logout setelah 1 menit idle + tombol Logout di header.
- Multi Session hanya menampilkan sesi aktif; IP + ISP ditampilkan (utamakan `CF-Connecting-IP`).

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
