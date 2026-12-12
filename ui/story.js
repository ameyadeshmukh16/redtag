/* RedTag guided story: one screen, five steps. Uses helpers from app.js (esc, money, api, pollJob).
   Every number shown comes from /api/story or job events, i.e. from the engine's own responses. */
"use strict";

let S = null;          // /api/story payload
let FRESH = false;     // after "Start over": ignore the last scan until a new one runs
const live = { feed: [], tiles: [], scanning: false, drafting: false, applying: false, checks: [] };

const plainSem = {
  threshold_basis: { pre_discount: "order-total offers are checked before item discounts come off",
    post_item_discounts: "order-total offers are checked after item discounts come off" },
  single_vs_across_calls: { same: "adding items one by one gives the same price as adding them at once",
    differs: "adding items one by one changes the price" },
  rounding: { exact: "money is not rounded mid-calculation" },
};
const titleOf = (code) => (S.scenario.promotions.find((p) => p.code === code) || {}).title || code;
const prodTitle = (h) => (S.scenario.catalogue.find((c) => c.handle === h) || {}).title || h;
const priceOf = (h) => (S.scenario.catalogue.find((c) => c.handle === h) || {}).price || 0;
const basketWords = (items) => Object.entries(items).map(([h, q]) => `${q} × ${prodTitle(h).toLowerCase()}`).join(" + ");
const units = (items) => Object.values(items).reduce((a, b) => a + b, 0);

function plainChange(c) {
  const t = `“${titleOf(c.promotion)}”`;
  if (c.op === "update_promotion_rule") {
    if (c.new_values) return `Raise the ${t} threshold to ${money(Number(c.new_values[0]))}`;
    if (c.new_attribute) return `Make ${t} check “${c.new_attribute}” instead of “${c.attribute}”`;
  }
  if (c.op === "set_promotion_status") return c.status === "active" ? `Turn ${t} back on` : `Switch off ${t}`;
  if (c.op === "add_promotion_rule") return `Add a condition to ${t}: ${c.rule.attribute} ${c.rule.operator} ${c.rule.values.join(", ")}`;
  if (c.op === "remove_promotion_rule") return `Remove the ${c.attribute} condition from ${t}`;
  if (c.op === "update_application_method") return `Change ${t}: ${Object.entries(c.fields).map(([k, v]) => `${k} = ${v}`).join(", ")}`;
  return changeSummary(c);
}

function setEnginePill(e) {
  const el = document.getElementById("engine-pill");
  el.className = "pill " + (e.online ? "ok" : "bad");
  el.textContent = e.online ? `Live on Medusa v${e.version}` : "Showing a recorded run";
  const banner = document.getElementById("banner");
  banner.hidden = e.online;
  if (!e.online) banner.textContent = "The store engine is not connected here, so this shows the last recorded run. Buttons that need Medusa are off.";
}

async function loadStory() {
  S = await api("/api/story");
  if (FRESH) S.scan = null;
  setEnginePill(S.engine);
}

// ------------------------------------------------------------------ derived state
function currentFinding() { return S.scan && S.scan.findings[0]; }
function latestFix() {
  const f = currentFinding();
  const xs = f ? S.scan.fixes.filter((x) => x.finding_id === f.id) : [];
  return xs[xs.length - 1];
}
function stage() {
  if (!S.scan) return 2;
  if (!currentFinding()) return 5;
  const x = latestFix();
  if (x && x.regression) return 5;
  return x ? 4 : 3;
}

// ------------------------------------------------------------------ render
async function pageStory() {
  document.body.classList.add("story-mode");
  await loadStory();
  renderStory();
}

function renderStory() {
  const st = stage(), on = S.engine.online;
  const steps = ["Your offers", "Test every basket", "The leak", "AI fix, engine proof", "Verdict"];
  const shown = (n) => n <= Math.max(st, 2) || (n === 5 && st === 5);
  $app.innerHTML = `<div class="story">
    <div class="hero"><h1>Is a promotion quietly losing you money?</h1>
      <p>RedTag's agent builds every basket a customer could put together, rings each one up on your live Medusa store,
      and shows you any order that sells at a loss. Its AI then suggests a fix, and Medusa has to prove it works.</p></div>
    <div class="steps">${steps.map((s, i) => {
      const n = i + 1, cls = n < st || (st === 5 && n === 5 && verdictKind() === "good") ? "done" : n === st ? "active" : shown(n) ? "" : "locked";
      return `<a class="step ${cls}" ${shown(n) ? `href="#s${n}"` : ""} onclick="${shown(n) ? `document.getElementById('s${n}').scrollIntoView({behavior:'smooth'});return false` : "return false"}"><b>${cls === "done" ? "✓" : n}</b>${s}</a>`;
    }).join("")}</div>
    ${secOffers()}
    ${secTest(on)}
    ${st >= 3 && currentFinding() ? secLeak() : ""}
    ${st >= 3 && currentFinding() ? secFix(on) : ""}
    ${st === 5 ? secVerdict(on) : ""}
  </div>`;
  wire();
}

// Re-render one section in place during a live job (no page rebuild, no entrance animation).
function patch(id) {
  const el = document.getElementById(id);
  if (!el) return renderStory();
  const on = S.engine.online;
  const html = { s2: () => secTest(on), s4: () => secFix(on) }[id]();
  const tmp = document.createElement("div");
  tmp.innerHTML = html;
  const fresh = tmp.firstElementChild;
  fresh.classList.add("still");
  el.replaceWith(fresh);
  wire();
}

function secOffers() {
  const sc = S.scenario;
  return `<section class="sec" id="s1"><div class="sec-k">Step 1</div><h2>Your offers</h2>
    <p class="lede">This ${sc.synthetic ? "demo store (synthetic data) " : "store "}sells one product and runs two automatic offers. Each looks fine on its own.</p>
    <div class="shelf">
      ${sc.catalogue.map((c) => `<div class="product"><div class="bottle"></div><div><b>${esc(c.title)}</b><span>${money(c.price)} each · costs you ${money(c.cost)}</span></div></div>`).join("")}
      ${sc.promotions.map((p) => `<div class="tagcard"><div class="t">${esc(p.title)}</div><div class="d">${esc(p.detail)}</div><div class="c">${esc(p.code)}</div></div>`).join("")}
    </div>
    <div class="intent"><div class="k">What you meant</div>${esc(sc.intent_note)}</div>
  </section>`;
}

function secTest(on) {
  const sc = S.scan;
  const b = S.scenario.bounds;
  const tiles = live.scanning ? live.tiles : sc ? sc.baskets.map(tileFromBasket) : [];
  const feed = live.scanning || live.feed.length ? live.feed : sc ? feedFromScan(sc) : [];
  const leaks = tiles.filter((t) => t.leak).length;
  const btn = live.scanning ? `<button class="cta" disabled>Testing on Medusa…</button>`
    : `<button class="cta ${sc ? "ghost" : ""}" id="scan" ${on ? "" : "disabled"}>${sc ? "Test again" : "Test every basket on Medusa"}</button>`;
  return `<section class="sec" id="s2"><div class="sec-k">Step 2</div><h2>Test every basket, live</h2>
    <p class="lede">Up to ${b.max_units_per_sku} of each product and ${b.max_total_units} items per order. Each basket is a real cart on Medusa, and RedTag reads the price Medusa charges.</p>
    <div class="testgrid">
      <div class="feed"><div class="who"><span class="avatar">RT</span>RedTag agent</div>
        <ul>${feed.map((l) => `<li class="${l.cls || ""}">${l.html}</li>`).join("") || `<li>Ready. I'll check how Medusa does its math, try your example orders, then ring up every basket.</li>`}
        ${live.scanning ? `<li class="typing">working</li>` : ""}</ul></div>
      <div>${tiles.length ? `<div class="tiles">${tiles.map(tileHtml).join("")}</div>` : `<div class="hint">Baskets appear here as they are rung up.</div>`}
        ${!live.scanning && sc ? `<div class="tally">${leaks ? `<b class="err">${leaks} of ${tiles.length} baskets sell at a loss.</b>` : `<b style="color:var(--green)">All ${tiles.length} baskets are fine.</b>`} <span class="hint">${tiles.length - leaks} behave as you intended · ${esc(sc.duration_s)} s on Medusa v${esc(sc.engine_version)}</span></div>` : ""}</div>
    </div>
    <div class="actions">${btn}${sc && !live.scanning ? `<a class="hint" href="#/scan/${esc(sc.id)}">Expert view of this scan →</a>` : ""}</div>
  </section>`;
}

function tileFromBasket(x) {
  return { items: x.items, done: true, leak: x.status === "finding_candidate", paid: x.engine_paid, should: x.intended_paid,
    loss: x.engine_contribution < 0 ? -x.engine_contribution : 0, status: x.status, discounts: x.discounts };
}
function tileHtml(t) {
  if (!t.done) return `<div class="tile pending"><div class="n">…</div><div class="pay"></div></div>`;
  const buyget = new Set(S.scenario.promotions.filter((p) => p.type === "buyget").map((p) => p.code));
  const freeValue = Object.entries(t.discounts || {}).filter(([c]) => buyget.has(c)).reduce((a, [, v]) => a + v, 0);
  const n = units(t.items), free = Math.round(freeValue / (priceOf(Object.keys(t.items)[0]) || 1)) || 0;
  const bottles = Array.from({ length: n }, (_, i) => `<i class="${i >= n - free ? "free" : ""}"></i>`).join("");
  return `<div class="tile ${t.leak ? "leak" : "ok"}">${t.leak ? `<span class="pricetag">−${money(t.loss)}</span>` : ""}
    <div class="n">${esc(basketWords(t.items))}</div><div class="bottles">${bottles}</div>
    <div class="pay">pays ${money(t.paid)}</div>
    <div class="state">${t.leak ? `should pay ${money(t.should)}` : t.status === "cleared" ? "✓ as intended" : esc(t.status.replace(/_/g, " "))}</div></div>`;
}

function feedFromScan(sc) {
  const out = [{ html: `Connected to your store on Medusa v${esc(sc.engine_version)} and read ${S.scenario.promotions.length} live offers.` }];
  const sem = Object.entries(sc.semantics || {}).map(([k, v]) => (plainSem[k] || {})[v]).filter(Boolean);
  if (sem.length) out.push({ html: `Learned how Medusa does the math: ${esc(sem[0])}.` });
  const kg = sc.known_good_baseline || [];
  if (kg.length) { const ok = kg.filter((x) => x.passed).length; out.push({ html: `Tried your ${kg.length} example orders: ${ok} get the discount you meant${ok < kg.length ? `, <b>${kg.length - ok} do not</b>` : ""}.`, cls: ok < kg.length ? "hit" : "good" }); }
  out.push({ html: `Rang up ${sc.baskets.length} baskets on Medusa.` });
  sc.findings.forEach((f) => out.push({ html: `Leak: ${esc(basketWords(f.basket))} pays ${money(f.engine_receipt.total)}, you lose ${money(f.confirmed_loss)}. Replayed it: same result.`, cls: "hit" }));
  out.push({ html: sc.findings.length ? `Done in ${esc(sc.duration_s)} s. ${sc.findings.length} leaking basket confirmed.` : `Done in ${esc(sc.duration_s)} s. No leaks within these limits.`, cls: sc.findings.length ? "hit" : "good" });
  return out;
}

function receiptHtml(title, items, lines, total, margin, wrong) {
  return `<div class="receipt-slip ${wrong ? "wrong" : ""}"><h4>${esc(title)}</h4>
    ${Object.entries(items).map(([h, q]) => `<div class="ln"><span>${q} × ${esc(prodTitle(h))}</span><span>${money(q * priceOf(h))}</span></div>`).join("")}
    ${lines.map((l) => `<div class="ln ${l.bad ? "bad" : ""}"><span>${esc(l.label)}</span><span>${money(-l.amount)}</span></div>`).join("")}
    <hr><div class="ln tot"><span>TOTAL</span><span>${money(total)}</span></div>
    <div class="ln" style="margin-top:6px"><span>Your margin</span><span class="${margin < 0 ? "err" : ""}">${money(margin)}</span></div></div>`;
}

function secLeak() {
  const f = currentFinding(), ex = f.explain;
  const engLines = {};
  f.engine_receipt.adjustments.forEach((a) => (engLines[a.code] = (engLines[a.code] || 0) + a.amount));
  const unexpected = new Set(f.unexpected_promotions || []);
  const intended = f.intended_receipt || { discounts: {}, total: null };
  return `<section class="sec" id="s3"><div class="sec-k">Step 3</div><h2>The leak</h2>
    <p class="bigline">${esc(ex.headline)}</p><p class="impact">${esc(ex.impact)}</p>
    <div class="receipts">
      ${receiptHtml("What you meant", f.basket, Object.entries(intended.discounts || {}).map(([c, v]) => ({ label: titleOf(c), amount: v })), intended.total, f.intended_contribution?.contribution, false)}
      ${receiptHtml(`What Medusa charged`, f.basket, Object.entries(engLines).map(([c, v]) => ({ label: titleOf(c), amount: v, bad: unexpected.has(c) })), f.engine_receipt.total, f.engine_contribution.contribution, true)}
    </div>
    <div class="why"><b>Why it happens</b>${esc(ex.why)}</div>
    <details class="evidence"><summary>Show evidence</summary><div class="box">
      Confirmed on Medusa v${esc(f.engine_version)}: the basket was rung up and then replayed with the same result
      (${f.run_ids.map((r, i) => `<a href="#/run/${esc(r)}">${i ? "replay" : "original"} run ${esc(r)}</a>`).join(", ")}).
      Margin = amount paid − cost of goods (${money(f.engine_contribution.cost_of_goods)}) − cost of free goods (${money(f.engine_contribution.cost_of_free_goods)}).
      Confirmed loss on this basket ${money(f.confirmed_loss)}; it pays ${money(f.shortfall_vs_intent)} less than you meant (separate numbers, not added).
      <a href="#/finding/${esc(f.id)}">Expert view →</a></div></details>
  </section>`;
}

function secFix(on) {
  const x = latestFix(), f = currentFinding();
  let body;
  if (live.drafting) {
    body = `<div class="agentcard"><span class="badge">RedTag AI</span><div class="idea typing">Reading the leak and how Medusa does the math, looking for the smallest change</div>
      <div class="because">Free model via OpenRouter, so this can take up to a minute.</div></div>`;
  } else if (!x || x.status === "rejected" || x.status === "invalid" || (x.regression && x.status !== "fixed")) {
    const last = x && x.status !== "rejected" ? `<p class="hint">Last try: “${esc(x.changeset.changes.map(plainChange).join("; "))}” did not pass. Ask again or pick a ready-made change.</p>` : "";
    body = `${last}<div class="actions" style="margin-top:0"><button class="cta red" id="draft" ${on ? "" : "disabled"}>Ask RedTag's AI for a fix</button>
      <span class="hint">or try a ready-made change:</span>
      <button class="ghost preset" data-k="threshold" ${on ? "" : "disabled"}>Raise the threshold to ₹2,000</button>
      <button class="ghost preset" data-k="off" ${on ? "" : "disabled"}>Switch the ₹300 offer off</button></div>`;
  } else {
    const pr = x.prediction;
    body = `<div class="agentcard"><span class="badge">${x.source === "llm" ? "RedTag AI suggests" : "Your change"}</span>
      <div class="idea">${esc(x.changeset.changes.map(plainChange).join("; "))}</div>
      ${x.changeset.explanation ? `<div class="because">“${esc(x.changeset.explanation)}”</div>` : ""}
      ${pr ? `<div class="selfcheck">RedTag's own model predicts (not engine evidence):
        <span>${pr.finding_blocked ? "✓" : "✗"} stops the leak</span><span>${pr.known_good_preserved ? "✓" : "✗"} keeps your example orders</span></div>` : ""}
      ${x.status === "drafted" && !live.applying ? `<div class="approve"><input id="by" placeholder="Your name" value="${esc(localStorage.getItem("redtag_by") || "")}">
        <button class="cta" id="approve" ${on ? "" : "disabled"}>Approve &amp; prove it on Medusa</button>
        <button class="ghost" id="reject">Reject</button><span class="hint">Nothing changes on your store until you approve.</span></div>` : ""}
      ${x.approval && x.approval.decision === "approve" ? `<div class="hint" style="margin-top:10px">Approved by <b>${esc(x.approval.by)}</b></div>` : ""}
      ${x.status === "approved" && !live.applying ? `<div class="actions"><button class="cta" id="apply" ${on ? "" : "disabled"}>Prove it on Medusa</button></div>` : ""}
    </div>`;
  }
  const checks = live.applying || live.checks.length ? live.checks : x && x.regression ? checksFromRegression(x) : [];
  return `<section class="sec" id="s4"><div class="sec-k">Step 4</div><h2>AI suggests, Medusa proves</h2>
    <p class="lede">The AI only suggests. You approve. Then RedTag applies the change on Medusa and rings up every basket again, so the store engine decides whether it worked.</p>
    ${body}
    ${checks.length ? `<ul class="checks">${checks.map((c) => `<li><span class="ic ${c.ic}">${{ y: "✓", n: "✗", w: "!", p: "…" }[c.ic]}</span><div>${c.html}${c.sub ? `<small>${c.sub}</small>` : ""}</div></li>`).join("")}</ul>` : ""}
    ${x && f ? `<div class="actions"><a class="hint" href="#/fix/${esc(x.id)}">Expert view of this fix →</a></div>` : ""}
  </section>`;
}

function checksFromEvent(stage, i) {
  if (stage === "apply") return { ic: "y", html: "Change applied on Medusa", sub: i.baseline_restored ? "store first returned to the scanned setup" : "" };
  if (stage === "regress_failing") {
    const ok = i.results.every((r) => r.pass), r = i.results[0] || {};
    return { ic: ok ? "y" : "n", html: ok ? `The leaking basket now pays ${money(r.after_total)}, no loss` : `The leaking basket still loses money (pays ${money(r.after_total)})` };
  }
  if (stage === "regress_known_good") {
    const ok = i.results.filter((r) => r.passed).length;
    return { ic: ok === i.results.length ? "y" : "n", html: ok === i.results.length ? `Your ${ok} example orders still get the discount you meant` : `${i.results.length - ok} of your example orders lose a discount you meant` };
  }
  if (stage === "regress_bounds") {
    const bad = i.below_floor.length, less = i.gives_less_than_intended.length;
    return { ic: bad ? "n" : less ? "w" : "y", html: bad ? `${bad} basket(s) within limits still sell at a loss` : `All ${i.baskets} baskets rung up again: none sell at a loss`,
      sub: less ? `${less} basket(s) now get less discount than you meant` : "" };
  }
  return null;
}
function checksFromRegression(x) {
  const rg = x.regression, b = rg.bounds || {};
  return [
    checksFromEvent("apply", {}),
    checksFromEvent("regress_failing", { results: rg.failing.map((r) => ({ pass: r.pass, after_total: r.after_total })) }),
    checksFromEvent("regress_known_good", { results: rg.known_good }),
    checksFromEvent("regress_bounds", { baskets: b.baskets, below_floor: b.below_floor || [], gives_less_than_intended: b.gives_less_than_intended || [] }),
    ...(x.rolled_back ? [{ ic: "w", html: "Medusa was put back the way it was", sub: "the change did not pass, so RedTag rolled it back" }] : []),
  ];
}

function verdictKind() {
  if (!S.scan) return null;
  if (!currentFinding()) return "good";
  const x = latestFix();
  return x && x.status === "fixed" ? "good" : x && x.status === "candidate_change" ? "mid" : "bad";
}

function secVerdict(on) {
  const k = verdictKind(), x = latestFix(), sc = S.scan, b = S.scenario.bounds;
  const msg = {
    good: currentFinding() ? ["No leaks left within the tested limits.", `Medusa v${sc.engine_version} rang up every basket again with the change in place. Nothing sells at a loss, and your example orders keep the discounts you meant.`]
      : ["No leaks found within the tested limits.", `Every basket rung up on Medusa v${sc.engine_version} behaves as you meant.`],
    mid: ["Candidate change: the leak is blocked.", "There was no declared intent to check it against, so treat it as a candidate change."],
    bad: x && x.status === "exploit_blocked_intent_regression_failed"
      ? ["Exploit blocked; business intent regression failed.", "The change stops the leak, but it also takes away a discount you meant to give. Medusa was put back the way it was. Try another fix."]
      : ["That change did not stop the leak.", "Medusa still sells the basket at a loss, so the change was rolled back. Try another fix."],
  }[k];
  const warn = (x && x.warnings) || [];
  return `<section class="sec" id="s5"><div class="sec-k">Step 5</div><h2>Verdict</h2>
    <div class="verdict ${k}"><h3>${esc(msg[0])}</h3><p>${esc(msg[1])}</p></div>
    ${warn.map((w) => `<p class="hint" style="color:var(--amber)">Note: ${esc(w)}</p>`).join("")}
    <div class="cols">
      <div><h4>Checked</h4><div class="chips"><span class="chip">Every basket up to ${b.max_units_per_sku} per product, ${b.max_total_units} per order</span>
        <span class="chip">Your ${S.scenario.known_good.length} example orders</span><span class="chip">How Medusa applies offers together</span><span class="chip">Each result replayed on Medusa</span></div></div>
      <div><h4>Not covered in this scan</h4><div class="chips">${S.scenario.not_checked.map((n) => `<span class="chip no">${esc(n)}</span>`).join("")}</div></div>
    </div>
    <div class="actions"><a class="btn cta" style="color:#fff" href="/api/scans/${esc(sc.id)}/report.html" target="_blank">Open the full report</a>
      ${k === "bad" ? `<button class="ghost" id="retry">Try another fix</button>` : ""}
      <button class="ghost" id="restart" ${on ? "" : "disabled"}>Start over</button>
      <a class="hint" href="#/scan/${esc(sc.id)}">Expert view →</a></div>
  </section>`;
}

// ------------------------------------------------------------------ actions
function wire() {
  const $ = (id) => document.getElementById(id);
  if ($("scan")) $("scan").onclick = runStoryScan;
  if ($("draft")) $("draft").onclick = () => draftFix({ mode: "llm" });
  document.querySelectorAll(".preset").forEach((b) => (b.onclick = () => draftFix({ mode: "manual", changeset: presetChange(b.dataset.k) })));
  if ($("approve")) $("approve").onclick = () => approveAndApply();
  if ($("reject")) $("reject").onclick = () => decideFix("reject").then(refresh);
  if ($("apply")) $("apply").onclick = () => applyFix();
  if ($("retry")) $("retry").onclick = () => { S.scan.fixes.push({ finding_id: currentFinding().id, status: "rejected", changeset: { changes: [] } }); renderStory(); $("s4").scrollIntoView({ behavior: "smooth" }); };
  if ($("restart")) $("restart").onclick = startOver;
}

async function refresh(scrollTo) {
  await loadStory();
  renderStory();
  if (scrollTo) document.getElementById(scrollTo)?.scrollIntoView({ behavior: "smooth", block: "start" });
}
const fail = (where, e) => { const el = document.getElementById(where); el && el.insertAdjacentHTML("beforeend", `<p class="err">${esc(e.message)}</p>`); };

async function runStoryScan() {
  FRESH = false;
  Object.assign(live, { scanning: true, feed: [], tiles: [], checks: [] });
  S.scan = null; renderStory();
  const push = (l) => live.feed.push(l);
  try {
    const { job_id } = await api("/api/scans", { method: "POST" });
    await pollJob(job_id, (j) => {
      for (const ev of j.events) {
        const i = ev.info;
        if (ev.stage === "import") push({ html: `Connected to your store on Medusa v${esc(i.engine.version)} and read ${S.scenario.promotions.length} live offers.` });
        if (ev.stage === "probe") { const s = Object.entries(i.semantics).map(([k, v]) => (plainSem[k] || {})[v]).filter(Boolean); push({ html: `Learned how Medusa does the math: ${esc(s[0] || "probes done")}.` }); }
        if (ev.stage === "baseline") { const ok = i.known_good.filter((x) => x.passed).length, n = i.known_good.length; push({ html: `Tried your ${n} example orders: ${ok} get the discount you meant${ok < n ? `, <b>${n - ok} do not</b>` : ""}.`, cls: ok < n ? "hit" : "good" }); }
        if (ev.stage === "search") { push({ html: `Built every basket within your limits: ${i.candidates} baskets. Ringing them up now.` }); live.tiles = Array.from({ length: i.candidates }, () => ({ done: false })); }
        if (ev.stage === "basket") {
          const t = tileFromBasket(i), k = live.tiles.findIndex((x) => !x.done);
          if (k >= 0) live.tiles[k] = t; else live.tiles.push(t);
          if (t.leak) push({ html: `Leak: ${esc(basketWords(t.items))} pays ${money(t.paid)}, you lose ${money(t.loss)}.`, cls: "hit" });
        }
        if (ev.stage === "finding") push({ html: `Replayed the leaking basket on Medusa: same result. Confirmed.`, cls: "hit" });
        if (ev.stage === "done") push({ html: `Done in ${esc(i.summary.duration_s)} s.`, cls: i.summary.confirmed_findings ? "hit" : "good" });
      }
      if (j.status === "error") push({ html: esc(j.error), cls: "hit" });
      patch("s2");
    });
  } catch (e) { push({ html: esc(e.message), cls: "hit" }); }
  live.scanning = false; live.feed = [];
  await refresh(stage() >= 3 ? "s3" : null);
}

function presetChange(k) {
  const code = (currentFinding().unexpected_promotions || [])[0];
  return k === "off"
    ? { changes: [{ op: "set_promotion_status", promotion: code, status: "inactive" }], explanation: "Switch the order-total offer off." }
    : { changes: [{ op: "update_promotion_rule", promotion: code, attribute: "subtotal", new_values: ["2000"] }],
        explanation: "Medusa checks the threshold before the free item comes off, so raise it until a basket that only spends ₹1,000 after the free item no longer qualifies." };
}

async function draftFix(body) {
  const f = currentFinding();
  live.checks = [];
  try {
    if (body.mode === "llm") {
      live.drafting = true; renderStory(); document.getElementById("s4").scrollIntoView({ behavior: "smooth" });
      const { job_id } = await api(`/api/findings/${f.id}/fixes`, { method: "POST", body: JSON.stringify(body) });
      const j = await pollJob(job_id, () => {});
      if (j.status === "error") throw new Error("The AI could not draft a fix: " + j.error);
    } else {
      await api(`/api/findings/${f.id}/fixes`, { method: "POST", body: JSON.stringify(body) });
    }
    live.drafting = false; await refresh("s4");
  } catch (e) { live.drafting = false; renderStory(); fail("s4", e); }
}

async function decideFix(decision) {
  const by = (document.getElementById("by")?.value || "").trim();
  if (!by) throw new Error("Type your name to approve.");
  localStorage.setItem("redtag_by", by);
  await api(`/api/fixes/${latestFix().id}/decision`, { method: "POST", body: JSON.stringify({ decision, by }) });
}

async function approveAndApply() {
  try { await decideFix("approve"); } catch (e) { return fail("s4", e); }
  await loadStory(); await applyFix();
}

async function applyFix() {
  const x = latestFix();
  Object.assign(live, { applying: true, checks: [{ ic: "p", html: "Applying the change on Medusa…" }] });
  renderStory();
  try {
    const { job_id } = await api(`/api/fixes/${x.id}/apply`, { method: "POST" });
    await pollJob(job_id, (j) => {
      for (const ev of j.events) {
        const c = checksFromEvent(ev.stage, ev.info);
        if (!c) continue;
        live.checks = live.checks.filter((y) => y.ic !== "p");
        live.checks.push(c, { ic: "p", html: ev.stage === "regress_bounds" ? "Reading the verdict…" : "Ringing up baskets again on Medusa…" });
      }
      if (j.status === "error") live.checks.push({ ic: "n", html: esc(j.error) });
      patch("s4");
    });
  } catch (e) { live.checks.push({ ic: "n", html: esc(e.message) }); }
  live.applying = false; live.checks = [];
  await refresh("s5");
}

async function startOver() {
  const btn = document.getElementById("restart");
  btn.disabled = true; btn.textContent = "Putting the store back…";
  try {
    const { job_id } = await api("/api/engine/reset", { method: "POST" });
    const j = await pollJob(job_id, () => {});
    if (j.status === "error") throw new Error(j.error);
    FRESH = true; await refresh();
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch (e) { fail("s5", e); btn.disabled = false; btn.textContent = "Start over"; }
}
