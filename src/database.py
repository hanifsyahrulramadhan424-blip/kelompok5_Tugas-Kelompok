"""Modul manajemen database SQLite untuk user autentikasi dan hasil scraping SofaScore (Pertandingan & Liga)."""

from datetime import datetime
import os
from pathlib import Path
import shutil
import sqlite3
from typing import Any
from werkzeug.security import check_password_hash, generate_password_hash

from src.logo_resolver import resolve_logo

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


# --- Manajemen Data Pertandingan ---

def save_scraped_match(
    data: dict[str, Any], scraped_by: str = "admin", league_id: int | None = None
) -> int:
    """Menyimpan 1 paket data pertandingan (header, statistik tim, & pemain) ke SQLite."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO matches (
                league_id, tournament, match_date, home_team, away_team,
                home_score, away_score, status, source_mode,
                search_query, scraped_by, scraped_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                league_id,
                data.get("tournament", "-"),
                data.get("match_date", "-"),
                data.get("home_team", "Unknown Home"),
                data.get("away_team", "Unknown Away"),
                str(data.get("home_score", "-")),
                str(data.get("away_score", "-")),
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
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO leagues (
                league_name, season, country, source_mode,
                source_url, scraped_by, scraped_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("league_name", "Unknown League"),
                data.get("season", "-"),
                data.get("country", "-"),
                data.get("source_mode", "mobile_league"),
                data.get("source_url", ""),
                scraped_by,
                now,
            ),
        )
        league_id = int(cur.lastrowid)

        for row in data.get("standings", []):
            conn.execute(
                """
                INSERT INTO league_standings (
                    league_id, rank, team_name, played, wins,
                    draws, losses, goals, goal_diff, points
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    league_id,
                    int(row.get("rank", 0)),
                    row.get("team_name", "-"),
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
            match_data["tournament"] = data.get("league_name", "-")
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
    return [dict(r) for r in rows]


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
        "league": dict(league),
        "standings": [dict(s) for s in standings],
        "best_players": best_players,
        "top_players": [dict(r) for r in top_players_rows],
        "top_players_grouped": top_players_grouped,
        "matches": [dict(m) for m in matches],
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
    return [dict(r) for r in rows]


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
    return {
        "match": dict(match),
        "stats": [dict(s) for s in stats],
        "players": [dict(p) for p in players],
    }


def delete_match(match_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM matches WHERE id = ?", (match_id,))
        conn.commit()
