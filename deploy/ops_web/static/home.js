const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Home dashboard: aggregate /api/home and refresh via SSE.
// Reuse image nodes and refresh only changed sections to avoid thumbnail flicker.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const st = { d: null, keys: {}, live: {}, ev: new Map() };
const chip = (label, value, cls = "") => `<span class="${cls}"><em>${esc(label)}</em>${esc(value)}</span>`;
const attrs = (a) => Object.entries(a || {}).filter(([, v]) => v && typeof v === "object").map(([k, v]) => `<span class="${v.hit ? "hit" : "miss"}">${esc(k)}=${esc(v.label)} ${Number(v.prob ?? 0).toFixed(2)}</span>`).join("");
const fix1 = (x) => (x != null ? Number(x).toFixed(1) : "-");
function setHTML(sel, html, cls) {                       // Leave matching DOM content intact.
  const el = $(sel), key = cls + " " + html;
  if (st.keys[sel] === key) return;
  st.keys[sel] = key; el.innerHTML = html; if (cls != null) el.className = cls;
}
function setText(sel, text) { const el = $(sel); if (el.textContent !== text) el.textContent = text; }

// Decode the next thumbnail offscreen before replacing its URL.
async function refreshThumb(id, im) {
  if (im._busy) return; im._busy = true;
  try {
    const r = await fetch(`/api/monitor/frame.jpg?cam=${encodeURIComponent(id)}&t=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) return;
    const url = URL.createObjectURL(await r.blob());
    const tmp = new Image(); tmp.src = url;
    try { await tmp.decode(); } catch (_) { URL.revokeObjectURL(url); return; }
    const old = im.src; im.src = url; if (old.startsWith("blob:")) URL.revokeObjectURL(old);
  } catch (_) { /* Keep the last frame when the runner stops. */ } finally { im._busy = false; }
}

function render() {
  const d = st.d; if (!d) return;
  setText("#meta", `LLM ${d.backend}${opsText("p5.ops.88521a65864129", " · Edge ")}${d.edge} · ${d.now}`);
  // Search
  const s = d.search;
  setText("#smeta", s ? `${s.status}` : "");
  if (!s) setHTML("#search", opsText("p5.ops.25723445271708", "No query: start below or open ① Search/commands for more options"), "card muted");
  else {
    const targets = Object.entries(s.targets || {}).map(([k, v]) => `<span>${esc(k)}=<b>${esc(v)}</b></span>`).join(" ");
    setHTML("#search", `<div><b>${esc(s.description || s.request)}</b><span class="badge ${esc(s.status)}">${esc(s.status)}${opsText("p5.ops.388d4dbd03adbb", "</span></div>\n      <div class=\"kv\"><b>Query</b><span>")}${esc(s.query_id)}${opsText("p5.ops.c786ea4ddd840e", "</span><b>Attributes</b><span class=\"attrs\">")}${targets}</span>
      ${s.relation ? `${opsText("p5.ops.6f72e13e3578c5", "<b>Relation</b><span>")}${esc(s.relation.type)}</span>` : ""}${opsText("p5.ops.874485495dd757", "<b>Source</b><span>")}${esc((s.channels || []).map((c) => `${c.id}=${c.source}`).join(", ") || d.options.source)}${opsText("p5.ops.613b78c59bd38c", "</span>\n      <b>Deployment</b><span>")}${esc(s.deployed_at || "-")}</span></div><div class="status-msg">${esc(s.message || "")}</div>`, "card");
  }
  $("#qstop").disabled = !(s && ["running", "deploying"].includes(s.status));
  // Device
  const v = d.device || {};
  if (v.device) {
    const age = d.device_age;
    setText("#dmeta", `${v.device} · ${age > 10 ? `${Math.round(age)}${opsText("p5.ops.7ef83c38a5bf4d", " seconds ago (disconnected?)")}` : opsText("p5.ops.c2712f0f59c8ca", "Live")}`);
    setHTML("#device", [chip("RAM", `${((v.ram_used_mb || 0) / 1024).toFixed(1)}/${((v.ram_total_mb || 0) / 1024).toFixed(1)} GB`),
      chip("GPU", `${v.gpu_pct ?? "-"} %`, v.gpu_pct >= 95 ? "warn" : ""), chip("CPU", `${v.cpu_pct ?? "-"} %`), chip(opsText("p5.ops.6403c770c8dd1b", "Power"), `${fix1(v.power_w)} W`),
      chip(opsText("p5.ops.f14ca00bc47359", "GPU temperature"), `${fix1(v.temp_gpu)} °C`, v.temp_gpu >= 80 ? "warn" : ""),
      `<span class="${v.sllm ? "ok" : ""}"><i class="dot ${v.sllm ? "on" : "off"}"></i>sLLM ${v.sllm ? opsText("p5.ops.02fbb0d673c467", "Running") : opsText("p5.ops.7a39039ca2ca3a", "Stopped")}</span>`,
      `<span class="${v.runner ? "ok" : ""}"><i class="dot ${v.runner ? "on" : "off"}${opsText("p5.ops.f1549c75a4219c", "\"></i>Runner ")}${esc(v.runner || opsText("p5.ops.72ea3d64ace5bc", "None"))}</span>`,
      d.fps_last != null ? chip(opsText("p5.ops.99466663066bb8", "Pipeline"), `${d.fps_last} fps`) : ""].join(""), "chips");
  }
  const ch = d.chain || [];
  setHTML("#chain", `${opsText("p5.ops.b592a611802dd7", "<div class=\"muted\" style=\"font-size:12px;margin-bottom:4px\">Execution chain ")}${ch.length}${opsText("p5.ops.b3bd75eab037c8", " layers · <a href=\"/device\">④ Device control</a></div>")}` +
    ch.map((L, i) => `<span class="lay ${L.enabled === false ? "off" : ""}" title="${esc(L.model)}">#${i + 1} ${esc(L.name)}${L.base ? " ★" : ""}${L.enabled === false ? " (OFF)" : ""}${L.target_types ? ` [${esc(L.target_types.join("/"))}]` : ""}${L.compat && L.compat.ok === false ? " ✗" : ""}</span>${i < ch.length - 1 ? " → " : ""}`).join(""), "");
  // Today
  const t = d.today || {};
  setText("#tmeta", t.date || "");
  setHTML("#stats", [[opsText("p5.ops.ad49d69d84ee2b", "Matches"), t.matches ?? 0], [opsText("p5.ops.116099f2768a47", "Reports completed"), t.reports_done ?? 0], [opsText("p5.ops.6e2b53040cd15b", "Camera"), Object.keys(t.by_camera || {}).length], [opsText("p5.ops.3c18f4df59ae07", "Query"), Object.keys(t.by_query || {}).length]]
    .map(([k, n]) => `<div class="kpi"><div class="n">${esc(n)}</div><div class="k">${esc(k)}</div></div>`).join(""));
  setHTML("#byq", Object.entries(t.by_query || {}).map(([q, n]) => `<span class="badge">${esc(q)} ${n}</span>`).join(" ") || opsText("p5.ops.818b8f7b35372d", "<span class='muted'>No matches today</span>"));
  // Create each camera tile once and update its metrics.
  const cams = Object.keys(d.cams || {}).sort();
  setHTML("#lmeta", cams.length ? `${cams.length}${opsText("p5.ops.1de60462233e16", " channels · <a href=\"/monitor\">② Live monitor</a>")}` : "");
  const live = $("#live"), liveCls = "tiles " + (cams.length === 2 ? "two" : cams.length > 2 ? "many" : "");
  if (live.className !== liveCls) live.className = liveCls;
  if (!cams.length) {
    if (st.keys.liveCams !== "") { st.keys.liveCams = ""; st.live = {}; live.innerHTML = `${opsText("p5.ops.17ebfb7c51bd77", "<div class=\"vwrap\"><div class=\"nosig\" style=\"position:static\">No signal: start a search to see the live view here</div></div>")}`; }
  } else {
    if (st.keys.liveCams !== cams.join()) {
      st.keys.liveCams = cams.join(); live.innerHTML = ""; st.live = {};
      for (const id of cams) {
        const el = document.createElement("div"); el.className = "tile";
        el.innerHTML = `<div class="cam"><b>${esc(id)}</b><span class="meta"></span></div><a href="/monitor"><img class="livethumb" alt="${esc(id)}"></a>`;
        live.appendChild(el); st.live[id] = el; refreshThumb(id, el.querySelector("img"));
      }
    }
    for (const id of cams) {
      const p = d.cams[id].pipeline || {}; const m = st.live[id].querySelector(".meta");
      const txt = `${p.query_id || ""} · ${p.fps ?? "-"}${opsText("p5.ops.442719919be46e", " fps · Detections ")}${p.detected ?? "-"}`; if (m.textContent !== txt) m.textContent = txt;
    }
  }
  // Jobs and analysis
  const j = d.job;
  setHTML("#jmeta", `${opsText("p5.ops.3f274a35262928", "<a href=\"/offline\">⑤ Recorded analysis</a>")}`);
  if (j && (j.running || j.started)) setHTML("#job", `<div><b>${esc(j.title)}</b><span class="badge ${j.running ? "deploying" : (j.error ? "error" : "running")}">${j.running ? "running" : (j.error ? "failed" : "done")}</span></div><div class="muted" style="font-size:12px">${esc(j.running ? j.started : j.finished)}</div>`, "card");
  else setHTML("#job", opsText("p5.ops.010093605611c9", "No active job"), "card muted");
  const sy = d.edge_sync || {}, op = d.options || {};
  const syncTxt = sy.last ? `${new Date(sy.last * 1000).toLocaleTimeString("ko-KR", { hour12: false })} (${sy.lines ?? 0}${opsText("p5.ops.3d3a797f8023ca", " lines)")}` : (sy.error ? `${opsText("p5.ops.2685f02cb61b9f", "Error: ")}${sy.error}` : opsText("p5.ops.ea254b18045fc7", "Not yet"));
  setHTML("#offline", `${opsText("p5.ops.ea5fb2cd6ec3ff", "<div class=\"homeinfo\">Edge log synchronization <b>")}${esc(syncTxt)}${opsText("p5.ops.fbb7cc8dfce0e8", "</b><br>Source <b>")}${esc(op.source ?? "-")}${opsText("p5.ops.7bcb45b90c4f41", "</b> · Maximum people <b>")}${esc(op.max_persons ?? "-")}${opsText("p5.ops.4846196f35aead", "</b> · FPS limit <b>")}${esc(op.max_fps ?? opsText("p5.ops.d09b8055f6ba60", "Unlimited"))}${opsText("p5.ops.1f6d6bdd17b425", "</b> · Idle FPS <b>")}${esc(op.idle_fps ?? "-")}${opsText("p5.ops.f51325e45d1166", "</b> · Minimum height <b>")}${esc(op.min_person_h ?? opsText("p5.ops.3603b458116094", "Default"))}${opsText("p5.ops.91efeffbed8ff7", "px</b><br>Manifest synchronization <b>")}${d.manifest_synced ? opsText("p5.ops.ad49d69d84ee2b", "Matches") : opsText("p5.ops.dc0c487c9693a3", "Not confirmed")}</b></div>` +
    (d.offline || []).map((r) => `<div class="lg"><div class="hdr"><span class="t">${esc(r.finished_at)}</span><span class="tag">${esc(r.source)}${opsText("p5.ops.783dddb1125ce9", "</span><span class=\"s\">Matches ")}${(r.matches || []).length}${opsText("p5.ops.531983ac6fff2a", " items</span></div><div class=\"muted\" style=\"font-size:12px\">")}${esc(r.description || r.request)}</div></div>`).join(""));
  // Reuse event cards and thumbnails; update their order.
  const ev = d.recent_events || [], box = $("#events");
  setHTML("#emeta", `${opsText("p5.ops.ac97b446c11662", "<a href=\"/search\">① Search/commands</a> · <a href=\"/logs\">③ Logs</a>")}`);
  if (!ev.length) {
    if (st.ev.size || !box.children.length) { st.ev.clear(); box.innerHTML = `${opsText("p5.ops.88dda2f95e197f", "<div class=\"muted\">No matching events yet.</div>")}`; }
    return;
  }
  if (!st.ev.size) box.innerHTML = "";
  const keep = new Set();
  ev.forEach((e, i) => {
    keep.add(e.id);
    let c = st.ev.get(e.id);
    if (!c) {
      c = document.createElement("div");
      c.innerHTML = `${e.thumb_url ? `<img src="${esc(e.thumb_url)}">` : ""}<div class="hdr"><span class="t">${esc(String(e.timestamp || "").slice(5))}</span><span class="tag">${esc(e.camera)}</span><span class="s">${Number(e.score ?? 0).toFixed(2)}</span>${e.relation ? `<span class="badge running">${esc(e.relation.type)}</span>` : ""}</div>
        <div class="muted" style="font-size:12px">${esc(e.query_id)}</div><div class="attrs">${attrs(e.attributes)}</div>`;
      st.ev.set(e.id, c);
    }
    const cls = `evc ${e.report_status === "stale" ? "stale" : ""}`; if (c.className !== cls) c.className = cls;
    if (box.children[i] !== c) box.insertBefore(c, box.children[i] || null);
  });
  for (const [id, c] of st.ev) if (!keep.has(id)) { c.remove(); st.ev.delete(id); }
}

async function load() { st.d = await (await fetch("/api/home")).json(); render(); }
let dirty = false;
function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => { const d = JSON.parse(m.data); if (["state", "event", "device", "job", "offline", "report"].includes(d.kind)) dirty = true; };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}
setInterval(() => { if (dirty) { dirty = false; load(); } }, 2000);       // SSE changes refresh only dirty sections within two seconds.
setInterval(() => { for (const [id, el] of Object.entries(st.live)) refreshThumb(id, el.querySelector("img")); }, 2000);
$("#quick").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const request = $("#qreq").value.trim(); if (!request) return;
  const r = await fetch("/api/search", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ request }) });
  if (!r.ok) alert((await r.json()).error); else { $("#qreq").value = ""; dirty = true; }
});
$("#qstop").addEventListener("click", async () => { await fetch("/api/search/stop", { method: "POST" }); dirty = true; });
load(); connect();

document.addEventListener("app-locale-changed", () => { render(); });
