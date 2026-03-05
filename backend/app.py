import os
import json
import logging
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, redirect, request, session, url_for, jsonify, render_template_string
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool
from apscheduler.schedulers.background import BackgroundScheduler

try:
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import Flow
    from googleapiclient.discovery import build
    GSC_AVAILABLE = True
except ImportError:
    GSC_AVAILABLE = False

# ── Config ──────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "change-me-secret")
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"  # dev only – allow http

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://seo_admin:seo_secure_2024@localhost:5433/seo_tool")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
FETCH_INTERVAL = int(os.getenv("FETCH_INTERVAL_HOURS", "6"))
TOKEN_DIR = os.getenv("TOKEN_DIR", "/app/tokens")
TOKEN_FILE = os.path.join(TOKEN_DIR, "gsc_tokens.json")
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]

engine = create_engine(DATABASE_URL, poolclass=QueuePool, pool_size=5, max_overflow=10)


# ── Token persistence ───────────────────────────────────────────────────────
def save_tokens(creds):
    os.makedirs(TOKEN_DIR, exist_ok=True)
    data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "expiry": creds.expiry.isoformat() if creds.expiry else None,
    }
    with open(TOKEN_FILE, "w") as f:
        json.dump(data, f)
    logger.info("Tokens saved to %s", TOKEN_FILE)


def load_tokens():
    if not os.path.exists(TOKEN_FILE):
        return None
    with open(TOKEN_FILE) as f:
        data = json.load(f)
    creds = Credentials(
        token=data["token"],
        refresh_token=data.get("refresh_token"),
        token_uri=data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=data.get("client_id", GOOGLE_CLIENT_ID),
        client_secret=data.get("client_secret", GOOGLE_CLIENT_SECRET),
        scopes=SCOPES,
    )
    return creds


def get_gsc_service():
    creds = load_tokens()
    if not creds:
        return None
    if creds.expired and creds.refresh_token:
        from google.auth.transport.requests import Request
        creds.refresh(Request())
        save_tokens(creds)
    return build("searchconsole", "v1", credentials=creds)


# ── OAuth routes ────────────────────────────────────────────────────────────
@app.route("/auth/login")
def auth_login():
    if not GSC_AVAILABLE:
        return "Google API libraries not installed", 500
    flow = Flow.from_client_config(
        {"web": {
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }},
        scopes=SCOPES,
        redirect_uri=request.url_root.rstrip("/") + "/auth/callback",
    )
    auth_url, state = flow.authorization_url(access_type="offline", prompt="consent")
    session["oauth_state"] = state
    return redirect(auth_url)


@app.route("/auth/callback")
def auth_callback():
    flow = Flow.from_client_config(
        {"web": {
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }},
        scopes=SCOPES,
        redirect_uri=request.url_root.rstrip("/") + "/auth/callback",
        state=session.get("oauth_state"),
    )
    flow.fetch_token(authorization_response=request.url)
    save_tokens(flow.credentials)
    # auto-discover and store sites
    try:
        svc = build("searchconsole", "v1", credentials=flow.credentials)
        sites = svc.sites().list().execute().get("siteEntry", [])
        with engine.begin() as conn:
            for s in sites:
                conn.execute(text("""
                    INSERT INTO sites (site_url, display_name, permission_level)
                    VALUES (:url, :name, :perm)
                    ON CONFLICT (site_url) DO UPDATE SET permission_level = :perm
                """), {"url": s["siteUrl"], "name": s["siteUrl"], "perm": s.get("permissionLevel", "")})
        logger.info("Discovered %d sites from GSC", len(sites))
    except Exception as e:
        logger.error("Site discovery error: %s", e)
    return redirect("/")


@app.route("/auth/status")
def auth_status():
    creds = load_tokens()
    return jsonify({"authenticated": creds is not None})


# ── Data fetching ───────────────────────────────────────────────────────────
def fetch_site_data(site_id, site_url, svc, days=7):
    end = datetime.utcnow().strftime("%Y-%m-%d")
    start = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")
    logger.info("Fetching data for %s from %s to %s", site_url, start, end)

    rows_total = 0

    # 1) Search analytics by query + page + device + country + date
    try:
        body = {
            "startDate": start, "endDate": end,
            "dimensions": ["query", "page", "device", "country", "date"],
            "rowLimit": 25000,
        }
        result = svc.searchanalytics().query(siteUrl=site_url, body=body).execute()
        rows = result.get("rows", [])
        with engine.begin() as conn:
            for row in rows:
                keys = row.get("keys", [])
                conn.execute(text("""
                    INSERT INTO search_analytics
                        (site_id, query, page, device, country, fetch_date, clicks, impressions, ctr, position)
                    VALUES (:sid, :q, :p, :dev, :co, :fd, :cl, :imp, :ctr, :pos)
                    ON CONFLICT (site_id, fetch_date, query, page, device, country)
                    DO UPDATE SET clicks=:cl, impressions=:imp, ctr=:ctr, position=:pos
                """), {
                    "sid": site_id, "q": keys[0], "p": keys[1],
                    "dev": keys[2], "co": keys[3], "fd": keys[4],
                    "cl": row.get("clicks", 0), "imp": row.get("impressions", 0),
                    "ctr": row.get("ctr", 0.0), "pos": row.get("position", 0.0),
                })
        rows_total += len(rows)
    except Exception as e:
        logger.error("Search analytics fetch error for %s: %s", site_url, e)

    # 2) Aggregate daily metrics
    try:
        body2 = {
            "startDate": start, "endDate": end,
            "dimensions": ["date"],
            "rowLimit": 500,
        }
        result2 = svc.searchanalytics().query(siteUrl=site_url, body=body2).execute()
        daily_rows = result2.get("rows", [])
        with engine.begin() as conn:
            for row in daily_rows:
                d = row["keys"][0]
                # count unique queries/pages for that date
                uq = conn.execute(text("""
                    SELECT COUNT(DISTINCT query), COUNT(DISTINCT page)
                    FROM search_analytics WHERE site_id=:sid AND fetch_date=:d
                """), {"sid": site_id, "d": d}).fetchone()
                conn.execute(text("""
                    INSERT INTO daily_metrics (site_id, metric_date, total_clicks, total_impressions, avg_ctr, avg_position, unique_queries, unique_pages)
                    VALUES (:sid, :d, :cl, :imp, :ctr, :pos, :uq, :up)
                    ON CONFLICT (site_id, metric_date)
                    DO UPDATE SET total_clicks=:cl, total_impressions=:imp, avg_ctr=:ctr, avg_position=:pos, unique_queries=:uq, unique_pages=:up
                """), {
                    "sid": site_id, "d": d,
                    "cl": row.get("clicks", 0), "imp": row.get("impressions", 0),
                    "ctr": row.get("ctr", 0.0), "pos": row.get("position", 0.0),
                    "uq": uq[0] if uq else 0, "up": uq[1] if uq else 0,
                })
    except Exception as e:
        logger.error("Daily metrics error for %s: %s", site_url, e)

    # 3) Page performance aggregation
    try:
        body3 = {
            "startDate": start, "endDate": end,
            "dimensions": ["page", "date"],
            "rowLimit": 25000,
        }
        result3 = svc.searchanalytics().query(siteUrl=site_url, body=body3).execute()
        page_rows = result3.get("rows", [])
        with engine.begin() as conn:
            for row in page_rows:
                conn.execute(text("""
                    INSERT INTO page_performance (site_id, page_url, fetch_date, clicks, impressions, avg_ctr, avg_position)
                    VALUES (:sid, :p, :d, :cl, :imp, :ctr, :pos)
                    ON CONFLICT (site_id, page_url, fetch_date)
                    DO UPDATE SET clicks=:cl, impressions=:imp, avg_ctr=:ctr, avg_position=:pos
                """), {
                    "sid": site_id, "p": row["keys"][0], "d": row["keys"][1],
                    "cl": row.get("clicks", 0), "imp": row.get("impressions", 0),
                    "ctr": row.get("ctr", 0.0), "pos": row.get("position", 0.0),
                })
    except Exception as e:
        logger.error("Page performance error for %s: %s", site_url, e)

    # 4) Keyword tracking
    try:
        body4 = {
            "startDate": start, "endDate": end,
            "dimensions": ["query", "date"],
            "rowLimit": 25000,
        }
        result4 = svc.searchanalytics().query(siteUrl=site_url, body=body4).execute()
        kw_rows = result4.get("rows", [])
        with engine.begin() as conn:
            for row in kw_rows:
                conn.execute(text("""
                    INSERT INTO keyword_tracking (site_id, keyword, fetch_date, clicks, impressions, ctr, position)
                    VALUES (:sid, :kw, :d, :cl, :imp, :ctr, :pos)
                    ON CONFLICT (site_id, keyword, fetch_date)
                    DO UPDATE SET clicks=:cl, impressions=:imp, ctr=:ctr, position=:pos
                """), {
                    "sid": site_id, "kw": row["keys"][0], "d": row["keys"][1],
                    "cl": row.get("clicks", 0), "imp": row.get("impressions", 0),
                    "ctr": row.get("ctr", 0.0), "pos": row.get("position", 0.0),
                })
    except Exception as e:
        logger.error("Keyword tracking error for %s: %s", site_url, e)

    # 5) Sitemaps
    try:
        smaps = svc.sitemaps().list(siteUrl=site_url).execute().get("sitemap", [])
        with engine.begin() as conn:
            for sm in smaps:
                conn.execute(text("""
                    INSERT INTO sitemaps (site_id, sitemap_url, sitemap_type, is_pending, warnings, errors)
                    VALUES (:sid, :url, :t, :pending, :w, :e)
                    ON CONFLICT (site_id, sitemap_url)
                    DO UPDATE SET sitemap_type=:t, is_pending=:pending, warnings=:w, errors=:e
                """), {
                    "sid": site_id, "url": sm.get("path", ""),
                    "t": sm.get("type", ""), "pending": sm.get("isPending", False),
                    "w": sm.get("warnings", 0), "e": sm.get("errors", 0),
                })
    except Exception as e:
        logger.error("Sitemaps error for %s: %s", site_url, e)

    # Log fetch
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO fetch_log (site_id, fetch_type, start_date, end_date, rows_fetched, status)
            VALUES (:sid, 'full', :s, :e, :r, 'success')
        """), {"sid": site_id, "s": start, "e": end, "r": rows_total})
        conn.execute(text("UPDATE sites SET last_fetch = NOW() WHERE id = :sid"), {"sid": site_id})

    logger.info("Fetched %d rows for %s", rows_total, site_url)
    return rows_total


def fetch_all_sites(days=7):
    svc = get_gsc_service()
    if not svc:
        logger.warning("No GSC credentials available, skipping fetch")
        return
    with engine.connect() as conn:
        sites = conn.execute(text("SELECT id, site_url FROM sites WHERE is_active = TRUE")).fetchall()
    for site in sites:
        try:
            fetch_site_data(site[0], site[1], svc, days=days)
        except Exception as e:
            logger.error("Error fetching %s: %s", site[1], e)
            with engine.begin() as conn:
                conn.execute(text("""
                    INSERT INTO fetch_log (site_id, fetch_type, status, error_message)
                    VALUES (:sid, 'full', 'error', :err)
                """), {"sid": site[0], "err": str(e)})


# ── API endpoints ───────────────────────────────────────────────────────────
@app.route("/api/sites")
def api_sites():
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, site_url, display_name, last_fetch, is_active FROM sites ORDER BY site_url")).fetchall()
    return jsonify([{"id": r[0], "site_url": r[1], "display_name": r[2],
                     "last_fetch": r[3].isoformat() if r[3] else None, "is_active": r[4]} for r in rows])


@app.route("/api/sites/<int:site_id>/toggle", methods=["POST"])
def api_toggle_site(site_id):
    with engine.begin() as conn:
        conn.execute(text("UPDATE sites SET is_active = NOT is_active WHERE id = :id"), {"id": site_id})
    return jsonify({"ok": True})


@app.route("/api/fetch", methods=["POST"])
def api_fetch():
    days = request.json.get("days", 7) if request.is_json else 7
    try:
        fetch_all_sites(days=days)
        return jsonify({"ok": True, "message": f"Fetched data for last {days} days"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/fetch/<int:site_id>", methods=["POST"])
def api_fetch_site(site_id):
    days = request.json.get("days", 7) if request.is_json else 7
    svc = get_gsc_service()
    if not svc:
        return jsonify({"ok": False, "error": "Not authenticated"}), 401
    with engine.connect() as conn:
        site = conn.execute(text("SELECT id, site_url FROM sites WHERE id = :id"), {"id": site_id}).fetchone()
    if not site:
        return jsonify({"ok": False, "error": "Site not found"}), 404
    try:
        n = fetch_site_data(site[0], site[1], svc, days=days)
        return jsonify({"ok": True, "rows_fetched": n})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/fetch-log")
def api_fetch_log():
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT fl.id, s.site_url, fl.fetch_type, fl.start_date, fl.end_date,
                   fl.rows_fetched, fl.status, fl.error_message, fl.fetched_at
            FROM fetch_log fl JOIN sites s ON fl.site_id = s.id
            ORDER BY fl.fetched_at DESC LIMIT 50
        """)).fetchall()
    return jsonify([{
        "id": r[0], "site_url": r[1], "fetch_type": r[2],
        "start_date": str(r[3]) if r[3] else None,
        "end_date": str(r[4]) if r[4] else None,
        "rows_fetched": r[5], "status": r[6],
        "error_message": r[7], "fetched_at": r[8].isoformat() if r[8] else None,
    } for r in rows])


@app.route("/api/stats")
def api_stats():
    with engine.connect() as conn:
        total_sites = conn.execute(text("SELECT COUNT(*) FROM sites")).scalar()
        total_keywords = conn.execute(text("SELECT COUNT(DISTINCT query) FROM search_analytics")).scalar()
        total_pages = conn.execute(text("SELECT COUNT(DISTINCT page) FROM search_analytics")).scalar()
        total_rows = conn.execute(text("SELECT COUNT(*) FROM search_analytics")).scalar()
    return jsonify({
        "total_sites": total_sites, "total_keywords": total_keywords,
        "total_pages": total_pages, "total_data_rows": total_rows,
    })


# ── Admin UI ────────────────────────────────────────────────────────────────
ADMIN_HTML = """
<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SEO Tool - Admin</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
               background: #0f172a; color: #e2e8f0; min-height: 100vh; }
        .header { background: linear-gradient(135deg, #1e293b, #334155);
                  padding: 2rem; border-bottom: 2px solid #3b82f6; }
        .header h1 { font-size: 1.8rem; color: #60a5fa; }
        .header p { color: #94a3b8; margin-top: .5rem; }
        .container { max-width: 1200px; margin: 0 auto; padding: 2rem; }
        .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; margin: 2rem 0; }
        .card { background: #1e293b; border-radius: 12px; padding: 1.5rem;
                border: 1px solid #334155; text-align: center; }
        .card .number { font-size: 2rem; font-weight: bold; color: #3b82f6; }
        .card .label { color: #94a3b8; margin-top: .5rem; }
        .btn { background: #3b82f6; color: white; border: none; padding: .75rem 1.5rem;
               border-radius: 8px; cursor: pointer; font-size: 1rem; margin: .5rem; }
        .btn:hover { background: #2563eb; }
        .btn.secondary { background: #475569; }
        .btn.success { background: #22c55e; }
        .btn.danger { background: #ef4444; }
        table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
        th, td { padding: .75rem 1rem; text-align: left; border-bottom: 1px solid #334155; }
        th { color: #94a3b8; font-weight: 600; }
        .status { display: inline-block; padding: .25rem .75rem; border-radius: 9999px; font-size: .85rem; }
        .status.active { background: #166534; color: #4ade80; }
        .status.inactive { background: #7f1d1d; color: #fca5a5; }
        .status.success { background: #166534; color: #4ade80; }
        .status.error { background: #7f1d1d; color: #fca5a5; }
        .section { margin-top: 2rem; }
        .section h2 { color: #60a5fa; margin-bottom: 1rem; }
        .actions { display: flex; gap: .5rem; flex-wrap: wrap; margin: 1rem 0; }
        a { color: #60a5fa; text-decoration: none; }
        .alert { padding: 1rem; border-radius: 8px; margin: 1rem 0; }
        .alert.warning { background: #78350f; color: #fde68a; border: 1px solid #f59e0b; }
        .alert.info { background: #1e3a5f; color: #93c5fd; border: 1px solid #3b82f6; }
        #result { margin-top: 1rem; padding: 1rem; background: #1e293b; border-radius: 8px; display: none; }
    </style>
</head>
<body>
    <div class="header">
        <h1>&#128202; SEO Tool - Search Console Analytics</h1>
        <p>Google Search Console Daten automatisch abrufen und in Grafana visualisieren</p>
    </div>
    <div class="container">
        <div id="auth-alert"></div>
        <div class="cards" id="stats-cards">
            <div class="card"><div class="number" id="stat-sites">-</div><div class="label">Sites</div></div>
            <div class="card"><div class="number" id="stat-keywords">-</div><div class="label">Keywords</div></div>
            <div class="card"><div class="number" id="stat-pages">-</div><div class="label">Seiten</div></div>
            <div class="card"><div class="number" id="stat-rows">-</div><div class="label">Datenpunkte</div></div>
        </div>

        <div class="actions">
            <button class="btn" onclick="fetchAll(7)">&#128259; Letzte 7 Tage abrufen</button>
            <button class="btn secondary" onclick="fetchAll(30)">&#128197; Letzte 30 Tage abrufen</button>
            <button class="btn secondary" onclick="fetchAll(90)">&#128197; Letzte 90 Tage abrufen</button>
            <a href="/auth/login"><button class="btn success">&#128274; Google Auth</button></a>
            <a href="GRAFANA_URL" target="_blank"><button class="btn" style="background:#f97316">&#128200; Grafana Dashboard</button></a>
        </div>
        <div id="result"></div>

        <div class="section">
            <h2>&#127760; Websites</h2>
            <table><thead><tr><th>URL</th><th>Status</th><th>Letzter Abruf</th><th>Aktionen</th></tr></thead>
            <tbody id="sites-body"></tbody></table>
        </div>

        <div class="section">
            <h2>&#128203; Fetch Log</h2>
            <table><thead><tr><th>Site</th><th>Typ</th><th>Zeitraum</th><th>Zeilen</th><th>Status</th><th>Datum</th></tr></thead>
            <tbody id="log-body"></tbody></table>
        </div>
    </div>

    <script>
        async function loadStats() {
            const r = await fetch('/api/stats');
            const d = await r.json();
            document.getElementById('stat-sites').textContent = d.total_sites || 0;
            document.getElementById('stat-keywords').textContent = (d.total_keywords || 0).toLocaleString();
            document.getElementById('stat-pages').textContent = (d.total_pages || 0).toLocaleString();
            document.getElementById('stat-rows').textContent = (d.total_data_rows || 0).toLocaleString();
        }

        async function loadAuthStatus() {
            const r = await fetch('/auth/status');
            const d = await r.json();
            const el = document.getElementById('auth-alert');
            if (!d.authenticated) {
                el.innerHTML = '<div class="alert warning">&#9888;&#65039; Nicht mit Google Search Console verbunden. <a href="/auth/login">Jetzt verbinden</a></div>';
            } else {
                el.innerHTML = '<div class="alert info">&#9989; Mit Google Search Console verbunden</div>';
            }
        }

        async function loadSites() {
            const r = await fetch('/api/sites');
            const sites = await r.json();
            const tbody = document.getElementById('sites-body');
            tbody.innerHTML = sites.map(s => `
                <tr>
                    <td>${s.site_url}</td>
                    <td><span class="status ${s.is_active ? 'active' : 'inactive'}">${s.is_active ? 'Aktiv' : 'Inaktiv'}</span></td>
                    <td>${s.last_fetch ? new Date(s.last_fetch).toLocaleString('de') : 'Nie'}</td>
                    <td>
                        <button class="btn" style="padding:.4rem .8rem;font-size:.85rem" onclick="fetchSite(${s.id})">Abrufen</button>
                        <button class="btn secondary" style="padding:.4rem .8rem;font-size:.85rem" onclick="toggleSite(${s.id})">${s.is_active ? 'Deaktivieren' : 'Aktivieren'}</button>
                    </td>
                </tr>
            `).join('');
        }

        async function loadLog() {
            const r = await fetch('/api/fetch-log');
            const logs = await r.json();
            const tbody = document.getElementById('log-body');
            tbody.innerHTML = logs.map(l => `
                <tr>
                    <td>${l.site_url}</td>
                    <td>${l.fetch_type}</td>
                    <td>${l.start_date || '-'} - ${l.end_date || '-'}</td>
                    <td>${l.rows_fetched}</td>
                    <td><span class="status ${l.status}">${l.status}</span></td>
                    <td>${l.fetched_at ? new Date(l.fetched_at).toLocaleString('de') : '-'}</td>
                </tr>
            `).join('');
        }

        async function fetchAll(days) {
            const el = document.getElementById('result');
            el.style.display = 'block';
            el.innerHTML = '&#9203; Daten werden abgerufen...';
            try {
                const r = await fetch('/api/fetch', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({days})});
                const d = await r.json();
                el.innerHTML = d.ok ? `&#9989; ${d.message}` : `&#10060; ${d.error}`;
                loadStats(); loadSites(); loadLog();
            } catch(e) { el.innerHTML = `&#10060; Fehler: ${e.message}`; }
        }

        async function fetchSite(id) {
            const el = document.getElementById('result');
            el.style.display = 'block';
            el.innerHTML = '&#9203; Daten werden abgerufen...';
            try {
                const r = await fetch(`/api/fetch/${id}`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({days:7})});
                const d = await r.json();
                el.innerHTML = d.ok ? `&#9989; ${d.rows_fetched} Zeilen abgerufen` : `&#10060; ${d.error}`;
                loadStats(); loadSites(); loadLog();
            } catch(e) { el.innerHTML = `&#10060; Fehler: ${e.message}`; }
        }

        async function toggleSite(id) {
            await fetch(`/api/sites/${id}/toggle`, {method:'POST'});
            loadSites();
        }

        loadStats(); loadAuthStatus(); loadSites(); loadLog();
    </script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(ADMIN_HTML.replace("GRAFANA_URL", "/grafana/"))


@app.route("/health")
def health():
    return jsonify({"status": "ok", "gsc_available": GSC_AVAILABLE})


# ── Scheduler ───────────────────────────────────────────────────────────────
scheduler = BackgroundScheduler()
scheduler.add_job(fetch_all_sites, "interval", hours=FETCH_INTERVAL,
                  kwargs={"days": 3}, id="gsc_fetch",
                  next_run_time=datetime.utcnow() + timedelta(minutes=5))
scheduler.start()
logger.info("Scheduler started – fetching every %d hours", FETCH_INTERVAL)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
