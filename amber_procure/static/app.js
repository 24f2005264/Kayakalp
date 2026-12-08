"use strict";
/* Amber Procure web app: renders a PackageReview, runs new reviews, opens cited sources. */

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (x) => (x == null ? "–" : "$" + Math.round(x).toLocaleString("en-US"));
const kmoney = (x) => (x == null ? "–" : "$" + (x / 1000).toLocaleString("en-US", { maximumFractionDigits: 1 }) + "k");
const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
const ICON = {
  check: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M3 8.5l3.2 3L13 4.5"/></svg>',
  x: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M4 4l8 8M12 4l-8 8"/></svg>',
  warn: '<svg viewBox="0 0 16 16" fill="currentColor"><path d="M8 1.5 15 14H1z"/><path d="M8 6v4M8 11.6v.4" stroke="#fff" stroke-width="1.6"/></svg>',
  user: '<svg viewBox="0 0 16 16" fill="currentColor"><circle cx="8" cy="5" r="3"/><path d="M2 15c0-3.3 2.7-5 6-5s6 1.7 6 5z"/></svg>',
};

const STATUS = {
  complies: ["b-good", "check", "Complies"], deviates: ["b-bad", "x", "Deviates"],
  missing: ["b-warn", "warn", "Missing"], needs_review: ["b-info", "user", "Needs review"],
  included: ["b-good", "check", "Included"], excluded: ["b-bad", "x", "Excluded"],
  not_mentioned: ["b-warn", "warn", "Not mentioned"], qualified: ["b-warn", "warn", "Qualified"],
  approve: ["b-good", "check", "Approve"], approve_as_noted: ["b-warn", "warn", "Approve as noted"],
  revise_and_resubmit: ["b-bad", "x", "Revise & resubmit"], human_review_required: ["b-info", "user", "Person decides"],
  award: ["b-good", "check", "Award"], award_with_conditions: ["b-warn", "warn", "Award with conditions"],
};
const badge = (k, text) => { const [c, i, l] = STATUS[k] || ["b-mute", "warn", k]; return `<span class="badge ${c}">${ICON[i]}${esc(text || l)}</span>`; };

let DATA = null;            // /api/report payload
let UI = { vendor: 0, filter: "issues", q: "" };

/* ---------------------------------------------------------------- sources */
function src(ref) {
  if (!ref) return '<span class="muted">–</span>';
  const ok = ref.verified;
  return `<button class="src ${ok ? "" : "bad"}" data-doc="${esc(ref.doc_id)}" data-line="${ref.line}" data-quote="${esc(ref.quote)}" data-ok="${ok ? 1 : 0}" title="Open the source document">
    <span class="src-top"><span class="${ok ? "ok" : "no"}">${ok ? "✓ verified" : "✗ not found"}</span><span class="src-loc">${esc(ref.doc_id)}${ref.page ? " p" + ref.page : ""} · L${ref.line}</span></span><q>${esc(ref.quote)}</q></button>`;
}
function allRefs(obj, acc = []) {
  if (Array.isArray(obj)) obj.forEach((x) => allRefs(x, acc));
  else if (obj && typeof obj === "object") {
    if ("quote" in obj && "verified" in obj && "doc_id" in obj) acc.push(obj);
    Object.values(obj).forEach((v) => allRefs(v, acc));
  }
  return acc;
}

async function openDoc(doc, line, quote, ok) {
  const ov = $("#docOverlay");
  $("#docTitle").textContent = doc;
  $("#docPath").textContent = "Loading…";
  $("#docBody").innerHTML = "";
  ov.hidden = false;
  const res = await fetch(`/api/doc?id=${encodeURIComponent(doc)}`);
  if (!res.ok) { $("#docPath").textContent = "This document is not available on the server."; return; }
  const d = await res.json();
  $("#docPath").textContent = d.path;
  const v = $("#docVerdict");
  v.className = "doc-verdict " + (ok ? "ok" : "no");
  v.textContent = ok ? `✓ Quote found in this document at line ${line}. Checked in code, not by the model.`
    : "✗ This quote was NOT found in the document. The finding was downgraded and sent to a person.";
  const norm = (s) => s.toLowerCase().replace(/[*`#|_>]+/g, " ").replace(/\s+/g, " ").trim();
  const nq = norm(quote);
  $("#docBody").innerHTML = d.lines.map((t, i) => {
    const n = i + 1;
    const hit = ok && n >= line && n <= line + 2 && (n === line || norm(d.lines.slice(line - 1, n).join(" ")).includes(nq) && !norm(d.lines.slice(line - 1, n - 1).join(" ")).includes(nq));
    let body = esc(t);
    if (hit) {
      const at = t.toLowerCase().indexOf(quote.toLowerCase());
      if (at >= 0) body = esc(t.slice(0, at)) + "<mark>" + esc(t.slice(at, at + quote.length)) + "</mark>" + esc(t.slice(at + quote.length));
    }
    return `<div class="ln ${hit ? "hit" : ""}" ${n === line ? 'id="hitline"' : ""}><b>${n}</b><span>${body || " "}</span></div>`;
  }).join("");
  const h = $("#hitline");
  if (h && ok) h.scrollIntoView({ block: "center" });
}

/* ---------------------------------------------------------------- helpers */
function riskLevel(r) {
  if (/^Lead time|^Compliance|^Line items|^No total/.test(r)) return ["b-bad", "HIGH"];
  if (/^Unpriced|^No submittal|^Bid states no/.test(r)) return ["b-warn", "MED"];
  return ["b-mute", "NOTE"];
}
const compFor = (vendor) => {
  const k = (s) => (s.toLowerCase().match(/[a-z0-9]+/g) || []).filter((w) => !["the", "co", "inc", "llc", "ltd"].includes(w))[0];
  return (DATA.report.compliance || []).find((c) => k(c.vendor) === k(vendor));
};

/* ---------------------------------------------------------------- render */
function render() {
  const p = DATA.report, lev = p.leveling, rec = lev.recommendation;
  const sim = DATA.mode === "simulated";
  $("#simBanner").hidden = !sim;
  const chip = $("#modeChip");
  chip.className = "chip " + (sim ? "sim" : "live");
  const other = DATA.available.find((m) => m !== DATA.mode);
  chip.textContent = (sim ? "Showing: simulated run" : "Showing: live run on Claude") + (other ? `  ·  switch to ${other} ⇄` : "");
  chip.onclick = other ? () => { history.replaceState(null, "", `?mode=${other}`); load(other); } : null;
  chip.title = other ? `Show the saved ${other} run` : "";
  $("#btnLive").disabled = !DATA.has_key;
  $("#btnLive").title = DATA.has_key ? "Runs the full review on Claude (~$0.70, ~3–4 min)" : "Add ANTHROPIC_API_KEY to .env and restart";

  const reqTotal = p.compliance[0]?.summary.total ?? 0;
  const saved = new Date(DATA.saved_at * 1000);
  // Older saved runs lack these fields: read them from the schedule text instead.
  const sched = lev.leveled.flatMap((x) => x.risks).concat(rec.reasons).join(" ");
  const reqBy = lev.required_by || (sched.match(/(?:before|date) (\d{4}-\d\d-\d\d)/) || [])[1];
  const wk = lev.weeks_available ?? (sched.match(/the ([\d.]+) wk available/) || [])[1];
  $("#context").innerHTML = `<div class="pkg">${esc(lev.package)}</div>
    <span>Required on site <b>${esc(reqBy || "–")}</b></span>
    ${wk != null ? `<span><b>${wk} wk</b> left to manufacture after 3 wk submittal approval</span>` : ""}
    <span><b>${p.compliance.length}</b> submittals · <b>${lev.bids.length}</b> bids · <b>${reqTotal}</b> spec requirements</span>
    <span>Run saved ${saved.toLocaleString()}</span>`;

  // decision
  const best = lev.leveled.find((x) => x.vendor === rec.vendor) || lev.leveled[0];
  const cheapest = [...lev.leveled].filter((x) => x.leveled_total_usd != null).sort((a, b) => a.leveled_total_usd - b.leveled_total_usd)[0];
  $("#decision").innerHTML = `<div class="eyebrow">Recommendation</div>
    <div class="vendor">${esc(rec.vendor || "A person must decide")}</div>
    <div class="meta">${badge(rec.decision)}
      ${best ? `<span class="badge b-mute num">Leveled ${money(best.leveled_total_usd)}</span>` : ""}
      ${best?.meets_required_date ? `<span class="badge b-good">${ICON.check}On time · ${esc(best.lead_time_weeks)} wk</span>` : ""}
      <span class="badge b-mute">Confidence ${Math.round(rec.confidence * 100)}%</span></div>
    <ul>${rec.reasons.slice(1).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    ${rec.conditions.length ? `<div class="eyebrow cond-title">Resolve before award (${rec.conditions.length})</div>
      <ul class="conds">${rec.conditions.map((c) => `<li>${esc(c.replace(/^Compliance \(([^)]*)\): /, "$1: ").replace(/^Qualification: /, ""))}</li>`).join("")}</ul>` : ""}
    <div class="muted" style="margin-top:12px;font-size:12px">${esc(rec.reasons[0] || "")}</div>`;

  // trust
  const refs = allRefs(p);
  const ok = refs.filter((r) => r.verified).length;
  const runs = [...p.compliance.map((c) => c.run), lev.run];
  const calls = runs.reduce((a, r) => a + r.llm_calls, 0);
  const flagged = p.compliance.reduce((a, c) => a + c.summary.flagged_for_person, 0);
  const model = runs[0]?.model || "–";
  $("#trust").innerHTML = `<div class="trust-top">
      <div class="ring" style="--p:${pct(ok, refs.length)}"><div><div><b>${pct(ok, refs.length)}%</b><br><span>verified</span></div></div></div>
      <div><div class="eyebrow">Source integrity</div><h3>${ok} of ${refs.length} citations found in the source files</h3>
      <p>Every quote is checked against the document in code. A quote that can't be found loses confidence and goes to a person.</p></div></div>
    <div class="kpis">
      <div class="kpi"><b>${flagged}</b><span>flagged for a person</span></div>
      <div class="kpi"><b>${refs.length - ok}</b><span>unverified quotes</span></div>
      <div class="kpi"><b>${calls}</b><span>model calls</span></div>
      <div class="kpi"><b class="num">${sim ? "–" : "$" + p.total_cost_usd.toFixed(2)}</b><span>cost of this run</span></div>
      <div class="kpi"><b class="num">${sim ? "–" : Math.round(p.total_seconds) + " s"}</b><span>run time</span></div>
      <div class="kpi"><b style="font-size:13px">${esc(model)}</b><span>model</span></div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">What was checked</div><ul class="risk-list">
      <li><span class="sev badge b-good">${p.compliance.reduce((a, c) => a + c.findings.length, 0)}</span><span>requirement checks across ${p.compliance.length} submittals, each citing spec and submittal lines</span></li>
      <li><span class="sev badge b-good">${lev.scope_matrix.reduce((a, r) => a + r.cells.length, 0)}</span><span>scope cells leveled across ${lev.bids.length} bids, gaps priced only from real bid prices</span></li>
      <li><span class="sev badge b-good">${lev.bids.reduce((a, b) => a + b.exclusions.length + b.qualifications.length, 0)}</span><span>exclusions and qualifications pulled out of the bids</span></li></ul></div>`;

  // pipeline
  const dev = p.compliance.reduce((a, c) => a + c.summary.deviates, 0);
  const mis = p.compliance.reduce((a, c) => a + c.summary.missing, 0);
  const plugs = lev.leveled.reduce((a, x) => a + x.plugs_usd, 0);
  $("#pipeline").innerHTML = [
    ["1 · Read spec", "Requirement extraction", `${reqTotal} testable requirements, each with its spec line`],
    ["2 · Check submittals", "Compliance specialist", `${p.compliance.length} submittals · ${dev} deviations · ${mis} missing`],
    ["3 · Level bids", "Bid leveling specialist", `${lev.bids.length} bids · ${lev.scope_matrix.length} scope items · ${kmoney(plugs)} in gap costs`],
    ["4 · Decide", "Fixed, stated rule", STATUS[rec.decision]?.[2] + (rec.vendor ? " → " + rec.vendor : "")],
  ].map(([n, t, d]) => `<div class="stage"><div class="n">${esc(n)}</div><div class="t">${esc(t)}</div><div class="d">${esc(d)}</div></div>`).join("");

  renderOverview(); renderLeveling(); renderCompliance(); renderAudit(); renderApi();
}

function renderOverview() {
  const lev = DATA.report.leveling;
  const rows = lev.leveled;
  const max = Math.max(...rows.map((r) => r.leveled_total_usd || r.base_total_usd || 0));
  const step = max > 600000 ? 200000 : max > 200000 ? 100000 : 50000;
  const top = Math.ceil((max * 1.04) / step) * step;
  const ticks = []; for (let t = 0; t <= top; t += step) ticks.push(t);
  const gridAll = `<div class="bar-grid">${ticks.map((t) => `<i style="left:${(t / top) * 100}%"></i><em style="left:${(t / top) * 100}%">${kmoney(t)}</em>`).join("")}</div>`;
  const gridNoLabels = gridAll.replace(/<em[^>]*>[^<]*<\/em>/g, "");
  const bars = rows.map((r, ri) => {
    const grid = ri === rows.length - 1 ? gridAll : gridNoLabels;
    const base = r.base_total_usd || 0, plug = r.plugs_usd || 0;
    const plugItems = lev.scope_matrix.flatMap((row) => row.cells.filter((c) => c.vendor === r.vendor && c.plug_usd).map((c) => `${row.scope_item.name}: ${money(c.plug_usd)}`));
    return `<div class="bar-row">
      <div class="bar-label"><b>#${r.rank} ${esc(r.vendor)}</b><span>${r.meets_required_date === true ? "✓ on time" : r.meets_required_date === false ? "✗ late" : "lead time unknown"} · ${esc(r.lead_time_weeks || "–")} wk</span></div>
      <div class="bar-track">${grid}<div class="bar-fill" style="left:0;width:${((base + plug) / top) * 100}%">
        <div class="seg base ${plug ? "" : "only"}" style="flex:${base}" data-tip="<b>${esc(r.vendor)}</b>Bid price ${money(base)}"></div>
        ${plug ? `<div class="seg plug" style="flex:${plug}" data-tip="<b>Gap costs ${money(plug)}</b>${esc(plugItems.join("<br>")).replace(/&lt;br&gt;/g, "<br>")}"></div>` : ""}
      </div></div>
      <div class="bar-total num">${money(r.leveled_total_usd)}<span>${r.unpriced_gaps.length ? r.unpriced_gaps.length + " unpriced gap(s)" : "fully leveled"}</span></div></div>`;
  }).join("");

  const cards = rows.map((r, i) => {
    const c = compFor(r.vendor);
    const s = c?.summary;
    const stack = s ? `<div class="stack" title="${s.complies} comply · ${s.deviates} deviate · ${s.missing} missing · ${s.needs_review} review">
        <i style="flex:${s.complies};background:#12b76a"></i><i style="flex:${s.deviates};background:#f04438"></i><i style="flex:${s.missing};background:#fdb022"></i><i style="flex:${s.needs_review};background:#2e90fa"></i></div>
        <div class="muted" style="font-size:12px">${s.complies}/${s.total} comply · ${s.deviates} deviate · ${s.missing} missing · ${s.needs_review} review</div>`
      : `<div class="stack"></div><div class="muted" style="font-size:12px">No submittal reviewed: compliance unknown</div>`;
    return `<div class="vcard ${i === 0 && DATA.report.leveling.recommendation.vendor ? "top" : ""}">
      <div class="vhead"><div style="display:flex;gap:10px;align-items:center"><div class="rank">${r.rank}</div><div><div class="vname">${esc(r.vendor)}</div>
        <div class="muted" style="font-size:12px">${c ? badge(c.summary.recommended_action) : badge("not_mentioned", "Submittal not reviewed")}</div></div></div>
        ${r.meets_required_date === true ? badge("complies", "On time") : r.meets_required_date === false ? badge("deviates", "Late") : ""}</div>
      <div class="vstats">
        <div><span>Bid price</span><b class="num">${money(r.base_total_usd)}</b></div>
        <div><span>Leveled total</span><b class="num">${money(r.leveled_total_usd)}</b></div>
        <div><span>Lead time</span><b>${esc(r.lead_time_weeks || "–")} wk</b></div>
        <div><span>Gap costs added</span><b class="num">${money(r.plugs_usd)}</b></div></div>
      <div><div class="eyebrow" style="margin-bottom:6px">Spec compliance</div>${stack}</div>
      <div><div class="eyebrow" style="margin-bottom:4px">Risks (${r.risks.length})</div><ul class="risk-list">
        ${r.risks.slice(0, 5).map((x) => { const [cl, t] = riskLevel(x); return `<li><span class="sev badge ${cl}">${t}</span><span>${esc(x)}</span></li>`; }).join("")}
        ${r.risks.length > 5 ? `<li class="muted">+ ${r.risks.length - 5} more in Bid leveling</li>` : ""}</ul></div></div>`;
  }).join("");

  $("#tab-overview").innerHTML = `<div class="card">
      <div class="section-head"><div><h2>Leveled bid comparison</h2><p>Each bid's own price plus the cost of what it leaves out, priced only from other bidders' real line items or the bidder's own adders.</p></div>
      <div class="legend"><span><i style="background:var(--s1)"></i>Bid price</span><span><i style="background:var(--s2)"></i>Gap costs added</span></div></div>
      <div class="bars">${bars}</div><div class="axis-pad"></div></div>
    <div class="vgrid">${cards}</div>`;
}

function renderLeveling() {
  const lev = DATA.report.leveling, vendors = lev.leveled.map((x) => x.vendor);
  const head = `<tr><th>Scope item</th>${vendors.map((v) => `<th>${esc(v)}</th>`).join("")}</tr>`;
  const body = lev.scope_matrix.map((row) => {
    const by = Object.fromEntries(row.cells.map((c) => [c.vendor, c]));
    return `<tr><td style="min-width:200px"><b>${esc(row.scope_item.name)}</b><div class="req">${esc(row.scope_item.basis)}</div>${row.scope_item.spec_source ? src(row.scope_item.spec_source) : ""}</td>
      ${vendors.map((v) => { const c = by[v]; if (!c) return "<td>–</td>";
        return `<td style="min-width:210px">${badge(c.coverage)}${c.priced_amount_usd ? `<span class="cell-amt num">${money(c.priced_amount_usd)}</span>` : ""}
          ${c.plug_usd ? `<span class="plug">+${money(c.plug_usd)} gap cost · ${esc(c.plug_basis)}</span>` : c.coverage !== "included" ? `<span class="plug">${esc(c.plug_basis || "")}</span>` : ""}
          ${c.note ? `<div class="req">${esc(c.note)}</div>` : ""}${c.source ? src(c.source) : ""}</td>`; }).join("")}</tr>`;
  }).join("");

  const terms = lev.bids.map((b) => `<div class="card" style="margin:0"><h3>${esc(b.vendor)}</h3>
      <div class="vstats" style="margin:10px 0"><div><span>Stated total</span><b class="num">${money(b.total_usd)}</b>${b.total_source ? src(b.total_source) : ""}</div>
      <div><span>Lead time</span><b>${b.lead_time_weeks_min ?? "–"}–${b.lead_time_weeks_max ?? "–"} wk</b>${b.lead_time_source ? src(b.lead_time_source) : ""}</div>
      <div><span>Validity</span><b>${esc(b.validity || "–")}</b></div><div><span>Payment</span><b>${esc(b.payment_terms || "–")}</b></div></div>
      <div class="eyebrow">Exclusions</div><ul class="risk-list">${b.exclusions.map((t) => `<li><span>${esc(t.text)}<br>${src(t.source)}</span></li>`).join("") || '<li class="muted">none stated</li>'}</ul>
      <div class="eyebrow" style="margin-top:10px">Qualifications</div><ul class="risk-list">${b.qualifications.map((t) => `<li><span>${esc(t.text)}<br>${src(t.source)}</span></li>`).join("") || '<li class="muted">none stated</li>'}</ul></div>`).join("");

  $("#tab-leveling").innerHTML = `<div class="card"><div class="section-head"><div><h2>Common scope matrix</h2>
      <p>Every bid mapped onto one scope list. Click any source to open the document at the cited line.</p></div></div>
      <div class="tbl-wrap"><table>${head}${body}</table></div></div>
    <div class="section-head"><div><h2>What each bid says</h2><p>Extracted totals, lead times, exclusions and qualifications, each with its source.</p></div></div>
    <div class="vgrid">${terms}</div>`;
}

function renderCompliance() {
  const reps = DATA.report.compliance;
  if (!reps.length) { $("#tab-compliance").innerHTML = '<div class="card muted">No submittals reviewed.</div>'; return; }
  const rep = reps[Math.min(UI.vendor, reps.length - 1)], s = rep.summary;
  const order = { deviates: 0, missing: 1, needs_review: 2, complies: 3 };
  const q = UI.q.toLowerCase();
  const rows = rep.findings
    .filter((f) => UI.filter === "all" || (UI.filter === "issues" ? f.status !== "complies" || f.needs_human_review : UI.filter === "person" ? f.needs_human_review : f.status === UI.filter))
    .filter((f) => !q || JSON.stringify(f).toLowerCase().includes(q))
    .sort((a, b) => order[a.status] - order[b.status] || (a.severity === "major" ? -1 : 1) - (b.severity === "major" ? -1 : 1) || a.article.localeCompare(b.article));
  const confBar = (c) => `<span class="conf"><i style="--w:${c * 100}%;--c:${c >= 0.7 ? "#12b76a" : "#f79009"}"></i>${Math.round(c * 100)}%</span>`;
  const chips = [["issues", "Issues & flags"], ["deviates", "Deviates"], ["missing", "Missing"], ["person", "Flagged for a person"], ["complies", "Complies"], ["all", "All"]];
  $("#tab-compliance").innerHTML = `<div class="card">
    <div class="section-head"><div><h2>Submittal vs specification</h2><p>${esc(rep.submittal_doc)} checked against ${esc(rep.spec_doc)}, requirement by requirement.</p></div>
      <div class="seg-ctl">${reps.map((r, i) => `<button data-vendor="${i}" class="${i === UI.vendor ? "on" : ""}">${esc(r.vendor)}</button>`).join("")}</div></div>
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">${badge(s.recommended_action)}<span class="muted">Overall confidence ${Math.round(s.confidence * 100)}%</span></div>
    <div class="stats">
      <div class="stat"><b>${s.total}</b><span>requirements</span></div><div class="stat"><b style="color:var(--good)">${s.complies}</b><span>comply</span></div>
      <div class="stat"><b style="color:var(--bad)">${s.deviates}</b><span>deviate</span></div><div class="stat"><b style="color:var(--warn)">${s.missing}</b><span>missing</span></div>
      <div class="stat"><b style="color:var(--info)">${s.needs_review}</b><span>need review</span></div><div class="stat"><b>${s.flagged_for_person}</b><span>flagged for a person</span></div></div>
    <div class="filters">${chips.map(([k, l]) => `<button class="fchip ${UI.filter === k ? "on" : ""}" data-filter="${k}">${l}</button>`).join("")}
      <input class="search" id="search" placeholder="Search requirements, values, quotes…" value="${esc(UI.q)}"></div>
    <div class="tbl-wrap"><table><tr><th>Art.</th><th>Requirement</th><th>Status</th><th>Submittal offers</th><th>Spec says</th><th>Submittal says</th><th>Confidence</th></tr>
    ${rows.map((f) => `<tr class="${f.needs_human_review ? "flagged" : ""}"><td><b>${esc(f.article)}</b></td>
      <td style="min-width:180px"><b>${esc(f.topic)}</b><div class="req">${esc(f.requirement)}</div></td>
      <td>${badge(f.status)}${f.severity !== "none" ? `<div class="req" style="margin-top:4px">${esc(f.severity)}</div>` : ""}${f.needs_human_review ? `<div style="margin-top:4px">${badge("needs_review", "Person to check")}</div>` : ""}</td>
      <td style="min-width:170px"><b>${esc(f.submitted_value || "–")}</b><div class="req">${esc(f.explanation)}</div></td>
      <td style="max-width:240px">${src(f.spec_source)}</td><td style="max-width:240px">${src(f.submittal_source)}</td><td>${confBar(f.confidence)}</td></tr>`).join("")
      || '<tr><td colspan="7" class="muted" style="text-align:center;padding:24px">No findings match this filter.</td></tr>'}</table></div></div>`;
}

function renderAudit() {
  const p = DATA.report, lev = p.leveling;
  const runs = [...p.compliance.map((c) => c.run), lev.run];
  const md = DATA.file.replace(".json", ".md");
  $("#tab-audit").innerHTML = `<div class="grid2">
    <div class="card"><h2>How the agents stay honest</h2><ul class="rules" style="margin-top:10px">
      <li><div class="ico">1</div><div><b>Every claim cites a line</b><span>Documents are shown to the model as numbered lines; every finding returns document, line and a verbatim quote.</span></div></li>
      <li><div class="ico">2</div><div><b>Quotes are verified in code</b><span>Each quote is searched for in the source file. Not found → confidence capped at 40% and the finding goes to a person.</span></div></li>
      <li><div class="ico">3</div><div><b>The model never invents a price</b><span>Gap costs come only from another bidder's real line item (the highest, to be safe) or the bidder's own adder. Otherwise: "unpriced gap".</span></div></li>
      <li><div class="ico">4</div><div><b>Confidence with a hand-off</b><span>Below 70% → person to check. Over 25% flagged → whole report goes to a person. No on-time bid → a person decides.</span></div></li>
      <li><div class="ico">5</div><div><b>Explainable award</b><span>On-time delivery first, then fewest major compliance issues, then fewest unpriced gaps, then lowest leveled price.</span></div></li></ul></div>
    <div class="card"><h2>Run log</h2><p class="muted" style="margin:4px 0 12px">Every specialist call, with model, tokens, cost and time.</p>
      <div class="tbl-wrap"><table><tr><th>Specialist</th><th>Calls</th><th>Tokens in / out</th><th>Cost</th><th>Time</th><th>Unverified</th></tr>
      ${runs.map((r) => `<tr><td><b>${esc(r.agent.replace(/_/g, " "))}</b><div class="req">${esc(r.model)}</div></td><td>${r.llm_calls}</td>
        <td class="num">${r.input_tokens.toLocaleString()} / ${r.output_tokens.toLocaleString()}</td><td class="num">$${r.est_cost_usd.toFixed(3)}</td><td class="num">${r.seconds} s</td><td>${r.unverified_quotes}</td></tr>`).join("")}
      </table></div>
      <p class="muted" style="margin:10px 0 0;font-size:12.5px">Total for the package (incl. requirement extraction): <b>$${p.total_cost_usd.toFixed(2)}</b> · <b>${p.total_seconds} s</b></p>
      <h3 style="margin-top:18px">Download</h3><div class="dl" style="margin-top:8px">
        <a href="/out/${esc(DATA.file)}">Structured JSON (for agents)</a><a href="/out/${esc(md)}">Markdown report (for people)</a></div></div></div>`;
}

function renderApi() {
  const f = DATA.report.compliance[0]?.findings.find((x) => x.status === "deviates") || DATA.report.compliance[0]?.findings[0];
  const tools = [
    ["extract_spec_requirements(spec_path)", "RequirementList", "Every testable requirement in a spec section, each with article and verified quote."],
    ["check_submittal_compliance(spec_path, submittal_path)", "ComplianceReport", "Complies / deviates / missing / needs review per requirement, citing both documents, with confidence."],
    ["level_bids(bid_paths, spec_path?, compliance_reports?, required_by?, as_of?)", "BidLevelingReport", "Common scope matrix, gap costs, schedule check and award recommendation. Accepts compliance reports as input."],
    ["review_package(spec_path, submittal_paths, bid_paths, required_by?, as_of?)", "PackageReview", "The whole chain: compliance on every submittal, then leveling that uses those results."],
  ];
  $("#tab-api").innerHTML = `<div class="grid2">
    <div class="card"><h2>Callable by Amber over MCP</h2><p class="muted" style="margin:4px 0 12px">Each specialist is an MCP tool with structured input and output, sharing one schema (amber-procure/1.0).</p>
      ${tools.map(([sig, out, d]) => `<div class="tool"><code>${esc(sig)}</code> <span class="badge b-mute">→ ${out}</span><p>${esc(d)}</p></div>`).join("")}
      <h3 style="margin-top:14px">Connect</h3>
      <pre class="code">python -m amber_procure.server          # stdio
python -m amber_procure.server --http   # http://127.0.0.1:8765/mcp
claude mcp add amber-procure -- python -m amber_procure.server</pre></div>
    <div class="card"><h2>Sample structured output</h2><p class="muted" style="margin:4px 0 0">One finding from this run, exactly as another agent receives it.</p>
      <pre class="code">${esc(JSON.stringify(f, null, 2))}</pre></div></div>`;
}

/* ---------------------------------------------------------------- run flow */
async function startRun(mode) {
  const res = await fetch(`/api/run?mode=${mode}`, { method: "POST" });
  const body = await res.json();
  if (!res.ok) { alertRun(body.error || "Could not start the run."); return; }
  pollRun(mode);
}
function alertRun(msg) {
  $("#runOverlay").hidden = false; $("#runTitle").textContent = "Could not start";
  $("#runSteps").innerHTML = ""; $("#runLog").textContent = ""; $("#runError").hidden = false; $("#runError").textContent = msg; $("#runClose").hidden = false;
}
function stepsFrom(lines, done) {
  const L = lines.join("\n");
  const subs = (L.match(/Checking submittal/g) || []).length, subsDone = (L.match(/-> (approve|approve_as_noted|revise_and_resubmit|human_review_required)/g) || []).length;
  const req = (L.match(/(\d+) requirements found/) || [])[1];
  const lev = /Leveling/.test(L);
  const st = [
    ["Read the specification", req ? "done" : "active", req ? `${req} requirements` : ""],
    ["Check each submittal against the spec", req ? (lev ? "done" : "active") : "", subs ? `${subsDone}/${Math.max(subs, subsDone)} done` : ""],
    ["Level the bids onto one scope", lev ? (done ? "done" : "active") : "", ""],
    ["Verify every quote, price gaps, rank", done ? "done" : "", ""],
  ];
  return st.map(([t, s, n], i) => `<li class="${s}"><i>${s === "done" ? "✓" : ""}</i>${t}<small>${esc(n)}</small></li>`).join("");
}
function pollRun(mode) {
  $("#runOverlay").hidden = false; $("#runError").hidden = true; $("#runClose").hidden = true;
  $("#runTitle").textContent = mode === "live" ? "Running the review on Claude" : "Running the simulated review";
  $(".spinner").classList.remove("done");
  const tick = async () => {
    const s = await (await fetch("/api/status")).json();
    $("#runElapsed").textContent = `${Math.round(s.elapsed)} s elapsed` + (mode === "live" ? " · usually 3–4 minutes" : "");
    $("#runSteps").innerHTML = stepsFrom(s.lines, !s.running && s.ok);
    $("#runLog").textContent = s.lines.slice(-6).join("\n");
    if (s.running) return setTimeout(tick, 1000);
    if (s.ok) { $(".spinner").classList.add("done"); $("#runTitle").textContent = "Done"; setTimeout(() => { $("#runOverlay").hidden = true; load(mode); }, 600); }
    else { $("#runTitle").textContent = "Run failed"; $("#runError").hidden = false; $("#runError").textContent = s.error || "Unknown error"; $("#runClose").hidden = false; }
  };
  tick();
}

/* ---------------------------------------------------------------- wiring */
async function load(mode) {
  const res = await fetch("/api/report" + (mode ? `?mode=${mode}` : ""));
  DATA = await res.json();
  const has = !!DATA.report;
  $("#app").hidden = !has; $("#empty").hidden = has;
  $("#btnLive").disabled = !DATA.has_key;
  if (has) render();
}

document.addEventListener("click", (e) => {
  const s = e.target.closest(".src");
  if (s) return openDoc(s.dataset.doc, +s.dataset.line, s.dataset.quote, s.dataset.ok === "1");
  const t = e.target.closest(".tabs button");
  if (t) {
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b === t));
    document.querySelectorAll(".tab").forEach((x) => (x.hidden = x.id !== "tab-" + t.dataset.tab));
    return;
  }
  const v = e.target.closest("[data-vendor]");
  if (v) { UI.vendor = +v.dataset.vendor; return renderCompliance(); }
  const f = e.target.closest("[data-filter]");
  if (f) { UI.filter = f.dataset.filter; return renderCompliance(); }
  if (e.target.closest("#docClose") || e.target.id === "docOverlay") $("#docOverlay").hidden = true;
  if (e.target.closest("#runClose")) $("#runOverlay").hidden = true;
});
document.addEventListener("input", (e) => {
  if (e.target.id === "search") { UI.q = e.target.value; const pos = e.target.selectionStart; renderCompliance(); const s = $("#search"); s.focus(); s.setSelectionRange(pos, pos); }
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#docOverlay").hidden = true; });
const tip = $("#tip");
document.addEventListener("mouseover", (e) => {
  const t = e.target.closest("[data-tip]");
  if (!t) { tip.hidden = true; return; }
  tip.innerHTML = t.dataset.tip; tip.hidden = false;
});
document.addEventListener("mousemove", (e) => { if (!tip.hidden) { tip.style.left = e.clientX + 14 + "px"; tip.style.top = e.clientY + 14 + "px"; } });
$("#btnLive").addEventListener("click", () => startRun("live"));
$("#btnSim").addEventListener("click", () => startRun("simulated"));

load(new URLSearchParams(location.search).get("mode"));
