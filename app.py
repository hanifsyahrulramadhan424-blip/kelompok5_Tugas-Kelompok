"""Aplikasi Web Dashboard & Login Flask untuk SofaScore Scraper (Mobile & Web, Pertandingan & Liga)."""

from functools import wraps
import io
import os
import re
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
import pandas as pd

from src.database import (
    authenticate_user,
    backfill_missing_logos,
    change_user_password,
    create_user,
    delete_league,
    delete_match,
    get_all_leagues,
    get_all_matches,
    get_comparable_teams,
    get_connection,
    get_dashboard_summary,
    get_hall_of_fame,
    get_league_detail,
    get_match_detail,
    init_db,
    save_scraped_league,
    save_scraped_match,
)
from src.scraper import SofaScoreMobileScraper, check_device_status
from src.web_scraper import (
    check_web_scraper_ready,
    scrape_sofascore_league_web,
    scrape_sofascore_web,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "sofascore-mobile-scraper-secret-key-ubah-di-produksi")

init_db()


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Silakan login terlebih dahulu untuk mengakses dashboard.", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        user = authenticate_user(username, password)
        if user:
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["full_name"] = user["full_name"]
            flash(f"Selamat datang, {user['full_name']}!", "success")
            return redirect(url_for("dashboard"))
        flash("Username atau password salah.", "danger")

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "")
        full_name = request.form.get("full_name", "")
        password = request.form.get("password", "")
        ok, msg = create_user(username, full_name, password)
        flash(msg, "success" if ok else "danger")
        if ok:
            return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Anda berhasil logout.", "info")
    return redirect(url_for("login"))


@app.route("/change-password", methods=["POST"])
@login_required
def change_password():
    old_pw = request.form.get("old_password", "")
    new_pw = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")
    if new_pw != confirm_pw:
        flash("Konfirmasi password baru tidak cocok.", "danger")
        return redirect(request.referrer or url_for("dashboard"))

    ok, msg = change_user_password(int(session["user_id"]), old_pw, new_pw)
    flash(msg, "success" if ok else "danger")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/")
@login_required
def dashboard():
    summary = get_dashboard_summary()
    leagues = get_all_leagues()
    matches = get_all_matches()
    device_status = check_device_status()
    web_status = check_web_scraper_ready()
    return render_template(
        "dashboard.html",
        summary=summary,
        leagues=leagues,
        matches=matches,
        hall_of_fame=get_hall_of_fame(5),
        compare_teams=get_comparable_teams(),
        device_status=device_status,
        web_status=web_status,
    )


@app.route("/scrape", methods=["POST"])
@login_required
def trigger_scrape():
    mode = request.form.get("mode", "active_screen")
    query = request.form.get("query", "").strip()
    web_url = request.form.get("web_url", "").strip()
    team_filter = request.form.get("team_filter", "").strip()
    try:
        match_limit = max(0, min(5, int(request.form.get("match_limit", "2"))))
    except ValueError:
        match_limit = 2

    user_name = session.get("username", "admin")

    try:
        # --- Mode Scraping Level Liga (Gabungan Klasemen + Batch Detail Pertandingan) ---
        if mode in {"mobile_league", "web_league"}:
            if mode == "web_league":
                if not web_url:
                    flash("Masukkan URL halaman Liga SofaScore terlebih dahulu.", "warning")
                    return redirect(url_for("dashboard"))
                league_data = scrape_sofascore_league_web(
                    web_url, match_limit=match_limit, team_filter=team_filter
                )
            else:
                scraper = SofaScoreMobileScraper()
                league_data = scraper.scrape_current_league(
                    match_limit=match_limit, team_filter=team_filter
                )

            league_id, match_ids = save_scraped_league(league_data, scraped_by=user_name)
            source_label = "Web" if mode == "web_league" else "Mobile"
            flash(
                f"Scraping Liga ({source_label}) berhasil! {league_data['league_name']} — "
                f"{len(league_data['standings'])} tim klasemen, "
                f"{len(league_data.get('top_players', []))} top statistik pemain, & "
                f"{len(match_ids)} detail pertandingan berhasil disimpan.",
                "success",
            )
            return redirect(url_for("league_detail", league_id=league_id))

        # --- Mode Scraping Level Pertandingan Tunggal ---
        if mode == "web_url":
            if not web_url:
                flash("Masukkan URL pertandingan SofaScore terlebih dahulu.", "warning")
                return redirect(url_for("dashboard"))
            data = scrape_sofascore_web(web_url)
        else:
            scraper = SofaScoreMobileScraper()
            if mode == "search" and query:
                data = scraper.open_sofascore_and_search(query)
            else:
                data = scraper.scrape_current_match()

        match_id = save_scraped_match(data, scraped_by=user_name)
        source_label = "Web" if data.get("source_mode") == "web_url" else "Mobile"
        flash(
            f"Scraping ({source_label}) berhasil! {data['home_team']} {data['home_score']} - "
            f"{data['away_score']} {data['away_team']} "
            f"({len(data['stats'])} statistik, {len(data['players'])} pemain).",
            "success",
        )
        return redirect(url_for("match_detail", match_id=match_id))

    except Exception as exc:
        flash(f"Scraping gagal: {exc}", "danger")
        return redirect(url_for("dashboard"))


@app.route("/league/<int:league_id>")
@login_required
def league_detail(league_id: int):
    detail = get_league_detail(league_id)
    if not detail:
        flash("Data liga tidak ditemukan.", "warning")
        return redirect(url_for("dashboard"))
    return render_template("league_detail.html", **detail)


@app.route("/league/<int:league_id>/delete", methods=["POST"])
@login_required
def remove_league(league_id: int):
    delete_league(league_id)
    flash("Data liga berhasil dihapus.", "info")
    return redirect(url_for("dashboard"))


@app.route("/match/<int:match_id>")
@login_required
def match_detail(match_id: int):
    detail = get_match_detail(match_id)
    if not detail:
        flash("Data pertandingan tidak ditemukan.", "warning")
        return redirect(url_for("dashboard"))

    players = detail.get("players", [])
    home_ratings = []
    away_ratings = []
    motm_player = None
    best_rating = -1.0

    for p in players:
        raw = str(p.get("rating", "")).strip().replace(",", ".")
        m_num = re.search(r"\d+(?:\.\d+)?", raw)
        r_val = float(m_num.group(0)) if m_num else 0.0
        p["rating_num"] = r_val
        if r_val > 0:
            if p.get("team_side") == "Home":
                home_ratings.append(r_val)
            elif p.get("team_side") == "Away":
                away_ratings.append(r_val)
            if r_val > best_rating:
                best_rating = r_val
                motm_player = p

    detail["motm_player"] = motm_player
    detail["avg_home_rating"] = round(sum(home_ratings) / len(home_ratings), 2) if home_ratings else None
    detail["avg_away_rating"] = round(sum(away_ratings) / len(away_ratings), 2) if away_ratings else None
    return render_template("match_detail.html", **detail)


@app.route("/match/<int:match_id>/delete", methods=["POST"])
@login_required
def remove_match(match_id: int):
    delete_match(match_id)
    flash("Data pertandingan berhasil dihapus.", "info")
    return redirect(url_for("dashboard"))


@app.route("/export/<table_name>")
@login_required
def export_csv(table_name: str):
    allowed = {
        "leagues",
        "league_standings",
        "league_top_players",
        "matches",
        "match_stats",
        "player_stats",
    }
    if table_name not in allowed:
        flash("Tabel export tidak valid.", "danger")
        return redirect(url_for("dashboard"))

    league_id = request.args.get("league_id", type=int)
    match_id = request.args.get("match_id", type=int)

    query = f"SELECT * FROM {table_name}"
    params: list = []
    suffix = ""

    if league_id is not None:
        if table_name == "leagues":
            query += " WHERE id = ?"
            params.append(league_id)
            suffix = f"_liga_{league_id}"
        elif table_name in {"league_standings", "league_top_players", "matches"}:
            query += " WHERE league_id = ?"
            params.append(league_id)
            suffix = f"_liga_{league_id}"
    elif match_id is not None:
        if table_name == "matches":
            query += " WHERE id = ?"
            params.append(match_id)
            suffix = f"_match_{match_id}"
        elif table_name in {"match_stats", "player_stats"}:
            query += " WHERE match_id = ?"
            params.append(match_id)
            suffix = f"_match_{match_id}"

    with get_connection() as conn:
        df = pd.read_sql_query(query, conn, params=params)

    # Cegah Excel mengubah pecahan seperti "8/8", "7/9", "2/14", atau musim "24/25" menjadi tanggal
    slash_ratio_re = re.compile(r"^\d{1,2}/\d{1,2}$")
    for col in df.columns:
        if pd.api.types.is_string_dtype(df[col]) or df[col].dtype == object:
            df[col] = df[col].apply(
                lambda v: f'="{v.strip()}"' if isinstance(v, str) and slash_ratio_re.match(v.strip()) else v
            )

    buf = io.StringIO()
    df.to_csv(buf, index=False)
    # Tambahkan UTF-8 BOM (\ufeff) agar Excel membaca huruf aksen (é, á, í, ñ) dengan benar
    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        csv_bytes,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=sofascore_{table_name}{suffix}.csv"},
    )


@app.route("/export-excel")
@login_required
def export_excel():
    """Ekspor multi-sheet ke Microsoft Excel (.xlsx) untuk seluruh data atau spesifik 1 liga."""
    from openpyxl.styles import Font, PatternFill

    league_id = request.args.get("league_id", type=int)
    if league_id is not None:
        sheets = [
            ("Info Liga", "SELECT * FROM leagues WHERE id = ?", [league_id]),
            ("Klasemen", "SELECT * FROM league_standings WHERE league_id = ? ORDER BY rank ASC", [league_id]),
            ("Top Pemain", "SELECT * FROM league_top_players WHERE league_id = ? ORDER BY category, rank ASC", [league_id]),
            ("Pertandingan", "SELECT * FROM matches WHERE league_id = ? ORDER BY id DESC", [league_id]),
        ]
        filename = f"sofascore_liga_{league_id}.xlsx"
    else:
        sheets = [
            ("Leagues", "SELECT * FROM leagues ORDER BY id DESC", []),
            ("Standings", "SELECT * FROM league_standings ORDER BY league_id DESC, rank ASC", []),
            ("Top Players", "SELECT * FROM league_top_players ORDER BY league_id DESC, category, rank ASC", []),
            ("Matches", "SELECT * FROM matches ORDER BY id DESC", []),
            ("Match Stats", "SELECT * FROM match_stats ORDER BY match_id DESC, id ASC", []),
            ("Player Stats", "SELECT * FROM player_stats ORDER BY match_id DESC, id ASC", []),
        ]
        filename = "sofascore_all_data.xlsx"

    output = io.BytesIO()
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    with get_connection() as conn, pd.ExcelWriter(output, engine="openpyxl") as writer:
        for sheet_name, query, params in sheets:
            df = pd.read_sql_query(query, conn, params=params)
            df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
            ws = writer.sheets[sheet_name[:31]]
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
            for col in ws.columns:
                max_len = max((len(str(c.value or "")) for c in col), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 10), 42)

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


_LOGO_PALETTE = [
    "linear-gradient(135deg, #374df5, #2563eb)",
    "linear-gradient(135deg, #0ea5e9, #0284c7)",
    "linear-gradient(135deg, #10b981, #059669)",
    "linear-gradient(135deg, #f59e0b, #d97706)",
    "linear-gradient(135deg, #f43f5e, #e11d48)",
    "linear-gradient(135deg, #8b5cf6, #6d28d9)",
    "linear-gradient(135deg, #14b8a6, #0f766e)",
    "linear-gradient(135deg, #ec4899, #be185d)",
]


@app.template_global()
def entity_initials(name: str) -> str:
    words = [w for w in re.sub(r"[^A-Za-z0-9\s]", " ", name or "").split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


@app.template_global()
def entity_accent(name: str) -> str:
    val = sum(ord(ch) for ch in (name or "x").lower())
    return _LOGO_PALETTE[val % len(_LOGO_PALETTE)]


@app.template_global()
def rating_class(val) -> str:
    raw = str(val if val is not None else "").strip().replace(",", ".")
    m = re.search(r"\d+(?:\.\d+)?", raw)
    num = float(m.group(0)) if m else 0.0
    if num >= 10.0:
        return "rating-perfect"
    if num >= 8.5:
        return "rating-elite"
    if num >= 7.0:
        return "rating-great"
    if num >= 6.0:
        return "rating-avg"
    return "rating-low"


@app.route("/logos/refresh", methods=["POST"])
@login_required
def refresh_logos():
    counts = backfill_missing_logos()
    flash(
        f"Sinkronisasi logo selesai ({counts['leagues']} liga, {counts['teams']} tim klasemen, {counts['matches']} laga diperbarui).",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/health")
def health_check():
    return jsonify({"status": "ok"}), 200


@app.route("/api/device-status")
@login_required
def api_device_status():
    return jsonify(check_device_status())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    host = os.environ.get("HOST", "127.0.0.1")
    debug = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    app.run(debug=debug, host=host, port=port)
