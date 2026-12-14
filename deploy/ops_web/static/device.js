const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Device controls: chains, engines and jobs from the API and SSE.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const st = { device: null, data: null, job: null, lines: [] };

function chip(label, value, cls = "") { return `<span class="${cls}"><em>${esc(label)}</em>${esc(value)}</span>`; }

function renderDevice() {
  const d = st.device, box = $("#dev");
  if (!d) return;
  const age = (Date.now() / 1000) - d.received_at;
  $("#dmeta").textContent = `${d.device} · ${age > 10 ? `${Math.round(age)}${opsText("p5.ops.7ef83c38a5bf4d", " seconds ago (disconnected?)")}` : opsText("p5.ops.c2712f0f59c8ca", "Live")}${opsText("p5.ops.bed33fd7e980f2", " · Agent ")}${Math.round((d.agent_uptime_s || 0) / 60)}${opsText("p5.ops.ca4a187881dbf5", " min")}`;
  box.className = "chips";
  box.innerHTML = [
    chip("RAM", `${(d.ram_used_mb / 1024).toFixed(1)} / ${(d.ram_total_mb / 1024).toFixed(1)} GB`),
    chip("SWAP", `${d.swap_used_mb ?? "-"} / ${d.swap_total_mb ?? "-"} MB`),
    chip("GPU", `${d.gpu_pct ?? "-"} %`), chip("CPU", `${d.cpu_pct ?? "-"} %`),
    chip(opsText("p5.ops.6403c770c8dd1b", "Power"), `${d.power_w ?? "-"} W`), chip(opsText("p5.ops.f14ca00bc47359", "GPU temperature"), `${d.temp_gpu ?? "-"} °C`),
    `<span><i class="dot ${d.sllm ? "on" : "off"}"></i>sLLM ${d.sllm ? opsText("p5.ops.02fbb0d673c467", "Running") : opsText("p5.ops.7a39039ca2ca3a", "Stopped")}</span>`,
    `<span><i class="dot ${d.runner ? "on" : "off"}${opsText("p5.ops.f1549c75a4219c", "\"></i>Runner ")}${esc(d.runner || opsText("p5.ops.72ea3d64ace5bc", "None"))}</span>`,
  ].join("");
}

function tier(t) { return t ? `<span class="tier ${esc(t)}">${esc(t)}</span>` : `<span class="tier">?</span>`; }

function renderChain() {
  const D = st.data; if (!D) return;
  const c = D.chain, remote = D.remote || {}, eng = new Map((remote.engines || []).map((e) => [e.name, e]));
  $("#cmeta").textContent = `${c.chain_names.join(" → ")}${opsText("p5.ops.eeec192b472dd8", " · Manifest ")}${c.updated_at || "?"}${opsText("p5.ops.2ab21b013b1bcc", " · Device copy ")}${D.remote_error ? opsText("p5.ops.61b67c1d6c0398", "Could not load") : (D.manifest_synced ? opsText("p5.ops.ad49d69d84ee2b", "Matches") : (remote.manifest ? opsText("p5.ops.ab2460317efcbd", "Mismatch!") : opsText("p5.ops.72ea3d64ace5bc", "None")))}`;
  const rows = c.chain.map((L, i) => {
    const e = eng.get(L.engine);
    const v = L.verified || {};
    const vtxt = [v.cosine != null ? `cos ${v.cosine}` : "", v.det_agreement != null ? `${opsText("p5.ops.372ae7f4583968", "Detection agreement ")}${Math.round(v.det_agreement * 100)}%` : "",
                  v.latency_ms != null ? `${v.latency_ms}ms` : "", v.date || ""].filter(Boolean).join(" · ");
    const extra = [L.type === "detect" && L.targets ? `targets ${Object.keys(L.targets).join("/")}` : "",
                   L.combine ? `combine ${L.combine.policy || (L.combine.groups_from_layer ? "groups" : "replace")}${L.combine.groups_from_layer ? " " + L.combine.groups_from_layer.join(",") : ""}${L.combine.weight != null ? " w=" + L.combine.weight : ""}` : "", L.input ? `${opsText("p5.ops.73f86ac03f09ff", "Input ")}${Array.isArray(L.input) ? L.input.join("×") : L.input}` : ""].filter(Boolean).join(" · ");
    const flags = `${L.base ? `${opsText("p5.ops.443a3be5b8e70b", "<span class=\"tier production\" title=\"Always-on detector (base CV model)\">BASE</span> ")}` : ""}${L.enabled === false ? `<span class="tier blocked">OFF</span> ` : ""}${L.target_types ? `${opsText("p5.ops.3b8ec07d061a3b", "<span class=\"tier\" title=\"Applicable target types: disabled automatically for a different query type\">")}${esc(L.target_types.join("/"))}</span>` : ""}`;
    return `<tr class="${L.enabled === false ? "off" : ""}">
      <td>#${i + 1}<br><b>${esc(L.name)}</b><br>${flags}</td>
      <td>${esc(L.type)} · ${esc(L.when)}<br><span class="muted">${esc(extra)}</span></td>
      <td class="mono">${esc(L.model)}<br>${tier(L.tier)} <span class="muted">${esc(L.license || "")}</span>${L.compat ? ` <span class="tier ${L.compat.ok ? "production" : "blocked"}${opsText("p5.ops.05fd7aae75bb43", "\" title=\"Test Module compatibility check ")}${esc(L.compat.date || "")}${L.compat.warnings ? opsText("p5.ops.6c33d2de53d904", " · Warning ") + esc(L.compat.warnings) : ""}">${L.compat.ok ? opsText("p5.ops.4cccae7e60833e", "Compatible ✓") : opsText("p5.ops.0f040c7200ba1f", "Incompatible ✗")}</span>` : ""}</td>
      <td class="mono">${esc(L.engine || "-")}<br><span class="${e ? "" : "note"}">${e ? `${opsText("p5.ops.c21dee66bfb57f", "Device ✓ ")}${esc(e.mb)} MB · ${esc(e.date)}` : opsText("p5.ops.d02e377ced59c3", "Not on device!")}</span></td>
      <td>${esc(vtxt || "-")}</td>
      <td>${L.type === "attribute" && i > 0 ? `<button type="button" class="ghost tg" data-name="${esc(L.name)}" data-on="${L.enabled === false ? 1 : 0}${opsText("p5.ops.27590a5db0c8db", "\" title=\"When disabled, the runner skips this layer while preserving its engine and settings. Applied after runner restart\">")}${L.enabled === false ? "ON" : "OFF"}</button> ` : ""}${L.type === "detect" && !L.base ? `<button type="button" class="ghost bs" data-name="${esc(L.name)}${opsText("p5.ops.e54c5a46cb657e", "\" title=\"Set as the always-on base detector\">Base</button> ")}` : ""}<button type="button" class="ghost rm" data-name="${esc(L.name)}${opsText("p5.ops.f1118381776cf2", "\" title=\"Remove from the chain and preserve the engine file\">Remove</button></td>\n    </tr>")}`;
  }).join("");
  $("#chain").className = "";
  $("#chain").innerHTML = `${opsText("p5.ops.495ccd14e7c941", "<div style=\"overflow:auto\"><table class=\"tbl\"><thead><tr><th>Order</th><th>Type · execution condition</th><th>Model · license</th><th>Engine</th><th>Verification</th><th></th></tr></thead><tbody>")}${rows}</tbody></table></div>`
    + (c.history.length ? `${opsText("p5.ops.31f35033df84f7", "<div class=\"muted\" style=\"font-size:12px\">Recent history: ")}${esc(c.history.map((h) => `${h.removed_at ? opsText("p5.ops.6139b6c3ed73cd", "Remove") : opsText("p5.ops.084c5a6dd787cc", "Replace")} ${h.layer || ""} ${h.hf_id || ""} ${(h.removed_at || h.replaced_at || h.at || "").slice(0, 16)}`).join(" · "))}</div>` : "");
  const setLayer = async (body) => {
    const r = await fetch("/api/device/layer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json(); msg(j.message || j.error, !r.ok); load(true);
  };
  $("#chain").querySelectorAll("button.tg").forEach((b) => b.addEventListener("click", () => setLayer({ name: b.dataset.name, enabled: b.dataset.on === "1" })));
  $("#chain").querySelectorAll("button.bs").forEach((b) => b.addEventListener("click", () => setLayer({ name: b.dataset.name, base: true })));
  $("#chain").querySelectorAll("button.rm").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(`${opsText("p5.ops.0e8b57720a9776", "Layer '")}${b.dataset.name}${opsText("p5.ops.23e48c0cb019a9", "' from the chain? The engine file is kept; changes apply after runner restart.")}`)) return;
    const r = await fetch("/api/device/remove_layer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: b.dataset.name }) });
    const j = await r.json(); msg(j.message || j.error, !r.ok); load(true);
  }));

  const inChain = new Set(c.chain.map((L) => L.engine));
  const list = (remote.engines || []);
  $("#emeta").textContent = D.remote_error ? `${opsText("p5.ops.14ecc5cda3ab09", "Could not load: ")}${D.remote_error}` : `${list.length}${opsText("p5.ops.999f2720f64b11", " items · Available ")}${remote.disk?.avail_mb ? (remote.disk.avail_mb / 1024).toFixed(1) + " GB" : "?"}${opsText("p5.ops.6b496b5f6641ab", " (Used ")}${remote.disk?.used_pct || "?"}) · ${remote.at || ""}`;
  $("#engines").className = list.length ? "" : "muted";
  $("#engines").innerHTML = list.length
    ? `${opsText("p5.ops.0981faaba5f498", "<table class=\"tbl\"><thead><tr><th>File</th><th>Size</th><th>Build</th><th>Status</th></tr></thead><tbody>")}${list.map((e) => `<tr class="${inChain.has(e.name) ? "active" : ""}"><td class="mono">${esc(e.name)}</td><td>${esc(e.mb)} MB</td><td>${esc(e.date)}</td><td>${inChain.has(e.name) ? opsText("p5.ops.1589496cc978ca", "Used in the chain") : `${opsText("p5.ops.4747228f9af778", "<span class=\"muted\">Stored (not used)</span>")}`}</td></tr>`).join("")}</tbody></table>`
    : (D.remote_error ? "" : opsText("p5.ops.5f43bb2f4b088f", "No engines"));
}

function renderJob() {
  const j = st.job, box = $("#job");
  $("#btn-dep").disabled = !!(j && j.running);
  if (!j || (!j.running && !j.started)) { box.className = "card muted"; box.textContent = opsText("p5.ops.010093605611c9", "No active job"); $("#joblog").hidden = true; return; }
  $("#jmeta").textContent = j.running ? `${opsText("p5.ops.3d0e6a27c5ac16", "Running · ")}${j.started}` : `${opsText("p5.ops.42348438638ce1", "Finished · ")}${j.finished}`;
  const r = j.result;
  box.className = "card";
  box.innerHTML = `<div><b>${esc(j.title)}</b><span class="badge ${j.running ? "deploying" : (j.error ? "error" : "running")}">${j.running ? "running" : (j.error ? "failed" : "done")}</span></div>
    ${j.error ? `<div class="note">${esc(j.error)}</div>` : ""}
    ${r ? `${opsText("p5.ops.c602eea3974c01", "<div class=\"kv\"><b>Selection</b><span class=\"mono\">")}${esc(r.hf_id)}${opsText("p5.ops.0a6b2ea477aa1e", "</span><b>Reason</b><span>")}${esc(r.reason || "")}</span>
      ${r.dry_run ? `${opsText("p5.ops.c260741b3ea5c3", "<b>Mode</b><span>dry-run (no deployment)</span>")}` : `${opsText("p5.ops.79755116b6326f", "<b>Engine</b><span class=\"mono\">")}${esc(r.engine)}</span>`}
      ${r.verified ? `${opsText("p5.ops.78b386a6f6e0d0", "<b>Verification</b><span>")}${esc(JSON.stringify(r.verified))}</span>` : ""}</div>` : ""}`;
  $("#joblog").hidden = false;
  $("#joblog").innerHTML = st.lines.map((l) => `<div><span class="t">${esc(l.t)}</span>${esc(l.msg)}</div>`).join("");
  $("#joblog").scrollTop = $("#joblog").scrollHeight;
}

function msg(text, bad = false) { const m = $("#ctrl-msg"); m.textContent = text || ""; m.style.color = bad ? "var(--bad)" : "var(--ok)"; }

async function load(refresh = false) {
  const D = await (await fetch(`/api/device${refresh ? "?refresh=1" : ""}`)).json();
  st.data = D; st.device = D.device; st.job = D.job; st.lines = D.lines || [];
  $("#meta").textContent = `${opsText("p5.ops.d547f97bea7676", "Edge ")}${D.edge}`;
  const sel = $("#dlayer");
  if (!sel.options.length) {
    for (const [k, role] of Object.entries(D.layers_available)) { const o = document.createElement("option"); o.value = k; o.textContent = `${k} — ${role}`; sel.appendChild(o); }
    for (const c of D.cards) { const o = document.createElement("option"); o.value = c.card_id; o.textContent = `${c.card_id} [${c.tier}${c.family ? ", " + c.family : ""}${c.compat_ok === false ? opsText("p5.ops.6b3669fc66a7f5", ", Incompatible") : ""}]`; $("#dcard").appendChild(o); }
  }
  renderDevice(); renderChain(); renderJob();
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.kind === "device") { st.device = d.device; renderDevice(); }
    else if (d.kind === "job") {
      if (d.job.started !== st.job?.started) st.lines = [];
      st.job = d.job; if (d.line) st.lines.push(d.line); renderJob();
      if (d.done) load(true);
    }
  };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}

document.querySelectorAll("button[data-act]").forEach((b) => b.addEventListener("click", async () => {
  b.disabled = true; msg(`${b.textContent}${opsText("p5.ops.9cbeaf2c592a0a", " Running…")}`);
  try {
    const r = await fetch("/api/device/control", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: b.dataset.act }) });
    const j = await r.json(); msg(j.message || j.error, !r.ok);
  } catch (e) { msg(String(e), true); }
  b.disabled = false; load(true);
}));
$("#btn-refresh").addEventListener("click", () => load(true));
$("#dep").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = { request: $("#dreq").value.trim(), layer: $("#dlayer").value, pick: $("#dpick").value.trim(), card: $("#dcard").value,
                 dry_run: $("#ddry").checked, rebuild: $("#drebuild").checked };
  if (!body.request && !body.pick && !body.card) { msg(opsText("p5.ops.5098aa9d318a0d", "Enter a request, HF ID or registry card"), true); return; }
  if (!body.dry_run && !confirm(`${opsText("p5.ops.0e8b57720a9776", "Layer '")}${body.layer}${opsText("p5.ops.e0ccd48164429e", "' model? The runner stops and the TRT build can take several minutes.")}`)) return;
  const r = await fetch("/api/device/deploy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json(); if (!r.ok) msg(j.error, true);
});

load(); connect();
setInterval(() => load(false), 30000);

document.addEventListener("app-locale-changed", () => { renderDevice(); renderChain(); renderJob(); });
