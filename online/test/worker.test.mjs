// The Worker in a local Cloudflare runtime (Miniflare), with a real signed token flow:
// the test plays Cloudflare Access (it owns the signing key and serves the public keys).
import assert from "node:assert/strict";
import { generateKeyPairSync, createSign, randomUUID } from "node:crypto";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { Miniflare, Response as MfResponse, convertV4MiniflareOptions } from "miniflare";

const TEAM = "https://buurt.cloudflareaccess.com";
const AUD = "a".repeat(64);
const script = fileURLToPath(new URL("../src/worker.js", import.meta.url));
const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = { ...publicKey.export({ format: "jwk" }), kid: "key-1", alg: "RS256", use: "sig" };
let certFetches = 0;

const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString("base64url");
function token(claims, { kid = "key-1", key = privateKey } = {}) {
  const t = Math.floor(Date.now() / 1000);
  const body = b64({ alg: "RS256", kid, typ: "JWT" }) + "." + b64({ iss: TEAM, aud: [AUD], iat: t, exp: t + 3600, ...claims });
  return body + "." + createSign("RSA-SHA256").update(body).sign(key).toString("base64url");
}

function worker(bindings) {
  // the option names of Miniflare 4, converted for the installed version
  return new Miniflare(convertV4MiniflareOptions({
    modules: true,
    scriptPath: script,
    compatibilityDate: "2026-09-01",
    d1Databases: ["DB"],
    bindings,
    serviceBindings: { ASSETS: () => new MfResponse("static file") },
    outboundService(request) {
      if (request.url === TEAM + "/cdn-cgi/access/certs") {
        certFetches++;
        return new MfResponse(JSON.stringify({ keys: [jwk] }), { headers: { "content-type": "application/json" } });
      }
      return new MfResponse("no network in tests", { status: 502 });
    },
  }));
}

let mf;
before(() => { mf = worker({ TEAM_DOMAIN: TEAM + "/", POLICY_AUD: `${"b".repeat(64)}, ${AUD}` }); });
after(() => mf.dispose());

async function call(method, path, { as, service, body, raw, headers = {}, site = true } = {}) {
  const h = { ...headers };
  if (as) h["cf-access-jwt-assertion"] = token({ email: as, sub: randomUUID() });
  if (service) h["cf-access-jwt-assertion"] = token({ common_name: service, sub: "" });
  if (site && method !== "GET") h["x-weekmenu"] = "1";
  if (body !== undefined) h["content-type"] = "application/json";
  const res = await mf.dispatchFetch("https://menu.example.be/api" + path, { method, headers: h, body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) });
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch { data = text; }
  return { status: res.status, data, headers: res.headers };
}

test("pages that are not /api are static files", async () => {
  const res = await mf.dispatchFetch("https://menu.example.be/index.html");
  assert.equal(await res.text(), "static file");
});

test("only a valid Access token for this site gets in", async () => {
  assert.equal((await call("GET", "/state")).status, 401);
  const bad = async (t) => (await call("GET", "/state", { headers: { "cf-access-jwt-assertion": t } })).status;
  const good = token({ email: "an@example.be" });
  assert.equal(await bad(good), 200);
  assert.equal(await bad(good.slice(0, -6) + "AAAAAA"), 401, "tampered signature");
  assert.equal(await bad(token({ email: "an@example.be", aud: ["c".repeat(64)] })), 401, "token of another application");
  assert.equal(await bad(token({ email: "an@example.be", iss: "https://elders.cloudflareaccess.com" })), 401, "token of another team");
  assert.equal(await bad(token({ email: "an@example.be", exp: Math.floor(Date.now() / 1000) - 600 })), 401, "expired");
  const other = generateKeyPairSync("rsa", { modulusLength: 2048 }).privateKey;
  assert.equal(await bad(token({ email: "an@example.be" }, { key: other })), 401, "signed by someone else");
  assert.equal(await bad(token({ email: "an@example.be" }, { kid: "unknown" })), 401, "unknown key");
  const [h, p, s] = good.split(".");
  const none = Buffer.from(JSON.stringify({ alg: "none", kid: "key-1" })).toString("base64url");
  assert.equal(await bad(`${none}.${p}.${s}`), 401, "algorithm switched");
  assert.equal(await bad("not-a-token"), 401);
  assert.ok(certFetches >= 1 && certFetches <= 3, `public keys are cached (${certFetches} fetches)`);
});

test("a site without Access settings refuses everything", async () => {
  const bare = worker({});
  try {
    const res = await bare.dispatchFetch("https://menu.example.be/api/state", { headers: { "cf-access-jwt-assertion": token({ email: "an@example.be" }) } });
    assert.equal(res.status, 503);
    assert.equal((await res.json()).error, "setup");
    // DEV_EMAIL is for wrangler dev on localhost only
    const dev = worker({ DEV_EMAIL: "dev@example.be" });
    try {
      assert.equal((await dev.dispatchFetch("https://menu.example.be/api/state")).status, 503);
      const local = await dev.dispatchFetch("http://localhost/api/state");
      assert.equal(local.status, 200);
      assert.equal((await local.json()).email, "dev@example.be");
    } finally { await dev.dispose(); }
  } finally { await bare.dispose(); }
});

test("a household keeps its own settings, menus and ticks", async () => {
  const an = "An@Example.be";
  let s = (await call("GET", "/state", { as: an })).data;
  assert.equal(s.email, "an@example.be");
  assert.deepEqual(s.household.members, ["an@example.be"]);
  assert.equal(s.settings, null);
  assert.deepEqual(s.menus, {});
  const id = s.household.id;
  assert.equal((await call("GET", "/state", { as: an })).data.household.id, id, "the same household at the next visit");

  assert.equal((await call("PUT", "/settings", { as: an, body: { persons: 2 }, site: false })).status, 403, "needs the site's own header");
  assert.equal((await call("PUT", "/settings", { as: an, body: { persons: 2 } })).status, 200);
  assert.equal((await call("PUT", "/menu/2026-12-28", { as: an, body: { days: [{ date: "2026-12-28", s: "stoemp" }] } })).status, 200);
  assert.equal((await call("PUT", "/checks/2026-12-28", { as: an, body: { keys: ["ajuin"] } })).status, 200);
  assert.equal((await call("PUT", "/menu/2026-13-99", { as: an, body: {} })).status, 404);
  assert.equal((await call("PUT", "/settings", { as: an, raw: "{broken" })).status, 400);
  assert.equal((await call("PUT", "/settings", { as: an, raw: JSON.stringify({ x: "y".repeat(210_000) }) })).status, 413);
  assert.equal((await call("PUT", "/household", { as: an, body: { name: "Bergstraat 7" } })).status, 200);

  s = (await call("GET", "/state", { as: an })).data;
  assert.deepEqual(s.settings, { persons: 2 });
  assert.deepEqual(s.menus["2026-12-28"].days[0], { date: "2026-12-28", s: "stoemp" });
  assert.deepEqual(s.checks["2026-12-28"], { keys: ["ajuin"] });
  assert.equal(s.household.name, "Bergstraat 7");

  const bob = (await call("GET", "/state", { as: "bob@example.be" })).data;
  assert.notEqual(bob.household.id, id);
  assert.deepEqual(bob.menus, {}, "another household sees nothing of this one");

  assert.equal((await call("DELETE", "/menu/2026-12-28", { as: an })).status, 200);
  s = (await call("GET", "/state", { as: an })).data;
  assert.deepEqual([s.menus, s.checks], [{}, {}]);
});

test("someone joins a household only by accepting an invitation", async () => {
  const host = "host@example.be", guest = "Guest@Example.be", settled = "settled@example.be";
  const home = (await call("GET", "/state", { as: host })).data.household;
  await call("PUT", "/menu/2026-12-28", { as: host, body: { days: [] } });
  assert.equal((await call("POST", "/invite", { as: host, body: { email: "geen adres" } })).status, 400);
  assert.equal((await call("POST", "/invite", { as: host, body: { email: host } })).status, 400);
  assert.equal((await call("POST", "/invite", { as: host, body: { email: guest } })).status, 200);
  assert.deepEqual((await call("GET", "/state", { as: host })).data.household.invited, ["guest@example.be"]);

  // first visit of the guest: no household yet, an invitation to answer
  let g = (await call("GET", "/state", { as: guest })).data;
  assert.equal(g.household, null);
  assert.equal(g.invite.by, host);
  assert.equal((await call("PUT", "/settings", { as: guest, body: {} })).status, 409);
  assert.equal((await call("POST", "/invite/accept", { as: guest })).status, 200);
  g = (await call("GET", "/state", { as: guest })).data;
  assert.equal(g.household.id, home.id);
  assert.equal(g.invite, null);
  assert.ok(g.menus["2026-12-28"], "the guest sees the household's menu");

  // someone who already has a household keeps it until they accept; declining changes nothing
  const own = (await call("GET", "/state", { as: settled })).data.household.id;
  await call("POST", "/invite", { as: host, body: { email: settled } });
  let st = (await call("GET", "/state", { as: settled })).data;
  assert.equal(st.household.id, own);
  assert.equal(st.invite.by, host);
  assert.equal((await call("POST", "/invite/decline", { as: settled })).status, 200);
  st = (await call("GET", "/state", { as: settled })).data;
  assert.deepEqual([st.household.id, st.invite], [own, null]);

  // declining a first invitation gives a household of one's own
  await call("POST", "/invite", { as: host, body: { email: "new@example.be" } });
  await call("POST", "/invite/decline", { as: "new@example.be" });
  assert.deepEqual((await call("GET", "/state", { as: "new@example.be" })).data.household.members, ["new@example.be"]);

  // a member can be removed and then starts afresh
  assert.equal((await call("DELETE", "/member/" + encodeURIComponent("guest@example.be"), { as: host })).status, 200);
  g = (await call("GET", "/state", { as: guest })).data;
  assert.notEqual(g.household.id, home.id);
  assert.deepEqual(g.menus, {});
});

test("the Pi pushes the catalogue with a service token; people read it", async () => {
  const pi = "abc123.access";
  const v1 = "1".repeat(16), v2 = "2".repeat(16), v3 = "3".repeat(16);
  const manifest = (version, parts) => ({ format: 1, version, parts, count: parts * 2, words: { rare: ["rog"] } });
  const part = (label) => JSON.stringify([{ s: label + "-a" }, { s: label + "-b" }]);

  assert.equal((await call("GET", "/push/status", { as: "an@example.be" })).status, 403, "people cannot push");
  assert.equal((await call("GET", "/state", { service: pi })).status, 403, "the Pi cannot read households");
  assert.deepEqual((await call("GET", "/push/status", { service: pi })).data, { version: null, count: 0, updated: null });

  assert.equal((await call("POST", "/push/begin", { service: pi, body: { ...manifest(v1, 2), format: 99 } })).status, 400);
  assert.equal((await call("POST", "/push/begin", { service: pi, body: manifest(v1, 2) })).status, 200);
  assert.equal((await call("PUT", `/push/part/${v1}/0`, { service: pi, raw: part("v1p0") })).status, 200);
  assert.equal((await call("PUT", `/push/part/${v1}/5`, { service: pi, raw: part("x") })).status, 409, "part outside the announced range");
  assert.equal((await call("PUT", `/push/part/${v2}/0`, { service: pi, raw: part("x") })).status, 409, "part of another version");
  assert.equal((await call("PUT", `/push/part/${v1}/1`, { service: pi, raw: '{"not":"a list"}' })).status, 400);
  assert.equal((await call("POST", "/push/commit", { service: pi, body: { version: v1 } })).status, 409, "a part is missing");
  assert.equal((await call("GET", "/state", { as: "an@example.be" })).data.catalogue, null, "nothing is visible before the commit");
  assert.equal((await call("PUT", `/push/part/${v1}/1`, { service: pi, raw: part("v1p1") })).status, 200);
  assert.equal((await call("POST", "/push/commit", { service: pi, body: { version: v1 } })).status, 200);

  const cat = (await call("GET", "/state", { as: "an@example.be" })).data.catalogue;
  assert.equal(cat.version, v1);
  assert.deepEqual(cat.words, { rare: ["rog"] });
  const p1 = await call("GET", `/catalogue/${v1}/1`, { as: "an@example.be" });
  assert.deepEqual(p1.data, [{ s: "v1p1-a" }, { s: "v1p1-b" }]);
  assert.match(p1.headers.get("cache-control"), /immutable/);
  assert.equal((await call("GET", `/catalogue/${v1}/2`, { as: "an@example.be" })).status, 404);
  assert.equal((await call("GET", "/push/status", { service: pi })).data.version, v1);

  // the next versions: the one before the current stays for open browsers, older ones go
  for (const v of [v2, v3]) {
    await call("POST", "/push/begin", { service: pi, body: manifest(v, 1) });
    await call("PUT", `/push/part/${v}/0`, { service: pi, raw: part(v) });
    assert.equal((await call("POST", "/push/commit", { service: pi, body: { version: v } })).status, 200);
  }
  assert.equal((await call("GET", `/catalogue/${v3}/0`, { as: "an@example.be" })).status, 200);
  assert.equal((await call("GET", `/catalogue/${v2}/0`, { as: "an@example.be" })).status, 200);
  assert.equal((await call("GET", `/catalogue/${v1}/0`, { as: "an@example.be" })).status, 404);
});
