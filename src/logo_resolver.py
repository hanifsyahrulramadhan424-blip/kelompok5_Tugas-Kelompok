"""Modul pencari & cache logo otomatis untuk liga dan tim sepak bola.

Strategi resolusi:
1. Cek cache lokal di tabel `entity_logos` (SQLite) dan folder `static/logos/`.
2. Jika tersedia `preferred_url` (misal hasil DOM web scraping SofaScore), unduh & cache ke lokal.
3. Untuk liga populer, gunakan ID turnamen resmi SofaScore (`img.sofascore.com`).
4. Fallback ke API pencarian publik ESPN Soccer (`site.api.espn.com`) dan roster liga ESPN.
5. Jika gagal/offline, kembalikan string kosong agar UI menampilkan monogram crest otomatis.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import time
import unicodedata
from typing import Any
import urllib.parse
import urllib.request

BASE_DIR = Path(__file__).resolve().parent.parent
LOGOS_DIR = BASE_DIR / "static" / "logos"
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

# Mapping liga populer -> unique-tournament ID di SofaScore CDN
KNOWN_LEAGUE_SOFASCORE_IDS: dict[str, int] = {
    "premier league": 17,
    "english premier league": 17,
    "liga inggris": 17,
    "laliga": 8,
    "la liga": 8,
    "liga spanyol": 8,
    "serie a": 23,
    "bundesliga": 35,
    "ligue 1": 34,
    "champions league": 7,
    "uefa champions league": 7,
    "europa league": 679,
    "uefa europa league": 679,
    "europa conference league": 17015,
    "eredivisie": 37,
    "liga portugal": 238,
    "primeira liga": 238,
    "bri liga 1": 1015,
    "liga 1": 1015,
    "liga 1 indonesia": 1015,
    "fa cup": 19,
    "copa del rey": 329,
    "coppa italia": 328,
    "dfb pokal": 217,
    "mls": 242,
    "saudi pro league": 955,
    "world cup": 16,
    "euro": 1,
}

KNOWN_LEAGUE_ALIASES: dict[str, str] = {
    "premier league": "English Premier League",
    "liga inggris": "English Premier League",
    "laliga": "Spanish LALIGA",
    "la liga": "Spanish LALIGA",
    "serie a": "Italian Serie A",
    "bundesliga": "German Bundesliga",
    "ligue 1": "French Ligue 1",
    "champions league": "UEFA Champions League",
    "europa league": "UEFA Europa League",
    "eredivisie": "Dutch Eredivisie",
}

KNOWN_TEAM_ALIASES: dict[str, str] = {
    "man utd": "Manchester United",
    "man united": "Manchester United",
    "man city": "Manchester City",
    "spurs": "Tottenham Hotspur",
    "tottenham": "Tottenham Hotspur",
    "wolves": "Wolverhampton Wanderers",
    "newcastle": "Newcastle United",
    "west ham": "West Ham United",
    "west brom": "West Bromwich Albion",
    "brighton": "Brighton & Hove Albion",
    "bournemouth": "AFC Bournemouth",
    "forest": "Nottingham Forest",
    "nottm forest": "Nottingham Forest",
    "nottingham": "Nottingham Forest",
    "leicester": "Leicester City",
    "ipswich": "Ipswich Town",
    "cardiff": "Cardiff City",
    "coventry": "Coventry City",
    "hull": "Hull City",
    "leeds": "Leeds United",
    "norwich": "Norwich City",
    "oviedo": "Real Oviedo",
    "sheffield utd": "Sheffield United",
    "stoke": "Stoke City",
    "swansea": "Swansea City",
    "celta": "Celta Vigo",
    "athletic club": "Athletic Bilbao",
    "ath bilbao": "Athletic Bilbao",
    "atletico": "Atletico Madrid",
    "atletico madrid": "Atletico Madrid",
    "atltico madrid": "Atletico Madrid",
    "alaves": "Alaves",
    "alavs": "Alaves",
    "leganes": "Leganes",
    "legans": "Leganes",
    "betis": "Real Betis",
    "sociedad": "Real Sociedad",
    "psv": "PSV Eindhoven",
    "psg": "Paris Saint-Germain",
    "inter": "Inter Milan",
    "ac milan": "AC Milan",
    "bayern": "Bayern Munich",
    "dortmund": "Borussia Dortmund",
    "leverkusen": "Bayer Leverkusen",
    "rb leipzig": "RB Leipzig",
}


def clean_entity_name(name: str, entity_type: str = "team") -> str:
    """Membersihkan suffix panjang (mis. tahun/standings di nama liga) dan karakter rusak."""
    text = (name or "").replace("\ufffd", "").strip()
    if entity_type == "league":
        text = re.sub(
            r"\s*(?:20\d{2}/20\d{2}|\d{2}/\d{2})?\s*(?:standings|fixtures|games|table|klasemen|live score).*$",
            "",
            text.split("|")[0],
            flags=re.I,
        ).strip()
    return " ".join(text.split())


def normalize_key(name: str, entity_type: str = "team") -> str:
    """Membuat kunci normalisasi yang stabil untuk cache dan pencocokan alias."""
    cleaned = clean_entity_name(name, entity_type=entity_type)
    ascii_text = unicodedata.normalize("NFKD", cleaned).encode("ascii", "ignore").decode("ascii")
    key = re.sub(r"[^a-z0-9\s]", " ", ascii_text.lower())
    return " ".join(key.split()).strip()


def _slugify(value: str) -> str:
    slug = normalize_key(value)
    return re.sub(r"\s+", "-", slug) or "unknown"


def _download_logo_to_static(
    url: str, entity_type: str, key: str
) -> tuple[str, str]:
    """Mengunduh gambar logo ke `static/logos/<leagues|teams>/` dan mengembalikan (local_web_path, remote_url)."""
    if not url:
        return "", ""
    if url.startswith("http://"):
        url = "https://" + url[len("http://") :]

    if url.startswith("/static/"):
        rel = url.lstrip("/")
        if (BASE_DIR / rel).exists():
            return url, ""
        return "", ""

    folder_name = "leagues" if entity_type == "league" else "teams"
    target_dir = LOGOS_DIR / folder_name
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = _slugify(key)

    for ext in ("png", "svg", "webp", "jpg", "jpeg"):
        existing = target_dir / f"{slug}.{ext}"
        if existing.exists() and existing.stat().st_size > 150:
            return f"/static/logos/{folder_name}/{existing.name}", url

    try:
        req = urllib.request.Request(url, headers=REQUEST_HEADERS)
        with urllib.request.urlopen(req, timeout=8) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            data = resp.read()
        if len(data) < 150 or ("image" not in ctype and not url.lower().endswith((".png", ".svg", ".jpg", ".jpeg", ".webp"))):
            return "", url

        if "svg" in ctype or url.lower().endswith(".svg"):
            ext = "svg"
        elif "jpeg" in ctype or "jpg" in ctype:
            ext = "jpg"
        elif "webp" in ctype:
            ext = "webp"
        else:
            ext = "png"

        target_file = target_dir / f"{slug}.{ext}"
        target_file.write_bytes(data)
        return f"/static/logos/{folder_name}/{target_file.name}", url
    except Exception:
        return "", url


def _fetch_json(url: str, timeout: int = 8) -> dict[str, Any] | None:
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=REQUEST_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
    return None


def _pick_best_espn_item(items: list[dict[str, Any]], query_key: str, want_women: bool = False) -> str:
    """Memilih URL logo terbaik dari hasil pencarian ESPN Soccer."""
    candidates: list[tuple[int, str]] = []
    for item in items:
        if item.get("sport") != "soccer":
            continue
        logos = item.get("logos") or []
        href = ""
        for lg in logos:
            if isinstance(lg, dict) and lg.get("href"):
                href = lg["href"]
                break
        if not href:
            continue

        league_code = (item.get("league") or "").lower()
        display_key = normalize_key(item.get("displayName") or item.get("shortName") or "")
        is_women = ".w." in league_code or "women" in display_key

        score = 0
        if is_women == want_women:
            score += 50
        if display_key == query_key:
            score += 40
        elif query_key in display_key or display_key in query_key:
            score += 20
        elif any(tok in display_key for tok in query_key.split() if len(tok) >= 3):
            score += 10
        if league_code in {"eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "ned.1", "por.1", "uefa.champions"}:
            score += 5
        candidates.append((score, href))

    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    best_url = candidates[0][1]
    return ("https://" + best_url[len("http://") :]) if best_url.startswith("http://") else best_url


def _lookup_remote_logo(name: str, entity_type: str) -> str:
    """Mencari URL logo resmi dari SofaScore CDN (untuk liga) atau ESPN Soccer API."""
    cleaned = clean_entity_name(name, entity_type=entity_type)
    key = normalize_key(cleaned, entity_type=entity_type)
    if not key:
        return ""

    if entity_type == "league":
        sofa_id = KNOWN_LEAGUE_SOFASCORE_IDS.get(key)
        if not sofa_id:
            for alias_key, tid in KNOWN_LEAGUE_SOFASCORE_IDS.items():
                if alias_key in key or key in alias_key:
                    sofa_id = tid
                    break
        if sofa_id:
            return f"https://img.sofascore.com/api/v1/unique-tournament/{sofa_id}/image"

        search_term = KNOWN_LEAGUE_ALIASES.get(key, cleaned)
        for query_str, type_param in ((search_term, "league"), (search_term, "")):
            url = (
                "https://site.api.espn.com/apis/common/v3/search?query="
                + urllib.parse.quote(query_str)
                + "&limit=8"
                + (f"&type={type_param}" if type_param else "")
            )
            data = _fetch_json(url)
            if data and data.get("items"):
                href = _pick_best_espn_item(data["items"], normalize_key(search_term, "league"))
                if href:
                    return href
        return ""

    search_term = KNOWN_TEAM_ALIASES.get(key, cleaned)
    want_women = "women" in key or "femeni" in key or "ladies" in key
    for candidate_q in dict.fromkeys([search_term, cleaned]):
        url = (
            "https://site.api.espn.com/apis/common/v3/search?query="
            + urllib.parse.quote(candidate_q)
            + "&limit=8&type=team"
        )
        data = _fetch_json(url)
        if data and data.get("items"):
            href = _pick_best_espn_item(
                data["items"], normalize_key(candidate_q), want_women=want_women
            )
            if href:
                return href
    return ""


def resolve_logo(
    conn: sqlite3.Connection,
    name: str,
    entity_type: str = "team",
    preferred_url: str = "",
    allow_remote: bool = True,
) -> str:
    """Mengembalikan path/URL logo terbaik untuk liga atau tim dan menyimpannya ke cache `entity_logos`."""
    cleaned = clean_entity_name(name, entity_type=entity_type)
    key = normalize_key(cleaned, entity_type=entity_type)
    if not key or cleaned in {"-", "Unknown League", "Unknown Home", "Unknown Away"}:
        return ""

    cached = conn.execute(
        "SELECT logo_path, remote_url FROM entity_logos WHERE entity_type = ? AND normalized_key = ?",
        (entity_type, key),
    ).fetchone()

    if cached:
        cached_path = cached["logo_path"] or ""
        cached_remote = cached["remote_url"] or ""
        if cached_path and (BASE_DIR / cached_path.lstrip("/")).exists():
            return cached_path
        if preferred_url and preferred_url != cached_remote:
            local_path, remote = _download_logo_to_static(preferred_url, entity_type, key)
            best = local_path or remote
            if best:
                conn.execute(
                    """
                    UPDATE entity_logos
                    SET logo_path = ?, remote_url = ?, updated_at = ?
                    WHERE entity_type = ? AND normalized_key = ?
                    """,
                    (
                        local_path,
                        remote,
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        entity_type,
                        key,
                    ),
                )
                return best
        if cached_remote:
            if allow_remote:
                local_path, remote = _download_logo_to_static(cached_remote, entity_type, key)
                if local_path:
                    conn.execute(
                        "UPDATE entity_logos SET logo_path = ? WHERE entity_type = ? AND normalized_key = ?",
                        (local_path, entity_type, key),
                    )
                    return local_path
            return cached_remote
        if not preferred_url:
            return ""

    source_url = preferred_url.strip() if preferred_url else ""
    if not source_url and allow_remote:
        source_url = _lookup_remote_logo(cleaned, entity_type=entity_type)

    if not source_url:
        return ""

    local_path, remote_url = _download_logo_to_static(source_url, entity_type, key)
    best = local_path or remote_url
    if best:
        conn.execute(
            """
            INSERT INTO entity_logos (entity_type, normalized_key, display_name, logo_path, remote_url, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_type, normalized_key) DO UPDATE SET
                display_name = excluded.display_name,
                logo_path = CASE WHEN excluded.logo_path != '' THEN excluded.logo_path ELSE entity_logos.logo_path END,
                remote_url = CASE WHEN excluded.remote_url != '' THEN excluded.remote_url ELSE entity_logos.remote_url END,
                updated_at = excluded.updated_at
            """,
            (
                entity_type,
                key,
                cleaned,
                local_path,
                remote_url,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
    return best


def prefetch_missing_logos(conn: sqlite3.Connection, items: list[tuple[str, str]]) -> None:
    """Mengambil dan menyimpan logo secara paralel untuk daftar (entity_type, name) yang belum ada di cache."""
    unique_pending: dict[tuple[str, str], str] = {}
    for entity_type, raw_name in items:
        cleaned = clean_entity_name(raw_name, entity_type=entity_type)
        key = normalize_key(cleaned, entity_type=entity_type)
        if not key or cleaned in {"-", "Unknown League", "Unknown Home", "Unknown Away"}:
            continue
        if (entity_type, key) in unique_pending:
            continue
        cached = conn.execute(
            "SELECT logo_path, remote_url FROM entity_logos WHERE entity_type = ? AND normalized_key = ?",
            (entity_type, key),
        ).fetchone()
        if cached:
            c_path = cached["logo_path"] or ""
            if c_path and (BASE_DIR / c_path.lstrip("/")).exists():
                continue
        unique_pending[(entity_type, key)] = cleaned

    if not unique_pending:
        return

    def _worker(task: tuple[tuple[str, str], str]) -> tuple[str, str, str, str, str]:
        (etype, k), display = task
        remote = _lookup_remote_logo(display, entity_type=etype)
        if not remote:
            return etype, k, display, "", ""
        local_p, remote_u = _download_logo_to_static(remote, etype, k)
        return etype, k, display, local_p, remote_u

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with ThreadPoolExecutor(max_workers=8) as pool:
        for etype, k, display, local_p, remote_u in pool.map(_worker, unique_pending.items()):
            if local_p or remote_u:
                conn.execute(
                    """
                    INSERT INTO entity_logos (entity_type, normalized_key, display_name, logo_path, remote_url, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(entity_type, normalized_key) DO UPDATE SET
                        display_name = excluded.display_name,
                        logo_path = CASE WHEN excluded.logo_path != '' THEN excluded.logo_path ELSE entity_logos.logo_path END,
                        remote_url = CASE WHEN excluded.remote_url != '' THEN excluded.remote_url ELSE entity_logos.remote_url END,
                        updated_at = excluded.updated_at
                    """,
                    (etype, k, display, local_p, remote_u, now_str),
                )

