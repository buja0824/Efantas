#!/bin/bash
# efantas_advertise.sh — announces this device's Efantas runtime on the LAN via DNS-SD (mDNS).
# **Off by default.** Only devices that ran enable advertise (the name and SSH port become visible on the LAN, so the user turns it on). The watchdog keeps it alive with ensure every minute.
#
#   bash efantas_advertise.sh enable [detail]  # turn on (marker file + immediate start) — the watchdog keeps it after reboots too. detail = also advertise the detail items
#   bash efantas_advertise.sh disable    # turn off (delete the marker + stop)
#   bash efantas_advertise.sh status | txt | start | stop | ensure
#
# contract v1 — service type _efantas._tcp, port = connection port (SSH for devices). TXT (no passwords, keys, tokens or user names):
#   basic (minimal): txtvers=1 v=1 role=device kind=jetson|pc model=<device model> id=<machine-id hash 12> name=<hostname>
#               access=ssh ssh_port=<n> api_port=0 (the device has no API server — the PC's ops server controls it over SSH) runner=present|absent
#   detail (optional): runner_dir=<path relative to ~ — only when different from the default> code=<hash 12 of the runner's *.py · texts.sh · lang/*.json> l4t=<R36.4.7> arch=<uname -m>
#               only when turned on with `enable detail` — exact OS and runner versions become targeting information for an attacker on the same LAN (/api/runtime gives the same values after connecting)
# an advertisement only says "here I am" — connecting still goes through SSH authentication and the compatibility check. Requires avahi-daemon + avahi-publish-service.
set -u
OPS="$(cd "$(dirname "$0")" && pwd)"; DIR="$(dirname "$OPS")"
. "$DIR/texts.sh" 2>/dev/null || msg() { printf '%s\n' "$*"; }   # the sentences (lang/<language>.json); without them the id and the values
CONF="$HOME/.config/efantas"; FLAG="$CONF/advertise"
PIDF=/tmp/efantas_advertise.pid; LOG=/tmp/efantas_advertise.log
alive() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
ssh_port() { local p; p=$(grep -hE '^[[:space:]]*Port[[:space:]]+[0-9]+' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null | awk '{print $2}' | head -1); echo "${p:-22}"; }
txt() {
  local model id kind code l4t rdir runner
  model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null | cut -c1-60); [ -n "$model" ] || model=$(hostnamectl --static 2>/dev/null || hostname)
  case "$model" in *Jetson*) kind=jetson;; *) kind=pc;; esac
  id=$(sha256sum /etc/machine-id 2>/dev/null | cut -c1-12); [ -n "$id" ] || id=none
  if ls "$DIR"/*.py >/dev/null 2>&1; then runner=present; code=$(cat $(ls "$DIR"/*.py "$DIR"/texts.sh "$DIR"/lang/*.json 2>/dev/null | sort) | sha256sum | cut -c1-12); else runner=absent; code=none; fi
  l4t=$(sed -nE 's/^# R([0-9]+) \(release\), REVISION: ([0-9.]+).*/R\1.\2/p' /etc/nv_tegra_release 2>/dev/null); [ -n "$l4t" ] || l4t=none
  rdir="$DIR"; case "$rdir" in "$HOME"/*) rdir="~${rdir#$HOME}";; esac
  printf '%s\n' "txtvers=1" "v=1" "role=device" "kind=$kind" "model=$model" "id=$id" "name=$(hostname)" \
    "access=ssh" "ssh_port=$(ssh_port)" "api_port=0" "runner=$runner"
  if grep -qx detail "$FLAG" 2>/dev/null; then
    [ "$rdir" != "~/projects/Efantas/jetson_alpha" ] && echo "runner_dir=$rdir"
    printf '%s\n' "code=$code" "l4t=$l4t" "arch=$(uname -m)"
  fi
}
start() {
  alive && { echo "already: pid $(cat "$PIDF")"; return 0; }
  command -v avahi-publish-service >/dev/null || { msg advertise.no_publisher; return 1; }
  systemctl is-active --quiet avahi-daemon 2>/dev/null || { msg advertise.no_daemon; return 1; }
  mapfile -t T < <(txt)
  setsid nohup avahi-publish-service "Efantas $(hostname)" _efantas._tcp "$(ssh_port)" "${T[@]}" > "$LOG" 2>&1 < /dev/null &
  echo $! > "$PIDF"; sleep 1
  if alive; then echo "advertising: pid $(cat "$PIDF") _efantas._tcp port $(ssh_port)"; else msg advertise.start_failed log="$(tail -1 "$LOG")"; rm -f "$PIDF"; return 1; fi
}
stop() { if alive; then kill "$(cat "$PIDF")"; echo "stopped"; else echo "not running"; fi; rm -f "$PIDF"; }
case "${1:-status}" in
  enable)  mkdir -p "$CONF"; if [ "${2:-}" = "detail" ]; then echo detail > "$FLAG"; else : > "$FLAG"; fi; stop >/dev/null; start;;
  disable) rm -f "$FLAG"; stop;;
  start)   start;;
  stop)    stop;;
  ensure)  if [ -f "$FLAG" ]; then alive || start >/dev/null; elif alive; then stop >/dev/null; fi;;
  status)  echo "enabled: $([ -f "$FLAG" ] && echo yes || echo no) | running: $(alive && echo "yes (pid $(cat "$PIDF"))" || echo no)";;
  txt)     txt;;
  *) echo "enable|disable|start|stop|ensure|status|txt"; exit 2;;
esac
