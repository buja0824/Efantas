#!/bin/bash
# Efantas edge watchdog — "runs as soon as it is plugged in" without sudo: the user crontab's @reboot + every minute (see install_cron.sh)
#  - start the sLLM (llama-server:8080) if it is dead
#  - start the device agent (device_agent.py) if it is dead (the PC operations web URL is device_url in autostart.json)
#  - if autostart.json exists (written by the operations web/CLI when a search starts, deleted on stop), restart the runner with the same arguments when it is dead
#  - log rotation: when the date changes or safety_alerts.jsonl exceeds 50MB, move it to safety_alerts.<date>.jsonl; gzip those older than 14 days, delete those older than 60 days
#  - snapshot retention: delete files in safety_snapshots/ older than 30 days
set -u
DIR="$HOME/projects/Efantas/jetson_alpha"
LOG="$HOME/efantas_watchdog.log"
STAMP="$(date '+%F %T')"
. "$(dirname "$0")/../texts.sh" 2>/dev/null || msg() { printf '%s\n' "$*"; }   # the sentences (lang/<language>.json); without them the id and the values — before the cd, as $0 may be relative
cd "$DIR" || exit 0
log() { echo "$STAMP $*" >> "$LOG"; }

# ── sLLM — kept only while a search is alive (an idle sLLM holding 4.4GB of RAM was behind the runner start OOM).
#    a dead sLLM is revived only while autostart.json (searching) exists. When a search starts, the operations server (ensure_sllm) launches it.
#    start order: the sLLM is launched only after the runner has loaded its engines (runner process up 45+ seconds) — with the sLLM (GGUF mmap) there first,
#    shared memory got fragmented and loading the ViT-L re-verification engine failed (seen in a long demo run). Right after a reboot, the runner comes up on this tick and the sLLM on the next.
AS="$DIR/autostart.json"
RUNNER_PID=$(pgrep -f "search_inferenc[e]" | head -1)
RUNNER_AGE=$( [ -n "$RUNNER_PID" ] && ps -o etimes= -p "$RUNNER_PID" 2>/dev/null | tr -d ' ' || echo 0)
if [ -f "$AS" ] && [ "${RUNNER_AGE:-0}" -ge 45 ] && ! curl -sf -m 2 http://127.0.0.1:8080/health >/dev/null 2>&1; then
  if ! pgrep -f "llama-serve[r]" >/dev/null; then
    (EFANTAS_SLLM_OWNER=watchdog setsid nohup bash start_llm_server.sh > /tmp/llm_server.log 2>&1 < /dev/null &)
    log "$(msg watchdog.sllm_started age="${RUNNER_AGE}")"
  fi
fi

# ── autostart.json: {"runner_args": "...", "device_url": "http://PC:8790/monitor/device", "since": "..."} ──
if [ -f "$AS" ]; then
  DEVICE_URL=$(python3 -c "import json,sys; print(json.load(open('$AS')).get('device_url',''))" 2>/dev/null)
  RUNNER_ARGS=$(python3 -c "import json,sys; print(json.load(open('$AS')).get('runner_args',''))" 2>/dev/null)
  if [ -n "$DEVICE_URL" ] && ! pgrep -f "device_agen[t].py" >/dev/null; then
    (setsid nohup python3 -u device_agent.py --url "$DEVICE_URL" > /tmp/device_agent.log 2>&1 < /dev/null &)
    log "$(msg watchdog.agent_started url="$DEVICE_URL")"
  fi
  if [ -n "$RUNNER_ARGS" ] && ! pgrep -f "search_inferenc[e]" >/dev/null; then
    # only when the marker's run_id equals autostart's --run-id is it 'a normal exit of this run' — old markers of other runs are ignored
    AS_RID=$(printf '%s' "$RUNNER_ARGS" | sed -n 's/.*--run-id \([^ ]*\).*/\1/p')
    MK_RID=$(python3 -c "import json; print(json.load(open('$DIR/.runner_exit.json')).get('run_id') or '')" 2>/dev/null)
    if [ -f "$DIR/.runner_exit.json" ] && { [ -z "$AS_RID" ] || [ "$AS_RID" = "$MK_RID" ]; }; then
      # the runner **exited normally** (end of file·input lost·stop signal) — the search is over. Clean up here the autostart the PC could not clean up because it was absent
      rm -f "$AS"; log "$(msg watchdog.runner_done marker="$(cat "$DIR/.runner_exit.json" 2>/dev/null | head -c 120)")"
    else
      # abnormal exit — revive it. Over 5 times in 10 minutes, pause for a while (so repeated failures do not swallow logs·resources; retry once the window passes)
      RS=/tmp/efantas_runner_restarts; NOW=$(date +%s)
      RECENT=$(awk -v n="$NOW" '$1 > n-600' "$RS" 2>/dev/null | wc -l)
      if [ "$RECENT" -ge 5 ]; then
        log "$(msg watchdog.restart_limit)"
      else
        echo "$NOW" >> "$RS"
        (setsid nohup python3 -u search_inference.py $RUNNER_ARGS > /tmp/search.log 2>&1 < /dev/null &)
        log "$(msg watchdog.runner_restarted args="$RUNNER_ARGS")"
      fi
    fi
  fi
fi

# ── log rotation (once a day, first run at 00:xx or over 50MB) ──
J="$HOME/safety_alerts.jsonl"
if [ -f "$J" ]; then
  TODAY=$(date +%F); MOD=$(date -r "$J" +%F); SIZE=$(stat -c %s "$J")
  if [ "$MOD" != "$TODAY" ] || [ "$SIZE" -gt 52428800 ]; then
    mv "$J" "$HOME/safety_alerts.$MOD.jsonl" 2>/dev/null && log "$(msg watchdog.log_rotated date="$MOD" size="$SIZE")"
  fi
fi
find "$HOME" -maxdepth 1 -name 'safety_alerts.*.jsonl' -mtime +14 -exec gzip -q {} \; 2>/dev/null
find "$HOME" -maxdepth 1 -name 'safety_alerts.*.jsonl.gz' -mtime +60 -delete 2>/dev/null
find "$HOME/safety_snapshots" -maxdepth 1 -name '*.jpg' -mtime +30 -delete 2>/dev/null

# ── LAN advertisement (DNS-SD _efantas._tcp) — only on devices where it was enabled (marker ~/.config/efantas/advertise). Does nothing when off
[ -f "$DIR/ops/efantas_advertise.sh" ] && bash "$DIR/ops/efantas_advertise.sh" ensure >/dev/null 2>&1
exit 0
