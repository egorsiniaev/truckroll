#!/usr/bin/env bash
# Let the siniaev.dev traffic page read this server's Caddy access log, and nothing else. Run on the server as root:
#   bash deploy/stats-feed.sh '<public key printed by siniaev.dev stats/deploy/setup-truckroll-feed.sh>'
# The key may only run `tail -F` on the log: no shell, no forwarding. Safe to run again.
set -euo pipefail

KEY="${1:?usage: stats-feed.sh '<ssh-ed25519 public key>'}"
case "$KEY" in ssh-ed25519\ *) ;; *) echo "expected an ssh-ed25519 public key" >&2; exit 1 ;; esac
LOGS=/var/log/truckroll-caddy

id statsfeed >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/statsfeed --shell /bin/sh statsfeed
install -d -o root -g statsfeed -m 0750 "$LOGS"
install -d -o statsfeed -g statsfeed -m 0700 /var/lib/statsfeed/.ssh
printf 'command="tail -n0 -F %s/access.json",restrict %s\n' "$LOGS" "$KEY" > /var/lib/statsfeed/.ssh/authorized_keys
chown statsfeed:statsfeed /var/lib/statsfeed/.ssh/authorized_keys; chmod 0600 /var/lib/statsfeed/.ssh/authorized_keys
echo "statsfeed can tail $LOGS/access.json; Caddy writes it once compose.server.yaml mounts $LOGS"
