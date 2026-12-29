#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

docker_command=(docker)
if [[ $(id -u) -ne 0 ]]; then
  docker_command=(sudo -n docker)
fi
compose=("${docker_command[@]}" compose --parallel 1 --file compose.yaml)

guest_status() {
  # Only report the public bot capability and aggregate counters, never user/chat labels.
  "${compose[@]}" exec -T bot curl -fsS --max-time 3 http://127.0.0.1:9090/ 2>/dev/null |
    awk '
      /^bot_telegram_active_usernames[{]bot="[a-zA-Z0-9_]+"[}] [0-9]+(\.0)?$/ {print}
      /^bot_telegram_guest_(enabled|mtproto)[{]bot="[a-zA-Z0-9_]+"[}] [01](\.0)?$/ {print}
      /^bot_telegram_guest_setup[{]outcome="[a-zA-Z_]+"[}] 1(\.0)?$/ {print}
      /^bot_ai_guest_total[{]/ {requests += $NF; if (/outcome="ack_failed"/) failed += $NF}
      END {printf "Guest requests: %d, failed acknowledgements: %d\n", requests, failed}
    ' || true
}

"${compose[@]}" config --quiet
# Build first so running containers stay available if the build fails.
"${compose[@]}" build bot caddy
"${compose[@]}" pull --ignore-buildable
guest_status
"${compose[@]}" up -d --wait --wait-timeout 240
"${compose[@]}" ps
for attempt in {1..10}; do
  status=$(guest_status)
  if [[ "$status" == *bot_telegram_guest_enabled* && "$status" == *bot_telegram_active_usernames* ]]; then
    break
  fi
  sleep 2
done
printf '%s\n' "$status"
