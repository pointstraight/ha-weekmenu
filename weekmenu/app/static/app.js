"use strict";
// Weekmenu UI. All URLs are relative so the page works behind Home Assistant ingress.
let S = null;            // last state from the server
let tab = "menu";
let shopStart = null;    // which menu the shopping tab shows
let shopDetails = false;
let cgResult = null;      // last Collect&Go test result
let showIngredients = true;   // ingredient lines under each dish on the Menu tab
try { showIngredients = localStorage.getItem("weekmenu.ingredients") !== "0"; } catch (e) { /* storage not available */ }
let timer = null;
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDate = (iso, opts) => new Date(iso + "T12:00:00").toLocaleDateString("nl-BE", opts || { day: "numeric", month: "short" });
const fmtTs = (iso) => iso ? new Date(iso).toLocaleString("nl-BE", { dateStyle: "short", timeStyle: "short" }) : "–";

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("Fout " + res.status));
  return data;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, 5000);
}
// While the server works on a request, a bar says so: nothing happens silently.
let waiting = 0;
function wait(on, label) {
  waiting = Math.max(0, waiting + (on ? 1 : -1));
  clearTimeout(wait.t);
  if (!waiting) { $("#wait").hidden = true; return; }
  $("#waittext").textContent = label || "Bezig…";
  wait.t = setTimeout(() => { $("#wait").hidden = !waiting; }, 350);     // quick answers show no bar at all
}
async function act(fn, done, label) {
  wait(true, label);
  try { await fn(); if (done) toast(done); } catch (e) { toast(e.message); } finally { wait(false); }
  await refresh(true);
}
async function refresh(force) {
  try { S = await api("api/state"); } catch (e) { toast("Geen verbinding: " + e.message); return; }
  jobSeenAt = Date.now();
  renderJob();
  const editing = document.activeElement && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
  if (force || !(editing || tab === "settings" || tab === "colruyt")) render();
  clearTimeout(timer);
  timer = setTimeout(refresh, S.job.running ? 1500 : 30000);
}

/* ---------- What the app is doing: one panel, on every tab ---------- */
let jobSeenAt = 0;       // when the last state arrived, to keep the clocks running between two refreshes
let jobClosed = null;    // "finished" stamp of the result the user closed
try { jobClosed = sessionStorage.getItem("weekmenu.jobclosed"); } catch (e) { /* storage not available */ }
const duration = (s) => { s = Math.max(0, Math.round(s)); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`; };
const roughly = (s) => (s < 50 ? "minder dan een minuut" : `ongeveer ${Math.max(1, Math.round(s / 60))} min`);
function stepRow(s, p, running, extra) {
  const mark = { klaar: "✓", bezig: "●", wacht: "○", overgeslagen: "–", gestopt: "■", mislukt: "✕" }[s.state] || "○";
  const active = s.state === "bezig" && running;
  let right = "", under = "";
  if (active) {
    const secs = Date.now() / 1000 - p.step_started + extra, total = p.total || 0, done = p.done || 0;
    const ai = S.job.ai_busy;
    if (total) {
      const left = done >= 2 ? roughly((total - done) * (secs / done)) : "";
      right = `${done} van ${total}`;
      under = `<div class="bar"><span style="width:${Math.min(100, Math.round(done / total * 100))}%"></span></div>
        <div class="muted">${[left && done < total ? "nog " + left : "", ai ? `AI is aan het werk (${duration(ai.seconds + extra)})` : "", esc(p.last || "")].filter(Boolean).join(" · ")}</div>`;
    } else {
      right = duration(secs);
      under = `<div class="bar run"><span></span></div>
        <div class="muted">${ai ? `AI is aan het werk (${duration(ai.seconds + extra)})` : s.ai ? "Wacht op AI…" : esc(p.last || "Bezig…")}</div>`;
    }
  } else if (s.state === "klaar" || s.state === "gestopt" || s.state === "mislukt") {
    right = [s.total ? `${s.done} van ${s.total}` : "", s.seconds != null ? duration(s.seconds) : ""].filter(Boolean).join(" · ");
  }
  const note = s.note && !active ? `<span class="note muted">${esc(s.note)}</span>` : "";
  return `<li class="${esc(s.state)}"><span class="mark" aria-hidden="true">${mark}</span>
    <div class="what"><div class="row spread"><span>${esc(s.label)}${note}</span><span class="muted num">${right}</span></div>${under}</div></li>`;
}
function renderJob() {
  const el = $("#jobpanel"), j = S.job, p = j.progress || {};
  const extra = (Date.now() - jobSeenAt) / 1000;
  const steps = (p.steps || []).map((s) => stepRow(s, p, j.running, extra)).join("");
  if (j.running) {
    const since = (Date.now() - new Date(j.started).getTime()) / 1000;
    el.className = "card job busy"; el.hidden = false;
    el.innerHTML = `<div class="row spread"><h2>${esc(p.title || "Bezig")}</h2>
        <span class="row"><span class="muted num">${duration(since)}</span><button class="btn small danger" id="stop">Stop</button></span></div>
      <ol class="jobsteps">${steps}</ol>`;
    return;
  }
  if (!j.finished || jobClosed === j.finished || Date.now() - new Date(j.finished).getTime() > 6 * 3600 * 1000) { el.hidden = true; return; }
  const state = j.error && !j.result ? "error" : j.notice ? "pause" : j.error ? "warnish" : "done";
  const head = { error: "Mislukt", pause: "Onderbroken", warnish: "Klaar, met een probleem", done: "Klaar" }[state];
  el.className = "card job " + state; el.hidden = false;
  el.innerHTML = `<div class="row spread"><h2>${head}: ${esc(p.title || "")}</h2>
      <span class="row"><span class="muted">${fmtTs(j.finished)}</span><button class="btn small" id="jobclose">Sluiten</button></span></div>
    ${j.result ? `<p class="result">${esc(j.result[0].toUpperCase() + j.result.slice(1))}.</p>` : ""}
    ${j.notice ? `<p class="result">${esc(j.notice)}</p>` : ""}
    ${j.error ? `<p class="result bad">${esc(j.error)}</p>` : ""}
    <details><summary class="muted">Stappen</summary><ol class="jobsteps">${steps}</ol></details>`;
}
setInterval(() => { if (S && S.job.running) renderJob(); }, 1000);     // the clocks tick between two refreshes
function render() {
  ({ menu: renderMenu, shopping: renderShopping, colruyt: renderColruyt, settings: renderSettings, catalog: renderCatalog, status: renderStatus })[tab]();
}

/* ---------- Menu ---------- */
function renderMenu() {
  const root = $("#tab-menu"), c = S.catalog, busy = S.job.running;
  let html = "";
  if (!c.main) {
    html += `<div class="card"><h2>Eerste keer instellen</h2>
      <ol class="steps">
        <li><b>Zelftest.</b> Haalt de index en 5 recepten op en toont wat er gelezen kon worden.
          <div class="row" style="margin-top:6px"><button class="btn" data-job="selftest" ${busy ? "disabled" : ""}>Zelftest starten</button>
          ${S.selftest ? `<span class="muted">Laatste zelftest: ${esc(selftestLine())}</span>` : ""}</div></li>
        <li><b>Catalogus opbouwen.</b> Eenmalig alle recepten ophalen (ongeveer een uur, op de achtergrond, zonder AI).
          <div class="row" style="margin-top:6px"><button class="btn" data-job="update" ${busy ? "disabled" : ""}>Catalogus opbouwen</button>
          <span class="muted">${c.total ? `${c.ok} van ${c.total} recepten opgehaald` : "nog niets opgehaald"}</span></div></li>
        <li><b>Eerste voorstel.</b> Zodra er hoofdgerechten zijn, verschijnt hier de knop voor een weekmenu.</li>
      </ol></div>`;
  }
  if (c.main) {
    html += `<div class="row spread" style="margin-bottom:12px">
      <span class="muted">${S.next_run ? "Volgende automatische run: " + esc(S.next_run) : "Automatische run staat uit"} · ${S.pool.pool} gerechten komen in aanmerking</span>
      <div class="row"><button class="btn" id="toggleings">${showIngredients ? "Verberg ingrediënten" : "Toon ingrediënten"}</button>
      <button class="btn primary" data-job="generate" ${busy ? "disabled" : ""}>Voorstel voor volgende periode</button></div></div>`;
  }
  if (c.main && !S.menus.length) html += `<div class="card"><p class="muted">Nog geen weekmenu. Maak een voorstel met de knop hierboven.</p></div>`;
  const order = [...S.menus].sort((a, b) => (a.end < S.today) - (b.end < S.today) || a.start.localeCompare(b.start));
  for (const m of order) html += menuCard(m, busy);
  root.innerHTML = html;
}
function selftestLine() {
  const t = S.selftest; if (!t) return "";
  if (t.index_error) return "index mislukt (" + t.index_error + ")";
  const s = t.summary || {};
  return `${t.index.found} recepten in de index; ${s.recipes_ok}/5 gelezen, ${s.with_minutes} met tijd, ${s.with_category} met type, ${s.with_ingredients} met ingrediënten`;
}
function menuCard(m, busy) {
  const past = m.end < S.today, approved = m.status === "approved";
  const counts = S.tags.filter((t) => m.counts[t]).map((t) => `<span class="chip ${t}">${m.counts[t]} ${esc(S.tag_nl[t])}</span>`).join(" ");
  const days = m.days.map((d) => {
    const today = d.date === S.today ? " · vandaag" : "";
    if (!d.name) return `<li class="${d.long_day ? "long" : ""}"><div class="when"><span class="wd">${esc(d.weekday)}</span><small>${fmtDate(d.date)}${today}</small></div><div class="dish muted">Geen gerecht gevonden</div>
      <div class="acts">${past ? "" : `<button class="btn small" data-replace="${d.date}" data-start="${m.start}" ${busy ? "disabled" : ""}>Zoek gerecht</button>`}</div></li>`;
    const time = d.minutes ? `${d.minutes} min` : "tijd onbekend";
    return `<li class="${d.long_day ? "long" : ""}"><div class="when"><span class="wd">${esc(d.weekday)}</span><small>${fmtDate(d.date)}${today}</small></div>
      <div class="dish"><a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.name)}</a>
        <div class="meta"><span>${time}</span><span class="chip ${d.tag}">${esc(d.tag_nl)}</span>${d.reason && d.reason !== "vervangen" ? `<span>${esc(d.reason)}</span>` : ""}</div>
        ${showIngredients ? (d.ingredients && d.ingredients.length ? `<div class="ings"><span class="n">${d.ingredients.length} ingrediënten voor ${m.persons}:</span> ${d.ingredients.map(esc).join(" · ")}</div>` : `<div class="ings">Geen ingrediënten gevonden bij dit recept.</div>`) : ""}</div>
      <div class="acts">${past ? "" : `<button class="btn small" data-replace="${d.date}" data-start="${m.start}" ${busy ? "disabled" : ""}>Vervang</button>
        <button class="btn small danger" data-never="${esc(d.url)}" data-day="${d.date}" data-start="${m.start}" title="Dit gerecht nooit meer voorstellen" ${busy ? "disabled" : ""}>Nooit meer</button>`}</div></li>`;
  }).join("");
  return `<div class="card">
    <div class="row spread"><div><h2>${fmtDate(m.start, { weekday: "short", day: "numeric", month: "short" })} – ${fmtDate(m.end, { weekday: "short", day: "numeric", month: "short" })}</h2>
      <div class="row" style="margin-top:6px"><span class="pill ${approved ? "" : "busy"}">${past ? "voorbij" : approved ? "goedgekeurd" : "voorstel – te beoordelen"}</span>${counts}<span class="muted">${esc(m.method)}</span></div></div>
      ${past ? "" : `<div class="row">
        ${approved ? `<button class="btn" data-approve="${m.start}" data-undo="1">Heropen</button>` : `<button class="btn primary" data-approve="${m.start}">Keur goed</button>`}
        <button class="btn" data-regen="${m.start}" ${busy ? "disabled" : ""}>Volledig nieuw voorstel</button>
        <button class="btn danger" data-delete="${m.start}">Verwijder</button></div>`}
    </div>
    ${m.problems.length ? `<div class="warn"><b>Niet alle regels konden gehaald worden:</b><ul>${m.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul></div>` : ""}
    <ul class="days">${days}</ul></div>`;
}

/* ---------- Shopping list ---------- */
function shopMenu() {
  const live = S.menus.filter((m) => m.end >= S.today).sort((a, b) => a.start.localeCompare(b.start));
  const all = live.length ? live : S.menus;
  return all.find((m) => m.start === shopStart) || all.find((m) => m.status === "proposed") || all[all.length - 1] || null;
}
function shopText(m) {
  const L = m.shopping, out = [`Boodschappen ${fmtDate(m.start)} – ${fmtDate(m.end)} (${L.persons} personen)`];
  for (const c of L.categories) {
    const open = c.items.filter((i) => !i.checked);
    if (!open.length) continue;
    out.push("", c.name.toUpperCase());
    for (const i of open) out.push(`- ${i.name}${i.amount ? ": " + i.amount : ""}`);
  }
  return out.join("\n");
}
const euro = (v) => v == null ? "" : "€ " + Number(v).toFixed(2).replace(".", ",");
function matchLine(m, i) {
  const x = i.match;
  if (!x || i.checked) return "";
  const attrs = `data-mkey="${esc(i.key)}" data-start="${m.start}"`;
  if (x.status === "none") return `<div class="cg muted">Geen product gevonden bij Colruyt</div>`;
  const cands = x.candidates || [];
  const current = x.product ? x.product.entry_id : "";
  const options = cands.map((c) => `<option value="${esc(c.entry_id)}" ${c.entry_id === current ? "selected" : ""}>${esc(c.name)}${c.price == null ? "" : " – " + euro(c.price)}</option>`).join("");
  const select = `<select ${attrs} data-match="1" aria-label="Product voor ${esc(i.name)}">${options}<option value="" ${x.status === "skipped" ? "selected" : ""}>Niet via Colruyt kopen</option></select>`;
  if (x.status === "skipped") return `<div class="cg">${select}</div>`;
  const how = { AI: "gekozen door AI", regel: "automatisch gekozen", onthouden: "onthouden van eerder", jij: "jouw keuze" }[x.by] || "";
  const state = x.error ? `<span class="bad">Niet toegevoegd: ${esc(x.error)}</span>` : x.added_at ? `<span class="good">in winkelmand</span>` : `<span class="muted">${how}</span>`;
  const together = x.shared ? `<div class="cg muted">Zelfde product als ${esc(x.shared.with.join(", "))}: samen ${x.shared.qty}× in de winkelmand</div>` : "";
  return `<div class="cg"><input type="number" min="1" max="50" value="${x.qty || 1}" ${attrs} data-qty="1" aria-label="Aantal verpakkingen van ${esc(i.name)}"><span class="muted">×</span>${select}${state}</div>${together}`;
}
function shopRow(m, i) {
  const extra = i.also_unmeasured ? " + wat extra" : "";
  const from = shopDetails && i.recipes.length ? `<div class="muted">${esc(i.recipes.join(" · "))}</div>${i.lines.map((l) => `<div class="muted raw">${esc(l)}</div>`).join("")}` : "";
  return `<li class="${i.checked ? "done" : ""}"><label><input type="checkbox" data-check="${esc(i.key)}" data-start="${m.start}" ${i.checked ? "checked" : ""}>
    <span class="what">${esc(i.name)}${from}</span></label><span class="amount">${esc(i.amount + (i.amount ? extra : ""))}</span>${matchLine(m, i)}</li>`;
}
function colruytBar(m, busy) {
  const c = S.colruyt, t = m.shopping.colruyt || {};
  if (!c.connected) return `<div class="cgbar"><span class="muted">Verbind met Collect&amp;Go op het tabblad Colruyt om deze lijst aan producten te koppelen en in je winkelmand te zetten.</span></div>`;
  if (c.ok === false) return `<div class="cgbar"><span class="bad">De Collect&amp;Go-sessie is verlopen. Verbind opnieuw op het tabblad Colruyt.</span></div>`;
  const left = t.matched - t.added, blocked = c.blocked_minutes > 0;
  if (blocked) busy = true;
  const pause = blocked ? `<p class="bad" style="margin:8px 0 0">Collect&amp;Go blokkeert de app tijdelijk omdat er te veel verzoeken na elkaar kwamen. Zoeken en toevoegen kan opnieuw over ongeveer ${c.blocked_minutes} minuten. Wat al gevonden is, blijft bewaard.</p>` : "";
  const summary = t.searched ? `<b>${t.matched} van ${t.open}</b> gekoppeld aan een Colruyt-product${t.estimate ? `, geschat ${euro(t.estimate)}` : ""}${t.added ? `, ${t.added} al in je winkelmand` : ""}` : "Nog geen Colruyt-producten gezocht voor deze lijst.";
  return `<div class="cgbar"><span>${summary}</span><span class="row">
    <button class="btn" data-cgjob="match" data-start="${m.start}" ${busy ? "disabled" : ""}>${t.searched ? "Zoek ontbrekende producten" : "Zoek producten bij Colruyt"}</button>
    ${t.searched ? `<button class="btn primary" data-cgjob="fill" data-start="${m.start}" ${busy || left <= 0 ? "disabled" : ""}>Zet ${left > 0 ? left + " " : ""}in winkelmand</button>` : ""}
    ${t.added ? `<a class="btn" href="https://www.collectandgo.be" target="_blank" rel="noopener">Open Collect&amp;Go</a>` : ""}
    ${t.searched ? `<button class="btn small" data-cgjob="match" data-force="1" data-start="${m.start}" title="Zoekt alle producten opnieuw, behalve wat je zelf koos en wat al in je winkelmand zit" ${busy ? "disabled" : ""}>Alles opnieuw zoeken</button>` : ""}</span></div>
    ${pause}
    ${t.searched ? `<p class="muted" style="margin:8px 0 0">Controleer de keuzes hieronder: kies een ander product of pas het aantal verpakkingen aan. Je keuzes worden onthouden voor volgende weken. Bestellen en betalen doe je zelf in Collect&amp;Go.</p>` : ""}`;
}
function renderShopping() {
  const root = $("#tab-shopping"), m = shopMenu();
  if (!m) { root.innerHTML = `<div class="card"><p class="muted">Nog geen weekmenu, dus ook nog geen boodschappenlijst.</p></div>`; return; }
  const L = m.shopping, busy = S.job.running;
  const live = S.menus.filter((x) => x.end >= S.today).sort((a, b) => a.start.localeCompare(b.start));
  const picker = live.length > 1 ? `<select id="shopsel" aria-label="Kies menu">${live.map((x) => `<option value="${x.start}" ${x.start === m.start ? "selected" : ""}>${fmtDate(x.start)} – ${fmtDate(x.end)}</option>`).join("")}</select>` : "";
  const cats = L.categories.map((c) => `<h3>${esc(c.name)}</h3><ul class="shop">${c.items.map((i) => shopRow(m, i)).join("")}</ul>`).join("");
  const pantry = L.pantry.length ? `<details class="pantry"><summary>Wellicht in huis (${L.pantry.length})</summary><ul class="shop">${L.pantry.map((i) => `<li><span class="what">${esc(i.name)}</span><span class="amount">${esc(i.amount)}</span></li>`).join("")}</ul></details>` : "";
  root.innerHTML = `<div class="card">
    <div class="row spread"><div><h2>Boodschappen ${fmtDate(m.start)} – ${fmtDate(m.end)}</h2>
      <div class="row" style="margin-top:6px"><span class="pill ${L.open ? "busy" : ""}">${L.open} van ${L.count} te kopen</span>
        <span class="muted">voor ${L.persons} personen · ${esc(L.method)}${m.status === "approved" ? "" : " · menu nog niet goedgekeurd"}</span></div></div>
      <div class="row">${picker}
        <button class="btn" id="shopcopy">Kopieer als tekst</button>
        <button class="btn" id="shopdetails">${shopDetails ? "Verberg details" : "Toon details"}</button>
        ${S.ai.available && L.method === "regels" ? `<button class="btn" data-tidy="${m.start}" ${busy ? "disabled" : ""}>Opschonen met AI</button>` : ""}</div></div>
    ${colruytBar(m, busy)}
    ${L.count ? cats : `<p class="muted" style="margin-top:14px">Geen ingrediënten gevonden voor dit menu.</p>`}
    ${pantry}</div>`;
}

/* ---------- Colruyt / Collect&Go connection ---------- */
function cgForm(label) {
  return `<ol class="steps">
      <li>Open <a href="https://www.collectandgo.be" target="_blank" rel="noopener">collectandgo.be</a> in een nieuw tabblad, log in met je Xtra-account en kies je winkel. Colruyt vraagt daarbij zelf zijn sms-code; deze app ziet je wachtwoord en die code nooit.</li>
      <li>Blijf op collectandgo.be en druk op <b>F12</b> (op een Mac: <b>⌥⌘I</b>). Open het tabblad <b>Netwerk</b> (Network), klik op een verzoek naar collectandgo.be, rechtsklik en kies <b>Kopiëren → Kopiëren als cURL</b>.</li>
      <li>Plak het hieronder en klik op ${esc(label)}.</li></ol>
    <p class="muted">Dit lukt alleen op een computer, niet op een telefoon. Alternatief voor stap 2: tabblad Application → Cookies → de cookie die begint met WC_AUTHENTICATION_ (naam en waarde).</p>
    <textarea id="cgpaste" placeholder="Plak hier het gekopieerde cURL-commando of de cookie" aria-label="Gekopieerde sessie" style="min-height:110px"></textarea>
    <div class="row" style="margin-top:10px"><button class="btn primary" id="cgconnect">${esc(label)}</button>
      <span class="muted">Alleen de sessiecookies worden bewaard, in de gegevens van deze app.</span></div>`;
}
function renderColruyt() {
  const c = S.colruyt, root = $("#tab-colruyt");
  const state = !c.connected ? ["Niet verbonden", "busy"] : c.ok === false ? ["Verlopen – opnieuw verbinden", "error"] : c.ok ? ["Verbonden", ""] : ["Verbonden, nog niet bevestigd", "busy"];
  const res = cgResult ? `<h3>Resultaat van de test</h3><ul class="shop">${cgResult.steps.map((s) => `<li><span class="what"><b>${s.ok ? "Gelukt" : "Mislukt"}</b> · ${esc(s.step)}</span><span class="amount" style="white-space:normal;text-align:right">${esc(s.detail)}</span></li>`).join("")}</ul>
    ${cgResult.debug ? `<details style="margin-top:10px"><summary style="cursor:pointer;min-height:32px" class="muted">Technische details van deze test</summary><pre class="report" id="cgdebug">${esc(JSON.stringify({ steps: cgResult.steps, debug: cgResult.debug }, null, 1))}</pre><button class="btn small" id="cgcopy">Kopieer details</button></details>` : ""}
    ${cgResult.products && cgResult.products.length ? `<div class="scroll"><table><thead><tr><th>Product</th><th>Merk</th><th>Inhoud</th><th class="num">Prijs</th></tr></thead><tbody>${cgResult.products.map((p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.brand)}</td><td>${esc(p.content)}</td><td class="num">${p.price == null ? "–" : "€ " + p.price.toFixed(2).replace(".", ",")}</td></tr>`).join("")}</tbody></table></div>` : ""}` : "";
  const body = !c.connected || c.ok === false
    ? `<p>${c.ok === false ? "De sessie bij Collect&Go is verlopen. Log opnieuw in en verbind opnieuw:" : "Verbind de app met je Collect&Go-account om later je boodschappenlijst naar je winkelmand te sturen:"}</p>${cgForm("Verbind")}`
    : `<table><tbody>
        <tr><th>Account</th><td>${esc(c.account || "–")}</td></tr>
        <tr><th>Verbonden sinds</th><td>${fmtTs(c.saved_at)}</td></tr>
        <tr><th>Laatst gecontroleerd</th><td>${fmtTs(c.checked_at)}${c.message ? " · " + esc(c.message) : ""}</td></tr>
        ${c.blocked_minutes > 0 ? `<tr><th>Pauze</th><td class="bad">Collect&amp;Go blokkeert de app tijdelijk; nieuwe poging over ongeveer ${c.blocked_minutes} minuten</td></tr>` : ""}
        <tr><th>Winkel</th><td>${c.store_known ? "bekend uit je sessie" : "niet gevonden in wat je plakte; plak het volledige cURL-commando zodat ook je winkel mee komt"}</td></tr></tbody></table>
      <h3>Testen</h3>
      <div class="row"><button class="btn" data-cgtest="read">Lees winkelmand</button>
        <input type="search" id="cgq" value="melk" aria-label="Zoekterm" style="width:140px"><button class="btn" data-cgtest="search">Zoek in assortiment</button></div>
      <div class="row" style="margin-top:10px"><button class="btn" data-cgtest="write">Test toevoegen en verwijderen</button>
        <span class="muted">Zet één citroenproduct in je echte winkelmand en haalt het er meteen weer uit.</span></div>
      ${res}
      <details style="margin-top:18px;border-top:1px solid var(--line);padding-top:10px"><summary style="cursor:pointer;font-weight:600;min-height:32px">Opnieuw verbinden of verbreken</summary>
        ${cgForm("Verbind opnieuw")}
        <div class="row" style="margin-top:14px"><button class="btn danger" id="cgdisconnect">Verbreek verbinding</button><span class="muted">Wist de bewaarde sessie uit deze app.</span></div></details>`;
  root.innerHTML = `<div class="card"><div class="row spread"><h2>Collect&amp;Go</h2><span class="pill ${state[1]}">${state[0]}</span></div>
    <p class="muted">Niet-officiële koppeling: Colruyt biedt geen publieke toegang, dus dit kan zonder waarschuwing stoppen met werken. Bestellen en betalen doe je altijd zelf in Collect&amp;Go.</p>
    ${body}</div>`;
}
async function cgAct(fn, done, label) {
  wait(true, label);
  try { const r = await fn(); if (r && r.steps) cgResult = r; if (done) toast(done); } catch (e) { toast(e.message); } finally { wait(false); }
  await refresh(true);
}

/* ---------- Settings ---------- */
function renderSettings() {
  const s = S.settings, root = $("#tab-settings");
  const mixRows = S.tags.map((t) => `<tr><td><span class="chip ${t}">${esc(S.tag_nl[t])}</span></td>
    <td><input type="number" min="0" max="7" name="mix.${t}.min" value="${s.mix[t].min}" aria-label="minimum ${esc(S.tag_nl[t])}"></td>
    <td><input type="number" min="0" max="7" name="mix.${t}.max" value="${s.mix[t].max}" aria-label="maximum ${esc(S.tag_nl[t])}"></td>
    <td class="num muted">${S.catalog.quick_by_tag[t] || 0} / ${S.catalog.by_tag[t] || 0}</td></tr>`).join("");
  const dayBoxes = (name, sel) => S.day_names.map((d, i) => `<label style="font-weight:400;margin-right:10px"><input type="checkbox" name="${name}" value="${i}" ${sel.includes(i) ? "checked" : ""}> ${d.slice(0, 2)}</label>`).join("");
  const dayOpts = S.day_names.map((d, i) => `<option value="${i}" ${i === s.run_weekday ? "selected" : ""}>${d}</option>`).join("");
  root.innerHTML = `<form id="settings" class="card">
    <h2>Weekmix</h2><p class="muted">Aantal gerechten per type in een week van 7 dagen. De laatste kolom toont hoeveel hoofdgerechten er zijn: binnen de weekdaglimiet / totaal.</p>
    <div class="scroll"><table class="mix"><thead><tr><th>Type</th><th>Minimum</th><th>Maximum</th><th class="num">Beschikbaar</th></tr></thead><tbody>${mixRows}</tbody></table></div>
    <div class="field"><label for="sv">Strikt vegetarisch</label><div><input id="sv" type="checkbox" name="strict_vegetarian" ${s.strict_vegetarian ? "checked" : ""}></div>
      <div class="hint">Aan: gerechten met kippenbouillon, vissaus, gelatine of ansjovis tellen niet als vegetarisch.</div></div>
    <h3>Boodschappen</h3>
    <div class="field"><label for="pe">Aantal personen</label><div><input id="pe" type="number" name="persons" min="1" max="20" value="${s.persons}"></div>
      <div class="hint">Hoeveelheden worden omgerekend vanaf het aantal personen van elk recept.</div></div>
    <div class="field"><label for="st">In huis (niet kopen)</label><div><textarea id="st" name="staples">${esc(s.staples.join("\n"))}</textarea></div>
      <div class="hint">Eén product per regel. Staan apart onderaan de lijst.</div></div>
    <div class="field"><label for="wx">Altijd toevoegen</label><div><textarea id="wx" name="weekly_extras" placeholder="bv. melk">${esc(s.weekly_extras.join("\n"))}</textarea></div>
      <div class="hint">Vaste producten die elke week op de lijst komen.</div></div>
    <div class="field"><label for="bp">Voorkeur bij Colruyt</label><div><select id="bp" name="brand_preference">
      <option value="goedkoop" ${s.brand_preference === "goedkoop" ? "selected" : ""}>goedkoopste geschikte product</option>
      <option value="huismerk" ${s.brand_preference === "huismerk" ? "selected" : ""}>huismerk Boni, daarna goedkoopste</option>
      <option value="bio" ${s.brand_preference === "bio" ? "selected" : ""}>bio, daarna Boni</option></select></div>
      <div class="hint">Geldt voor nieuwe keuzes; wat je zelf koos of wat al onthouden is, blijft.</div></div>
    <div class="field"><label for="aim">Colruyt-producten kiezen met AI</label><div><input id="aim" type="checkbox" name="ai_matching" ${s.ai_matching ? "checked" : ""}></div>
      <div class="hint">${S.ai.available ? "Eén AI-oproep per keer dat er nieuwe producten gezocht worden. Uit: het eerste zoekresultaat dat bij de naam past." : "Geen API-sleutel ingesteld: het eerste zoekresultaat dat bij de naam past wordt gekozen."}</div></div>
    <div class="field"><label for="aib">Lijst opschonen met AI</label><div><input id="aib" type="checkbox" name="ai_shopping" ${s.ai_shopping ? "checked" : ""}></div>
      <div class="hint">${S.ai.available ? "Eén AI-oproep wanneer je een menu goedkeurt: voegt dezelfde producten samen en zet ze in het juiste rayon. De hoeveelheden worden altijd door de app zelf opgeteld." : "Geen API-sleutel ingesteld: de lijst wordt met regels samengesteld."}</div></div>
    <h3>Tijd</h3>
    <div class="field"><label for="wd">Maximum op weekdagen</label><div><input id="wd" type="number" name="weekday_max_minutes" min="5" max="600" value="${s.weekday_max_minutes}"> minuten</div></div>
    <div class="field"><label for="we">Maximum op ruime dagen</label><div><input id="we" type="number" name="weekend_max_minutes" min="0" max="600" value="${s.weekend_max_minutes}"> minuten</div><div class="hint">0 = geen limiet.</div></div>
    <div class="field"><span class="lbl">Ruime dagen</span><div>${dayBoxes("long_days", s.long_days)}</div></div>
    <div class="field"><label for="ut">Recepten zonder tijd</label><div><select id="ut" name="unknown_time">
      <option value="never" ${s.unknown_time === "never" ? "selected" : ""}>nooit voorstellen</option>
      <option value="long_days" ${s.unknown_time === "long_days" ? "selected" : ""}>alleen op ruime dagen</option>
      <option value="any" ${s.unknown_time === "any" ? "selected" : ""}>op elke dag</option></select></div></div>
    <h3>Keuze</h3>
    <div class="field"><label for="nr">Niet herhalen binnen</label><div><input id="nr" type="number" name="no_repeat_weeks" min="0" max="104" value="${s.no_repeat_weeks}"> weken</div></div>
    <div class="field"><label for="ex">Nooit voorstellen</label><div><textarea id="ex" name="exclusions" placeholder="één woord per regel, bv. spruitjes">${esc(s.exclusions.join("\n"))}</textarea></div>
      <div class="hint">Een recept valt af als het woord in de naam of de ingrediënten staat.</div></div>
    <div class="field"><label for="sf">Seizoensfilter</label><div><input id="sf" type="checkbox" name="season_filter" ${s.season_filter ? "checked" : ""}></div>
      <div class="hint">Van oktober tot maart geen zomergerechten (barbecue, gazpacho…), van mei tot september geen wintergerechten (stoofpot, stamppot…). Nu uitgesloten: ${S.pool.season}.</div></div>
    <div class="field"><label for="eo">Alleen alledaagse ingrediënten</label><div><input id="eo" type="checkbox" name="everyday_only" ${s.everyday_only ? "checked" : ""}></div>
      <div class="hint">Geen gerechten met wild, orgaanvlees, kreeft, oesters, truffel en andere moeilijk te vinden ingrediënten. Nu uitgesloten: ${S.pool.rare}.</div></div>
    <details style="padding:10px 0;border-top:1px solid var(--line)"><summary style="cursor:pointer;font-weight:600;min-height:32px">Woordenlijsten aanpassen</summary>
      <p class="muted">Eén woord per regel. Een woord raakt ook het meervoud (oester raakt oesters, niet oesterzwam). Zet * achter een woord om samenstellingen te raken (kreeft* raakt kreeftensoep) of ervoor en erachter om het overal te raken (*truffel*).</p>
      <div class="field"><label for="ww">Niet van oktober tot maart</label><div><textarea id="ww" name="winter_words">${esc(s.winter_words.join("\n"))}</textarea></div><div class="hint">Gezocht in de naam en de trefwoorden van het recept.</div></div>
      <div class="field"><label for="sw">Niet van mei tot september</label><div><textarea id="sw" name="summer_words">${esc(s.summer_words.join("\n"))}</textarea></div></div>
      <div class="field"><label for="rw2">Moeilijk te vinden</label><div><textarea id="rw2" name="rare_words" style="min-height:180px">${esc(s.rare_words.join("\n"))}</textarea></div><div class="hint">Gezocht in de naam en de ingrediënten.</div></div>
    </details>
    <div class="field"><label for="ais">Slimme keuze met AI</label><div><input id="ais" type="checkbox" name="ai_selection" ${s.ai_selection ? "checked" : ""}></div>
      <div class="hint">${S.ai.available ? "Eén kleine AI-oproep per voorstel, voor variatie en seizoen. Uit: willekeurig binnen de regels, zonder AI." : "Geen API-sleutel ingesteld: de keuze gebeurt willekeurig binnen de regels."}</div></div>
    <div class="field"><label for="ait">AI voor onduidelijke recepten</label><div><input id="ait" type="checkbox" name="ai_tagging" ${s.ai_tagging ? "checked" : ""}></div>
      <div class="hint">Alleen recepten waar de regels het type niet konden bepalen, één keer per recept.</div></div>
    <h3>Planning</h3>
    <div class="field"><label for="ar">Automatisch elke week</label><div><input id="ar" type="checkbox" name="auto_run" ${s.auto_run ? "checked" : ""}></div></div>
    <div class="field"><label for="rw">Dag en uur van de run</label><div class="row"><select id="rw" name="run_weekday">${dayOpts}</select><input type="time" name="run_time" value="${esc(s.run_time)}" aria-label="uur"></div>
      <div class="hint">De run haalt eerst nieuwe recepten op en maakt dan het voorstel.</div></div>
    <div class="field"><label for="so">Menu start</label><div><input id="so" type="number" name="start_offset_days" min="0" max="6" value="${s.start_offset_days}"> dagen na de run</div><div class="hint">1 = run op maandag, menu van dinsdag tot en met maandag.</div></div>
    <div class="field"><label for="cp">Pauze tussen recepten</label><div><input id="cp" type="number" name="crawl_pause_seconds" min="0.5" max="30" step="0.5" value="${s.crawl_pause_seconds}"> seconden</div></div>
    <div class="row" style="margin-top:16px"><button class="btn primary" type="submit">Bewaar instellingen</button><span class="muted">Geldt vanaf het volgende voorstel.</span></div>
  </form>`;
}
function readSettings(form) {
  const f = new FormData(form), out = { mix: {} };
  for (const t of S.tags) out.mix[t] = { min: +f.get(`mix.${t}.min`), max: +f.get(`mix.${t}.max`) };
  for (const k of ["weekday_max_minutes", "weekend_max_minutes", "no_repeat_weeks", "run_weekday", "start_offset_days", "crawl_pause_seconds", "persons"]) out[k] = +f.get(k);
  for (const k of ["strict_vegetarian", "ai_selection", "ai_tagging", "auto_run", "season_filter", "everyday_only", "ai_shopping", "ai_matching"]) out[k] = f.get(k) === "on";
  out.brand_preference = f.get("brand_preference");
  for (const k of ["winter_words", "summer_words", "rare_words", "staples", "weekly_extras"]) out[k] = f.get(k);
  out.long_days = f.getAll("long_days").map(Number);
  out.unknown_time = f.get("unknown_time");
  out.run_time = f.get("run_time");
  out.exclusions = f.get("exclusions");
  return out;
}

/* ---------- Catalogue ---------- */
function renderCatalog() {
  const c = S.catalog, root = $("#tab-catalog"), busy = S.job.running, p = S.job.progress || {};
  const stat = (n, label) => `<div class="stat"><b>${n}</b><span class="muted">${label}</span></div>`;
  if (!$("#cat-top")) root.innerHTML = `<div id="cat-top"></div>
    <div class="card"><h2>Recepten</h2>
      <div class="row" style="margin:10px 0"><input id="rq" type="search" placeholder="Zoek op naam of ingrediënt" aria-label="Zoek recept">
        <select id="rtag" aria-label="Type"><option value="">alle types</option>${S.tags.map((t) => `<option value="${t}">${esc(S.tag_nl[t])}</option>`).join("")}</select>
        <select id="rscope" aria-label="Selectie"><option value="main">hoofdgerechten</option><option value="all">alles</option><option value="unsure">type onzeker</option><option value="blocked">nooit meer</option></select>
        <button class="btn" id="rsearch">Zoek</button></div>
      <div class="scroll" id="rlist"><p class="muted">Zoek een recept om het type te corrigeren of het te blokkeren.</p></div></div>`;
  $("#cat-top").innerHTML = `<div class="card">
    <div class="row spread"><h2>Catalogus</h2><div class="row">
      <button class="btn" data-job="selftest" ${busy ? "disabled" : ""}>Zelftest</button>
      <button class="btn primary" data-job="update" ${busy ? "disabled" : ""}>Nieuwe recepten ophalen</button></div></div>
    <div class="stats" style="margin-top:14px">${stat(c.ok, "recepten gelezen")}${stat(c.main, "hoofdgerechten")}${stat(c.main_quick, `binnen ${S.settings.weekday_max_minutes} min`)}
      ${stat(c.todo, "nog op te halen")}${stat(c.nodata + c.failed, "mislukt")}${stat(c.blocked, "nooit meer")}</div>
    <p class="muted" style="margin:12px 0 0">Bron: ${esc(S.source)} · laatst bijgewerkt ${fmtTs(c.last_update)}
      ${c.no_category ? ` · ${c.no_category} zonder type gerecht` : ""}${c.main_no_time ? ` · ${c.main_no_time} hoofdgerechten zonder tijd` : ""}</p>
    ${c.ok > 20 && c.no_category > c.ok / 2 ? `<div class="warn">Bij de meeste recepten kon het type gerecht niet gelezen worden. Bezorg de zelftest hieronder aan de bouwer van deze app.</div>` : ""}
    ${S.selftest ? `<h3>Laatste zelftest</h3><p>${esc(selftestLine())}</p><pre class="report" id="report">${esc(JSON.stringify(S.selftest, null, 1))}</pre>
      <button class="btn small" id="copy">Kopieer rapport</button>` : ""}</div>`;
}
async function searchRecipes() {
  const q = encodeURIComponent($("#rq").value), tag = $("#rtag").value, scope = $("#rscope").value;
  let rows;
  try { rows = await api(`api/recipes?q=${q}&tag=${tag}&scope=${scope}`); } catch (e) { return toast(e.message); }
  $("#rlist").innerHTML = rows.length ? `<table><thead><tr><th>Recept</th><th class="num">Min</th><th>Type</th><th>Nooit meer</th></tr></thead><tbody>${rows.map((r) => `<tr>
      <td><a href="${esc(r.url)}" target="_blank" rel="noopener" style="color:inherit">${esc(r.name)}</a><div class="muted">${esc(r.category || "geen type gerecht")} · ${esc(r.tag_why || "")}</div></td>
      <td class="num">${r.minutes ?? "–"}</td>
      <td><select data-tag="${esc(r.url)}" aria-label="Type voor ${esc(r.name)}">${S.tags.map((t) => `<option value="${t}" ${t === (r.tag || "other") ? "selected" : ""}>${esc(S.tag_nl[t])}</option>`).join("")}</select></td>
      <td><input type="checkbox" data-block="${esc(r.url)}" ${r.blocked ? "checked" : ""} aria-label="Nooit meer voorstellen: ${esc(r.name)}"></td></tr>`).join("")}</tbody></table>
      ${rows.length === 100 ? `<p class="muted">Eerste 100 resultaten; verfijn de zoekopdracht voor meer.</p>` : ""}` : `<p class="muted">Niets gevonden.</p>`;
}

/* ---------- Status ---------- */
function renderStatus() {
  const u = S.ai.usage_30d, j = S.job;
  $("#tab-status").innerHTML = `<div class="card"><h2>Status</h2>
    <table><tbody>
      <tr><th>Volgende automatische run</th><td>${S.next_run ? esc(S.next_run) : "uitgeschakeld"}</td></tr>
      <tr><th>Laatste taak</th><td>${j.kind ? `${esc(j.kind)} · ${j.running ? "bezig" : "klaar " + fmtTs(j.finished)}${j.error ? ` · <span style="color:var(--danger)">${esc(j.error)}</span>` : ""}` : "nog geen"}</td></tr>
      <tr><th>AI</th><td>${S.ai.available ? `ingesteld (${esc(S.ai.model)})` : "geen API-sleutel; alles werkt op regels"}</td></tr>
      <tr><th>AI-verbruik, laatste 30 dagen</th><td>${u.calls} oproepen · ${u.input.toLocaleString("nl-BE")} tokens in · ${u.output.toLocaleString("nl-BE")} tokens uit</td></tr>
      <tr><th>Versie</th><td>${esc(S.version)} · parser ${S.parser_version}</td></tr>
    </tbody></table></div>
    ${onlineCard(j.running)}
    <div class="card"><h2>Logboek</h2><div class="log">${S.log.map((l) => `<div class="${esc(l.level)}">${esc(fmtTs(l.ts))}  ${esc(l.msg)}</div>`).join("") || "leeg"}</div></div>`;
}

function onlineCard(busy) {
  const o = S.online || {};
  if (!o.configured) return "";          // the online site is optional: nothing to show until it is set up
  return `<div class="card"><h2>Online site voor andere gezinnen</h2>
    <table><tbody>
      <tr><th>Adres</th><td><a href="${esc(o.url)}" target="_blank" rel="noopener">${esc(o.url)}</a></td></tr>
      <tr><th>Laatst gepubliceerd</th><td>${o.pushed_at ? `${fmtTs(o.pushed_at)} · ${o.count} recepten` : "nog niet"}</td></tr>
      ${o.error ? `<tr><th>Laatste poging</th><td class="bad">${esc(o.error)}</td></tr>` : ""}
    </tbody></table>
    <p class="muted" style="margin:8px 0">De catalogus wordt vanzelf gepubliceerd na elke keer dat nieuwe recepten worden opgehaald, en alleen als er iets veranderd is.</p>
    <button class="btn" data-job="publish" ${busy ? "disabled" : ""}>Nu publiceren</button></div>`;
}

/* ---------- Events ---------- */
document.addEventListener("click", (e) => {
  const t = e.target.closest("button, [role=tab]");
  if (!t) return;
  const d = t.dataset;
  if (d.tab) {
    tab = d.tab;
    document.querySelectorAll("[role=tab]").forEach((b) => b.setAttribute("aria-selected", b === t));
    document.querySelectorAll("main > section").forEach((s) => { s.hidden = s.id !== "tab-" + tab; });
    return render();
  }
  if (d.job) return act(() => api("api/job", { kind: d.job }), null, "Taak starten…");
  if (d.regen) return act(() => api("api/job", { kind: "generate", start: d.regen }), null, "Taak starten…");
  if (d.replace) return act(() => api("api/replace", { start: d.start, day: d.replace }), null, "Ander gerecht zoeken…");
  if (d.never) return act(async () => { await api("api/recipe", { url: d.never, blocked: true }); await api("api/replace", { start: d.start, day: d.day }); }, "Gerecht wordt niet meer voorgesteld");
  if (d.approve) return act(() => api("api/approve", { start: d.approve, undo: !!d.undo }), d.undo ? "Menu heropend" : "Menu goedgekeurd");
  if (t.id === "cgconnect") { const v = $("#cgpaste").value; if (!v.trim()) return toast("Plak eerst de gekopieerde sessie"); t.disabled = true; return cgAct(() => api("api/colruyt/connect", { paste: v }), "Sessie bewaard en gecontroleerd", "Sessie controleren bij Collect&Go…"); }
  if (t.id === "cgcopy") return navigator.clipboard.writeText($("#cgdebug").textContent).then(() => toast("Details gekopieerd"), () => toast("Kopiëren lukt hier niet; selecteer de tekst"));
  if (t.id === "cgdisconnect") { cgResult = null; return cgAct(() => api("api/colruyt/disconnect", {}), "Verbinding verbroken"); }
  if (d.cgtest) { t.disabled = true; t.textContent = "Bezig…"; return cgAct(() => api("api/colruyt/test", { mode: d.cgtest, query: ($("#cgq") || {}).value || "melk" }), null,
    { read: "Winkelmand lezen bij Collect&Go…", search: "Zoeken bij Collect&Go…", write: "Testproduct zoeken, toevoegen, controleren en weer verwijderen. Dat duurt ongeveer 10 seconden…" }[d.cgtest] || "Collect&Go testen…"); }
  if (d.cgjob) return act(() => api("api/job", { kind: d.cgjob, start: d.start, force: d.force === "1" }), d.cgjob === "match" ? "Producten worden gezocht. Dat gaat bewust traag, ongeveer 8 seconden per product, zodat Collect&Go de app niet blokkeert." : "Producten worden in je winkelmand gezet");
  if (d.tidy) return act(() => api("api/job", { kind: "tidy", start: d.tidy }), null, "Taak starten…");
  if (t.id === "shopdetails") { shopDetails = !shopDetails; return renderShopping(); }
  if (t.id === "toggleings") {
    showIngredients = !showIngredients;
    try { localStorage.setItem("weekmenu.ingredients", showIngredients ? "1" : "0"); } catch (e) { /* storage not available */ }
    return renderMenu();
  }
  if (t.id === "shopcopy") return navigator.clipboard.writeText(shopText(shopMenu())).then(() => toast("Lijst gekopieerd"), () => toast("Kopiëren lukt hier niet"));
  if (d.delete) return act(() => api("api/delete", { start: d.delete }), "Menu verwijderd");
  if (t.id === "stop") return act(() => api("api/stop", {}), "Stoppen na de stap die nu loopt…");
  if (t.id === "jobclose") {
    jobClosed = S.job.finished;
    try { sessionStorage.setItem("weekmenu.jobclosed", jobClosed); } catch (e) { /* storage not available */ }
    return renderJob();
  }
  if (t.id === "rsearch") return searchRecipes();
  if (t.id === "copy") return navigator.clipboard.writeText($("#report").textContent).then(() => toast("Rapport gekopieerd"), () => toast("Kopiëren lukt hier niet; selecteer de tekst"));
});
document.addEventListener("submit", (e) => {
  if (e.target.id !== "settings") return;
  e.preventDefault();
  act(() => api("api/settings", readSettings(e.target)), "Instellingen bewaard");
});
document.addEventListener("change", (e) => {
  const d = e.target.dataset;
  if (e.target.id === "shopsel") { shopStart = e.target.value; return renderShopping(); }
  if (d.match || d.qty) {
    const row = e.target.closest(".cg"), sel = row.querySelector("select"), qty = row.querySelector("input[type=number]");
    e.target.blur();
    return act(() => api("api/match", sel.value ? { start: d.start, key: d.mkey, entry_id: sel.value, qty: qty ? +qty.value : 1 } : { start: d.start, key: d.mkey, skip: true }));
  }
  if (d.check) {
    const m = S.menus.find((x) => x.start === d.start), on = e.target.checked;
    for (const c of m.shopping.categories) for (const i of c.items) if (i.key === d.check) i.checked = on;
    m.shopping.open += on ? -1 : 1;
    e.target.closest("li").classList.toggle("done", on);
    const pill = $("#tab-shopping .pill");
    if (pill) pill.textContent = `${m.shopping.open} van ${m.shopping.count} te kopen`;
    e.target.blur();
    return api("api/check", { start: d.start, key: d.check, checked: on }).catch((err) => toast(err.message));
  }
  if (d.tag) api("api/recipe", { url: d.tag, tag: e.target.value }).then(() => toast("Type aangepast"), (err) => toast(err.message));
  if (d.block) api("api/recipe", { url: d.block, blocked: e.target.checked }).then(() => toast(e.target.checked ? "Geblokkeerd" : "Weer toegelaten"), (err) => toast(err.message));
});
document.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.id === "rq") searchRecipes(); });
refresh(true);
