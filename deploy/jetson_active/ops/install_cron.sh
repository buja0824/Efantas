#!/bin/bash
# registers the watchdog in the user crontab (no sudo needed). To undo: delete the efantas line with crontab -e
W="$HOME/projects/Efantas/jetson_alpha/ops/efantas_watchdog.sh"
. "$(dirname "$0")/../texts.sh" 2>/dev/null || msg() { printf '%s\n' "$*"; }   # the sentences (lang/<language>.json); without them the id and the values
chmod +x "$W"
# with an empty crontab, 'crontab -l' fails (a bug where, under set -e, the subshell died and an empty crontab got registered, 9/6) → || true
# grep -v exits 1 when no line remains → no set -e (it caused the empty-crontab registration bug to recur)
( (crontab -l 2>/dev/null || true) | grep -v efantas_watchdog || true ; echo "@reboot sleep 40 && $W   # efantas_watchdog"; echo "* * * * * $W   # efantas_watchdog" ) | crontab -
msg install_cron.done path="$W"; crontab -l | grep efantas || true
