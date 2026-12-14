"""review_shot.py — combines a review segment into one image so an inspector can judge it by looking at the screen as is.
Layout: keyframe strip (headless Chrome capture, up to 9 images · 3 columns) + crops 1~n (drawn directly from the original crop files: red = this person, light red = another track in the same segment,
blue = other people, purple = vehicles) + the question 4 vehicle list (captured, capped height).
  python3 review_shot.py SID OUT_DIR id1 id2 ...      # the ops web must be running at 127.0.0.1:8790
Output: OUT_DIR/<id>.png + segment metadata on standard output (one JSON line each: tracks·pts·riding_geo·crops·pairs)
Requires: websocket-client, Pillow, requests, google-chrome
"""
import base64, io, json, subprocess, sys, tempfile, time, urllib.request
import requests, websocket
from PIL import Image, ImageDraw, ImageFont

BASE = "http://127.0.0.1:8790"; DS, VER = "riding", "v1"
sid, out = sys.argv[1], sys.argv[2]; ids = sys.argv[3:]
STRIP_MAX, STRIP_W, CROP_H, PAIRS_MAX_H = 9, 320, 300, 720
port = 9334
try:
    FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
except Exception:
    FONT = ImageFont.load_default()
chrome = subprocess.Popen(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--remote-debugging-port={port}",
                           "--window-size=1500,1100", f"--user-data-dir={tempfile.mkdtemp(prefix='efantas-cdp-')}", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def draw_crops(crops: list, tracks: list) -> Image.Image:
    tiles = []
    for i, c in enumerate(crops):
        try:
            im = Image.open(io.BytesIO(requests.get(f"{BASE}/api/review/file/{DS}/{VER}/{sid}/{c['file']}", timeout=60).content)).convert("RGB")
        except Exception:
            continue
        g = ImageDraw.Draw(im)
        for o in c.get("others") or []:
            col = (224, 128, 255) if o["type"] == "vehicle" else ((255, 128, 128) if o.get("mine") else (128, 192, 255))
            b = o["bbox"]; g.rectangle(b, outline=col, width=2)
            g.text((b[0] + 2, max(b[3] - 16, 0)), f"#{o['track']}{' ' + (o.get('class') or '') if o['type'] == 'vehicle' else ''}", fill=col, font=FONT)
        b = c.get("bbox_in_crop")
        if b:
            g.rectangle(b, outline=(255, 255, 255), width=5); g.rectangle(b, outline=(255, 48, 48), width=2)
        S = CROP_H / im.height; im = im.resize((max(1, round(im.width * S)), CROP_H))
        g = ImageDraw.Draw(im); tag = f"{i + 1}  #{c.get('track')}  {c.get('pts', 0):.1f}s"
        g.rectangle([0, 0, 8 + 8 * len(tag), 18], fill=(0, 0, 0)); g.text((4, 2), tag, fill=(255, 224, 64), font=FONT)
        tiles.append(im)
    if not tiles:
        return Image.new("RGB", (200, 40), (20, 24, 30))
    W = sum(t.width for t in tiles) + 6 * (len(tiles) - 1); canvas = Image.new("RGB", (W, CROP_H), (20, 24, 30)); x = 0
    for t in tiles:
        canvas.paste(t, (x, 0)); x += t.width + 6
    return canvas


try:
    for _ in range(50):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json")); break
        except Exception:
            time.sleep(0.2)
    ws = websocket.create_connection(next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page"), suppress_origin=True)
    mid = [0]
    def call(method, **params):
        mid[0] += 1; ws.send(json.dumps({"id": mid[0], "method": method, "params": params}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == mid[0]:
                return m.get("result", m)
    def ev(expr):
        r = call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return (r.get("result") or {}).get("value")
    call("Runtime.enable"); call("Page.enable")
    call("Emulation.setDeviceMetricsOverride", width=1500, height=1100, deviceScaleFactor=1, mobile=False)
    def shot(sel, max_h=None):
        box = ev(f"(() => {{ const e = document.querySelector('{sel}'); if (!e) return null; e.scrollIntoView(); const r = e.getBoundingClientRect(); return [r.x + window.scrollX, r.y + window.scrollY, r.width, r.height]; }})()")
        if not box or box[2] < 2 or box[3] < 2:
            return None
        x, y, w, h = box; h = min(h, max_h) if max_h else h
        r = call("Page.captureScreenshot", format="png", captureBeyondViewport=True, clip={"x": x, "y": y, "width": min(w, 4000), "height": min(h, 3000), "scale": 1})
        return Image.open(io.BytesIO(base64.b64decode(r["data"])))
    for i, seg_id in enumerate(ids):
        call("Page.navigate", url=f"{BASE}/review?n={i}#{sid}/{seg_id}")
        ok = False; last, stable = None, 0
        for _ in range(200):                                 # proceed once the canvas is fully drawn (≥90%) or nothing has changed for 2 seconds
            time.sleep(0.2)
            st = ev("(() => { if (typeof st === 'undefined' || !st.seg) return '0:0'; const cs = [...document.querySelectorAll('#strip canvas, #pairs canvas')]; const imgs = [...document.images]; return cs.length + ':' + cs.filter(c => c.width > 0).length + ':' + imgs.filter(i => !i.complete).length; })()")   # a top-level const st is not a window property
            n, k, pending = ((st or "0:0:0").split(":") + ["0", "0", "0"])[:3]
            if int(n) > 0 and int(k) >= 0.9 * int(n) and int(pending) == 0:
                ok = True; break
            stable = stable + 1 if st == last else 0; last = st
            if int(n) > 0 and stable >= 10:
                break
        time.sleep(0.8)
        meta = ev("(() => { const s = st.seg; return JSON.stringify({id: s.id, tracks: s.tracks, start: s.start_pts, end: s.end_pts, frames: s.frames, h_max: s.h_max, riding_geo: s.riding_geo, events: s.events.length, crops: s.crops, pairs: s.pairs.map(p => ({v: p.v, cls: (st.data.vehicle_tracks[String(p.v)] || {}).class, near: p.near, inside: p.inside, hit: p.hit, kf: p.kf && p.kf.seq}))}); })()")
        m = json.loads(meta) if meta else {"id": seg_id, "crops": [], "pairs": []}
        ev(f"document.querySelectorAll('#strip .kf').forEach((e, i) => {{ if (i >= {STRIP_MAX}) e.hidden = true; }}); const s = document.querySelector('#strip'); s.style.flexWrap = 'wrap'; s.querySelectorAll('.kf canvas').forEach(c => c.style.maxWidth = '{STRIP_W}px'); 'ok'")
        time.sleep(0.3)
        parts = [im for im in (shot("#strip"), draw_crops(m.get("crops") or [], m.get("tracks") or []), shot("#pairs", PAIRS_MAX_H)) if im is not None]
        if not parts:
            print(json.dumps({"id": seg_id, "error": "capture failed", "loaded": ok}, ensure_ascii=False)); continue
        W = max(p.width for p in parts); H = sum(p.height for p in parts) + 8 * (len(parts) - 1)
        canvas = Image.new("RGB", (W, H), (20, 24, 30)); y = 0
        for p in parts:
            canvas.paste(p, (0, y)); y += p.height + 8
        fn = f"{out}/{seg_id}.png"; canvas.save(fn)
        m["crops"] = [c.get("file") for c in m.get("crops") or []]; m["png"] = fn; m["size"] = [W, H]; m["loaded"] = ok
        print(json.dumps(m, ensure_ascii=False))
finally:
    chrome.terminate()
