#!/bin/bash
echo "=== Stopping SEO Tool IDPS ==="

pkill -f nginx 2>/dev/null && echo "[OK] Nginx gestoppt" || echo "[-] Nginx war nicht aktiv"
pkill -f "python app.py" 2>/dev/null && echo "[OK] Backend gestoppt" || echo "[-] Backend war nicht aktiv"
pkill -f grafana-server 2>/dev/null && echo "[OK] Grafana gestoppt" || echo "[-] Grafana war nicht aktiv"

echo "=== Alle Services gestoppt ==="
