#!/bin/bash
# stream_camera.sh — pushes the device camera out over RTP — "Jetson = camera node, PC = inference" (2026-09-23)
#
#   bash stream_camera.sh start --to <receiver IP> [--device /dev/video0] [--size 640x480] [--fps 30] [--port 5004] [--bitrate 2M]
#   bash stream_camera.sh stop | status
#
# method: **RTP push + SDP** — the device sends RTP straight to the address of the receiver (PC), and the receiver opens it with an .sdp file (no RTSP server needed).
#   the Jetson has no gst-rtsp-server bindings or HW encoder plugin, and the `-rtsp_flags listen` of ffmpeg does not work on the output side
#   (measured 2026-09-23: Connection refused). Limits: one receiver (enough for one runner), x264 software encoding (640x480@30 ≈ one CPU core).
#   the camera cannot be opened while the runner is running on this device (v4l2 is single-user) — stop the runner first.
#   bash stream_camera.sh start --to <PC IP> [--port 5004] …   →  take /tmp/efantas_stream_cam.sdp to the receiver and open it
set -u
DEV=/dev/video0; SIZE=640x480; FPS=30; PORT=5004; TO=""; BR=2M
. "$(dirname "$0")/../texts.sh" 2>/dev/null || msg() { printf '%s\n' "$*"; }   # the sentences (lang/<language>.json); without them the id and the values
SDP=/tmp/efantas_stream_cam.sdp
PIDF=/tmp/efantas_stream_cam.pid; LOG=/tmp/efantas_stream_cam.log
cmd="${1:-status}"; shift || true
while [ $# -gt 0 ]; do
  case "$1" in
    --device) DEV="$2"; shift 2;; --size) SIZE="$2"; shift 2;; --fps) FPS="$2"; shift 2;;
    --port) PORT="$2"; shift 2;; --to) TO="$2"; shift 2;; --bitrate) BR="$2"; shift 2;;
    *) msg shell.unknown_arg arg="$1"; exit 2;;
  esac
done
alive() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
case "$cmd" in
  start)
    if alive; then echo "already: pid $(cat "$PIDF") → $(cat "$PIDF.to" 2>/dev/null) sdp=$SDP"; exit 0; fi
    [ -n "$TO" ] || { msg stream_camera.need_to; exit 2; }
    [ -e "$DEV" ] || { msg stream_camera.no_camera device="$DEV"; exit 1; }
    command -v ffmpeg >/dev/null || { msg stream_camera.no_ffmpeg; exit 1; }
    # use mjpeg input if possible (saves USB bandwidth and CPU), otherwise the default format
    INFMT=""; v4l2-ctl --device "$DEV" --list-formats 2>/dev/null | grep -q MJPG && INFMT="-input_format mjpeg"
    rm -f "$SDP"
    setsid nohup ffmpeg -loglevel warning -f v4l2 $INFMT -video_size "$SIZE" -framerate "$FPS" -i "$DEV" \
      -c:v libx264 -preset ultrafast -tune zerolatency -b:v "$BR" -g "$FPS" -x264-params repeat-headers=1 -pix_fmt yuv420p \
      -f rtp -sdp_file "$SDP" "rtp://$TO:$PORT?pkt_size=1200" > "$LOG" 2>&1 < /dev/null &
    echo $! > "$PIDF"; echo "$TO:$PORT" > "$PIDF.to"
    for _ in $(seq 1 30); do                     # the camera and encoder take a few seconds to start (1280x720: about 3 s) — wait up to 15 s
      alive || break
      [ -s "$SDP" ] && break
      sleep 0.5
    done
    if alive && [ -s "$SDP" ]; then echo "started: pid $(cat "$PIDF") → rtp://$TO:$PORT ($SIZE@$FPS $BR) sdp=$SDP"; cat "$SDP"
    else msg stream_camera.start_failed log="$(tail -2 "$LOG")"; alive && kill "$(cat "$PIDF")" 2>/dev/null; rm -f "$PIDF" "$PIDF.to"; exit 1; fi;;   # on failure also stop the ffmpeg we started (left running it holds the camera and stop cannot find it)
  stop)
    if alive; then kill "$(cat "$PIDF")"; sleep 1; alive && kill -9 "$(cat "$PIDF")"; echo "stopped"; else echo "not running"; fi
    rm -f "$PIDF" "$PIDF.to";;
  status)
    if alive; then echo "running: pid $(cat "$PIDF") → $(cat "$PIDF.to" 2>/dev/null)"; else echo "not running"; fi;;
  *) echo "start|stop|status"; exit 2;;
esac
