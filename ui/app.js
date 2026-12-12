/* RedTag UI: hash-routed single page. Pages: scenario overview, scans, scan detail (progress),
   finding (receipt view), fix (approval + regression), report. */
"use strict";

const $app = document.getElementById("app");
let OVERVIEW = null;

// ------------------------------------------------------------------ helpers
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function money(v) {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v !== "number") return esc(v);
  const s = "₹" + Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 });
  return v < 0 ? "−" + s : s;
}
const kv = (o) => (o && Object.keys(o).length ? Object.entries(o).map(([k, v]) => `${esc(k)} ${money(v)}`).join(", ") : "none");
const basketText = (b) => Object.entries(b || {}).map(([h, q]) => `${q} × ${h}`).join(", ");
const pill = (text, cls = "") => `<span class="pill ${cls}">${esc(text)}</span>`;
const short = (h) => (h ? esc(h.slice(0, 12)) + "…" : "–");
const when = (t) => (t ? new Date(t).toLocaleString() : "–");

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((body && body.detail) || r.statusText);
  return body;
}

async function pollJob(jobId, onUpdate) {
  let after = 0;
  for (;;) {
    const j = await api(`/api/jobs/${jobId}?after=${after}`);
    after += j.events.length;
    onUpdate(j);
    if (j.status !== "running") return j;
    await new Promise((r) => setTimeout(r, 600));
  }
}

const STATUS_TEXT = {
  fixed: ["fixed: exploit blocked, intent preserved", "ok"],
  candidate_change: ["candidate change (no declared intent)", "warn"],
  exploit_blocked_intent_regression_failed: ["exploit blocked; business intent regression failed", "bad"],
  not_fixed: ["not fixed: loss still reproduces on the engine", "bad"],
  drafted: ["drafted: awaiting human approval", "warn"],
  approved: ["approved: not yet applied", "warn"],
  rejected: ["rejected", ""],
  invalid: ["invalid change", "bad"],
};
const statusPill = (s) => pill(...(STATUS_TEXT[s] || [s, ""]));

function promoSummary(p) {
  const am = p.application_method;
  const prod = (rules) => (rules || []).flatMap((r) => r.values.map((v) => v.replace(/^\{product:(.*)\}$/, "$1"))).join(", ") || "any item";
  const amount = am.type === "fixed" ? money(am.value) : `${am.value}%`;
  const conds = (p.rules || []).map((r) => `${r.attribute} ${{ gte: "≥", gt: ">", lte: "≤", lt: "<", eq: "=", ne: "≠", in: "in" }[r.operator] || r.operator} ${/total/.test(r.attribute) ? money(Number(r.values[0])) : r.values.join(", ")}`);
  let s;
  if (p.type === "buyget") {
    const get = am.type === "percentage" && am.value === 100 ? "free" : `${amount} off`;
    s = `Buy ${am.buy_rules_min_quantity} × ${prod(am.buy_rules)}, get ${am.apply_to_quantity} × ${prod(am.target_rules)} ${get}` + (am.max_quantity ? ` (max ${am.max_quantity} per cart)` : "");
  } else if (am.target_type === "order") {
    s = `${amount} off the order`;
  } else {
    s = `${amount} off ${prod(am.target_rules)}`;
  }
  if (conds.length) s += ` when ${conds.join(" and ")}`;
  return s + (p.is_automatic ? " · automatic" : "") + (p.status !== "active" ? ` · ${p.status}` : "");
}

function changeSummary(c) {
  switch (c.op) {
    case "update_promotion_rule": {
      const parts = [];
      if (c.new_attribute && c.new_attribute !== c.attribute) parts.push(`compare ${c.new_attribute} instead of ${c.attribute}`);
      if (c.new_operator) parts.push(`operator → ${c.new_operator}`);
      if (c.new_values) parts.push(`${c.new_attribute || c.attribute} threshold → ${c.new_values.map((v) => (isNaN(v) ? v : money(Number(v)))).join(", ")}`);
      return `${c.promotion}: ${parts.join("; ") || "rule unchanged"}`;
    }
    case "add_promotion_rule": return `${c.promotion}: add ${c.scope} rule ${c.rule.attribute} ${c.rule.operator} ${c.rule.values.join(", ")}`;
    case "remove_promotion_rule": return `${c.promotion}: remove ${c.scope} rule on ${c.attribute}`;
    case "update_application_method": return `${c.promotion}: set ${Object.entries(c.fields).map(([k, v]) => `${k} = ${v}`).join(", ")}`;
    case "set_promotion_status": return `${c.promotion}: set status ${c.status}`;
    default: return JSON.stringify(c);
  }
}

function receiptCard(title, side) {
  const cb = side.contribution_breakdown || {};
  const c = side.contribution;
  return `<div class="card receipt"><h4>${esc(title)}</h4><table>
    <tr><td>Discounts</td><td>${kv(side.discounts)}</td></tr>
    <tr><td>Amount paid</td><td>${money(side.paid)}</td></tr>
    <tr><td>Cost of goods</td><td>${money(cb.cost_of_goods)}</td></tr>
    <tr><td>Cost of free goods</td><td>${money(cb.cost_of_free_goods)}</td></tr>
    <tr><td>Reward liabilities</td><td>${money(cb.reward_liabilities)}</td></tr>
    <tr class="total"><th>Contribution</th><th class="${c < 0 ? "bad" : "ok"}">${money(c)}</th></tr></table></div>`;
}

async function refreshEngine() {
  OVERVIEW = await api("/api/overview");
  const e = OVERVIEW.engine;
  const el = document.getElementById("engine-pill");
  el.className = "pill " + (e.online ? (e.matches_declared ? "ok" : "warn") : "bad");
  el.textContent = e.online ? `Medusa v${e.version}${e.matches_declared ? "" : " · config differs from declared"}` : "engine offline";
  const banner = document.getElementById("banner");
  if (!e.online) {
    banner.hidden = false;
    banner.textContent = `Engine not connected (${e.reason}). Showing recorded runs; actions that need the engine are disabled.`;
  } else banner.hidden = true;
  return OVERVIEW;
}
const online = () => OVERVIEW && OVERVIEW.engine.online;

// ------------------------------------------------------------------ pages
async function pageOverview() {
  const o = await refreshEngine();
  const sc = o.scenario, e = o.engine;
  const intent = sc.declared_intent;
  $app.innerHTML = `
    <div class="kicker">Scenario</div><h1>${esc(sc.scenario.replace(/_/g, " "))}</h1>
    <p class="mute">${sc.synthetic ? "Synthetic, deliberately misconfigured scenario. " : ""}RedTag searches the baskets within the bounds, runs every candidate on the engine, and only reports what the engine confirms.</p>
    <div class="grid">
      <div class="card"><span class="mute">Target engine</span><span class="big">${e.online ? "Medusa v" + esc(e.version) : "offline"}</span>
        <span class="mute">${e.online ? "adapter " + esc(e.adapter_version) : esc(e.reason || "")}</span></div>
      <div class="card"><span class="mute">Config hash (engine)</span><span class="big"><code>${short(e.config_hash || o.declared_config_hash)}</code></span>
        ${e.online ? (e.matches_declared ? pill("matches declared config", "ok") : pill("differs from declared config; the scan will reload it", "warn")) : ""}</div>
      <div class="card"><span class="mute">Bounds</span><span class="big">${sc.bounds.max_units_per_sku} per SKU</span><span class="mute">up to ${sc.bounds.max_total_units} units per basket</span></div>
    </div>
    <div class="row" style="margin:18px 0"><button id="run" ${online() ? "" : "disabled"}>Run scan on Medusa</button>
      <span class="mute" id="run-hint">${online() ? "Imports config, probes semantics, enumerates baskets, executes each on the engine." : "Engine offline"}</span></div>
    <div id="progress"></div>
    <h2>Catalogue (declared costs)</h2>
    <table><tr><th>Product</th><th>SKU</th><th>Price</th><th>Declared cost</th></tr>
      ${sc.catalogue.map((c) => `<tr><td>${esc(c.title)} <span class="mute">${esc(c.handle)}</span></td><td>${esc(c.sku)}</td><td>${money(c.price)}</td><td>${money(c.cost)}</td></tr>`).join("")}</table>
    <h2>Promotions on the engine</h2>
    <table><tr><th>Key</th><th>Code</th><th>What it does</th></tr>
      ${sc.promotions.map((p) => `<tr><td>${esc(p.key || "")}</td><td><code>${esc(p.code)}</code></td><td>${esc(promoSummary(p))}</td></tr>`).join("")}</table>
    <h2>Declared intent</h2>
    <p class="note">${esc(intent.note)}<br><span class="mute">Cart-total rules intended to apply on the total ${intent.semantics.threshold_basis === "post_item_discounts" ? "after" : "before"} item discounts · margin floor ${money(intent.margin_floor)} · campaign policy: ${esc(sc.campaign_policy.cap_type)}</span></p>
    <table><tr><th>Known-good basket</th><th>Items</th><th>Expected discounts</th></tr>
      ${intent.known_good_baskets.map((b) => `<tr><td>${esc(b.name)}</td><td>${esc(basketText(b.items))}</td><td>${kv(b.expected_adjustments)}</td></tr>`).join("")}</table>
    <h2>Recent scans</h2>${scansTable(o.scans.slice(0, 8))}`;
  document.getElementById("run").onclick = runScan;
}

function scansTable(scans) {
  if (!scans.length) return `<p class="mute">No scans yet.</p>`;
  return `<table><tr><th>Scan</th><th>Started</th><th>Engine</th><th>Baskets</th><th>Findings</th><th>Status</th></tr>
    ${scans.map((s) => {
      const sum = s.summary || {};
      return `<tr><td><a href="#/scan/${esc(s.id)}">${esc(s.id)}</a></td><td>${when(s.started_at)}</td><td>Medusa v${esc(s.engine_version)}</td>
        <td>${esc(sum.search?.candidates ?? "–")}</td><td>${esc(sum.confirmed_findings ?? "–")}</td><td>${esc(s.status)}</td></tr>`;
    }).join("")}</table>`;
}

const STAGE_TEXT = {
  import: (i) => `Imported config from Medusa v${i.engine.version}; config hash ${short(i.config_hash)}${i.synced ? " (engine reloaded to declared config)" : ""}`,
  probe: (i) => `Probed semantics: ${Object.entries(i.semantics).map(([k, v]) => `${k} = ${v}`).join(", ")}`,
  baseline: (i) => `Known-good baseline: ${i.known_good.filter((x) => x.passed).length}/${i.known_good.length} baskets get the intended promotions`,
  search: (i) => `Search: ${i.method}, ${i.candidates} candidate baskets within bounds`,
  finding: (i) => `Finding ${i.id}: basket ${i.basket}, confirmed loss ${money(i.confirmed_loss)}`,
  done: (i) => `Done in ${i.summary.duration_s} s: ${i.summary.confirmed_findings} finding(s) confirmed on the engine`,
  llm: () => "Asking the LLM for the smallest config change…",
  apply: (i) => `Applying approved change on the engine${i.baseline_restored ? " (engine first returned to the scan baseline)" : ""}`,
  regress_failing: (i) => `Replayed failing baskets: ${i.results.filter((x) => x.pass).length}/${i.results.length} no longer lose money`,
  regress_known_good: (i) => `Replayed known-good baskets: ${i.results.filter((x) => x.passed).length}/${i.results.length} keep their intended promotions`,
  regress_bounds: (i) => `Replayed all ${i.baskets} baskets within bounds: ${i.below_floor.length} below floor, ${i.gives_less_than_intended.length} give less than intended`,
};

function renderJob(el, job, events) {
  const items = events.map((e) => `<li>${(STAGE_TEXT[e.stage] || ((i) => e.stage + " " + JSON.stringify(i)))(e.info)}</li>`);
  const p = job.progress;
  const bar = p ? `<div class="mute">Executing on engine: ${p.done}/${p.total}</div><div class="bar"><span style="width:${(100 * p.done) / p.total}%"></span></div>` : "";
  const tail = job.status === "running" ? `<li class="run">running…</li>` : job.status === "error" ? `<li class="err bad">${esc(job.error)}</li>` : "";
  el.innerHTML = `<div class="card"><ul class="timeline">${items.join("")}${tail}</ul>${bar}</div>`;
}

async function runJob(startPromise, el) {
  const { job_id } = await startPromise;
  const events = [];
  return pollJob(job_id, (j) => { events.push(...j.events); renderJob(el, j, events); });
}

async function runScan() {
  const btn = document.getElementById("run");
  btn.disabled = true;
  try {
    const j = await runJob(api("/api/scans", { method: "POST" }), document.getElementById("progress"));
    if (j.status === "done") location.hash = `#/scan/${j.result.scan_id}`;
  } catch (e) {
    document.getElementById("progress").innerHTML = `<p class="bad">${esc(e.message)}</p>`;
  } finally { btn.disabled = !online(); }
}

async function pageScans() {
  await refreshEngine();
  const scans = await api("/api/scans");
  $app.innerHTML = `<h1>Scans</h1>${scansTable(scans)}`;
}

async function pageScan(id) {
  await refreshEngine();
  const d = await api(`/api/scans/${id}`);
  const s = d.scan, sum = s.summary || {};
  const counts = sum.assessment_counts || {};
  const kg = sum.known_good_baseline || [];
  $app.innerHTML = `
    <div class="kicker">Scan</div><h1>${esc(s.id)}</h1>
    <p class="mute">${when(s.started_at)} · Medusa v${esc(s.engine_version)} · adapter ${esc(s.adapter_version)} · config hash <code>${short(s.config_hash)}</code> · intent hash <code>${short(s.intent_hash)}</code></p>
    <div class="grid">
      <div class="card"><span class="mute">Findings confirmed on engine</span><span class="big ${sum.confirmed_findings ? "bad" : "ok"}">${esc(sum.confirmed_findings ?? 0)}</span><span class="mute">reproduced on replay</span></div>
      <div class="card"><span class="mute">Baskets executed</span><span class="big">${esc(sum.search?.candidates ?? "–")}</span><span class="mute">${esc(counts.cleared ?? 0)} cleared · search ${esc(sum.search?.label || "")}</span></div>
      <div class="card"><span class="mute">Run time</span><span class="big">${esc(sum.duration_s ?? "–")} s</span><span class="mute">${d.runs.length} engine runs stored</span></div>
    </div>
    <div class="row" style="margin:16px 0"><a class="btn" href="#/report/${esc(s.id)}" style="color:#fff">Open bounded verification report</a></div>
    <h2>Findings</h2>
    ${d.findings.length ? d.findings.map((f) => `<div class="card" style="margin-bottom:10px">
        <div class="row"><b><a href="#/finding/${esc(f.id)}">${esc(f.id)}</a></b> ${pill(f.reproduced ? "confirmed on Medusa v" + f.engine_version : "not reproduced", f.reproduced ? "ok" : "warn")} ${pill(f.class)}</div>
        <div>Basket ${esc(basketText(f.basket))}: engine contribution <b class="bad">${money(f.engine_contribution.contribution)}</b> vs intended <b>${money(f.intended_contribution?.contribution)}</b>;
        applied against intent: <code>${esc((f.unexpected_promotions || []).join(", ") || "none")}</code></div>
        <div class="mute">Confirmed loss ${money(f.confirmed_loss)} · shortfall vs intent ${money(f.shortfall_vs_intent)} (separate numbers)</div></div>`).join("") : `<p>No findings within the stated bounds.</p>`}
    <h2>Learned engine semantics (probes)</h2>
    <table><tr><th>Semantic</th><th>Value</th><th>Evidence</th></tr>
      ${d.semantics.map((x) => `<tr><td>${esc(x.name)}</td><td><code>${esc(x.value)}</code></td><td>${esc(x.detail.description)} <span class="mute">runs ${x.run_ids.map((r) => `<a href="#/run/${r}">${r}</a>`).join(", ")}</span></td></tr>`).join("")}</table>
    <h2>Known-good baseline (before any fix)</h2>
    <table><tr><th>Basket</th><th>Expected</th><th>Engine</th><th></th></tr>
      ${kg.map((x) => `<tr><td>${esc(x.name)}</td><td>${kv(x.expected)}</td><td>${kv(x.observed)}</td><td class="${x.passed ? "ok" : "bad"}">${x.passed ? "matches" : "differs"}</td></tr>`).join("")}</table>
    <h2>Fixes</h2>
    ${d.fixes.length ? `<table><tr><th>Fix</th><th>Change</th><th>Source</th><th>Status</th></tr>${d.fixes.map((x) => `<tr><td><a href="#/fix/${esc(x.id)}">${esc(x.id)}</a></td><td>${x.changeset.changes.map((c) => esc(changeSummary(c))).join("<br>")}</td><td>${esc(x.source)}</td><td>${statusPill(x.status)}</td></tr>`).join("")}</table>` : `<p class="mute">No fixes yet. Open a finding to draft one.</p>`}`;
}

const PRESETS = (f) => {
  const p2 = (f.unexpected_promotions || [])[0] || "RT-P2-300-OFF-1500";
  return {
    "Raise threshold to 2000": { changes: [{ op: "update_promotion_rule", promotion: p2, attribute: "subtotal", new_values: ["2000"] }], explanation: "Raise the threshold so it only applies when the basket after the free item still qualifies." },
    "Deactivate promotion": { changes: [{ op: "set_promotion_status", promotion: p2, status: "inactive" }], explanation: "Turn the promotion off." },
    "Switch rule to total": { changes: [{ op: "update_promotion_rule", promotion: p2, attribute: "subtotal", new_attribute: "total" }], explanation: "Compare against the cart total instead of the subtotal." },
  };
};

async function pageFinding(id) {
  await refreshEngine();
  const d = await api(`/api/findings/${id}`);
  const f = d.finding;
  const eng = { discounts: Object.fromEntries(f.engine_receipt.adjustments.map((a) => [a.code, a.amount])), paid: f.engine_receipt.total,
    contribution: f.engine_contribution.contribution, contribution_breakdown: f.engine_contribution };
  const intended = { discounts: f.intended_receipt?.discounts, paid: f.intended_receipt?.total,
    contribution: f.intended_contribution?.contribution, contribution_breakdown: f.intended_contribution };
  const presets = PRESETS(f);
  $app.innerHTML = `
    <div class="kicker"><a href="#/scan/${esc(f.scan_id)}">${esc(f.scan_id)}</a> / finding</div>
    <h1>Basket ${esc(basketText(f.basket))}</h1>
    <div class="row">${pill(f.reproduced ? "confirmed on Medusa v" + f.engine_version + " (reproduced on replay)" : "not reproduced", f.reproduced ? "ok" : "warn")} ${pill(f.class)}
      <span>applied against intent: <code>${esc((f.unexpected_promotions || []).join(", ") || "none")}</code></span></div>
    <h2>Intended vs engine receipt</h2>
    <div class="grid2">${receiptCard("Intended (declared intent)", intended)}${receiptCard(`Engine receipt (Medusa v${f.engine_version})`, eng)}</div>
    <p class="mute">Contribution = amount paid − cost of goods − cost of free goods − declared reward liabilities.
      Engine subtotal ${money(f.engine_receipt.subtotal)}. Confirmed loss ${money(f.confirmed_loss)}; shortfall vs intent ${money(f.shortfall_vs_intent)} (separate numbers).</p>
    <details><summary>Engine evidence (raw request and response)</summary>
      <p>${f.run_ids.map((r, i) => `<a href="#/run/${r}">run ${r}</a> (${i === 0 ? "original" : "replay"})`).join(" · ")} · config hash <code>${esc(f.config_hash)}</code></p></details>
    <h2>Fix</h2>
    <div class="note">The LLM suggests the smallest config change. A person approves it. RedTag then applies it on the engine and replays the failing basket, every known-good basket and every basket within bounds.</div>
    <div class="row" style="margin:12px 0"><button id="draft" ${online() ? "" : "disabled"}>Draft fix with LLM</button>
      <button class="secondary" id="toggle-manual" ${online() ? "" : "disabled"}>Enter a change manually</button></div>
    <div id="draft-progress"></div>
    <div id="manual" hidden class="card">
      <div class="row">${Object.keys(presets).map((k) => `<button class="secondary preset" data-k="${esc(k)}">${esc(k)}</button>`).join("")}</div>
      <textarea id="cs">${esc(JSON.stringify(presets["Raise threshold to 2000"], null, 2))}</textarea>
      <div class="row"><button id="save-manual">Save as draft</button><span id="manual-err" class="bad"></span></div>
    </div>
    <h3>Fix drafts</h3>
    ${d.fixes.length ? `<table><tr><th>Fix</th><th>Change</th><th>Source</th><th>Model prediction</th><th>Status</th></tr>${d.fixes.map((x) => `<tr>
      <td><a href="#/fix/${esc(x.id)}">${esc(x.id)}</a></td><td>${x.changeset.changes.map((c) => esc(changeSummary(c))).join("<br>")}</td>
      <td>${esc(x.source)}${x.llm?.served_models ? `<br><span class="mute">${esc(x.llm.served_models.join(", "))}</span>` : ""}</td>
      <td>${x.prediction ? `blocks loss: ${x.prediction.finding_blocked ? "yes" : "<b class='bad'>no</b>"}<br>keeps intent: ${x.prediction.known_good_preserved ? "yes" : "<b class='bad'>no</b>"}` : "–"}</td>
      <td>${statusPill(x.status)}</td></tr>`).join("")}</table>` : `<p class="mute">No drafts yet.</p>`}`;
  document.getElementById("draft").onclick = async (ev) => {
    ev.target.disabled = true;
    try {
      const j = await runJob(api(`/api/findings/${id}/fixes`, { method: "POST", body: JSON.stringify({ mode: "llm" }) }), document.getElementById("draft-progress"));
      if (j.status === "done") location.hash = `#/fix/${j.result.fix_id}`;
    } catch (e) { document.getElementById("draft-progress").innerHTML = `<p class="bad">${esc(e.message)}</p>`; ev.target.disabled = false; }
  };
  document.getElementById("toggle-manual").onclick = () => { const m = document.getElementById("manual"); m.hidden = !m.hidden; };
  document.querySelectorAll(".preset").forEach((b) => (b.onclick = () => { document.getElementById("cs").value = JSON.stringify(presets[b.dataset.k], null, 2); }));
  document.getElementById("save-manual").onclick = async () => {
    try {
      const cs = JSON.parse(document.getElementById("cs").value);
      const r = await api(`/api/findings/${id}/fixes`, { method: "POST", body: JSON.stringify({ mode: "manual", changeset: cs }) });
      location.hash = `#/fix/${r.fix.id}`;
    } catch (e) { document.getElementById("manual-err").textContent = e.message; }
  };
}

async function pageFix(id) {
  await refreshEngine();
  const d = await api(`/api/fixes/${id}`);
  const x = d.fix, f = d.finding;
  const pr = x.prediction, rg = x.regression, ap = x.approval;
  $app.innerHTML = `
    <div class="kicker"><a href="#/scan/${esc(f.scan_id)}">${esc(f.scan_id)}</a> / <a href="#/finding/${esc(f.id)}">${esc(f.id)}</a> / fix</div>
    <h1>${esc(x.id)} ${statusPill(x.status)}</h1>
    <p class="mute">Source: ${esc(x.source)}${x.llm?.served_models ? ` (${esc(x.llm.served_models.join(", "))}, cost $${esc(x.llm.cost_usd)})` : ""} · for basket ${esc(basketText(f.basket))}</p>
    <h2>Proposed change</h2>
    <div class="card">${x.changeset.changes.map((c) => `<div><b>${esc(changeSummary(c))}</b></div>`).join("")}
      ${x.changeset.explanation ? `<p class="mute">${esc(x.changeset.explanation)}</p>` : ""}
      <details><summary>Change set JSON</summary><pre>${esc(JSON.stringify(x.changeset, null, 2))}</pre></details>
      ${(x.validation_errors || []).map((e) => `<p class="bad">${esc(e)}</p>`).join("")}</div>
    ${pr ? `<h2>Model prediction <span class="mute" style="font-weight:400">(${esc(pr.label)})</span></h2>
      <table><tr><th>Basket</th><th>Predicted</th><th></th></tr>
      ${pr.baskets.map((b) => `<tr><td>${b.kind === "finding" ? "Failing basket " + esc(basketText(b.items)) : "Known-good: " + esc(b.name)}</td>
        <td>${b.kind === "finding" ? `pays ${money(b.predicted_total)}, contribution ${money(b.predicted_contribution)}` : `${kv(b.predicted_discounts)} (expected ${kv(b.expected)})`}</td>
        <td class="${b.pass ? "ok" : "bad"}">${b.pass ? "pass" : "fail"}</td></tr>`).join("")}</table>
      ${pr.note ? `<p class="warn">${esc(pr.note)}</p>` : ""}` : ""}
    <h2>Human approval</h2>
    ${ap ? `<p>${ap.decision === "approve" ? pill("approved", "ok") : pill("rejected", "bad")} by <b>${esc(ap.by)}</b> at ${when(ap.at)}${ap.note ? ` · ${esc(ap.note)}` : ""}</p>` : ""}
    ${x.status === "drafted" ? `<div class="card row"><input id="by" placeholder="Your name" value="${esc(localStorage.getItem("redtag_by") || "")}">
      <input id="note" placeholder="Note (optional)" style="flex:1"><button id="approve">Approve</button><button class="danger" id="reject">Reject</button></div>` : ""}
    ${x.status === "approved" ? `<div class="row"><button id="apply" ${online() ? "" : "disabled"}>Apply on Medusa and run regression</button></div>` : ""}
    <div id="apply-progress"></div>
    ${rg ? regressionHtml(x, rg) : ""}`;
  const dec = async (decision) => {
    const by = document.getElementById("by").value.trim();
    localStorage.setItem("redtag_by", by);
    try {
      await api(`/api/fixes/${id}/decision`, { method: "POST", body: JSON.stringify({ decision, by, note: document.getElementById("note").value }) });
      route();
    } catch (e) { alert(e.message); }
  };
  if (x.status === "drafted") { document.getElementById("approve").onclick = () => dec("approve"); document.getElementById("reject").onclick = () => dec("reject"); }
  if (x.status === "approved") document.getElementById("apply").onclick = async (ev) => {
    ev.target.disabled = true;
    try { await runJob(api(`/api/fixes/${id}/apply`, { method: "POST" }), document.getElementById("apply-progress")); route(); }
    catch (e) { document.getElementById("apply-progress").innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
  };
  const reset = document.getElementById("reset");
  if (reset) reset.onclick = async () => { reset.disabled = true; await runJob(api("/api/engine/reset", { method: "POST" }), document.getElementById("apply-progress")); refreshEngine(); };
}

function regressionHtml(x, rg) {
  const b = rg.bounds || {};
  return `<h2>Regression on the engine ${statusPill(x.status)}</h2>
    <p class="mute">Applied ${when(x.applied_at)} · config hash ${short(x.config_hash_before)} → ${short(x.config_hash_after)}${x.rolled_back ? " · <b>rolled back to the scan baseline</b>" : " · change left applied on the engine"} · ${esc(rg.duration_s)} s</p>
    <table><tr><th>Replay</th><th>Detail</th><th>Result</th></tr>
    ${rg.failing.map((y) => `<tr><td>Failing basket ${esc(basketText(y.items))}</td><td>paid ${money(y.before_total)} → ${money(y.after_total)}; contribution ${money(y.after_contribution)}</td><td class="${y.pass ? "ok" : "bad"}">${y.pass ? "pass" : "fail"}</td></tr>`).join("")}
    ${rg.known_good.map((y) => `<tr><td>Known-good: ${esc(y.name)}</td><td>expected ${kv(y.expected)}; engine ${kv(y.observed)}</td><td class="${y.passed ? "ok" : "bad"}">${y.passed ? "pass" : "fail"}</td></tr>`).join("")}
    <tr><td>All baskets within bounds</td><td>${esc(b.baskets)} baskets: ${esc(b.cleared)} cleared, ${(b.below_floor || []).length} below floor, ${(b.gives_less_than_intended || []).length} give less than intended</td>
      <td class="${(b.below_floor || []).length ? "bad" : "ok"}">${(b.below_floor || []).length ? "fail" : "pass"}</td></tr></table>
    ${(x.warnings || []).map((w) => `<p class="warn">Warning: ${esc(w)}</p>`).join("")}
    ${!x.rolled_back && x.status === "fixed" ? `<p><button class="secondary" id="reset" ${online() ? "" : "disabled"}>Reset engine to the declared (unfixed) config</button> <span class="mute">to re-run the demo</span></p>` : ""}`;
}

async function pageRun(id) {
  const r = await api(`/api/runs/${id}`);
  $app.innerHTML = `<div class="kicker"><a href="#/scan/${esc(r.scan_id)}">${esc(r.scan_id)}</a> / engine run</div>
    <h1>Run ${esc(r.id)} <span class="mute" style="font-weight:400">${esc(r.kind)} · ${esc(r.label)}</span></h1>
    <p class="mute">Cart <code>${esc(r.cart_id)}</code> · Medusa v${esc(r.engine_version)} · config hash <code>${esc(r.config_hash)}</code> · ${when(r.started_at)} → ${when(r.finished_at)}</p>
    <h2>Engine receipt</h2><table><tr><th>Subtotal</th><td>${money(r.receipt.subtotal)}</td></tr><tr><th>Discount total</th><td>${money(r.receipt.discount_total)}</td></tr>
      <tr><th>Total paid</th><td>${money(r.receipt.total)}</td></tr><tr><th>Adjustments</th><td>${r.receipt.adjustments.map((a) => `${esc(a.code)} ${money(a.amount)} on ${esc(a.item)}`).join("<br>") || "none"}</td></tr></table>
    <h2>Raw calls</h2>${(r.calls || []).map((c) => `<details><summary>${esc(c.method)} ${esc(c.path)} → ${esc(c.status)}</summary>
      <div class="grid2"><div><div class="kicker">request</div><pre>${esc(JSON.stringify(c.request, null, 2))}</pre></div>
      <div><div class="kicker">response</div><pre>${esc(JSON.stringify(c.response, null, 2))}</pre></div></div></details>`).join("")}`;
}

async function pageReport(id) {
  await refreshEngine();
  $app.innerHTML = `<div class="kicker"><a href="#/scan/${esc(id)}">${esc(id)}</a> / report</div>
    <div class="row" style="justify-content:space-between"><h1>Bounded verification report</h1>
    <div class="row"><a href="/api/scans/${esc(id)}/report.html" target="_blank">Open in new tab</a><a href="/api/scans/${esc(id)}/report.json" target="_blank">JSON</a></div></div>
    <iframe src="/api/scans/${esc(id)}/report.html" title="report"></iframe>`;
}

// ------------------------------------------------------------------ router
async function route() {
  const [, page, id] = (location.hash || "#/").split("/");
  const pages = { "": pageStory, expert: pageOverview, scans: pageScans, scan: pageScan, finding: pageFinding, fix: pageFix, run: pageRun, report: pageReport };
  document.body.classList.remove("story-mode");
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("on", (a.getAttribute("href") === "#/") === !page));
  try {
    await (pages[page] || pageStory)(id && decodeURIComponent(id));
    window.scrollTo(0, 0);
  } catch (e) {
    $app.innerHTML = `<p class="bad">${esc(e.message)}</p>`;
  }
}
window.addEventListener("hashchange", route);
route();
