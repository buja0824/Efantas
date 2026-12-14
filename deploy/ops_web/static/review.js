const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Efantas Ops Web — review page. Session → confirmed labels (defined by their own tracks and times) + proposals (unlabeled tracks) → keyframe strip + crops → four questions → save and resume
// Identifiers: a confirmed label is t<track>@<seq> (unrelated to the proposal numbers p0001… — changing the merge threshold does not move labels)
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const st = { sessions: [], cur: null, data: null, seg: null, extraSegs: [], hlVehicle: null, excluded: new Set(), extraVehicles: [] };
const fileUrl = (p) => `/api/review/file/${[st.cur.ds, st.cur.ver, st.cur.sid].map((x) => encodeURIComponent(x)).join("/")}/${String(p).split("/").filter((x) => x && x !== "." && x !== "..").map((x) => encodeURIComponent(x)).join("/")}`;   // a crop path from the device cannot add ?… or #…
const fmt = (x, d = 1) => (x == null ? "-" : Number(x).toFixed(d));
const labelNames = () => ({ rider: opsText("p5.ops.1c2b07cf22376d", "Riding"), not_riding: opsText("p5.ops.1609cc50a1cce1", "Walking or standing"), unknown: opsText("p5.ops.dde574ea72941e", "Unknown"), invalid_detection: opsText("p5.ops.ea372a0a047b44", "Not a person") });   // looked up when drawn, so the names follow the chosen language
const vehicleNames = () => ({ car: opsText("p5.ops.94fc5833dfa367", "Car"), truck: opsText("p5.ops.a354c8ae8d48cd", "Truck"), bus: opsText("p5.ops.fb84fa7f86eac6", "Bus"), motorbike: opsText("p5.ops.2e0f1d0853169e", "Motorbike"), motorcycle: opsText("p5.ops.2e0f1d0853169e", "Motorbike"), bicycle: opsText("p5.ops.91e88e6f412fe1", "Bicycle") });
const GOAL = 20;
const UI_VERSION = "20261023a";                                 // must equal review_api.UI_VERSION — if it differs, the screen asks for a reload
const letters = (i) => String.fromCharCode(65 + (i % 26)) + (i >= 26 ? Math.floor(i / 26) : "");

async function loadSessions() {
  const r = await (await fetch("/api/review/sessions")).json();
  st.sessions = r.sessions; st.listing = r;
  renderSessions();
}
function renderSessions() {                               // the session list from the last answer (drawn again when the language changes)
  const r = st.listing;
  if (r.ui_version && r.ui_version !== UI_VERSION) { $("#meta").innerHTML = `<b style="color:#f0b050">${opsText("p5.ops.fa2f5c9c00237f", "This screen is out of date — reload it with Ctrl+Shift+R")}</b>`; return; }
  $("#meta").textContent = `${r.sessions.length}${opsText("p5.ops.ad76488b08265c", " sessions · ")}${r.root}`;
  $("#sessions").innerHTML = r.sessions.length ? r.sessions.map((s, i) => `<div class="lg sess ${st.cur && st.cur.sid === s.sid ? "sel" : ""}" data-i="${i}">
    <div class="hdr"><span class="t">${esc(s.sid)}</span><span class="tag">${esc(s.ds)}/${esc(s.ver)}</span>${s.split ? `<span class="tag">${esc(s.split)}</span>` : ""}<span class="s">${opsText("p5.ops.c79d773fe16a47", "Reviewed ")}${esc(s.labeled)}</span>${s.needs_review ? `<span class="tag warn">${opsText("p5.ops.a6ac05ce8708f0", "Re-review ")}${esc(s.needs_review)}</span>` : ""}</div>
    <div class="muted" style="font-size:12px">${esc(s.segment)} · ${esc(s.query_id)} · ${esc(s.started_at)} → ${esc(s.ended_at || opsText("p5.ops.7f964b5663bf76", "in progress"))}${opsText("p5.ops.3fb25b9152feba", " · crops ")}${esc((s.saved || {}).crops ?? "-")}${opsText("p5.ops.63e8c8f3de2da0", " · keyframes ")}${esc((s.saved || {}).keyframes ?? "-")}</div></div>`).join("")
    : `<div class="muted">${opsText("p5.ops.2f9e40bc38018b", "No sessions have been collected — pc_tools/collect_pull.py")}</div>`;
  document.querySelectorAll(".sess").forEach((el) => el.addEventListener("click", () => openSession(st.sessions[+el.dataset.i])));
}

async function openSession(s, keepSeg = null) {
  st.cur = s; st.seg = null; st.extraSegs = [];
  const note = $("#imgnote"); if (note) note.remove(); imgNoted = false;   // the picture notice is per session
  st.loadingText = () => opsText("p5.ops.8bf609c884cab5", "Loading…"); $("#cmeta").textContent = st.loadingText();   // said again if the language changes while loading
  st.data = await (await fetch(`/api/review/session/${s.ds}/${s.ver}/${s.sid}`)).json();
  const d = st.data;
  st.smeta = () => { $("#smeta").textContent = `${s.sid} · ${d.frames}${opsText("p5.ops.0f899020caf8ec", " frames · ")}${d.fps}${opsText("p5.ops.cf93cb4e03a883", " fps · person tracks ")}${d.person_tracks}${opsText("p5.ops.66252fadcf6699", " → confirmed ")}${d.labeled.length}${opsText("p5.ops.7e5d10edbb4c78", " + proposals ")}${d.proposals.length}${opsText("p5.ops.23cbe4081ef096", " (proposal criteria IoU ")}${d.proposal_params.iou} · ${d.proposal_params.gap_s}${opsText("p5.ops.b2428001570f53", "s)")}`; }; st.smeta();   // kept, to be drawn again in another language
  renderSegments(); loadSessions();
  st.loadingText = null; $("#cmeta").textContent = "";
  if (keepSeg) { const g = allSegments().find((x) => x.id === keepSeg); if (g) openSegment(g); }
}

function allSegments() { return [...st.data.labeled, ...st.data.proposals, ...st.extraSegs]; }
function labelOf(seg) { return st.data.labels[seg.id]; }

function renderSegments() {
  if (!st.data) return;
  const unl = $("#f-unlabeled").checked, pr = $("#f-pairs").checked, rd = $("#f-riding").checked, rv = $("#f-review").checked, mf = +$("#f-frames").value || 1;
  const segs = allSegments().filter((g) => { const L = labelOf(g); const needs = L && L.review_status === "hold";   // re-review = hold only (cleared once crops were excluded and saved, even if the tag remains)
    return g.frames >= mf && (!unl || !L) && (!pr || g.pairs.length) && (!rd || g.riding_geo) && (!rv || needs); });
  const done = Object.keys(st.data.labels).length;
  $("#segmeta").textContent = `${opsText("p5.ops.1d25300a8078df", "Showing ")}${segs.length}${opsText("p5.ops.96111657565b02", " of ")}${allSegments().length}${opsText("p5.ops.e3e494e7b7a46b", " · reviewed ")}${done}${done < GOAL ? `${opsText("p5.ops.e9a096d7c5ddb2", " (goal ")}${GOAL})` : " ✓"}`;
  $("#segments").innerHTML = segs.map((g) => { const L = labelOf(g); return `<div class="lg segrow ${st.seg && st.seg.id === g.id ? "sel" : ""} ${L ? "done" : ""}" data-id="${esc(g.id)}" data-key="${esc(segKey(g))}">
    <div class="hdr"><span class="t">${esc(g.id)}</span><span class="tag">${fmt(g.start_pts)}–${fmt(g.end_pts)}${opsText("p5.ops.c3bf656193f071", "s · ")}${esc(g.frames)}${opsText("p5.ops.2dfdb434387c36", " frames")}</span>
    ${g.riding_geo ? `<span class="tag warn" title="${opsText("p5.ops.c671a5efbcf2e6", "Number of frames in which the geometry rule saw this person as 'riding'")}">${opsText("p5.ops.96167bd7f79553", "System: riding? ")}${esc(g.riding_geo)}</span>` : ""}${g.pairs.length ? `<span class="tag" title="${opsText("p5.ops.1e9bbd6fa6294b", "Number of vehicles seen beside this person")}">${opsText("p5.ops.b2ebdccb15feed", "Beside-vehicle candidates ")}${g.pairs.length}</span>` : ""}
    ${g.events.length ? `<span class="tag ok" title="${opsText("p5.ops.8e93b858e79aa6", "A 'pedestrian beside a vehicle' report was actually sent")}">${opsText("p5.ops.c3aeaa7df7d8fc", "Reported")}</span>` : ""}${g.partially_labeled ? `<span class="tag">${opsText("p5.ops.0adc7d6eb58fcd", "Partly labeled")}</span>` : ""}
    ${L ? `<span class="badge running">${esc(labelNames()[L.label] || L.label)}</span>${L.review_status === "hold" ? `<span class="tag warn" title="${opsText("p5.ops.de4f78498713fb", "Tagged 'someone else is mixed in' but no photo is excluded — click the wrong crops to exclude them, or turn the tag off and save")}">${opsText("p5.ops.51b4246bb424eb", "Re-review")}</span>` : ""}` : ""}</div></div>`; }).join("") || `<div class="muted">${opsText("p5.ops.02945383ae3010", "No matching segments")}</div>`;
  document.querySelectorAll(".segrow").forEach((el) => el.addEventListener("click", () => openSegment(allSegments().find((g) => g.id === el.dataset.id))));
}

const imgCache = {};                                     // key = the full URL including the session (with relative paths only, another session's picture of the same name would be reused)
let imgNoted = false;                                     // when a picture does not load, ask why once — 409 means no face-blurred copy could be made (the server does not hand out the original instead)
function noteImgFail(url, ok) {                           // ok: whether the session and segment from when the picture was requested are still on screen (sessionGuard)
  if (imgNoted) return; imgNoted = true;
  fetch(url, { cache: "no-store" }).then((r) => (r.status === 409 ? r.json() : null)).then((j) => {
    if (!j || !ok()) { imgNoted = false; return; }        // so that a late answer does not stay on another session's or segment's screen
    let box = $("#imgnote");
    if (!box) { box = document.createElement("div"); box.id = "imgnote"; box.className = "tag warn"; box.style.display = "block"; box.style.margin = "6px 0"; $("#strip").before(box); }
    st.imgNote = () => `${opsText("p5.ops.bda1f2b7cf7bb0", "Cannot show the pictures — ")}${j.error || opsText("p5.ops.e93ce0fd6b24cb", "Could not make a face-blurred copy.")}` +
      (j.reason === "models_missing" ? opsText("p5.ops.6d25cc9d672d39", " (you can get the face detection model under 'Face blurring settings' in the desktop app)") : "");
    box.textContent = st.imgNote();
  }).catch(() => { imgNoted = false; });
}
function loadImg(file) {
  const url = fileUrl(file);
  if (imgCache[url]) return imgCache[url];
  const ok = sessionGuard();
  const p = new Promise((res) => {
    const im = new Image();
    im.onload = () => { const box = $("#imgnote"); if (box && ok()) { box.remove(); imgNoted = false; } res(im); };
    im.onerror = () => { if (imgCache[url] === p) delete imgCache[url]; if (ok()) noteImgFail(url, ok); res(null); };   // failures are not cached — once the model is downloaded, drawing again shows the picture
    im.src = url;
  });
  return (imgCache[url] = p);
}
function sessionGuard() {                                 // so that a late image-load callback does not draw the previous session's picture after a session switch
  const sid = st.cur && st.cur.sid, seg = st.seg && st.seg.id; return () => st.cur && st.cur.sid === sid && st.seg && st.seg.id === seg;
}
const sessionKey = (s) => s && [s.ds, s.ver, s.sid].join("/");
function viewGuard(cv) {                                  // zoom click: only while that canvas is still on screen and the session (ds/ver/sid) that opened the segment panel is the current one — a strip redrawn by an old panel left after a session change does not open; the strip of a saved segment does (reviews 3 · 4 · 6 · 7)
  const k0 = st.segKey; return () => cv.isConnected && !!st.cur && sessionKey(st.cur) === k0;
}
function tagBox(g, bbox, sc, color, text, bold, dashed = false, below = false) {   // below: the name tag goes inside the bottom of the box (when the top is covered by the number and ✖, as on crops)
  g.strokeStyle = color; g.lineWidth = bold ? 3 : 1.2; g.setLineDash(dashed ? [5, 3] : []);
  g.strokeRect(bbox[0] * sc, bbox[1] * sc, (bbox[2] - bbox[0]) * sc, (bbox[3] - bbox[1]) * sc); g.setLineDash([]);
  if (text) { g.font = `${bold ? "bold " : ""}11px sans-serif`; const w = g.measureText(text).width + 6; const x = Math.max(0, Math.min(bbox[0] * sc, g.canvas.width - w)), y = below ? Math.min(bbox[3] * sc - 14, g.canvas.height - 14) : Math.max(bbox[1] * sc - 14, 0);
    g.fillStyle = "rgba(0,0,0,.7)"; g.fillRect(x, y, w, 14); g.fillStyle = color; g.fillText(text, x + 3, y + 11); }
}
function isDark(im) {                                     // average brightness (night scenes get a correction)
  const t = document.createElement("canvas"); t.width = 64; t.height = 36; const g = t.getContext("2d"); g.drawImage(im, 0, 0, 64, 36);
  const d = g.getImageData(0, 0, 64, 36).data; let s = 0; for (let i = 0; i < d.length; i += 4) s += 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
  return s / (d.length / 4) < 75;
}
function ghostOf(k, seg) {                                 // when the target is not in this photo: where it will appear or was (the segment's start/end box — assumes a fixed camera)
  if (k.pts == null || seg.start_pts == null || seg.end_pts == null || !seg.bbox_first || !seg.bbox_last) return null;
  if (k.seq < seg.start_seq) return { bbox: seg.bbox_first, text: `${fmt(seg.start_pts - k.pts)}${opsText("p5.ops.62c146fa730927", "s later: appears here")}` };
  if (k.seq > seg.end_seq) return { bbox: seg.bbox_last, text: `${fmt(k.pts - seg.end_pts)}${opsText("p5.ops.764b24a4d9b147", "s earlier: was here")}` };
  const a = (k.seq - seg.start_seq) / Math.max(seg.end_seq - seg.start_seq, 1);
  return { bbox: seg.bbox_first.map((v, j) => v + (seg.bbox_last[j] - v) * a), text: opsText("p5.ops.ef952011b0be28", "Around here (estimated)") };
}
function markTarget(g, cw, b, sc, zoom, color, text, dashed) {   // white outer line + colored inner line + arrow above + name tag
  const x = b[0] * sc, y = b[1] * sc, w = (b[2] - b[0]) * sc, h = (b[3] - b[1]) * sc;
  g.save(); if (dashed) g.setLineDash([7 * zoom, 5 * zoom]);
  g.lineWidth = 6 * zoom; g.strokeStyle = "rgba(255,255,255,.9)"; g.strokeRect(x, y, w, h);
  g.lineWidth = 3 * zoom; g.strokeStyle = color; g.strokeRect(x, y, w, h); g.restore();
  const cx = x + w / 2, ay = Math.max(y - 6 * zoom, 14 * zoom);
  g.fillStyle = color; g.beginPath(); g.moveTo(cx, ay); g.lineTo(cx - 9 * zoom, ay - 14 * zoom); g.lineTo(cx + 9 * zoom, ay - 14 * zoom); g.closePath(); g.fill();
  g.font = `bold ${12 * zoom}px sans-serif`; const tw = g.measureText(text).width + 8 * zoom; const tx = Math.min(Math.max(cx - tw / 2, 0), Math.max(cw - tw, 0));
  g.fillStyle = "rgba(0,0,0,.75)"; g.fillRect(tx, ay - 30 * zoom, tw, 15 * zoom); g.fillStyle = color; g.fillText(text, tx + 4 * zoom, ay - 18 * zoom);
}
function drawInset(g, im, c, b, dark, zoom, y0) {           // small target: an inset magnifying the original pixels at the top right (returns the height it takes)
  const m = 0.6; const bw = (b[2] - b[0]) * 0.5, bh = (b[3] - b[1]) * 0.5;      // coordinates in the original (the half-size copy)
  const sx = Math.max(0, b[0] * 0.5 - bw * m), sy = Math.max(0, b[1] * 0.5 - bh * m), sw = Math.min(im.width - sx, bw * (1 + 2 * m)), sh = Math.min(im.height - sy, bh * (1 + 2 * m));
  const S = Math.min(4, (c.height * 0.45) / Math.max(sh, 1)); const dw = sw * S, dh = sh * S, dx = c.width - dw - 6 * zoom, dy = y0;
  if (dy + dh > c.height) return 0;
  if (dark) g.filter = "brightness(1.45) contrast(1.15)";
  g.imageSmoothingEnabled = true; g.drawImage(im, sx, sy, sw, sh, dx, dy, dw, dh); g.filter = "none";
  g.lineWidth = 3 * zoom; g.strokeStyle = "#ffffff"; g.strokeRect(dx, dy, dw, dh); g.lineWidth = 2 * zoom; g.strokeStyle = "#ff3030"; g.strokeRect(dx + (b[0] * 0.5 - sx) * S, dy + (b[1] * 0.5 - sy) * S, bw * S, bh * S);
  g.fillStyle = "rgba(0,0,0,.75)"; g.fillRect(dx, dy + dh - 15 * zoom, dw, 15 * zoom); g.fillStyle = "#ffe040"; g.font = `bold ${11 * zoom}px sans-serif`; g.fillText(`${opsText("p5.ops.cc4cd3c0686fc4", "Zoom ×")}${S.toFixed(1)}`, dx + 4 * zoom, dy + dh - 4 * zoom);
  return dh;
}
function paintKeyframe(c, im, k, seg, letter, zoom = 1) {   // boxes over a keyframe (half-size copy) — the target gets a spotlight, a double outline and an arrow in every photo; when absent, a dashed box where it will appear
  c.width = Math.round(im.width * zoom); c.height = Math.round(im.height * zoom);
  const g = c.getContext("2d");
  const dark = isDark(im); if (dark) g.filter = "brightness(1.45) contrast(1.15)";
  g.drawImage(im, 0, 0, c.width, c.height); g.filter = "none";
  const sc = 0.5 * zoom, hl = st.hlVehicle, cand = new Set([...seg.pairs.map((p) => p.v), ...st.extraVehicles]);
  const mine = k.boxes.persons.filter((p) => seg.tracks.includes(p.track));
  const hv = hl == null ? [] : k.boxes.vehicles.filter((v) => v.track === hl);        // the vehicle chosen in question 4 — highlighted in every photo it appears in
  const ghost = mine.length ? null : ghostOf(k, seg);
  const focus = [...mine.map((p) => p.bbox), ...hv.map((v) => v.bbox), ...(ghost ? [ghost.bbox] : [])];
  if (focus.length) {                                       // spotlight: darken outside the targets (lighter when only the expected place is shown)
    g.save(); g.fillStyle = mine.length || hv.length ? "rgba(0,0,0,.42)" : "rgba(0,0,0,.22)"; g.beginPath(); g.rect(0, 0, c.width, c.height);
    for (const b of focus) { const m = 12 * zoom; g.rect(b[0] * sc - m, b[1] * sc - m, (b[2] - b[0]) * sc + 2 * m, (b[3] - b[1]) * sc + 2 * m); }
    g.fill("evenodd"); g.restore();
  }
  for (const v of k.boxes.vehicles) { if (v.track === hl) continue; const isC = cand.has(v.track); tagBox(g, v.bbox, sc, isC ? "#e080ff" : "#a070c0", `#${v.track}${isC ? " " + (v.class || "") : ""}`, isC, !!v.interp); }
  for (const p of k.boxes.persons) { if (!seg.tracks.includes(p.track)) tagBox(g, p.bbox, sc, "#80c0ff", `#${p.track}`, false, !!p.interp); }
  for (const p of mine) markTarget(g, c.width, p.bbox, sc, zoom, "#ff3030", `#${p.track}${opsText("p5.ops.b10ce90bedc7c2", " this person")}${p.interp ? opsText("p5.ops.a28233e0489546", " (estimated)") : ""}`, !!p.interp);
  for (const v of hv) markTarget(g, c.width, v.bbox, sc, zoom, "#ffe040", `#${v.track}${opsText("p5.ops.4a1ac11d4d3844", " this vehicle")}${v.interp ? opsText("p5.ops.a28233e0489546", " (estimated)") : ""}`, !!v.interp);
  if (ghost) markTarget(g, c.width, ghost.bbox, sc, zoom, "#ff9040", ghost.text, true);
  let iy = 6 * zoom;                                        // a small target (under 22% of the frame height) gets a magnified inset — two targets stack vertically
  for (const p of mine.slice(0, 2)) { if ((p.bbox[3] - p.bbox[1]) * sc < c.height * 0.22) { const h = drawInset(g, im, c, p.bbox, dark, zoom, iy); if (h) iy += h + 6 * zoom; } }
  if (letter) { g.fillStyle = "rgba(0,0,0,.75)"; g.fillRect(0, 0, 34 * zoom, 26 * zoom); g.fillStyle = "#ffe040"; g.font = `bold ${18 * zoom}px sans-serif`; g.fillText(letter, 8 * zoom, 20 * zoom); }
}
function openZoom(render, caption) {                        // zoom modal (closes on click or Esc)
  const m = $("#zoom"); const c = $("#zoom canvas"); render(c); $("#zoom .cap").textContent = caption(); m.hidden = false;
  st.zoom = { render, caption };                            // kept, so a language change can draw it again while it is open
}
function drawKeyframe(k, seg, into, letter) {
  const c = document.createElement("canvas"); c.dataset.seq = k.seq; c.title = opsText("p5.ops.f973382905eadb", "Click to enlarge");
  const ok = sessionGuard();
  loadImg(k.file).then((im) => { if (im && ok()) paintKeyframe(c, im, k, seg, letter, 1); });
  const zv = viewGuard(c); c.addEventListener("click", () => zv() && loadImg(k.file).then((im) => im && zv() && openZoom((cz) => paintKeyframe(cz, im, k, seg, letter, 2.2), () => `${letter} · ${fmt(k.pts)}${opsText("p5.ops.d0b5a5408721ea", "s — red = this person, orange dashed = where this person will appear or was, yellow = chosen vehicle, purple = vehicle candidates, blue = other people, dashed = position estimated while detection briefly dropped out")}`)));
  const wrap = document.createElement("div"); wrap.className = "kf"; wrap.appendChild(c);
  const rel = k.pts == null || seg.start_pts == null ? "" : (k.pts < seg.start_pts ? `${opsText("p5.ops.8af4d9a1b61a8c", "Outside the segment: ")}${fmt(seg.start_pts - k.pts)}${opsText("p5.ops.1191d3d213102a", "s before")}` : (k.pts > seg.end_pts ? `${opsText("p5.ops.8af4d9a1b61a8c", "Outside the segment: ")}${fmt(k.pts - seg.end_pts)}${opsText("p5.ops.8df7f2ef3fc1d8", "s after")}` : opsText("p5.ops.afdceec6ed106d", "Inside the segment")));
  const cap = document.createElement("div"); cap.className = "muted"; cap.textContent = `${letter ? letter + " · " : ""}${fmt(k.pts)}${opsText("p5.ops.c3bf656193f071", "s · ")}${rel}`; wrap.appendChild(cap);
  into.appendChild(wrap);
}
function kfForVehicle(v, seg) {                          // a vehicle that is not a candidate: find a keyframe showing its box (inside the segment first)
  let best = null;
  for (const k of st.data.keyframes) { const b = k.boxes.vehicles.find((x) => x.track === v); if (!b) continue;
    const inside = k.seq >= seg.start_seq && k.seq <= seg.end_seq; const dist = inside ? 0 : Math.min(Math.abs(k.seq - seg.start_seq), Math.abs(k.seq - seg.end_seq));
    if (!best || (inside && !best.inside) || (inside === best.inside && dist < best.dist)) best = { seq: k.seq, bbox: b.bbox, inside, dist, cls: b.class }; }
  return best;
}
function paintVehicleThumb(c, im, kf, color, H) {
  const sc = 0.5, m = 0.35; const b = kf.bbox; const w = (b[2] - b[0]) * sc, h = (b[3] - b[1]) * sc;
  const x0 = Math.max(0, b[0] * sc - w * m), y0 = Math.max(0, b[1] * sc - h * m), x1 = Math.min(im.width, b[2] * sc + w * m), y1 = Math.min(im.height, b[3] * sc + h * m);
  const S = H / Math.max(y1 - y0, 1); c.width = Math.round((x1 - x0) * S); c.height = H;
  const g = c.getContext("2d"); g.drawImage(im, x0, y0, x1 - x0, y1 - y0, 0, 0, c.width, c.height);
  g.strokeStyle = color; g.lineWidth = Math.max(2, H / 40); g.strokeRect((b[0] * sc - x0) * S, (b[1] * sc - y0) * S, w * S, h * S);
}
function thumbFromKeyframe(kf, color, label) {
  const c = document.createElement("canvas"); c.className = "vthumb"; c.title = label() + opsText("p5.ops.688a46b0102b6b", " (click to enlarge)");
  const kfile = st.data.keyframes.find((k) => k.seq === kf.seq); if (!kfile) return c;
  const okv = sessionGuard();
  loadImg(kfile.file).then((im) => { if (im && okv()) paintVehicleThumb(c, im, kf, color, 96); });
  const zv = viewGuard(c); c.addEventListener("click", (ev) => { ev.stopPropagation(); if (zv()) loadImg(kfile.file).then((im) => im && zv() && openZoom((cz) => paintVehicleThumb(cz, im, kf, color, 420), () => `${label()} · ${fmt(kfile.pts)}${opsText("p5.ops.1fd639e1ec96a7", "s")}`)); });
  return c;
}

function letterOfSeq(seq) { const i = curKfs.findIndex((k) => k.seq === seq); return i >= 0 ? letters(i) : null; }
function kfOfCrop(c) {                                    // the strip photo closest to the moment the crop was cut — the same frame gives 'photo B', within 2 s 'near B', otherwise null
  if (!curKfs.length || c.pts == null) return null;
  let best = null; for (const k of curKfs) { if (k.pts == null) continue; const d = Math.abs(k.pts - c.pts); if (!best || d < best.d) best = { k, d }; }
  if (!best || best.d > 2) return null;
  const L = letterOfSeq(best.k.seq); return L ? { seq: best.k.seq, letter: L, exact: best.k.seq === c.seq || best.d <= 0.2, dt: best.k.pts - c.pts } : null;
}
function pickStripPhoto(seq) {                             // clicking a crop's 'photo B' gives that strip photo a teal border and scrolls to it
  $("#strip").querySelectorAll(".kf.pick").forEach((e) => e.classList.remove("pick"));
  const cv = $("#strip").querySelector(`canvas[data-seq="${seq}"]`); if (!cv) return;
  cv.closest(".kf").classList.add("pick"); cv.scrollIntoView({ inline: "center", block: "nearest" });
}
function pairRow(seg, p, E) {
  const vt = st.data.vehicle_tracks[String(p.v)] || {}; const cls = vehicleNames()[vt.class || p.class] || vt.class || p.class || opsText("p5.ops.02cb09e20c94f2", "Vehicle");
  const L_ = p.kf ? letterOfSeq(p.kf.seq) : null;
  const note = p.manual ? opsText("p5.ops.8fc5e49e68cb9d", "vehicle added by hand") : (p.kf ? (p.kf.in_range ? "" : opsText("p5.ops.1231ae89280405", "photo is from a moment outside the segment")) : opsText("p5.ops.6714cbb272e2da", "no photo (vehicle seen only briefly)"));
  const sys = p.manual ? opsText("p5.ops.b504830457536b", "Not a candidate for the system") : `${opsText("p5.ops.4d78c94aa0abf9", "The system saw it beside in ")}${esc(p.near)}${opsText("p5.ops.996a110855e4b6", " frames")}${p.hit ? `${opsText("p5.ops.8f994d5402fba1", " · reported: ")}${esc(p.hit)}${opsText("p5.ops.2dfdb434387c36", " frames")}` : ""}`;
  return `<div class="pairrow" data-v="${esc(p.v)}" title="${opsText("p5.ops.48f4cb3e43007b", "Click the row to show this vehicle in yellow in the strip above")}"><span class="vth" data-v="${esc(p.v)}"></span>
      <span class="vname"><b>${esc(cls)}</b> <span class="muted">#${esc(p.v)}</span>${L_ ? ` <span class="kfl" title="${opsText("p5.ops.5ba7fce37eb768", "Cut from this photo of the strip above — click the row to give that photo a yellow border")}">${opsText("p5.ops.1261768ab3cc99", "Photo ")}${L_}</span>` : ""}<br><small class="muted">${sys}${note ? ` · ${note}` : ""}</small></span>
      <label class="opt2"><input type="radio" name="tr-${esc(p.v)}" value="near" ${E && E.truth === "near" ? "checked" : ""}><span>${opsText("p5.ops.0cefb7d0af48cb", "Yes, right at its side")}</span></label>
      <label class="opt2"><input type="radio" name="tr-${esc(p.v)}" value="not_near" ${E && E.truth === "not_near" ? "checked" : ""}><span>${opsText("p5.ops.37c840c0ce988a", "No (in front/behind · far)")}</span></label>
      <label class="opt2"><input type="radio" name="tr-${esc(p.v)}" value="unknown" ${E && E.truth === "unknown" ? "checked" : ""}><span>${opsText("p5.ops.e22b2bf8d1bf15", "Not sure (perspective · occlusion)")}</span></label>
      ${p.manual ? `<button type="button" class="ghost sm rmv" data-v="${esc(p.v)}">${opsText("p5.ops.dcf119656c35fe", "Remove")}</button>` : ""}</div>`;
}

function renderPairs(seg) {
  const d = st.data;
  const manual = st.extraVehicles.filter((v) => !seg.pairs.some((p) => p.v === v)).map((v) => { const kf = kfForVehicle(v, seg); return { v, manual: true, kf: kf && { seq: kf.seq, bbox: kf.bbox, in_range: kf.inside }, class: kf && kf.cls, near: 0, inside: 0, hit: 0 }; });
  const rows = [...seg.pairs, ...manual];
  $("#pairs").innerHTML = rows.map((p) => pairRow(seg, p, d.pairs[`${seg.id}-v${p.v}`])).join("")
    + `<div class="row wrap" style="margin-top:8px;font-size:12px"><span class="muted">${rows.length ? opsText("p5.ops.525056d6013453", "If a vehicle that is not a candidate was actually beside this person,") : opsText("p5.ops.012f24744f6e43", "The system found no beside candidates. If a vehicle was actually beside this person,")}${opsText("p5.ops.c46ebfa416297a", " enter the number of its purple box in the strip above and add it:")}</span>
       <input id="p-extra" size="6" placeholder="${opsText("p5.ops.b66e866f0c9979", "#number")}"><button type="button" id="p-add" class="ghost sm">${opsText("p5.ops.7fe298f2e2060d", "Add vehicle")}</button></div>`;
  for (const p of rows) {
    const holder = $("#pairs").querySelector(`.vth[data-v="${CSS.escape(String(p.v))}"]`);
    if (holder && p.kf) holder.appendChild(thumbFromKeyframe(p.kf, "#e080ff", () => `${opsText("p5.ops.7911604abdb892", "Vehicle #")}${p.v}`));
  }
  $("#pairs").querySelectorAll(".pairrow").forEach((row) => row.addEventListener("click", (ev) => {
    if (ev.target.closest("label, button, input")) return;
    st.hlVehicle = +row.dataset.v; redrawStrip(seg);
  }));
  $("#p-add").addEventListener("click", () => { const v = +($("#p-extra").value.replace("#", "")); if (!v) return;
    if (!st.data.vehicle_tracks[String(v)]) { say(() => `#${v}${opsText("p5.ops.6c1f3338a04855", " is not a vehicle track in this session")}`); return; }
    if (!st.extraVehicles.includes(v)) st.extraVehicles.push(v); renderPairs(seg); redrawStrip(seg); });
  $("#pairs").querySelectorAll(".rmv").forEach((b) => b.addEventListener("click", () => { st.extraVehicles = st.extraVehicles.filter((v) => v !== +b.dataset.v); renderPairs(seg); redrawStrip(seg); }));
}

let curKfs = [];
function redrawStrip(seg) {
  const strip = $("#strip"); strip.innerHTML = ""; curKfs.forEach((k, i) => drawKeyframe(k, seg, strip, letters(i)));
  const hl = st.hlVehicle;
  if (hl != null) {                                        // chosen vehicle: a yellow border on every photo it appears in; scroll to the photo it was cut from (otherwise the first photo inside the segment)
    const pc = seg.pairs.find((q) => q.v === hl); const kf = (pc && pc.kf) || kfForVehicle(hl, seg);
    const has = curKfs.filter((k) => k.boxes.vehicles.some((v) => v.track === hl));
    let target = null;
    for (const k of has) { const cv = strip.querySelector(`canvas[data-seq="${k.seq}"]`); if (!cv) continue;
      cv.closest(".kf").classList.add("hl"); const cap = cv.closest(".kf").querySelector(".muted"); if (cap) cap.textContent += `${opsText("p5.ops.f09333d96d9b16", " · vehicle #")}${hl}`;
      if (!target || (kf && k.seq === kf.seq)) target = cv; }
    if (target) target.scrollIntoView({ inline: "center", block: "nearest" });
    say(() => has.length ? `${opsText("p5.ops.7911604abdb892", "Vehicle #")}${hl}${opsText("p5.ops.6d4a2223550eb4", ": yellow boxes in ")}${has.length}${opsText("p5.ops.3aaa96d138c36c", " photos of the strip (")}${has.map((k) => letterOfSeq(k.seq)).filter(Boolean).join(", ")})` : `${opsText("p5.ops.7911604abdb892", "Vehicle #")}${hl}${opsText("p5.ops.914d6554f00b7f", " is not visible in the photos of this strip — judge by the thumbnail in question 4")}`);
  }
}

function say(text) { st.say = text; $("#lstat").textContent = text(); }   // the status line; how to say it is kept for a language change

function resetForm() {
  const f = $("#lab"); if (!f) return;
  f.querySelectorAll("input[type=checkbox], input[type=radio]").forEach((r) => (r.checked = false));
  f.querySelectorAll("input[type=text], input[type=number], input:not([type])").forEach((r) => (r.value = ""));
  const v = f.querySelector("input[name=vis][value=visible]"); if (v) v.checked = true;
}
function openSegment(seg) {
  for (const k of Object.keys(imgCache)) delete imgCache[k];   // fetch the pictures again whenever a segment opens — the face-blur settings may have changed meanwhile (the server sends no-store)
  st.segKey = sessionKey(st.cur);                           // this segment panel's session — the zoom click compares against it (viewGuard)
  st.seg = seg; st.hlVehicle = null; resetForm(); renderSegments();
  const d = st.data, L = labelOf(seg);
  st.extraVehicles = L ? Object.values(d.pairs).filter((p) => p.person_segment_id === seg.id && !seg.pairs.some((q) => q.v === p.vehicle_track)).map((p) => p.vehicle_track) : [];
  $("#card").innerHTML = "";
  const s0 = (seg.start_pts ?? 0) - 6, s1 = (seg.end_pts ?? 0) + 6;
  const must = new Set(seg.pairs.map((p) => p.kf && p.kf.seq).filter((x) => x != null));    // keep the keyframes of the candidate vehicles' photos in the strip
  curKfs = d.keyframes.filter((k) => k.pts != null && k.pts >= s0 && k.pts <= s1);
  if (curKfs.length > 10) { const step = Math.ceil(curKfs.length / 10); curKfs = curKfs.filter((k, i) => i % step === 0 || must.has(k.seq)); }
  for (const q of must) { if (!curKfs.some((k) => k.seq === q)) { const kf = d.keyframes.find((k) => k.seq === q); if (kf) curKfs.push(kf); } }
  curKfs.sort((a, b) => a.seq - b.seq);
  st.excluded = new Set(L ? L.excluded_crops || [] : []);
  paintSegment(seg);
  const f = $("#lab"); f.hidden = false;
  f.querySelectorAll("input[name=label]").forEach((r) => (r.checked = L ? L.label === r.value : false));
  f.querySelectorAll("input[name=tag]").forEach((r) => (r.checked = !!(L && (L.sub_tags || []).includes(r.value))));
  f.querySelectorAll("input[name=vis]").forEach((r) => (r.checked = L ? L.visibility === r.value : r.value === "visible"));
  const r3 = (x) => (x == null || x === "" ? "" : Math.round(Number(x) * 1000) / 1000);
  $("#l-start").value = r3(L ? L.start_pts : seg.start_pts); $("#l-end").value = r3(L ? L.end_pts : seg.end_pts);
  $("#l-tracks").value = (L ? L.tracker_ids : seg.tracks).join(","); $("#l-reason").value = L ? L.reason || "" : ""; $("#l-note").value = L ? L.note || "" : "";
  $("#pairs-q").hidden = false;
  renderPairs(seg);
  say(() => L ? `${opsText("p5.ops.214d601c10bdf6", "Saved ")}${L.reviewed_at}${L.legacy_id ? `${opsText("p5.ops.191c81ff58f3ed", " (old number ")}${L.legacy_id})` : ""}` : opsText("p5.ops.19e3dc232f5b9c", "Not reviewed"));
}
function paintSegment(seg) {                              // the segment panel's texts and pictures (drawn again when the language changes; answers in the form stay)
  const d = st.data, L = labelOf(seg);
  $("#cmeta").textContent = `${seg.id} · ${fmt(seg.start_pts)}${opsText("p5.ops.5086aadd08abba", "s to ")}${fmt(seg.end_pts)}${opsText("p5.ops.ad67fee25687ab", "s, seen in ")}${seg.frames}${opsText("p5.ops.c004b3394780d1", " frames")}${L ? opsText("p5.ops.b2154e1de15f9d", " · confirmed label") : opsText("p5.ops.37abdd39371e86", " · proposal")}`;
  $("#advinfo").textContent = `${opsText("p5.ops.4cd4f543d95102", "Track numbers ")}${seg.tracks.join(", ")}${opsText("p5.ops.527f46a2084d80", " · max height ")}${seg.h_max}${opsText("p5.ops.685c64f3fd01bf", "px · frames the system's geometry rule saw as 'riding': ")}${seg.riding_geo}${opsText("p5.ops.8f994d5402fba1", " · reported: ")}${seg.events.length}${opsText("p5.ops.5229fa94c94d6e", " · proposal criteria IoU ")}${d.proposal_params.iou}/${d.proposal_params.gap_s}${opsText("p5.ops.1fd639e1ec96a7", "s")}`;
  redrawStrip(seg);
  if (!curKfs.length) $("#strip").innerHTML = `<div class="muted">${opsText("p5.ops.118ea04c920641", "No keyframes around this segment (saved every 3 s) — a candidate for the 'Not enough photos' tag")}</div>`;
  const multi = seg.tracks.length > 1, tIdx = (t) => Math.max(seg.tracks.indexOf(t), 0) % 4;   // merged segment: a different number color per track shows where 'the person changes midway'
  const legend = multi ? `<br><small>${opsText("p5.ops.8a4366cd3b381f", "Number color = track: ")}${seg.tracks.map((t) => { const ns = seg.crops.map((c, i) => (c.track === t ? i + 1 : null)).filter(Boolean); return `<span class="tk t${tIdx(t)}">#${esc(t)}</span>${ns.length ? ` ${ns[0]}${ns.length > 1 ? `~${ns[ns.length - 1]}` : ""}` : opsText("p5.ops.8d8598cc14a2c4", " (no photos)")}`; }).join(" · ")}</small>` : "";
  $("#crops").innerHTML = `<div class="croplab">${opsText("p5.ops.1790dd5e44dfe2", "This person")}<br><small>${opsText("p5.ops.76391ee9fbc44d", "(crops in time order, red = this person, blue = other people, purple = vehicles)")}<br>${opsText("p5.ops.c04b073f9637fb", "Click a photo = enlarge")}<br>${opsText("p5.ops.738a8ba35277a9", "✖ = exclude as someone else / a false detection")}${legend}</small></div>` + (seg.crops.map((c, i) => `<figure class="${st.excluded.has(c.file) ? "ex" : ""}" data-file="${esc(c.file)}"><span class="num t${tIdx(c.track)}">${i + 1}</span><button type="button" class="exbtn" title="${opsText("p5.ops.fb6adc6b3bf2e0", "Exclude/restore this photo as 'someone else or a false detection'")}">✖</button><canvas data-i="${i}" title="${opsText("p5.ops.f973382905eadb", "Click to enlarge")}"></canvas><figcaption>${i + 1} · ${fmt(c.pts)}${opsText("p5.ops.1fd639e1ec96a7", "s")}${multi ? ` · #${esc(c.track)}` : ""}${(() => { const m = kfOfCrop(c); return m ? ` <span class="kfl" data-seq="${esc(m.seq)}" title="${m.exact ? opsText("p5.ops.d4e5560c29ffc2", "Same moment as this photo of the strip above") : `${opsText("p5.ops.e949510a5536be", "From photo ")}${m.letter}${opsText("p5.ops.9d80a4e29f40db", " of the strip above: ")}${fmt(Math.abs(m.dt))}${opsText("p5.ops.ed9728c7cea796", "s ")}${m.dt > 0 ? opsText("p5.ops.d9f427c3257e81", "earlier") : opsText("p5.ops.c65326b2de9362", "later")}`}${opsText("p5.ops.c574aeb9d4b651", " — click to go to that photo")}">${opsText("p5.ops.1261768ab3cc99", "Photo ")}${m.letter}${m.exact ? "" : opsText("p5.ops.a88cd993f75e34", " (approx.)")}</span>` : ""; })()}</figcaption><span class="exmark">${opsText("p5.ops.73698f3e3666a8", "Excluded")}</span></figure>`).join("") || `<div class="muted">${opsText("p5.ops.fd494efa0788e4", "No crops — judge by the red box in the strip above")}</div>`);
  const paintCrop = (cv, im, c, zoom) => { const S = (150 * zoom) / im.height; cv.width = Math.round(im.width * S); cv.height = Math.round(150 * zoom); const g = cv.getContext("2d"); g.drawImage(im, 0, 0, cv.width, cv.height);
    for (const o of c.others || []) tagBox(g, o.bbox, S, o.type === "vehicle" ? "#e080ff" : (o.mine ? "#ff8080" : "#80c0ff"), `#${o.track}${o.type === "vehicle" ? " " + (vehicleNames()[o.class] || o.class || "") : (o.mine ? opsText("p5.ops.d09a0eaa36f540", " this person (other track)") : "")}`, o.type === "vehicle" || o.mine, false, true);
    const b = c.bbox_in_crop; if (b) { g.lineWidth = 4; g.strokeStyle = "rgba(255,255,255,.9)"; g.strokeRect(b[0] * S, b[1] * S, (b[2] - b[0]) * S, (b[3] - b[1]) * S); g.lineWidth = 2; g.strokeStyle = "#ff3030"; g.strokeRect(b[0] * S, b[1] * S, (b[2] - b[0]) * S, (b[3] - b[1]) * S); } };
  const okc = sessionGuard();
  seg.crops.forEach((c, i) => { const cv = $("#crops").querySelector(`canvas[data-i="${i}"]`); loadImg(c.file).then((im) => { if (im && okc()) paintCrop(cv, im, c, 1); });
    const zv = viewGuard(cv); cv.addEventListener("click", () => zv() && loadImg(c.file).then((im) => im && zv() && openZoom((cz) => paintCrop(cz, im, c, 4), () => `${opsText("p5.ops.d34a2289a02bad", "Crop ")}${i + 1} · ${fmt(c.pts)}${opsText("p5.ops.dcb34eced5b3eb", "s · track #")}${c.track}${(() => { const m = kfOfCrop(c); return m ? `${opsText("p5.ops.dfa89111dae6cd", " · strip photo ")}${m.letter}${m.exact ? "" : opsText("p5.ops.a88cd993f75e34", " (approx.)")}` : ""; })()}${opsText("p5.ops.8e70eb704e69b8", " — red = this person, blue = other people, purple = vehicles (the surroundings are context)")}`))); });
  $("#crops").querySelectorAll("figcaption .kfl").forEach((b) => b.addEventListener("click", (ev) => { ev.stopPropagation(); pickStripPhoto(+b.dataset.seq); }));
  $("#crops").querySelectorAll("figure[data-file] .exbtn").forEach((bt) => bt.addEventListener("click", (ev) => {
    ev.stopPropagation(); const fg = bt.closest("figure"); const f = fg.dataset.file; if (st.excluded.has(f)) st.excluded.delete(f); else st.excluded.add(f);
    fg.classList.toggle("ex", st.excluded.has(f));
    say(() => st.excluded.size ? `${opsText("p5.ops.8f618477f2de25", "Excluded photos: ")}${st.excluded.size}${opsText("p5.ops.789371c8aa64db", " — if the reason is 'someone else', turn on 'Someone else is mixed in' in question 2 (it is not turned on automatically)")}` : "");
  }));
}

function ptsToSeq(pts) {                                   // start/end seconds → processing sequence number (linear approximation inside the segment)
  const seg = st.seg; if (pts == null || seg.start_pts == null || seg.end_pts === seg.start_pts) return null;
  const r = (pts - seg.start_pts) / (seg.end_pts - seg.start_pts); return Math.round(seg.start_seq + r * (seg.end_seq - seg.start_seq));
}

async function save(goNext = true) {
  const seg = st.seg; if (!seg) return;
  const f = $("#lab"); const label = (f.querySelector("input[name=label]:checked") || {}).value;
  if (!label) { say(() => opsText("p5.ops.12d8f76a4bd43c", "Choose an answer to question 1")); return; }
  const tracks = $("#l-tracks").value.split(",").map((x) => +x.trim()).filter((x) => x);
  const sp = +$("#l-start").value, ep = +$("#l-end").value;
  const L = labelOf(seg);
  const narrowed = Math.abs(sp - seg.start_pts) > 0.05 || Math.abs(ep - seg.end_pts) > 0.05;
  const body = { ds: st.cur.ds, ver: st.cur.ver, sid: st.cur.sid, ui_version: UI_VERSION, segment: {
    annotation_segment_id: seg.id, tracker_ids: tracks, start_pts: sp, end_pts: ep,
    start_seq: narrowed ? ptsToSeq(sp) : seg.start_seq, end_seq: narrowed ? ptsToSeq(ep) : seg.end_seq, label,
    sub_tags: [...f.querySelectorAll("input[name=tag]:checked")].map((r) => r.value),
    visibility: (f.querySelector("input[name=vis]:checked") || {}).value, reason: $("#l-reason").value, note: $("#l-note").value.trim(), evidence_pts: [],
    excluded_crops: [...st.excluded], proposal: { id: seg.id, merged: seg.merged, tracks: seg.tracks }, proposal_params: st.data.proposal_params,
    ...(L && L.legacy_id ? { legacy_id: L.legacy_id } : {}) } };
  say(() => opsText("p5.ops.88daaeedfe4c69", "Saving…"));
  let r;
  try { r = await (await fetch("/api/review/label", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json(); }
  catch (e) { say(() => `${opsText("p5.ops.7b77d9b2e897f8", "Save failed: ")}${e}`); return; }
  if (r.error) { say(() => r.error); return; }
  const newId = r.annotation_segment_id;
  const vs = [...seg.pairs.map((p) => p.v), ...st.extraVehicles];
  for (const v of vs) {
    const tr = (f.querySelector(`input[name="tr-${CSS.escape(String(v))}"]:checked`) || {}).value; if (!tr) continue;
    const pc = seg.pairs.find((q) => q.v === v); const kfp = pc && pc.kf ? (st.data.keyframes.find((k) => k.seq === pc.kf.seq) || {}).pts : null;
    const ep_ = { episode_id: `${newId}-v${v}`, person_segment_id: newId, vehicle_track: v, vehicle_segment_id: `v${v}`, start_pts: sp, end_pts: ep, truth: tr, reason: "", manual: st.extraVehicles.includes(v) && !seg.pairs.some((p) => p.v === v),
      ...(kfp != null ? { evidence_pts: [Math.round(kfp * 1000) / 1000] } : {}) };   // time of the evidence photo (the keyframe of the question 4 thumbnail) — the time reference for replay evaluation
    await fetch("/api/review/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ds: st.cur.ds, ver: st.cur.ver, sid: st.cur.sid, episode: ep_ }) });
  }
  let remainder = null;                                    // when saved with a narrowed time range, review the remaining segment next (splitting a state change within one track)
  if (narrowed && (ep < seg.end_pts - 0.05 || sp > seg.start_pts + 0.05)) remainder = { tracks, from: ep < seg.end_pts - 0.05 ? ptsToSeq(ep) + 1 : seg.start_seq, to: ep < seg.end_pts - 0.05 ? seg.end_seq : ptsToSeq(sp) - 1 };
  const prevKeys = [...document.querySelectorAll(".segrow")].map((el) => el.dataset.key);   // the order visible before saving (to continue with the next row)
  const curKey = seg.tracks.join(",") + "@" + seg.start_seq;
  await openSession(st.cur, null);
  if (remainder && remainder.to > remainder.from) {
    const seg2 = await (await fetch(`/api/review/segment/${st.cur.ds}/${st.cur.ver}/${st.cur.sid}?tracks=${remainder.tracks.join(",")}&start_seq=${remainder.from}&end_seq=${remainder.to}`)).json();
    if (seg2 && !seg2.error) { st.extraSegs.push(seg2); renderSegments(); openSegment(seg2); say(() => `${opsText("p5.ops.a944ddf12a2c1a", "Saved → review the remaining segment ")}${seg2.id}${opsText("p5.ops.e13b3013a89430", " next")}`); return; }
  }
  say(() => `${opsText("p5.ops.622afd5f2b843c", "Saved (reviewed ")}${r.labeled})` + (r.review_status === "hold" ? opsText("p5.ops.8ddc1dafcd8ea2", " — still needs re-review: 'Someone else is mixed in' is on but no photo is excluded") : ""));
  if (goNext) nextAfter(prevKeys, curKey);
}

function segKey(g) { return g.tracks.join(",") + "@" + g.start_seq; }
function nextAfter(prevKeys, curKey) {                    // open the row 'after' the current one in the list from before saving (saving moves the row to the confirmed list and changes the order, so the pre-save order is used)
  const i = prevKeys.indexOf(curKey);
  const nowVisible = [...document.querySelectorAll(".segrow")]; const byKey = {}; nowVisible.forEach((el) => (byKey[el.dataset.key] = el));
  const after = prevKeys.slice(i + 1).filter((k) => byKey[k]);
  const pick = after.find((k) => !byKey[k].classList.contains("done")) || after[0] || nowVisible.find((el) => !el.classList.contains("done"))?.dataset.key;
  if (pick) openSegment(allSegments().find((g) => segKey(g) === pick)); else say(() => opsText("p5.ops.0ca08428c490f2", "No more segments to look at in the visible list — try changing the filters on the left"));
}
function next() {                                        // to the row after the current one in the visible list (moves on even in an all-'done' list such as re-review); otherwise the first unreviewed row
  const rows = [...document.querySelectorAll(".segrow")]; const ids = rows.map((el) => el.dataset.id);
  const i = st.seg ? ids.indexOf(st.seg.id) : -1;
  const after = ids.slice(i + 1); const undone = rows.filter((el) => !el.classList.contains("done")).map((el) => el.dataset.id);
  const id = after.find((x) => undone.includes(x)) || after[0] || undone[0];
  if (id) openSegment(allSegments().find((g) => g.id === id)); else say(() => opsText("p5.ops.0ca08428c490f2", "No more segments to look at in the visible list — try changing the filters on the left"));
}

async function split() {
  const seg = st.seg; if (!seg) return;
  if (seg.tracks.length < 2) { say(() => opsText("p5.ops.085c6ff521532b", "There is only one track — to split by time, lower 'End (s)' under 'Advanced' and save. The remaining segment follows automatically")); return; }
  const keep = seg.tracks.slice(0, 1), rest = seg.tracks.slice(1);
  const seg2 = await (await fetch(`/api/review/segment/${st.cur.ds}/${st.cur.ver}/${st.cur.sid}?tracks=${rest.join(",")}`)).json();
  const seg1 = await (await fetch(`/api/review/segment/${st.cur.ds}/${st.cur.ver}/${st.cur.sid}?tracks=${keep.join(",")}`)).json();
  st.extraSegs = st.extraSegs.filter((g) => g.id !== seg.id); st.data.proposals = st.data.proposals.filter((g) => g.id !== seg.id);
  st.extraSegs.push(seg1, seg2); renderSegments(); openSegment(seg1);
  say(() => `${opsText("p5.ops.460cf27754c6f4", "Split: ")}${seg1.id} (#${keep.join(",")}${opsText("p5.ops.bd78aa5abb1436", ") and ")}${seg2.id} (#${rest.join(",")}${opsText("p5.ops.4a8cdb7eb4e378", ") — save each one")}`);
}

async function del_() {
  const seg = st.seg; if (!seg || !labelOf(seg)) return;
  const r = await (await fetch("/api/review/label", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ds: st.cur.ds, ver: st.cur.ver, sid: st.cur.sid, delete: true, segment: { annotation_segment_id: seg.id } }) })).json();
  await openSession(st.cur, null); say(() => `${opsText("p5.ops.4beb751f36c93f", "Label removed (also deleted ")}${r.pairs_removed}${opsText("p5.ops.cccef0fa5db033", " relation answers)")}`);
}

$("#lab").addEventListener("submit", (e) => { e.preventDefault(); save(true); });
$("#b-next").addEventListener("click", next); $("#b-split").addEventListener("click", split); $("#b-del").addEventListener("click", del_);
["f-unlabeled", "f-pairs", "f-riding", "f-review", "f-frames"].forEach((id) => $("#" + id).addEventListener("change", renderSegments));
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" && e.target.type !== "radio" && e.target.type !== "checkbox") return;
  const m = { "1": "rider", "2": "not_riding", "3": "unknown", "0": "invalid_detection" }[e.key];
  if (m) { const r = document.querySelector(`input[name=label][value=${m}]`); if (r) r.checked = true; }
  else if (e.key === "n" || e.key === "N") next(); else if (e.key === "s" || e.key === "S") { e.preventDefault(); save(true); }
});
async function openFromHash() {
  const h = location.hash.replace(/^#/, ""); if (!h) return;
  const [sid, segid] = h.split("/");
  const s = st.sessions.find((x) => x.sid === sid); if (!s) return;
  await openSession(s);
  if (segid) { $("#f-unlabeled").checked = false; $("#f-frames").value = 1; renderSegments(); const g = allSegments().find((x) => x.id === segid); if (g) openSegment(g); }
}
document.addEventListener("app-locale-changed", () => {   // the language changed: draw the texts again in it; answers already given stay as they are
  const said = st.say, picked = [...document.querySelectorAll("#pairs input:checked")].map((r) => r.name + "=" + r.value), extra = $("#p-extra") ? $("#p-extra").value : null;
  if (st.listing) renderSessions();
  if (st.smeta) st.smeta();
  if (st.loadingText) $("#cmeta").textContent = st.loadingText();
  renderSegments();
  if (st.seg) {
    paintSegment(st.seg); renderPairs(st.seg);
    document.querySelectorAll("#pairs input[type=radio]").forEach((r) => { if (picked.includes(r.name + "=" + r.value)) r.checked = true; });
    if (extra != null && $("#p-extra")) $("#p-extra").value = extra;
  } else {   // a segment panel left on screen after its segment closed (another session, a removed label) cannot be saved any more — emptied, not left in the old language
    for (const id of ["#strip", "#crops", "#pairs", "#advinfo"]) { const el = $(id); if (el) el.innerHTML = ""; }
    const q = $("#pairs-q"); if (q) q.hidden = true;   // the form stays: its status line tells the result of the last action
  }
  const box = $("#imgnote"); if (box && st.imgNote) box.textContent = st.imgNote();
  if (st.zoom && !$("#zoom").hidden) { st.zoom.render($("#zoom canvas")); $("#zoom .cap").textContent = st.zoom.caption(); }
  if (said) say(said);
});
$("#zoom").addEventListener("click", () => ($("#zoom").hidden = true));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#zoom").hidden = true; });
loadSessions().then(openFromHash);
