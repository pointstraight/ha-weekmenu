// Choosing a week menu by rules, in the browser.
// A port of selector.py from the Weekmenu app (the part without AI). The rules are hard:
// time limit per day, mix per type, exclusions, season, everyday ingredients, no repeats.
import { addDays, diffDays, makeRng, month, plain, weekday, wordRegex } from "./text.js";

export const TAGS = ["fish", "vegetarian", "poultry", "meat", "other"];
export const TAG_NL = { fish: "vis", vegetarian: "vegetarisch", poultry: "gevogelte", meat: "vlees", other: "gemengd" };
export const DAY_NAMES = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"];
const WINTER_MONTHS = new Set([10, 11, 12, 1, 2, 3]);
const SUMMER_MONTHS = new Set([5, 6, 7, 8, 9]);

/** What a household can set, with the values a new household starts from. */
export const LOCAL_DEFAULTS = {
  mix: { fish: { min: 1, max: 2 }, vegetarian: { min: 1, max: 2 }, poultry: { min: 0, max: 3 }, meat: { min: 0, max: 3 }, other: { min: 0, max: 2 } },
  weekday_max_minutes: 45,
  weekend_max_minutes: 0,        // 0 = no limit
  long_days: [5, 6],
  unknown_time: "long_days",     // never | long_days | any
  no_repeat_weeks: 8,
  exclusions: [],
  season_filter: true,
  everyday_only: true,
  strict_vegetarian: false,
  max_ingredients: 0,            // 0 = no limit; a low number keeps the cooking simple
  persons: 4,
  staples: [],
  weekly_extras: [],
};

/** Settings of a household on top of the catalogue's defaults; anything odd falls back to the default. */
export function effectiveSettings(saved, manifest) {
  const base = structuredClone({ ...LOCAL_DEFAULTS, ...(manifest?.defaults || {}) });
  const s = { ...base };
  const int = (v, lo, hi, d) => (Number.isInteger(v) && v >= lo && v <= hi ? v : d);
  const words = (v, d) => (Array.isArray(v) ? v.map((x) => String(x).trim()).filter(Boolean).slice(0, 200) : d);
  const src = saved && typeof saved === "object" ? saved : {};
  for (const tag of TAGS) {
    const m = src.mix?.[tag] || {};
    const min = int(m.min, 0, 7, base.mix[tag].min);
    s.mix[tag] = { min, max: Math.max(min, int(m.max, 0, 7, base.mix[tag].max)) };
  }
  s.weekday_max_minutes = int(src.weekday_max_minutes, 10, 600, base.weekday_max_minutes);
  s.weekend_max_minutes = int(src.weekend_max_minutes, 0, 600, base.weekend_max_minutes);
  s.long_days = Array.isArray(src.long_days) ? [...new Set(src.long_days.filter((d) => Number.isInteger(d) && d >= 0 && d <= 6))] : base.long_days;
  s.unknown_time = ["never", "long_days", "any"].includes(src.unknown_time) ? src.unknown_time : base.unknown_time;
  s.no_repeat_weeks = int(src.no_repeat_weeks, 0, 52, base.no_repeat_weeks);
  s.max_ingredients = int(src.max_ingredients, 0, 60, base.max_ingredients);
  s.persons = int(src.persons, 1, 20, base.persons);
  for (const key of ["season_filter", "everyday_only", "strict_vegetarian"]) s[key] = typeof src[key] === "boolean" ? src[key] : base[key];
  s.exclusions = words(src.exclusions, base.exclusions).map((w) => w.toLowerCase());
  s.staples = words(src.staples, base.staples);
  s.weekly_extras = words(src.weekly_extras, base.weekly_extras);
  return s;
}

export const tagOf = (rec) => TAGS[rec.t] || "other";
export function effectiveTag(rec, settings) {
  const tag = tagOf(rec);
  return tag === "vegetarian" && settings.strict_vegetarian && !rec.v ? "other" : tag;
}

/** Maximum minutes for a date, or null for no limit. */
export function dayLimit(day, settings) {
  if (settings.long_days.includes(weekday(day))) return settings.weekend_max_minutes || null;
  return settings.weekday_max_minutes;
}

export function fits(rec, day, settings) {
  if (rec.m == null) {
    const policy = settings.unknown_time;
    return policy === "any" || (policy === "long_days" && settings.long_days.includes(weekday(day)));
  }
  const limit = dayLimit(day, settings);
  return limit === null || rec.m <= limit;
}

function seasonRegex(settings, words, when) {
  if (!settings.season_filter) return null;
  if (WINTER_MONTHS.has(month(when))) return wordRegex(words?.winter);
  if (SUMMER_MONTHS.has(month(when))) return wordRegex(words?.summer);
  return null;
}

const ingredientText = (rec) => (rec._ings ??= plain(rec.l.map((l) => l[0] + (l[5] ? " " + l[5] : "")).join(" \n ")));
const nameText = (rec) => (rec._name ??= plain(rec.n));

/** Slugs used in menus of the last `no_repeat_weeks` weeks. menus: { start: { days: [{ date, s }] } } */
export function recentSlugs(menus, settings, today) {
  const out = new Set();
  if (!settings.no_repeat_weeks) return out;
  const since = addDays(today, -7 * settings.no_repeat_weeks);
  for (const menu of Object.values(menus || {})) {
    for (const d of menu?.days || []) if (d.s && d.date >= since) out.add(d.s);
  }
  return out;
}

/** Recipes that may be proposed at all. `when` is the first day of the menu (decides the season). */
export function loadPool(recipes, settings, words, { skip = new Set(), when, stats = {} } = {}) {
  const exclusions = settings.exclusions.map(plain).filter(Boolean);
  const seasonRx = seasonRegex(settings, words, when);
  const rareRx = settings.everyday_only ? wordRegex(words?.rare) : null;
  Object.assign(stats, { total: recipes.length, excluded: 0, season: 0, rare: 0, recent: 0, long: 0 });
  const pool = [];
  for (const r of recipes) {
    const name = nameText(r), ings = ingredientText(r);
    if (exclusions.some((w) => name.includes(w) || ings.includes(w))) stats.excluded++;
    else if (seasonRx && seasonRx.test(name + " \n " + plain(r.k))) stats.season++;
    else if (rareRx && rareRx.test(name + " \n " + ings)) stats.rare++;
    else if (settings.max_ingredients && r.l.length > settings.max_ingredients) stats.long++;
    else if (skip.has(r.s)) stats.recent++;
    else {
      r.etag = effectiveTag(r, settings);
      pool.push(r);
    }
  }
  stats.pool = pool.length;
  return pool;
}

function counter(plan) {
  const counts = Object.fromEntries(TAGS.map((t) => [t, 0]));
  for (const r of plan.values()) counts[r.etag]++;
  return counts;
}

/** Rule violations in Dutch, for the screen. Empty = all rules met. plan: Map(date -> recipe) */
export function check(plan, days, settings) {
  const problems = [];
  const counts = counter(plan);
  for (const d of days) {
    if (!plan.has(d)) problems.push(`geen gerecht gevonden voor ${DAY_NAMES[weekday(d)]}`);
    else if (!fits(plan.get(d), d, settings)) problems.push(`${plan.get(d).n} past niet binnen de tijd op ${DAY_NAMES[weekday(d)]}`);
  }
  for (const tag of TAGS) {
    const { min, max } = settings.mix[tag];
    if (counts[tag] < min) problems.push(`minimum ${TAG_NL[tag]} niet gehaald (${counts[tag]}/${min})`);
    if (counts[tag] > max) problems.push(`te veel ${TAG_NL[tag]} (${counts[tag]}/${max})`);
  }
  const slugs = [...plan.values()].map((r) => r.s);
  if (slugs.length !== new Set(slugs).size) problems.push("zelfde gerecht twee keer");
  return problems;
}

/** Randomised search for a plan that meets the rules. Returns { plan: Map(date -> recipe), problems }. */
export function pick(pool, days, settings, rng, fixed = new Map(), attempts = 250) {
  const byTag = Object.fromEntries(TAGS.map((t) => [t, pool.filter((r) => r.etag === t)]));
  const mix = settings.mix;
  let best = null, bestScore = null;
  for (let i = 0; i < attempts; i++) {
    const plan = new Map(fixed);
    const used = new Set([...plan.values()].map((r) => r.s));
    const counts = counter(plan);
    const free = rng.shuffle(days.filter((d) => !plan.has(d)));
    const needs = [];
    for (const t of TAGS) for (let k = 0; k < Math.max(0, mix[t].min - counts[t]); k++) needs.push(t);
    rng.shuffle(needs);
    for (const tag of needs) {             // the required types first: short days have fewer options
      const options = [];
      for (const d of free) {
        if (plan.has(d)) continue;
        const cands = byTag[tag].filter((r) => !used.has(r.s) && fits(r, d, settings));
        if (cands.length) options.push([d, cands]);
      }
      if (!options.length) continue;
      const [d, cands] = rng.choice(options);
      const r = rng.choice(cands);
      plan.set(d, r);
      used.add(r.s);
      counts[tag]++;
    }
    for (const d of free.filter((x) => !plan.has(x)).sort()) {
      const open = TAGS.filter((t) => counts[t] < mix[t].max);
      const near = new Set([addDays(d, -1), addDays(d, 1)].filter((n) => plan.has(n)).map((n) => plan.get(n).etag));
      const varied = open.filter((t) => !near.has(t));
      const from = (tags) => tags.flatMap((t) => byTag[t].filter((r) => !used.has(r.s) && fits(r, d, settings)));
      let cands = from(varied.length ? varied : open);
      if (!cands.length) cands = from(open);
      if (!cands.length) cands = pool.filter((r) => !used.has(r.s) && fits(r, d, settings));   // relax the mix before leaving a day empty
      if (!cands.length) continue;
      const r = rng.choice(cands);
      plan.set(d, r);
      used.add(r.s);
      counts[r.etag]++;
    }
    const problems = check(plan, days, settings);
    const ordered = [...plan.keys()].sort();
    let same = 0;
    for (let k = 1; k < ordered.length; k++) {
      if (diffDays(ordered[k], ordered[k - 1]) === 1 && plan.get(ordered[k]).etag === plan.get(ordered[k - 1]).etag) same++;
    }
    const score = [problems.length, same];
    if (!best || score[0] < bestScore[0] || (score[0] === bestScore[0] && score[1] < bestScore[1])) {
      best = { plan, problems };
      bestScore = score;
      if (score[0] === 0 && score[1] === 0) break;
    }
  }
  return best || { plan: new Map(), problems: ["geen recepten beschikbaar"] };
}

/** First day of a new menu: the day after the last menu ends, but never before today. */
export function nextStart(menus, today) {
  const starts = Object.keys(menus || {}).sort();
  const last = starts[starts.length - 1];
  const after = last ? addDays(last, 7) : today;
  return after > today ? after : today;
}

const asMenu = (start, days, plan, problems, shown) => ({
  start,
  // name, time, type and photo are kept with the day, so a menu can be shown before the catalogue has loaded
  days: days.filter((d) => plan.has(d)).map((d) => {
    const r = plan.get(d);
    return { date: d, s: r.s, n: r.n, m: r.m, t: r.t, i: r.i };
  }),
  problems,
  shown: [...shown],
  created: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
});

/**
 * A new menu of 7 days from `start`. `previous` is the menu being replaced, if any: its dishes do not come straight back.
 * Returns the menu document that is stored: { start, days: [{ date, s, n, m, t, i }], problems, shown, created }.
 */
export function generate(catalogue, settings, menus, { start, today, previous = null, seed } = {}) {
  const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
  const rng = makeRng(seed);
  const others = Object.fromEntries(Object.entries(menus || {}).filter(([k]) => k !== start));
  const recent = recentSlugs(others, settings, today);
  const before = new Set(previous?.shown || (previous?.days || []).map((d) => d.s));
  const stats = {};
  let pool = loadPool(catalogue.recipes, settings, catalogue.manifest.words, { skip: new Set([...recent, ...before]), when: start, stats });
  if (pool.length < 7 && before.size) pool = loadPool(catalogue.recipes, settings, catalogue.manifest.words, { skip: recent, when: start, stats });
  const { plan, problems } = pick(pool, days, settings, rng);
  const menu = asMenu(start, days, plan, problems, new Set([...before, ...[...plan.values()].map((r) => r.s)]));
  menu.pool = stats.pool;
  return menu;
}

/** Swap one day for another dish, keeping the week's rules where possible. Returns the changed menu; throws when nothing fits. */
export function replaceDay(catalogue, settings, menus, menu, day, { today, wantTag = null, seed } = {}) {
  const days = Array.from({ length: 7 }, (_, i) => addDays(menu.start, i));
  if (!days.includes(day)) throw new Error("dag hoort niet bij dit menu");
  const bySlug = catalogue.bySlug;
  const shown = new Set([...(menu.shown || []), ...menu.days.map((d) => d.s)]);
  const others = Object.fromEntries(Object.entries(menus || {}).filter(([k]) => k !== menu.start));
  let pool = loadPool(catalogue.recipes, settings, catalogue.manifest.words, { skip: new Set([...recentSlugs(others, settings, today), ...shown]), when: menu.start });
  if (wantTag && TAGS.includes(wantTag)) {
    const narrowed = pool.filter((r) => r.etag === wantTag);
    if (narrowed.length) pool = narrowed;
  }
  const fixed = new Map();
  for (const d of menu.days) {
    const rec = bySlug.get(d.s);
    if (d.date === day || !rec) continue;
    rec.etag = effectiveTag(rec, settings);
    fixed.set(d.date, rec);
  }
  const { plan, problems } = pick(pool, days, settings, makeRng(seed), fixed, 120);
  if (!plan.has(day)) throw new Error("geen ander gerecht gevonden dat aan de regels voldoet");
  const next = asMenu(menu.start, days, plan, problems, new Set([...shown, plan.get(day).s]));
  // days whose recipe has left the catalogue keep their place
  for (const d of menu.days) if (d.date !== day && !plan.has(d.date)) next.days.push(d);
  next.days.sort((a, b) => (a.date < b.date ? -1 : 1));
  next.created = menu.created;
  next.changed = new Date().toISOString().replace(/\.\d+Z$/, "Z");
  return next;
}
