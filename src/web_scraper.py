"""Modul scraping website SofaScore (sofascore.com) menggunakan Playwright (DOM scraping).

Cara kerja:
1. Membuka URL pertandingan sofascore.com di browser Chrome/Edge secara normal.
2. Mengecek apakah halaman memuat data pertandingan (jika muncul CAPTCHA/verifikasi, berhenti dengan pesan jelas).
3. Mengekstrak Metadata Pertandingan (JSON-LD + DOM header), Tab Statistik, dan Tab Lineup/Rating.
"""

from datetime import datetime
import json
import os
import re
import sys
import time
from typing import Any
from urllib.parse import urlparse

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


RATING_RE = re.compile(r"^(?:10\.0|[1-9]\.\d)$")
STAT_VAL_RE = re.compile(r"^\d+(?:[.,]\d+)?%?(?:\s*\(\d+%?\))?(?:\s*/\s*\d+)?$")


def _is_headless_mode() -> bool:
    """Aktifkan headless otomatis saat berjalan di Railway/Docker/Linux tanpa display."""
    env_flag = os.environ.get("HEADLESS_BROWSER", "").strip().lower()
    if env_flag in {"1", "true", "yes"}:
        return True
    if env_flag in {"0", "false", "no"}:
        return False
    if os.environ.get("RAILWAY_ENVIRONMENT"):
        return True
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        return True
    return False


def check_web_scraper_ready() -> dict[str, Any]:
    """Mengecek apakah library Playwright siap digunakan."""
    if sync_playwright is None:
        return {"ready": False, "message": "Library playwright belum terpasang."}
    if _is_headless_mode():
        return {"ready": True, "message": "Playwright siap (Cloud Headless Chromium)"}
    return {"ready": True, "message": "Playwright siap (Chrome/Edge)"}


def _launch_browser(p):
    """Membuka browser memakai Chromium headless di server cloud, atau Chrome/Edge di desktop lokal."""
    if _is_headless_mode():
        return p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )

    for channel in ("chrome", "msedge", None):
        try:
            if channel:
                return p.chromium.launch(channel=channel, headless=False)
            return p.chromium.launch(headless=False)
        except Exception:
            continue
    raise RuntimeError(
        "Browser Chrome/Edge/Chromium tidak ditemukan. "
        "Pastikan Google Chrome atau Microsoft Edge terpasang, atau jalankan 'playwright install chromium'."
    )


def _extract_json_ld(page) -> dict[str, Any]:
    """Membaca metadata publik Schema.org (SportsEvent) dari tag <script type='application/ld+json'>."""
    scripts = page.locator("script[type='application/ld+json']").all_inner_texts()
    for raw in scripts:
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        items = obj if isinstance(obj, list) else [obj]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "SportsEvent":
                return item
    return {}


def _detect_challenge(page) -> bool:
    """Mendeteksi jika halaman menampilkan CAPTCHA / verifikasi manusia."""
    title = (page.title() or "").lower()
    if any(k in title for k in ["just a moment", "attention required", "verify you are human", "access denied"]):
        return True
    body_snippet = (page.locator("body").inner_text(timeout=3000) or "")[:500].lower()
    if any(k in body_snippet for k in ["verify you are human", "checking your browser", "captcha"]):
        return True
    return False


def _dismiss_cookie_banner(page) -> None:
    """Menutup banner persetujuan cookie standar jika muncul."""
    for label in ("Consent", "Accept all", "Agree", "Setuju", "Terima semua"):
        try:
            btn = page.get_by_role("button", name=re.compile(f"^{re.escape(label)}$", re.I))
            if btn.count() > 0 and btn.first.is_visible(timeout=800):
                btn.first.click()
                time.sleep(0.6)
                return
        except Exception:
            continue


def _extract_header_from_dom(page, ld_data: dict[str, Any]) -> dict[str, str]:
    """Mengekstrak turnamen, tanggal, nama tim Home/Away, skor, dan status dari halaman web."""
    home_team = ""
    away_team = ""
    tournament = "-"
    match_date = "-"
    home_score = "-"
    away_score = "-"
    status = "FT"

    if ld_data:
        home_obj = ld_data.get("homeTeam") or {}
        away_obj = ld_data.get("awayTeam") or {}
        if isinstance(home_obj, dict):
            home_team = home_obj.get("name", "")
        if isinstance(away_obj, dict):
            away_team = away_obj.get("name", "")
        start_date = ld_data.get("startDate", "")
        if start_date:
            try:
                dt = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
                match_date = dt.strftime("%d/%m/%Y %H:%M")
            except Exception:
                match_date = start_date
        event_name = ld_data.get("name", "")
        if (not home_team or not away_team) and " - " in event_name:
            parts = event_name.split(" - ", 1)
            home_team = home_team or parts[0].strip()
            away_team = away_team or parts[1].strip()

    # Baca breadcrumb turnamen & skor yang tampil di DOM
    dom_info = page.evaluate(
        """() => {
            const crumbs = Array.from(document.querySelectorAll('ol li a, [aria-label*="breadcrumb" i] a'))
                .map(a => (a.innerText || '').trim())
                .filter(t => t && !['scores', 'news', 'fantasy', 'torneo'].includes(t.toLowerCase()));
            const h1 = document.querySelector('h1') ? document.querySelector('h1').innerText.trim() : '';
            const title = document.title || '';

            // Cari skor besar di bagian atas halaman (HANYA tanda '-', BUKAN ':' yang merupakan jam kick-off)
            let scoreText = '';
            const spans = Array.from(document.querySelectorAll('span, div, bdi'))
                .filter(el => el.children.length === 0 && el.getBoundingClientRect().top < 600 && el.getBoundingClientRect().top > 40);
            const texts = spans.map(el => ({
                t: (el.innerText || '').trim(),
                rect: el.getBoundingClientRect(),
                fs: parseFloat(getComputedStyle(el).fontSize) || 0
            })).filter(x => x.t.length > 0 && x.t.length <= 20);

            // Prioritas 1: tanda '-' berukuran besar dengan dua angka skor sejajar kiri & kanan
            const dashes = texts.filter(x => x.t === '-' || x.t === '–' || x.t === '—').sort((a, b) => b.fs - a.fs);
            for (const dash of dashes) {
                const sameRow = texts.filter(x =>
                    Math.abs(x.rect.top - dash.rect.top) < 28
                    && Math.abs(x.rect.left - dash.rect.left) < 220
                    && /^\\d{1,2}$/.test(x.t)
                    && x.fs >= 16
                ).sort((a, b) => a.rect.left - b.rect.left);
                if (sameRow.length >= 2) {
                    scoreText = String(parseInt(sameRow[0].t, 10)) + ' - ' + String(parseInt(sameRow[sameRow.length - 1].t, 10));
                    break;
                }
            }

            // Prioritas 2: teks gabungan seperti "4 - 2" pada leaf node
            if (!scoreText) {
                for (const item of texts) {
                    if (/^\\d{1,2}\\s*[-–—]\\s*\\d{1,2}$/.test(item.t)) {
                        const p = item.t.split(/\\s*[-–—]\\s*/);
                        scoreText = String(parseInt(p[0], 10)) + ' - ' + String(parseInt(p[1], 10));
                        break;
                    }
                }
            }

            // Prioritas 3: container skor kecil (<= 5 child) berisi pola "2 - 4" atau "2\\n-\\n4" dengan font besar
            if (!scoreText) {
                const containers = Array.from(document.querySelectorAll('div, span'))
                    .filter(el => el.children.length >= 1 && el.children.length <= 5 && el.getBoundingClientRect().top < 580 && el.getBoundingClientRect().top > 40);
                for (const el of containers) {
                    const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim();
                    const m = txt.match(/^(\\d{1,2})\\s*[-–—]\\s*(\\d{1,2})$/);
                    if (m) {
                        const fs = parseFloat(getComputedStyle(el).fontSize) || 0;
                        if (fs >= 16 || el.querySelector('span')) {
                            scoreText = String(parseInt(m[1], 10)) + ' - ' + String(parseInt(m[2], 10));
                            break;
                        }
                    }
                }
            }

            const headerTeamImgs = Array.from(document.querySelectorAll('a[href*="/team/"]'))
                .filter(a => a.getBoundingClientRect().top < 420 && a.getBoundingClientRect().top > 40)
                .map(a => {
                    const img = a.querySelector('img');
                    if (img && img.src) return img.src;
                    const m = (a.href || '').match(/\\/team\\/[^/]+\\/(\\d+)/);
                    return m ? `https://img.sofascore.com/api/v1/team/${m[1]}/image` : '';
                })
                .filter(Boolean);
            const uniqueTeamLogos = [...new Set(headerTeamImgs)];
            const tourImg = document.querySelector('img[src*="unique-tournament/"]');
            let tourLogo = tourImg ? tourImg.src : '';
            if (!tourLogo) {
                const tourLink = Array.from(document.querySelectorAll('a[href*="/tournament/"]'))
                    .find(a => /\\/(\\d+)(?:#|$)/.test(a.href || ''));
                const mt = tourLink ? tourLink.href.match(/\\/(\\d+)(?:#|$)/) : null;
                if (mt) tourLogo = `https://img.sofascore.com/api/v1/unique-tournament/${mt[1]}/image`;
            }

            return {
                crumbs,
                h1,
                title,
                scoreText,
                homeLogo: uniqueTeamLogos[0] || '',
                awayLogo: uniqueTeamLogos[1] || '',
                tourLogo,
            };
        }"""
    )

    crumbs = dom_info.get("crumbs") or []
    if len(crumbs) >= 3:
        tournament = crumbs[2]
    elif len(crumbs) >= 2:
        tournament = crumbs[-1]

    if (not home_team or not away_team) and dom_info.get("title"):
        # Contoh title: "Aston Villa - Newcastle United live score, H2H..."
        clean_title = dom_info["title"].split("live score")[0].split("skor langsung")[0].split("|")[0].strip()
        if " - " in clean_title:
            p0, p1 = clean_title.split(" - ", 1)
            home_team = home_team or p0.strip()
            away_team = away_team or p1.strip()
        elif " vs " in clean_title.lower():
            parts = re.split(r"\s+vs\s+", clean_title, flags=re.I)
            if len(parts) == 2:
                home_team = home_team or parts[0].strip()
                away_team = away_team or parts[1].strip()

    score_text = dom_info.get("scoreText", "")
    if score_text:
        sp = re.split(r"\s*[-:]\s*", score_text)
        if len(sp) == 2:
            home_score, away_score = sp[0].strip(), sp[1].strip()

    return {
        "tournament": tournament,
        "tournament_logo": dom_info.get("tourLogo", ""),
        "match_date": match_date,
        "home_team": home_team or "Unknown Home",
        "away_team": away_team or "Unknown Away",
        "home_logo": dom_info.get("homeLogo", ""),
        "away_logo": dom_info.get("awayLogo", ""),
        "home_score": home_score,
        "away_score": away_score,
        "status": status,
    }


def _click_tab_web(page, names: list[str]) -> bool:
    """Mengetuk tab pada halaman pertandingan/liga web SofaScore (prioritas role='tab')."""
    for name in names:
        try:
            tab = page.get_by_role("tab", name=re.compile(f"^{re.escape(name)}$", re.I))
            if tab.count() > 0 and tab.first.is_visible(timeout=1200):
                tab.first.click()
                time.sleep(1.8)
                return True
        except Exception:
            pass

    hash_map = {
        "lineups": "tab:lineups",
        "lineup": "tab:lineups",
        "statistics": "tab:statistics",
        "statistik": "tab:statistics",
        "stats": "tab:statistics",
        "matches": "tab:matches",
        "standings": "tab:standings",
    }
    for name in names:
        slug = hash_map.get(name.lower())
        if slug:
            try:
                lnk = page.locator(f"a[href*='{slug}']")
                if lnk.count() > 0 and lnk.first.is_visible(timeout=1000):
                    lnk.first.click()
                    time.sleep(2.0)
                    return True
            except Exception:
                pass

    for name in names:
        try:
            btn = page.locator("a, button, div[role='tab'], h2").filter(
                has_text=re.compile(f"^{re.escape(name)}$", re.I)
            )
            if btn.count() > 0 and btn.first.is_visible(timeout=1200):
                btn.first.click()
                time.sleep(1.8)
                return True
        except Exception:
            pass
    return False


def _extract_stats_from_dom(page) -> list[dict[str, str]]:
    """Mengekstrak baris statistik berpola [Home Value] [Stat Name] [Away Value] dari DOM web."""
    rows = page.evaluate(
        """() => {
            const results = [];
            const seen = new Set();
            const valRe = /^\\d+(?:[.,]\\d+)?%?(?:\\s*\\(\\d+%?\\))?(?:\\s*\\/\\s*\\d+)?$/;

            // Cari container baris yang memiliki tepat 3 leaf text sejajar secara horizontal
            const candidates = Array.from(document.querySelectorAll('div'));
            for (const div of candidates) {
                const rect = div.getBoundingClientRect();
                if (rect.height < 18 || rect.height > 90 || rect.width < 220) continue;

                const leaves = Array.from(div.querySelectorAll('span, bdi, div, p'))
                    .filter(el => el.children.length === 0)
                    .map(el => ({ t: (el.innerText || '').trim(), r: el.getBoundingClientRect() }))
                    .filter(x => x.t.length > 0 && x.r.width > 0 && x.r.height > 0);

                // Dedup teks pada koordinat yang sama
                const uniq = [];
                for (const lf of leaves) {
                    if (!uniq.some(u => Math.abs(u.r.left - lf.r.left) < 4 && Math.abs(u.r.top - lf.r.top) < 4 && u.t === lf.t)) {
                        uniq.push(lf);
                    }
                }
                if (uniq.length !== 3) continue;

                uniq.sort((a, b) => a.r.left - b.r.left);
                const [left, mid, right] = uniq;
                if (Math.abs(left.r.top - right.r.top) > 18) continue;
                if (!valRe.test(left.t) || !valRe.test(right.t)) continue;
                if (/^\\d+$/.test(mid.t) || mid.t.length < 3 || mid.t.length > 60) continue;

                const key = mid.t.toLowerCase();
                if (!seen.has(key)) {
                    seen.add(key);
                    results.push({ stat_name: mid.t, home_value: left.t, away_value: right.t });
                }
            }
            return results;
        }"""
    )
    return rows or []


def _extract_players_from_dom(page, home_team: str = "", away_team: str = "") -> list[dict[str, str]]:
    """Mengekstrak nama pemain dan rating (mis. 7.4) dari tab Lineups pada halaman web."""
    players = page.evaluate(
        """({ homeTeam, awayTeam }) => {
            const ratingRe = /^(?:10\\.0|[1-9]\\.\\d)$/;
            const ignoreRe = /^(?:rating(?:\\s+\\d+\\.\\d+)?|\\d{1,2}|\\d{1,2}'|c|\\(c\\)|g|d|m|f|gk|def|mid|fwd|sub|out|in|vs|ft|ht)$/i;
            const teamSet = new Set([homeTeam, awayTeam].map(s => (s || '').trim().toLowerCase()).filter(Boolean));
            const results = [];
            const seen = new Set();

            // Cari setiap badge rating (mis. 8.1) lalu naik ke container kartu pemainnya
            const ratingEls = Array.from(document.querySelectorAll('span, div'))
                .filter(el => el.children.length === 0 && ratingRe.test((el.textContent || '').trim()));

            for (const rEl of ratingEls) {
                const rating = (rEl.textContent || '').trim();
                let cur = rEl;
                let foundName = '';

                for (let depth = 0; depth < 7 && cur.parentElement; depth++) {
                    cur = cur.parentElement;
                    const childRatings = Array.from(cur.querySelectorAll('span, div'))
                        .filter(e => e.children.length === 0 && ratingRe.test((e.textContent || '').trim()));
                    if (childRatings.length > 2) break;

                    const leafTexts = Array.from(cur.querySelectorAll('span, div, a, bdi, p'))
                        .filter(e => e.children.length === 0)
                        .map(e => (e.textContent || '').replace(/\\u00a0/g, ' ').replace(/^(?:Out|In):\\s*/i, '').trim())
                        .filter(t => t.length >= 3 && t.length <= 35 && !ratingRe.test(t) && !ignoreRe.test(t) && !/^rating\\s+/i.test(t) && !teamSet.has(t.toLowerCase()) && /[a-zA-Z]{2,}/.test(t));

                    if (leafTexts.length > 0) {
                        foundName = leafTexts[leafTexts.length - 1];
                        break;
                    }
                }

                if (foundName) {
                    const key = foundName.toLowerCase();
                    if (!seen.has(key)) {
                        seen.add(key);
                        const rect = rEl.getBoundingClientRect();
                        results.push({
                            team_side: rect.left > 0 && rect.left < (window.innerWidth / 2) ? 'Home' : 'Away',
                            player_name: foundName,
                            rating: rating,
                            info: ''
                        });
                    }
                }
            }

            if (results.length >= 2 && (results.every(p => p.team_side === 'Away') || results.every(p => p.team_side === 'Home'))) {
                const split = results.length >= 22 ? 11 : Math.ceil(results.length / 2);
                results.forEach((p, idx) => { p.team_side = idx < split ? 'Home' : 'Away'; });
            }
            return results;
        }""",
        {"homeTeam": home_team, "awayTeam": away_team},
    )
    return players or []


def _scrape_match_on_page(page, url: str, source_mode: str = "web_url") -> dict[str, Any]:
    """Helper internal: mengekstrak 1 halaman pertandingan pada objek Playwright page yang sudah terbuka."""
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(3.5)

    _dismiss_cookie_banner(page)

    if _detect_challenge(page):
        raise RuntimeError(
            "Website SofaScore menampilkan verifikasi keamanan / CAPTCHA. "
            "Silakan gunakan Mode HP Android (Mobile App) yang bebas CAPTCHA, atau coba lagi nanti."
        )

    ld_data = _extract_json_ld(page)
    header = _extract_header_from_dom(page, ld_data)

    # Klik tab Statistik / Statistics dan scroll untuk memuat seluruh statistik
    stats: list[dict[str, str]] = []
    if _click_tab_web(page, ["Statistics", "Statistik", "Stats"]):
        time.sleep(1.5)
        for _ in range(3):
            page.mouse.wheel(0, 600)
            time.sleep(0.6)
        stats = _extract_stats_from_dom(page)

    # Fallback jika tab belum berpindah: arahkan langsung ke hash ",tab:statistics"
    if not stats and "#id:" in url:
        base_hash = url.split(",tab:")[0]
        page.goto(f"{base_hash},tab:statistics", wait_until="domcontentloaded", timeout=45000)
        time.sleep(3.0)
        for _ in range(3):
            page.mouse.wheel(0, 600)
            time.sleep(0.5)
        stats = _extract_stats_from_dom(page)

    page.evaluate("window.scrollTo(0, 0)")
    time.sleep(0.5)

    # Klik tab Lineups / Lineup untuk mengambil daftar pemain & rating
    players: list[dict[str, str]] = []
    if _click_tab_web(page, ["Lineups", "Lineup", "Susunan pemain"]):
        for _ in range(2):
            page.mouse.wheel(0, 500)
            time.sleep(0.5)
        players = _extract_players_from_dom(page, header["home_team"], header["away_team"])

    if not players and "#id:" in url:
        base_hash = url.split(",tab:")[0]
        page.goto(f"{base_hash},tab:lineups", wait_until="domcontentloaded", timeout=45000)
        time.sleep(3.0)
        players = _extract_players_from_dom(page, header["home_team"], header["away_team"])

    return {
        **header,
        "source_mode": source_mode,
        "search_query": url,
        "stats": stats,
        "players": players,
    }


def scrape_sofascore_web(url: str) -> dict[str, Any]:
    """Melakukan scraping 1 halaman pertandingan dari URL website sofascore.com."""
    if sync_playwright is None:
        raise RuntimeError("Library playwright belum terpasang. Jalankan: pip install playwright")

    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or "sofascore.com" not in (parsed.netloc or "").lower():
        raise ValueError(
            "URL tidak valid. Masukkan URL halaman pertandingan dari https://www.sofascore.com/..."
        )

    with sync_playwright() as p:
        browser = _launch_browser(p)
        try:
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()
            return _scrape_match_on_page(page, url, source_mode="web_url")
        finally:
            browser.close()


def _extract_league_standings_web(page) -> list[dict[str, Any]]:
    """Mengekstrak tabel klasemen liga dari DOM halaman turnamen sofascore.com."""
    rows = page.evaluate(
        """() => {
            const results = [];
            const seen = new Set();
            const teamLinks = Array.from(document.querySelectorAll('a[href*="/team/"]'));

            for (const link of teamLinks) {
                const text = (link.innerText || '').trim();
                if (!text) continue;
                const parts = text.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                if (parts.length < 4) continue;
                if (!/^\\d{1,2}$/.test(parts[0])) continue;

                const rank = parseInt(parts[0], 10);
                if (rank < 1 || rank > 30 || seen.has(rank)) continue;

                const teamName = parts[1];
                const nums = parts.slice(2).filter(t => /^[+-]?\\d+(?::\\d+)?$/.test(t));
                if (nums.length < 2) continue;

                seen.add(rank);
                const played = nums[0];
                const points = nums[nums.length - 1];
                const mid = nums.slice(1, -1);

                let wins = '-', draws = '-', losses = '-', goals = '-', goalDiff = '-';
                for (const tok of mid) {
                    if (tok.includes(':')) goals = tok;
                    else if (tok.startsWith('+') || tok.startsWith('-')) goalDiff = tok;
                }
                const nonGoal = mid.filter(t => !t.includes(':'));
                if (nonGoal.length >= 4) {
                    wins = nonGoal[0]; draws = nonGoal[1]; losses = nonGoal[2];
                    if (goalDiff === '-') goalDiff = nonGoal[3];
                } else if (nonGoal.length === 3) {
                    wins = nonGoal[0]; draws = nonGoal[1]; losses = nonGoal[2];
                } else if (nonGoal.length === 1 && goalDiff === '-') {
                    goalDiff = nonGoal[0];
                }

                if (goalDiff === '-' && goals.includes(':')) {
                    const [gf, ga] = goals.split(':').map(n => parseInt(n, 10));
                    if (!isNaN(gf) && !isNaN(ga)) {
                        const d = gf - ga;
                        goalDiff = d > 0 ? `+${d}` : `${d}`;
                    }
                }

                const teamImg = link.querySelector('img');
                let logoUrl = (teamImg && teamImg.src) ? teamImg.src : '';
                if (!logoUrl) {
                    const tm = (link.href || '').match(/\\/team\\/[^/]+\\/(\\d+)/);
                    if (tm) logoUrl = `https://img.sofascore.com/api/v1/team/${tm[1]}/image`;
                }

                results.push({
                    rank,
                    team_name: teamName,
                    logo_url: logoUrl,
                    played,
                    wins,
                    draws,
                    losses,
                    goals,
                    goal_diff: goalDiff,
                    points
                });
            }
            return results.sort((a, b) => a.rank - b.rank);
        }"""
    )
    return rows or []


def _extract_league_match_urls_web(page, limit: int, team_filter: str = "") -> list[str]:
    """Mengambil daftar URL pertandingan unik dari bagian utama halaman Liga (mengabaikan footer/iklan)."""
    urls = page.evaluate(
        """(teamFilter) => {
            const norm = (s) => (s || '')
                .normalize('NFKD')
                .replace(/[\\u0300-\\u036f]/g, '')
                .toLowerCase()
                .replace(/\\bmanchester\\b/g, 'man')
                .replace(/\\bunited\\b/g, 'utd')
                .replace(/\\bnottingham\\s+forest\\b/g, 'forest')
                .replace(/[^a-z0-9\\s]/g, ' ')
                .replace(/\\s+/g, ' ')
                .trim();

            const links = Array.from(document.querySelectorAll('a[href*="/match/"]'))
                .filter(a => !a.closest('footer') && !a.closest('header'));
            const unique = [];
            const seen = new Set();
            const kw = norm(teamFilter);
            for (const a of links) {
                const href = a.href;
                if (!href || !href.includes('sofascore.com')) continue;
                const txt = norm(a.innerText);
                const hrefNorm = norm(href.replace(/-/g, ' '));
                if (kw && !txt.includes(kw) && !hrefNorm.includes(kw)) continue;
                if (!seen.has(href)) {
                    seen.add(href);
                    unique.push(href);
                }
            }
            return unique;
        }""",
        team_filter,
    )
    return (urls or [])[:limit]


def _read_top3_from_player_stats_table(page, col_patterns: list[str], category_name: str) -> list[dict[str, Any]]:
    """Mengurutkan kolom tertentu pada tabel 'Player stats' web SofaScore dan mengambil Top 3 pemain."""
    # Cari header kolom yang cocok (th) dan klik untuk mengurutkan descending
    clicked_idx = page.evaluate(
        """(patterns) => {
            const headers = Array.from(document.querySelectorAll('table thead th'));
            // Prioritas 1: cocok persis (mis. 'goals' bukan 'expected goals (xg)')
            for (const pat of patterns) {
                for (let i = 0; i < headers.length; i++) {
                    const txt = (headers[i].innerText || '').trim().toLowerCase();
                    if (txt === pat) {
                        headers[i].click();
                        return i;
                    }
                }
            }
            // Prioritas 2: contains (mis. 'average sofascore...')
            for (const pat of patterns) {
                for (let i = 0; i < headers.length; i++) {
                    const txt = (headers[i].innerText || '').trim().toLowerCase();
                    if (txt.includes(pat) && !txt.includes('expected')) {
                        headers[i].click();
                        return i;
                    }
                }
            }
            return -1;
        }""",
        [p.lower() for p in col_patterns],
    )
    if clicked_idx < 0:
        return []

    time.sleep(1.2)
    rows = page.evaluate(
        """(colIdx) => {
            const out = [];
            const trs = Array.from(document.querySelectorAll('table tbody tr')).slice(0, 5);
            for (const tr of trs) {
                const tds = Array.from(tr.querySelectorAll('td'));
                if (tds.length <= colIdx) continue;
                // Cari nama pemain (biasanya di kolom index 2 atau link /player/)
                const pLink = tr.querySelector('a[href*="/player/"]');
                const playerName = pLink
                    ? (pLink.innerText || '').split('\\n')[0].trim()
                    : (tds[2] ? (tds[2].innerText || '').split('\\n')[0].trim() : '');
                // Cari nama tim (alt gambar logo tim di kolom 1 jika ada)
                const teamImg = tds[1] ? tds[1].querySelector('img') : null;
                const teamName = teamImg && teamImg.alt ? teamImg.alt.trim() : '-';
                const rawVal = (tds[colIdx].innerText || '').replace(/Rating\\s*/i, '').replace(/\\n+/g, ' ').trim();
                if (playerName && rawVal) {
                    out.push({ player_name: playerName, position: teamName, stat_value: rawVal });
                }
            }
            return out;
        }""",
        clicked_idx,
    )
    if not rows:
        return []

    # Jika klik pertama ternyata mengurutkan ascending (nilai baris 1 < baris 2), klik sekali lagi agar descending
    def _to_num(s: str) -> float:
        m = re.search(r"\d+(?:\.\d+)?", s)
        return float(m.group(0)) if m else 0.0

    if len(rows) >= 2 and _to_num(rows[0]["stat_value"]) < _to_num(rows[1]["stat_value"]):
        page.evaluate(
            """(colIdx) => {
                const headers = Array.from(document.querySelectorAll('table thead th'));
                if (headers[colIdx]) headers[colIdx].click();
            }""",
            clicked_idx,
        )
        time.sleep(1.2)
        rows = page.evaluate(
            """(colIdx) => {
                const out = [];
                const trs = Array.from(document.querySelectorAll('table tbody tr')).slice(0, 5);
                for (const tr of trs) {
                    const tds = Array.from(tr.querySelectorAll('td'));
                    if (tds.length <= colIdx) continue;
                    const pLink = tr.querySelector('a[href*="/player/"]');
                    const playerName = pLink
                        ? (pLink.innerText || '').split('\\n')[0].trim()
                        : (tds[2] ? (tds[2].innerText || '').split('\\n')[0].trim() : '');
                    const teamImg = tds[1] ? tds[1].querySelector('img') : null;
                    const teamName = teamImg && teamImg.alt ? teamImg.alt.trim() : '-';
                    const rawVal = (tds[colIdx].innerText || '').replace(/Rating\\s*/i, '').replace(/\\n+/g, ' ').trim();
                    if (playerName && rawVal) {
                        out.push({ player_name: playerName, position: teamName, stat_value: rawVal });
                    }
                }
                return out;
            }""",
            clicked_idx,
        )

    return [
        {
            "category": category_name,
            "rank": idx,
            "player_name": r["player_name"],
            "position": r["position"],
            "stat_value": r["stat_value"],
        }
        for idx, r in enumerate(rows[:3], start=1)
    ]


def _extract_best_players_fallback_web(page) -> list[dict[str, Any]]:
    """Fallback: mengambil Top 3 Pemain Terbaik Musim Ini dari section Player/Team of the Season."""
    rows = page.evaluate(
        """() => {
            const txt = (document.body.innerText || '');
            const lines = txt.split(/\\n+/).map(s => s.trim()).filter(Boolean);
            const found = [];
            const seen = new Set();

            // Cek 'Player of the Season' -> Nama -> Tim -> 'Rating X.XX'
            const potsIdx = lines.findIndex(l => /^player of the season$/i.test(l));
            if (potsIdx >= 0 && potsIdx + 3 < lines.length) {
                const name = lines[potsIdx + 1];
                const team = lines[potsIdx + 2];
                const m = lines[potsIdx + 3].match(/(\\d+\\.\\d+)/);
                if (name && m) {
                    seen.add(name.toLowerCase());
                    found.push({ player_name: name, position: team, stat_value: m[1], score: parseFloat(m[1]) });
                }
            }

            // Tambahkan pemain dari 'Team of the Season' yang punya 'Rating X.XX'
            const totsIdx = lines.findIndex(l => /^team of the season$/i.test(l));
            if (totsIdx >= 0) {
                for (let i = totsIdx + 1; i < Math.min(totsIdx + 40, lines.length - 1); i++) {
                    const m = lines[i + 1].match(/^Rating\\s+(\\d+\\.\\d+)$/i);
                    const name = lines[i];
                    if (m && name && name.length >= 3 && name.length <= 35 && !/rating|season|select/i.test(name)) {
                        const key = name.toLowerCase();
                        // Hindari duplikat singkatan (mis. 'L. Yamal' vs 'Lamine Yamal')
                        const lastWord = key.split(' ').pop();
                        if (!seen.has(key) && ![...seen].some(s => s.endsWith(' ' + lastWord) || s === lastWord)) {
                            seen.add(key);
                            found.push({ player_name: name, position: 'Team of the Season', stat_value: m[1], score: parseFloat(m[1]) });
                        }
                    }
                }
            }

            found.sort((a, b) => b.score - a.score);
            return found.slice(0, 3);
        }"""
    )
    return [
        {
            "category": "Pemain Terbaik Musim Ini (Rating)",
            "rank": idx,
            "player_name": r["player_name"],
            "position": r["position"],
            "stat_value": r["stat_value"],
        }
        for idx, r in enumerate(rows or [], start=1)
    ]


def _extract_league_top_players_web(page) -> list[dict[str, Any]]:
    """Mengekstrak 5 kategori Top 3 Pemain (Pemain Terbaik, Gol, Assist, Penalti, Tendangan Bebas) dari tab Stats web."""
    results: list[dict[str, Any]] = []

    # Ambil fallback Pemain Terbaik dari halaman Overview lebih dulu sebelum pindah tab
    fallback_best = _extract_best_players_fallback_web(page)

    # Klik tab 'Stats' yang terlihat di sebelah tab 'Standings'/'Details' hingga tabel 'Player stats' ter-render
    stats_loaded = False
    for attempt in range(3):
        try:
            page.evaluate("window.scrollTo(0, 0)")
            time.sleep(0.4)

            # Cari tombol/tab 'Stats' yang visible di bar tab utama (sejajar dengan 'Standings' / 'Details')
            clicked_tab = page.evaluate(
                """() => {
                    const candidates = Array.from(document.querySelectorAll('button, a, div[role="tab"]'))
                        .filter(el => {
                            const txt = (el.innerText || '').trim();
                            if (!/^(Stats|Statistik)$/i.test(txt)) return false;
                            const r = el.getBoundingClientRect();
                            return r.width > 20 && r.height > 15;
                        });
                    // Utamakan yang satu grup dengan Standings / Details
                    let target = candidates.find(el => {
                        const parentTxt = (el.parentElement?.parentElement?.innerText || el.parentElement?.innerText || '');
                        return /standings|klasemen|details|rincian/i.test(parentTxt);
                    }) || candidates[0];
                    if (target) {
                        target.scrollIntoView({ block: 'center' });
                        target.click();
                        return true;
                    }
                    return false;
                }"""
            )
            if not clicked_tab:
                btn = page.locator("button:visible, a:visible").filter(has_text=re.compile(r"^(Stats|Statistik)$", re.I))
                if btn.count() > 0:
                    btn.first.scroll_into_view_if_needed()
                    btn.first.click(timeout=3000)

            time.sleep(2.5)
            for _ in range(5):
                has_table = page.evaluate(
                    """() => {
                        const tables = Array.from(document.querySelectorAll('table'));
                        return tables.some(t => {
                            const thTxt = Array.from(t.querySelectorAll('thead th')).map(h => h.innerText || '').join(' ');
                            return /goals|assists|sofascore|rating/i.test(thTxt) && t.querySelectorAll('tbody tr').length > 0;
                        });
                    }"""
                )
                if has_table:
                    stats_loaded = True
                    break
                page.mouse.wheel(0, 500)
                time.sleep(0.5)
            if stats_loaded:
                break
        except Exception:
            time.sleep(1.0)

    if not stats_loaded:
        return fallback_best

    # Pilih filter 'Players with minimum appearances' agar Rating Terbaik akurat (bukan kiper cadangan 1 laga)
    try:
        min_app = page.get_by_text(re.compile(r"minimum appearances", re.I))
        if min_app.count() > 0 and min_app.first.is_visible(timeout=1500):
            min_app.first.click()
            time.sleep(1.5)
    except Exception:
        pass

    # 1. Pemain Terbaik Musim Ini (Rating), 2. Top Scorer (Gol), 3. Top Assist — semua ada di tab 'General'
    best_from_table = _read_top3_from_player_stats_table(
        page, ["average sofascore rating", "average sofascore", "sofascore", "rating"], "Pemain Terbaik Musim Ini (Rating)"
    )
    results.extend(best_from_table if best_from_table else fallback_best)
    results.extend(
        _read_top3_from_player_stats_table(page, ["goals", "gol"], "Top Scorer (Gol)")
    )
    results.extend(
        _read_top3_from_player_stats_table(page, ["assists", "asis"], "Top Assist")
    )

    # 4 & 5. Pindah ke sub-tab 'Attack' (dan/atau 'Detailed') untuk Gol Penalti & Gol Tendangan Bebas
    for subtab in ("Attack", "Detailed"):
        have_pen = any(r["category"] == "Gol Penalti" for r in results)
        have_fk = any(r["category"] == "Gol Tendangan Bebas" for r in results)
        if have_pen and have_fk:
            break
        try:
            atk_btn = page.locator("button, div[role='tab']").filter(has_text=re.compile(f"^{subtab}$", re.I))
            if atk_btn.count() > 0 and atk_btn.first.is_visible(timeout=1500):
                atk_btn.first.click()
                time.sleep(2.0)
                if not have_pen:
                    results.extend(
                        _read_top3_from_player_stats_table(
                            page, ["penalty goals", "penalties scored", "penalty"], "Gol Penalti"
                        )
                    )
                if not have_fk:
                    results.extend(
                        _read_top3_from_player_stats_table(
                            page, ["free kick goals", "direct free kick", "free kick"], "Gol Tendangan Bebas"
                        )
                    )
        except Exception:
            continue

    return results


def scrape_sofascore_league_web(url: str, match_limit: int = 2, team_filter: str = "") -> dict[str, Any]:
    """Melakukan scraping 1 Liga dari URL sofascore.com: Klasemen lengkap + Batch Detail Pertandingan."""
    if sync_playwright is None:
        raise RuntimeError("Library playwright belum terpasang. Jalankan: pip install playwright")

    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or "sofascore.com" not in (parsed.netloc or "").lower():
        raise ValueError(
            "URL tidak valid. Masukkan URL halaman liga dari https://www.sofascore.com/tournament/..."
        )

    with sync_playwright() as p:
        browser = _launch_browser(p)
        try:
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            time.sleep(3.5)

            _dismiss_cookie_banner(page)
            if _detect_challenge(page):
                raise RuntimeError(
                    "Website SofaScore menampilkan verifikasi keamanan / CAPTCHA. "
                    "Silakan gunakan Mode HP Android (Mobile App) yang bebas CAPTCHA, atau coba lagi nanti."
                )

            meta = page.evaluate(
                """() => {
                    const h1 = document.querySelector('h1') ? document.querySelector('h1').innerText.trim() : '';
                    const title = document.title || '';
                    const crumbs = Array.from(document.querySelectorAll('ol li a, [aria-label*="breadcrumb" i] a'))
                        .map(a => (a.innerText || '').trim())
                        .filter(t => t && !['scores', 'news', 'fantasy', 'torneo'].includes(t.toLowerCase()));
                    return { h1, title, crumbs };
                }"""
            )
            raw_league = (
                meta.get("h1")
                or meta.get("title", "")
                or "Unknown League"
            )
            season_match = re.search(r"20\d{2}/20\d{2}|\d{2}/\d{2}", raw_league)
            season = season_match.group(0) if season_match else "-"
            league_name = re.sub(
                r"\s*(?:20\d{2}/20\d{2}|\d{2}/\d{2})?\s*(?:standings|fixtures|games|table|klasemen|live score).*$",
                "",
                raw_league.split("|")[0],
                flags=re.I,
            ).strip() or "Unknown League"

            # Ambil nama negara dari URL (/tournament/<country>/<league>/) agar selalu bersih
            country = "-"
            m_country = re.search(r"/tournament/(?:football/)?([a-z0-9-]+)/", parsed.path.lower())
            if m_country:
                country = m_country.group(1).replace("-", " ").title()
            else:
                crumbs = meta.get("crumbs") or []
                if len(crumbs) >= 2:
                    country = crumbs[1]

            league_logo = ""
            m_tid = re.search(r"/(\d+)(?:#|$)", parsed.path)
            if m_tid:
                league_logo = f"https://img.sofascore.com/api/v1/unique-tournament/{m_tid.group(1)}/image"
            else:
                league_logo = page.evaluate(
                    "() => { const img = document.querySelector('img[src*=\"unique-tournament/\"]'); return img ? img.src : ''; }"
                ) or ""

            # 1. Ambil Klasemen (scroll untuk memastikan semua tim ter-render)
            _click_tab_web(page, ["Standings", "Klasemen", "Overview", "Ringkasan"])
            for _ in range(3):
                page.mouse.wheel(0, 600)
                time.sleep(0.5)
            standings = _extract_league_standings_web(page)

            # 2. Ambil 5 kategori Top 3 Pemain (Pemain Terbaik, Gol, Assist, Penalti, Tendangan Bebas)
            page.evaluate("window.scrollTo(0, 0)")
            time.sleep(0.4)
            top_players = _extract_league_top_players_web(page)

            # 3. Ambil daftar URL pertandingan dan scrape detailnya (Opsi 2)
            scraped_matches: list[dict[str, Any]] = []
            if match_limit > 0:
                page.evaluate("window.scrollTo(0, 0)")
                time.sleep(0.4)
                match_urls = _extract_league_match_urls_web(page, limit=match_limit, team_filter=team_filter)
                for m_url in match_urls:
                    try:
                        m_data = _scrape_match_on_page(page, m_url, source_mode="web_league_batch")
                        m_data["tournament"] = league_name
                        if league_logo and not m_data.get("tournament_logo"):
                            m_data["tournament_logo"] = league_logo
                        scraped_matches.append(m_data)
                    except Exception:
                        continue

            if league_name == "Unknown League" and not standings and not top_players and not scraped_matches:
                raise RuntimeError(
                    "Halaman SofaScore tidak memuat data liga (kemungkinan dibatasi oleh proteksi anti-bot pada IP server cloud). "
                    "Silakan jalankan scraping dari aplikasi lokal atau gunakan Mode Mobile Android."
                )

            return {
                "league_name": league_name,
                "season": season,
                "country": country,
                "league_logo": league_logo,
                "source_mode": "web_league",
                "source_url": url,
                "standings": standings,
                "top_players": top_players,
                "matches": scraped_matches,
            }
        finally:
            browser.close()
