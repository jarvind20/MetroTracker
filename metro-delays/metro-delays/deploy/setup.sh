#!/usr/bin/env bash
# Sets up the tracker on a fresh Ubuntu 24.04 server. Safe to run again.
#   sudo bash /opt/metro-delays/deploy/setup.sh              -> http://<server address>
#   sudo bash /opt/metro-delays/deploy/setup.sh example.com  -> https://example.com
set -euo pipefail

APP=/opt/metro-delays
KEY_FILE=/etc/metro-delays.env
SITE="${1:-:80}"

[ "$(id -u)" -eq 0 ] || { echo "Run this with sudo."; exit 1; }
[ -f "$APP/metro/live.py" ] || { echo "The project must be in $APP."; exit 1; }

if [ ! -s "$KEY_FILE" ]; then
  read -rsp "Paste your WMATA key and press Enter (it will not show): " KEY; echo
  [ -n "$KEY" ] || { echo "No key entered."; exit 1; }
  (umask 077; printf 'WMATA_API_KEY=%s\n' "$KEY" > "$KEY_FILE")
fi

echo "Installing packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq python3-venv caddy

# Loading the timetable briefly needs more memory than a small server has free.
if [ -z "$(swapon --show --noheadings)" ]; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

[ -x "$APP/.venv/bin/python" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

install -m 644 "$APP/deploy/metro-delays.service" /etc/systemd/system/metro-delays.service
printf '%s {\n\tencode gzip\n\treverse_proxy 127.0.0.1:8765\n}\n' "$SITE" > /etc/caddy/Caddyfile

systemctl daemon-reload
systemctl enable -q metro-delays caddy
systemctl restart metro-delays caddy

for _ in $(seq 20); do
  if curl -fsS -o /dev/null http://127.0.0.1:8765/ 2>/dev/null; then
    echo "Running. Open your server's address in a browser."
    echo "The first train data takes about 2 minutes."
    exit 0
  fi
  sleep 1
done
echo "It did not start. The reason should be in these lines:"
journalctl -u metro-delays -n 20 --no-pager
exit 1
