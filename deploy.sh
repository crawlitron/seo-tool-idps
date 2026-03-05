#!/bin/bash
set -e

echo "========================================"
echo "  SEO Tool IDPS - VPS Deployment"
echo "========================================"
echo ""

# Load environment
if [ ! -f .env ]; then
    echo "[ERROR] .env file not found! Copy .env.example and configure."
    exit 1
fi
source .env

echo "[1/7] Installing Docker if needed..."
if ! command -v docker &>/dev/null; then
    curl -fsSL https://get.docker.com | sh
    systemctl enable docker
    systemctl start docker
    echo "[OK] Docker installed"
else
    echo "[OK] Docker already installed"
fi

if ! command -v docker-compose &>/dev/null && ! docker compose version &>/dev/null; then
    apt-get install -y docker-compose-plugin 2>/dev/null || pip3 install docker-compose
fi

echo ""
echo "[2/7] Checking DNS..."
RESOLVED_IP=$(dig +short $DOMAIN | head -1)
MY_IP=$(curl -s https://api.ipify.org)
echo "  Domain: $DOMAIN -> $RESOLVED_IP"
echo "  Server IP: $MY_IP"
if [ "$RESOLVED_IP" != "$MY_IP" ]; then
    echo "  [WARNING] DNS does not point to this server!"
    echo "  Please create an A record: $DOMAIN -> $MY_IP"
    read -p "  Continue anyway? (y/N) " -n 1 -r
    echo
    [[ $REPLY =~ ^[Yy]$ ]] || exit 1
fi

echo ""
echo "[3/7] Creating htpasswd..."
apt-get install -y -qq apache2-utils 2>/dev/null || true
htpasswd -bc nginx/.htpasswd "$BASIC_AUTH_USER" "$BASIC_AUTH_PASSWORD"
echo "[OK] Basic auth: $BASIC_AUTH_USER / ****"

echo ""
echo "[4/7] Starting services with HTTP config (for certbot)..."
cp nginx/initial-cert.conf nginx/nginx.conf.bak
cp nginx/initial-cert.conf nginx/nginx.conf
docker compose up -d db backend grafana nginx
echo "[OK] Services started"
sleep 10

echo ""
echo "[5/7] Obtaining Let's Encrypt certificate..."
docker compose run --rm certbot certonly \
    --webroot \
    --webroot-path=/var/www/certbot \
    -d $DOMAIN \
    --email $EMAIL \
    --agree-tos \
    --non-interactive
echo "[OK] Certificate obtained"

echo ""
echo "[6/7] Switching to HTTPS config..."
# Restore the HTTPS nginx config
cat > nginx/nginx.conf << NGINXEOF
server {
    listen 80;
    server_name $DOMAIN;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

server {
    listen 443 ssl;
    server_name $DOMAIN;

    ssl_certificate /etc/letsencrypt/live/$DOMAIN/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$DOMAIN/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;

    auth_basic "SEO Tool IDPS - Login";
    auth_basic_user_file /etc/nginx/.htpasswd;

    location / {
        proxy_pass http://backend:5050;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120;
    }

    location /grafana/ {
        auth_basic off;
        proxy_pass http://grafana:3000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    location /grafana/api/live/ {
        auth_basic off;
        proxy_pass http://grafana:3000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
    }
}
NGINXEOF

docker compose restart nginx
echo "[OK] HTTPS enabled"

echo ""
echo "[7/7] Verifying..."
sleep 5
curl -sk https://localhost/ -o /dev/null -w "HTTPS Status: %{http_code}\n" || true

echo ""
echo "========================================"
echo "  Deployment complete!"
echo "========================================"
echo ""
echo "  Admin Panel: https://$DOMAIN"
echo "  Grafana:     https://$DOMAIN/grafana/"
echo "  Auth:        $BASIC_AUTH_USER / ****"
echo ""
echo "  Next: Open https://$DOMAIN and authorize"
echo "  Google Search Console via OAuth."
echo "========================================"
