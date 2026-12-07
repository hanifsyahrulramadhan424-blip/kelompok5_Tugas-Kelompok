r"""Skrip pengujian otomatis (end-to-end smoke test) untuk SofaScore Scraper & Dashboard.

Cara menjalankan:
    .\.venv\Scripts\python.exe scripts\verify_app.py
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app as flask_app_module
from src.database import get_all_leagues, get_all_matches


def run_checks() -> None:
    app = flask_app_module.app
    app.config["TESTING"] = True
    client = app.test_client()
    passed = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal passed
        if not condition:
            raise AssertionError(f"GAGAL [{label}] {detail}")
        passed += 1
        print(f"[PASS] {label}" + (f" ({detail})" if detail else ""))

    # 1. Healthcheck (tanpa login)
    r = client.get("/health")
    check("Healthcheck /health", r.status_code == 200 and r.get_json() == {"status": "ok"})

    # 2. Proteksi halaman dashboard sebelum login
    r = client.get("/")
    check("Proteksi @login_required", r.status_code == 302 and "/login" in (r.headers.get("Location") or ""))

    # 3. Login gagal dengan password salah
    r = client.post("/login", data={"username": "admin", "password": "salah-password"}, follow_redirects=True)
    check("Tolak password salah", r.status_code == 200 and b"Username atau password salah" in r.data)

    # 4. Login sukses akun default admin
    r = client.post("/login", data={"username": "admin", "password": "admin123"}, follow_redirects=True)
    check("Login admin & render Dashboard", r.status_code == 200 and b"Scraping Studio" in r.data)
    check("Widget Hall of Fame tampil", b"Top 5 Rating Tertinggi" in r.data and b"Top 5 Pencetak Gol" in r.data)

    # 5. Detail Liga
    leagues = get_all_leagues()
    if leagues:
        lid = leagues[0]["id"]
        rl = client.get(f"/league/{lid}")
        check("Render Detail Liga", rl.status_code == 200 and f"league_id={lid}".encode() in rl.data, f"liga #{lid}")

        # Export CSV global vs filter per liga
        eg = client.get("/export/league_standings")
        ef = client.get(f"/export/league_standings?league_id={lid}")
        rows_global = len(eg.data.decode("utf-8-sig").splitlines()) - 1
        rows_filtered = len(ef.data.decode("utf-8-sig").splitlines()) - 1
        check(
            "Export CSV UTF-8 BOM & filter league_id",
            eg.status_code == 200
            and ef.status_code == 200
            and ef.data.startswith(b"\xef\xbb\xbf")
            and rows_filtered <= rows_global,
            f"filter={rows_filtered} baris vs global={rows_global} baris",
        )

    # 6. Detail Pertandingan
    matches = get_all_matches()
    if matches:
        mid = matches[0]["id"]
        rm = client.get(f"/match/{mid}")
        check("Render Detail Pertandingan", rm.status_code == 200 and f"match_id={mid}".encode() in rm.data, f"match #{mid}")

        em = client.get(f"/export/match_stats?match_id={mid}")
        check("Export CSV filter match_id", em.status_code == 200 and em.data.startswith(b"\xef\xbb\xbf"))

    # 7. Tolak tabel export tidak valid
    r_bad = client.get("/export/tabel_tidak_ada")
    check("Validasi whitelist tabel export", r_bad.status_code == 302)

    # 8. API Device Status
    r_dev = client.get("/api/device-status")
    dev_json = r_dev.get_json() or {}
    check("API /api/device-status", r_dev.status_code == 200 and "connected" in dev_json)

    # 9. Export Excel Multi-Sheet (jika route tersedia)
    if "/export-excel" in {rule.rule for rule in app.url_map.iter_rules()}:
        rx = client.get("/export-excel")
        check(
            "Export Excel Multi-Sheet (.xlsx)",
            rx.status_code == 200 and rx.data.startswith(b"PK"),
            f"{len(rx.data)} bytes",
        )

    print(f"\nSEMUA PENGUJIAN LULUS ({passed}/{passed} checks OK)!")


if __name__ == "__main__":
    run_checks()
