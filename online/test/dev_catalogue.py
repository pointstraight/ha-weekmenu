"""Fill a local Worker (wrangler dev) with a made-up catalogue, through the app's own publish code.

    python3 test/dev_catalogue.py http://127.0.0.1:8787

For trying the site on a laptop; the real catalogue comes from the Weekmenu app on the Pi.
"""
import json
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "weekmenu", "app"))
data = tempfile.mkdtemp()
os.environ["WEEKMENU_DATA"] = data
with open(os.path.join(data, "options.json"), "w", encoding="utf-8") as f:
    json.dump({"online_url": sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787",
               "online_client_id": "dev.access", "online_client_secret": "dev"}, f)

import online  # noqa: E402
from db import DB  # noqa: E402

rng = random.Random(7)
DISHES = {
    "fish": [("Kabeljauw met prei en mosterdsaus", ["600 g kabeljauwhaasje", "3 stengels prei", "2 dl room", "2 el mosterd", "1 kg aardappelen", "25 g boter", "1 citroen"]),
             ("Zalm uit de oven met spinazie", ["4 moten zalm", "400 g spinazie", "1 dl room", "1 citroen", "2 sjalotten", "600 g krieltjes", "enkele takjes dille"]),
             ("Vispannetje met garnalen", ["500 g witte vis", "200 g grijze garnalen", "2 wortels", "1 stengel selder", "5 dl visbouillon", "1 dl room", "1 kg aardappelen", "½ bosje bieslook"]),
             ("Pasta met tonijn en tomaat", ["400 g penne", "2 blikken tonijn", "1 blik tomatenblokjes", "1 ui", "2 teentjes look", "2 el kappertjes", "olijfolie"]),
             ("Scampi met look en rijst", ["500 g scampi", "4 teentjes look", "300 g rijst", "1 rode paprika", "2 dl room", "1 el currypoeder", "enkele takjes peterselie"])],
    "vegetarian": [("Groentecurry met kikkererwten", ["300 g basmatirijst", "1 bloemkool", "2 wortels", "1 blik kokosmelk", "2 el currypasta", "1 ajuin", "1 blik kikkererwten", "1 limoen"]),
                   ("Spaghetti met tomatensaus en mozzarella", ["400 g spaghetti", "5 dl tomaten passata", "250 g mozzarella", "2 uien", "2 teentjes look", "1 bosje basilicum", "olijfolie"]),
                   ("Omelet met champignons en sla", ["8 eieren", "250 g champignons", "1 sjalot", "1 krop sla", "4 sneetjes brood", "boter", "1 tl azijn"]),
                   ("Ovenschotel met courgette en feta", ["3 courgettes", "200 g feta", "400 g tomaten", "1 rode ui", "250 g couscous", "2 el olijfolie", "1 tl oregano"]),
                   ("Preisoep met croutons", ["4 stengels prei", "500 g aardappelen", "1 l groentebouillon", "1 dl room", "4 sneetjes brood", "25 g boter", "nootmuskaat"]),
                   ("Wraps met bonen en avocado", ["8 wraps", "1 blik rode bonen", "2 avocado's", "1 blik maïs", "2 tomaten", "150 g geraspte kaas", "1 limoen"])],
    "poultry": [("Kip met appelmoes en frietjes", ["4 kippenbouten", "1 kg appels", "2 el suiker", "1,2 kg aardappelen", "olie", "1 krop sla", "3 el mayonaise"]),
                ("Kipfilet met broccoli en rijst", ["4 kipfilets", "1 broccoli", "300 g rijst", "2 dl room", "1 el mosterd", "1 ui", "25 g boter"]),
                ("Kalkoengebraad met witloof", ["800 g kalkoengebraad", "8 stronken witloof", "1 kg aardappelen", "50 g boter", "1 tl suiker", "nootmuskaat"]),
                ("Kippenwok met noedels", ["500 g kipreepjes", "250 g noedels", "1 rode paprika", "200 g sojascheuten", "2 wortels", "3 el sojasaus", "1 teentje look", "2 cm gember"])],
    "meat": [("Balletjes in tomatensaus", ["500 g gemengd gehakt", "1 ei", "2 el paneermeel", "5 dl tomaten passata", "2 uien", "1 teentje look", "1 kg aardappelen"]),
             ("Worst met rode kool en puree", ["4 braadworsten", "1 rode kool", "2 appels", "1 kg aardappelen", "1 dl melk", "50 g boter", "2 el azijn", "1 el suiker"]),
             ("Spaghetti bolognese", ["500 g rundergehakt", "400 g spaghetti", "2 wortels", "2 stengels selder", "2 uien", "5 dl tomaten passata", "100 g geraspte kaas"]),
             ("Varkenshaasje met champignonsaus", ["600 g varkenshaasje", "250 g champignons", "2 dl room", "1 sjalot", "1 kg krieltjes", "400 g boontjes", "25 g boter"]),
             ("Stoofvlees met frietjes", ["1 kg stoofvlees", "3 uien", "2 flesjes bruin bier", "2 sneetjes brood", "2 el mosterd", "2 blaadjes laurier", "1,2 kg aardappelen", "1 krop sla"]),
             ("Gehaktbrood met wortelen en erwten", ["800 g gemengd gehakt", "2 eieren", "3 el paneermeel", "500 g wortelen", "300 g erwten", "1 kg aardappelen", "1 ui"])],
    "other": [("Croque uit de oven met tomatensalade", ["8 sneetjes brood", "8 plakjes kaas", "4 plakjes ham", "4 tomaten", "1 sjalot", "boter"]),
              ("Rijstschotel met groenten", ["300 g rijst", "2 wortels", "1 prei", "200 g erwten", "5 dl bouillon", "1 ui", "olie"])],
}
VARIANTS = ["", " op zijn Vlaams", " van oma", " met een twist", " voor elke dag", " uit de oven", " in een handomdraai"]

db = DB(os.path.join(data, "dev.db"))
n = 0
for tag, dishes in DISHES.items():
    for name, ings in dishes:
        for variant in VARIANTS:
            n += 1
            full = name + variant
            slug = "".join(c if c.isalnum() else "-" for c in full.lower()).strip("-")
            minutes = rng.choice([20, 25, 30, 30, 35, 40, 45, 45, 60, 75, 120, None])
            db.x("""INSERT OR IGNORE INTO recipes(url, slug, name, category, minutes, yield, ingredients, keywords, image, tag, status, is_main)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,1)""",
                 (online.RECIPE_BASE + slug, slug, full, "Hoofdgerecht", minutes, rng.choice(["4 personen", "4", "2 personen", "6 personen"]),
                  json.dumps(ings + rng.sample(["zout", "peper", "1 snuifje paprikapoeder", "olijfolie", "1 el bloem"], 2)), "[]", "/icon-512.png" if n % 2 else "", tag, "ok"))
            db.x("UPDATE recipes SET description=? WHERE slug=?",
                 (f"{name} is een gerecht dat altijd lukt. Weinig werk, en iedereen aan tafel eet zijn bord leeg.", slug))
print(online.publish(db, force=True), n, "recepten")
