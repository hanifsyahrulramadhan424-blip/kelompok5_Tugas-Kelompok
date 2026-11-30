# SofaScore Mobile Scraper & Dashboard

Tools scraping data pertandingan sepak bola dari **aplikasi mobile SofaScore (Android)** menggunakan Python (`uiautomator2` + ADB), dilengkapi database **SQLite** dan **Web Dashboard Flask** dengan fitur autentikasi **Login/Register**.

## Fitur Utama
- **Autentikasi Pengguna**: Register, Login, dan Logout (password terenkripsi dengan `werkzeug.security`).
- **Hybrid Scraping (Aplikasi Mobile + Website)**:
  - **Mode Mobile (Android via `uiautomator2` + ADB)**: Mengambil data langsung dari aplikasi SofaScore di HP Android (otomatis pindah tab *Statistik* & *Lineup*, scroll, dan ekstrak skor, 20+ statistik tim, serta 22 pemain & rating).
  - **Mode Website (URL `sofascore.com` via `Playwright`)**: Cukup tempel URL halaman pertandingan dari `sofascore.com`, browser Chrome/Edge terbuka otomatis dan mengekstrak header pertandingan, statistik, dan rating pemain.
- **Penyimpanan Database**: Semua hasil scraping (Web & Mobile) disimpan ke SQLite (`data/sofascore.db`).
- **Dashboard Visualisasi**: Ringkasan data, tabel pertandingan berlabel sumber (`Mobile`/`Web`), grafik perbandingan statistik Home vs Away (Chart.js), daftar pemain, dan **Export ke CSV**.

## Struktur Folder
```text
sofascore-mobile-scraper/
├── app.py                     # Server Flask & routing dashboard + login
├── requirements.txt           # Daftar library Python
├── README.md                  # Dokumentasi singkat proyek
├── data/
│   └── sofascore.db           # Database SQLite hasil scraping
├── scripts/
│   ├── test_connection.py     # Tes koneksi HP Android & buka SofaScore
│   └── inspect_screen.py      # Dump elemen UI layar HP untuk pemetaan selector
├── src/
│   ├── __init__.py
│   ├── database.py            # Manajemen tabel SQLite & autentikasi user
│   └── scraper.py             # Modul scraping aplikasi mobile SofaScore
└── templates/
    ├── base.html
    ├── login.html
    ├── register.html
    ├── dashboard.html
    └── match_detail.html
```

## Cara Menjalankan

### 1. Persiapan Environment
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Pastikan HP Android Terhubung via USB Debugging
```powershell
adb devices
```
Pastikan status perangkat adalah `device`.

### 3. Tes Koneksi ke HP & Aplikasi SofaScore
```powershell
.\.venv\Scripts\python.exe scripts\test_connection.py
```

### 4. Jalankan Dashboard Web
```powershell
.\.venv\Scripts\python.exe app.py
```
Buka browser ke: `http://127.0.0.1:5000`
- Akun default: username `admin`, password `admin123` (atau daftar akun baru di menu Register).
