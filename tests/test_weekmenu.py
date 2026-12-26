"""Offline tests: parser, tagger, selector rules and an end-to-end run against a fake site.

Run from the repository root:  python3 -m unittest discover -s tests -v
"""
import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import unquote
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "weekmenu", "app"))

# ---- fake Dagelijkse kost site ------------------------------------------------
PROTEINS = [("Kabeljauw", ["600 g kabeljauwhaasje", "1 citroen"], "fish"),
            ("Zalm", ["4 zalmmoten", "2 dl room", "1 el vissaus"], "fish"),
            ("Kip", ["4 kipfilets", "200 g spekjes"], "poultry"),
            ("Kalkoen", ["600 g kalkoengebraad", "3 dl kippenbouillon"], "poultry"),
            ("Stoofvlees", ["1 kg rundvlees", "2 uien, fijngehakt"], "meat"),
            ("Varkenshaasje", ["2 varkenshaasjes", "1 ui"], "meat"),
            ("Bloemkoolsteak", ["1 bloemkool", "50 g boter", "peterselie, fijngehakt"], "vegetarian"),
            ("Quiche met prei", ["4 eieren", "3 preistengels", "2 dl groentebouillon"], "vegetarian"),
            ("Paella", ["300 g mosselen", "2 kippenbouten", "1 chorizo"], "other")]
SITE = {}
for i in range(180):
    title, ings, tag = PROTEINS[i % len(PROTEINS)]
    minutes = [20, 30, 40, 45, 60, 90, None][i % 7]
    cat = "Hoofdgerecht" if i % 6 else "Dessert"
    SITE[f"gerecht-{i}"] = {"name": f"{title} variant {i}", "ings": ings, "minutes": minutes, "cat": cat, "tag": tag,
                           "style": i % 3}


def recipe_page(slug):
    r = SITE[slug]
    about = f"{r['name']} is een stevige klassieker. Jeroen maakt hem met verse groenten en een scheutje room. Lekker voor het hele gezin."
    data = {"@context": "https://schema.org", "@type": "Recipe", "name": r["name"], "recipeCategory": r["cat"],
            "recipeIngredient": r["ings"], "recipeYield": "4 personen", "description": about,
            "image": [os.environ.get("WEEKMENU_BASE", "") + f"/img/{sum(map(ord, slug)) % 6}.jpg"]}
    if r["minutes"]:
        data["totalTime"] = f"PT{r['minutes'] // 60}H{r['minutes'] % 60}M" if r["minutes"] >= 60 else f"PT{r['minutes']}M"
    if r["style"] == 0:      # JSON-LD script tag
        return f'<html><head><script type="application/ld+json">{json.dumps(data)}</script></head><body>x</body></html>'
    if r["style"] == 1:      # only inside the streamed Next.js payload
        chunk = json.dumps("12:" + json.dumps({"props": {"jsonLd": {"@graph": [data]}}}))
        return f'<html><body><script>self.__next_f.push([1,{chunk}])</script></body></html>'
    # visible page only (no ingredients available this way)
    t = "" if not r["minutes"] else (f"{r['minutes'] // 60}u {r['minutes'] % 60}m" if r["minutes"] >= 60 else f"{r['minutes']}m")
    return (f'<html><head><meta property="og:title" content="{r["name"]} | Dagelijkse kost"/>'
            f'<meta property="og:description" content="{about}"/></head><body>'
            f'<h1>{r["name"]}</h1><div><span>Totale tijd</span><span>{t}</span></div>'
            f'<div><span>Type gerecht</span><a href="/gerechten/zoeken?type=x">{r["cat"]}</a></div></body></html>')


PLACEHOLDERS = {}       # filled by dev_server.py with stand-in dish photos


class FakeSite(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/robots.txt":
            body, code = "User-agent: *\nDisallow: /profile/\n", 200
        elif path == "/az-index":
            body = "<html><body>" + "".join(f'<a href="/gerechten/{s}">{SITE[s]["name"]}</a>' for s in SITE) + \
                   '<a href="/gerechten/zoeken?sort=newest">recent</a></body></html>'
            code = 200
        elif path.startswith("/img/"):
            raw = PLACEHOLDERS.get(path.rsplit("/", 1)[-1], b"")
            self.send_response(200 if raw else 404)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        elif path.startswith("/gerechten/") and path.rsplit("/", 1)[-1] in SITE:
            body, code = recipe_page(path.rsplit("/", 1)[-1]), 200
        else:
            body, code = "nope", 404
        raw = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


_site = ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
threading.Thread(target=_site.serve_forever, daemon=True).start()
os.environ["WEEKMENU_BASE"] = f"http://127.0.0.1:{_site.server_address[1]}"
os.environ["WEEKMENU_FAST"] = "1"
os.environ["WEEKMENU_DATA"] = tempfile.mkdtemp()
os.environ.pop("ANTHROPIC_API_KEY", None)

import recipe_parser as rp  # noqa: E402
import selector  # noqa: E402
from db import DB, TAGS  # noqa: E402
from main import App  # noqa: E402
from tagger import tag_recipe  # noqa: E402


class ParserTests(unittest.TestCase):
    def test_durations(self):
        cases = {"PT45M": 45, "PT1H10M": 70, "P0DT1H": 60, "1u 10m": 70, "45 min": 45, "2 uur": 120, "70": 70,
                 "": None, None: None, "PT0M": None, "straks": None}
        for raw, want in cases.items():
            self.assertEqual(rp.parse_duration(raw), want, raw)

    def test_links(self):
        page = ('<a href="/gerechten/chili-con-carne">x</a> <a href="https://dagelijksekost.vrt.be/gerechten/aardappelpuree-0">y</a>'
                ' <a href="/gerechten/zoeken?sort=newest">z</a> {"href":"\\/gerechten\\/ajo-blanco"} /gerechten/chili-con-carne')
        self.assertEqual(rp.extract_recipe_links(page), [
            "https://dagelijksekost.vrt.be/gerechten/chili-con-carne",
            "https://dagelijksekost.vrt.be/gerechten/aardappelpuree-0",
            "https://dagelijksekost.vrt.be/gerechten/ajo-blanco"])

    def test_three_page_styles(self):
        for slug in ("gerecht-3", "gerecht-4", "gerecht-5"):   # styles 0, 1, 2
            rec = rp.parse_recipe(recipe_page(slug), f"https://x/gerechten/{slug}")
            src = SITE[slug]
            self.assertEqual(rec["name"], src["name"], slug)
            self.assertEqual(rec["minutes"], src["minutes"], slug)
            self.assertEqual((rec["category"] or "").lower(), src["cat"].lower(), slug)
            if src["style"] != 2:
                self.assertEqual(rec["ingredients"], src["ings"], slug)

    def test_page_without_data(self):
        rec = rp.parse_recipe("<html><body>niets</body></html>", "https://x/gerechten/leeg")
        self.assertIsNone(rec["name"])
        self.assertEqual(rec["ingredients"], [])


class TaggerTests(unittest.TestCase):
    CASES = [
        ("Kabeljauw met spek en prei", ["4 moten kabeljauw", "150 g spekblokjes"], "fish"),
        ("Pasta met scampi", ["400 g linguine", "16 scampi", "1 dl visfumet"], "fish"),
        ("Tong meunière", ["4 tongen", "100 g boter", "1 citroen"], "fish"),
        ("Tonijnsteak met sesam", ["4 tonijnsteaks", "sesamzaad"], "fish"),
        ("Vol-au-vent", ["1 soepkip", "250 g gemengd gehakt", "250 g champignons"], "meat"),
        ("Kip met curry", ["4 kipfilets", "1 ui, fijngehakt", "2 dl kippenbouillon"], "poultry"),
        ("Hoevekip uit de oven", ["1 hoevekip", "tijm"], "poultry"),
        ("Eendenborst met sinaasappel", ["2 eendenborsten", "2 sinaasappels"], "poultry"),
        ("Balletjes in tomatensaus", ["500 g gemengd gehakt", "1 blik tomaten"], "meat"),
        ("Gehaktbrood", ["1 kg gehakt", "2 eieren"], "meat"),
        ("Stoofvlees met friet", ["1 kg rundsstoofvlees", "2 uien"], "meat"),
        ("Pasta carbonara", ["400 g spaghetti", "150 g pancetta", "4 eidooiers"], "meat"),
        ("Lamskroon met boontjes", ["2 lamskronen", "400 g boontjes"], "meat"),
        ("Bloemkoolsteak met tahin", ["1 bloemkool", "2 el tahin", "peterselie, fijngehakt"], "vegetarian"),
        ("Risotto met paddenstoelen", ["300 g risottorijst", "250 g oesterzwammen", "1 l groentebouillon"], "vegetarian"),
        ("Salade met vleestomaat en mozzarella", ["4 vleestomaten", "2 bollen mozzarella"], "vegetarian"),
        ("Burgers van kikkererwten", ["1 blik kikkererwten", "4 hamburgerbroodjes", "1 ui, gehakt"], "vegetarian"),
        ("Lamsoor met ei", ["200 g lamsoor", "4 eieren"], "vegetarian"),
        ("Paella", ["300 g mosselen", "2 kippenbouten", "1 chorizo"], "other"),
    ]

    def test_cases(self):
        for name, ings, want in self.CASES:
            got = tag_recipe(name, ings)
            self.assertEqual(got["tag"], want, f"{name}: {got}")

    def test_strict_vegetarian_flag(self):
        self.assertEqual(tag_recipe("Preisoep", ["3 preien", "1 l kippenbouillon"])["veg_strict"], 0)
        self.assertEqual(tag_recipe("Preisoep", ["3 preien", "1 l groentebouillon"])["veg_strict"], 1)

    def test_no_ingredients_is_not_vegetarian(self):
        got = tag_recipe("Verrassing van de chef", [])
        self.assertEqual((got["tag"], got["confidence"]), ("other", "low"))


def fill_catalog(db, n=400, seed=1):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        tag = rng.choice(["fish", "vegetarian", "poultry", "meat", "meat", "other"])
        minutes = rng.choice([20, 25, 30, 35, 40, 45, 50, 60, 75, 90, 120, None])
        rows.append((f"u{i}", f"s{i}", f"Gerecht {i} {tag}", "Hoofdgerecht", minutes, "[]", tag, "rules",
                     int(tag == "vegetarian" and i % 2), "ok", 1))
    db.many("""INSERT INTO recipes(url, slug, name, category, minutes, ingredients, tag, tag_source, veg_strict, status, is_main)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""", rows)


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.db = DB(os.path.join(tempfile.mkdtemp(), "t.db"))
        fill_catalog(self.db)
        self.today = date(2026, 11, 30)  # a Monday

    def test_mix_that_cannot_be_met_gives_more_of_an_allowed_type(self):
        """No fish, no vegetarian, and too few 'other' dishes: the seventh day is meat or poultry, never fish."""
        mix = {"fish": {"min": 0, "max": 0}, "vegetarian": {"min": 0, "max": 0}, "poultry": {"min": 1, "max": 3},
               "meat": {"min": 1, "max": 3}, "other": {"min": 0, "max": 2}}
        self.db.save_settings({"mix": mix, "ai_selection": False})
        self.db.x("UPDATE recipes SET blocked=1 WHERE tag='other'")
        today = date(2026, 11, 30)
        for seed in range(6):
            start = selector.generate(self.db, start=today + timedelta(days=1 + 7 * seed), seed=seed, today=today)
            view = selector.menu_view(self.db, start)
            self.assertEqual(len(view["days"]), 7)
            self.assertEqual((view["counts"]["fish"], view["counts"]["vegetarian"]), (0, 0), view["problems"])
            self.assertEqual(view["counts"]["meat"] + view["counts"]["poultry"], 7)
            over = [p for p in view["problems"] if p.startswith("te veel")]
            self.assertEqual(len(over), 1, view["problems"])
            self.assertRegex(over[0], r"te veel (vlees|gevogelte) \(4/3\)")
            tip = [p for p in view["problems"] if p.startswith("Tip:")]
            self.assertEqual(len(tip), 1)
            self.assertIn("gemengd (0)", tip[0])
        # a mix that can be met gets no tip
        self.db.save_settings({"mix": dict(mix, meat={"min": 1, "max": 4})})
        start = selector.generate(self.db, start=today + timedelta(days=60), seed=1, today=today)
        self.assertEqual(selector.menu_view(self.db, start)["problems"], [])

    def assert_rules(self, start, settings):
        view = selector.menu_view(self.db, start, settings)
        self.assertEqual(view["problems"], [], view)
        self.assertEqual(len([d for d in view["days"] if d.get("name")]), 7)
        for d in view["days"]:
            day = date.fromisoformat(d["date"])
            if day.weekday() < 5:
                self.assertIsNotNone(d["minutes"], d)
                self.assertLessEqual(d["minutes"], settings["weekday_max_minutes"], d)
        for tag in TAGS:
            self.assertGreaterEqual(view["counts"][tag], settings["mix"][tag]["min"], view["counts"])
            self.assertLessEqual(view["counts"][tag], settings["mix"][tag]["max"], view["counts"])
        return view

    def test_default_rules_hold_for_many_weeks(self):
        settings = self.db.get_settings()
        seen = set()
        start = self.today + timedelta(days=1)
        for week in range(8):
            s = selector.generate(self.db, start=start + timedelta(weeks=week), seed=week, today=self.today)
            view = self.assert_rules(s, settings)
            urls = {d["url"] for d in view["days"]}
            self.assertFalse(urls & seen, "dish repeated within the no-repeat window")
            seen |= urls

    def test_custom_mix_and_limits(self):
        self.db.save_settings({"mix": {"fish": {"min": 2, "max": 2}, "vegetarian": {"min": 3, "max": 3},
                                       "poultry": {"min": 0, "max": 0}, "meat": {"min": 2, "max": 2},
                                       "other": {"min": 0, "max": 0}},
                               "weekday_max_minutes": 30, "weekend_max_minutes": 60, "strict_vegetarian": True})
        settings = self.db.get_settings()
        for seed in range(15):
            s = selector.generate(self.db, start=self.today + timedelta(days=1), seed=seed, today=self.today)
            view = self.assert_rules(s, settings)
            self.assertEqual(view["counts"], {"fish": 2, "vegetarian": 3, "poultry": 0, "meat": 2, "other": 0})
            for d in view["days"]:
                self.assertLessEqual(d["minutes"] or 0, 60)

    def test_exclusions_and_blocked(self):
        self.db.save_settings({"exclusions": ["fish"]})   # catalogue names contain the tag word
        self.db.x("UPDATE recipes SET blocked=1 WHERE tag='poultry'")
        s = selector.generate(self.db, start=self.today + timedelta(days=1), seed=3, today=self.today)
        view = selector.menu_view(self.db, s)
        self.assertEqual(view["counts"]["fish"], 0)
        self.assertEqual(view["counts"]["poultry"], 0)
        self.assertTrue(any("vis" in p for p in view["problems"]), view["problems"])  # minimum fish reported, not hidden

    def test_replace_keeps_rules(self):
        settings = self.db.get_settings()
        s = selector.generate(self.db, start=self.today + timedelta(days=1), seed=5, today=self.today)
        before = selector.menu_view(self.db, s, settings)
        for i in (0, 3, 5):
            selector.replace_day(self.db, s, s + timedelta(days=i), seed=i, today=self.today)
        after = self.assert_rules(s, settings)
        for i in (0, 3, 5):
            self.assertNotEqual(before["days"][i]["url"], after["days"][i]["url"])
        for i in (1, 2, 4, 6):
            self.assertEqual(before["days"][i]["url"], after["days"][i]["url"])

    def test_regenerate_gives_other_dishes(self):
        start = self.today + timedelta(days=1)
        selector.generate(self.db, start=start, seed=1, today=self.today)
        first = {d["url"] for d in selector.menu_view(self.db, start)["days"]}
        selector.generate(self.db, start=start, seed=2, today=self.today)
        second = {d["url"] for d in selector.menu_view(self.db, start)["days"]}
        self.assertFalse(first & second)

    def test_too_small_catalogue_reports_problem(self):
        self.db.x("DELETE FROM recipes WHERE tag != 'meat'")
        s = selector.generate(self.db, start=self.today + timedelta(days=1), seed=1, today=self.today)
        self.assertTrue(selector.menu_view(self.db, s)["problems"])


class EndToEndTests(unittest.TestCase):
    def test_crawl_tag_generate_and_schedule(self):
        app = App(DB(os.path.join(tempfile.mkdtemp(), "e2e.db")))
        report = app.crawler.selftest(5)
        self.assertEqual(report["index"]["found"], len(SITE))
        self.assertEqual(report["summary"]["recipes_ok"], 5)
        prog = {}
        res = app.crawler.crawl(prog, threading.Event())
        self.assertEqual(res["failed"], 0)
        rows = {r["slug"]: r for r in app.db.q("SELECT * FROM recipes")}
        self.assertEqual(len(rows), len(SITE))
        for slug, src in SITE.items():
            row = rows[slug]
            self.assertEqual(row["status"], "ok", slug)
            self.assertEqual(row["minutes"], src["minutes"], slug)
            self.assertEqual(row["is_main"], int(src["cat"] == "Hoofdgerecht"), slug)
            if src["style"] != 2:           # visible-only pages have no ingredient list
                self.assertEqual(row["tag"], src["tag"], f"{slug} {row['tag_why']}")
        self.assertEqual(app.crawler.pending(), [])          # nothing is fetched twice
        # scheduler: Monday 05:59 nothing, Monday 06:00 starts, second tick does not start again
        monday = datetime(2026, 11, 30, 5, 59)
        self.assertFalse(app.scheduler_tick(monday))
        self.assertTrue(app.scheduler_tick(monday.replace(hour=6, minute=0)))
        for _ in range(200):
            if not app.job["running"]:
                break
            threading.Event().wait(0.05)
        self.assertIsNone(app.job["error"])
        self.assertFalse(app.scheduler_tick(monday.replace(hour=6, minute=1)))
        menu = selector.menu_view(app.db, date(2026, 12, 1))
        self.assertIsNotNone(menu)
        self.assertEqual(menu["days"][0]["weekday"], "dinsdag")
        self.assertEqual(menu["days"][6]["weekday"], "maandag")
        self.assertEqual(len([d for d in menu["days"] if d.get("name")]), 7)
        state = app.state()
        self.assertEqual(state["catalog"]["ok"], len(SITE))
        json.dumps(state)   # must be serialisable for the UI


class MockAI(BaseHTTPRequestHandler):
    """Stands in for the Messages API: tags by keyword, picks menu days (one of them on purpose invalid)."""
    calls = []
    requests = []
    refuse_disabled = False     # behave like a model that cannot switch thinking off

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        import re
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        MockAI.requests.append(req)
        thinking_off = (req.get("thinking") or {}).get("type") == "disabled"
        if thinking_off and MockAI.refuse_disabled:
            return self._send(400, {"type": "error", "error": {"type": "invalid_request_error",
                              "message": '"thinking.type.disabled" is not supported for this model.'}})
        if not thinking_off and req["max_tokens"] < 10000:
            # like the real model: it thinks first, and the thinking uses up a small limit
            MockAI.calls.append((self.headers.get("x-api-key"), req["model"]))
            return self._send(200, {"content": [{"type": "thinking", "thinking": "..."}], "stop_reason": "max_tokens",
                                    "usage": {"input_tokens": 1234, "output_tokens": req["max_tokens"]}})
        MockAI.calls.append((self.headers.get("x-api-key"), req["model"]))
        user = req["messages"][0]["content"]
        if "search box" in req["system"]:
            out = []
            for m in re.finditer(r"^(\d+)\. (.*)$", user, re.M):
                name = m.group(2).strip().lower()
                # parsley is not found under its own name in the stand-in shop; the second term is
                out.append({"id": int(m.group(1)), "terms": ["bladpeterselie", "verse kruiden"] if "peterselie" in name else [name]})
            out.append({"id": 999, "terms": ["bestaat niet"]})          # unknown id: ignored
        elif "match lines" in req["system"]:
            ids = [int(m.group(1)) for m in re.finditer(r"^(\d+)\. ", user, re.M)]
            out = [{"id": i, "pick": 1, "qty": 2} for i in ids]
            if out:
                out[0]["pick"] = 99                       # out of range: that line must fall back to the rule
            if len(out) > 1:
                out[1]["pick"] = None                     # "none of these is the ingredient"
        elif "shopping list" in req["system"]:
            groups = {}
            for m in re.finditer(r"^(\d+) \| ([^|]+) \|", user, re.M):
                word = m.group(2).strip().lower().split()[-1]
                word = {"uien": "ui", "ajuin": "ui", "ajuinen": "ui", "knoflook": "look"}.get(word, word)
                groups.setdefault(word, []).append(int(m.group(1)))
            out = [{"name": k, "category": "Groenten & fruit" if k in ("ui", "look") else "Geen echt rayon", "ids": v}
                   for k, v in groups.items()]
            out[0]["ids"].append(9999)                       # unknown id: must be ignored
            dropped = out.pop()                               # model "forgets" a group: lines must survive anyway
            MockAI.dropped = dropped["ids"]
        elif "classify" in req["system"]:
            out = [{"id": int(m.group(1)), "tag": "fish" if "mossel" in m.group(2) else "meat", "veg_strict": False}
                   for m in re.finditer(r"^(\d+)\. (.*)$", user, re.M)]
        else:
            dates = re.findall(r"\d{4}-\d{2}-\d{2}", user)
            ids = [int(m.group(1)) for m in re.finditer(r"^(\d+) \| ", user, re.M)]
            out = {"days": [{"date": d, "id": ids[i * 3 % len(ids)], "reason": "past bij het seizoen"}
                            for i, d in enumerate(dict.fromkeys(dates))]}
            out["days"].append({"date": "1999-01-01", "id": 99999, "reason": "ongeldig"})
        content = [{"type": "text", "text": "```json\n" + json.dumps(out) + "\n```"}]
        if not thinking_off:
            content.insert(0, {"type": "thinking", "thinking": "..."})
        self._send(200, {"content": content, "stop_reason": "end_turn",
                         "usage": {"input_tokens": 1234, "output_tokens": 56}})


class AITests(unittest.TestCase):
    def setUp(self):
        import ai
        self.ai = ai
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), MockAI)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self._url = ai.API_URL
        ai.API_URL = f"http://127.0.0.1:{self.srv.server_address[1]}/v1/messages"
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        MockAI.calls.clear()
        MockAI.requests.clear()
        MockAI.refuse_disabled = False
        ai._keeps_thinking.clear()
        self.db = DB(os.path.join(tempfile.mkdtemp(), "ai.db"))
        fill_catalog(self.db)
        self.today = date(2026, 11, 30)

    def tearDown(self):
        self.ai.API_URL = self._url
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self.srv.shutdown()

    def test_ai_choice_is_validated_against_rules(self):
        settings = self.db.get_settings()
        start = selector.generate(self.db, start=self.today + timedelta(days=1), seed=4, today=self.today)
        view = selector.menu_view(self.db, start, settings)
        self.assertEqual(view["problems"], [], view)
        self.assertEqual(len(MockAI.calls), 1)
        self.assertEqual(MockAI.calls[0], ("test-key", "claude-haiku-5-5"))
        for d in view["days"]:
            if date.fromisoformat(d["date"]).weekday() < 5:
                self.assertLessEqual(d["minutes"], 45)
        for tag in TAGS:
            self.assertGreaterEqual(view["counts"][tag], settings["mix"][tag]["min"])
            self.assertLessEqual(view["counts"][tag], settings["mix"][tag]["max"])
        self.assertTrue(any(d["reason"] for d in view["days"]))
        usage = self.db.one("SELECT COUNT(*) AS n, SUM(input_tokens) AS i FROM ai_usage")
        self.assertEqual((usage["n"], usage["i"]), (1, 1234))

    NO_FISH_NO_VEG = {"fish": {"min": 0, "max": 0}, "vegetarian": {"min": 0, "max": 0}, "poultry": {"min": 1, "max": 3},
                      "meat": {"min": 1, "max": 3}, "other": {"min": 0, "max": 2}}

    def test_ai_choices_survive_a_mix_that_cannot_be_met(self):
        # no fish, no vegetarian, and no "other" dishes in the catalogue: 3 + 3 never makes 7
        self.db.save_settings({"mix": self.NO_FISH_NO_VEG})
        self.db.x("UPDATE recipes SET blocked=1 WHERE tag='other'")
        start = selector.generate(self.db, start=self.today + timedelta(days=1), seed=4, today=self.today)
        view = selector.menu_view(self.db, start)
        self.assertEqual(len(view["days"]), 7)
        self.assertEqual(view["method"], "AI + regels", view["problems"])      # the AI's picks are not thrown away
        self.assertTrue(any(d["reason"] for d in view["days"]))
        self.assertEqual((view["counts"]["fish"], view["counts"]["vegetarian"]), (0, 0))
        self.assertIn("still answer for every date", MockAI.requests[0]["messages"][0]["content"])

    def test_ai_switched_off_makes_no_calls(self):
        self.db.save_settings({"ai_selection": False})
        selector.generate(self.db, start=self.today + timedelta(days=1), seed=4, today=self.today)
        self.assertEqual(MockAI.calls, [])

    def test_ai_tags_only_unsure_recipes(self):
        self.db.x("UPDATE recipes SET tag='other', tag_source='rules-unsure', ingredients=? WHERE url IN ('u1','u2','u3')",
                  (json.dumps(["300 g mosselen", "1 chorizo"]),))
        self.assertEqual(self.ai.tag_unsure(self.db), 3)
        rows = self.db.q("SELECT tag, tag_source FROM recipes WHERE url IN ('u1','u2','u3')")
        self.assertTrue(all(r["tag"] == "fish" and r["tag_source"] == "ai" for r in rows), rows)
        self.assertEqual(len(MockAI.calls), 1)
        self.assertEqual(self.ai.tag_unsure(self.db), 0)       # nothing left: no further calls
        self.assertEqual(len(MockAI.calls), 1)

    def test_thinking_is_switched_off_so_a_small_limit_is_enough(self):
        text = self.ai.call(self.db, "selection", "plan", "2026-12-01\n1 | Stoemp", max_tokens=900)
        self.assertIn("days", text)
        self.assertEqual(MockAI.requests[-1]["thinking"], {"type": "disabled"})
        self.assertEqual(MockAI.requests[-1]["max_tokens"], 900)

    def test_model_that_cannot_stop_thinking_gets_room_instead(self):
        MockAI.refuse_disabled = True
        text = self.ai.call(self.db, "selection", "plan", "2026-12-01\n1 | Stoemp", max_tokens=900)
        self.assertIn("days", text)
        self.assertEqual(len(MockAI.requests), 2)
        self.assertNotIn("thinking", MockAI.requests[-1])
        self.assertEqual(MockAI.requests[-1]["max_tokens"], 900 + self.ai.THINK_ROOM)
        self.ai.call(self.db, "selection", "plan", "2026-12-01\n1 | Stoemp", max_tokens=900)
        self.assertEqual(len(MockAI.requests), 3)              # remembered: no second refused attempt
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM ai_usage")["n"], 2)

    def test_cut_off_answer_is_reported_as_such(self):
        self.ai._keeps_thinking.add(self.ai.model())
        room, self.ai.THINK_ROOM = self.ai.THINK_ROOM, 0       # thinking on, no room: the answer never comes
        try:
            with self.assertRaisesRegex(RuntimeError, "afgekapt"):
                self.ai.call(self.db, "selection", "plan", "2026-12-01\n1 | Stoemp", max_tokens=900)
        finally:
            self.ai.THINK_ROOM = room
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM ai_usage")["n"], 1)   # still counted as usage

    def test_ai_failure_falls_back_to_rules(self):
        self.ai.API_URL = "http://127.0.0.1:9/v1/messages"     # nothing listens here
        start = selector.generate(self.db, start=self.today + timedelta(days=1), seed=4, today=self.today)
        view = selector.menu_view(self.db, start)
        self.assertEqual(view["problems"], [])
        self.assertEqual(view["method"], "regels")


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.db = DB(os.path.join(tempfile.mkdtemp(), "f.db"))
        rows = []
        specials = {
            0: ("Glazed chicken op de barbecue", ["4 kippenbouten"], [], "poultry"),
            1: ("Gazpacho met garnalen", ["1 kg tomaten", "200 g garnalen"], [], "fish"),
            2: ("Kip van de grill", ["1 kip"], ["Zomer", "BBQ"], "poultry"),
            3: ("Stoofpotje van rog", ["800 g rogvleugel", "2 dl witte wijn"], [], "fish"),
            4: ("Hertenragout met veenbessen", ["800 g hertenragout"], [], "meat"),
            5: ("Pasta met truffel", ["400 g tagliatelle", "20 g zwarte truffel"], [], "vegetarian"),
            6: ("Risotto met oesterzwammen", ["300 g rijst", "250 g oesterzwammen", "2 el oestersaus"], [], "vegetarian"),
            7: ("Roggebrood met zalm", ["4 sneden roggebrood", "200 g zalm"], [], "fish"),
            8: ("Winterse stoofpot met worst", ["4 worsten", "1 savooikool"], [], "meat"),
            9: ("Kalfszwezerik met erwtjes", ["400 g kalfszwezerik"], [], "meat"),
            10: ("Varkenshaasje met mosterd", ["2 varkenshaasjes"], [], "meat"),
            11: ("Oesters met sjalot", ["12 oesters"], [], "fish"),
        }
        for i in range(120):
            name, ings, kw, tag = specials.get(i, (f"Gewoon gerecht {i}", ["1 ui", "500 g aardappelen"], [],
                                                 ["fish", "vegetarian", "poultry", "meat"][i % 4]))
            rows.append((f"u{i}", f"s{i}", name, "Hoofdgerecht", 30, json.dumps(ings), json.dumps(kw), tag, "rules", 1, "ok", 1))
        self.db.many("""INSERT INTO recipes(url, slug, name, category, minutes, ingredients, keywords, tag, tag_source,
                        veg_strict, status, is_main) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", rows)

    def names(self, when, **changes):
        if changes:
            self.db.save_settings(changes)
        stats = {}
        pool = selector.load_pool(self.db, self.db.get_settings(), when, when=when, stats=stats)
        return {r["name"] for r in pool}, stats

    def test_word_matching(self):
        rx = selector.word_regex(["rog", "oester", "kreeft*", "*truffel*", "hert", "herten*", "haas"])
        hits = ["800 g rog", "2 roggen", "12 oesters", "kreeftensoep", "zwarte truffel", "truffelolie", "chocoladetruffels",
                "1 hert", "hertenragout", "1 haas"]
        misses = ["roggebrood", "oesterzwammen", "oestersaus", "rivierkreeft", "varkenshaasjes", "hertog jan", "grog"]
        for text in hits:
            self.assertTrue(rx.search(text), text)
        for text in misses:
            self.assertFalse(rx.search(text), text)
        self.assertIsNone(selector.word_regex([]))
        self.assertIsNone(selector.word_regex(["*", " "]))

    def test_season_filter(self):
        winter, stats = self.names(date(2026, 12, 1))
        for gone in ("Glazed chicken op de barbecue", "Gazpacho met garnalen", "Kip van de grill"):
            self.assertNotIn(gone, winter)
        self.assertIn("Winterse stoofpot met worst", winter)
        self.assertEqual(stats["season"], 3)
        summer, _ = self.names(date(2027, 7, 1))
        self.assertIn("Glazed chicken op de barbecue", summer)
        self.assertNotIn("Winterse stoofpot met worst", summer)
        april, stats = self.names(date(2027, 4, 15))
        self.assertIn("Glazed chicken op de barbecue", april)
        self.assertIn("Winterse stoofpot met worst", april)
        self.assertEqual(stats["season"], 0)
        off, _ = self.names(date(2026, 12, 1), season_filter=False)
        self.assertIn("Glazed chicken op de barbecue", off)

    def test_everyday_filter(self):
        pool, stats = self.names(date(2027, 4, 15))
        for gone in ("Stoofpotje van rog", "Hertenragout met veenbessen", "Pasta met truffel", "Kalfszwezerik met erwtjes",
                     "Oesters met sjalot"):
            self.assertNotIn(gone, pool)
        for kept in ("Risotto met oesterzwammen", "Roggebrood met zalm", "Varkenshaasje met mosterd"):
            self.assertIn(kept, pool)
        self.assertEqual(stats["rare"], 5)
        self.assertEqual(stats["pool"], 120 - 5)
        off, _ = self.names(date(2027, 4, 15), everyday_only=False)
        self.assertIn("Stoofpotje van rog", off)

    def test_word_lists_are_editable(self):
        pool, _ = self.names(date(2027, 4, 15), rare_words="varkenshaas*\nzalm", winter_words=["gewoon"])
        self.assertNotIn("Varkenshaasje met mosterd", pool)
        self.assertNotIn("Roggebrood met zalm", pool)
        self.assertIn("Stoofpotje van rog", pool)          # the default list was replaced
        saved = self.db.get_settings()
        self.assertEqual(saved["rare_words"], ["varkenshaas*", "zalm"])
        self.assertEqual(saved["winter_words"], ["gewoon"])

    def test_generated_winter_menu_has_no_filtered_dishes(self):
        today = date(2026, 11, 30)
        for seed in range(10):
            start = selector.generate(self.db, start=today + timedelta(days=1), seed=seed, today=today)
            names = {d["name"] for d in selector.menu_view(self.db, start)["days"]}
            for bad in ("barbecue", "Gazpacho", "grill", "rog", "Herten", "truffel", "zwezerik", "Oesters"):
                self.assertFalse(any(bad in n and "Roggebrood" not in n for n in names), (bad, names))


class ShoppingTests(unittest.TestCase):
    RECIPES = {
        "a": ("Rigatoni met gehaktballen", "4 personen", ["800 g gemengd gehakt", "3 rode ajuinen", "2 teentjes look", "Olijfolie",
                                                         "4 dl tomaten passata", "400 g rigatoni", "enkele takjes peterselie", "Zout", "1 ei"]),
        "b": ("Stoofpotje met ui", "2 personen", ["Ajuin 1", "Look: 1 teentje", "Room 1 dl", "Wortels 3", "boter", "200 g gemengd gehakt",
                                                  "Peterselie enkele takjes", "2 eieren"]),
        "c": ("Uiensoep", "4", ["1 kg uien", "1 l runderbouillon", "2 el bloem", "100 g gruyère", "4 sneetjes brood", "1 ui"]),
    }

    def setUp(self):
        import shopping
        self.shopping = shopping
        self.db = DB(os.path.join(tempfile.mkdtemp(), "s.db"))
        self.start = date(2026, 12, 1)
        self.db.x("INSERT INTO menus(start, created_at, status, method, notes) VALUES(?,?,?,?,?)",
                  (self.start.isoformat(), "x", "proposed", "regels", "[]"))
        for i, (key, (name, serves, ings)) in enumerate(self.RECIPES.items()):
            self.db.x("""INSERT INTO recipes(url, slug, name, category, minutes, yield, ingredients, tag, status, is_main)
                         VALUES(?,?,?,?,?,?,?,?,?,1)""", (key, key, name, "Hoofdgerecht", 30, serves, json.dumps(ings), "meat", "ok"))
            self.db.x("INSERT INTO menu_items(start, day, url, reason, active, created_at) VALUES(?,?,?,?,1,?)",
                      (self.start.isoformat(), (self.start + timedelta(days=i)).isoformat(), key, "", "x"))

    def items(self, **changes):
        if changes:
            self.db.save_settings(changes)
        data = self.shopping.build(self.db, self.start)
        flat = {i["name"].lower(): i for c in data["categories"] for i in c["items"]}
        return data, flat

    def test_parse_both_orders(self):
        P = self.shopping.parse_line
        for a, b in (("800 g gemengd gehakt", "Gemengd gehakt 800 g"), ("2 teentjes look", "Look: 2 teentjes"),
                     ("1 aubergine", "Aubergine 1"), ("0,5 bosje bieslook", "Bieslook 0,5 bosje"),
                     ("enkele takjes peterselie", "Peterselie enkele takjes"), ("2 dl room", "Room: 2 dl")):
            x, y = P(a), P(b)
            self.assertEqual((x["base"], x["unit"], x["name"].lower()), (y["base"], y["unit"], y["name"].lower()), (a, b))
        self.assertEqual(P("1 l melk")["base"], 1000)
        self.assertEqual((P("1 limoen")["base"], P("1 limoen")["unit"], P("1 limoen")["name"]), (1, "", "limoen"))
        self.assertEqual(P("1 ½ dl room")["base"], 150)
        self.assertEqual(P("2-3 wortels")["base"], 3)
        self.assertEqual(P("een halve citroen")["base"], 0.5)
        self.assertEqual((P("1 ui, fijngesnipperd")["name"], P("1 ui, fijngesnipperd")["note"]), ("ui", "fijngesnipperd"))
        self.assertIsNone(P("Olijfolie")["base"])
        self.assertEqual(P("1 blik kikkererwten (400 g)")["unit"], "blik")

    def test_merge_scale_and_sections(self):
        data, flat = self.items()
        self.assertEqual(data["persons"], 4)
        # gehakt: 800 g (for 4) + 200 g for 2 scaled to 4 = 1,2 kg
        self.assertEqual(flat["gemengd gehakt"]["amount"], "1,2 kg")
        self.assertEqual(sorted(flat["gemengd gehakt"]["recipes"]), ["Rigatoni met gehaktballen", "Stoofpotje met ui"])
        # ajuin/ui/uien merge: 1 (x2) + 1 kg + 1; rode ajuinen stay apart
        onion = next(i for k, i in flat.items() if k in ("ui", "ajuin", "uien"))
        self.assertEqual(onion["amount"], "1 kg + 3")
        self.assertEqual(flat["rode ajuinen"]["amount"], "3")
        self.assertEqual(flat["look"]["amount"], "4 teentjes")          # 2 + 1x2
        self.assertEqual(flat["room"]["amount"], "2 dl")                # 1 dl x2
        self.assertEqual(next(i for k, i in flat.items() if k in ("ei", "eieren"))["amount"], "5")     # 1 + 2x2
        self.assertEqual(flat["peterselie"]["amount"], "")              # only "enkele takjes": no number to add up
        cats = {i["name"].lower(): c["name"] for c in data["categories"] for i in c["items"]}
        self.assertEqual(cats["gemengd gehakt"], "Vlees & gevogelte")
        self.assertEqual(cats["rigatoni"], "Pasta, rijst & droge voeding")
        self.assertEqual(cats["room"], "Zuivel & eieren")
        self.assertEqual(cats["runderbouillon"], "Conserven, sauzen & olie")
        self.assertEqual(cats["wortels"], "Groenten & fruit")
        # staples are kept, but apart
        pantry = {i["name"].lower() for i in data["pantry"]}
        self.assertTrue({"zout", "olijfolie", "boter", "bloem"} <= pantry, pantry)
        self.assertNotIn("zout", flat)
        self.assertEqual(data["lines"], sum(len(r[2]) for r in self.RECIPES.values()))

    def test_persons_staples_and_extras_are_settings(self):
        data, flat = self.items(persons=2, staples="room\nzout", weekly_extras="Melk\nkoffie")
        self.assertEqual(flat["gemengd gehakt"]["amount"], "600 g")     # half of 1,2 kg
        self.assertEqual(flat["room"]["amount"] if "room" in flat else None, None)
        self.assertIn("room", {i["name"].lower() for i in data["pantry"]})
        self.assertIn("olijfolie", flat)                                 # no longer a staple
        extras = [c for c in data["categories"] if c["name"] == "Vaste producten"][0]["items"]
        self.assertEqual([i["name"] for i in extras], ["Koffie", "Melk"])

    def test_ingredients_per_dish_are_scaled_for_display(self):
        R = self.shopping.recipe_lines
        self.assertEqual(R(["800 g gemengd gehakt", "Chilipeper 0,5", "Look: 2 teentjes", "Olijfolie", "Peterselie enkele takjes",
                            "3 dl Noilly Prat", "1 ei"], "4 personen", 4),
                         ["800 g gemengd gehakt", "0,5 chilipeper", "2 teentjes look", "olijfolie", "peterselie (takjes)",
                          "3 dl Noilly Prat", "1 ei"])
        self.assertEqual(R(["800 g gemengd gehakt", "Chilipeper 0,5", "1 teentje look", "1 ei"], "4 personen", 2),
                         ["400 g gemengd gehakt", "0,25 chilipeper", "0,5 teentje look", "0,5 ei"])
        self.assertEqual(R(["Ajuin 1", "Room 1 dl"], "2 personen", 4), ["2 ajuin", "2 dl room"])
        view = selector.menu_view(self.db, self.start)
        self.assertEqual(view["days"][0]["ingredients"], list(self.RECIPES["a"][2]))
        from main import App
        menus = App(self.db).menus(self.db.get_settings(), date(2026, 12, 1))
        self.assertEqual(menus[0]["days"][1]["ingredients"][:3], ["2 ajuin", "2 teentjes look", "2 dl room"])
        self.assertEqual(menus[0]["persons"], 4)
        json.dumps(menus)

    def test_checks_persist_and_reset_with_new_menu(self):
        data, flat = self.items()
        key = flat["room"]["key"]
        self.shopping.set_checked(self.db, self.start, key, True)
        data, flat = self.items()
        self.assertTrue(flat["room"]["checked"])
        self.assertEqual(data["open"], data["count"] - 1)
        self.shopping.set_checked(self.db, self.start, key, False)
        self.assertFalse(self.items()[1]["room"]["checked"])
        self.shopping.set_checked(self.db, self.start, key, True)
        fill_catalog(self.db, 60)
        selector.generate(self.db, start=self.start, seed=1, today=date(2026, 11, 30))
        self.assertEqual(self.db.q("SELECT * FROM shopping_checks"), [])

    def test_ai_tidy_groups_but_code_keeps_every_line_and_does_the_sums(self):
        import ai
        srv = ThreadingHTTPServer(("127.0.0.1", 0), MockAI)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old_url, ai.API_URL = ai.API_URL, f"http://127.0.0.1:{srv.server_address[1]}/v1/messages"
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        try:
            before = self.shopping.build(self.db, self.start)
            self.assertEqual(before["method"], "regels")
            self.assertTrue(self.shopping.tidy(self.db, self.start))
            after = self.shopping.build(self.db, self.start)
            self.assertEqual(after["method"], "AI opgeschoond")
            every = [i for c in after["categories"] for i in c["items"]] + after["pantry"]
            self.assertEqual(sum(len(i["lines"]) for i in every), before["lines"])       # nothing lost, nothing doubled
            self.assertTrue(MockAI.dropped)                                               # the mock really left a group out
            onion = next(i for i in every if i["name"].lower() == "ui")
            self.assertEqual(onion["amount"], "1 kg + 6")                                # mock merges rode ajuinen too: 3+2+1
            self.assertTrue(all(c["name"] in self.shopping.CATEGORIES for c in after["categories"]))
            # a changed menu invalidates the stored AI grouping
            self.db.save_settings({"persons": 6})
            self.assertEqual(self.shopping.build(self.db, self.start)["method"], "regels")
        finally:
            ai.API_URL = old_url
            os.environ.pop("ANTHROPIC_API_KEY", None)
            srv.shutdown()


class MockCollectAndGo(BaseHTTPRequestHandler):
    """Stands in for the Collect&Go gateway: checks the headers a real call needs and keeps a cart."""
    cart = []
    seen = []
    mode = "ok"          # ok | throttle_cart | throttle_all
    put_delete = "ok"            # ok | refuse: whether PUT delete_order_item works (else only quantity 0 removes a line)
    refuse = set()               # product ids the shop refuses to add (HTTP 400 with its own error text)
    store_search = "ok"          # ok | empty | error: how a search in the store's own catalogue behaves
    answer_with_id = True        # the real shop answers a cart POST with the new orderItemId
    block_after = None           # after this many searches the bot protection answers 405 to every search
    line_shape = "real"          # real: line carries its own article number, not the product's uniqueID
    TOKEN = "1234567%2CsecretTOKENvalue"

    def log_message(self, *a):
        pass

    def _reply(self, code, obj=None):
        body = json.dumps(obj if obj is not None else {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self, method):   # noqa: C901
        from urllib.parse import parse_qs, unquote, urlparse
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        MockCollectAndGo.seen.append((method, u.path, q))
        cookie = self.headers.get("Cookie", "")
        if self.headers.get("x-cg-apikey") != "502b657c-624c-11eb-8024-f4d06b721e80":
            return self._reply(403)
        if self.headers.get("wcauthtoken") != self.TOKEN or "WC_AUTHENTICATION_1234567=" + self.TOKEN not in cookie:
            return self._reply(401)
        if "_ga=" in cookie or "reese84" in cookie:
            return self._reply(400)                      # tracking / bot cookies must not be replayed
        if self.mode == "throttle_all" or (self.mode == "throttle_cart" and "/cart" in u.path):
            return self._reply(456)
        if "/productview/bySearchTerm/" in u.path:
            term = unquote(u.path.rsplit("/", 1)[-1])
            done = len([x for x in MockCollectAndGo.seen if "bySearchTerm" in x[1]]) - 1
            if self.block_after is not None and done >= self.block_after:
                return self._reply(405)
            if q.get("catalogId") == "10646" and self.store_search != "ok":
                return self._reply(200, {"catalogEntryView": []}) if self.store_search == "empty" else self._reply(400, {"errors": [{"errorKey": "_ERR_CATALOG"}]})
            if "peterselie" in term.lower():
                return self._reply(200, {"catalogEntryView": []})
            base = 9000 + (sum(map(ord, term.lower())) % 50) * 20           # different products per search term
            return self._reply(200, {"catalogEntryView": [
                {"uniqueID": f"{base + i}", "partNumber": f"{500 + i}-P", "name": f"{term.capitalize()} {i} {250 * (i + 1)}g", "manufacturer": "Boni",
                 "buyable": "true", "isProductAvailable": "Y", "isProductRanged": "Y",
                 "xprice": [{"basePrice": f"{1 + i}.29", "currency": "EUR"}]}
                for i in range(int(q.get("pageSize", 3)))]})
        if u.path.endswith("/cart/@self") and method == "GET":
            if q.get("catalogId") != "10646":
                return self._reply(400)
            if not self.cart:                             # the real shop: no cart exists when it is empty
                return self._reply(500, {"errors": [{"errorKey": "ERR_INTERNAL_SERVER_ERROR",
                                                     "errorMessage": "CWXFR0230E: Internal server error. Details will be stored within the server logs."}]})
            return self._reply(200, {"orderItem": list(self.cart), "grandTotal": "12,50"})
        if u.path.endswith("/cart") and method == "POST":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            item = body["orderItem"][0]
            if item["xitem_field2"] != f"P|{item['quantity']}|st":
                return self._reply(400)
            if item["productId"] in self.refuse:
                return self._reply(400, {"errors": [{"errorKey": "_ERR_PROD_NOT_ORDERABLE", "errorMessage": "Dit product kan niet besteld worden."}]})
            existing = next((i for i in self.cart if i.get("_product") == item["productId"]), None)
            if existing:                                  # same product again: the shop raises the quantity of that line
                existing["quantity"] = str(int(existing["quantity"]) + int(item["quantity"]))
                line_id = existing["orderItemId"]
            else:
                line_id = f"L{len(self.cart) + 1}"
                part = f"ART{item['productId']}" if self.line_shape == "real" else item["productId"]
                MockCollectAndGo.cart.append({"orderItemId": line_id, "partNumber": part, "quantity": item["quantity"],
                                              "xitem_productName": "BONI Citroenen 1kg", "xitem_BrandName": "BONI", "xitem_field2": item["xitem_field2"],
                                              "unitQuantity": "1.0", "_product": item["productId"]})
            return self._reply(201, {"orderId": "1", "orderItem": [{"orderItemId": line_id}]} if self.answer_with_id else {"orderId": "1"})
        if u.path.endswith("/update_order_item") and method == "PUT":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            want = body["orderItem"][0]
            if want["quantity"] == "0":
                MockCollectAndGo.cart[:] = [i for i in self.cart if i["orderItemId"] != want["orderItemId"]]
            for line in self.cart:
                if line["orderItemId"] == want["orderItemId"]:
                    line["quantity"] = want["quantity"]
            return self._reply(200)
        if u.path.endswith("/delete_order_item") and method == "PUT":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.put_delete != "ok":
                return self._reply(400, {"errors": [{"errorKey": "_ERR_CMD_INVALID_PARAM"}]})
            MockCollectAndGo.cart[:] = [i for i in self.cart if i["orderItemId"] != body.get("orderItemId")]
            return self._reply(200)
        if method == "DELETE":
            return self._reply(405)                       # the real shop: method not allowed
        if u.path.endswith("/order/@history"):
            return self._reply(200, {"Order": []})
        self._reply(404)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")

    def do_PUT(self):
        self._handle("PUT")


class ColruytTests(unittest.TestCase):
    GOOD = ("WC_SESSION_ESTABLISHED=true; WC_ACTIVEPOINTER=-1001%2C90004; COL_SHOP=CLPBE_10646; _ga=GA1.2.3; reese84=abc; "
            "WC_AUTHENTICATION_1234567=1234567%2CsecretTOKENvalue; WC_USERACTIVITY_1234567=1234567%2C90004%2Cnull")

    def setUp(self):
        import colruyt
        self.c = colruyt
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), MockCollectAndGo)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self._old = (colruyt.CART, colruyt.SEARCH, colruyt.ORDERS)
        colruyt.CART, colruyt.SEARCH, colruyt.ORDERS = base + "/cartsvc/store/90004", base + "/searchsvc/store/90004", base + "/ordersvc/store/90004"
        MockCollectAndGo.cart, MockCollectAndGo.seen, MockCollectAndGo.mode = [], [], "ok"
        MockCollectAndGo.block_after = None
        colruyt.clear_block()
        MockCollectAndGo.answer_with_id, MockCollectAndGo.line_shape = True, "real"
        MockCollectAndGo.refuse, MockCollectAndGo.store_search, MockCollectAndGo.put_delete = set(), "ok", "ok"
        self.db = DB(os.path.join(tempfile.mkdtemp(), "c.db"))

    def tearDown(self):
        self.c.CART, self.c.SEARCH, self.c.ORDERS = self._old
        self.srv.shutdown()

    def test_parse_what_people_paste(self):
        P = self.c.parse_session
        want = {"WC_SESSION_ESTABLISHED", "WC_ACTIVEPOINTER", "COL_SHOP", "WC_AUTHENTICATION_1234567", "WC_USERACTIVITY_1234567"}
        curl_b = f"curl 'https://www.collectandgo.be/x' -H 'accept: */*' -b '{self.GOOD}' -H 'user-agent: X'"
        curl_h = f'curl "https://www.collectandgo.be/x" -H "accept: */*" -H "Cookie: {self.GOOD}" --compressed'
        table = "WC_AUTHENTICATION_1234567\t1234567%2CsecretTOKENvalue\t.collectandgo.be\t/\nCOL_SHOP\tCLPBE_10646\t.collectandgo.be"
        for text in (self.GOOD, "Cookie: " + self.GOOD, curl_b, curl_h):
            self.assertEqual(set(P(text)), want, text[:40])
        self.assertEqual(P(table), {"WC_AUTHENTICATION_1234567": "1234567%2CsecretTOKENvalue", "COL_SHOP": "CLPBE_10646"})
        self.assertEqual(P("WC_AUTHENTICATION_1234567=1234567%2CsecretTOKENvalue"), {"WC_AUTHENTICATION_1234567": "1234567%2CsecretTOKENvalue"})
        self.assertEqual(P("1234567,secretTOKENvalue"), {"WC_AUTHENTICATION_1234567": "1234567%2CsecretTOKENvalue"})
        for junk in ("", "hallo", "curl https://www.collectandgo.be -H 'accept: */*'", "COL_SHOP=CLPBE_10646; _ga=1"):
            self.assertEqual(P(junk), {}, junk)

    def test_connect_check_and_no_secret_in_state(self):
        with self.assertRaises(self.c.ColruytError):
            self.c.connect(self.db, "dit is geen sessie")
        self.assertFalse(self.c.status(self.db)["connected"])
        st = self.c.connect(self.db, self.GOOD)
        self.assertEqual((st["connected"], st["ok"], st["account"]), (True, True, "…4567"))
        from main import App
        blob = json.dumps(App(self.db).state())
        self.assertNotIn("secretTOKENvalue", blob)
        self.assertNotIn("WC_USERACTIVITY", blob)
        self.c.disconnect(self.db)
        self.assertFalse(self.c.status(self.db)["connected"])

    def test_read_search_and_write_tests(self):
        self.c.connect(self.db, self.GOOD)
        self.assertTrue(all(s["ok"] for s in self.c.test(self.db, "read")["steps"]))
        found = self.c.test(self.db, "search", "melk")
        self.assertTrue(found["steps"][0]["ok"])
        self.assertEqual((found["products"][0]["name"], found["products"][0]["brand"], found["products"][0]["price"]), ("Melk 0 250g", "Boni", 1.29))
        MockCollectAndGo.cart.append({"orderItemId": "L0", "partNumber": "9120", "quantity": "2", "productName": "Al in de mand", "_product": "9120"})
        result = self.c.test(self.db, "write")
        self.assertEqual([s["ok"] for s in result["steps"]], [True, True, True, True], result)
        self.assertEqual([i["orderItemId"] for i in MockCollectAndGo.cart], ["L0"])          # own line untouched, test line gone
        posts = [x for x in MockCollectAndGo.seen if x[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][2]["catalogId"], "10646")                                   # store catalogue from COL_SHOP

    def test_write_test_cleans_up_whatever_shape_the_cart_has(self):
        self.c.connect(self.db, self.GOOD)
        for with_id, shape in ((True, "real"), (False, "real"), (False, "simple"), (True, "simple")):
            MockCollectAndGo.cart[:] = [{"orderItemId": "OWN", "partNumber": "ART1", "quantity": "2", "productName": "Eigen product", "_product": "1"}]
            MockCollectAndGo.answer_with_id, MockCollectAndGo.line_shape = with_id, shape
            result = self.c.test(self.db, "write")
            self.assertEqual([s["ok"] for s in result["steps"]], [True, True, True, True], (with_id, shape, result))
            self.assertEqual([(i["orderItemId"], i["quantity"]) for i in MockCollectAndGo.cart], [("OWN", "2")], (with_id, shape))
            self.assertIn("lines_after", result["debug"])
            self.assertNotIn("secretTOKENvalue", json.dumps(result))

    def test_write_test_restores_quantity_when_the_product_was_already_in_the_cart(self):
        # a lemon left behind by an earlier, failed test: the line does not carry the product's id, so it is not recognised up front
        self.c.connect(self.db, self.GOOD)
        MockCollectAndGo.cart[:] = [{"orderItemId": "OLD", "partNumber": "ART9120", "quantity": "1", "productName": "Citroen", "_product": "9120"}]
        for with_id in (True, False):
            MockCollectAndGo.answer_with_id = with_id
            result = self.c.test(self.db, "write")
            self.assertEqual([s["ok"] for s in result["steps"]], [True, True, True, True], result)
            self.assertEqual(result["steps"][-1]["detail"], "aantal weer teruggezet")
            self.assertEqual([(i["orderItemId"], i["quantity"]) for i in MockCollectAndGo.cart], [("OLD", "1")])

    def test_empty_cart_is_not_an_error(self):
        st = self.c.connect(self.db, self.GOOD)                                  # cart empty: the shop answers HTTP 500
        self.assertEqual((st["ok"], st["message"]), (True, "Verbonden. Winkelmand is leeg."))
        read = self.c.test(self.db, "read")
        self.assertTrue(read["steps"][0]["ok"])
        self.assertIn("leeg", read["steps"][0]["detail"])
        result = self.c.test(self.db, "write")                                   # add to an empty cart, then remove the only line again
        self.assertEqual([s["ok"] for s in result["steps"]], [True, True, True, True], result)
        self.assertTrue(result["debug"]["cart_was_empty"])
        self.assertEqual(MockCollectAndGo.cart, [])
        # an expired session must still be reported as expired, not as an empty cart
        st = self.c.connect(self.db, self.GOOD.replace("secretTOKENvalue", "oldTOKEN"))
        self.assertIs(st["ok"], False)

    def test_removal_falls_back_to_quantity_zero(self):
        self.c.connect(self.db, self.GOOD)
        result = self.c.test(self.db, "write")
        self.assertEqual(result["debug"]["removed_by"], "delete_order_item")
        self.assertFalse(any(x[0] == "DELETE" for x in MockCollectAndGo.seen))             # the call the shop answers with 405 is gone
        MockCollectAndGo.put_delete = "refuse"
        result = self.c.test(self.db, "write")
        self.assertEqual([s["ok"] for s in result["steps"]], [True, True, True, True], result)
        self.assertEqual(result["debug"]["removed_by"], "aantal 0")
        self.assertEqual(MockCollectAndGo.cart, [])
        self.assertEqual(result["debug"]["test_line"]["marker"], "P|1|st")
        self.assertEqual(result["steps"][2]["detail"], "staat in de winkelmand als “BONI Citroenen 1kg”")

    def test_real_product_and_price_shapes(self):
        P = self.c._product
        real = P({"uniqueID": "3074457345616845912", "partNumber": "38925-P", "name": "BONI Citroenen 1kg", "buyable": "true",
                  "isProductAvailable": "true", "isProductRanged": "true", "x_soldPerPack": "N", "x_soldPerPiece": "Y",
                  "singleSKUCatalogEntryID": "3074457345616845913", "x_techArticleId": "38925",
                  "xprice": {"basicPrice": "2,49", "measurementUnitPrice": "2,49", "measurementUnit": "K"}})
        self.assertEqual((real["name"], real["price"], real["available"], real["sku_id"], real["tech_id"]),
                         ("BONI Citroenen 1kg", 2.49, True, "3074457345616845913", "38925"))
        self.assertEqual(real["hints"]["x_soldPerPiece"], "Y")
        self.assertEqual(real["price_shape"], {"basicPrice": "str", "measurementUnitPrice": "str", "measurementUnit": "str"})
        self.assertFalse(P({"uniqueID": "1", "buyable": "false"})["available"])              # the string "false" is not available
        self.assertFalse(P({"uniqueID": "1", "buyable": "true", "isProductRanged": "false"})["available"])
        line = {"ids": {"38925"}}
        self.assertTrue(self.c._same_product(line, real))                                    # cart line carries the technical id

    def test_write_test_moves_on_when_the_shop_refuses_a_product(self):
        self.c.connect(self.db, self.GOOD)
        MockCollectAndGo.refuse = {"9120", "9121"}
        result = self.c.test(self.db, "write")
        self.assertEqual([s["ok"] for s in result["steps"]], [True, True, True, True], result)
        attempts = result["debug"]["attempts"]
        self.assertEqual([a["entry_id"] for a in attempts], ["9120", "9121", "9122"])
        self.assertIn("_ERR_PROD_NOT_ORDERABLE Dit product kan niet besteld worden.", attempts[0]["result"])
        self.assertEqual(attempts[2]["result"], "aanvaard")
        self.assertEqual(MockCollectAndGo.cart, [])
        MockCollectAndGo.refuse = {"9120", "9121", "9122", "9123"}                       # everything refused: clear failure, nothing left behind
        result = self.c.test(self.db, "write")
        self.assertEqual([s["ok"] for s in result["steps"]], [True, False], result)
        self.assertIn("weigerde alle 4", result["steps"][1]["detail"])
        self.assertEqual(MockCollectAndGo.cart, [])

    def test_search_uses_the_store_catalogue_and_falls_back(self):
        self.c.connect(self.db, self.GOOD)
        client = self.c.client(self.db)
        for how, expected in (("ok", "10646"), ("empty", "10429"), ("error", "10429")):
            MockCollectAndGo.store_search = how
            self.assertEqual(len(client.search("melk", 3)), 3, how)
            self.assertEqual(client.search_catalog, expected, how)

    def test_expired_and_throttled_are_told_apart(self):
        self.c.connect(self.db, self.GOOD.replace("secretTOKENvalue", "oldTOKEN"))
        st = self.c.status(self.db)
        self.assertEqual((st["connected"], st["ok"]), (True, False))
        self.c.connect(self.db, self.GOOD)
        MockCollectAndGo.mode = "throttle_cart"
        self.assertTrue(self.c.check(self.db)["ok"])                                           # falls back to order history
        MockCollectAndGo.mode = "throttle_all"
        st = self.c.check(self.db)
        self.assertIsNone(st["ok"])                                                            # unknown, not "expired"
        self.assertIn("blokkeert", st["message"])
        self.assertFalse(self.c.test(self.db, "read")["steps"][0]["ok"])

    def test_after_a_block_the_app_stays_away_from_that_service(self):
        self.c.connect(self.db, self.GOOD)
        client = self.c.client(self.db)
        MockCollectAndGo.seen.clear()
        MockCollectAndGo.block_after = 2
        client.search("melk", 3)
        client.search("boter", 3)
        with self.assertRaisesRegex(self.c.RateLimited, "30 minuten"):
            client.search("kaas", 3)
        calls = len(MockCollectAndGo.seen)
        MockCollectAndGo.block_after = None                       # the shop would answer again, but the app waits
        with self.assertRaisesRegex(self.c.RateLimited, "wacht nog ongeveer 30 minuten"):
            client.search("kaas", 3)
        self.assertEqual(len(MockCollectAndGo.seen), calls)       # no call was made
        self.assertEqual(self.c.status(self.db)["blocked_minutes"], 30)
        self.assertEqual(self.c.blocked_minutes("cart"), 0)       # other services are not held back
        self.assertFalse(client.cart()["readable"])
        self.c._block["search"]["until"] = time.time() - 1        # the pause is over
        self.assertEqual(len(client.search("kaas", 3)), 3)
        self.assertEqual(self.c.status(self.db)["blocked_minutes"], 0)
        MockCollectAndGo.block_after = 0
        with self.assertRaisesRegex(self.c.RateLimited, "30 minuten"):
            client.search("kaas", 3)
        self.c._block["search"]["until"] = time.time() - 1
        with self.assertRaisesRegex(self.c.RateLimited, "60 minuten"):   # blocked again straight away: wait longer
            client.search("kaas", 3)

    def test_daily_check_runs_once_a_day(self):
        from main import App
        app = App(self.db)
        day = datetime(2026, 12, 1, 9, 0)
        self.assertFalse(app.colruyt_daily_check(day))                                         # not connected: nothing to do
        self.c.connect(self.db, self.GOOD)
        MockCollectAndGo.cart.append({"orderItemId": "L0", "partNumber": "ART1", "quantity": "1", "_product": "1"})
        before = len(MockCollectAndGo.seen)
        self.assertTrue(app.colruyt_daily_check(day))
        self.assertFalse(app.colruyt_daily_check(day.replace(hour=18)))
        self.assertEqual(len(MockCollectAndGo.seen), before + 1)
        self.assertTrue(app.colruyt_daily_check(day + timedelta(days=1)))


class DisplayTests(unittest.TestCase):
    def setUp(self):
        from main import App
        self.app = App(DB(os.path.join(tempfile.mkdtemp(), "d.db")))
        self.db = self.app.db
        self.today = selector.local_today(self.db.get_settings())
        start = self.today - timedelta(days=2)
        self.db.x("INSERT INTO menus(start, created_at, status, method, notes) VALUES(?,?,?,?,?)", (start.isoformat(), "x", "approved", "regels", "[]"))
        nxt = start + timedelta(days=7)
        self.db.x("INSERT INTO menus(start, created_at, status, method, notes) VALUES(?,?,?,?,?)", (nxt.isoformat(), "x", "proposed", "regels", "[]"))
        for i in range(14):
            url = os.environ["WEEKMENU_BASE"] + f"/gerechten/gerecht-{i * 3}"          # JSON-LD style pages of the fake site
            self.db.x("""INSERT INTO recipes(url, slug, name, category, minutes, yield, ingredients, tag, status, is_main, image, description)
                         VALUES(?,?,?,?,?,?,?,?,?,1,?,?)""",
                      (url, f"gerecht-{i * 3}", f"Gerecht {i}", "Hoofdgerecht", 30 + i, "4", "[]", "fish", "ok", "http://x/img.jpg",
                       None if i % 2 else "Een korte zin. En nog een tweede, veel langere zin die er niet meer bij hoeft."))
            m = start if i < 7 else nxt
            self.db.x("INSERT INTO menu_items(start, day, url, reason, active, created_at) VALUES(?,?,?,?,1,?)",
                      (m.isoformat(), (start + timedelta(days=i)).isoformat(), url, "past bij het seizoen" if i == 3 else "", "x"))

    def test_today_first_then_the_days_that_follow(self):
        d = self.app.display()
        self.assertEqual(d["today"], self.today.isoformat())
        self.assertEqual(d["dish"]["name"], "Gerecht 2")
        self.assertEqual(d["dish"]["brief"], "Een korte zin. En nog een tweede, veel langere zin die er niet meer bij hoeft.")
        self.assertEqual([x["name"] for x in d["upcoming"]], [f"Gerecht {i}" for i in range(3, 9)])     # runs on into next week's menu
        self.assertEqual(d["upcoming"][0]["brief"], "past bij het seizoen")                               # no description: the AI reason
        self.assertFalse(d["manage"])
        self.assertNotIn("ingredients", d["dish"])
        self.assertEqual(set(d["dish"]), {"date", "weekday", "name", "minutes", "type", "image", "url", "brief"})

    def test_brief(self):
        self.assertEqual(selector.brief(""), "")
        self.assertEqual(selector.brief("Kort."), "Kort.")
        long = "Dit is een heel lange zin zonder einde " * 8
        out = selector.brief(long)
        self.assertLessEqual(len(out), 151)
        self.assertTrue(out.endswith("…"))

    def test_missing_descriptions_are_fetched_for_menu_dishes_only(self):
        before = self.db.one("SELECT COUNT(*) AS n FROM recipes WHERE description IS NULL")["n"]
        self.assertEqual(before, 7)
        for _ in range(4):
            self.app.enrich_menus()
        rows = self.db.q("SELECT name, description FROM recipes WHERE name IN ('Gerecht 3', 'Gerecht 1')")
        by = {r["name"]: r["description"] for r in rows}
        self.assertIn("stevige klassieker", by["Gerecht 3"])          # on a running menu: fetched
        self.assertIsNone(by["Gerecht 1"])                            # already eaten: not worth a request
        self.assertEqual(self.app.enrich_menus(), 0)

    def test_display_server_is_read_only(self):
        import urllib.request
        from main import DisplayHandler, Handler
        Handler.app = self.app
        srv = ThreadingHTTPServer(("127.0.0.1", 0), DisplayHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            page = urllib.request.urlopen(base + "/").read().decode()
            self.assertIn("api/display", page)
            data = json.loads(urllib.request.urlopen(base + "/api/display").read())
            self.assertEqual(data["dish"]["name"], "Gerecht 2")
            self.assertEqual(urllib.request.urlopen(base + "/static/fonts/fraunces.woff2").status, 200)
            for path in ("/api/state", "/api/recipes", "/static/app.js", "/static/../main.py", "/index.html"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + path)
                self.assertEqual(ctx.exception.code, 404, path)
            req = urllib.request.Request(base + "/api/settings", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 405)
        finally:
            srv.shutdown()

    def test_old_database_gets_the_new_column(self):
        import sqlite3
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE recipes(url TEXT PRIMARY KEY, name TEXT, status TEXT NOT NULL DEFAULT 'new')")
        con.execute("INSERT INTO recipes(url, name, status) VALUES('u', 'Oud recept', 'ok')")
        con.commit()
        con.close()
        db = DB(path)
        self.assertEqual(db.one("SELECT name, description FROM recipes"), {"name": "Oud recept", "description": None})


class MatchingTests(unittest.TestCase):
    """Shopping list -> Colruyt products -> cart, against the stand-in shop."""

    def setUp(self):
        import colruyt
        import matching
        import shopping
        self.c, self.m, self.shopping = colruyt, matching, shopping
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), MockCollectAndGo)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self._old = (colruyt.CART, colruyt.SEARCH, colruyt.ORDERS)
        colruyt.CART, colruyt.SEARCH, colruyt.ORDERS = base + "/cartsvc/store/90004", base + "/searchsvc/store/90004", base + "/ordersvc/store/90004"
        MockCollectAndGo.cart, MockCollectAndGo.seen, MockCollectAndGo.mode = [], [], "ok"
        MockCollectAndGo.block_after = None
        colruyt.clear_block()
        MockCollectAndGo.answer_with_id, MockCollectAndGo.line_shape = True, "real"
        MockCollectAndGo.refuse, MockCollectAndGo.store_search, MockCollectAndGo.put_delete = set(), "ok", "ok"
        self.db = DB(os.path.join(tempfile.mkdtemp(), "m.db"))
        self.db.save_settings({"ai_matching": False})
        colruyt.connect(self.db, ColruytTests.GOOD)
        self.start = date(2026, 12, 1)
        self.db.x("INSERT INTO menus(start, created_at, status, method, notes) VALUES(?,?,?,?,?)", (self.start.isoformat(), "x", "approved", "regels", "[]"))
        recipes = {"a": ("Rigatoni", "4", ["800 g gemengd gehakt", "3 uien", "enkele takjes peterselie", "Zout", "4 dl room"]),
                   "b": ("Stoofpot", "4", ["400 g gemengd gehakt", "2 wortels", "1 ui"])}
        for i, (key, (name, serves, ings)) in enumerate(recipes.items()):
            self.db.x("INSERT INTO recipes(url, slug, name, category, minutes, yield, ingredients, tag, status, is_main) VALUES(?,?,?,?,?,?,?,?,?,1)",
                      (key, key, name, "Hoofdgerecht", 30, serves, json.dumps(ings), "meat", "ok"))
            self.db.x("INSERT INTO menu_items(start, day, url, reason, active, created_at) VALUES(?,?,?,?,1,?)",
                      (self.start.isoformat(), (self.start + timedelta(days=i)).isoformat(), key, "", "x"))

    def tearDown(self):
        self.c.CART, self.c.SEARCH, self.c.ORDERS = self._old
        self.srv.shutdown()

    def run_match(self, **kw):
        return self.m.match_menu(self.db, self.start, {}, threading.Event(), **kw)

    def lines(self):
        items = self.m.items_of(self.db, self.start)
        totals = self.m.view(self.db, self.start, items)
        return {i["name"].lower(): i for i in items}, totals

    def test_pack_sizes(self):
        P = self.m.pack_size
        self.assertEqual(P("BONI BIO citroenen 500g"), ("g", 500))
        self.assertEqual(P("BONI Citroenen 1kg"), ("g", 1000))
        self.assertEqual(P("Volle melk 1 L"), ("ml", 1000))
        self.assertEqual(P("Pils 6 x 33cl"), ("ml", 1980))
        self.assertEqual(P("Eieren 12 st"), ("", 12))
        self.assertEqual(P("Room 1,5 dl".replace("dl", "cl")), ("ml", 15))
        self.assertIsNone(P("Citroenen"))
        N = self.m.packs_needed
        self.assertEqual(N({"g": 1200}, "Gehakt 500g"), 3)
        self.assertEqual(N({"g": 500}, "Gehakt 500g"), 1)
        self.assertEqual(N({"": 5}, "Eieren 12 st"), 1)
        self.assertEqual(N({"": 3}, "Uien 1kg"), 1)            # pieces against a weight pack: cannot compare, one pack
        self.assertEqual(N({"g": 99999}, "Gehakt 500g"), 20)   # capped

    def test_rule_matching_quantities_and_memory(self):
        summary = self.run_match()
        self.assertEqual((summary["chosen"], summary["none"], summary["remembered"]), (4, 1, 0))
        by_name, totals = self.lines()
        gehakt = by_name["gemengd gehakt"]["match"]
        self.assertEqual((gehakt["status"], gehakt["product"]["name"], gehakt["qty"], gehakt["by"]), ("matched", "Gemengd gehakt 0 250g", 5, "regel"))  # 1,2 kg
        self.assertEqual(by_name["room"]["match"]["qty"], 1)
        self.assertEqual(by_name["peterselie"]["match"]["status"], "none")
        self.assertNotIn("zout", by_name)                                             # staples are not bought
        self.assertEqual((totals["open"], totals["matched"], totals["added"]), (5, 4, 0))
        self.assertAlmostEqual(totals["estimate"], 5 * 1.29 + 3 * 1.29, 2)
        searches = [x for x in MockCollectAndGo.seen if "bySearchTerm" in x[1]]
        self.assertEqual(len(searches), 5)                                            # one search per line, in the store's own catalogue only
        self.assertTrue(all(x[2]["catalogId"] == "10646" for x in searches), searches)
        # a rebuilt list (or next week's menu) reuses the remembered products without searching again
        self.db.x("DELETE FROM shopping_matches")
        MockCollectAndGo.seen.clear()
        summary = self.run_match()
        self.assertEqual((summary["remembered"], summary["chosen"]), (4, 0))
        self.assertEqual([x for x in MockCollectAndGo.seen if "bySearchTerm" in x[1]], [])        # the one never found is answered from the cache
        self.db.x("UPDATE search_cache SET at=at-4*86400")                                        # days later the shop is asked again
        self.run_match()
        self.assertEqual(len([x for x in MockCollectAndGo.seen if "bySearchTerm" in x[1]]), 1)

    def test_block_during_search_keeps_what_was_found(self):
        MockCollectAndGo.seen.clear()
        MockCollectAndGo.block_after = 3
        with self.assertRaisesRegex(self.c.RateLimited, "3 producten zijn gezocht, 2 nog niet"):
            self.run_match()
        by_name, totals = self.lines()
        found = len([i for i in by_name.values() if i["match"]])
        self.assertEqual((found, len(by_name) - found), (3, 2))
        calls = len(MockCollectAndGo.seen)
        with self.assertRaises(self.c.RateLimited):                                    # pressing the button again does not reach the shop
            self.run_match()
        self.assertEqual(len(MockCollectAndGo.seen), calls)
        self.assertEqual(self.lines()[1]["matched"], totals["matched"])                # and loses nothing
        MockCollectAndGo.block_after = None
        self.c.clear_block()
        self.run_match()                                                               # later: only the rest is asked from the shop
        self.assertEqual(len(MockCollectAndGo.seen), calls + 2)
        self.assertEqual(len([i for i in self.lines()[0].values() if i["match"]]), 5)

    def test_redo_all_and_upgrade_keep_only_the_users_own_choices(self):
        self.run_match()
        by_name, _ = self.lines()
        mine, auto = by_name["gemengd gehakt"], by_name["room"]
        self.m.set_choice(self.db, self.start, mine["key"], mine["match"]["candidates"][2]["entry_id"], 2)
        self.db.x("UPDATE search_cache SET data=replace(data, 'Room 0', 'Verse room 0')")      # the shop now has a better answer
        self.run_match()                                                                        # the normal button keeps every choice
        self.assertEqual(self.lines()[0]["room"]["match"]["product"]["name"], auto["match"]["product"]["name"])
        self.run_match(force=True)                                                              # "search everything again"
        by_name, _ = self.lines()
        self.assertTrue(by_name["room"]["match"]["product"]["name"].startswith("Verse room 0"))
        self.assertEqual((by_name["gemengd gehakt"]["match"]["by"], by_name["gemengd gehakt"]["match"]["qty"]), ("jij", 2))
        # an update that chooses better starts from a clean slate, except for the user's choices
        self.db.x("DELETE FROM settings WHERE key='_matcher'")
        self.assertEqual(self.m.upgrade(self.db), 4)
        by_name, totals = self.lines()
        self.assertEqual(totals["matched"], 1)
        self.assertEqual(by_name["gemengd gehakt"]["match"]["by"], "jij")
        self.assertEqual([r["chosen_by"] for r in self.db.q("SELECT chosen_by FROM product_map")], ["jij"])
        self.assertEqual(self.m.upgrade(self.db), 0)                                            # only once

    def test_a_block_is_a_pause_not_a_failed_job(self):
        from main import App
        app = App(self.db)
        MockCollectAndGo.seen.clear()
        MockCollectAndGo.block_after = 1
        self.assertTrue(app.start_job("match", start=self.start))
        for _ in range(100):
            if not app.job["running"]:
                break
            time.sleep(0.05)
        self.assertIsNone(app.job["error"])
        self.assertIn("blokkeert", app.job["notice"])
        self.assertGreater(app.state()["colruyt"]["blocked_minutes"], 0)

    def test_user_choice_is_kept_and_remembered(self):
        self.run_match()
        by_name, _ = self.lines()
        key = by_name["gemengd gehakt"]["key"]
        other = by_name["gemengd gehakt"]["match"]["candidates"][2]
        self.db.save_settings({"persons": 8})                                          # the need doubles: packs are recounted
        self.assertEqual(self.lines()[0]["gemengd gehakt"]["match"]["qty"], 10)
        self.m.set_choice(self.db, self.start, key, other["entry_id"], 2)
        chosen = self.lines()[0]["gemengd gehakt"]["match"]
        self.assertEqual((chosen["product"]["name"], chosen["qty"], chosen["by"]), ("Gemengd gehakt 2 750g", 2, "jij"))
        self.db.save_settings({"persons": 4})                                          # your own choice is left alone
        self.assertEqual(self.lines()[0]["gemengd gehakt"]["match"]["qty"], 2)
        with self.assertRaises(ValueError):
            self.m.set_choice(self.db, self.start, key, "does-not-exist", 1)
        self.m.set_choice(self.db, self.start, key, skip=True)
        self.assertEqual(self.lines()[0]["gemengd gehakt"]["match"]["status"], "skipped")
        self.db.x("DELETE FROM shopping_matches")
        self.run_match()
        self.assertEqual(self.lines()[0]["gemengd gehakt"]["match"]["product"]["name"], "Gemengd gehakt 2 750g")   # remembered for next time

    def test_fill_cart_once_skips_ticked_and_survives_a_refusal(self):
        self.run_match()
        by_name, _ = self.lines()
        self.shopping.set_checked(self.db, self.start, by_name["wortels"]["key"], True)   # already at home
        refused = by_name["room"]["match"]["product"]["entry_id"]
        MockCollectAndGo.refuse = {refused}
        progress = {}
        self.m.fill_cart(self.db, self.start, progress, threading.Event())
        self.assertEqual((progress["ok"], progress["failed"]), (2, 1))
        in_cart = {i["_product"]: i["quantity"] for i in MockCollectAndGo.cart}
        self.assertEqual(in_cart[by_name["gemengd gehakt"]["match"]["product"]["entry_id"]], "5")
        self.assertNotIn(by_name["wortels"]["match"]["product"]["entry_id"], in_cart)
        by_name, totals = self.lines()
        self.assertIn("_ERR_PROD_NOT_ORDERABLE", by_name["room"]["match"]["error"])
        self.assertEqual(totals["added"], 2)
        self.assertIsNone(self.db.one("SELECT key FROM product_map WHERE key=?", (by_name["room"]["key"],)))   # not proposed again
        posts = len([x for x in MockCollectAndGo.seen if x[0] == "POST"])
        self.m.fill_cart(self.db, self.start, progress, threading.Event())            # second click: only the failed line is retried
        self.assertEqual(len([x for x in MockCollectAndGo.seen if x[0] == "POST"]), posts + 1)
        self.assertEqual({i["_product"]: i["quantity"] for i in MockCollectAndGo.cart}, in_cart)

    def test_lines_with_the_same_product_are_counted_together(self):
        line = lambda name, parts, product, qty=1, by="AI": ({"name": name, "parts": parts}, {"product": {"entry_id": "p", "name": product}, "qty": qty, "by": by})  # noqa: E731
        eggs = "BONI scharrelei Belgisch M 12st"
        self.assertEqual(self.m.combined_qty([line("Dooier", {"": 2}, eggs), line("Eierdooier", {"": 1}, eggs), line("Eieren", {"": 3}, eggs)]), 1)
        self.assertEqual(self.m.combined_qty([line("Eieren", {"": 9}, eggs), line("Dooier", {"": 4}, eggs)]), 2)
        mozzarella = "EVERYDAY mozzarella 125g"
        self.assertEqual(self.m.combined_qty([line("Gemalen mozzarella", {"g": 200}, mozzarella, 2), line("Mozzarella", {"bol": 2}, mozzarella, 2)]), 4)
        bacon = "BONI gezouten spek sneden GV 250g"
        self.assertEqual(self.m.combined_qty([line("Gezouten spek", {"g": 200, "snede": 3}, bacon), line("Spek", {"g": 200}, bacon)]), 2)
        self.assertEqual(self.m.combined_qty([line("Courgette", {"": 2}, "courgetten"), line("Ronde courgettes", {"": 4}, "courgetten")]), 2)
        self.assertEqual(self.m.combined_qty([line("Eieren", {"": 3}, eggs), line("Dooier", {"": 2}, eggs, 3, "jij")]), 4)   # the user's own number stands

    def test_shared_product_goes_into_the_cart_once(self):
        self.run_match()
        by_name, before = self.lines()
        room, wortels = by_name["room"], by_name["wortels"]
        shared = dict(room["match"]["product"])
        data = self.m._matches(self.db, self.start)[wortels["key"]]
        data.update(product=shared, qty=2)
        self.m._store(self.db, self.start, wortels["key"], data)
        by_name, totals = self.lines()
        both = [by_name["room"]["match"], by_name["wortels"]["match"]]
        self.assertEqual([m["shared"]["with"] for m in both], [[by_name["wortels"]["name"]], [by_name["room"]["name"]]])
        qty = both[0]["shared"]["qty"]
        self.assertEqual(both[1]["shared"]["qty"], qty)
        self.assertNotIn("shared", by_name["gemengd gehakt"]["match"])
        progress = {}
        self.m.fill_cart(self.db, self.start, progress, threading.Event())
        self.assertEqual(progress["ok"], before["matched"] - 1)                        # one product less than there are lines
        mine = [i for i in MockCollectAndGo.cart if i["_product"] == shared["entry_id"]]
        self.assertEqual([i["quantity"] for i in mine], [str(qty)])
        by_name, totals = self.lines()
        self.assertEqual(totals["added"], before["matched"])
        self.assertTrue(by_name["room"]["match"]["added_at"] and by_name["wortels"]["match"]["added_at"])
        self.assertNotIn("shared", by_name["room"]["match"])                           # nothing left to combine
        self.assertNotIn("shared", self.m._matches(self.db, self.start)[wortels["key"]])   # the note is never stored

    def test_ai_choice_is_validated(self):
        import ai
        srv = ThreadingHTTPServer(("127.0.0.1", 0), MockAI)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old_url, ai.API_URL = ai.API_URL, f"http://127.0.0.1:{srv.server_address[1]}/v1/messages"
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        self.db.save_settings({"ai_matching": True, "brand_preference": "huismerk"})
        try:
            MockAI.requests.clear()
            MockCollectAndGo.seen.clear()
            summary = self.run_match()
            by_name, _ = self.lines()
            by = [i["match"] for i in by_name.values()]
            how = sorted(m["by"] for m in by)
            self.assertEqual(how.count("AI"), 4)                     # three picks and one "none of these"
            self.assertEqual(how.count("regel"), 1)                  # the out-of-range pick fell back to the rule
            self.assertEqual(summary["none"], 1)                     # only the AI's null
            ai_matched = [m for m in by if m["by"] == "AI" and m["status"] == "matched"]
            self.assertTrue(all(m["qty"] == 2 and m["product"]["name"].split()[-2] == "1" for m in ai_matched), ai_matched)
            # the shop does not know parsley under its own name: the AI's second search term found it
            self.assertEqual(by_name["peterselie"]["match"]["status"], "matched")
            self.assertTrue(by_name["peterselie"]["match"]["product"]["name"].startswith("Verse kruiden"))
            terms = [unquote(x[1].rsplit("/", 1)[-1]) for x in MockCollectAndGo.seen if "bySearchTerm" in x[1]]
            self.assertIn("bladpeterselie", terms)
            self.assertNotIn("Peterselie", terms)                    # the list's own name was not needed
            self.assertEqual(len(terms), 6)
            # one call for the search terms (no thinking), one for the picks (the model may reason there)
            self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM ai_usage WHERE purpose='matching'")["n"], 2)
            self.assertEqual(MockAI.requests[0].get("thinking"), {"type": "disabled"})
            self.assertNotIn("thinking", MockAI.requests[1])
            self.assertGreater(MockAI.requests[1]["max_tokens"], 10000)
        finally:
            ai.API_URL = old_url
            os.environ.pop("ANTHROPIC_API_KEY", None)
            srv.shutdown()


class ProgressTests(unittest.TestCase):
    """What a running job tells the screen: steps, counts and a result."""

    def test_steps_go_from_waiting_to_done(self):
        from progress import Progress, begin, note, skip, tick
        p = Progress("Recepten bijwerken").plan("Lijst ophalen", "Recepten ophalen", None, "Labelen (AI)", "Publiceren")
        self.assertEqual([(s["label"], s["state"], s["ai"]) for s in p["steps"]],
                         [("Lijst ophalen", "wacht", False), ("Recepten ophalen", "wacht", False), ("Labelen (AI)", "wacht", True), ("Publiceren", "wacht", False)])
        p.begin("Lijst ophalen")
        p.note("12 nieuw")
        p.begin("Recepten ophalen", total=12)
        for name in ("a", "b", "c"):
            tick(p, name)
        self.assertEqual((p["step"], p["done"], p["total"], p["last"]), ("Recepten ophalen", 3, 12, "c"))
        self.assertEqual([(s["state"], s["note"]) for s in p["steps"][:2]], [("klaar", "12 nieuw"), ("bezig", "")])
        skip(p, "Labelen (AI)", "geen sleutel")
        begin(p, "Tweede ronde")                       # a step nobody announced is added at the end
        p.finish()
        self.assertEqual([(s["label"], s["state"]) for s in p["steps"]],
                         [("Lijst ophalen", "klaar"), ("Recepten ophalen", "klaar"), ("Labelen (AI)", "overgeslagen"),
                          ("Publiceren", "overgeslagen"), ("Tweede ronde", "klaar")])
        self.assertEqual((p["steps"][1]["done"], p["steps"][1]["total"]), (3, 12))
        self.assertIsNotNone(p["steps"][1]["seconds"])
        json.dumps(p)                                   # goes to the browser as it is
        plain = {}                                      # code that gets a plain dict keeps working
        begin(plain, "Zoeken", total=4)
        tick(plain, "melk")
        note(plain, "x")
        skip(plain, "y")
        self.assertEqual(plain, {"step": "Zoeken", "done": 1, "total": 4, "last": "melk"})

    def test_jobs_report_steps_and_a_result(self):
        from main import App
        db = DB(os.path.join(tempfile.mkdtemp(), "p.db"))
        fill_catalog(db)
        app = App(db)

        def run(kind, **kw):
            self.assertTrue(app.start_job(kind, **kw))
            for _ in range(200):
                if not app.job["running"]:
                    break
                time.sleep(0.05)
            return app.state()["job"]

        job = run("generate")
        self.assertEqual(job["progress"]["title"], "Weekmenu maken")
        self.assertEqual([(s["label"], s["state"]) for s in job["progress"]["steps"]],
                         [("Recepten filteren op je instellingen", "klaar"), ("Regels controleren en menu bewaren", "klaar")])
        self.assertIn("gerechten komen in aanmerking", job["progress"]["steps"][0]["note"])
        self.assertEqual(job["progress"]["steps"][1]["note"], "alle regels gehaald")
        self.assertRegex(job["result"], r"^menu vanaf \d+/\d+ gemaakt \(regels\)$")
        self.assertEqual((job["error"], job["ai_busy"], job["progress"]["step"]), (None, None, "klaar"))
        # a job that fails says so on the step that was running
        app.crawler.refresh_index = lambda: (_ for _ in ()).throw(RuntimeError("site onbereikbaar"))
        job = run("update")
        self.assertIn("site onbereikbaar", job["error"])
        self.assertIsNone(job["result"])
        self.assertEqual([(s["label"], s["state"]) for s in job["progress"]["steps"]],
                         [("Lijst van recepten ophalen bij Dagelijkse Kost", "mislukt"), ("Nieuwe recepten ophalen", "overgeslagen")])
        # the weekly run goes on without the update: that step is marked, the menu is still made
        job = run("weekly")
        states = {s["label"]: s["state"] for s in job["progress"]["steps"]}
        self.assertEqual(states["Lijst van recepten ophalen bij Dagelijkse Kost"], "mislukt")
        self.assertEqual(states["Regels controleren en menu bewaren"], "klaar")
        self.assertIn("menu vanaf", job["result"])
        self.assertIn("bijwerken mislukt", job["error"])

    def test_ai_call_in_flight_is_visible(self):
        import ai

        class Slow(MockAI):
            def do_POST(self):
                time.sleep(0.4)
                super().do_POST()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old_url, ai.API_URL = ai.API_URL, f"http://127.0.0.1:{srv.server_address[1]}/v1/messages"
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        db = DB(os.path.join(tempfile.mkdtemp(), "b.db"))
        try:
            self.assertIsNone(ai.busy())
            t = threading.Thread(target=lambda: ai.call(db, "selection", "plan", "2026-12-01\n1 | Stoemp", max_tokens=900))
            t.start()
            time.sleep(0.15)
            self.assertEqual(ai.busy()["purpose"], "selection")
            t.join()
            self.assertIsNone(ai.busy())
            ai.API_URL = "http://127.0.0.1:9/v1/messages"           # a failed call is not left hanging on the screen
            with self.assertRaises(Exception):
                ai.call(db, "selection", "plan", "x")
            self.assertIsNone(ai.busy())
        finally:
            ai.API_URL = old_url
            os.environ.pop("ANTHROPIC_API_KEY", None)
            srv.shutdown()


class MockOnlineSite(BaseHTTPRequestHandler):
    """Stand-in for the online site behind Cloudflare Access: it only knows one service token."""
    seen, parts, current, pending = [], {}, None, None
    broken = False               # answer like a site that is not the Weekmenu Worker

    def log_message(self, *a):
        pass

    def _reply(self, code, obj=None, headers=()):
        body = b"<html>login</html>" if obj is None else json.dumps(obj).encode()
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Type", "text/html" if obj is None else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        cls = MockOnlineSite
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        cls.seen.append((self.command, self.path))
        if (self.headers.get("CF-Access-Client-Id"), self.headers.get("CF-Access-Client-Secret")) != ("pi.access", "geheim"):
            return self._reply(302, None, [("Location", "https://team.cloudflareaccess.com/cdn-cgi/access/login")])
        if cls.broken:
            return self._reply(200, None)
        if self.path == "/api/push/status":
            return self._reply(200, {"version": cls.current and cls.current["version"], "count": cls.current["count"] if cls.current else 0})
        if self.path == "/api/push/begin":
            cls.pending, cls.parts = json.loads(body), {}
            return self._reply(200, {"ok": True})
        if self.path.startswith("/api/push/part/"):
            _, version, n = self.path.rsplit("/", 2)
            if not cls.pending or version != cls.pending["version"]:
                return self._reply(409, {"error": "dit deel hoort niet bij de catalogus die wordt opgeladen"})
            cls.parts[int(n)] = json.loads(body)
            return self._reply(200, {"ok": True})
        if self.path == "/api/push/commit":
            if len(cls.parts) != cls.pending["parts"]:
                return self._reply(409, {"error": "nog niet alle delen ontvangen"})
            cls.current, cls.pending = cls.pending, None
            return self._reply(200, {"ok": True})
        self._reply(404, {"error": "onbekend"})

    do_GET = do_POST = do_PUT = _handle


class OnlineTests(unittest.TestCase):
    """Publishing the catalogue to the online site for other households."""

    def setUp(self):
        import ai
        import online
        self.ai, self.online = ai, online
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), MockOnlineSite)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        MockOnlineSite.seen, MockOnlineSite.parts, MockOnlineSite.current, MockOnlineSite.pending = [], {}, None, None
        MockOnlineSite.broken = False
        folder = tempfile.mkdtemp()
        self._old_options, ai.OPTIONS_FILE = ai.OPTIONS_FILE, os.path.join(folder, "options.json")
        self.configure()
        self.db = DB(os.path.join(folder, "o.db"))
        rows = [("stoemp", "Stoemp met worst", 1, 0, "ok", "meat", 30, ["1 kg aardappelen", "4 worsten", "2 uien", "Zout", "enkele takjes peterselie"]),
                ("vis", "Vispannetje", 1, 0, "ok", "fish", 40, ["600 g kabeljauw", "2 dl room (volle)", "1/2 l visbouillon"]),
                ("rijstpap", "Rijstpap", 0, 0, "ok", "other", 60, ["1 l melk"]),
                ("weg", "Geblokkeerd gerecht", 1, 1, "ok", "meat", 30, ["1 ui"]),
                ("kapot", "Niet geladen", 1, 0, "error", None, None, [])]
        for slug, name, main, blocked, status, tag, minutes, ings in rows:
            self.db.x("""INSERT INTO recipes(url, slug, name, category, minutes, yield, ingredients, keywords, image, tag, status, is_main, blocked)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (online.RECIPE_BASE + slug, slug, name, "Hoofdgerecht", minutes, "4 personen", json.dumps(ings), json.dumps(["Winterkost"]),
                       f"https://images.example/{slug}.jpg", tag, status, main, blocked))

    def tearDown(self):
        self.ai.OPTIONS_FILE = self._old_options
        self.srv.shutdown()

    def configure(self, **changes):
        options = {"online_url": self.url + "/", "online_client_id": "pi.access", "online_client_secret": "geheim"}
        options.update(changes)
        with open(self.ai.OPTIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(options, f)

    def test_export_holds_main_dishes_with_parsed_lines(self):
        manifest, parts = self.online.export(self.db)
        recipes = [r for part in parts for r in json.loads(part)]
        self.assertEqual([r["s"] for r in recipes], ["stoemp", "vis"])
        self.assertEqual((manifest["count"], manifest["parts"], manifest["format"]), (2, 1, 1))
        stoemp = recipes[0]
        self.assertEqual((stoemp["n"], stoemp["m"], manifest["tags"][stoemp["t"]], stoemp["y"], stoemp["k"]), ("Stoemp met worst", 30, "meat", 4, "winterkost"))
        self.assertEqual(stoemp["l"][0], ["aardappelen", 1000, "g", "aardappel", manifest["categories"].index("Groenten & fruit")])
        self.assertEqual(stoemp["l"][3][:3], ["Zout", None, None])
        self.assertEqual(stoemp["l"][4][:3], ["peterselie", None, "takje"])
        self.assertEqual(recipes[1]["l"][1][:3] + recipes[1]["l"][1][5:], ["room", 200, "ml", "volle"])
        self.assertEqual(manifest["defaults"]["persons"], 4)
        self.assertIn("rog", manifest["words"]["rare"])
        self.assertNotIn("ai_selection", manifest["defaults"])                 # nothing about this Pi's own setup
        # the version follows the content: same catalogue, same version
        self.assertEqual(self.online.export(self.db)[0]["version"], manifest["version"])
        self.db.x("UPDATE recipes SET tag='poultry' WHERE slug='stoemp'")
        changed = self.online.export(self.db)[0]["version"]
        self.assertNotEqual(changed, manifest["version"])
        self.db.save_settings({"rare_words": ["rog", "zeewier"]})
        self.assertNotEqual(self.online.export(self.db)[0]["version"], changed)

    def test_large_catalogue_is_split_in_parts(self):
        old, self.online.PART_BYTES = self.online.PART_BYTES, 300
        try:
            manifest, parts = self.online.export(self.db)
        finally:
            self.online.PART_BYTES = old
        self.assertEqual(manifest["parts"], 2)
        self.assertEqual([len(json.loads(p)) for p in parts], [1, 1])

    def test_publish_only_when_something_changed(self):
        prog = {}
        self.assertEqual(self.online.publish(self.db, prog), "pushed")
        self.assertEqual([p for _, p in MockOnlineSite.seen][:2], ["/api/push/status", "/api/push/begin"])
        self.assertEqual(MockOnlineSite.seen[-1], ("POST", "/api/push/commit"))
        self.assertEqual([r["s"] for r in MockOnlineSite.parts[0]], ["stoemp", "vis"])
        self.assertEqual(prog["done"], 1)
        st = self.online.status(self.db)
        self.assertEqual((st["configured"], st["count"], st["error"], st["url"]), (True, 2, None, self.url))
        self.assertTrue(st["pushed_at"])
        calls = len(MockOnlineSite.seen)
        self.assertEqual(self.online.publish(self.db), "unchanged")
        self.assertEqual(len(MockOnlineSite.seen), calls + 1)                   # only the comparison
        self.assertEqual(self.online.publish(self.db, force=True), "pushed")
        self.db.x("UPDATE recipes SET is_main=1 WHERE slug='rijstpap'")
        self.assertEqual(self.online.publish(self.db), "pushed")
        self.assertEqual(MockOnlineSite.current["count"], 3)

    def test_problems_are_explained_and_remembered(self):
        self.configure(online_client_secret="fout")
        with self.assertRaisesRegex(self.online.PublishError, "Cloudflare Access liet de app niet binnen"):
            self.online.publish(self.db)
        self.assertIn("service token", self.online.status(self.db)["error"])
        self.configure()
        MockOnlineSite.broken = True
        with self.assertRaisesRegex(self.online.PublishError, "klopt het adres"):
            self.online.publish(self.db)
        MockOnlineSite.broken = False
        self.configure(online_url="http://127.0.0.1:9")
        with self.assertRaisesRegex(self.online.PublishError, "niet bereikbaar"):
            self.online.publish(self.db)
        self.configure(online_client_id="")
        self.assertFalse(self.online.configured())
        with self.assertRaisesRegex(self.online.PublishError, "niet ingesteld"):
            self.online.publish(self.db)
        self.configure()
        self.db.x("DELETE FROM recipes")
        with self.assertRaisesRegex(self.online.PublishError, "leeg"):
            self.online.publish(self.db)

    def test_app_publishes_after_fetching_recipes_and_on_request(self):
        from main import App
        app = App(self.db)
        app.crawler.refresh_index = lambda: {"found": 5, "new": 0, "source": "test"}
        app.crawler.crawl = lambda prog, stop: {"ok": 0, "failed": 0, "total": 0}
        app._update({})
        self.assertEqual(MockOnlineSite.current["count"], 2)                    # followed the catalogue by itself
        self.assertEqual(app.state()["online"]["count"], 2)
        # a site that is down never breaks the Pi's own update
        self.configure(online_url="http://127.0.0.1:9")
        app._update({})
        self.assertIn("niet bereikbaar", app.state()["online"]["error"])
        self.assertTrue(any("online publiceren mislukt" in row["msg"] for row in app.state()["log"]))
        self.configure()
        self.assertTrue(app.start_job("publish", force=True))
        for _ in range(100):
            if not app.job["running"]:
                break
            time.sleep(0.05)
        self.assertIsNone(app.job["error"])
        self.assertIsNone(app.state()["online"]["error"])
        # without configuration the app does not try at all
        self.configure(online_url="")
        calls = len(MockOnlineSite.seen)
        app._update({})
        self.assertEqual(len(MockOnlineSite.seen), calls)
        self.assertFalse(app.state()["online"]["configured"])


if __name__ == "__main__":
    unittest.main()
