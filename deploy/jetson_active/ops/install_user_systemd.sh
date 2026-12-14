#!/bin/bash
# register the watchdog as a user systemd timer (no sudo needed; loginctl enable-linger keeps it across logout · reboot)
set -e
U="$HOME/.config/systemd/user"; mkdir -p "$U"
W="$HOME/projects/Efantas/jetson_alpha/ops/efantas_watchdog.sh"; chmod +x "$W"
cat > "$U/efantas-watchdog.service" <<UNIT
[Unit]
Description=Efantas edge watchdog (sLLM / device agent / runner autostart / log rotation)

[Service]
Type=oneshot
ExecStart=$W
UNIT
cat > "$U/efantas-watchdog.timer" <<UNIT
[Unit]
Description=Run Efantas watchdog every minute

[Timer]
OnBootSec=40
OnUnitActiveSec=60
AccuracySec=5

[Install]
WantedBy=timers.target
UNIT
loginctl enable-linger "$USER" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now efantas-watchdog.timer
echo "✓ user systemd timer:"; systemctl --user list-timers --no-pager | grep efantas || true
