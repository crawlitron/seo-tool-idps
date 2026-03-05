#!/bin/bash
BASE_DIR="/a0/usr/projects/seo_tool/idps"

echo "=== Starting SEO Tool IDPS ==="

# Load environment variables
if [ -f "$BASE_DIR/.env" ]; then
    set -a
    source "$BASE_DIR/.env"
    set +a
    echo "[OK] Environment loaded from .env"
else
    echo "[ERROR] .env file not found at $BASE_DIR/.env"
    exit 1
fi

# 1. PostgreSQL
if ! pg_isready -q 2>/dev/null; then
    pg_ctlcluster 18 main start 2>/dev/null || service postgresql start 2>/dev/null
    sleep 2
    echo "[OK] PostgreSQL gestartet"
else
    echo "[OK] PostgreSQL laeuft bereits"
fi

# 2. Grafana
if ! pgrep -f grafana-server >/dev/null; then
    grafana-server --homepath=/usr/share/grafana --config=/etc/grafana/grafana.ini &>/tmp/grafana.log &
    sleep 3
    echo "[OK] Grafana gestartet"
else
    echo "[OK] Grafana laeuft bereits"
fi

# 3. Backend
if ! pgrep -f "python app.py" >/dev/null; then
    export TOKEN_DIR="$BASE_DIR/backend/tokens"
    cd $BASE_DIR/backend
    python app.py &>/tmp/backend.log &
    sleep 2
    echo "[OK] Backend gestartet"
else
    echo "[OK] Backend laeuft bereits"
fi

# 4. Nginx
if ! pgrep -f nginx >/dev/null; then
    nginx &
    sleep 1
    echo "[OK] Nginx gestartet"
else
    echo "[OK] Nginx laeuft bereits"
fi

echo ""
echo "=== SEO Tool IDPS erreichbar ==="
echo "  HTTPS: https://idps.orgitron.com"
echo "  Grafana: https://idps.orgitron.com/grafana/"
echo "  Auth: admin / ****"
