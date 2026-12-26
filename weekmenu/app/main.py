"""Weekmenu: weekly dinner proposal from Dagelijkse kost, as a Home Assistant app.

Runs a small web server (Home Assistant ingress), a scheduler and one
background job at a time (crawl, self-test, generate).
"""
import json
import mimetypes
import os
import signal
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import ai
import colruyt
import ha
import matching
import online
import selector
from progress import FAILED, STOPPED, Progress, begin, note
import shopping
from crawler import BASE, Crawler
from db import DB, TAGS, now_iso
from recipe_parser import PARSER_VERSION

VERSION = "0.6.3"
PORT = int(os.environ.get("WEEKMENU_PORT", "8099"))
DISPLAY_PORT = int(os.environ.get("WEEKMENU_DISPLAY_PORT", "8100"))   # read-only family display
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
ALLOWED_CLIENTS = {"172.30.32.2", "127.0.0.1", "::1"}  # HA ingress proxy only
DEV = bool(os.environ.get("WEEKMENU_DEV"))


JOB_TITLES = {"selftest": "Zelftest", "update": "Recepten bijwerken", "weekly": "Wekelijkse run: recepten bijwerken en menu maken",
              "generate": "Weekmenu maken", "tidy": "Boodschappenlijst opschonen", "match": "Producten zoeken bij Colruyt",
              "fill": "Winkelmand vullen", "publish": "Catalogus online publiceren"}
STEP_SELFTEST, STEP_TIDY = "Vijf recepten ophalen en ontleden", "Boodschappenlijst groeperen (AI)"
STEP_INDEX, STEP_FETCH, STEP_TAG = "Lijst van recepten ophalen bij Dagelijkse Kost", "Nieuwe recepten ophalen", "Onduidelijke recepten labelen (AI)"


class App:
    def __init__(self, db=None):
        self.db = db or DB()
        self.crawler = Crawler(self.db)
        self.job = {"running": False, "kind": None, "started": None, "finished": None, "error": None, "notice": None, "result": None,
                    "progress": {}}
        self.job_lock = threading.Lock()
        self.stop = threading.Event()
        self.shutdown = threading.Event()
        self._pool_cache = (None, None)
        matching.upgrade(self.db)

    # -- small key/value store next to the settings -------------------------
    def kv_get(self, key, default=None):
        row = self.db.one("SELECT value FROM settings WHERE key=?", ("_" + key,))
        try:
            return json.loads(row["value"]) if row else default
        except ValueError:
            return default

    def kv_set(self, key, value):
        self.db.x("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  ("_" + key, json.dumps(value, ensure_ascii=False)))

    # -- jobs --------------------------------------------------------------
    def start_job(self, kind, **kw):
        with self.job_lock:
            if self.job["running"]:
                return False
            self.stop.clear()
            self.job.update(running=True, kind=kind, started=now_iso(), finished=None, error=None, notice=None, result=None,
                            progress=Progress(JOB_TITLES.get(kind, kind)))
        threading.Thread(target=self._run_job, args=(kind, kw), daemon=True).start()
        return True

    def _run_job(self, kind, kw):
        prog = self.job["progress"]
        results = []
        try:
            settings = self.db.get_settings()
            tagging = settings["ai_tagging"] and ai.available()
            update = [STEP_INDEX, STEP_FETCH, STEP_TAG if tagging else None, online.STEP_PUBLISH if online.configured() else None]
            prog.plan(*{"selftest": [STEP_SELFTEST], "update": update, "publish": [online.STEP_COMPARE, online.STEP_PUBLISH],
                        "weekly": update + selector.generate_steps(self.db, kw.get("use_ai")),
                        "generate": selector.generate_steps(self.db, kw.get("use_ai")), "tidy": [STEP_TIDY],
                        "match": matching.match_steps(self.db), "fill": [matching.STEP_FILL]}.get(kind, []))
            if kind == "selftest":
                prog.begin(STEP_SELFTEST)
                report = self.crawler.selftest()
                self.kv_set("selftest", report)
                self.db.log("Zelftest: " + json.dumps(report.get("summary") or report.get("index_error"), ensure_ascii=False))
                summary = report.get("summary")
                results.append(f"{summary['recipes_ok']} van {len(report.get('recipes') or [])} recepten goed ontleed" if summary
                               else "de lijst van recepten was niet op te halen")
            if kind in ("update", "weekly"):
                try:
                    results.append(self._update(prog))
                except Exception as e:
                    if kind == "update":
                        raise
                    # the weekly menu must not depend on the site being reachable that morning
                    self.job["error"] = f"bijwerken mislukt: {type(e).__name__}: {e}"
                    self.db.log(f"Catalogus bijwerken mislukt, menu wordt toch gemaakt: {e}", "warning")
                    prog.fail("mislukt, het menu wordt toch gemaakt")
            if kind == "publish":
                done = online.publish(self.db, prog, force=bool(kw.get("force")))
                results.append("catalogus gepubliceerd" if done == "pushed" else "de online catalogus was al bij")
            if kind == "tidy":
                prog.begin(STEP_TIDY)
                results.append("lijst gegroepeerd" if shopping.tidy(self.db, kw["start"]) else "niets te groeperen")
            if kind == "match":
                m = matching.match_menu(self.db, kw["start"], prog, self.stop, force=bool(kw.get("force")))
                results.append(f"{m['chosen'] + m['remembered']} producten gekozen, {m['none']} niet gevonden"
                               + (f", {m['kept']} ongewijzigd" if m["kept"] else ""))
            if kind == "fill":
                f = matching.fill_cart(self.db, kw["start"], prog, self.stop)
                results.append(f"{f['ok']} producten in de winkelmand" + (f", {f['failed']} geweigerd" if f["failed"] else ""))
            if kind in ("generate", "weekly") and not self.stop.is_set():
                start = selector.generate(self.db, start=kw.get("start"), use_ai=kw.get("use_ai"), progress=prog)
                menu = self.db.one("SELECT method, notes FROM menus WHERE start=?", (start.isoformat(),))
                problems = [p for p in json.loads(menu["notes"] or "[]") if not p.startswith("Tip:")]
                results.append(f"menu vanaf {start.day}/{start.month} gemaakt ({menu['method']})"
                               + (f"; let op: {'; '.join(problems)}" if problems else ""))
        except colruyt.RateLimited as e:
            # not a failure of the app: the shop asks for a pause, and what was done so far is kept
            self.job["notice"] = str(e)
            self.db.log(f"Taak '{kind}' onderbroken: {e}", "warning")
        except Exception as e:
            self.job["error"] = f"{type(e).__name__}: {e}"
            self.db.log(f"Taak '{kind}' mislukt: {self.job['error']}", "error")
        finally:
            failed = self.job["error"] and not results
            prog.finish(FAILED if failed else STOPPED if self.stop.is_set() or self.job["notice"] else "klaar")
            self.job.update(running=False, finished=now_iso(), result="; ".join(r for r in results if r) or None)
            ha.publish(self.db, self.job)

    def _update(self, prog):
        begin(prog, STEP_INDEX)
        idx = self.crawler.refresh_index()
        self.db.log(f"Index: {idx['found']} recepten gevonden, {idx['new']} nieuw ({idx['source']})")
        note(prog, f"{idx['found']} recepten, {idx['new']} nieuw")
        begin(prog, STEP_FETCH)
        res = self.crawler.crawl(prog, self.stop)
        self.db.log(f"Recepten opgehaald: {res['ok']} gelukt, {res['failed']} mislukt van {res['total']}")
        note(prog, f"{res['ok']} opgehaald" + (f", {res['failed']} mislukt" if res["failed"] else "") if res["total"] else "niets nieuws")
        if self.db.get_settings()["ai_tagging"] and ai.available() and not self.stop.is_set():
            begin(prog, STEP_TAG)
            n = ai.tag_unsure(self.db, self.stop, progress=prog)
            note(prog, f"{n} gelabeld" if n else "niets te labelen")
            if n:
                self.db.log(f"AI heeft {n} onduidelijke recepten gelabeld")
        self.kv_set("last_update", now_iso())
        if online.configured() and not self.stop.is_set():
            # the online site for other households follows the catalogue by itself; it never blocks the Pi's own work
            try:
                online.publish(self.db, prog)
            except online.PublishError as e:
                self.db.log(f"Catalogus online publiceren mislukt: {e}", "warning")
                note(prog, "mislukt")
        return f"{idx['new']} nieuwe recepten gevonden, {res['ok']} opgehaald"

    def job_view(self):
        """The job as plain data for the browser and Home Assistant; the job thread may be changing it meanwhile."""
        for _ in range(5):
            try:
                view = dict(self.job)
                view["progress"] = json.loads(json.dumps(self.job["progress"]))
                view["ai_busy"] = ai.busy()
                return view
            except RuntimeError:              # a key was added during the copy
                continue
        return dict(self.job, progress={"step": self.job["progress"].get("step", ""), "steps": []}, ai_busy=None)

    # -- scheduler ---------------------------------------------------------
    def local_now(self, settings):
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo(settings["timezone"]))
        except Exception:
            return datetime.now()

    def next_run(self, settings, now=None):
        """Next scheduled weekly run as a naive local datetime."""
        now = now or self.local_now(settings)
        hh, mm = (int(x) for x in settings["run_time"].split(":"))
        for i in range(8):
            d = now.date() + timedelta(days=i)
            if d.weekday() != settings["run_weekday"]:
                continue
            if i == 0 and self.kv_get("last_auto_run") == d.isoformat():
                continue
            return datetime.combine(d, datetime.min.time()).replace(hour=hh, minute=mm)
        return None

    def scheduler_tick(self, now=None):
        """Start the weekly run when it is due. Returns True if a run was started."""
        settings = self.db.get_settings()
        if not settings["auto_run"]:
            return False
        now = now or self.local_now(settings)
        today = now.date()
        if today.weekday() != settings["run_weekday"] or now.strftime("%H:%M") < settings["run_time"]:
            return False
        if self.kv_get("last_auto_run") == today.isoformat():
            return False
        start = today + timedelta(days=settings["start_offset_days"])
        covered = self.db.one("SELECT start FROM menus WHERE start <= ? AND date(start, '+6 days') >= ?",
                              (start.isoformat(), start.isoformat()))
        if covered:
            self.kv_set("last_auto_run", today.isoformat())
            self.db.log(f"Automatische run overgeslagen: er is al een menu dat {start.isoformat()} dekt")
            return False
        if self.start_job("weekly", start=start):
            self.kv_set("last_auto_run", today.isoformat())
            self.db.log(f"Automatische wekelijkse run gestart voor menu vanaf {start.isoformat()}")
            return True
        return False

    def colruyt_daily_check(self, now=None):
        """One cart read a day, so an expired Collect&Go login is noticed before the weekly run."""
        settings = self.db.get_settings()
        today = (now or self.local_now(settings)).date().isoformat()
        st = colruyt.status(self.db)
        if not st["connected"] or st["ok"] is False or self.kv_get("colruyt_check_day") == today:
            return False
        self.kv_set("colruyt_check_day", today)
        after = colruyt.check(self.db)
        if after["ok"] is False:
            self.db.log("Collect&Go-sessie is verlopen: verbind opnieuw op het tabblad Colruyt", "warning")
        return True

    def scheduler_loop(self):
        last_publish = 0.0
        while not self.shutdown.wait(30):
            try:
                self.scheduler_tick()
                self.colruyt_daily_check()
                self.enrich_menus()
                if time.monotonic() - last_publish > 300:
                    ha.publish(self.db, self.job)
                    last_publish = time.monotonic()
            except Exception as e:
                print(f"[error] scheduler: {e}", flush=True)

    def pool_stats(self, settings, today):
        """How many main dishes each filter removes right now (cached until settings or catalogue change)."""
        n = self.db.one("SELECT COUNT(*) AS n, MAX(fetched_at) AS f, SUM(blocked) AS b FROM recipes WHERE status='ok'")
        m = self.db.one("SELECT COUNT(*) AS n, MAX(id) AS i FROM menu_items")
        key = json.dumps([settings, n, m, today.isoformat()], sort_keys=True)
        if self._pool_cache[0] != key:
            stats = {}
            selector.load_pool(self.db, settings, today, when=today + timedelta(days=1), stats=stats)
            self._pool_cache = (key, stats)
        return self._pool_cache[1]

    # -- data for the UI ----------------------------------------------------
    def state(self):
        db = self.db
        settings = db.get_settings()
        today = selector.local_today(settings)
        c = db.one("""SELECT COUNT(*) AS total, SUM(status='ok') AS ok, SUM(status='new') AS todo,
                      SUM(status='nodata') AS nodata, SUM(status IN ('error','gone')) AS failed,
                      SUM(status='ok' AND is_main=1) AS main, SUM(status='ok' AND is_main IS NULL) AS no_category,
                      SUM(status='ok' AND is_main=1 AND minutes IS NULL) AS main_no_time,
                      SUM(status='ok' AND is_main=1 AND minutes <= ?) AS main_quick,
                      SUM(blocked) AS blocked FROM recipes""", (settings["weekday_max_minutes"],)) or {}
        by_tag = {r["tag"] or "other": r["n"] for r in db.q(
            "SELECT tag, COUNT(*) AS n FROM recipes WHERE status='ok' AND is_main=1 GROUP BY tag")}
        quick_by_tag = {r["tag"] or "other": r["n"] for r in db.q(
            "SELECT tag, COUNT(*) AS n FROM recipes WHERE status='ok' AND is_main=1 AND minutes <= ? GROUP BY tag",
            (settings["weekday_max_minutes"],))}
        usage = db.one("""SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens),0) AS input,
                          COALESCE(SUM(output_tokens),0) AS output FROM ai_usage
                          WHERE ts >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-30 days')""")
        nxt = self.next_run(settings) if settings["auto_run"] else None
        return {
            "version": VERSION, "today": today.isoformat(), "settings": settings, "tags": TAGS,
            "tag_nl": selector.TAG_NL, "day_names": selector.DAY_NAMES, "source": BASE,
            "ai": {"available": ai.available(), "model": ai.model(), "usage_30d": usage},
            "job": self.job_view(),
            "catalog": {k: (v or 0) for k, v in c.items()} | {"by_tag": by_tag, "quick_by_tag": quick_by_tag,
                                                             "last_update": self.kv_get("last_update")},
            "menus": self.menus(settings, today),
            "pool": self.pool_stats(settings, today),
            "colruyt": colruyt.status(db),
            "online": online.status(db),
            "selftest": self.kv_get("selftest"),
            "next_run": nxt.strftime("%Y-%m-%d %H:%M") if nxt else None,
            "log": db.q("SELECT ts, level, msg FROM log ORDER BY id DESC LIMIT 40"),
            "parser_version": PARSER_VERSION,
        }

    def menus(self, settings, today):
        out = []
        for start in selector.current_menus(self.db, today):
            view = selector.menu_view(self.db, start, settings)
            if view:
                for day in view["days"]:
                    if "ingredients" in day:
                        day["ingredients"] = shopping.recipe_lines(day["ingredients"], day.pop("serves", None), settings["persons"])
                view["persons"] = settings["persons"]
                view["shopping"] = shopping.build(self.db, start, settings)
                view["shopping"]["colruyt"] = matching.view(
                    self.db, start, [i for c in view["shopping"]["categories"] for i in c["items"]])
                out.append(view)
        return out

    def display(self, manage=False):
        """Read-only data for the family display: today's dish and the days that follow."""
        settings = self.db.get_settings()
        today = selector.local_today(settings)
        by_date = {}
        for start in selector.current_menus(self.db, today):
            view = selector.menu_view(self.db, start, settings)
            for d in (view or {}).get("days", []):
                if d.get("name") and d["date"] >= today.isoformat():
                    by_date.setdefault(d["date"], {
                        "date": d["date"], "weekday": d["weekday"], "name": d["name"], "minutes": d["minutes"],
                        "type": d["tag_nl"], "image": d["image"], "url": d["url"],
                        "brief": d["brief"] or (d["reason"] if d["reason"] != "vervangen" else "")})
        days = [by_date[k] for k in sorted(by_date)]
        return {"today": today.isoformat(), "weekday": selector.DAY_NAMES[today.weekday()],
                "dish": next((d for d in days if d["date"] == today.isoformat()), None),
                "upcoming": [d for d in days if d["date"] > today.isoformat()][:6], "manage": manage}

    def enrich_menus(self, limit=3):
        """Fetch descriptions for dishes on current menus that do not have one yet (a few per call)."""
        if self.job["running"]:
            return 0
        today = selector.local_today(self.db.get_settings()).isoformat()
        rows = self.db.q("""SELECT DISTINCT r.url FROM menu_items m JOIN recipes r ON r.url = m.url
                            WHERE m.active=1 AND r.description IS NULL AND m.day >= ? LIMIT ?""", (today, limit))
        for row in rows:
            self.crawler.enrich(row["url"])
        return len(rows)

    def recipes(self, q="", tag="", scope="main"):
        where, args = ["status='ok'"], []
        if scope == "main":
            where.append("is_main=1")
        elif scope == "blocked":
            where.append("blocked=1")
        elif scope == "unsure":
            where.append("tag_source='rules-unsure'")
        if tag in TAGS:
            where.append("tag=?")
            args.append(tag)
        if q:
            where.append("(LOWER(name) LIKE ? OR LOWER(ingredients) LIKE ?)")
            args += [f"%{q.lower()}%"] * 2
        return self.db.q(f"""SELECT url, name, category, minutes, tag, tag_source, tag_why, veg_strict, blocked, is_main
                             FROM recipes WHERE {' AND '.join(where)} ORDER BY name LIMIT 100""", args)


class Handler(BaseHTTPRequestHandler):
    app = None
    server_version = "Weekmenu"

    def log_message(self, *args):  # keep the app log quiet
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self):
        if DEV or self.client_address[0] in ALLOWED_CLIENTS:
            return True
        self._send(403, {"error": "alleen bereikbaar via Home Assistant"})
        return False

    def _path(self):
        u = urlparse(self.path)
        return "/" + u.path.strip("/"), {k: v[0] for k, v in parse_qs(u.query).items()}

    def do_GET(self):
        if not self._allowed():
            return
        path, query = self._path()
        try:
            if path == "/":
                return self._file("index.html")
            if path.startswith("/static/"):
                return self._file(path[len("/static/"):])
            if path == "/display":
                return self._file("display.html")
            if path == "/api/display":
                return self._send(200, self.app.display(manage=True))
            if path == "/api/state":
                return self._send(200, self.app.state())
            if path == "/api/recipes":
                return self._send(200, self.app.recipes(query.get("q", ""), query.get("tag", ""), query.get("scope", "main")))
            self._send(404, {"error": "niet gevonden"})
        except Exception as e:
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def _file(self, name):
        full = os.path.normpath(os.path.join(STATIC, name))
        if not full.startswith(STATIC + os.sep) or not os.path.isfile(full):
            return self._send(404, {"error": "niet gevonden"})
        with open(full, "rb") as f:
            self._send(200, f.read(), mimetypes.guess_type(full)[0] or "application/octet-stream")

    def do_POST(self):
        if not self._allowed():
            return
        path, _ = self._path()
        app = self.app
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            if path == "/api/settings":
                app.db.save_settings(body)
                ha.publish(app.db, app.job)
                return self._send(200, {"ok": True})
            if path == "/api/job":
                kind = body.get("kind")
                if kind not in ("selftest", "update", "generate", "weekly", "tidy", "match", "fill", "publish"):
                    return self._send(400, {"error": "onbekende taak"})
                kw = {}
                if body.get("start"):
                    kw["start"] = date.fromisoformat(body["start"])
                if "use_ai" in body:
                    kw["use_ai"] = bool(body["use_ai"])
                if kind == "publish":
                    kw["force"] = bool(body.get("force"))
                    if not online.configured():
                        return self._send(400, {"error": "de online site is nog niet ingesteld in de configuratie van de app"})
                if kind in ("match", "fill"):
                    kw["force"] = bool(body.get("force"))
                    if not kw.get("start"):
                        return self._send(400, {"error": "geen menu gekozen"})
                    if not colruyt.status(app.db)["connected"]:
                        return self._send(400, {"error": "nog niet verbonden met Collect&Go (tabblad Colruyt)"})
                if kind == "tidy" and not (kw.get("start") and ai.available()):
                    return self._send(400, {"error": "geen menu gekozen of geen API-sleutel ingesteld"})
                if not app.start_job(kind, **kw):
                    return self._send(409, {"error": "er loopt al een taak"})
                return self._send(200, {"ok": True})
            if path == "/api/stop":
                app.stop.set()
                return self._send(200, {"ok": True})
            if path == "/api/replace":
                name = selector.replace_day(app.db, date.fromisoformat(body["start"]), date.fromisoformat(body["day"]),
                                            want_tag=body.get("tag"))
                ha.publish(app.db, app.job)
                return self._send(200, {"ok": True, "name": name})
            if path == "/api/approve":
                status = "proposed" if body.get("undo") else "approved"
                app.db.x("UPDATE menus SET status=? WHERE start=?", (status, body["start"]))
                tidying = False
                if status == "approved" and app.db.get_settings()["ai_shopping"] and ai.available():
                    tidying = app.start_job("tidy", start=date.fromisoformat(body["start"]))
                ha.publish(app.db, app.job)
                return self._send(200, {"ok": True, "tidying": tidying})
            if path == "/api/colruyt/connect":
                return self._send(200, colruyt.connect(app.db, str(body.get("paste") or "")))
            if path == "/api/colruyt/check":
                return self._send(200, colruyt.check(app.db))
            if path == "/api/colruyt/test":
                mode = body.get("mode")
                if mode not in ("read", "search", "write"):
                    return self._send(400, {"error": "onbekende test"})
                return self._send(200, colruyt.test(app.db, mode, str(body.get("query") or "melk")[:60]))
            if path == "/api/colruyt/disconnect":
                colruyt.disconnect(app.db)
                return self._send(200, {"ok": True})
            if path == "/api/match":
                matching.set_choice(app.db, date.fromisoformat(body["start"]), str(body["key"]), body.get("entry_id"),
                                    body.get("qty", 1), bool(body.get("skip")))
                return self._send(200, {"ok": True})
            if path == "/api/check":
                shopping.set_checked(app.db, date.fromisoformat(body["start"]), str(body["key"]), bool(body.get("checked")))
                ha.publish(app.db, app.job)
                return self._send(200, {"ok": True})
            if path == "/api/delete":
                app.db.x("DELETE FROM menu_items WHERE start=?", (body["start"],))
                app.db.x("DELETE FROM menus WHERE start=?", (body["start"],))
                app.db.x("DELETE FROM shopping_checks WHERE start=?", (body["start"],))
                app.db.x("DELETE FROM shopping_ai WHERE start=?", (body["start"],))
                app.db.x("DELETE FROM shopping_matches WHERE start=?", (body["start"],))
                ha.publish(app.db, app.job)
                return self._send(200, {"ok": True})
            if path == "/api/recipe":
                url = body["url"]
                if body.get("tag") in TAGS:
                    app.db.x("UPDATE recipes SET tag=?, tag_source='manual', veg_strict=?, tag_why='handmatig' WHERE url=?",
                             (body["tag"], int(body["tag"] == "vegetarian"), url))
                if "blocked" in body:
                    app.db.x("UPDATE recipes SET blocked=? WHERE url=?", (int(bool(body["blocked"])), url))
                return self._send(200, {"ok": True})
            self._send(404, {"error": "niet gevonden"})
        except colruyt.ColruytError as e:
            self._send(400, {"error": str(e)})
        except (KeyError, ValueError) as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            self._send(500, {"error": f"{type(e).__name__}: {e}"})


class DisplayHandler(Handler):
    """Second, read-only server for the family display. Serves the page, its fonts and one JSON
    document; nothing here can change anything and no settings or account data are exposed."""

    def _allowed(self):
        return True

    def do_GET(self):
        path, _ = self._path()
        try:
            if path in ("/", "/display"):
                return self._file("display.html")
            if path.startswith("/static/fonts/"):
                return self._file(path[len("/static/"):])
            if path == "/api/display":
                return self._send(200, self.app.display(manage=False))
            self._send(404, {"error": "niet gevonden"})
        except Exception as e:
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        self._send(405, {"error": "alleen lezen"})


def main():
    app = App()
    Handler.app = app
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True

    def bye(*_):
        app.shutdown.set()
        app.stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    try:
        display = ThreadingHTTPServer(("0.0.0.0", DISPLAY_PORT), DisplayHandler)
        display.daemon_threads = True
        threading.Thread(target=display.serve_forever, daemon=True).start()
    except OSError as e:
        app.db.log(f"Weergave op poort {DISPLAY_PORT} niet gestart: {e}", "warning")
    threading.Thread(target=app.scheduler_loop, daemon=True).start()
    app.db.log(f"Weekmenu {VERSION} gestart op poort {PORT}; AI {'beschikbaar' if ai.available() else 'niet ingesteld'}")
    ha.publish(app.db, app.job)
    server.serve_forever()


if __name__ == "__main__":
    main()
