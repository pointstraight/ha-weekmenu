"""Run the app locally against the fake recipe site from the tests (no internet, no Home Assistant).

    python3 tests/dev_server.py        then open http://127.0.0.1:8099/ (manage) and http://127.0.0.1:8100/ (family display)

Optional stand-ins, set as environment variables: WEEKMENU_DEV_SHOP=1 (Collect&Go), WEEKMENU_DEV_AI=2 (AI that
answers after 2 seconds), WEEKMENU_DEV_PACE=0.8 (pause between shop calls), WEEKMENU_DEV_PHOTOS=folder.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["WEEKMENU_DEV"] = "1"
import test_weekmenu  # noqa: E402,F401  (starts the fake site and sets WEEKMENU_BASE / WEEKMENU_DATA)
import main  # noqa: E402

# optional stand-in dish photos: put 0.jpg .. 5.jpg in the folder named by WEEKMENU_DEV_PHOTOS
_photos = os.environ.get("WEEKMENU_DEV_PHOTOS")
if _photos and os.path.isdir(_photos):
    for _name in os.listdir(_photos):
        with open(os.path.join(_photos, _name), "rb") as _f:
            test_weekmenu.PLACEHOLDERS[_name] = _f.read()

# optional stand-in Collect&Go shop: WEEKMENU_DEV_SHOP=1 connects the app to the fake gateway from the tests
if os.environ.get("WEEKMENU_DEV_SHOP"):
    import threading
    from http.server import ThreadingHTTPServer

    import colruyt
    _shop = ThreadingHTTPServer(("127.0.0.1", 0), test_weekmenu.MockCollectAndGo)
    threading.Thread(target=_shop.serve_forever, daemon=True).start()
    _base = f"http://127.0.0.1:{_shop.server_address[1]}"
    colruyt.CART, colruyt.SEARCH, colruyt.ORDERS = _base + "/cartsvc/store/90004", _base + "/searchsvc/store/90004", _base + "/ordersvc/store/90004"

# optional stand-in AI: WEEKMENU_DEV_AI=1 answers like the tests' model, after a pause of that many seconds,
# so the AI steps stay on screen long enough to look at
if os.environ.get("WEEKMENU_DEV_AI"):
    import threading
    import time
    from http.server import ThreadingHTTPServer

    import ai

    class _SlowAI(test_weekmenu.MockAI):
        def do_POST(self):
            time.sleep(float(os.environ["WEEKMENU_DEV_AI"]))
            super().do_POST()

    _ai = ThreadingHTTPServer(("127.0.0.1", 0), _SlowAI)
    threading.Thread(target=_ai.serve_forever, daemon=True).start()
    ai.API_URL = f"http://127.0.0.1:{_ai.server_address[1]}/v1/messages"
    os.environ["ANTHROPIC_API_KEY"] = "dev-key"

# WEEKMENU_DEV_PACE=0.8 sets the pause between Collect&Go calls of a long job (the real one is 6 to 9 seconds)
if os.environ.get("WEEKMENU_DEV_PACE"):
    import time

    import colruyt
    _real_call = colruyt.Client._call

    def _paced_call(self, *a, **kw):           # the tests switch all pacing off; put a little back for looking at the screen
        time.sleep(float(os.environ["WEEKMENU_DEV_PACE"]))
        return _real_call(self, *a, **kw)

    colruyt.Client._call = _paced_call

if __name__ == "__main__":
    main.DEV = True
    if os.environ.get("WEEKMENU_DEV_SHOP"):
        from db import DB
        colruyt.connect(DB(), test_weekmenu.ColruytTests.GOOD)
    print("data:", os.environ["WEEKMENU_DATA"], "| fake site:", os.environ["WEEKMENU_BASE"], flush=True)
    main.main()
