"""Reference answers from the Weekmenu app's own Python, for test/parity.test.mjs.

Builds a small catalogue, exports it the way the Pi publishes it, and records what the app
itself makes of it: shopping lists, ingredient lines per dish, merge keys and word matches.
The JavaScript on the site has to arrive at the same answers from the exported catalogue.
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "weekmenu", "app"))
os.environ["WEEKMENU_DATA"] = tempfile.mkdtemp()

import online  # noqa: E402
import selector  # noqa: E402
import shopping  # noqa: E402
from db import DB  # noqa: E402

BASE = online.RECIPE_BASE
RECIPES = [
    ("rigatoni-met-gehaktballen", "Rigatoni met gehaktballen", "4 personen", 40, "meat",
     ["800 g gemengd gehakt", "3 rode ajuinen", "2 teentjes look", "Olijfolie", "4 dl tomaten passata", "400 g rigatoni",
      "enkele takjes peterselie", "Zout", "1 ei", "snuifje nootmuskaat", "50 g Parmezaanse kaas (geraspt)"]),
    ("stoofpotje-met-ui", "Stoofpotje met ui", "2 personen", 90, "meat",
     ["Ajuin 1", "Look: 1 teentje", "Room 1 dl", "Wortels 3", "boter", "200 g gemengd gehakt", "Peterselie enkele takjes",
      "2 eieren", "1 blik tomatenblokjes", "een halve citroen", "2 à 3 takjes tijm"]),
    ("uiensoep", "Uiensoep", "4", 35, "vegetarian",
     ["1 kg uien", "1 l runderbouillon", "2 el bloem", "100 g gruyère", "4 sneetjes brood", "1 ui", "1,5 dl witte wijn",
      "1 scheutje Noilly Prat", "peper van de molen"]),
    ("vispannetje", "Vispannetje met prei", "6 personen", 30, "fish",
     ["600 g kabeljauwhaasje", "2 stengels prei", "250 g grijze garnalen", "2 dl room", "1/2 l visbouillon", "1 kg aardappelen",
      "½ bosje bieslook", "1 citroen", "25 g boter", "twee sjalotten", "3 tl mosterd"]),
    ("kip-met-appelmoes", "Kip met appelmoes en frietjes", "4 personen", 45, "poultry",
     ["4 kippenbouten", "1 kg appels (Jonagold)", "2 el suiker", "1,2 kg aardappelen", "1 kaneelstokje", "olie", "zout",
      "peper", "1 krop sla", "1 tl azijn", "3 eetlepels mayonaise"]),
    ("groentecurry", "Groentecurry met rijst", "3", 25, "vegetarian",
     ["300 g basmatirijst", "1 bloemkool", "2 wortels", "1 blik kokosmelk (400 ml)", "2 el currypasta", "1 ajuin", "2 tenen look",
      "een handvol koriander", "150 g kikkererwten", "1 limoen", "75 ml water", "12 ml sojasaus"]),
    ("balletjes-in-tomatensaus", "Balletjes in tomatensaus", "4 personen", None, "meat",
     ["500 g gemengd gehakt", "1 ei", "2 el paneermeel", "5 dl tomaten passata", "2 uien", "1 teentje look", "4 tomaten",
      "1 takje rozemarijn", "een beetje suiker", "125 g mozzarella", "0,5 l water"]),
    ("zalm-uit-de-oven", "Zalm uit de oven", "2", 20, "fish",
     ["2 moten zalm (zonder vel)", "200 g spinazie", "1 dl room", "anderhalve citroen", "1 sjalot", "2 dikke uien", "dille",
      "300 g krieltjes", "2 plakjes gerookte zalm", "1 pak bladerdeeg"]),
]
KEYWORDS = {"vispannetje": ["Vis", "Zomerse keuken"], "stoofpotje-met-ui": ["Stoofpot", "Winter"]}

db = DB(os.path.join(os.environ["WEEKMENU_DATA"], "parity.db"))
for slug, name, serves, minutes, tag, ings in RECIPES:
    db.x("""INSERT INTO recipes(url, slug, name, category, minutes, yield, ingredients, keywords, image, tag, veg_strict, status, is_main)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1)""",
         (BASE + slug, slug, name, "Hoofdgerecht", minutes, serves, json.dumps(ings), json.dumps(KEYWORDS.get(slug, [])),
          f"https://images.example/{slug}.jpg", tag, int(slug == "groentecurry"), "ok"))
    db.x("UPDATE recipes SET description=? WHERE url=?",
         (f"{name} is een stevige klassieker. Jeroen maakt hem met verse groenten en een scheutje room. Lekker voor het hele gezin.", BASE + slug))
# not published: a dessert, a blocked dish, a recipe that failed to load
db.x("INSERT INTO recipes(url, slug, name, status, is_main, ingredients) VALUES(?,?,?,?,0,'[]')", (BASE + "rijstpap", "rijstpap", "Rijstpap", "ok"))
db.x("INSERT INTO recipes(url, slug, name, status, is_main, blocked, ingredients) VALUES(?,?,?,?,1,1,'[]')", (BASE + "geblokkeerd", "geblokkeerd", "Geblokkeerd", "ok"))
db.x("INSERT INTO recipes(url, slug, name, status, is_main) VALUES(?,?,?,?,1)", (BASE + "kapot", "kapot", "Kapot", "error"))

manifest, parts = online.export(db)
by_slug = {r[0]: r for r in RECIPES}
cases = []
VARIANTS = [
    (4, None, [], [s for s, *_ in RECIPES]),
    (2, None, [], [s for s, *_ in RECIPES]),
    (5, ["zout", "peper", "olijfolie", "eieren", "rode ajuin", "Uien"], ["Koffie", "wc-papier"], [s for s, *_ in RECIPES][:5]),
    (1, [], ["melk"], ["zalm-uit-de-oven", "uiensoep", "groentecurry"]),
    (3, None, [], ["stoofpotje-met-ui", "balletjes-in-tomatensaus", "rigatoni-met-gehaktballen"]),
]
for n, (persons, staples, extras, slugs) in enumerate(VARIANTS):
    start = date(2027, 1, 4) + timedelta(weeks=n)
    changes = {"persons": persons, "weekly_extras": extras}
    if staples is not None:
        changes["staples"] = staples
    db.save_settings(changes)
    settings = db.get_settings()
    db.x("INSERT INTO menus(start, created_at, status, method, notes) VALUES(?,?,?,?,?)", (start.isoformat(), "x", "proposed", "regels", "[]"))
    for i, slug in enumerate(slugs):
        db.x("INSERT INTO menu_items(start, day, url, reason, active, created_at) VALUES(?,?,?,?,1,?)",
             (start.isoformat(), (start + timedelta(days=i)).isoformat(), BASE + slug, "", "x"))
    data = shopping.build(db, start, settings)
    slim = lambda i: {k: i[k] for k in ("key", "name", "category", "amount", "also_unmeasured", "recipes")}  # noqa: E731
    cases.append({
        "persons": persons, "staples": settings["staples"], "extras": extras, "slugs": slugs,
        "categories": [{"name": c["name"], "items": [slim(i) for i in c["items"]]} for c in data["categories"]],
        "pantry": [slim(i) for i in data["pantry"]], "count": data["count"],
        "lines": {slug: shopping.recipe_lines(by_slug[slug][5], by_slug[slug][2], persons) for slug in slugs},
    })

WORDS = ["Eieren", "rode ajuinen", "Uien", "ui", "sjalotten", "olijven", "radijzen", "tomaten", "bonen", "wortels", "courgettes",
         "verse peterselie", "Grote aardappels", "knoflook", "teentjes look", "lente-uitjes", "peper van de molen", "kazen",
         "champignons", "de room", "patatten", "zwarte peper", "foto's", "boontjes", "appels", "linzen", "prei", "bos"]
REGEX_CASES = [
    (["rog", "kreeft*", "*truffel*", "foie gras", "ree"],
     ["rogvleugel met kappertjes", "roggebrood met kaas", "gebakken rog", "roggen in boter", "kreeftensoep", "pasta met truffelolie",
      "foie gras op toast", "reebout", "ree met veenbessen", "puree van wortel", "bereiden", "rogge", "getruffelde kaas", "zeekreeft",
      "een rogje", "rogjes", "REE", "tree"]),
    (["barbecue*", "bbq*", "zomer*", "gazpacho"], ["Barbecuesaus", "kip van de bbq", "zomerse salade", "midzomernacht", "gazpacho's", "winterkost"]),
    (["kip", "duif", "haas"], ["kippen", "kipje", "kippetjes", "kipfilet", "duiven", "haasje", "kabeljauwhaasje", "hazen", "de haas"]),
    ([], ["iets"]),
]
regex = []
for entries, texts in REGEX_CASES:
    rx = selector.word_regex(entries)
    regex.append({"entries": entries, "texts": texts, "hits": [bool(rx and rx.search(t.lower())) for t in texts]})

print(json.dumps({
    "manifest": manifest, "parts": [json.loads(p) for p in parts], "cases": cases,
    "merge_keys": {w: shopping.merge_key(w) for w in WORDS}, "regex": regex,
}, ensure_ascii=False))
