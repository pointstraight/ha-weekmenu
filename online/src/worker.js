// Weekmenu online: the small server part.
//
// The site is static files; choosing a menu and building the shopping list happen in the
// browser. This Worker only stores and serves data, so every request stays far below the
// 10 ms of CPU the free plan allows:
//   - per household: settings, menus and ticked-off shopping items (JSON documents in D1)
//   - the recipe catalogue, pushed by the Weekmenu app on the Raspberry Pi
//
// Who is calling is decided by Cloudflare Access, which sits in front. The Worker checks
// the signed Access token itself, so a request that reaches it some other way gets nothing.
//   - a person (token with an email)      -> their household's data
//   - the Pi (Access service token)       -> may only push the catalogue

const SCHEMA = [
  "CREATE TABLE IF NOT EXISTS households(id TEXT PRIMARY KEY, name TEXT, created_at TEXT)",
  "CREATE TABLE IF NOT EXISTS members(email TEXT PRIMARY KEY, household_id TEXT NOT NULL, created_at TEXT)",
  "CREATE TABLE IF NOT EXISTS invites(email TEXT PRIMARY KEY, household_id TEXT NOT NULL, invited_by TEXT, created_at TEXT)",
  "CREATE TABLE IF NOT EXISTS docs(household_id TEXT, kind TEXT, key TEXT, data TEXT, updated_at TEXT, PRIMARY KEY(household_id, kind, key))",
  "CREATE TABLE IF NOT EXISTS catalogue_parts(version TEXT, n INTEGER, data TEXT, PRIMARY KEY(version, n))",
  "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)",
];
const CATALOGUE_FORMAT = 1;
const MAX_DOC = 200_000;          // bytes of one settings/menu/checks document
const MAX_PART = 1_500_000;       // bytes of one catalogue part (D1 stores at most 2 MB per value)
const MAX_MEMBERS = 8;
const HISTORY_DAYS = 120;         // menus older than this are not sent to the browser

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const json = (data, status = 200, headers = {}) =>
  new Response(typeof data === "string" ? data : JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers },
  });

const now = () => new Date().toISOString().replace(/\.\d+Z$/, "Z");
const isDate = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s) && !Number.isNaN(Date.parse(s + "T00:00:00Z"));
const isEmail = (s) => typeof s === "string" && s.length <= 200 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s);

// ---------------------------------------------------------------- database
let schemaReady = null;
function ready(env) {
  schemaReady ??= env.DB.batch(SCHEMA.map((sql) => env.DB.prepare(sql))).catch((e) => {
    schemaReady = null;
    throw e;
  });
  return schemaReady;
}
const first = (env, sql, ...args) => env.DB.prepare(sql).bind(...args).first();
const all = async (env, sql, ...args) => (await env.DB.prepare(sql).bind(...args).all()).results;
const run = (env, sql, ...args) => env.DB.prepare(sql).bind(...args).run();

// ---------------------------------------------------------------- who is calling
const b64url = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const decodeJson = (s) => JSON.parse(new TextDecoder().decode(b64url(s)));
let keyCache = { team: "", at: 0, keys: new Map() };

async function accessKeys(team, refresh) {
  if (!refresh && keyCache.team === team && Date.now() - keyCache.at < 3600_000) return keyCache.keys;
  const res = await fetch(team + "/cdn-cgi/access/certs");
  if (!res.ok) throw new HttpError(503, "de sleutels van Cloudflare Access zijn niet op te halen");
  const keys = new Map();
  for (const jwk of (await res.json()).keys || []) {
    keys.set(jwk.kid, await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]));
  }
  keyCache = { team, at: Date.now(), keys };
  return keys;
}

/** Returns { email } for a person or { service } for the Pi. Throws HttpError otherwise. */
async function identify(request, env) {
  const team = (env.TEAM_DOMAIN || "").replace(/\/+$/, "");
  const audiences = (env.POLICY_AUD || "").split(",").map((s) => s.trim()).filter(Boolean);
  if (!team || !audiences.length) {
    // Local development only (wrangler dev with DEV_EMAIL in .dev.vars). A deployed Worker never has a localhost URL.
    const host = new URL(request.url).hostname;
    if (env.DEV_EMAIL && (host === "localhost" || host === "127.0.0.1")) {
      if (request.headers.get("x-dev-service") || request.headers.get("cf-access-client-id")) return { service: "dev" };
      return { email: (request.headers.get("x-dev-email") || env.DEV_EMAIL).toLowerCase() };
    }
    throw new HttpError(503, "setup");
  }
  const token = request.headers.get("cf-access-jwt-assertion");
  if (!token) throw new HttpError(401, "niet aangemeld via Cloudflare Access");
  const parts = token.split(".");
  let header, claims;
  try {
    if (parts.length !== 3) throw new Error("shape");
    header = decodeJson(parts[0]);
    claims = decodeJson(parts[1]);
  } catch {
    throw new HttpError(401, "ongeldig Access-token");
  }
  if (header.alg !== "RS256") throw new HttpError(401, "ongeldig Access-token");
  let key = (await accessKeys(team)).get(header.kid);
  if (!key) key = (await accessKeys(team, true)).get(header.kid);       // keys rotate every few weeks
  if (!key) throw new HttpError(401, "ongeldig Access-token");
  const signed = new TextEncoder().encode(parts[0] + "." + parts[1]);
  if (!(await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64url(parts[2]), signed))) throw new HttpError(401, "ongeldig Access-token");
  const aud = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  const t = Date.now() / 1000;
  if (claims.iss !== team || !aud.some((a) => audiences.includes(a)) || !(claims.exp > t - 30) || (claims.nbf && claims.nbf > t + 30)) {
    throw new HttpError(401, "Access-token hoort niet bij deze site of is verlopen");
  }
  if (isEmail(claims.email)) return { email: claims.email.toLowerCase() };
  if (claims.common_name) return { service: String(claims.common_name) };
  throw new HttpError(403, "onbekend soort aanmelding");
}

// ---------------------------------------------------------------- request body
async function bodyText(request, limit) {
  const length = Number(request.headers.get("content-length") || 0);
  if (length > limit) throw new HttpError(413, "te groot");
  const text = await request.text();
  if (text.length > limit) throw new HttpError(413, "te groot");
  return text;
}
async function bodyJson(request, limit = MAX_DOC) {
  const text = await bodyText(request, limit);
  try {
    const data = JSON.parse(text);
    if (data === null || typeof data !== "object") throw new Error("shape");
    return [data, text];
  } catch {
    throw new HttpError(400, "geen geldige JSON");
  }
}

// ---------------------------------------------------------------- households
async function membership(env, email) {
  return first(env, "SELECT m.household_id AS id, h.name FROM members m JOIN households h ON h.id = m.household_id WHERE m.email = ?", email);
}
async function createHousehold(env, email) {
  const id = crypto.randomUUID();
  const ts = now();
  await env.DB.batch([
    env.DB.prepare("INSERT INTO households(id, name, created_at) VALUES(?,?,?)").bind(id, "", ts),
    env.DB.prepare("INSERT INTO members(email, household_id, created_at) VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET household_id = excluded.household_id")
      .bind(email, id, ts),
  ]);
  return { id, name: "" };
}
async function pendingInvite(env, email) {
  return first(env, "SELECT i.household_id AS id, i.invited_by AS by, h.name FROM invites i JOIN households h ON h.id = i.household_id WHERE i.email = ?", email);
}

async function state(env, email) {
  let home = await membership(env, email);
  const invite = await pendingInvite(env, email);
  if (!home && !invite) home = await createHousehold(env, email);     // a newcomer without invitation starts their own household
  const catalogue = (await first(env, "SELECT value FROM meta WHERE key = 'catalogue'"))?.value || "null";
  const inviteJson = invite && (!home || invite.id !== home.id) ? JSON.stringify({ by: invite.by, name: invite.name }) : "null";
  if (!home) return `{"email":${JSON.stringify(email)},"household":null,"invite":${inviteJson},"catalogue":${catalogue}}`;
  const since = new Date(Date.now() - HISTORY_DAYS * 86400_000).toISOString().slice(0, 10);
  const [docs, members, invited] = await Promise.all([
    all(env, "SELECT kind, key, data FROM docs WHERE household_id = ? AND (kind = 'settings' OR key >= ?) ORDER BY key", home.id, since),
    all(env, "SELECT email FROM members WHERE household_id = ? ORDER BY created_at", home.id),
    all(env, "SELECT email FROM invites WHERE household_id = ? ORDER BY created_at", home.id),
  ]);
  // Stored documents are already JSON text: they are pasted into the answer as they are, which costs no parsing.
  const pick = (kind) => docs.filter((d) => d.kind === kind).map((d) => `${JSON.stringify(d.key)}:${d.data}`).join(",");
  const settings = docs.find((d) => d.kind === "settings")?.data || "null";
  const household = JSON.stringify({ id: home.id, name: home.name, members: members.map((m) => m.email), invited: invited.map((m) => m.email) });
  return `{"email":${JSON.stringify(email)},"household":${household},"invite":${inviteJson},"settings":${settings},` +
    `"menus":{${pick("menu")}},"checks":{${pick("checks")}},"catalogue":${catalogue}}`;
}

async function putDoc(env, home, kind, key, text) {
  await run(env, "INSERT INTO docs(household_id, kind, key, data, updated_at) VALUES(?,?,?,?,?) " +
    "ON CONFLICT(household_id, kind, key) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at", home.id, kind, key, text, now());
  return json({ ok: true });
}

async function personApi(request, env, email, path) {
  const method = request.method;
  if (method === "GET" && path === "/state") return json(await state(env, email));

  const cat = path.match(/^\/catalogue\/([0-9a-f]{16})\/(\d{1,3})$/);
  if (method === "GET" && cat) {
    const row = await first(env, "SELECT data FROM catalogue_parts WHERE version = ? AND n = ?", cat[1], Number(cat[2]));
    if (!row) throw new HttpError(404, "dit deel van de catalogus bestaat niet meer");
    return json(row.data, 200, { "cache-control": "private, max-age=31536000, immutable" });
  }
  if (method === "GET") throw new HttpError(404, "onbekend");

  // Everything below changes data. A custom header keeps other sites from making a signed-in browser do it.
  if (request.headers.get("x-weekmenu") !== "1") throw new HttpError(403, "verzoek niet van de site zelf");

  if (method === "POST" && path === "/invite/accept") {
    const invite = await pendingInvite(env, email);
    if (!invite) throw new HttpError(404, "geen uitnodiging");
    await env.DB.batch([
      env.DB.prepare("INSERT INTO members(email, household_id, created_at) VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET household_id = excluded.household_id")
        .bind(email, invite.id, now()),
      env.DB.prepare("DELETE FROM invites WHERE email = ?").bind(email),
    ]);
    return json({ ok: true });
  }
  if (method === "POST" && path === "/invite/decline") {
    await run(env, "DELETE FROM invites WHERE email = ?", email);
    if (!(await membership(env, email))) await createHousehold(env, email);
    return json({ ok: true });
  }

  const home = await membership(env, email);
  if (!home) throw new HttpError(409, "nog geen gezin gekozen");

  if (method === "PUT" && path === "/settings") {
    const [, text] = await bodyJson(request);
    return putDoc(env, home, "settings", "", text);
  }
  const doc = path.match(/^\/(menu|checks)\/(\d{4}-\d{2}-\d{2})$/);
  if (doc && isDate(doc[2])) {
    if (method === "PUT") {
      const [, text] = await bodyJson(request);
      return putDoc(env, home, doc[1], doc[2], text);
    }
    if (method === "DELETE") {
      await run(env, "DELETE FROM docs WHERE household_id = ? AND key = ? AND kind IN ('menu', 'checks')", home.id, doc[2]);
      return json({ ok: true });
    }
  }
  if (method === "PUT" && path === "/household") {
    const [data] = await bodyJson(request, 2000);
    await run(env, "UPDATE households SET name = ? WHERE id = ?", String(data.name || "").trim().slice(0, 60), home.id);
    return json({ ok: true });
  }
  if (method === "POST" && path === "/invite") {
    const [data] = await bodyJson(request, 2000);
    const other = String(data.email || "").trim().toLowerCase();
    if (!isEmail(other)) throw new HttpError(400, "geen geldig e-mailadres");
    if (other === email) throw new HttpError(400, "dat ben je zelf");
    const size = await first(env, "SELECT (SELECT COUNT(*) FROM members WHERE household_id = ?1) + (SELECT COUNT(*) FROM invites WHERE household_id = ?1) AS n", home.id);
    if (size.n >= MAX_MEMBERS) throw new HttpError(400, "dit gezin heeft al het maximum aantal mensen");
    if ((await membership(env, other))?.id === home.id) throw new HttpError(400, "die persoon doet al mee");
    await run(env, "INSERT INTO invites(email, household_id, invited_by, created_at) VALUES(?,?,?,?) " +
      "ON CONFLICT(email) DO UPDATE SET household_id = excluded.household_id, invited_by = excluded.invited_by, created_at = excluded.created_at",
      other, home.id, email, now());
    return json({ ok: true });
  }
  const person = path.match(/^\/(invite|member)\/(.+)$/);
  if (method === "DELETE" && person) {
    const other = decodeURIComponent(person[2]).toLowerCase();
    if (person[1] === "invite") await run(env, "DELETE FROM invites WHERE email = ? AND household_id = ?", other, home.id);
    else await run(env, "DELETE FROM members WHERE email = ? AND household_id = ?", other, home.id);   // they start a new household at their next visit
    return json({ ok: true });
  }
  throw new HttpError(404, "onbekend");
}

// ---------------------------------------------------------------- catalogue push (the Pi)
async function pushApi(request, env, path) {
  const method = request.method;
  if (method === "GET" && path === "/push/status") {
    const row = await first(env, "SELECT value FROM meta WHERE key = 'catalogue'");
    const m = row ? JSON.parse(row.value) : {};
    return json({ version: m.version || null, count: m.count || 0, updated: m.updated || null });
  }
  if (method === "POST" && path === "/push/begin") {
    const [m] = await bodyJson(request);
    if (m.format !== CATALOGUE_FORMAT) throw new HttpError(400, `onbekend catalogusformaat ${m.format}; werk de site of de app bij`);
    if (!/^[0-9a-f]{16}$/.test(m.version || "") || !Number.isInteger(m.parts) || m.parts < 1 || m.parts > 200) throw new HttpError(400, "ongeldige catalogus");
    await env.DB.batch([
      env.DB.prepare("DELETE FROM catalogue_parts WHERE version = ?").bind(m.version),
      env.DB.prepare("INSERT INTO meta(key, value) VALUES('pending', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value").bind(JSON.stringify(m)),
    ]);
    return json({ ok: true });
  }
  const part = path.match(/^\/push\/part\/([0-9a-f]{16})\/(\d{1,3})$/);
  if (method === "PUT" && part) {
    const pending = JSON.parse((await first(env, "SELECT value FROM meta WHERE key = 'pending'"))?.value || "{}");
    const n = Number(part[2]);
    if (pending.version !== part[1] || n >= pending.parts) throw new HttpError(409, "dit deel hoort niet bij de catalogus die wordt opgeladen");
    const text = await bodyText(request, MAX_PART);
    if (text[0] !== "[" || text[text.length - 1] !== "]") throw new HttpError(400, "geen lijst van recepten");
    await run(env, "INSERT INTO catalogue_parts(version, n, data) VALUES(?,?,?) ON CONFLICT(version, n) DO UPDATE SET data = excluded.data", part[1], n, text);
    return json({ ok: true });
  }
  if (method === "POST" && path === "/push/commit") {
    const [data] = await bodyJson(request, 2000);
    const pending = JSON.parse((await first(env, "SELECT value FROM meta WHERE key = 'pending'"))?.value || "{}");
    if (!pending.version || pending.version !== data.version) throw new HttpError(409, "geen catalogus in opbouw met die versie");
    const have = await first(env, "SELECT COUNT(*) AS n FROM catalogue_parts WHERE version = ?", pending.version);
    if (have.n !== pending.parts) throw new HttpError(409, `nog niet alle delen ontvangen (${have.n}/${pending.parts})`);
    const previous = JSON.parse((await first(env, "SELECT value FROM meta WHERE key = 'catalogue'"))?.value || "{}").version || "";
    pending.updated = now();
    await env.DB.batch([
      env.DB.prepare("INSERT INTO meta(key, value) VALUES('catalogue', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value").bind(JSON.stringify(pending)),
      env.DB.prepare("DELETE FROM meta WHERE key = 'pending'"),
      // the version before this one stays for browsers that still have it open
      env.DB.prepare("DELETE FROM catalogue_parts WHERE version NOT IN (?, ?)").bind(pending.version, previous),
    ]);
    return json({ ok: true, version: pending.version, count: pending.count });
  }
  throw new HttpError(404, "onbekend");
}

// ---------------------------------------------------------------- entry
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) return env.ASSETS.fetch(request);
    const path = url.pathname.slice(4);
    try {
      const who = await identify(request, env);
      await ready(env);
      if (path.startsWith("/push/")) {
        if (!who.service) throw new HttpError(403, "alleen de Weekmenu-app mag de catalogus opladen");
        return await pushApi(request, env, path);
      }
      if (!who.email) throw new HttpError(403, "dit is alleen voor mensen");
      return await personApi(request, env, who.email, path);
    } catch (e) {
      if (e instanceof HttpError) return json({ error: e.message }, e.status);
      console.error(e);
      return json({ error: "er ging iets mis op de server" }, 500);
    }
  },
};
