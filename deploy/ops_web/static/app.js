const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Search and commands: build-free JavaScript with SSE updates.
const $ = (s) => document.querySelector(s);
const state = { search: null, events: [] };

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

function renderQuery() {
  const s = state.search, box = $("#query");
  const active = s && (s.status === "running" || s.status === "deploying");
  $("#fb").disabled = !active; $("#btn-refine").disabled = !active;
  syncEdgeForm(s);
  if (!s) { box.className = "card muted"; box.textContent = opsText("p5.ops.210512c78f97ed", "No query yet."); return; }
  const targets = Object.entries(s.targets || {}).map(([k, v]) => `<span>${esc(k)} = <b>${esc(v)}</b></span>`).join(" ");
  const rule = s.rule ? `${s.rule.min_groups}/${Object.keys(s.targets || {}).length}${opsText("p5.ops.9380649befe74f", " groups matched · probability ≥ ")}${s.rule.min_prob}` : "";
  box.className = "card";
  box.innerHTML = `
    <div><b>${esc(s.description || s.request)}</b><span class="badge ${esc(s.status)}">${esc(s.status)}${opsText("p5.ops.d7fa829527cb71", "</span></div>\n    <div class=\"kv\">\n      <b>Original request</b><span>")}${esc(s.request)}</span>
      ${s.query_id ? `<b>query_id</b><span>${esc(s.query_id)}</span>` : ""}
      ${targets ? `${opsText("p5.ops.3ba1ecd86ac344", "<b>Classified attributes</b><span class=\"attrs\">")}${targets}</span>` : ""}
      ${rule ? `${opsText("p5.ops.01e7ae7a8eb163", "<b>Rule</b><span>")}${esc(rule)}</span>` : ""}
      ${s.deployed_at ? `${opsText("p5.ops.96efb834a8bd88", "<b>Deployed at</b><span>")}${esc(s.deployed_at)}</span>` : ""}
      ${s.relation ? `${opsText("p5.ops.6f72e13e3578c5", "<b>Relation</b><span>")}${esc(s.relation.type)} — ${esc(s.relation.description || "")}</span>` : ""}
      ${s.edge ? `${opsText("p5.ops.8b067124ea4ae6", "<b>Edge prompt</b><span>Scene \"")}${esc(s.edge.scene)}"${s.edge.report_style ? ` · ${esc(s.edge.report_style)}` : opsText("p5.ops.9338edb46cb6a5", " · No report instructions (default)")}</span>` : ""}
    </div>
    ${(s.reference_only || []).length ? `${opsText("p5.ops.c26babb42ff57d", "<div class=\"note\">⚠ Cannot classify (reference only): ")}${esc(s.reference_only.join(", "))}${s.note ? " — " + esc(s.note) : ""}</div>` : ""}
    <div class="status-msg">${esc(s.message || "")}</div>`;
}

// Update edge instructions after query changes without overwriting active input.
let edgeFor = null;
function syncEdgeForm(s) {
  const can = !!(s && s.query_id && s.edge && s.status !== "deploying");
  $("#scene").disabled = $("#style").disabled = $("#btn-edge").disabled = !can;
  if (!s || !s.edge) { edgeFor = null; return; }
  const key = `${s.query_id}|${s.edge.scene}|${s.edge.report_style}`;
  if (key !== edgeFor && document.activeElement !== $("#scene") && document.activeElement !== $("#style")) {
    $("#scene").value = s.edge.scene || ""; $("#style").value = s.edge.report_style || ""; edgeFor = key;
  }
}
$("#edge").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const r = await fetch("/api/search/edge", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scene: $("#scene").value.trim(), report_style: $("#style").value.trim() }) });
  if (!r.ok) alert((await r.json()).error);
});

function evCard(e) {
  const attrs = Object.entries(e.attributes || {}).filter(([, v]) => v && typeof v === "object").map(([k, v]) =>
    `<span class="${v.hit ? "hit" : "miss"}">${esc(k)}=${esc(v.label)} ${Number(v.prob ?? 0).toFixed(2)}</span>`).join("");
  const rep = e.report_status === "done"
    ? `<div class="report">${esc(e.report)}</div>`
    : e.report_status === "stale" ? `${opsText("p5.ops.c8d4a73c601ec1", "<div class=\"report pending\">Old query (")}${esc(e.query_id)}${opsText("p5.ops.86c08bd2f2f9ea", ") event: report skipped</div>")}`
    : `${opsText("p5.ops.01407d15b3e49b", "<div class=\"report pending\">Generating the upper-level LLM report…</div>")}`;
  return `<div class="ev ${e.report_status === "stale" ? "stale" : ""}" id="ev-${esc(e.id)}">
    <div>${e.thumb_url ? `<img src="${esc(e.thumb_url)}${opsText("p5.ops.acae4ff2f8ae08", "\" alt=\"Evidence\">")}` : `${opsText("p5.ops.80b52bd1906f70", "<div class=\"muted\">No thumbnail</div>")}`}</div>
    <div>
      <div class="hdr"><span class="t">${esc(e.timestamp)}</span><span>${esc(e.device)}/${esc(e.camera)}</span>
        <span>${esc(e.position)}</span><span class="s">score ${Number(e.score ?? 0).toFixed(2)}</span>
        <span class="muted">${esc(e.matched_groups)}${opsText("p5.ops.3fed6206683c6b", "  groups Matches</span>")}${e.relation ? `${opsText("p5.ops.f2dbfb9ec649a2", "<span class=\"badge running\">Relation ")}${esc(e.relation.type)}${e.relation.description ? " · " + esc(e.relation.description) : ""}</span>` : ""}</div>
      <div class="attrs">${attrs}</div>${rep}
    </div></div>`;
}

function renderFeed() {
  const f = $("#feed");
  $("#count").textContent = state.events.length ? `${state.events.length}${opsText("p5.ops.f5fd44f22ad30a", " items")}` : "";
  f.innerHTML = state.events.length ? state.events.map(evCard).join("") : `${opsText("p5.ops.16df3023d1f5a3", "<div class=\"muted\">Matching events will appear here.</div>")}`;
}

async function load() {
  const r = await fetch("/api/state"); const d = await r.json();
  state.search = d.search; state.events = d.events;
  $("#meta").textContent = `LLM ${d.backend}${opsText("p5.ops.88521a65864129", " · Edge ")}${d.edge}${opsText("p5.ops.bec11b3120defc", " · Source ")}${d.source}`;
  if (d.source) $("#source").value = d.source;
  if (d.max_persons) $("#maxp").value = d.max_persons;
  renderQuery(); renderFeed();
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.kind === "state") { state.search = d.search; renderQuery(); }
    else if (d.kind === "event") { state.events.unshift(d.event); renderFeed(); }
    else if (d.kind === "report") {
      const e = state.events.find((x) => x.id === d.id);
      if (e) { e.report = d.report; e.report_status = "done"; renderFeed(); }
    }
  };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}

$("#form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const request = $("#req").value.trim(); if (!request) return;
  await fetch("/api/search", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ request, source: $("#source").value.trim(), max_persons: Number($("#maxp").value) || undefined,
      conf_a: $("#conf").value || null, min_person_h: $("#minh").value || null, max_fps: $("#maxfps").value || null, idle_fps: $("#idlefps").value || null }) });
});
$("#refine").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const feedback = $("#fb").value.trim(); if (!feedback) return;
  $("#fb").value = "";
  await fetch("/api/search/refine", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ feedback }) });
});
$("#btn-stop").addEventListener("click", () => fetch("/api/search/stop", { method: "POST" }));

load(); connect();

document.addEventListener("app-locale-changed", () => { renderQuery(); renderFeed(); });
