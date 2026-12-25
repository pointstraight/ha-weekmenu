// Weekmenu online: the site. Menus and the shopping list are made here, in the browser;
// the server only keeps each household's settings, menus and ticked-off items.
import { DAY_NAMES, TAGS, TAG_NL, effectiveSettings, generate, nextStart, replaceDay } from "./logic/menu.js";
import { buildList, recipeLines } from "./logic/shopping.js";
import { addDays, diffDays, localToday, weekday } from "./logic/text.js";

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];
const dayLabel = (iso) => `${DAY_NAMES[weekday(iso)]} ${Number(iso.slice(8))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
const shortDate = (iso) => `${Number(iso.slice(8))} ${MONTHS[Number(iso.slice(5, 7)) - 1].slice(0, 3)}`;
const minutesText = (m) => (m == null ? "" : m >= 60 ? `${Math.floor(m / 60)} u${m % 60 ? " " + (m % 60) + " min" : ""}` : `${m} min`);

const S = {
  me: null,            // answer of /api/state
  catalogue: null,     // { manifest, recipes, bySlug } once loaded
  catalogueError: null,
  settings: null,      // effective settings of the household
  week: null,          // start date of the menu being looked at (Week and Boodschappen)
  busy: false,
  confirmNew: false,   // "make this week again" asks once
  custom: { cooking: false, eating: false },   // "set it myself" is open in Instellingen
};

// ---------------------------------------------------------------- server
class AppError extends Error {
  constructor(kind, message) {
    super(message || kind);
    this.kind = kind;
  }
}
async function api(method, path, body) {
  let res;
  try {
    res = await fetch("/api" + path, {
      method, redirect: "manual", credentials: "same-origin",
      headers: body === undefined ? { "x-weekmenu": "1" } : { "x-weekmenu": "1", "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new AppError("offline");
  }
  // Cloudflare Access answers an expired sign-in with a redirect to its login page
  if (res.type === "opaqueredirect" || res.status === 401 || !(res.headers.get("content-type") || "").includes("json")) throw new AppError("signin");
  const data = await res.json();
  if (!res.ok) throw new AppError(data.error === "setup" ? "setup" : res.status === 404 ? "gone" : "server", data.error);
  return data;
}

let toastTimer;
function toast(text, ms = 3500) {
  const el = $("#toast");
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), ms);
}
function report(e) {
  if (e.kind === "signin") return showSignin();
  toast(e.kind === "offline" ? "Geen verbinding. Probeer het zo meteen opnieuw." : `Dat lukte niet: ${e.message}`, 5000);
}
const today = () => localToday();

// ---------------------------------------------------------------- loading
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
/** Stored menus are data a housemate's browser wrote: keep only what has the expected shape. */
function cleanMenus(raw) {
  const out = {};
  for (const [start, menu] of Object.entries(raw || {})) {
    if (!ISO_DATE.test(start) || !menu || !Array.isArray(menu.days)) continue;
    const days = menu.days
      .filter((d) => d && ISO_DATE.test(d.date) && typeof d.s === "string" && d.date >= start && d.date <= addDays(start, 6))
      .map((d) => ({ date: d.date, s: d.s, n: String(d.n ?? d.s), m: Number.isFinite(d.m) ? d.m : null, t: Number.isInteger(d.t) ? d.t : 4,
                     i: typeof d.i === "string" && /^(https:\/\/|\/)/.test(d.i) ? d.i : "" }));
    out[start] = { start, days, problems: Array.isArray(menu.problems) ? menu.problems.map(String) : [],
                   shown: Array.isArray(menu.shown) ? menu.shown.filter((x) => typeof x === "string") : [], created: String(menu.created || "") };
  }
  return out;
}
async function loadState() {
  S.me = await api("GET", "/state");
  if (S.me.household) {
    S.me.menus = cleanMenus(S.me.menus);
    S.me.checks = Object.fromEntries(Object.entries(S.me.checks || {}).filter(([k, v]) => ISO_DATE.test(k) && Array.isArray(v?.keys)));
  }
  S.settings = effectiveSettings(S.me.settings, S.me.catalogue);
}
async function loadCatalogue() {
  const manifest = S.me?.catalogue;
  if (!manifest) return (S.catalogue = null);
  if (S.catalogue?.manifest.version === manifest.version) return;
  const parts = await Promise.all(Array.from({ length: manifest.parts }, (_, n) => api("GET", `/catalogue/${manifest.version}/${n}`)));
  const recipes = parts.flat();
  S.catalogue = { manifest, recipes, bySlug: new Map(recipes.map((r) => [r.s, r])) };
}
async function start() {
  try {
    await loadState();
  } catch (e) {
    if (e.kind === "signin") return showSignin();
    return showProblem(e.kind === "setup"
      ? ["Deze site is nog niet klaar", "De beheerder moet de aanmelding via Cloudflare Access nog instellen (TEAM_DOMAIN en POLICY_AUD)."]
      : e.kind === "offline" ? ["Geen verbinding", "Het menu kon niet worden opgehaald. Controleer je internet en probeer opnieuw."]
      : ["Er ging iets mis", e.message]);
  }
  render();
  try {
    await loadCatalogue();
  } catch (e) {
    if (e.kind === "gone") {            // a new catalogue was published while this page was open
      try { await loadState(); await loadCatalogue(); } catch (again) { S.catalogueError = again; }
    } else S.catalogueError = e;
  }
  render();
}

// ---------------------------------------------------------------- menus
const menus = () => S.me?.menus || {};
const menuStarts = () => Object.keys(menus()).sort();
const currentStart = () => menuStarts().find((s) => s <= today() && today() <= addDays(s, 6)) || null;
const upcomingStart = () => menuStarts().find((s) => s > today()) || null;
function selectedStart() {
  if (S.week && menus()[S.week]) return S.week;
  return currentStart() || upcomingStart();
}
const recipeOf = (day) => S.catalogue?.bySlug.get(day.s) || null;

async function saveMenu(menu) {
  S.me.menus[menu.start] = menu;
  render();
  await api("PUT", `/menu/${menu.start}`, menu);
}
async function makeMenu(start, previous = null) {
  if (!S.catalogue) return toast("De recepten zijn nog niet geladen.");
  S.busy = true;
  render();
  try {
    const menu = generate(S.catalogue, S.settings, menus(), { start, today: today(), previous });
    if (!menu.days.length) return toast("Met deze instellingen blijft er geen enkel gerecht over. Maak ze wat ruimer.", 6000);
    if (previous) {
      delete S.me.checks[start];
      api("PUT", `/checks/${start}`, { keys: [] }).catch(() => {});
    }
    S.week = start;
    await saveMenu(menu);
  } catch (e) {
    report(e);
  } finally {
    S.busy = false;
    S.confirmNew = false;
    render();
  }
}
async function swapDay(start, date) {
  const menu = menus()[start];
  if (!menu || !S.catalogue) return;
  try {
    const next = replaceDay(S.catalogue, S.settings, menus(), menu, date, { today: today() });
    await saveMenu(next);
    toast(`Nieuw gerecht voor ${DAY_NAMES[weekday(date)]}: ${next.days.find((d) => d.date === date).n}`);
  } catch (e) {
    if (e instanceof AppError) return report(e);
    toast("Er is geen ander gerecht meer dat bij je instellingen past.", 5000);
  }
}

// ---------------------------------------------------------------- views
function setTabs(view) {
  const known = Boolean(S.me?.household && S.me.settings);
  $("#tabs").hidden = !known;
  $("#settings-link").hidden = !known || view === "instellingen";
  for (const a of document.querySelectorAll("#tabs a")) {
    if (a.dataset.view === view) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}
function route() {
  const [view, arg] = location.hash.replace(/^#/, "").split("/");
  return { view: ["vandaag", "week", "dag", "boodschappen", "instellingen"].includes(view) ? view : "vandaag", arg };
}
function render() {
  const main = $("#main");
  if (!S.me) return;
  const { view, arg } = route();
  if (!S.me.household) { setTabs(""); return (main.innerHTML = inviteView(true)); }
  if (!S.me.settings) { setTabs(""); return (main.innerHTML = welcomeView()); }
  setTabs(view === "dag" ? "week" : view);
  const banner = S.me.invite ? inviteView(false) : "";
  main.innerHTML = banner + ({ vandaag: todayView, week: weekView, dag: () => dayView(arg), boodschappen: shoppingView, instellingen: settingsView })[view]();
}

function showProblem([title, text]) {
  $("#main").innerHTML = `<section class="welcome"><h1>${esc(title)}</h1><p class="lead">${esc(text)}</p>
    <p><button class="btn primary" data-act="reload">Opnieuw proberen</button></p></section>`;
}
function showSignin() {
  $("#tabs").hidden = true;
  $("#main").innerHTML = `<section class="welcome"><h1>Meld je opnieuw aan</h1>
    <p class="lead">Je aanmelding is verlopen. Na het aanmelden kom je hier terug.</p>
    <p><button class="btn primary" data-act="reload">Aanmelden</button></p></section>`;
}

function plate(day, cls = "plate") {
  const letter = `<span class="empty">${esc((day?.n || "?").slice(0, 1).toUpperCase())}</span>`;
  if (cls === "small") {
    return `<span class="small"><span>${esc((day?.n || "?").slice(0, 1).toUpperCase())}</span>${day?.i ? `<img src="${esc(day.i)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}</span>`;
  }
  return `<div class="plate">${letter}${day?.i ? `<img src="${esc(day.i)}" alt="" referrerpolicy="no-referrer">` : ""}</div>`;
}
function factsOf(day) {
  const tag = TAG_NL[TAGS[day.t]] || "";
  return [day.m != null ? `<b>${minutesText(day.m)}</b>` : "", esc(tag), `voor ${S.settings.persons} ${S.settings.persons === 1 ? "persoon" : "personen"}`].filter(Boolean).join(" · ");
}
function noCatalogue() {
  if (S.catalogueError) return `<p class="note warn">De recepten konden niet worden geladen. <button class="btn quiet" data-act="reload">Opnieuw proberen</button></p>`;
  if (S.me.catalogue) return `<p class="muted">De recepten worden geladen…</p>`;
  return `<p class="note warn">Er zijn nog geen recepten beschikbaar. De beheerder moet de catalogus nog publiceren vanuit de Weekmenu-app.</p>`;
}

function dishBlock(menu, day, heading) {
  const rec = recipeOf(day);
  const isPast = day.date < today();
  const link = S.catalogue ? S.catalogue.manifest.recipe_base + day.s : null;
  const needs = rec
    ? `<ul class="needs">${recipeLines(rec, S.settings.persons, S.catalogue.manifest).map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`
    : S.catalogue ? `<p class="muted">Dit recept staat niet meer in de catalogus. Kies een ander gerecht.</p>` : noCatalogue();
  return `<article class="dish">
    ${plate(day)}
    <div>
      <p class="when">${heading}</p>
      <h1>${esc(day.n)}</h1>
      <p class="facts">${factsOf(day)}</p>
      ${rec?.b ? `<p class="about">${esc(rec.b)}</p>` : ""}
      <div class="row" style="margin-top:16px">
        ${link ? `<a class="btn primary" href="${esc(link)}" target="_blank" rel="noopener">Bekijk de bereiding</a>` : ""}
        ${isPast ? "" : `<button class="btn" data-act="swap" data-start="${menu.start}" data-date="${day.date}" ${S.catalogue ? "" : "disabled"}>Ander gerecht</button>`}
      </div>
    </div>
    <div class="needs-block"><h2>Dit heb je nodig</h2>${needs}</div>
  </article>`;
}

function emptyWeek(start) {
  return `<section class="welcome"><h1>Wat eten we deze week?</h1>
    <p class="lead">Er is nog geen menu voor deze week. Met één tik staan er zeven gerechten klaar, met de boodschappenlijst erbij.</p>
    ${S.catalogue ? `<p><button class="btn primary" data-act="make" data-start="${start}" ${S.busy ? "disabled" : ""}>Maak het weekmenu</button></p>` : noCatalogue()}</section>`;
}

function todayView() {
  const start = currentStart();
  if (!start) {
    const next = upcomingStart();
    return next
      ? `<section class="welcome"><h1>Het menu begint ${esc(dayLabel(next))}</h1><p class="lead">Tot dan staat er niets gepland.</p>
         <p><a class="btn primary" href="#week">Bekijk het menu</a></p></section>`
      : emptyWeek(today());
  }
  const menu = menus()[start];
  const day = menu.days.find((d) => d.date === today());
  if (!day) {
    return `<section class="welcome"><h1>Vandaag staat er niets op het menu</h1>
      <p><button class="btn primary" data-act="swap" data-start="${start}" data-date="${today()}" ${S.catalogue ? "" : "disabled"}>Kies een gerecht voor vandaag</button></p></section>`;
  }
  const tomorrow = menu.days.find((d) => d.date === addDays(today(), 1));
  const after = tomorrow
    ? `<p class="next">Morgen: <a href="#dag/${tomorrow.date}">${esc(tomorrow.n)}</a></p>`
    : `<p class="next">Dit was de laatste dag van dit menu. ${upcomingStart() ? `<a href="#week">Bekijk het volgende menu</a>` : `<button class="btn quiet" data-act="make" data-start="${nextStart(menus(), today())}">Maak het menu voor volgende week</button>`}</p>`;
  return dishBlock(menu, day, `${esc(dayLabel(day.date))}<span class="mark">vandaag</span>`) + after;
}

function dayView(date) {
  const start = menuStarts().find((s) => s <= date && date <= addDays(s, 6));
  const menu = start && menus()[start];
  const day = menu?.days.find((d) => d.date === date);
  if (!day) return `<p class="muted">Voor die dag staat er niets op het menu.</p><p><a class="btn" href="#week">Terug naar de week</a></p>`;
  return `<p><a class="btn quiet" href="#week">Terug naar de week</a></p>` + dishBlock(menu, day, esc(dayLabel(date)) + (date === today() ? `<span class="mark">vandaag</span>` : ""));
}

function weekSwitch(start) {
  const starts = menuStarts().filter((s) => addDays(s, 6) >= today());
  if (starts.length < 2) return "";
  return `<div class="switch" role="group" aria-label="Welke week">${starts.map((s) =>
    `<button data-act="week" data-start="${s}" aria-pressed="${s === start}">${s <= today() ? "Deze week" : "Vanaf " + esc(shortDate(s))}</button>`).join("")}</div>`;
}

function weekView() {
  const start = selectedStart();
  if (!start) return emptyWeek(today());
  const menu = menus()[start];
  const items = menu.days.map((d) => `<li class="${d.date === today() ? "today" : d.date < today() ? "past" : ""}"><a href="#dag/${d.date}">
      ${plate(d, "small")}
      <span><span class="day">${esc(dayLabel(d.date))}${d.date === today() ? `<span class="mark">vandaag</span>` : ""}</span>
        <span class="name">${esc(d.n)}</span>
        <span class="line">${[minutesText(d.m), TAG_NL[TAGS[d.t]]].filter(Boolean).map(esc).join(" · ")}</span></span></a></li>`).join("");
  const next = nextStart(menus(), today());
  const again = S.confirmNew
    ? `<p class="note warn">Zeven nieuwe gerechten voor deze week? De afgevinkte boodschappen worden gewist.
         <span class="row" style="margin-top:8px"><button class="btn primary" data-act="remake" data-start="${start}" ${S.busy ? "disabled" : ""}>Ja, maak opnieuw</button>
         <button class="btn" data-act="cancel">Nee, laat staan</button></span></p>`
    : `<button class="btn" data-act="ask-remake" ${S.catalogue ? "" : "disabled"}>Maak deze week opnieuw</button>`;
  return `<h1>${start <= today() ? "Deze week" : "Het volgende menu"}</h1>
    <p class="facts">${esc(shortDate(start))} tot ${esc(shortDate(addDays(start, 6)))}</p>
    ${weekSwitch(start)}
    ${menu.problems?.length ? `<p class="note warn">Niet alles paste binnen je instellingen: ${esc(menu.problems.join("; "))}.</p>` : ""}
    <ul class="week">${items}</ul>
    <div class="row" style="margin-top:22px">
      <a class="btn primary" href="#boodschappen">Naar de boodschappenlijst</a>
      ${again}
      ${upcomingStart() ? "" : `<button class="btn" data-act="make" data-start="${next}" ${S.catalogue && !S.busy ? "" : "disabled"}>Maak het menu vanaf ${esc(shortDate(next))}</button>`}
    </div>`;
}

function listFor(start) {
  const menu = menus()[start];
  const recipes = menu.days.map(recipeOf).filter(Boolean);
  const checked = new Set(S.me.checks?.[start]?.keys || []);
  return buildList(recipes, S.settings, S.catalogue.manifest, checked);
}
function shoppingView() {
  const start = selectedStart();
  if (!start) return emptyWeek(today());
  if (!S.catalogue) return `<h1>Boodschappen</h1>` + noCatalogue();
  const list = listFor(start);
  const line = (i) => `<li class="${i.checked ? "done" : ""}"><label>
      <input type="checkbox" data-act="tick" data-start="${start}" data-key="${esc(i.key)}" ${i.checked ? "checked" : ""}>
      <span class="what">${esc(i.name)}${i.recipes.length ? `<span class="for">${i.recipes.length === 1 ? esc(i.recipes[0]) : `voor ${i.recipes.length} gerechten`}</span>` : ""}</span>
      <span class="amount">${esc(i.amount)}${i.also_unmeasured ? " +" : ""}</span></label></li>`;
  const cats = list.categories.map((c) => `<h3>${esc(c.name)}</h3><ul class="shop">${c.items.map(line).join("")}</ul>`).join("");
  const pantry = list.pantry.length
    ? `<details><summary>Waarschijnlijk al in huis (${list.pantry.length})</summary>
        <ul class="shop">${list.pantry.map((i) => `<li><label><span></span><span class="what">${esc(i.name)}</span><span class="amount">${esc(i.amount)}</span></label></li>`).join("")}</ul>
        <p class="hint">Wat je altijd in huis hebt, stel je in bij <a href="#instellingen">Instellingen</a>.</p></details>` : "";
  return `<h1>Boodschappen</h1>
    <p class="facts"><span class="count">${list.open} van ${list.count} nog te kopen</span> · ${esc(shortDate(start))} tot ${esc(shortDate(addDays(start, 6)))} · voor ${S.settings.persons}</p>
    ${weekSwitch(start)}
    ${list.count ? "" : `<p class="muted">Voor dit menu is er niets te kopen.</p>`}
    ${cats}
    <div style="margin-top:18px">${pantry}</div>
    <div class="row" style="margin-top:22px"><button class="btn" data-act="share" data-start="${start}">Deel of kopieer de lijst</button>
      ${list.open < list.count ? `<button class="btn quiet" data-act="untick" data-start="${start}">Alles weer aanvinkbaar maken</button>` : ""}</div>`;
}

// ---- settings
const COOKING = [
  { id: "snel", name: "Snel en eenvoudig", text: "Hoogstens 30 minuten op weekdagen, 45 in het weekend, en geen lange ingrediëntenlijsten.", set: { weekday_max_minutes: 30, weekend_max_minutes: 45, max_ingredients: 10 } },
  { id: "gewoon", name: "Gewoon", text: "Hoogstens 45 minuten op weekdagen. In het weekend mag het langer duren.", set: { weekday_max_minutes: 45, weekend_max_minutes: 0, max_ingredients: 0 } },
  { id: "graag", name: "Ik kook graag", text: "Tot een uur op weekdagen, en in het weekend zonder limiet.", set: { weekday_max_minutes: 60, weekend_max_minutes: 0, max_ingredients: 0 } },
];
const mixOf = (fish, vegetarian, poultry, meat, other) => ({
  fish: { min: fish[0], max: fish[1] }, vegetarian: { min: vegetarian[0], max: vegetarian[1] }, poultry: { min: poultry[0], max: poultry[1] },
  meat: { min: meat[0], max: meat[1] }, other: { min: other[0], max: other[1] },
});
const EATING = [
  { id: "alles", name: "Van alles wat", text: "Elke week minstens één keer vis en één keer vegetarisch, verder afwisselend.", mix: mixOf([1, 2], [1, 2], [0, 3], [0, 3], [0, 2]) },
  { id: "geenvis", name: "Geen vis", text: "Vlees, gevogelte en vegetarisch.", mix: mixOf([0, 0], [1, 3], [0, 3], [0, 4], [0, 2]) },
  { id: "visveg", name: "Geen vlees, wel vis", text: "Vis en vegetarisch.", mix: mixOf([2, 3], [3, 5], [0, 0], [0, 0], [0, 1]) },
  { id: "veg", name: "Vegetarisch", text: "Zeven dagen zonder vlees of vis.", mix: mixOf([0, 0], [7, 7], [0, 0], [0, 0], [0, 0]) },
];
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const cookingId = (s) => (!S.custom.cooking && COOKING.find((c) => Object.entries(c.set).every(([k, v]) => s[k] === v))?.id) || "zelf";
const eatingId = (s) => (!S.custom.eating && EATING.find((e) => same(e.mix, s.mix))?.id) || "zelf";

function choiceList(name, options, current, custom) {
  return `<div class="choices">${options.map((o) => `<label><input type="radio" name="${name}" value="${o.id}" ${o.id === current ? "checked" : ""}><b>${esc(o.name)}</b><span>${esc(o.text)}</span></label>`).join("")}
    ${custom ? `<label><input type="radio" name="${name}" value="zelf" ${current === "zelf" ? "checked" : ""}><b>Zelf instellen</b><span>${esc(custom)}</span></label>` : ""}</div>`;
}
const stepper = (key, value, label) => `<span class="stepper" role="group" aria-label="${esc(label)}">
    <button type="button" data-act="step" data-key="${key}" data-by="-1" aria-label="Minder">−</button><output>${value}</output>
    <button type="button" data-act="step" data-key="${key}" data-by="1" aria-label="Meer">+</button></span>`;

function welcomeView() {
  const s = S.settings;
  return `<section class="welcome"><h1>Welkom bij je weekmenu</h1>
    <p class="lead">Drie korte vragen, en dan staan er zeven gerechten voor je klaar. Je kunt alles later aanpassen.</p>
    <div class="field"><span class="label">Voor hoeveel mensen kook je?</span>${stepper("persons", s.persons, "Aantal personen")}</div>
    <div class="field"><span class="label">Hoe wil je koken?</span>${choiceList("cooking", COOKING, cookingId(s))}</div>
    <div class="field"><span class="label">Wat eet je?</span>${choiceList("eating", EATING, eatingId(s))}</div>
    ${S.catalogue ? "" : noCatalogue()}
    <p><button class="btn primary" data-act="begin" ${S.catalogue && !S.busy ? "" : "disabled"}>Maak mijn eerste weekmenu</button></p>
    <p class="foot">De recepten komen van Dagelijkse Kost (VRT). Voor de bereiding ga je met één tik naar hun site.</p></section>`;
}

function inviteView(first) {
  const inv = S.me.invite;
  const who = esc(inv.by) + (inv.name ? ` (${esc(inv.name)})` : "");
  if (first) {
    return `<section class="welcome"><h1>Samen één weekmenu?</h1>
      <p class="lead">${who} nodigt je uit om hun weekmenu en boodschappenlijst te delen.</p>
      <div class="row"><button class="btn primary" data-act="accept">Ja, doe mee</button><button class="btn" data-act="decline">Nee, ik maak mijn eigen menu</button></div></section>`;
  }
  return `<div class="note warn">${who} nodigt je uit om hun weekmenu te delen. Als je meedoet, zie je hun menu in plaats van het jouwe.
    <span class="row" style="margin-top:8px"><button class="btn primary" data-act="accept">Doe mee</button><button class="btn" data-act="decline">Nee, bedankt</button></span></div>`;
}

function chipField(key, title, hint, placeholder) {
  const values = S.settings[key];
  return `<div class="field"><label for="add-${key}">${esc(title)}</label>
    ${values.length ? `<ul class="chips">${values.map((v, i) => `<li>${esc(v)}<button type="button" data-act="chip-remove" data-key="${key}" data-index="${i}" aria-label="Verwijder ${esc(v)}">×</button></li>`).join("")}</ul>` : ""}
    <form class="add" data-form="chip" data-key="${key}"><input type="text" id="add-${key}" placeholder="${esc(placeholder)}" autocomplete="off" maxlength="40">
      <button class="btn">Voeg toe</button></form>
    <p class="hint">${esc(hint)}</p></div>`;
}

function settingsView() {
  const s = S.settings, cook = cookingId(s), eat = eatingId(s), h = S.me.household;
  const sumMin = TAGS.reduce((n, t) => n + s.mix[t].min, 0), sumMax = TAGS.reduce((n, t) => n + s.mix[t].max, 0);
  const custom = cook === "zelf" ? `
    <div class="field"><label for="wd">Hoogstens zoveel minuten op weekdagen</label><input type="number" id="wd" data-num="weekday_max_minutes" min="10" max="600" value="${s.weekday_max_minutes}"></div>
    <div class="field"><label for="we">Hoogstens zoveel minuten in het weekend</label><input type="number" id="we" data-num="weekend_max_minutes" min="0" max="600" value="${s.weekend_max_minutes}"><p class="hint">0 betekent: geen limiet.</p></div>
    <div class="field"><label for="mi">Hoogstens zoveel ingrediënten per gerecht</label><input type="number" id="mi" data-num="max_ingredients" min="0" max="60" value="${s.max_ingredients}"><p class="hint">0 betekent: geen limiet.</p></div>` : "";
  const mix = eat === "zelf" ? `<p class="hint">Hoeveel keer per week mag elk soort gerecht voorkomen?</p><ul class="mix">
      ${TAGS.map((t) => `<li><b>${esc(TAG_NL[t])}</b>
        <span><span class="cap">minstens</span>${stepper(`mix.${t}.min`, s.mix[t].min, `Minstens ${TAG_NL[t]}`)}</span>
        <span><span class="cap">hoogstens</span>${stepper(`mix.${t}.max`, s.mix[t].max, `Hoogstens ${TAG_NL[t]}`)}</span></li>`).join("")}</ul>
      ${sumMin > 7 ? `<p class="bad">Samen is dat minstens ${sumMin} gerechten, en een week heeft er zeven.</p>` : sumMax < 7 ? `<p class="bad">Samen is dat hoogstens ${sumMax} gerechten: te weinig voor zeven dagen.</p>` : ""}` : "";
  return `<h1>Instellingen</h1>
    <p class="note">Wat je hier verandert, geldt voor het volgende menu. Wil je het meteen zien? <a href="#week">Maak deze week opnieuw</a>.</p>
    <h2>Koken</h2>
    <div class="field"><span class="label">Voor hoeveel mensen kook je?</span>${stepper("persons", s.persons, "Aantal personen")}<p class="hint">De boodschappenlijst past zich meteen aan.</p></div>
    <div class="field"><span class="label">Hoe wil je koken?</span>${choiceList("cooking", COOKING, cook, "Zelf de minuten en het aantal ingrediënten kiezen.")}</div>${custom}
    <h2>Wat eet je?</h2>
    ${choiceList("eating", EATING, eat, "Zelf kiezen hoe vaak vis, vegetarisch, gevogelte en vlees.")}${mix}
    <label class="check"><input type="checkbox" data-bool="strict_vegetarian" ${s.strict_vegetarian ? "checked" : ""}><span>Vegetarisch is streng: ook geen bouillon, gelatine of vissaus van dieren</span></label>
    <label class="check"><input type="checkbox" data-bool="season_filter" ${s.season_filter ? "checked" : ""}><span>Gerechten van het seizoen: geen barbecue in de winter, geen stoofpot in de zomer</span></label>
    <label class="check"><input type="checkbox" data-bool="everyday_only" ${s.everyday_only ? "checked" : ""}><span>Alleen gewone ingrediënten: geen wild, kreeft of truffel</span></label>
    ${chipField("exclusions", "Liever niet", "Een gerecht met zo'n woord in de naam of de ingrediënten komt niet op het menu. Bijvoorbeeld: koriander, spruiten, pinda.", "Wat lust je niet?")}
    <h2>Boodschappen</h2>
    ${chipField("staples", "Altijd in huis", "Staat apart onderaan de boodschappenlijst.", "Bijvoorbeeld: rijst")}
    ${chipField("weekly_extras", "Elke week kopen", "Komt op elke boodschappenlijst, ook al staat het in geen enkel recept.", "Bijvoorbeeld: koffie")}
    <h2>Samen gebruiken</h2>
    <p>Wie hier bij staat, ziet hetzelfde menu en dezelfde boodschappenlijst.</p>
    <ul class="chips">${h.members.map((m) => `<li>${esc(m)}${m === S.me.email ? " (jij)" : `<button type="button" data-act="member-remove" data-email="${esc(m)}" aria-label="Verwijder ${esc(m)}">×</button>`}</li>`).join("")}
      ${h.invited.map((m) => `<li>${esc(m)} (uitgenodigd)<button type="button" data-act="invite-remove" data-email="${esc(m)}" aria-label="Trek uitnodiging voor ${esc(m)} in">×</button></li>`).join("")}</ul>
    <form class="add" data-form="invite"><input type="email" id="invite-email" placeholder="E-mailadres van je huisgenoot" autocomplete="off" required><button class="btn">Nodig uit</button></form>
    <p class="hint">Je huisgenoot moet ook toegang hebben tot deze site. Vraag dat aan wie jou de link gaf.</p>
    <p class="foot">Aangemeld als ${esc(S.me.email)}. De recepten komen van <a href="https://dagelijksekost.vrt.be" target="_blank" rel="noopener">Dagelijkse Kost</a> (VRT);
      ${S.me.catalogue ? `${S.me.catalogue.count} hoofdgerechten, bijgewerkt op ${esc(shortDate(S.me.catalogue.updated.slice(0, 10)))}.` : "nog geen recepten geladen."}</p>`;
}

// ---------------------------------------------------------------- saving settings and ticks
let settingsTimer, ticksTimer;
function settingsChanged(now = false) {
  if (!S.me.settings && !now) return;          // first visit: nothing is stored until the first menu is made
  S.me.settings = S.settings;
  clearTimeout(settingsTimer);
  const save = () => api("PUT", "/settings", S.settings).catch(report);
  if (now) return save();
  settingsTimer = setTimeout(save, 600);
}
function setSetting(path, value) {
  const keys = path.split(".");
  let target = S.settings;
  for (const k of keys.slice(0, -1)) target = target[k];
  target[keys[keys.length - 1]] = value;
  S.settings = effectiveSettings(S.settings, S.me.catalogue);      // keeps every value inside its limits
  settingsChanged();
  render();
}
function tick(start, key, on) {
  const keys = new Set(S.me.checks?.[start]?.keys || []);
  if (on) keys.add(key); else keys.delete(key);
  (S.me.checks ??= {})[start] = { keys: [...keys] };
  clearTimeout(ticksTimer);
  ticksTimer = setTimeout(() => api("PUT", `/checks/${start}`, S.me.checks[start]).catch(report), 500);
}

async function shareList(start) {
  const list = listFor(start);
  const text = list.categories.map((c) => {
    const open = c.items.filter((i) => !i.checked);
    return open.length ? `${c.name}\n${open.map((i) => `- ${i.name}${i.amount ? " (" + i.amount + ")" : ""}`).join("\n")}` : "";
  }).filter(Boolean).join("\n\n");
  if (!text) return toast("Alles is al afgevinkt.");
  try {
    if (navigator.share) await navigator.share({ title: "Boodschappen", text });
    else { await navigator.clipboard.writeText(text); toast("De lijst is gekopieerd."); }
  } catch (e) {
    if (e.name !== "AbortError") toast("Delen lukte niet op dit toestel.");
  }
}

// ---------------------------------------------------------------- events
async function act(el) {
  const d = el.dataset;
  switch (d.act) {
    case "reload": return location.reload();
    case "make": return makeMenu(d.start);
    case "ask-remake": S.confirmNew = true; return render();
    case "cancel": S.confirmNew = false; return render();
    case "remake": return makeMenu(d.start, menus()[d.start]);
    case "swap": return swapDay(d.start, d.date);
    case "week": S.week = d.start; S.confirmNew = false; return render();
    case "share": return shareList(d.start);
    case "untick":
      S.me.checks[d.start] = { keys: [] };
      render();
      return api("PUT", `/checks/${d.start}`, { keys: [] }).catch(report);
    case "step": {
      const keys = d.key.split(".");
      const next = keys.reduce((o, k) => o[k], S.settings) + Number(d.by);
      const [lo, hi] = d.key === "persons" ? [1, 20] : [0, 7];
      return next < lo || next > hi ? undefined : setSetting(d.key, next);
    }
    case "chip-remove": {
      const values = [...S.settings[d.key]];
      values.splice(Number(d.index), 1);
      return setSetting(d.key, values);
    }
    case "begin":
      await settingsChanged(true);
      await makeMenu(today());
      location.hash = "#vandaag";
      return render();
    case "accept":
    case "decline":
      try {
        await api("POST", `/invite/${d.act}`, {});
        await loadState();
        render();
      } catch (e) { report(e); }
      return;
    case "member-remove":
    case "invite-remove":
      try {
        await api("DELETE", `/${d.act === "member-remove" ? "member" : "invite"}/${encodeURIComponent(d.email)}`);
        await loadState();
        render();
      } catch (e) { report(e); }
      return;
  }
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-act]");
  if (el && el.tagName !== "INPUT") { e.preventDefault(); act(el); }
});
document.addEventListener("change", (e) => {
  const el = e.target, d = el.dataset;
  if (d.act === "tick") {
    tick(d.start, d.key, el.checked);
    return render();
  }
  if (el.name === "cooking") {
    const preset = COOKING.find((c) => c.id === el.value);
    S.custom.cooking = !preset;
    if (preset) Object.assign(S.settings, preset.set);
    settingsChanged();
    return render();
  }
  if (el.name === "eating") {
    const preset = EATING.find((x) => x.id === el.value);
    S.custom.eating = !preset;
    if (preset) S.settings.mix = structuredClone(preset.mix);
    settingsChanged();
    return render();
  }
  if (d.bool) return setSetting(d.bool, el.checked);
  if (d.num && el.value !== "") {
    const value = Math.min(Number(el.max), Math.max(Number(el.min), Math.round(Number(el.value))));
    return setSetting(d.num, value);
  }
});
document.addEventListener("submit", async (e) => {
  const form = e.target.closest("[data-form]");
  if (!form) return;
  e.preventDefault();
  const input = form.querySelector("input");
  const value = input.value.trim();
  if (!value) return;
  if (form.dataset.form === "chip") {
    const key = form.dataset.key;
    if (!S.settings[key].some((v) => v.toLowerCase() === value.toLowerCase())) setSetting(key, [...S.settings[key], value]);
    else render();
    return document.getElementById("add-" + key)?.focus();
  }
  if (form.dataset.form === "invite") {
    try {
      await api("POST", "/invite", { email: value });
      await loadState();
      render();
      toast("Uitnodiging klaargezet. Je huisgenoot ziet ze bij het volgende bezoek.");
    } catch (err) { report(err); }
  }
});
// A photo that does not load makes room for the letter underneath it.
document.addEventListener("error", (e) => { if (e.target.tagName === "IMG") e.target.remove(); }, true);
window.addEventListener("hashchange", () => {
  S.confirmNew = false;
  render();
  $("#main").focus({ preventScroll: true });
  window.scrollTo(0, 0);
});
// A housemate may have changed the menu or ticked something off: look again when the page comes back into view.
document.addEventListener("visibilitychange", async () => {
  if (document.visibilityState !== "visible" || !S.me?.settings || S.busy) return;
  if (document.activeElement?.matches("input[type=text], input[type=email], input[type=number]")) return;
  try {
    await loadState();
    await loadCatalogue();
    render();
  } catch (e) {
    if (e.kind === "signin") showSignin();
  }
});

start();
