#!/usr/bin/env bash
# Fresh dedicated Debian 12 VM only
set -euo pipefail
cd "$(dirname "$0")"
test "$(id -u)" = 0 || { echo 'Run with sudo'; exit 1; }
if [[ -e /etc/pisot/control.json || -e /etc/caddy/Caddyfile ]]; then
  echo 'Existing installation detected. Refusing to overwrite.'
  exit 1
fi
apt-get update
apt-get install -y python3-venv caddy
id pisot-control >/dev/null 2>&1 || useradd --system --home-dir /var/lib/pisot --shell /usr/sbin/nologin pisot-control
install -d -m 750 -o root -g pisot-control /etc/pisot
install -d /opt/pisot
cp -r engine.py server.py templates /opt/pisot/
python3 -m venv /opt/pisot/env
/opt/pisot/env/bin/pip install 'Flask>=3.1,<4' 'waitress>=3,<4' 'google-auth[requests]>=2.40,<3' 'boto3>=1.38,<2' 'requests>=2.32,<3'
python3 setup.py
chgrp pisot-control /etc/pisot/control.json
chmod 640 /etc/pisot/control.json
install -m 644 /etc/pisot/Caddyfile /etc/caddy/Caddyfile
cat >/etc/systemd/system/pisot-control.service <<'UNIT'
[Unit]
Description=Pisot fleet controller
After=network-online.target
[Service]
User=pisot-control
WorkingDirectory=/opt/pisot
StateDirectory=pisot
StateDirectoryMode=0700
ExecStart=/opt/pisot/env/bin/python server.py
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now pisot-control caddy
systemctl restart caddy
