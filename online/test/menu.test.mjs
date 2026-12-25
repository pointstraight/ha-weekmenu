// The menu rules in the browser: the same promises the Weekmenu app makes on the Pi.
import assert from "node:assert/strict";
import { test } from "node:test";
import { LOCAL_DEFAULTS, TAGS, effectiveSettings, effectiveTag, fits, generate, loadPool, nextStart, replaceDay } from "../public/logic/menu.js";
import { addDays, makeRng, weekday } from "../public/logic/text.js";

const WORDS = { winter: ["barbecue*", "zomer*"], summer: ["stoofpot*", "winter*"], rare: ["rog", "*truffel*", "kreeft*"] };

function catalogue(n = 400, seed = 1) {
  const rng = makeRng(seed);
  const recipes = [];
  for (let i = 0; i < n; i++) {
    const tag = rng.choice(["fish", "vegetarian", "poultry", "meat", "meat", "other"]);
    const minutes = rng.choice([20, 25, 30, 35, 40, 45, 50, 60, 75, 90, 120, null]);
    const lines = Array.from({ length: 4 + (i % 12) }, (_, k) => [`ingrediënt ${k}`, 100, "g", `ingredient ${k}`, 0]);
    recipes.push({ s: `s${i}`, n: `Gerecht ${i} ${tag}`, m: minutes, t: TAGS.indexOf(tag), v: tag === "vegetarian" && i % 2 ? 1 : 0, i: "", y: 4, b: "", k: "", l: lines });
  }
  return { manifest: { words: WORDS, defaults: {} }, recipes, bySlug: new Map(recipes.map((r) => [r.s, r])) };
}
const settingsOf = (changes = {}) => effectiveSettings(changes, { defaults: {} });

function assertRules(cat, menu, settings) {
  assert.deepEqual(menu.problems, [], JSON.stringify(menu));
  assert.equal(menu.days.length, 7);
  assert.equal(new Set(menu.days.map((d) => d.s)).size, 7);
  const counts = Object.fromEntries(TAGS.map((t) => [t, 0]));
  for (const d of menu.days) {
    const rec = cat.bySlug.get(d.s);
    assert.ok(fits(rec, d.date, settings), `${rec.n} on ${d.date}`);
    if (!settings.long_days.includes(weekday(d.date))) assert.ok(rec.m !== null && rec.m <= settings.weekday_max_minutes);
    counts[effectiveTag(rec, settings)]++;
  }
  for (const tag of TAGS) assert.ok(counts[tag] >= settings.mix[tag].min && counts[tag] <= settings.mix[tag].max, `${tag}: ${counts[tag]}`);
  return counts;
}

test("the default rules hold week after week, without a repeat", () => {
  const cat = catalogue(), settings = settingsOf(), menus = {}, seen = new Set();
  const today = "2026-11-30";
  for (let week = 0; week < 8; week++) {
    const start = nextStart(menus, today);
    assert.equal(start, addDays(today, 7 * week));
    const menu = generate(cat, settings, menus, { start, today, seed: week });
    assertRules(cat, menu, settings);
    for (const d of menu.days) {
      assert.ok(!seen.has(d.s), "dish repeated within the no-repeat window");
      seen.add(d.s);
    }
    menus[start] = menu;
  }
});

test("a household's own mix and time limits are followed", () => {
  const cat = catalogue();
  const mixes = [
    { fish: { min: 2, max: 2 }, vegetarian: { min: 3, max: 3 }, poultry: { min: 0, max: 2 }, meat: { min: 0, max: 2 }, other: { min: 0, max: 0 } },
    { fish: { min: 0, max: 0 }, vegetarian: { min: 7, max: 7 }, poultry: { min: 0, max: 0 }, meat: { min: 0, max: 0 }, other: { min: 0, max: 0 } },
    { fish: { min: 1, max: 1 }, vegetarian: { min: 0, max: 1 }, poultry: { min: 2, max: 3 }, meat: { min: 2, max: 3 }, other: { min: 0, max: 1 } },
  ];
  for (const [i, mix] of mixes.entries()) {
    for (const limits of [{ weekday_max_minutes: 30, weekend_max_minutes: 60 }, { weekday_max_minutes: 45, weekend_max_minutes: 0, long_days: [2, 6] }]) {
      const settings = settingsOf({ mix, ...limits });
      for (let seed = 0; seed < 5; seed++) {
        const menu = generate(cat, settings, {}, { start: "2026-12-01", today: "2026-11-30", seed: seed + 10 * i });
        const counts = assertRules(cat, menu, settings);
        if (i === 1) assert.equal(counts.vegetarian, 7);
      }
    }
  }
});

test("filters: exclusions, season, everyday ingredients, simple cooking, strict vegetarian", () => {
  const cat = catalogue(60);
  const put = (i, changes) => Object.assign(cat.recipes[i], changes);
  put(0, { n: "Barbecue van kip" });
  put(1, { n: "Stoofpotje van rund" });
  put(2, { n: "Pasta", l: [["truffelolie", 1, "el", "truffelolie", 6]] });
  put(3, { n: "Gebakken rog" });
  put(4, { n: "Roggebrood met kaas" });
  put(5, { n: "Vis", l: [["pindakaas", 2, "el", "pindakaas", 6]] });
  put(6, { n: "Salade", k: "zomerse keuken" });
  put(7, { n: "Crème van pompoen", l: [["Crème fraîche", 1, "dl", "creme fraiche", 3]] });
  const names = (settings, when) => new Set(loadPool(cat.recipes, settings, WORDS, { when }).map((r) => r.n));

  const winter = names(settingsOf(), "2026-12-01");
  assert.ok(!winter.has("Barbecue van kip") && !winter.has("Salade"), "out of season in winter");
  assert.ok(winter.has("Stoofpotje van rund"));
  assert.ok(!winter.has("Pasta") && !winter.has("Gebakken rog"), "uncommon ingredients");
  assert.ok(winter.has("Roggebrood met kaas"), "rog is not rogge");
  const summer = names(settingsOf(), "2026-07-01");
  assert.ok(summer.has("Barbecue van kip") && !summer.has("Stoofpotje van rund"));
  const april = names(settingsOf(), "2026-04-10");
  assert.ok(april.has("Barbecue van kip") && april.has("Stoofpotje van rund"), "between the seasons nothing is filtered");
  const open = names(settingsOf({ season_filter: false, everyday_only: false }), "2026-12-01");
  assert.ok(open.has("Barbecue van kip") && open.has("Pasta") && open.has("Gebakken rog"));

  const picky = names(settingsOf({ exclusions: ["Pinda", "creme"] }), "2026-12-01");
  assert.ok(!picky.has("Vis") && !picky.has("Crème van pompoen"), "a word in name or ingredients, accents ignored");

  const stats = {};
  const simple = loadPool(cat.recipes, settingsOf({ max_ingredients: 8 }), WORDS, { when: "2026-12-01", stats });
  assert.ok(simple.length > 0 && simple.every((r) => r.l.length <= 8));
  assert.ok(stats.long > 0);
  assert.equal(stats.pool, simple.length);

  const strict = settingsOf({ strict_vegetarian: true });
  const veg = cat.recipes.filter((r) => TAGS[r.t] === "vegetarian");
  assert.ok(veg.some((r) => effectiveTag(r, strict) === "other") && veg.some((r) => effectiveTag(r, strict) === "vegetarian"));
  assert.ok(veg.every((r) => effectiveTag(r, settingsOf()) === "vegetarian"));
});

test("swapping a day keeps the other days and the rules", () => {
  const cat = catalogue(), settings = settingsOf(), today = "2026-11-30";
  let menu = generate(cat, settings, {}, { start: "2026-12-01", today, seed: 3 });
  const menus = { "2026-12-01": menu };
  const shown = new Set(menu.days.map((d) => d.s));
  for (let n = 0; n < 12; n++) {
    const day = menu.days[n % 7].date;
    const next = replaceDay(cat, settings, menus, menu, day, { today, seed: n });
    for (const d of menu.days) {
      const now = next.days.find((x) => x.date === d.date);
      if (d.date === day) assert.ok(!shown.has(now.s), "a dish that was already shown this week does not come back");
      else assert.equal(now.s, d.s);
    }
    assertRules(cat, next, settings);
    shown.add(next.days.find((x) => x.date === day).s);
    menu = menus["2026-12-01"] = next;
  }
  const fish = replaceDay(cat, settings, menus, menu, menu.days[5].date, { today, wantTag: "fish", seed: 1 });
  assert.equal(TAGS[cat.bySlug.get(fish.days[5].s).t], "fish");
  assert.throws(() => replaceDay(cat, settings, menus, menu, "2027-01-01", { today }), /hoort niet/);
});

test("making the same week again gives other dishes", () => {
  const cat = catalogue(), settings = settingsOf(), today = "2026-11-30";
  const first = generate(cat, settings, {}, { start: "2026-12-01", today, seed: 1 });
  const again = generate(cat, settings, { "2026-12-01": first }, { start: "2026-12-01", today, previous: first, seed: 2 });
  const before = new Set(first.days.map((d) => d.s));
  assert.ok(again.days.every((d) => !before.has(d.s)));
  assertRules(cat, again, settings);
});

test("a small or empty catalogue gives an honest result", () => {
  const settings = settingsOf();
  const empty = generate({ manifest: { words: WORDS }, recipes: [], bySlug: new Map() }, settings, {}, { start: "2026-12-01", today: "2026-11-30" });
  assert.equal(empty.days.length, 0);
  assert.ok(empty.problems.length > 0);
  const tiny = catalogue(5);
  const menu = generate(tiny, settings, {}, { start: "2026-12-01", today: "2026-11-30", seed: 1 });
  assert.ok(menu.days.length <= 5 && menu.problems.length > 0);
});

test("settings: defaults from the catalogue, odd values ignored", () => {
  const manifest = { defaults: { persons: 4, staples: ["zout", "peper"], weekday_max_minutes: 45 } };
  const s = effectiveSettings({ persons: 2, weekday_max_minutes: "snel", mix: { fish: { min: 3, max: 1 } }, exclusions: [" Koriander ", ""], long_days: [6, 6, 9] }, manifest);
  assert.equal(s.persons, 2);
  assert.equal(s.weekday_max_minutes, 45);
  assert.deepEqual(s.mix.fish, { min: 3, max: 3 });
  assert.deepEqual(s.mix.meat, LOCAL_DEFAULTS.mix.meat);
  assert.deepEqual(s.exclusions, ["koriander"]);
  assert.deepEqual(s.long_days, [6]);
  assert.deepEqual(s.staples, ["zout", "peper"]);
  assert.deepEqual(effectiveSettings(null, manifest).staples, ["zout", "peper"]);
  assert.equal(nextStart({ "2026-11-01": {} }, "2026-11-30"), "2026-11-30");
  assert.equal(nextStart({ "2026-11-28": {} }, "2026-11-30"), "2026-12-05");
});
