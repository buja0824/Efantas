const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Recorded video analysis: SSE job progress and result timeline.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const st = { results: [], job: null, lines: [] };

function attrs(a) { return Object.entries(a || {}).filter(([, v]) => v && typeof v === "object").map(([k, v]) => `<span class="${v.hit ? "hit" : "miss"}">${esc(k)}=${esc(v.label)} ${Number(v.prob ?? 0).toFixed(2)}</span>`).join(""); }

function resultCard(r) {
  const ch = (r.summary_channels || []);
  const ms = r.matches || [];
  return `<div class="ev" style="grid-template-columns:1fr">
    <div>
      <div class="hdr"><span class="t">${esc(r.finished_at)}</span><span class="tag">${esc(r.source)}</span><span>${esc(r.query_id)}${opsText("p5.ops.575b5985eb27b6", "</span>\n        <span class=\"s\">Matches ")}${ms.length}${opsText("p5.ops.e7e1eba6f5b47e", " items</span>")}${r.elapsed_s ? `<span class="muted">${esc(r.elapsed_s)}s · ${esc(r.speed_x)}${opsText("p5.ops.fed34259cef579", "× speed</span>")}` : ""}</div>
      <div><b>${esc(r.description || r.request)}</b> <span class="muted">— ${esc(r.request)}</span></div>
      <div class="report">${esc(r.report)}</div>
      <div class="tiles" style="margin-top:8px">${ms.map((m) => `<div class="tile" style="width:220px">
        ${m.thumb_url ? `<img src="${esc(m.thumb_url)}" style="width:100%;border-radius:6px;background:#000">` : ""}${opsText("p5.ops.47b4b4c89f1496", "\n        <div class=\"chips\" style=\"margin-top:4px\"><span><em>Time</em>")}${esc(m.video_time)}</span><span><em>score</em>${Number(m.score ?? 0).toFixed(2)}</span>${m.relation ? `${opsText("p5.ops.e523d55ea265de", "<span><em>Relation</em>")}${esc(m.relation.type)}</span>` : ""}</div>
        <div class="attrs">${attrs(m.attributes)}</div></div>`).join("")}</div>
    </div></div>`;
}

function renderResults() {
  $("#rmeta").textContent = st.results.length ? `${st.results.length}${opsText("p5.ops.f5fd44f22ad30a", " items")}` : "";
  $("#results").innerHTML = st.results.length ? st.results.map(resultCard).join("") : `${opsText("p5.ops.2087e6a734bd7b", "<div class=\"muted\">Analysis results appear here, newest first.</div>")}`;
}

function renderJob() {
  const j = st.job, box = $("#job");
  $("#btn-run").disabled = !!(j && j.running);
  if (!j || (!j.running && !j.started) || j.kind !== "offline") { box.className = "card muted"; box.textContent = opsText("p5.ops.fac7752586d2dc", "No active analysis"); $("#joblog").hidden = true; return; }
  $("#jmeta").textContent = j.running ? `${opsText("p5.ops.3d0e6a27c5ac16", "Running · ")}${j.started}` : `${opsText("p5.ops.42348438638ce1", "Finished · ")}${j.finished}`;
  box.className = "card";
  box.innerHTML = `<div><b>${esc(j.title)}</b><span class="badge ${j.running ? "deploying" : (j.error ? "error" : "running")}">${j.running ? "running" : (j.error ? "failed" : "done")}</span></div>
    ${j.error ? `<div class="note">${esc(j.error)}</div>` : ""}
    ${j.result ? `${opsText("p5.ops.0b0c22d675e33f", "<div class=\"kv\"><b>Matches</b><span>")}${esc(j.result.n_matches)}${opsText("p5.ops.4a5c5c55eced7f", " items</span><b>Elapsed</b><span>")}${esc(j.result.elapsed_s)}s (${esc(j.result.speed_x)}${opsText("p5.ops.2dd3e391bab2a3", "× speed)</span></div>")}` : ""}`;
  $("#joblog").hidden = false;
  $("#joblog").innerHTML = st.lines.map((l) => `<div><span class="t">${esc(l.t)}</span>${esc(l.msg)}</div>`).join("");
  $("#joblog").scrollTop = $("#joblog").scrollHeight;
}

async function load() {
  const d = await (await fetch("/api/offline")).json();
  st.results = d.results || []; st.job = d.job; st.lines = d.lines || [];
  $("#meta").textContent = `${opsText("p5.ops.d547f97bea7676", "Edge ")}${d.edge}`;
  renderResults(); renderJob();
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.kind === "job") {
      if (d.job.started !== st.job?.started) st.lines = [];
      st.job = d.job; if (d.line) st.lines.push(d.line); renderJob();
    } else if (d.kind === "offline") { st.results.unshift(d.result); renderResults(); }
  };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}

$("#form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = { request: $("#req").value.trim(), source: $("#source").value.trim(), max_persons: Number($("#maxp").value) || undefined,
                 conf_a: $("#conf").value || null, min_person_h: $("#minh").value || null };
  if (!body.request || !body.source) return;
  const r = await fetch("/api/offline", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) alert((await r.json()).error);
});

load(); connect();

document.addEventListener("app-locale-changed", () => { renderResults(); renderJob(); });
