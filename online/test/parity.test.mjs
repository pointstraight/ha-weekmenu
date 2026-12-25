// The site's JavaScript against the Weekmenu app's Python: same catalogue in, same answers out.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildList, recipeLines } from "../public/logic/shopping.js";
import { mergeKey, plain, wordRegex } from "../public/logic/text.js";

const ref = JSON.parse(execFileSync("python3", [fileURLToPath(new URL("./parity_fixture.py", import.meta.url))], { encoding: "utf8", maxBuffer: 64e6 }));
const recipes = ref.parts.flat();
const bySlug = new Map(recipes.map((r) => [r.s, r]));

test("the export holds main dishes only, each with parsed lines", () => {
  assert.equal(ref.manifest.count, 8);
  assert.equal(recipes.length, 8);
  assert.ok(!bySlug.has("rijstpap") && !bySlug.has("geblokkeerd") && !bySlug.has("kapot"));
  const r = bySlug.get("uiensoep");
  assert.deepEqual([r.n, r.m, ref.manifest.tags[r.t], r.y], ["Uiensoep", 35, "vegetarian", 4]);
  assert.deepEqual(r.l[0].slice(0, 4), ["uien", 1000, "g", "ajuin"]);
  assert.equal(ref.manifest.categories[r.l[0][4]], "Groenten & fruit");
  assert.match(r.b, /stevige klassieker/);
  assert.match(ref.manifest.version, /^[0-9a-f]{16}$/);
});

for (const [n, c] of ref.cases.entries()) {
  test(`shopping list ${n + 1}: ${c.slugs.length} dishes for ${c.persons}`, () => {
    const settings = { persons: c.persons, staples: c.staples, weekly_extras: c.extras };
    const list = buildList(c.slugs.map((s) => bySlug.get(s)), settings, ref.manifest);
    const slim = (i) => ({ key: i.key, name: i.name, category: i.category, amount: i.amount, also_unmeasured: i.also_unmeasured, recipes: i.recipes });
    assert.deepEqual(list.categories.map((cat) => ({ name: cat.name, items: cat.items.map(slim) })), c.categories);
    assert.deepEqual(list.pantry.map(slim), c.pantry);
    assert.equal(list.count, c.count);
    for (const slug of c.slugs) assert.deepEqual(recipeLines(bySlug.get(slug), c.persons, ref.manifest), c.lines[slug], slug);
  });
}

test("ticked items are remembered by their key", () => {
  const list = buildList([bySlug.get("uiensoep")], { persons: 4, staples: [], weekly_extras: ["koffie"] }, ref.manifest, new Set(["ajuin", "extra:koffie"]));
  const all = list.categories.flatMap((c) => c.items);
  assert.deepEqual(all.filter((i) => i.checked).map((i) => i.key).sort(), ["ajuin", "extra:koffie"]);
  assert.equal(list.open, list.count - 2);
});

test("merge keys match the app's", () => {
  for (const [word, key] of Object.entries(ref.merge_keys)) assert.equal(mergeKey(word, ref.manifest.merge), key, word);
});

test("word lists match the same texts as in the app", () => {
  for (const c of ref.regex) {
    const rx = wordRegex(c.entries);
    c.texts.forEach((t, i) => assert.equal(Boolean(rx && rx.test(plain(t))), c.hits[i], `${JSON.stringify(c.entries)} on "${t}"`));
  }
  // accents are ignored on the site, which the app's matcher does not do: the plural of ree is found here
  assert.ok(wordRegex(["ree"]).test(plain("reeën met veenbessen")));
  assert.ok(wordRegex(["creme*"]).test(plain("Crème brûlée")));
});
