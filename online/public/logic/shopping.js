// Shopping list of a week menu, in the browser.
// The ingredient lines arrive already parsed by the Weekmenu app on the Pi (name, amount, unit,
// merge key, category). Here they are scaled to the household, merged and formatted, exactly as
// shopping.py does it. A line is [name, base amount | null, unit | null, key, category index, note?].
import { mergeKey } from "./text.js";

/** Python's round(): halves go to the even neighbour. */
function pyRound(x) {
  const f = Math.floor(x);
  const diff = x - f;
  if (Math.abs(diff - 0.5) < 1e-9) return f % 2 === 0 ? f : f + 1;
  return Math.round(x);
}
const dec = (value) => value.toFixed(2).replace(/0+$/, "").replace(/\.$/, "").replace(".", ",");

/** { g: 800, "": 3 } -> "800 g + 3". exact keeps quarters (one recipe); otherwise counts are rounded up (for buying). */
export function formatAmount(parts, manifest, exact = false) {
  const plural = manifest.unit_plural || {};
  const whole = exact ? (q) => dec(pyRound(q * 4) / 4 || 0.25) : (q) => String(Math.ceil(q - 1e-9));
  const order = { g: 0, ml: 1, "": 2 };
  const rank = (u) => (Object.hasOwn(order, u) ? order[u] : 3);
  const out = [];
  for (const [unit, qty] of Object.entries(parts).sort(([a], [b]) => rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0))) {
    if (unit === "g") {
      out.push(qty >= 1000 ? `${dec(pyRound(qty / 100) / 10)} kg` : `${Math.max(5, pyRound(qty / 5) * 5)} g`);
    } else if (unit === "ml") {
      if (qty >= 1000) out.push(`${dec(pyRound(qty / 100) / 10)} l`);
      else if (qty >= 100) out.push(`${dec(pyRound(qty / 10) / 10)} dl`);
      else out.push(`${Math.max(5, pyRound(qty / 5) * 5)} ml`);
    } else if (unit === "el" || unit === "tl") {
      out.push(`${dec(Math.max(0.5, pyRound(qty * 2) / 2))} ${unit}`);
    } else if (unit === "") {
      out.push(whole(qty));
    } else {
      const n = whole(qty);
      out.push(`${n} ${["1", "0,5", "0,25", "0,75"].includes(n) ? unit : plural[unit] || unit}`);
    }
  }
  return out.join(" + ");
}

/** Ingredient lines of one recipe, scaled to the household, as short strings for the screen. */
export function recipeLines(recipe, persons, manifest) {
  const vague = new Set(manifest.vague_units || []);
  const factor = persons / (recipe.y || 4);
  return recipe.l.map(([rawName, base, unit]) => {
    const name = rawName.slice(1) === rawName.slice(1).toLowerCase() ? rawName.toLowerCase() : rawName;   // "Noilly Prat" keeps its capitals
    if (base != null) return `${formatAmount({ [unit || ""]: base * factor }, manifest, true)} ${name}`;
    if (vague.has(unit)) return `${name} (${manifest.unit_plural?.[unit] || unit})`;
    return name;
  });
}

const cap = (s) => s.slice(0, 1).toUpperCase() + s.slice(1);
const byName = (a, b) => (a.name.toLowerCase() < b.name.toLowerCase() ? -1 : a.name.toLowerCase() > b.name.toLowerCase() ? 1 : 0);

/**
 * The list for the given recipes (in day order).
 * Returns { categories: [{ name, items }], pantry, count, open } where an item is
 * { key, name, category, amount, also_unmeasured, recipes, checked }.
 */
export function buildList(recipes, settings, manifest, checked = new Set()) {
  const vague = new Set(manifest.vague_units || []);
  const groups = new Map();
  for (const r of recipes) {
    const factor = settings.persons / (r.y || 4);
    for (const [name, base, unit, key, cat] of r.l) {
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push({ name, base: base == null ? null : base * factor, unit, cat, recipe: r.n });
    }
  }
  const staples = new Set(settings.staples.map((s) => mergeKey(s, manifest.merge)));
  const items = [], pantry = [];
  for (const [key, lines] of groups) {
    const name = cap(lines.reduce((best, l) => (l.name.length < best.length ? l.name : best), lines[0].name));
    const parts = {};
    let unquantified = false;
    for (const l of lines) {
      if (l.base == null) unquantified = true;
      else parts[l.unit || ""] = (parts[l.unit || ""] || 0) + l.base;
    }
    const measured = Object.fromEntries(Object.entries(parts).filter(([u]) => !vague.has(u)));
    const shown = Object.keys(measured).length ? measured : parts;
    const item = {
      key, name, category: manifest.categories[lines[0].cat] || "Overige",
      amount: formatAmount(shown, manifest),
      also_unmeasured: unquantified && Object.keys(shown).length > 0,
      recipes: [...new Set(lines.map((l) => l.recipe))].sort(),
      checked: checked.has(key),
    };
    (staples.has(key) || staples.has(mergeKey(name, manifest.merge)) ? pantry : items).push(item);
  }
  for (const extra of settings.weekly_extras) {
    const key = "extra:" + extra.toLowerCase();
    items.push({ key, name: cap(extra), category: "Vaste producten", amount: "", also_unmeasured: false, recipes: [], checked: checked.has(key) });
  }
  const categories = [];
  for (const cat of manifest.categories) {
    const members = items.filter((i) => i.category === cat).sort(byName);
    if (members.length) categories.push({ name: cat, items: members });
  }
  return { categories, pantry: pantry.sort(byName), count: items.length, open: items.filter((i) => !i.checked).length };
}
