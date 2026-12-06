# SofaScore Hybrid Scraper & Dashboard — Kelompok 5

Aplikasi **Data Scraping Hybrid (Aplikasi Mobile Android + Website)** untuk mengumpulkan statistik sepak bola dari **SofaScore**, menyimpannya ke database **SQLite**, dan menampilkannya dalam **Web Dashboard Flask** interaktif yang dilengkapi sistem **Login & Register**.

---

## Fitur Utama

1. **Autentikasi Pengguna (Login & Register)**
   - Registrasi akun baru, Login, dan Logout menggunakan Flask session dengan hashing password (`werkzeug.security`).
   - Akun default: `admin` / `admin123`.

2. **Scraping Mode Aplikasi Mobile Android (`uiautomator2` + ADB)**
   - **Layar Pertandingan Aktif / Cari Otomatis**: Mengambil skor, tanggal, turnamen, 20+ statistik pertandingan (tab *Statistik*), serta daftar pemain dan rating Home/Away (tab *Lineup*).
   - **Scraping Liga / Turnamen Lengkap**:
     - **Klasemen Lengkap** (20 tim: `Pos, Tim, P, W, D, L, Gol, DIFF, PTS`).
     - **Top 3 Pemain (5 Kategori)**: *Pemain Terbaik Musim Ini (Rating)*, *Top Scorer (Gol)*, *Top Assist*, *Gol Penalti*, dan *Gol Tendangan Bebas*.
     - **Batch Pertandingan Detail (0–5 laga selesai / FT)** lengkap dengan **Filter Nama Tim** (mendukung alias seperti `Man United` ↔ `Man Utd`).

3. **Scraping Mode Website (`Playwright`)**
   - Mendukung scraping langsung dari **URL Pertandingan** maupun **URL Liga/Turnamen** `sofascore.com` menggunakan browser Chrome/Edge.
   - Mengekstrak informasi negara/liga, klasemen, top pemain, skor, statistik tim, dan rating pemain.

4. **Dashboard Visualisasi & Manajemen Data**
   - Ringkasan statistik keseluruhan, riwayat **Liga/Turnamen**, dan riwayat **Pertandingan Detail**.
   - **Filter & Sortir Inline**: Filter berdasarkan sumber (`Semua / Mobile / Web`), pengurutan abjad (`A → Z / Z → A / Terbaru`), pencarian teks langsung, serta penomoran baris dinamis (`1, 2, 3, ...`).
   - **Visualisasi Grafik (Chart.js)**: Grafik batang Poin Klasemen di halaman Detail Liga dan grafik perbandingan statistik Home vs Away di halaman Detail Pertandingan.
   - **Export CSV Siap Excel**: Menggunakan encoding **UTF-8 BOM** agar karakter aksen (`é, á, í, ñ`) terbaca rapi dan mencegah nilai pecahan (mis. `8/8`, `24/25`) otomatis berubah menjadi tanggal di Excel. Mendukung export **keseluruhan** dari Dashboard maupun **spesifik per liga / per pertandingan** dari halaman detail.

5. **Kolaborasi GitHub**
   - Dilengkapi skrip bantu sinkronisasi (`sync_github.bat`, `start_auto_sync.bat`, `stop_auto_sync.bat`) untuk memudahkan kolaborasi tim.

---

## Struktur Proyek

```text
sofascore-scraper/
├── app.py                        # Server Flask, autentikasi, routing dashboard, & export CSV
├── requirements.txt              # Daftar dependensi Python
├── README.md                     # Dokumentasi utama proyek
├── start_dashboard.bat           # Launcher praktis menjalankan Flask Dashboard
├── sync_github.bat               # Sinkronisasi manual pull/commit/push ke GitHub
├── start_auto_sync.bat           # Menjalankan sinkronisasi otomatis latar belakang
├── stop_auto_sync.bat            # Menghentikan sinkronisasi otomatis latar belakang
├── data/
│   └── sofascore.db              # Database SQLite hasil scraping
├── scripts/
│   ├── test_connection.py        # Cek koneksi HP Android & aplikasi SofaScore
│   ├── inspect_screen.py         # Dump hierarki UI layar HP untuk pemetaan selector
│   ├── auto_sync_github.py       # Skrip latar belakang 2-way sync GitHub
│   └── install_auto_sync.ps1     # Installer task auto-sync Windows
├── src/
│   ├── __init__.py
│   ├── database.py               # Manajemen skema SQLite (users, leagues, standings, matches, dll.)
│   ├── scraper.py                # Modul scraping aplikasi mobile SofaScore Android (uiautomator2)
│   └── web_scraper.py            # Modul scraping website sofascore.com (Playwright)
├── static/
│   └── img/
│       └── sofascore-logo.jpg    # Aset logo dashboard
└── templates/
    ├── base.html                 # Layout dasar & navbar
    ├── login.html                # Halaman login
    ├── register.html             # Halaman registrasi akun
    ├── dashboard.html            # Dashboard utama, studio scraping, filter, & tabel riwayat
    ├── league_detail.html        # Detail liga (MVP, Top 3 pemain, grafik & tabel klasemen)
    └── match_detail.html         # Detail pertandingan (scoreboard, grafik statistik, rating pemain)
```

---

## Persyaratan Sistem

- **Python 3.10+** (disarankan Python 3.11)
- **Google Chrome** atau **Microsoft Edge** (untuk mode Website Scraping via Playwright)
- **Android Platform Tools (`adb`)** dan HP Android dengan **USB Debugging** aktif + aplikasi **SofaScore** terpasang (khusus mode Mobile Scraping)

---

## Cara Instalasi & Menjalankan

### 1. Clone Repositori
```powershell
git clone https://github.com/hanifsyahrulramadhan424-blip/kelompok5_Tugas-Kelompok.git
cd kelompok5_Tugas-Kelompok
```

### 2. Buat Virtual Environment & Install Dependensi
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Persiapan Mode Mobile Android (Opsional untuk Scraping HP)
Hubungkan HP Android ke laptop dengan kabel USB dan aktifkan **USB Debugging**, lalu cek koneksi:
```powershell
adb devices
```
Pastikan perangkat terdeteksi dengan status `device`, lalu uji koneksi aplikasi SofaScore:
```powershell
.\.venv\Scripts\python.exe scripts\test_connection.py
```

### 4. Jalankan Web Dashboard
Cara tercepat di Windows: klik dua kali file **`start_dashboard.bat`**, atau jalankan lewat terminal:
```powershell
.\.venv\Scripts\python.exe app.py
```
Buka browser dan akses:
- **URL:** `http://127.0.0.1:5000`
- **Akun Default:** username `admin` | password `admin123` (atau buat akun baru melalui halaman **Register**).

---

## Anggota Kelompok 5

| No | Nama | NIM | Peran / Kontribusi |
| :-: | :--- | :--- | :--- |
| 1 | Hanif Syahrul | *(isi NIM)* | Backend Flask, Mobile & Web Scraper, Database SQLite, Export CSV & Filter Dashboard |
| 2 | Afiq Purwantoro | *(isi NIM)* | Desain UI/UX Dashboard & Template, Aset Visual, & Skrip Auto-Sync GitHub |
| 3 | *(Anggota 3)* | *(isi NIM)* | *(isi peran — silakan lengkapi melalui commit akun GitHub masing-masing)* |
| 4 | *(Anggota 4)* | *(isi NIM)* | *(isi peran — silakan lengkapi melalui commit akun GitHub masing-masing)* |
| 5 | *(Anggota 5)* | *(isi NIM)* | *(isi peran — silakan lengkapi melalui commit akun GitHub masing-masing)* |
