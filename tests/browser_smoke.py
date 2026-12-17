"""Browser smoke test of the public site (index.html + assets/research.js + research/research-public.json).

Not part of `unittest discover` (needs a browser). Run from the repository root:

    pip install playwright && python -m playwright install chromium
    python tests/browser_smoke.py                 # uses the real CDNs for Leaflet and map tiles
    LEAFLET_DIR=/path/to/leaflet/dist python tests/browser_smoke.py   # offline: serve Leaflet locally

Exits non-zero if the page logs a JavaScript error or a research section stays empty.
Optionally pass a private archive to check highlighting: python tests/browser_smoke.py data/private-publications.json
"""
import functools
import http.server
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve():
    handler = functools.partial(Quiet, directory=str(ROOT))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main(private=None):
    from playwright.sync_api import sync_playwright
    httpd = serve()
    base = f"http://127.0.0.1:{httpd.server_port}"
    leaflet = os.environ.get("LEAFLET_DIR")
    problems = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)
        pg = b.new_page(viewport={"width": 1400, "height": 950})
        pg.on("pageerror", lambda e: problems.append("page error: " + str(e)))
        pg.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and problems.append("console: " + m.text))
        if leaflet:
            def route(r):
                name = r.request.url.rsplit("/", 1)[-1].replace(".min", "")
                f = Path(leaflet) / name
                return r.fulfill(path=str(f)) if f.exists() else r.fulfill(status=204, body="")
            pg.route("https://cdnjs.cloudflare.com/**", route)
            pg.route("https://*.tile.openstreetmap.org/**", lambda r: r.fulfill(status=204, body=""))
            pg.route("https://server.arcgisonline.com/**", lambda r: r.fulfill(status=204, body=""))
        pg.goto(base + "/index.html")
        pg.wait_for_timeout(1500)
        checks = {
            "publication records": pg.locator(".record").count(),
            "entity list rows": pg.locator("#rxEntList .rx-row").count(),
            "connection rows": pg.locator("#rxConnTable tbody tr").count(),
            "review stats": pg.locator("#rxReviewStats .rx-stat").count(),
        }
        pg.locator("#rx-map").scroll_into_view_if_needed()
        pg.wait_for_timeout(1500)
        checks["map list rows"] = pg.locator("#rxMapList .rx-row").count()
        pg.evaluate("show(archive[archive.length-1].id)")
        pg.wait_for_timeout(500)
        checks["research index in reader"] = pg.locator("#detail .rx-extras").count()
        if private:
            pg.evaluate("document.getElementById('detail').close()")
            pg.set_input_files("#fullArchiveFile", private)
            pg.wait_for_timeout(1500)
            pg.evaluate("show('83-nov22')")
            pg.wait_for_timeout(600)
            checks["highlighted names (private)"] = pg.locator("#detail .rx-ent").count()
        b.close()
    httpd.shutdown()
    for k, v in checks.items():
        print(f"{k:32} {v}")
        if not v:
            problems.append(f"{k} is empty")
    for pr in problems:
        print("PROBLEM:", pr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
