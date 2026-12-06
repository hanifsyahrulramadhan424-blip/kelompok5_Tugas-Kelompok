"""Modul scraping aplikasi mobile SofaScore Android menggunakan uiautomator2.

Disesuaikan dengan struktur XML dan resource-id asli aplikasi SofaScore Android
(mendukung bahasa Indonesia maupun Inggris).
"""

from dataclasses import dataclass
import re
import time
from typing import Any
import unicodedata
import xml.etree.ElementTree as ET

try:
    import uiautomator2 as u2
except ImportError:
    u2 = None


SOFA_PKG = "com.sofascore.results"
BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
RATING_RE = re.compile(r"^(?:10\.0|[1-9]\.\d)$")
FORMATION_RE = re.compile(r"^\d-\d-\d(?:-\d)?$")
GOAL_MIN_RE = re.compile(r"\d+(?:\+\d+)?'")
UNICODE_CLEAN_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def clean_text(value: str) -> str:
    """Membersihkan karakter bidi tersembunyi dan spasi berlebih dari teks Android."""
    if not value:
        return ""
    value = UNICODE_CLEAN_RE.sub("", value)
    value = value.replace("\u202f", " ").replace("\xa0", " ")
    return " ".join(value.split()).strip()


def _normalize_team_name(name: str) -> str:
    """Menormalisasi nama tim agar variasi singkatan & aksen tetap cocok (mis. Man United <-> Man Utd)."""
    n = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii")
    n = re.sub(r"[^a-z0-9\s]", " ", n.lower())
    replacements = {
        r"\bmanchester\b": "man",
        r"\bunited\b": "utd",
        r"\bnottingham\s+forest\b": "forest",
        r"\btottenham\s+hotspur\b": "tottenham",
        r"\bspurs\b": "tottenham",
        r"\bwolverhampton\b": "wolves",
        r"\bnewcastle\s+utd\b": "newcastle",
        r"\bwest\s+ham\s+utd\b": "west ham",
        r"\bfc\b": "",
    }
    for pattern, repl in replacements.items():
        n = re.sub(pattern, repl, n)
    return " ".join(n.split()).strip()


def matches_team_filter(texts: list[str], team_filter: str) -> bool:
    """Mengecek apakah salah satu teks baris pertandingan cocok dengan filter nama tim."""
    norm_q = _normalize_team_name(team_filter)
    if not norm_q:
        return True
    q_tokens = norm_q.split()
    for t in texts:
        norm_t = _normalize_team_name(t)
        if not norm_t:
            continue
        if norm_q in norm_t or norm_t in norm_q:
            return True
        if len(q_tokens) >= 2 and all(tok in norm_t for tok in q_tokens):
            return True
    return False


def short_res_id(res_id: str) -> str:
    return res_id.split("/")[-1] if "/" in res_id else res_id


@dataclass
class UIElement:
    text: str
    desc: str
    res_id: str
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2.0


def check_device_status() -> dict[str, Any]:
    """Mengecek apakah HP Android terhubung via ADB / uiautomator2."""
    import os

    if os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("CLOUD_MODE", "").lower() in {"1", "true", "yes"}:
        return {
            "connected": False,
            "message": "Mode Mobile (ADB) hanya aktif saat dijalankan lokal dengan HP Android via USB.",
        }
    if u2 is None:
        return {"connected": False, "message": "Library uiautomator2 belum terpasang."}
    try:
        d = u2.connect()
        dev = d.device_info
        return {
            "connected": True,
            "serial": d.serial,
            "model": f"{dev.get('brand', '')} {dev.get('model', '')}".strip(),
            "android": dev.get("version", "-"),
            "message": "Terhubung",
        }
    except Exception as exc:
        return {"connected": False, "message": f"HP tidak terdeteksi: {exc}"}


class SofaScoreMobileScraper:
    """Scraper UI Automation untuk aplikasi Android SofaScore."""

    def __init__(self, device_serial: str | None = None):
        if u2 is None:
            raise RuntimeError("Library uiautomator2 belum terpasang.")
        self.d = u2.connect(device_serial) if device_serial else u2.connect()
        info = self.d.info
        self.width = int(info.get("displayWidth", 1080))
        self.height = int(info.get("displayHeight", 2340))
        self.package_name = self._find_sofascore_package()

    def _find_sofascore_package(self) -> str:
        for pkg in self.d.app_list():
            if "sofascore" in pkg.lower():
                return pkg
        return SOFA_PKG

    def _dump_root(self) -> ET.Element:
        return ET.fromstring(self.d.dump_hierarchy())

    def _parse_sofa_elements(self, root: ET.Element) -> list[UIElement]:
        elements: list[UIElement] = []
        for node in root.iter("node"):
            if node.attrib.get("package") != self.package_name:
                continue
            text = clean_text(node.attrib.get("text", ""))
            desc = clean_text(node.attrib.get("content-desc", ""))
            rid = short_res_id(node.attrib.get("resource-id", ""))
            bounds = node.attrib.get("bounds", "")
            if not (text or desc):
                continue
            m = BOUNDS_RE.match(bounds)
            if not m:
                continue
            x1, y1, x2, y2 = map(int, m.groups())
            elements.append(UIElement(text, desc, rid, x1, y1, x2, y2))
        return elements

    def _scroll_up_to_top(self, repeats: int = 4) -> None:
        """Scroll ke atas agar header pertandingan (nama tim, tanggal, pencetak gol) tampil penuh."""
        x = int(self.width * 0.32)
        for _ in range(repeats):
            self.d.swipe(x, int(self.height * 0.35), x, int(self.height * 0.82), duration=0.25)
            time.sleep(0.4)
        time.sleep(0.6)

    def _scroll_down(self) -> None:
        """Scroll ke bawah di sisi kiri-tengah untuk menghindari tombol Chat & banner iklan."""
        x = int(self.width * 0.32)
        self.d.swipe(x, int(self.height * 0.72), x, int(self.height * 0.28), duration=0.35)
        time.sleep(0.9)

    def _scroll_tab_bar(self, direction: str = "left") -> None:
        """Menggeser bar tab horizontal (tabs_view di halaman Laga, atau tabs di halaman Liga)."""
        tab_bar = None
        for rid in (f"{self.package_name}:id/tabs_view", f"{self.package_name}:id/tabs"):
            cand = self.d(resourceId=rid)
            if cand.exists(timeout=0.5):
                tab_bar = cand
                break
        if tab_bar is None:
            cand = self.d(className="android.widget.HorizontalScrollView")
            if cand.exists(timeout=0.5):
                tab_bar = cand

        if tab_bar is not None:
            b = tab_bar.info.get("bounds", {})
            y = (b.get("top", 450) + b.get("bottom", 595)) // 2
            x_left = int(self.width * 0.15)
            x_right = int(self.width * 0.85)
            if direction == "left":
                # Geser jari dari kanan ke kiri -> memunculkan tab di sebelah kanan (mis. Statistik / Stat)
                self.d.swipe(x_right, y, x_left, y, duration=0.25)
            else:
                # Geser jari dari kiri ke kanan -> memunculkan tab di sebelah kiri (mis. Rincian / Pertandingan)
                self.d.swipe(x_left, y, x_right, y, duration=0.25)
            time.sleep(0.6)

    def _tap_tab(self, tab_names: list[str]) -> bool:
        """Mencari dan mengetuk tab pada bar tab (otomatis menggeser tabs_view jika tab belum tampak)."""
        def _find_and_click() -> bool:
            for name in tab_names:
                el = self.d(textMatches=f"(?i)^{re.escape(name)}$")
                if el.exists(timeout=0.8):
                    el.click()
                    time.sleep(1.3)
                    return True
            return False

        if _find_and_click():
            return True

        # Jika belum terlihat, geser tab bar ke kanan (swipe left) hingga 2x
        for _ in range(2):
            self._scroll_tab_bar("left")
            if _find_and_click():
                return True

        # Jika masih belum terlihat, geser balik ke kiri (swipe right) hingga 3x
        for _ in range(3):
            self._scroll_tab_bar("right")
            if _find_and_click():
                return True

        return False

    def _collect_node_texts(self, node: ET.Element) -> list[str]:
        texts = []
        for child in node.iter("node"):
            if child.attrib.get("class") == "android.widget.TextView":
                t = clean_text(child.attrib.get("text", ""))
                if t:
                    texts.append(t)
        return texts

    def _extract_header_from_root(self, root: ET.Element) -> dict[str, Any]:
        """Mengekstrak metadata pertandingan dari resource-id header SofaScore."""
        home_team = ""
        away_team = ""
        match_date = "-"
        home_score = ""
        away_score = ""
        home_scorers: list[str] = []
        away_scorers: list[str] = []
        tournament = "-"

        for node in root.iter("node"):
            if node.attrib.get("package") != self.package_name:
                continue
            rid = short_res_id(node.attrib.get("resource-id", ""))
            txt = clean_text(node.attrib.get("text", ""))

            if rid == "first_team_name" and txt:
                home_team = txt
            elif rid == "second_team_name" and txt:
                away_team = txt
            elif rid == "event_date" and txt:
                match_date = txt
            elif rid == "score_first" and txt:
                home_score = txt
            elif rid == "score_second" and txt:
                away_score = txt
            elif rid == "home_team_goals":
                home_scorers = self._collect_node_texts(node)
            elif rid == "away_team_goals":
                away_scorers = self._collect_node_texts(node)

        # Jika score_first/score_second berupa custom canvas tanpa teks XML,
        # hitung skor akurat dari jumlah menit gol di home_team_goals / away_team_goals.
        if not home_score or not away_score:
            has_goals_container = any(
                short_res_id(n.attrib.get("resource-id", "")) == "goals_container"
                for n in root.iter("node")
                if n.attrib.get("package") == self.package_name
            )
            if has_goals_container or home_scorers or away_scorers:
                h_cnt = sum(len(GOAL_MIN_RE.findall(s)) for s in home_scorers)
                a_cnt = sum(len(GOAL_MIN_RE.findall(s)) for s in away_scorers)
                home_score = home_score or str(h_cnt)
                away_score = away_score or str(a_cnt)

        status_parts = []
        if home_scorers:
            status_parts.append("Gol Home: " + "; ".join(home_scorers))
        if away_scorers:
            status_parts.append("Gol Away: " + "; ".join(away_scorers))

        return {
            "tournament": tournament,
            "match_date": match_date,
            "home_team": home_team or "Unknown Home",
            "away_team": away_team or "Unknown Away",
            "home_score": home_score if home_score != "" else "-",
            "away_score": away_score if away_score != "" else "-",
            "status": " | ".join(status_parts) if status_parts else "FT",
        }

    def _extract_tournament_from_rincian(self) -> str:
        """Mengintip tab Rincian/Details (jika terlihat) untuk mengambil nama liga/turnamen."""
        if not self._tap_tab(["Rincian", "Details", "Detail"]):
            return "-"
        root = self._dump_root()
        els = self._parse_sofa_elements(root)
        # Cari teks turnamen yang biasanya memuat koma/putaran (mis. "Premier League, Putaran 31")
        for el in els:
            if el.y1 > self.height * 0.38 and el.y2 < self.height * 0.85:
                if any(
                    kw in el.text.lower()
                    for kw in [
                        "league",
                        "liga",
                        "cup",
                        "piala",
                        "serie a",
                        "bundesliga",
                        "champions",
                        "putaran",
                        "round",
                        "pekan",
                    ]
                ):
                    return el.text
        return "-"

    def _extract_stats_from_root(self, root: ET.Element) -> list[dict[str, str]]:
        """Mengekstrak seluruh baris statistik dari StatisticsTab berdasarkan resource-id asli."""
        stats: list[dict[str, str]] = []
        for node in root.iter("node"):
            if node.attrib.get("package") != self.package_name:
                continue

            # Cek apakah node ini adalah container baris statistik
            direct_by_id: dict[str, ET.Element] = {}
            for child in list(node):
                cid = short_res_id(child.attrib.get("resource-id", ""))
                if cid:
                    direct_by_id[cid] = child

            # Format A: Penguasaan bola (stat_home, title, stat_away)
            if {"stat_home", "title", "stat_away"}.issubset(direct_by_id.keys()):
                stat_name = clean_text(direct_by_id["title"].attrib.get("text", ""))
                home_val = clean_text(direct_by_id["stat_home"].attrib.get("text", ""))
                away_val = clean_text(direct_by_id["stat_away"].attrib.get("text", ""))
                if stat_name and home_val and away_val:
                    stats.append(
                        {
                            "stat_name": stat_name,
                            "home_value": home_val,
                            "away_value": away_val,
                        }
                    )

            # Format B: Baris statistik standar (text_layout_home, label, text_layout_away)
            elif {"text_layout_home", "label", "text_layout_away"}.issubset(direct_by_id.keys()):
                stat_name = clean_text(direct_by_id["label"].attrib.get("text", ""))
                home_texts = self._collect_node_texts(direct_by_id["text_layout_home"])
                away_texts = self._collect_node_texts(direct_by_id["text_layout_away"])
                home_val = " ".join(home_texts).strip()
                away_val = " ".join(away_texts).strip()
                if stat_name and home_val and away_val:
                    stats.append(
                        {
                            "stat_name": stat_name,
                            "home_value": home_val,
                            "away_value": away_val,
                        }
                    )
        return stats

    def _extract_players_from_root(
        self,
        root: ET.Element,
        home_team: str,
        away_team: str,
        current_side: str,
    ) -> tuple[list[dict[str, str]], str]:
        """Mengekstrak pemain & rating dari tab Lineup berdasarkan posisi rating & nama di bawahnya."""
        els = self._parse_sofa_elements(root)
        # Ambil hanya elemen di area konten LineupsTab (di atas banner iklan & di bawah tab bar)
        content_els = [
            e
            for e in els
            if e.text
            and e.y1 >= int(self.height * 0.35)
            and e.y2 <= int(self.height * 0.91)
            and e.res_id != "floating_action_button"
            and e.text.lower() not in {"chat", "performa", "kebangsaan", "usia", "tinggi badan", "iklan"}
        ]
        content_els.sort(key=lambda e: (e.y1, e.x1))

        # Deteksi batas pemisah tim Home vs Away jika judul tim tampil di layar
        away_header_y = None
        home_header_y = None
        for el in content_els:
            if away_team and away_team.lower() in el.text.lower() and len(el.text) <= len(away_team) + 6:
                away_header_y = el.y1
            elif home_team and home_team.lower() in el.text.lower() and len(el.text) <= len(home_team) + 6:
                home_header_y = el.y1

        ratings = [e for e in content_els if RATING_RE.match(e.text)]
        players: list[dict[str, str]] = []

        for r_el in ratings:
            # Cari nama pemain tepat di bawah badge rating
            candidates = [
                e
                for e in content_els
                if e is not r_el
                and not RATING_RE.match(e.text)
                and not FORMATION_RE.match(e.text)
                and not e.text.isdigit()
                and len(e.text) >= 3
                and -10 <= (e.y1 - r_el.y2) <= 85
                and abs(e.cx - r_el.cx) <= 160
            ]
            if not candidates:
                continue

            name_el = min(candidates, key=lambda e: abs(e.cx - r_el.cx) + abs(e.y1 - r_el.y2))
            # Lewati jika itu rata-rata rating tim (bukan pemain individual)
            if name_el.text.lower() in {home_team.lower(), away_team.lower()}:
                continue

            side = current_side
            if away_header_y is not None and r_el.y1 > away_header_y:
                side = "Away"
            elif home_header_y is not None and r_el.y1 > home_header_y and (away_header_y is None or r_el.y1 < away_header_y):
                side = "Home"

            players.append(
                {
                    "team_side": side,
                    "player_name": name_el.text,
                    "rating": r_el.text,
                    "info": "",
                }
            )

        next_side = "Away" if away_header_y is not None else current_side
        return players, next_side

    def scrape_current_match(
        self, max_stat_scrolls: int = 8, max_lineup_scrolls: int = 5
    ) -> dict[str, Any]:
        """Melakukan scraping lengkap untuk pertandingan yang sedang dibuka di layar HP Android."""
        # 1. Scroll ke paling atas agar header pertandingan tampil lengkap
        self._scroll_up_to_top(repeats=4)
        top_root = self._dump_root()
        header = self._extract_header_from_root(top_root)

        if header["home_team"] == "Unknown Home" and header["away_team"] == "Unknown Away":
            raise RuntimeError(
                "Halaman pertandingan tidak terdeteksi di layar HP. "
                "Pastikan Anda sudah masuk ke halaman detail 1 pertandingan di aplikasi SofaScore."
            )

        # 2. Pindah ke tab Statistik dan scroll hingga semua variabel terambil
        stats_map: dict[str, dict[str, str]] = {}
        if self._tap_tab(["Statistik", "Statistics", "Stats"]):
            self._scroll_up_to_top(repeats=2)
            stale_scrolls = 0
            for _ in range(max_stat_scrolls):
                cur_root = self._dump_root()
                before = len(stats_map)
                for item in self._extract_stats_from_root(cur_root):
                    key = item["stat_name"].lower()
                    if key not in stats_map:
                        stats_map[key] = item
                if len(stats_map) == before:
                    stale_scrolls += 1
                    if stale_scrolls >= 2:
                        break
                else:
                    stale_scrolls = 0
                self._scroll_down()

        # 3. Pindah ke tab Lineup dan scroll untuk mengambil pemain Home & Away
        players_map: dict[str, dict[str, str]] = {}
        if self._tap_tab(["Lineup", "Lineups", "Susunan pemain", "Susunan Pemain"]):
            self._scroll_up_to_top(repeats=2)
            current_side = "Home"
            stale_scrolls = 0
            for _ in range(max_lineup_scrolls):
                cur_root = self._dump_root()
                before = len(players_map)
                found, current_side = self._extract_players_from_root(
                    cur_root,
                    header["home_team"],
                    header["away_team"],
                    current_side,
                )
                for p in found:
                    key = p["player_name"].lower()
                    if key not in players_map:
                        players_map[key] = p
                if len(players_map) == before:
                    stale_scrolls += 1
                    if stale_scrolls >= 2:
                        break
                else:
                    stale_scrolls = 0
                self._scroll_down()

        # Pada tampilan lapangan sepak bola SofaScore, 11 pemain pertama (atas) = Home
        # dan 11 pemain berikutnya (bawah) = Away.
        players_list = list(players_map.values())
        if len(players_list) >= 22 and all(p["team_side"] == "Home" for p in players_list):
            for idx in range(11, len(players_list)):
                players_list[idx]["team_side"] = "Away"

        # 4. Coba ambil nama turnamen dari tab Rincian (opsional)
        self._scroll_up_to_top(repeats=2)
        tournament = self._extract_tournament_from_rincian()
        if tournament != "-":
            header["tournament"] = tournament

        return {
            **header,
            "source_mode": "mobile_active_screen",
            "search_query": "",
            "stats": list(stats_map.values()),
            "players": players_list,
        }

    def open_sofascore_and_search(self, query: str) -> dict[str, Any]:
        """Membuka SofaScore di HP, mencari tim/laga lewat tombol Cari Sofascore, lalu scrape."""
        self.d.app_start(self.package_name)
        time.sleep(2.5)

        search_btn = self.d(resourceId=f"{self.package_name}:id/search_button")
        if not search_btn.exists(timeout=3):
            search_btn = self.d(textContains="Cari")

        if search_btn.exists(timeout=2):
            search_btn.click()
            time.sleep(1.2)
            self.d.send_keys(query, clear=True)
            self.d.press("enter")
            time.sleep(2.5)

            root = self._dump_root()
            els = self._parse_sofa_elements(root)
            candidates = [
                e
                for e in els
                if e.y1 > self.height * 0.16
                and e.y1 < self.height * 0.65
                and query.lower().split()[0] in e.text.lower()
            ]
            if candidates:
                target = candidates[0]
                self.d.click(int(target.cx), int(target.cy))
                time.sleep(2.5)

        result = self.scrape_current_match()
        result["source_mode"] = "mobile_search"
        result["search_query"] = query
        return result

    # --- Scraping Level Liga (Gabungan Opsi 1: Klasemen + Opsi 2: Batch Detail Pertandingan) ---

    def _extract_league_header_from_root(self, root: ET.Element) -> dict[str, str]:
        """Mengekstrak nama liga, negara, dan musim dari resource-id header halaman Liga SofaScore."""
        league_name = ""
        season = "-"
        country = "-"

        for node in root.iter("node"):
            if node.attrib.get("package") != self.package_name:
                continue
            rid = short_res_id(node.attrib.get("resource-id", ""))
            txt = clean_text(node.attrib.get("text", ""))
            if not txt:
                continue
            if rid == "secondary_label" and not league_name:
                league_name = txt
            elif rid == "primary_label" and country == "-":
                country = txt
            elif rid == "title" and re.match(r"^\d{2}/\d{2}$|^20\d{2}(?:/\d{2,4})?$", txt):
                season = txt

        if not league_name:
            els = self._parse_sofa_elements(root)
            top_els = [
                e for e in els
                if e.text
                and e.y1 >= 70
                and e.y2 <= int(self.height * 0.36)
                and e.res_id not in {"followers_count", "followers_label"}
                and e.text.lower() not in {
                    "ikuti", "follow", "mengikuti", "following", "pengikut", "followers",
                    "rincian", "details", "ringkasan", "klasemen", "standings",
                    "pertandingan", "matches", "pemain", "players", "stat pemain pro",
                }
                and not re.match(r"^\d+(?:[.,]\d+)?[kmKM]$", e.text)
            ]
            top_els.sort(key=lambda e: (e.y1, e.x1))
            for el in top_els:
                if re.match(r"^\d{2}/\d{2}$|^20\d{2}(?:/\d{2,4})?$", el.text):
                    season = el.text
                elif not league_name and len(el.text) >= 3 and not el.text.isdigit():
                    league_name = el.text

        return {
            "league_name": league_name or "Unknown League",
            "season": season,
            "country": country,
        }

    def _ensure_full_standings_mode(self) -> None:
        """Memastikan tabel Klasemen menampilkan kolom lengkap (P, W, D, L, GLS, PTS) bukan mode ringkas."""
        root = self._dump_root()
        els = self._parse_sofa_elements(root)
        visible_headers = {e.text.upper() for e in els if e.text and e.y1 < int(self.height * 0.55)}
        if {"W", "D", "L"}.issubset(visible_headers) or {"M", "S", "K"}.issubset(visible_headers):
            return

        # Cari baris tombol filter ("Semua" / "All"), lalu klik tombol toggle kolom di ujung kanan baris itu
        filter_y = None
        for el in els:
            if el.text.lower() in {"semua", "all"} and el.y1 > int(self.height * 0.20) and el.y2 < int(self.height * 0.45):
                filter_y = el.cy
                break

        if filter_y is not None:
            for node in root.iter("node"):
                if node.attrib.get("package") != self.package_name:
                    continue
                if node.attrib.get("clickable") != "true":
                    continue
                m = BOUNDS_RE.match(node.attrib.get("bounds", ""))
                if not m:
                    continue
                x1, y1, x2, y2 = map(int, m.groups())
                cy = (y1 + y2) / 2.0
                if abs(cy - filter_y) < 60 and x1 > int(self.width * 0.75):
                    self.d.click((x1 + x2) // 2, int(cy))
                    time.sleep(1.0)
                    return

    def _extract_standings_from_root(self, root: ET.Element) -> list[dict[str, Any]]:
        """Mengekstrak baris klasemen (Peringkat, Tim, Main, M/S/K, Gol, Selisih, Poin) dari layar Klasemen."""
        els = self._parse_sofa_elements(root)
        content_els = [
            e for e in els
            if e.text
            and e.y1 >= int(self.height * 0.22)
            and e.y2 <= int(self.height * 0.91)
            and e.res_id != "floating_action_button"
            and e.text.lower() not in {"iklan", "chat", "semua", "kandang", "tandang", "home", "away", "all", "grafik"}
        ]

        # Kelompokkan elemen pada baris horizontal yang sama
        rows: list[list[UIElement]] = []
        for el in sorted(content_els, key=lambda e: (e.cy, e.cx)):
            placed = False
            for row in rows:
                if abs(row[0].cy - el.cy) < 40:
                    row.append(el)
                    placed = True
                    break
            if not placed:
                rows.append([el])

        standings: list[dict[str, Any]] = []
        for row in rows:
            row.sort(key=lambda e: e.cx)
            if len(row) < 4:
                continue

            # Kolom paling kiri harus berupa standings_rank atau angka peringkat 1..30
            rank_el = row[0]
            if not (
                rank_el.text.isdigit()
                and 1 <= int(rank_el.text) <= 30
                and (rank_el.res_id == "standings_rank" or rank_el.cx < self.width * 0.18)
            ):
                continue

            # Cari nama tim (teks huruf pertama setelah angka peringkat)
            team_idx = None
            for idx in range(1, len(row)):
                t = row[idx].text
                if len(t) >= 2 and not re.match(r"^[+-]?\d+(?::\d+)?$", t) and t.upper() not in {"W", "D", "L", "M", "S", "K"}:
                    team_idx = idx
                    break
            if team_idx is None:
                continue

            team_name = row[team_idx].text
            stat_tokens = [
                e.text for e in row[team_idx + 1:]
                if re.match(r"^[+-]?\d+(?::\d+)?$", e.text)
            ]
            if len(stat_tokens) < 2:
                continue

            played = stat_tokens[0]
            points = stat_tokens[-1]
            wins = "-"
            draws = "-"
            losses = "-"
            goals = "-"
            goal_diff = "-"

            # Deteksi format kolom standar SofaScore:
            # Mode Penuh : [P, W, D, L, GF:GA, PTS] -> middle = [W, D, L, GF:GA]
            # Mode Ringkas: [P, DIFF, PTS]         -> middle = [DIFF]
            middle = stat_tokens[1:-1]
            for tok in middle:
                if ":" in tok:
                    goals = tok
                elif tok.startswith("+") or tok.startswith("-"):
                    goal_diff = tok

            non_goal = [t for t in middle if ":" not in t]
            if len(non_goal) >= 4:
                wins, draws, losses = non_goal[0], non_goal[1], non_goal[2]
                if goal_diff == "-":
                    goal_diff = non_goal[3]
            elif len(non_goal) == 3:
                wins, draws, losses = non_goal[0], non_goal[1], non_goal[2]
            elif len(non_goal) == 1 and goal_diff == "-":
                goal_diff = non_goal[0]

            # Hitung otomatis Selisih Gol (DIFF) jika kolom Gol (GF:GA) tersedia
            if goal_diff == "-" and ":" in goals:
                try:
                    gf, ga = map(int, goals.split(":", 1))
                    diff = gf - ga
                    goal_diff = f"+{diff}" if diff > 0 else str(diff)
                except ValueError:
                    pass

            standings.append(
                {
                    "rank": int(rank_el.text),
                    "team_name": team_name,
                    "played": played,
                    "wins": wins,
                    "draws": draws,
                    "losses": losses,
                    "goals": goals,
                    "goal_diff": goal_diff,
                    "points": points,
                }
            )
        return standings

    def _find_clickable_event_rows(self, root: ET.Element) -> list[dict[str, Any]]:
        """Mencari baris pertandingan (resource-id event_row_*) yang tampil pada tab Pertandingan Liga."""
        rows: list[dict[str, Any]] = []
        for node in root.iter("node"):
            if node.attrib.get("package") != self.package_name:
                continue
            rid = short_res_id(node.attrib.get("resource-id", ""))
            if not rid.startswith("event_row_"):
                continue
            bounds = node.attrib.get("bounds", "")
            m = BOUNDS_RE.match(bounds)
            if not m:
                continue
            x1, y1, x2, y2 = map(int, m.groups())
            if y1 < int(self.height * 0.20) or y2 > int(self.height * 0.90):
                continue

            texts = self._collect_node_texts(node)
            is_finished = any(t.upper() in {"FT", "AET", "AP", "PEN"} for t in texts)
            rows.append(
                {
                    "event_key": rid,
                    "cx": (x1 + x2) // 2,
                    "cy": (y1 + y2) // 2,
                    "is_finished": is_finished,
                    "texts": texts,
                }
            )
        return rows

    def _extract_top_players_cards_from_root(self, root: ET.Element) -> dict[str, list[dict[str, Any]]]:
        """Mengekstrak kartu Top 3 Pemain (Pemain Terbaik/Rating, Gol, Asis, Gol penalti, Gol tendangan bebas)."""
        target_map = {
            "rata-rata rating sofascore": "Pemain Terbaik Musim Ini (Rating)",
            "average sofascore rating": "Pemain Terbaik Musim Ini (Rating)",
            "gol": "Top Scorer (Gol)",
            "goals": "Top Scorer (Gol)",
            "asis": "Top Assist",
            "assists": "Top Assist",
            "gol penalti": "Gol Penalti",
            "penalty goals": "Gol Penalti",
            "gol tendangan bebas": "Gol Tendangan Bebas",
            "free kick goals": "Gol Tendangan Bebas",
        }
        avg_rating_re = re.compile(r"^(?:10\.00?|[1-9]\.\d{1,2})$")

        els = self._parse_sofa_elements(root)
        # Ambil elemen kartu pemain & badge rating rata-rata (id kosong di sisi kanan)
        content_els = [
            e for e in els
            if e.text
            and e.y1 >= int(self.height * 0.14)
            and (
                e.res_id in {"title", "primary_label", "secondary_label", "stat_value"}
                or (e.res_id == "" and e.x1 > int(self.width * 0.72) and avg_rating_re.match(e.text))
            )
        ]

        # Semua judul section (id='title' di area konten, bukan season seperti '20/21')
        section_headers = [
            e for e in content_els
            if e.res_id == "title" and not re.match(r"^\d{2}/\d{2}$|^20\d{2}", e.text)
        ]
        section_headers.sort(key=lambda e: e.y1)

        primaries = sorted([e for e in content_els if e.res_id == "primary_label"], key=lambda e: e.y1)
        secondaries = [e for e in content_els if e.res_id == "secondary_label"]
        stat_vals = [
            e for e in content_els
            if e.res_id == "stat_value"
            or (e.res_id == "" and e.x1 > int(self.width * 0.72) and avg_rating_re.match(e.text))
        ]

        found: dict[str, list[dict[str, Any]]] = {}
        for idx, hdr in enumerate(section_headers):
            canonical = target_map.get(hdr.text.strip().lower())
            if not canonical:
                continue

            y_start = hdr.y2
            y_end = section_headers[idx + 1].y1 if idx + 1 < len(section_headers) else self.height + 50

            card_players = [p for p in primaries if y_start <= p.y1 < y_end]
            entries: list[dict[str, Any]] = []
            for p_el in card_players[:3]:
                # Cari stat_value pada baris y yang sama dengan nama pemain
                val_candidates = [v for v in stat_vals if abs(v.cy - p_el.cy) < 60]
                if not val_candidates:
                    continue
                val_el = min(val_candidates, key=lambda v: abs(v.cy - p_el.cy))

                # Cari posisi (secondary_label) tepat di bawah nama pemain
                pos_candidates = [
                    s for s in secondaries
                    if 0 <= (s.y1 - p_el.y2) <= 65 and abs(s.x1 - p_el.x1) <= 120
                ]
                pos_text = min(pos_candidates, key=lambda s: abs(s.y1 - p_el.y2)).text if pos_candidates else "-"

                entries.append(
                    {
                        "category": canonical,
                        "player_name": p_el.text,
                        "position": pos_text,
                        "stat_value": val_el.text,
                    }
                )
            if entries:
                found[canonical] = entries
        return found

    def _scrape_league_top_players(self, max_scrolls: int = 7) -> list[dict[str, Any]]:
        """Berpindah ke tab Stat -> sub-tab PEMAIN dan mengambil Top 3 untuk 5 kategori utama."""
        ordered_categories = [
            "Pemain Terbaik Musim Ini (Rating)",
            "Top Scorer (Gol)",
            "Top Assist",
            "Gol Penalti",
            "Gol Tendangan Bebas",
        ]
        needed = set(ordered_categories)
        collected: dict[str, list[dict[str, Any]]] = {cat: [] for cat in ordered_categories}

        if not self._tap_tab(["Stat", "Stats"]):
            return []

        # Scroll ke atas hingga sub-tab PEMAIN / PLAYERS terlihat (menghindari posisi scroll lama)
        pemain_btn = self.d(textMatches="(?i)^pemain$|^players$")
        for _ in range(10):
            if pemain_btn.exists(timeout=0.5):
                break
            self._scroll_up_to_top(repeats=2)

        if pemain_btn.exists(timeout=1.5):
            pemain_btn.click()
            time.sleep(1.5)

        for _ in range(max_scrolls):
            cards = self._extract_top_players_cards_from_root(self._dump_root())
            for cat, entries in cards.items():
                existing_names = {p["player_name"].lower() for p in collected[cat]}
                for item in entries:
                    if len(collected[cat]) < 3 and item["player_name"].lower() not in existing_names:
                        collected[cat].append(item)
                        existing_names.add(item["player_name"].lower())

            if all(len(collected[cat]) >= 3 for cat in needed):
                break
            self._scroll_down()

        result: list[dict[str, Any]] = []
        for cat in ordered_categories:
            for rank_idx, item in enumerate(collected[cat][:3], start=1):
                result.append({**item, "rank": rank_idx})
        return result

    def scrape_current_league(
        self,
        match_limit: int = 2,
        team_filter: str = "",
        max_standing_scrolls: int = 8,
    ) -> dict[str, Any]:
        """Melakukan scraping 1 Liga yang terbuka di HP: Klasemen + Top 3 Pemain (4 kategori) + Batch Detail Laga."""
        self._scroll_up_to_top(repeats=4)
        header = self._extract_league_header_from_root(self._dump_root())

        # 1. Ambil Tabel Klasemen (Opsi 1) — pastikan mode kolom penuh aktif (P, W, D, L, GLS, PTS)
        standings_by_rank: dict[int, dict[str, Any]] = {}
        if self._tap_tab(["Klasemen", "Standings"]):
            self._scroll_up_to_top(repeats=4)
            self._ensure_full_standings_mode()
            stale = 0
            for _ in range(max_standing_scrolls):
                before = len(standings_by_rank)
                for row in self._extract_standings_from_root(self._dump_root()):
                    if row["rank"] not in standings_by_rank:
                        standings_by_rank[row["rank"]] = row
                if len(standings_by_rank) == before:
                    stale += 1
                    if stale >= 2:
                        break
                else:
                    stale = 0
                self._scroll_down()

        standings_list = [standings_by_rank[k] for k in sorted(standings_by_rank.keys())]

        # 2. Ambil Top 3 Scorer, Top 3 Assist, Gol Penalti, Gol Tendangan Bebas (Tab Stat -> PEMAIN)
        top_players_list = self._scrape_league_top_players(max_scrolls=7)

        # 3. Ambil Detail Batch Pertandingan dari Liga ini (Opsi 2)
        scraped_matches: list[dict[str, Any]] = []
        team_kw = team_filter.strip().lower()
        if match_limit > 0 and self._tap_tab(["Pertandingan", "Matches"]):
            self._scroll_up_to_top(repeats=2)
            visited_events: set[str] = set()
            scroll_attempts = 0

            while len(scraped_matches) < match_limit and scroll_attempts < 8:
                candidates = self._find_clickable_event_rows(self._dump_root())
                if team_kw:
                    candidates = [
                        c for c in candidates
                        if matches_team_filter(c["texts"], team_filter)
                    ]

                # Prioritaskan laga selesai (FT) terlebih dahulu agar statistik & rating lengkap
                finished_unvisited = [
                    c for c in candidates
                    if c["is_finished"] and c["event_key"] not in visited_events
                ]
                unvisited = finished_unvisited or [
                    c for c in candidates if c["event_key"] not in visited_events
                ]

                if not unvisited:
                    self._scroll_down()
                    scroll_attempts += 1
                    continue

                target = unvisited[0]
                visited_events.add(target["event_key"])
                self.d.click(target["cx"], target["cy"])
                time.sleep(2.2)

                try:
                    match_data = self.scrape_current_match(
                        max_stat_scrolls=7, max_lineup_scrolls=5
                    )
                    match_data["tournament"] = header["league_name"]
                    match_data["source_mode"] = "mobile_league_batch"
                    scraped_matches.append(match_data)
                except Exception:
                    pass

                # Kembali ke halaman daftar pertandingan liga
                self.d.press("back")
                time.sleep(1.5)

        return {
            **header,
            "source_mode": "mobile_league",
            "source_url": "",
            "standings": standings_list,
            "top_players": top_players_list,
            "matches": scraped_matches,
        }
