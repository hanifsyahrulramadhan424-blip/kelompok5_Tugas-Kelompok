"""Modul manajemen database SQLite untuk user autentikasi dan hasil scraping SofaScore (Pertandingan & Liga)."""

from datetime import datetime
import os
from pathlib import Path
import shutil
import sqlite3
from typing import Any
from werkzeug.security import check_password_hash, generate_password_hash

from src.logo_resolver import prefetch_missing_logos, resolve_logo

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = DATA_DIR / "sofascore.db"
DB_PATH = Path(os.environ.get("DB_PATH", str(DEFAULT_DB_PATH)))


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Jika memakai Railway Volume baru (DB_PATH kustom) yang masih kosong, salin seed awal dari repo
    if DB_PATH != DEFAULT_DB_PATH and not DB_PATH.exists() and DEFAULT_DB_PATH.exists():
        shutil.copy2(DEFAULT_DB_PATH, DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    """Membuat seluruh tabel yang dibutuhkan (users, leagues, league_standings, matches, match_stats, player_stats)."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS leagues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                league_name TEXT NOT NULL,
                season TEXT NOT NULL DEFAULT '-',
                country TEXT NOT NULL DEFAULT '-',
                logo_url TEXT DEFAULT '',
                source_mode TEXT NOT NULL DEFAULT 'mobile_league',
                source_url TEXT DEFAULT '',
                scraped_by TEXT NOT NULL DEFAULT 'admin',
                scraped_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS league_standings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                league_id INTEGER NOT NULL,
                rank INTEGER NOT NULL,
                team_name TEXT NOT NULL,
                logo_url TEXT DEFAULT '',
                played TEXT NOT NULL DEFAULT '-',
                wins TEXT NOT NULL DEFAULT '-',
                draws TEXT NOT NULL DEFAULT '-',
                losses TEXT NOT NULL DEFAULT '-',
                goals TEXT NOT NULL DEFAULT '-',
                goal_diff TEXT NOT NULL DEFAULT '-',
                points TEXT NOT NULL DEFAULT '-',
                FOREIGN KEY (league_id) REFERENCES leagues(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS league_top_players (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                league_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                rank INTEGER NOT NULL,
                player_name TEXT NOT NULL,
                position TEXT NOT NULL DEFAULT '-',
                stat_value TEXT NOT NULL DEFAULT '-',
                FOREIGN KEY (league_id) REFERENCES leagues(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                league_id INTEGER DEFAULT NULL,
                tournament TEXT NOT NULL DEFAULT '-',
                tournament_logo TEXT DEFAULT '',
                match_date TEXT NOT NULL DEFAULT '-',
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                home_logo TEXT DEFAULT '',
                away_logo TEXT DEFAULT '',
                home_score TEXT NOT NULL DEFAULT '-',
                away_score TEXT NOT NULL DEFAULT '-',
                status TEXT NOT NULL DEFAULT '-',
                source_mode TEXT NOT NULL DEFAULT 'mobile_active_screen',
                search_query TEXT DEFAULT '',
                scraped_by TEXT NOT NULL DEFAULT 'admin',
                scraped_at TEXT NOT NULL,
                FOREIGN KEY (league_id) REFERENCES leagues(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS match_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id INTEGER NOT NULL,
                stat_name TEXT NOT NULL,
                home_value TEXT NOT NULL,
                away_value TEXT NOT NULL,
                FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS player_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id INTEGER NOT NULL,
                team_side TEXT NOT NULL DEFAULT '-',
                player_name TEXT NOT NULL,
                rating TEXT NOT NULL DEFAULT '-',
                info TEXT DEFAULT '',
                FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS entity_logos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                normalized_key TEXT NOT NULL,
                display_name TEXT NOT NULL,
                logo_path TEXT DEFAULT '',
                remote_url TEXT DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(entity_type, normalized_key)
            );
            """
        )

        # Migrasi aman untuk database lama
        migrations = {
            "leagues": [("logo_url", "TEXT DEFAULT ''")],
            "league_standings": [("logo_url", "TEXT DEFAULT ''")],
            "matches": [
                ("league_id", "INTEGER DEFAULT NULL"),
                ("tournament_logo", "TEXT DEFAULT ''"),
                ("home_logo", "TEXT DEFAULT ''"),
                ("away_logo", "TEXT DEFAULT ''"),
            ],
        }
        for table_name, columns in migrations.items():
            existing_cols = {
                row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
            }
            for col_name, col_def in columns:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")

        # Bersihkan skor yang sempat tersimpan dengan nol di depan (mis. '03' -> '3', '00' -> '0')
        for row in conn.execute("SELECT id, home_score, away_score FROM matches").fetchall():
            nh = normalize_score(row["home_score"])
            na = normalize_score(row["away_score"])
            if nh != row["home_score"] or na != row["away_score"]:
                conn.execute(
                    "UPDATE matches SET home_score = ?, away_score = ? WHERE id = ?",
                    (nh, na, row["id"]),
                )

        # Buat akun default admin jika belum ada
        existing = conn.execute(
            "SELECT id FROM users WHERE username = ?", ("admin",)
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO users (username, full_name, password_hash, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "admin",
                    "Administrator",
                    generate_password_hash("admin123"),
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
        conn.commit()


def normalize_score(value: Any) -> str:
    """Menghapus angka nol berlebih di depan skor (mis. '03' -> '3', '00' -> '0')."""
    text = str(value if value is not None else "-").strip()
    if not text:
        return "-"
    if text.isdigit():
        return str(int(text))
    return text


# --- Manajemen User ---

def create_user(username: str, full_name: str, password: str) -> tuple[bool, str]:
    username = username.strip().lower()
    full_name = full_name.strip()
    if not username or not full_name or len(password) < 4:
        return False, "Username, nama lengkap wajib diisi, dan password minimal 4 karakter."

    try:
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO users (username, full_name, password_hash, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    username,
                    full_name,
                    generate_password_hash(password),
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
            conn.commit()
        return True, "Registrasi berhasil! Silakan login."
    except sqlite3.IntegrityError:
        return False, "Username sudah digunakan. Pilih username lain."


def authenticate_user(username: str, password: str) -> dict[str, Any] | None:
    username = username.strip().lower()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row and check_password_hash(row["password_hash"], password):
        return dict(row)
    return None


def change_user_password(user_id: int, old_password: str, new_password: str) -> tuple[bool, str]:
    """Memverifikasi password lama dan memperbarui password user dengan hash baru."""
    if len(new_password) < 4:
        return False, "Password baru minimal 4 karakter."
    with get_connection() as conn:
        row = conn.execute("SELECT id, password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            return False, "Akun tidak ditemukan."
        if not check_password_hash(row["password_hash"], old_password):
            return False, "Password lama tidak sesuai."
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), user_id),
        )
        conn.commit()
    return True, "Password berhasil diperbarui."


# --- Manajemen Data Pertandingan ---

def save_scraped_match(
    data: dict[str, Any], scraped_by: str = "admin", league_id: int | None = None
) -> int:
    """Menyimpan 1 paket data pertandingan (header, statistik tim, & pemain) ke SQLite."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tournament = data.get("tournament", "-")
    home_team = data.get("home_team", "Unknown Home")
    away_team = data.get("away_team", "Unknown Away")

    with get_connection() as conn:
        tournament_logo = resolve_logo(
            conn, tournament, entity_type="league", preferred_url=data.get("tournament_logo", "")
        )
        home_logo = resolve_logo(
            conn, home_team, entity_type="team", preferred_url=data.get("home_logo", "")
        )
        away_logo = resolve_logo(
            conn, away_team, entity_type="team", preferred_url=data.get("away_logo", "")
        )

        cur = conn.execute(
            """
            INSERT INTO matches (
                league_id, tournament, tournament_logo, match_date,
                home_team, away_team, home_logo, away_logo,
                home_score, away_score, status, source_mode,
                search_query, scraped_by, scraped_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                league_id,
                tournament,
                tournament_logo,
                data.get("match_date", "-"),
                home_team,
                away_team,
                home_logo,
                away_logo,
                normalize_score(data.get("home_score", "-")),
                normalize_score(data.get("away_score", "-")),
                data.get("status", "-"),
                data.get("source_mode", "mobile_active_screen"),
                data.get("search_query", ""),
                scraped_by,
                now,
            ),
        )
        match_id = int(cur.lastrowid)

        for stat in data.get("stats", []):
            conn.execute(
                """
                INSERT INTO match_stats (match_id, stat_name, home_value, away_value)
                VALUES (?, ?, ?, ?)
                """,
                (
                    match_id,
                    stat.get("stat_name", ""),
                    str(stat.get("home_value", "-")),
                    str(stat.get("away_value", "-")),
                ),
            )

        for player in data.get("players", []):
            conn.execute(
                """
                INSERT INTO player_stats (match_id, team_side, player_name, rating, info)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    match_id,
                    player.get("team_side", "-"),
                    player.get("player_name", ""),
                    str(player.get("rating", "-")),
                    player.get("info", ""),
                ),
            )

        conn.commit()
    return match_id


# --- Manajemen Data Liga (Klasemen + Batch Pertandingan) ---

def save_scraped_league(data: dict[str, Any], scraped_by: str = "admin") -> tuple[int, list[int]]:
    """Menyimpan data liga, tabel klasemen, dan seluruh detail pertandingan batch yang terkait."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    league_name = data.get("league_name", "Unknown League")

    with get_connection() as conn:
        league_logo = resolve_logo(
            conn, league_name, entity_type="league", preferred_url=data.get("league_logo", "")
        )
        cur = conn.execute(
            """
            INSERT INTO leagues (
                league_name, season, country, logo_url, source_mode,
                source_url, scraped_by, scraped_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                league_name,
                data.get("season", "-"),
                data.get("country", "-"),
                league_logo,
                data.get("source_mode", "mobile_league"),
                data.get("source_url", ""),
                scraped_by,
                now,
            ),
        )
        league_id = int(cur.lastrowid)

        standings_rows = data.get("standings", [])
        prefetch_missing_logos(
            conn,
            [("team", r.get("team_name", "")) for r in standings_rows if not r.get("logo_url")],
        )

        for row in standings_rows:
            team_name = row.get("team_name", "-")
            team_logo = resolve_logo(
                conn, team_name, entity_type="team", preferred_url=row.get("logo_url", "")
            )
            conn.execute(
                """
                INSERT INTO league_standings (
                    league_id, rank, team_name, logo_url, played, wins,
                    draws, losses, goals, goal_diff, points
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    league_id,
                    int(row.get("rank", 0)),
                    team_name,
                    team_logo,
                    str(row.get("played", "-")),
                    str(row.get("wins", "-")),
                    str(row.get("draws", "-")),
                    str(row.get("losses", "-")),
                    str(row.get("goals", "-")),
                    str(row.get("goal_diff", "-")),
                    str(row.get("points", "-")),
                ),
            )

        for tp in data.get("top_players", []):
            conn.execute(
                """
                INSERT INTO league_top_players (
                    league_id, category, rank, player_name, position, stat_value
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    league_id,
                    tp.get("category", "-"),
                    int(tp.get("rank", 1)),
                    tp.get("player_name", "-"),
                    tp.get("position", "-"),
                    str(tp.get("stat_value", "-")),
                ),
            )
        conn.commit()

    match_ids: list[int] = []
    for match_data in data.get("matches", []):
        if not match_data.get("tournament") or match_data.get("tournament") == "-":
            match_data["tournament"] = league_name
        if not match_data.get("tournament_logo") and league_logo:
            match_data["tournament_logo"] = league_logo
        mid = save_scraped_match(match_data, scraped_by=scraped_by, league_id=league_id)
        match_ids.append(mid)

    return league_id, match_ids


def get_dashboard_summary() -> dict[str, int]:
    with get_connection() as conn:
        total_leagues = conn.execute("SELECT COUNT(*) FROM leagues").fetchone()[0]
        total_standings = conn.execute("SELECT COUNT(*) FROM league_standings").fetchone()[0]
        total_matches = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        total_stats = conn.execute("SELECT COUNT(*) FROM match_stats").fetchone()[0]
        total_players = conn.execute("SELECT COUNT(*) FROM player_stats").fetchone()[0]
    return {
        "total_leagues": total_leagues,
        "total_standings": total_standings,
        "total_matches": total_matches,
        "total_stats": total_stats,
        "total_players": total_players,
    }


def get_hall_of_fame(limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    limit = max(0, limit)
    with get_connection() as conn:
        top_rated_players = conn.execute(
            """
            SELECT p.player_name, p.rating, p.team_side, m.home_team, m.away_team,
                   m.tournament, m.id AS match_id
            FROM player_stats p
            JOIN matches m ON m.id = p.match_id
            WHERE CAST(REPLACE(p.rating, ',', '.') AS REAL) > 0
            ORDER BY CAST(REPLACE(p.rating, ',', '.') AS REAL) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        top_scorers = conn.execute(
            """
            SELECT tp.player_name, tp.position, tp.stat_value, l.league_name,
                   l.season, l.id AS league_id
            FROM league_top_players tp
            JOIN leagues l ON l.id = tp.league_id
            WHERE tp.category LIKE '%Scorer%'
            ORDER BY CAST(tp.stat_value AS INTEGER) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return {
        "top_rated_players": [dict(row) for row in top_rated_players],
        "top_scorers": [dict(row) for row in top_scorers],
    }


def _attach_cached_league_logos(conn: sqlite3.Connection, leagues: list[dict[str, Any]]) -> None:
    for item in leagues:
        if not item.get("logo_url"):
            item["logo_url"] = resolve_logo(
                conn, item.get("league_name", ""), entity_type="league", allow_remote=False
            )


def _attach_cached_match_logos(conn: sqlite3.Connection, matches: list[dict[str, Any]]) -> None:
    for item in matches:
        item["home_score"] = normalize_score(item.get("home_score"))
        item["away_score"] = normalize_score(item.get("away_score"))
        if not item.get("tournament_logo"):
            item["tournament_logo"] = resolve_logo(
                conn, item.get("tournament", ""), entity_type="league", allow_remote=False
            )
        if not item.get("home_logo"):
            item["home_logo"] = resolve_logo(
                conn, item.get("home_team", ""), entity_type="team", allow_remote=False
            )
        if not item.get("away_logo"):
            item["away_logo"] = resolve_logo(
                conn, item.get("away_team", ""), entity_type="team", allow_remote=False
            )


def backfill_missing_logos() -> dict[str, int]:
    """Mengisi otomatis logo liga & tim yang masih kosong pada database yang sudah ada."""
    updated = {"leagues": 0, "teams": 0, "matches": 0}
    with get_connection() as conn:
        leagues_rows = conn.execute("SELECT id, league_name, logo_url FROM leagues").fetchall()
        standings_rows = conn.execute("SELECT id, team_name, logo_url FROM league_standings").fetchall()
        matches_rows = conn.execute(
            "SELECT id, tournament, tournament_logo, home_team, home_logo, away_team, away_logo FROM matches"
        ).fetchall()

        pending_items: list[tuple[str, str]] = []
        for row in leagues_rows:
            if not row["logo_url"]:
                pending_items.append(("league", row["league_name"]))
        for row in standings_rows:
            if not row["logo_url"]:
                pending_items.append(("team", row["team_name"]))
        for row in matches_rows:
            if not row["tournament_logo"]:
                pending_items.append(("league", row["tournament"]))
            if not row["home_logo"]:
                pending_items.append(("team", row["home_team"]))
            if not row["away_logo"]:
                pending_items.append(("team", row["away_team"]))

        prefetch_missing_logos(conn, pending_items)

        for row in leagues_rows:
            if not row["logo_url"]:
                logo = resolve_logo(conn, row["league_name"], entity_type="league", allow_remote=False)
                if logo:
                    conn.execute("UPDATE leagues SET logo_url = ? WHERE id = ?", (logo, row["id"]))
                    updated["leagues"] += 1

        for row in standings_rows:
            if not row["logo_url"]:
                logo = resolve_logo(conn, row["team_name"], entity_type="team", allow_remote=False)
                if logo:
                    conn.execute("UPDATE league_standings SET logo_url = ? WHERE id = ?", (logo, row["id"]))
                    updated["teams"] += 1

        for row in matches_rows:
            t_logo = row["tournament_logo"] or resolve_logo(
                conn, row["tournament"], entity_type="league", allow_remote=False
            )
            h_logo = row["home_logo"] or resolve_logo(
                conn, row["home_team"], entity_type="team", allow_remote=False
            )
            a_logo = row["away_logo"] or resolve_logo(
                conn, row["away_team"], entity_type="team", allow_remote=False
            )
            if (t_logo != (row["tournament_logo"] or "")) or (h_logo != (row["home_logo"] or "")) or (a_logo != (row["away_logo"] or "")):
                conn.execute(
                    "UPDATE matches SET tournament_logo = ?, home_logo = ?, away_logo = ? WHERE id = ?",
                    (t_logo, h_logo, a_logo, row["id"]),
                )
                updated["matches"] += 1
        conn.commit()
    return updated


def get_all_leagues() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT l.*,
                   (SELECT COUNT(*) FROM league_standings s WHERE s.league_id = l.id) AS teams_count,
                   (SELECT COUNT(*) FROM league_top_players tp WHERE tp.league_id = l.id) AS top_players_count,
                   (SELECT COUNT(*) FROM matches m WHERE m.league_id = l.id) AS matches_count
            FROM leagues l
            ORDER BY l.id DESC
            """
        ).fetchall()
        result = [dict(r) for r in rows]
        _attach_cached_league_logos(conn, result)
    return result


def get_league_detail(league_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        league = conn.execute(
            "SELECT * FROM leagues WHERE id = ?", (league_id,)
        ).fetchone()
        if not league:
            return None
        standings = conn.execute(
            "SELECT * FROM league_standings WHERE league_id = ? ORDER BY rank ASC, id ASC",
            (league_id,),
        ).fetchall()
        top_players_rows = conn.execute(
            "SELECT * FROM league_top_players WHERE league_id = ? ORDER BY id ASC",
            (league_id,),
        ).fetchall()
        matches = conn.execute(
            """
            SELECT m.*,
                   (SELECT COUNT(*) FROM match_stats s WHERE s.match_id = m.id) AS stats_count,
                   (SELECT COUNT(*) FROM player_stats p WHERE p.match_id = m.id) AS players_count
            FROM matches m
            WHERE m.league_id = ?
            ORDER BY m.id DESC
            """,
            (league_id,),
        ).fetchall()

        league_dict = dict(league)
        _attach_cached_league_logos(conn, [league_dict])
        standings_list = [dict(s) for s in standings]
        for st in standings_list:
            if not st.get("logo_url"):
                st["logo_url"] = resolve_logo(
                    conn, st.get("team_name", ""), entity_type="team", allow_remote=False
                )
        matches_list = [dict(m) for m in matches]
        _attach_cached_match_logos(conn, matches_list)

    # Kelompokkan top_players per kategori agar mudah dirender di halaman Detail Liga
    best_cat = "Pemain Terbaik Musim Ini (Rating)"
    category_order = [
        "Top Scorer (Gol)",
        "Top Assist",
        "Gol Penalti",
        "Gol Tendangan Bebas",
    ]
    best_players: list[dict[str, Any]] = []
    top_players_grouped: dict[str, list[dict[str, Any]]] = {c: [] for c in category_order}
    for r in top_players_rows:
        item = dict(r)
        cat = item["category"]
        if cat == best_cat:
            best_players.append(item)
        else:
            top_players_grouped.setdefault(cat, []).append(item)

    return {
        "league": league_dict,
        "standings": standings_list,
        "best_players": best_players,
        "top_players": [dict(r) for r in top_players_rows],
        "top_players_grouped": top_players_grouped,
        "matches": matches_list,
    }


def delete_league(league_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM leagues WHERE id = ?", (league_id,))
        conn.commit()


def get_all_matches() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT m.*,
                   (SELECT COUNT(*) FROM match_stats s WHERE s.match_id = m.id) AS stats_count,
                   (SELECT COUNT(*) FROM player_stats p WHERE p.match_id = m.id) AS players_count
            FROM matches m
            ORDER BY m.id DESC
            """
        ).fetchall()
        result = [dict(r) for r in rows]
        _attach_cached_match_logos(conn, result)
    return result


def get_match_detail(match_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        match = conn.execute(
            "SELECT * FROM matches WHERE id = ?", (match_id,)
        ).fetchone()
        if not match:
            return None
        stats = conn.execute(
            "SELECT * FROM match_stats WHERE match_id = ? ORDER BY id ASC",
            (match_id,),
        ).fetchall()
        players = conn.execute(
            "SELECT * FROM player_stats WHERE match_id = ? ORDER BY CAST(rating AS REAL) DESC, id ASC",
            (match_id,),
        ).fetchall()
        match_dict = dict(match)
        _attach_cached_match_logos(conn, [match_dict])
    return {
        "match": match_dict,
        "stats": [dict(s) for s in stats],
        "players": [dict(p) for p in players],
    }


def delete_match(match_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM matches WHERE id = ?", (match_id,))
        conn.commit()


def get_comparable_teams() -> list[dict[str, Any]]:
    """Mengambil daftar tim dari tabel klasemen terbaru untuk fitur Bandingkan 2 Tim."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT ls.id, ls.league_id, ls.rank, ls.team_name, ls.played, ls.wins,
                   ls.draws, ls.losses, ls.goals, ls.goal_diff, ls.points,
                   l.league_name, l.season
            FROM league_standings ls
            JOIN leagues l ON l.id = ls.league_id
            ORDER BY ls.league_id DESC, ls.rank ASC
            """
        ).fetchall()
    seen: set[tuple[str, str, str]] = set()
    teams: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        key = (
            (item.get("team_name") or "").strip().lower(),
            (item.get("league_name") or "").strip().lower(),
            (item.get("season") or "").strip().lower(),
        )
        if not key[0] or key in seen:
            continue
        seen.add(key)
        item["label"] = f"{item['team_name']} — {item['league_name']} ({item['season']})"
        teams.append(item)
    return teams
