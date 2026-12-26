"""Publish the recipe catalogue to the online Weekmenu site (Cloudflare Worker).

The online site lets other households make their own menu and shopping list. It
does that in the browser, from the catalogue this app pushes: main dishes only,
with every ingredient line already parsed here, so the parsing rules live in one
place. Nothing personal leaves the Pi: no menus, no settings, no shopping data.

The site sits behind Cloudflare Access. The app logs in with an Access service
token (client id + secret from the app's configuration in Home Assistant).
"""
import hashlib
import json
import urllib.error
import urllib.request

import ai
import selector
import shopping
from db import DEFAULT_SETTINGS, TAGS, now_iso
from progress import begin, note

RECIPE_BASE = "https://dagelijksekost.vrt.be/gerechten/"
PART_BYTES = 400_000          # a part is stored as one database value on the other side; small keeps the Worker cheap
FORMAT = 1                    # raise when the meaning of a field changes; the site refuses a format it does not know

# settings a new household starts from; the rest of the app's settings are about this Pi
_SHARED_DEFAULTS = ("mix", "weekday_max_minutes", "weekend_max_minutes", "long_days", "unknown_time", "no_repeat_weeks",
                    "season_filter", "everyday_only", "strict_vegetarian", "persons", "staples")


def config():
    """(url, client id, client secret) from the app configuration; url without trailing slash."""
    o = ai.options()
    return ((o.get("online_url") or "").strip().rstrip("/"), (o.get("online_client_id") or "").strip(),
            (o.get("online_client_secret") or "").strip())


def configured():
    return all(config())


def _line(raw):
    """One ingredient line as [name, base amount, unit, merge key, category index, note?]."""
    p = shopping.parse_line(raw)
    name = p["name"]
    if not name:
        return None
    base = None if p["base"] is None else round(p["base"], 3)
    if base is not None and base == int(base):
        base = int(base)                           # 500 instead of 500.0: a third less text over the whole catalogue
    out = [name, base, p["unit"], shopping.merge_key(name), shopping.CATEGORIES.index(shopping.categorise(name))]
    if p["note"]:
        out.append(p["note"])
    return out


def _recipe(r):
    lines = [x for x in (_line(raw) for raw in json.loads(r["ingredients"] or "[]")) if x]
    slug = r["url"][len(RECIPE_BASE):] if r["url"].startswith(RECIPE_BASE) else r["url"]
    return {"s": slug, "n": r["name"], "m": r["minutes"], "t": TAGS.index(r["tag"] if r["tag"] in TAGS else "other"),
            "v": 1 if r["veg_strict"] else 0, "i": r["image"] or "", "y": shopping.servings_of(r["yield"]),
            "b": selector.brief(r["description"], 140), "k": " ".join(json.loads(r["keywords"] or "[]")).lower(), "l": lines}


def export(db):
    """(manifest, parts): everything the site needs, split in parts of JSON text."""
    settings = db.get_settings()
    rows = db.q("""SELECT url, name, minutes, tag, veg_strict, ingredients, keywords, image, yield, description
                   FROM recipes WHERE status='ok' AND blocked=0 AND name IS NOT NULL AND is_main=1 ORDER BY url""")
    parts, current, size = [], [], 0
    for r in rows:
        text = json.dumps(_recipe(r), ensure_ascii=False, separators=(",", ":"))
        if current and size + len(text.encode()) > PART_BYTES:
            parts.append("[" + ",".join(current) + "]")
            current, size = [], 0
        current.append(text)
        size += len(text.encode()) + 1
    if current:
        parts.append("[" + ",".join(current) + "]")
    manifest = {
        "format": FORMAT, "count": len(rows), "parts": len(parts), "recipe_base": RECIPE_BASE, "tags": TAGS,
        "categories": shopping.CATEGORIES, "vague_units": sorted(shopping.VAGUE_UNITS), "unit_plural": shopping.UNIT_PLURAL,
        # word lists behind the merge key, so the site gives a pantry word typed by a user the same key as a recipe line
        "merge": {"irregular": shopping._IRREGULAR, "synonyms": shopping._SYNONYMS, "size_words": sorted(shopping._SIZE_WORDS)},
        "words": {"winter": settings["winter_words"], "summer": settings["summer_words"], "rare": settings["rare_words"]},
        "defaults": {k: DEFAULT_SETTINGS[k] for k in _SHARED_DEFAULTS},
    }
    digest = hashlib.sha1(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode())
    for part in parts:
        digest.update(part.encode())
    manifest["version"] = digest.hexdigest()[:16]
    return manifest, parts


STEP_COMPARE, STEP_PUBLISH = "Online catalogus vergelijken", "Catalogus online publiceren"


class PublishError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):          # Access answers an unknown caller with a redirect to its login page
        return None


def _call(method, path, body=None):
    url, client_id, secret = config()
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode())
    req = urllib.request.Request(url + path, data=data, method=method, headers={
        "CF-Access-Client-Id": client_id, "CF-Access-Client-Secret": secret,
        "Content-Type": "application/json; charset=utf-8", "User-Agent": "ha-weekmenu"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=60) as resp:
            text = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 401, 403):
            raise PublishError("Cloudflare Access liet de app niet binnen. Controleer het service token (client-id en "
                               "geheim) en de Service Auth-regel van de Access-toepassing.") from None
        detail = e.read().decode("utf-8", "replace")[:200]
        try:
            detail = json.loads(detail).get("error") or detail
        except ValueError:
            pass
        raise PublishError(f"de online site antwoordde HTTP {e.code}: {detail}") from None
    except (urllib.error.URLError, OSError) as e:
        raise PublishError(f"de online site is niet bereikbaar: {getattr(e, 'reason', e)}") from None
    try:
        return json.loads(text)
    except ValueError:
        raise PublishError("de online site gaf geen bruikbaar antwoord; klopt het adres?") from None


def status(db):
    """What the UI shows about publishing."""
    row = db.one("SELECT value FROM settings WHERE key='_online'")
    try:
        data = json.loads(row["value"]) if row else {}
    except ValueError:
        data = {}
    return {"configured": configured(), "url": config()[0] or None, "version": data.get("version"),
            "count": data.get("count"), "pushed_at": data.get("pushed_at"), "error": data.get("error")}


def _remember(db, **fields):
    data = {k: v for k, v in status(db).items() if k in ("version", "count", "pushed_at", "error")}
    data.update(fields)
    db.x("INSERT INTO settings(key, value) VALUES('_online', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
         (json.dumps(data, ensure_ascii=False),))


def publish(db, progress=None, force=False):
    """Push the catalogue when the site has another version. Returns 'pushed' or 'unchanged'."""
    if not configured():
        raise PublishError("de online site is niet ingesteld (adres, client-id en geheim in de configuratie van de app)")
    progress = progress if progress is not None else {}
    try:
        manifest, parts = export(db)
        if not manifest["count"]:
            raise PublishError("de catalogus is nog leeg")
        begin(progress, STEP_COMPARE)
        remote = _call("GET", "/api/push/status")
        if not force and remote.get("version") == manifest["version"]:
            _remember(db, version=manifest["version"], count=manifest["count"], error=None)
            note(progress, "niets veranderd")
            return "unchanged"
        begin(progress, STEP_PUBLISH, total=len(parts))
        _call("POST", "/api/push/begin", manifest)
        for n, part in enumerate(parts):
            _call("PUT", f"/api/push/part/{manifest['version']}/{n}", part.encode())
            progress["done"] = n + 1
        _call("POST", "/api/push/commit", {"version": manifest["version"]})
    except PublishError as e:
        _remember(db, error=str(e))
        raise
    _remember(db, version=manifest["version"], count=manifest["count"], pushed_at=now_iso(), error=None)
    db.log(f"Catalogus online gepubliceerd: {manifest['count']} recepten in {len(parts)} delen")
    return "pushed"
