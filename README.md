# SEO Tool IDPS

SEO-Analyse-Tool mit Google Search Console Integration und Grafana Dashboards.

## Architektur

| Komponente | Technologie | Port |
|------------|-------------|------|
| Datenbank | PostgreSQL 16 | 5432 |
| Backend | Python Flask + APScheduler | 5050 |
| Dashboards | Grafana 11.4 | 3000 |
| Reverse Proxy | Nginx | 80/443 |
| SSL | Let's Encrypt (Certbot) | - |

## Deployment auf VPS

### Voraussetzungen
- VPS mit Ubuntu 22.04+ oder Debian 12+
- DNS A-Record: `idps.orgitron.com` -> Server-IP
- Min. 1 GB RAM, 10 GB Disk

### Quick Start

```bash
# 1. Projekt auf Server kopieren
scp -r idps/ user@server:/opt/seo-tool/

# 2. Auf Server einloggen
ssh user@server
cd /opt/seo-tool

# 3. .env anpassen (falls noetig)
nano .env

# 4. Deployment ausfuehren
sudo bash deploy.sh
```

### Zugang nach Deployment

| URL | Beschreibung |
|-----|-------------|
| `https://idps.orgitron.com` | Admin Panel |
| `https://idps.orgitron.com/grafana/` | Grafana Dashboards |

**Login:** `admin` / `1234qwerasdfyxcv` (Basic Auth)
**Grafana:** `admin` / `seo_grafana_2024`

### Manuelles Management

```bash
# Services starten
docker compose up -d

# Services stoppen
docker compose down

# Logs anzeigen
docker compose logs -f

# SSL Zertifikat erneuern
docker compose run --rm certbot renew
```

## Google Search Console

1. In der Google Cloud Console das Projekt oeffnen
2. OAuth Redirect URI hinzufuegen: `https://idps.orgitron.com/auth/callback`
3. Admin Panel oeffnen und "Google Auth" klicken
4. Autorisierung abschliessen
5. Daten werden automatisch alle 6 Stunden abgerufen

## Grafana Dashboard (17 Panels)

- KPI Kacheln: Klicks, Impressionen, CTR, Position
- Trendverlauf: Klicks & Impressionen pro Tag
- Top Keywords nach Klicks und Impressionen
- Top Seiten Performance-Tabelle
- Geraete & Laender Donut-Charts
- Keyword-Verlauf Top 10
- Positionsverteilung & -veraenderungen
- Sitemap Status
