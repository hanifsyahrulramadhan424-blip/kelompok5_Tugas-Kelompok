# SofaScore Hybrid Scraper & Dashboard — Kelompok 5

Aplikasi **Data Scraping Hybrid (Aplikasi Mobile Android + Website)** untuk mengumpulkan statistik sepak bola dari **SofaScore**, menyimpannya ke database **SQLite**, dan menampilkannya dalam **Web Dashboard Flask** interaktif yang dilengkapi sistem **Login & Register**.

- **Dashboard Publik (Railway):** https://kelompok5tugas-kelompok-production.up.railway.app
- **Akun Demo Default:** username `admin` | password `admin123` *(atau buat akun baru lewat menu Register)*

---

## Fitur Utama

1. **Autentikasi Pengguna (Login & Register)**
   - Registrasi akun baru, Login, dan Logout menggunakan Flask session dengan hashing password (`werkzeug.security`).
   - Proteksi rute `@login_required` untuk seluruh halaman dashboard, scraping, dan export.

2. **Scraping Mode Aplikasi Mobile Android (`uiautomator2` + ADB)**
   - **Layar Pertandingan Aktif / Cari Otomatis**: Mengambil skor, tanggal, turnamen, 20+ statistik pertandingan (tab *Statistik*), serta daftar pemain dan rating Home/Away (tab *Lineup*).
   - **Scraping Liga / Turnamen Lengkap**:
     - **Klasemen Lengkap** (20 tim: `Pos, Tim, P, W, D, L, Gol, DIFF, PTS`).
     - **Top 3 Pemain (5 Kategori)**: *Pemain Terbaik Musim Ini (Rating)*, *Top Scorer (Gol)*, *Top Assist*, *Gol Penalti*, dan *Gol Tendangan Bebas*.
     - **Batch Pertandingan Detail (0–5 laga selesai / FT)** lengkap dengan **Filter Nama Tim** (mendukung alias seperti `Man United` ↔ `Man Utd`).

3. **Scraping Mode Website (`Playwright`)**
   - Mendukung scraping langsung dari **URL Pertandingan** maupun **URL Liga/Turnamen** `sofascore.com` (Chrome/Edge di desktop lokal, otomatis beralih ke **Headless Chromium** saat berjalan di cloud Railway).
   - Mengekstrak informasi negara/liga, klasemen, top pemain, skor, statistik tim, dan rating pemain.

4. **Dashboard Visualisasi, Hall of Fame, & Analitik**
   - **Widget Hall of Fame**: Menampilkan otomatis **Top 5 Rating Tertinggi (Semua Pertandingan)** dan **Top 5 Pencetak Gol (Lintas Liga)** yang langsung dapat diklik menuju halaman detailnya.
   - **Filter & Sortir Inline**: Filter berdasarkan sumber (`Semua / Mobile / Web`), pengurutan abjad (`A → Z / Z → A / Terbaru`), pencarian teks langsung, serta penomoran baris dinamis (`1, 2, 3, ...`).
   - **Halaman Detail Liga**: Kartu MVP, 4 kartu Top 3 pemain, grafik batang Poin Klasemen (Chart.js), tabel klasemen dengan pencarian tim, dan daftar pertandingan detail terkait.
   - **Halaman Detail Pertandingan**: Scoreboard, grafik perbandingan statistik Home vs Away (Chart.js), pencarian statistik, sorotan otomatis **Man of the Match (MOTM)**, perbandingan rata-rata rating Home vs Away, serta filter tim (`Semua/Home/Away`), pencarian nama, dan sortir rating pemain.
   - **Export CSV Siap Excel**: Menggunakan encoding **UTF-8 BOM** agar karakter aksen (`é, á, í, ñ`) terbaca rapi dan mencegah nilai pecahan (mis. `8/8`, `24/25`) otomatis berubah menjadi tanggal di Excel. Mendukung export **keseluruhan** dari Dashboard maupun **spesifik per liga / per pertandingan** dari halaman detail.

5. **Deploy Cloud Publik & Kolaborasi GitHub**
   - Siap deploy otomatis ke **Railway** menggunakan **Docker + Gunicorn + Persistent Volume** (`/data/sofascore.db`) dengan endpoint healthcheck `/health`.
   - Dilengkapi skrip bantu sinkronisasi (`sync_github.bat`, `start_auto_sync.bat`, `stop_auto_sync.bat`) untuk kolaborasi tim.

---

## Struktur Proyek

```text
sofascore-scraper/
├── app.py                        # Server Flask, autentikasi, routing dashboard, MOTM, & export CSV
├── Dockerfile                    # Image Docker (Python 3.11 + Playwright Chromium + Gunicorn)
├── railway.json                  # Konfigurasi deploy & healthcheck Railway
├── .dockerignore                 # Daftar pengecualian build Docker
├── requirements.txt              # Daftar dependensi Python (termasuk gunicorn)
├── README.md                     # Dokumentasi utama proyek
├── start_dashboard.bat           # Launcher praktis menjalankan Flask Dashboard lokal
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
│   ├── database.py               # Manajemen skema SQLite, autentikasi, CRUD, & Hall of Fame
│   ├── scraper.py                # Modul scraping aplikasi mobile SofaScore Android (uiautomator2)
│   └── web_scraper.py            # Modul scraping website sofascore.com (Playwright Desktop & Headless)
├── static/
│   └── img/
│       └── sofascore-logo.jpg    # Aset logo dashboard
└── templates/
    ├── base.html                 # Layout dasar & navbar
    ├── login.html                # Halaman login
    ├── register.html             # Halaman registrasi akun
    ├── dashboard.html            # Dashboard utama, studio scraping, Hall of Fame, filter & tabel
    ├── league_detail.html        # Detail liga (MVP, Top 3 pemain, grafik & tabel klasemen)
    └── match_detail.html         # Detail laga (scoreboard, grafik statistik, MOTM, rating pemain)
```

---

## Persyaratan Sistem

- **Python 3.10+** (disarankan Python 3.11)
- **Google Chrome** atau **Microsoft Edge** (untuk mode Website Scraping lokal via Playwright)
- **Android Platform Tools (`adb`)** dan HP Android dengan **USB Debugging** aktif + aplikasi **SofaScore** terpasang (khusus mode Mobile Scraping)

---

## Cara Instalasi & Menjalankan Lokal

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
- **URL Lokal:** `http://127.0.0.1:5000`
- **URL Publik (Railway):** https://kelompok5tugas-kelompok-production.up.railway.app
- **Akun Default:** username `admin` | password `admin123` (atau daftar akun baru di menu **Register**).

---

## Anggota Kelompok 5

| No | Nama | NIM | Peran / Kontribusi |
| :-: | :--- | :--- | :--- |
| 1 | Hanif Syahrul | *(isi NIM)* | Backend Flask, Mobile & Web Scraper, Database SQLite, Export CSV, Filter Dashboard, MOTM, & Deploy Railway |
| 2 | Afiq Purwantoro | *(isi NIM)* | Desain UI/UX Dashboard & Template Modern, Aset Visual, & Skrip Auto-Sync GitHub |
| 3 | Salsabila Luthfia (`alsluthfia`) | *(isi NIM)* | Pengembangan Widget Hall of Fame (*Top 5 Rating Tertinggi* & *Top 5 Pencetak Gol*) di Dashboard |
| 4 | *(Anggota 4)* | *(isi NIM)* | *(isi peran — silakan lengkapi melalui commit akun GitHub masing-masing)* |
| 5 | *(Anggota 5)* | *(isi NIM)* | *(isi peran — silakan lengkapi melalui commit akun GitHub masing-masing)* |
