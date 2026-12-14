const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Live monitor: MJPEG images, SSE and canvas sparklines.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const st = { pipeline: null, device: null, history: [], fpsHist: [], search: null, lastFrameAt: 0, cams: {} };
// Camera ID maps to pipeline and last-frame time; one tile per runner.
const MAXH = 300;

function chip(label, value, cls = "") { return `<span class="${cls}"><em>${esc(label)}</em>${esc(value)}</span>`; }

function chipsFor(p) {
  return [
    chip("FPS", p.fps, p.fps < 5 ? "warn" : "ok"),
    chip("Model A", `${p.ms_a} ms`),
    chip("CLIP", `${p.ms_clip} ms`),
    chip(opsText("p5.ops.2f9959cc854cc9", "Detections / labels"), `${p.detected ?? "-"} / ${p.persons}${p.fresh != null ? `${opsText("p5.ops.cb1bfef1db5b35", " (new ")}${p.fresh}${opsText("p5.ops.707ffa554fcee8", ", tracks ")}${p.tracks ?? "-"})` : `${opsText("p5.ops.296ae5e040a88f", " (limit ")}${p.max_persons ?? "-"})`}`),
    chip(opsText("p5.ops.fafa44aadc7bf7", "Matches in this frame"), p.matched, p.matched ? "hit" : ""),
    chip(opsText("p5.ops.43548081ad3f0c", "Total reports"), p.matches_total),
    chip(opsText("p5.ops.cef4d8ab741c76", "Received"), `${p.rx_fps ?? "-"} FPS · ${p.frame_kb ?? "-"} KB`, (p.rx_fps ?? 0) >= 5 ? "ok" : "warn"),
    ...(p.ms_verify != null ? [chip(opsText("p5.ops.3cb212c02707a0", "Verification (L3)"), `${p.ms_verify}${opsText("p5.ops.8f26c4d5277e86", " ms · rejected ")}${p.verify_rejected ?? 0}/${p.verify_runs ?? 0}`)] : []),
  ].join("");
}

function renderTiles() {
  const ids = Object.keys(st.cams).sort(), box = $("#tiles");
  box.className = "tiles " + (ids.length === 2 ? "two" : ids.length > 2 ? "many" : "");
  if (!ids.length) {
    box.innerHTML = `${opsText("p5.ops.69e1598c4b1456", "<div class=\"vwrap\"><img src=\"/api/monitor/stream.mjpg\" alt=\"Edge view\"><div class=\"nosig\">No signal: bounding boxes appear here when the search runner is active (start from ① Search/commands)</div></div>")}`;
    $("#vmeta").textContent = ""; return;
  }
  box.querySelectorAll(":scope > .vwrap").forEach((el) => el.remove());   // Remove the initial placeholder to avoid duplicate camera tiles.
  for (const id of ids) {
    if (!$(`#tile-${CSS.escape(id)}`)) {
      box.insertAdjacentHTML("beforeend", `<div class="tile" id="tile-${esc(id)}">
        <div class="cam"><b>${esc(id)}</b><span class="meta"></span></div>
        <div class="vwrap"><img src="/api/monitor/stream.mjpg?cam=${encodeURIComponent(id)}" alt="${esc(id)}${opsText("p5.ops.6463233acd927c", "\"><div class=\"nosig\">No signal</div></div>\n        <div class=\"chips\"></div></div>")}`);
    }
    const c = st.cams[id], t = $(`#tile-${CSS.escape(id)}`), stale = Date.now() - c.lastFrameAt > 5000, p = c.pipeline;
    t.querySelector(".nosig").style.display = stale ? "flex" : "none";
    t.querySelector(".meta").textContent = p ? `${p.query_id ?? "-"} · ${[].concat(p.sent_size || p.frame_size || []).join("×")} q${p.quality ?? "-"}${Array.isArray(p.chain) ? " · " + p.chain.join("→") : ""}` : "";
    t.querySelector(".chips").innerHTML = p && !stale ? chipsFor(p) : `${opsText("p5.ops.addc9ce405c764", "<span class=\"muted\">No runner metrics</span>")}`;
  }
  for (const el of box.querySelectorAll(".tile")) if (!ids.includes(el.id.slice(5))) el.remove();
  const first = st.cams[ids[0]].pipeline;
  $("#vmeta").textContent = `${ids.length}${opsText("p5.ops.7e54b951cf95fd", " channels · ")}${first?.device ?? ""}`;
}
function renderPipeline() { renderTiles(); }

function bar(label, text, pct, warn) {
  const w = Math.max(0, Math.min(100, pct || 0));
  return `<div class="gauge ${warn ? "warn" : ""}"><div class="gl"><span>${esc(label)}</span><b>${esc(text)}</b></div>
    <div class="bar"><i style="width:${w}%"></i></div></div>`;
}

function renderDevice() {
  const d = st.device, box = $("#gauges");
  if (!d) return;
  const age = (Date.now() / 1000) - d.received_at;
  $("#dmeta").textContent = `${d.device} · ${age > 10 ? `${Math.round(age)}${opsText("p5.ops.7ef83c38a5bf4d", " seconds ago (disconnected?)")}` : opsText("p5.ops.c2712f0f59c8ca", "Live")}`;
  const ramPct = Math.round((d.ram_used_mb / d.ram_total_mb) * 100);
  box.className = "";
  box.innerHTML = [
    bar("RAM", `${(d.ram_used_mb / 1024).toFixed(1)} / ${(d.ram_total_mb / 1024).toFixed(1)} GB`, ramPct, ramPct >= 90),
    bar("GPU", `${d.gpu_pct ?? "-"} %`, d.gpu_pct, d.gpu_pct >= 95),
    bar(opsText("p5.ops.c9cda3a5f256ff", "CPU (average)"), `${d.cpu_pct ?? "-"} %`, d.cpu_pct, d.cpu_pct >= 90),
    bar(opsText("p5.ops.6403c770c8dd1b", "Power"), `${d.power_w ?? "-"} W`, (d.power_w / 25) * 100, d.power_w >= 22),
    bar(opsText("p5.ops.f14ca00bc47359", "GPU temperature"), `${d.temp_gpu ?? "-"} °C`, d.temp_gpu, d.temp_gpu >= 80),
    bar(opsText("p5.ops.99ffc74a7074c9", "CPU temperature"), `${d.temp_cpu ?? "-"} °C`, d.temp_cpu, d.temp_cpu >= 80),
    `<div class="kv small">
      <b>sLLM</b><span><i class="dot ${d.sllm ? "on" : "off"}"></i>${d.sllm ? opsText("p5.ops.2a733fff3a6b12", "Running (port 8080)") : opsText("p5.ops.7a39039ca2ca3a", "Stopped")}${opsText("p5.ops.c4b0fda2ddfecb", "</span>\n      <b>Runner</b><span><i class=\"dot ")}${d.runner ? "on" : "off"}"></i>${esc(d.runner || opsText("p5.ops.72ea3d64ace5bc", "None"))}</span>
      <b>SWAP</b><span>${esc(d.swap_used_mb ?? "-")} / ${esc(d.swap_total_mb ?? "-")} MB</span>
    </div>`,
  ].join("");
}

function renderSearch() {
  const s = st.search, box = $("#search");
  if (!s) { box.className = "card muted"; box.textContent = opsText("p5.ops.3639596456adfe", "Query None"); return; }
  box.className = "card";
  box.innerHTML = `<div><b>${esc(s.description || s.request)}</b><span class="badge ${esc(s.status)}">${esc(s.status)}</span></div>
    <div class="status-msg">${esc(s.message || "")}</div>`;
}

function spark(id, values, max, color, unit = "") {
  // Render at least twice the pixel density, with smooth curves and a time axis.
  const c = $(id), scale = Math.max(2, window.devicePixelRatio || 1);
  const cw = Math.max(200, Math.round(c.clientWidth || c.getBoundingClientRect().width || 600)), ch = Math.round(c.clientHeight || 120);
  if (c.width !== Math.round(cw * scale) || c.height !== Math.round(ch * scale)) { c.width = Math.round(cw * scale); c.height = Math.round(ch * scale); }
  const ctx = c.getContext("2d"); ctx.setTransform(scale, 0, 0, scale, 0, 0); ctx.imageSmoothingEnabled = true;
  const W = cw, H = ch, TOP = 18, BOT = 16;
  ctx.clearRect(0, 0, W, H);
  const v = values.filter((x) => x != null);
  const m = max || Math.max(1, ...v) * 1.1, n = values.length;
  const yOf = (y) => TOP + (1 - Math.min(y, m) / m) * (H - TOP - BOT);
  const xOf = (i) => W - ((n - 1 - i) / (MAXH - 1)) * W;
  // Horizontal value guides and the vertical time axis.
  ctx.lineWidth = 1; ctx.strokeStyle = "#2a3441"; ctx.setLineDash([3, 4]);
  for (const f of [0.5, 1]) { const y = Math.round(yOf(f * m)) + 0.5; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
  ctx.setLineDash([]); const y0 = Math.round(yOf(0)) + 0.5; ctx.beginPath(); ctx.moveTo(0, y0); ctx.lineTo(W, y0); ctx.stroke();
  ctx.fillStyle = "#6b7a8c"; ctx.font = "10px system-ui"; ctx.textAlign = "right";
  ctx.fillText(`${Number.isInteger(m) ? m : m.toFixed(1)}`, W - 4, yOf(m) - 3); ctx.fillText(`${(m / 2) % 1 ? (m / 2).toFixed(1) : m / 2}`, W - 4, yOf(m / 2) - 3);
  ctx.textAlign = "center";
  for (const [frac, lab] of [[0, opsText("p5.ops.1db1470e5451cc", "−10 min")], [0.5, opsText("p5.ops.3aac53736d1c04", "−5 min")], [1, opsText("p5.ops.df159f47a890ff", "Now")]]) { const x = frac * W; ctx.fillText(lab, Math.min(Math.max(x, 18), W - 14), H - 4); ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, y0); ctx.lineTo(Math.round(x) + 0.5, y0 + 3); ctx.stroke(); }
  ctx.textAlign = "left";
  if (v.length < 2) { ctx.fillStyle = "#8b98a8"; ctx.font = "11px system-ui"; ctx.fillText(opsText("p5.ops.be5ea1eb5514e1", "Waiting for data…"), 6, 14); return; }
  // Smooth three samples and join segments with cardinal splines.
  const sm = values.map((y, i) => { if (y == null) return null; const w = [values[i - 1], y, values[i + 1]].filter((z) => z != null); return w.reduce((a, b) => a + b, 0) / w.length; });
  const segs = []; let cur = [];
  sm.forEach((y, i) => { if (y == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push([xOf(i), yOf(y)]); });
  if (cur.length) segs.push(cur);
  const drawPath = (pts) => {
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      const cp1x = p1[0] + (p2[0] - p0[0]) / 6, cp1y = p1[1] + (p2[1] - p0[1]) / 6, cp2x = p2[0] - (p3[0] - p1[0]) / 6, cp2y = p2[1] - (p3[1] - p1[1]) / 6;
      ctx.bezierCurveTo(cp1x, cp1y, cp2x, cp2y, p2[0], p2[1]);
    }
  };
  for (const pts of segs) {
    if (pts.length < 2) continue;
    ctx.beginPath(); drawPath(pts); ctx.lineTo(pts[pts.length - 1][0], y0); ctx.lineTo(pts[0][0], y0); ctx.closePath();
    const grad = ctx.createLinearGradient(0, TOP, 0, y0); grad.addColorStop(0, color + "55"); grad.addColorStop(1, color + "05"); ctx.fillStyle = grad; ctx.fill();
    ctx.beginPath(); drawPath(pts); ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.lineJoin = "round"; ctx.lineCap = "round"; ctx.stroke();
  }
  const last = v[v.length - 1], lp = segs[segs.length - 1][segs[segs.length - 1].length - 1];
  ctx.beginPath(); ctx.arc(lp[0], lp[1], 3, 0, Math.PI * 2); ctx.fillStyle = color; ctx.fill();
  ctx.fillStyle = "#e6edf3"; ctx.font = "bold 12px system-ui"; ctx.fillText(`${last}${unit}`, 6, 13);
}

function renderCharts() {
  spark("#c-fps", st.fpsHist, 40, "#4fd1c5", " fps");
  spark("#c-gpu", st.history.map((h) => h.gpu_pct), 100, "#f6c343", " %");
  spark("#c-pow", st.history.map((h) => h.power_w), 25, "#f0616d", " W");
}

function push(arr, v) { arr.push(v); if (arr.length > MAXH) arr.shift(); }

async function load() {
  const d = await (await fetch("/api/monitor")).json();
  st.pipeline = d.pipeline; st.device = d.device; st.history = d.history || []; st.search = d.search;
  if (d.fps_history && d.fps_history.length) st.fpsHist = d.fps_history.map((h) => h.fps).slice(-MAXH);   // Start with the stored server history.
  else st.fpsHist = st.history.map(() => null);     // Without history, start an empty timeline and append SSE samples.
  if (d.frame_age != null) st.lastFrameAt = Date.now() - d.frame_age * 1000;
  st.cams = {};
  for (const [id, c] of Object.entries(d.cams || {})) st.cams[id] = { pipeline: c.pipeline, lastFrameAt: c.frame_age != null ? Date.now() - c.frame_age * 1000 : 0 };
  $("#meta").textContent = `${opsText("p5.ops.d547f97bea7676", "Edge ")}${d.edge}`;
  renderPipeline(); renderDevice(); renderSearch(); renderCharts();
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.kind === "monitor") {
      const id = d.pipeline.camera || "cam1";
      st.cams[id] = { pipeline: d.pipeline, lastFrameAt: Date.now() };
      st.pipeline = d.pipeline; st.lastFrameAt = Date.now(); push(st.fpsHist, d.pipeline.fps); renderTiles(); renderCharts();
    }
    else if (d.kind === "device") { st.device = d.device; push(st.history, d.device); renderDevice(); renderCharts(); }
    else if (d.kind === "state") { st.search = d.search; renderSearch(); }
  };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}

setInterval(() => {                                   // Refresh per-tile signal overlays and device connection status.
  renderTiles();
  if (st.device) renderDevice();
}, 1000);

load(); connect();
window.addEventListener("resize", () => renderCharts());

document.addEventListener("app-locale-changed", () => { renderPipeline(); renderDevice(); renderSearch(); renderCharts(); });
