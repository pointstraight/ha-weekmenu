// Small text and date helpers shared by the menu and shopping logic.
// These mirror the Python in the Weekmenu app (selector.py, shopping.py); test/parity.test.mjs keeps them in step.

/** Lower case without accents, so "crème" and "creme" compare equal and \b works on plain letters. */
export const plain = (s) => String(s ?? "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

const ENDINGS = ["s", "en", "e", "n", "je", "jes", "tje", "tjes"];
const escapeRx = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** A word list as one regular expression, or null. "rog" matches the word and its plural/diminutive (rog, roggen)
 *  but not "rogge"; "kreeft*" also matches longer words that start with it; "*truffel*" matches anywhere. */
export function wordRegex(entries) {
  const parts = [];
  for (const entry of entries || []) {
    let e = plain(entry).trim();
    let start = "\\b", whole = true;
    if (e.startsWith("*")) { e = e.slice(1); start = ""; }
    if (e.endsWith("*")) { e = e.slice(0, -1); whole = false; }
    if (!e) continue;
    let end = "";
    if (whole) {
      const endings = [...ENDINGS];
      const last = e[e.length - 1];
      if ("bdfgklmnprst".includes(last)) endings.push(last + "en", last + "etje", last + "etjes");   // rog -> roggen
      end = "(?:" + endings.join("|") + ")?\\b";
    }
    parts.push(start + escapeRx(e) + end);
  }
  return parts.length ? new RegExp(parts.join("|")) : null;
}

// ---- dates as "YYYY-MM-DD" strings; all arithmetic in UTC so daylight saving never shifts a day
const ms = (iso) => Date.parse(iso + "T00:00:00Z");
export const addDays = (iso, n) => new Date(ms(iso) + n * 86400000).toISOString().slice(0, 10);
export const diffDays = (a, b) => Math.round((ms(a) - ms(b)) / 86400000);
/** Monday = 0 ... Sunday = 6, as in Python. */
export const weekday = (iso) => (new Date(ms(iso)).getUTCDay() + 6) % 7;
export const month = (iso) => Number(iso.slice(5, 7));
/** Today's date where the browser is. */
export function localToday(now = new Date()) {
  const p = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`;
}

// ---- merge key: the name under which shopping lines are the same product
const isVowel = (c) => "aeiou".includes(c);

/** Good-enough Dutch singular, used only for the merge key (never shown). */
export function singular(word, irregular = {}) {
  const w = word.toLowerCase();
  if (Object.hasOwn(irregular, w)) return irregular[w];
  if (w.length <= 3 || w.endsWith("oen")) return w;
  if (w.endsWith("'s")) return w.slice(0, -2);
  if (w.endsWith("jes")) return w.slice(0, -1);
  if (w.endsWith("en") && w.length > 4) {
    let stem = w.slice(0, -2);
    const n = stem.length;
    if (n >= 2 && stem[n - 1] === stem[n - 2] && !isVowel(stem[n - 1])) return stem.slice(0, -1);   // sjalotten -> sjalot
    if (stem.endsWith("v")) stem = stem.slice(0, -1) + "f";                                        // olijven -> olijf
    else if (stem.endsWith("z")) stem = stem.slice(0, -1) + "s";                                   // radijzen -> radijs
    if (n >= 3 && !isVowel(stem[n - 1]) && "aou".includes(stem[n - 2]) && !isVowel(stem[n - 3])) {
      stem = stem.slice(0, -1) + stem[n - 2] + stem[n - 1];                                         // tomaten -> tomaat
    }
    return stem;
  }
  if (w.endsWith("s") && w.length > 4 && "elrnm".includes(w[w.length - 2])) return w.slice(0, -1); // wortels, courgettes
  return w;
}

/** merge: { irregular, synonyms, size_words } from the catalogue. */
export function mergeKey(name, merge) {
  const sizes = new Set(merge?.size_words || []);
  const base = name.toLowerCase().trim();
  let words = base.split(/\s+/).filter((w) => w && !sizes.has(w));
  if (!words.length) return base;
  words = words.map((w) => {
    const s = singular(w, merge?.irregular || {});
    return Object.hasOwn(merge?.synonyms || {}, s) ? merge.synonyms[s] : s;
  });
  return words.sort().join(" ");
}

/** A random source with choice and shuffle; pass a seed for a repeatable one (tests). */
export function makeRng(seed) {
  let a = seed === undefined ? (Math.random() * 2 ** 32) >>> 0 : seed >>> 0;
  const next = () => {            // mulberry32
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return {
    next,
    choice: (list) => list[Math.floor(next() * list.length)],
    shuffle(list) {
      for (let i = list.length - 1; i > 0; i--) {
        const j = Math.floor(next() * (i + 1));
        [list[i], list[j]] = [list[j], list[i]];
      }
      return list;
    },
  };
}
