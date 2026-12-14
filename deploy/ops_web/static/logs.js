const opsText = (key, fallback) => globalThis.EfantasOpsLocale?.text(key, fallback) ?? fallback;   // without the language scripts: the English source
// Logs and chat: filtered stores, SSE updates and grounded questions.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const st = { store: "events", rows: [] };

function fmt(store, e) {
  const ts = e.ts || e.timestamp || "";
  if (store === "events") {
    const attrs = Object.entries(e.attributes || {}).filter(([, v]) => v && typeof v === "object").map(([k, v]) => `<span class="${v.hit ? "hit" : "miss"}">${esc(k)}=${esc(v.label)} ${Number(v.prob ?? 0).toFixed(2)}</span>`).join("");
    const chain = (Array.isArray(e.chain) ? e.chain : []).filter((c) => c && typeof c === "object").map((c) => `${esc(String(c.stage ?? "").slice(0, 4))} ${esc(c.score)}${c.matched ? "✓" : "✗"}`).join(" → ");
    return `<div class="lg ev2">${e.thumb_url ? `<img src="${esc(e.thumb_url)}">` : ""}<div>
      <div class="hdr"><span class="t">${esc(ts)}</span><span class="tag">${esc(e.camera)}</span><span>${esc(e.query_id)}</span><span class="s">score ${Number(e.score ?? 0).toFixed(2)}</span>${chain ? `<span class="muted">${chain}</span>` : ""}</div>
      <div class="attrs">${attrs}</div>${e.report ? `<div class="report">${esc(e.report)}</div>` : ""}</div></div>`;
  }
  if (store === "edge") {
    const llm = e.llm || {};
    const attrs = Object.entries(e.attributes || {}).filter(([, v]) => v && typeof v === "object").map(([k, v]) => `<span class="${v.hit ? "hit" : "miss"}">${esc(k)}=${esc(v.label)} ${Number(v.prob ?? 0).toFixed(2)}</span>`).join("");
    return `<div class="lg"><div class="hdr"><span class="t">${esc(ts)}</span><span class="tag">${esc(e.kind)}</span><span>${esc(e.camera)}</span><span>${esc(e.position)}</span>${e.latency ? `<span class="muted">sLLM ${esc(JSON.stringify(e.latency))}</span>` : ""}</div>
      <div class="attrs">${attrs}</div>${llm.alert_text ? `<div class="report">${esc(llm.alert_text)} <span class="muted">(${esc(llm.severity)})</span></div>` : `<div class="report pending">${esc(e.skip_reason || opsText("p5.ops.8f5a0e5e4f66f3", "No sLLM text"))}</div>`}</div>`;
  }
  if (store === "chat") {
    return `<div class="lg"><div class="hdr"><span class="t">${esc(ts)}</span><span class="tag">${esc(e.backend)}${opsText("p5.ops.394a85581e46a6", "</span><span class=\"muted\">Evidence ")}${esc(e.context_entries)}${opsText("p5.ops.0d7c778eaf2555", " items · ")}${esc(e.ms)}ms</span></div>
      <div><b>Q</b> ${esc(e.question)}</div><div class="report">${esc(e.answer)}</div></div>`;
  }
  const core = Object.fromEntries(Object.entries(e).filter(([k]) => !["ts", "kind"].includes(k)));
  return `<div class="lg"><div class="hdr"><span class="t">${esc(ts)}</span><span class="tag">${esc(e.kind)}</span>${e.backend ? `<span>${esc(e.backend)}</span>` : ""}${e.hf_id ? `<span>${esc(e.hf_id)}</span>` : ""}</div>
    <pre class="json">${esc(JSON.stringify(core, null, 1)).slice(0, 900)}</pre></div>`;
}

function render() {
  $("#count").textContent = st.rows.length ? `${st.rows.length}${opsText("p5.ops.f5fd44f22ad30a", " items")}` : "";
  $("#rows").innerHTML = st.rows.length ? st.rows.filter((e) => e && typeof e === "object").map((e) => fmt(st.store, e)).join("") : `${opsText("p5.ops.9ef57b3325b5b7", "<div class=\"muted\">No items</div>")}`;
}

async function load() {
  st.store = $("#store").value;
  const p = new URLSearchParams({ store: st.store, limit: $("#limit").value, camera: $("#camera").value.trim(), q: $("#q").value.trim() });
  const d = await (await fetch("/api/logs?" + p)).json();
  st.rows = d.rows || []; render();
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.kind === "log" && $("#live").checked && d.store === st.store) { st.rows.unshift(d.entry); st.rows.length = Math.min(st.rows.length, Number($("#limit").value) || 100); render(); }
    else if (d.kind === "log_sync") {
      $("#meta").textContent = `${opsText("p5.ops.3c69e48bd7b29e", "Automatic edge log synchronization ")}${d.lines}${opsText("p5.ops.1b5d2ca5e5e09b", " lines (")}${d.reason}, ${d.at})`;
      if ($("#live").checked && st.store === "edge") load();
    }
  };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}

$("#btn-load").addEventListener("click", load);
$("#store").addEventListener("change", load);
$("#btn-sync").addEventListener("click", async () => {
  $("#btn-sync").disabled = true;
  const r = await (await fetch("/api/logs/sync", { method: "POST" })).json();
  $("#btn-sync").disabled = false;
  $("#meta").textContent = r.ok ? `${opsText("p5.ops.29e424214b6b9c", "Edge Logs ")}${r.lines}${opsText("p5.ops.4d926ffb2eec67", " lines synchronized")}` : `${opsText("p5.ops.4490b406f40ef4", "Synchronization failed: ")}${r.error}`;
  if ($("#store").value === "edge") load();
});
$("#ask").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const question = $("#question").value.trim(); if (!question) return;
  const stores = [...document.querySelectorAll(".st:checked")].map((x) => x.value);
  const box = $("#chat");
  box.insertAdjacentHTML("beforeend", `${opsText("p5.ops.f855e040cfb08f", "<div class=\"msg q\"><b>Me</b> ")}${esc(question)}${opsText("p5.ops.6e2c195869a13c", "</div><div class=\"msg a pending\" id=\"pending\">Generating an answer…</div>")}`);
  $("#question").value = ""; $("#btn-ask").disabled = true; box.scrollTop = box.scrollHeight;
  const p = $("#pending"); p.id = "";
  const body = JSON.stringify({ question, stores, camera: $("#camera").value.trim() || null, per_store: Number($("#perstore").value) || 40 });
  try {
    // Append SSE text chunks as they arrive; answer bodies use textContent only.
    const res = await fetch("/api/chat/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body });
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
    p.className = "msg a"; p.innerHTML = `${opsText("p5.ops.260cfbef341a7c", "<b>LLM</b> <span class=\"muted\">Generating…</span><div></div>")}`;
    const meta = p.querySelector("span"), ans = p.querySelector("div");
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "", done = false;
    while (!done) {
      const { value, done: d } = await reader.read(); if (d) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 2);
        if (!line.startsWith("data:")) continue;
        const m = JSON.parse(line.slice(5));
        if (m.delta) { ans.textContent += m.delta; box.scrollTop = box.scrollHeight; }
        else if (m.error) { p.className = "msg a err"; p.textContent = m.error; done = true; }
        else if (m.done) { meta.textContent = `(${m.backend}${opsText("p5.ops.0591fa0f3a928f", ", Evidence ")}${m.context_entries}${opsText("p5.ops.6cedcb472fbcff", " items, First token ")}${m.first_token_ms ?? "-"}${opsText("p5.ops.97fc6b84e22a84", "ms / Total ")}${m.ms}ms)`; done = true; }
      }
    }
  } catch (e) {                       // Fall back to the non-streaming endpoint if streaming fails.
    const r = await (await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body })).json();
    if (r.error) { p.className = "msg a err"; p.textContent = r.error; }
    else { p.className = "msg a"; p.innerHTML = `<b>LLM</b> <span class="muted">(${esc(r.backend)}${opsText("p5.ops.0591fa0f3a928f", ", Evidence ")}${esc(r.context_entries)}${opsText("p5.ops.6aa862cbe125b7", " items, ")}${esc(r.ms)}ms)</span><div>${esc(r.answer)}</div>`; }
  }
  $("#btn-ask").disabled = false; box.scrollTop = box.scrollHeight;
});
fetch("/api/state").then((r) => r.json()).then((d) => { $("#meta").textContent = `LLM ${d.backend}${opsText("p5.ops.88521a65864129", " · Edge ")}${d.edge}`; });
load(); connect();

document.addEventListener("app-locale-changed", () => { render(); });
