"""Create source-linked research thumbnails, without fetching navigation or hidden links.
Full downloads remain in data/gallery-originals; only resized thumbnails are exported.
"""
from __future__ import annotations
import base64, hashlib, io, json, time, threading
from pathlib import Path
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
import requests
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "gallery-originals"
OUT = ROOT / "media" / "gallery"
HOSTS = {"maydaymystery.org", "www.maydaymystery.org"}
lock = threading.Lock()
last = 0.
def download(url):
    global last
    ident = hashlib.sha256(url.encode()).hexdigest()
    src = DATA / ident
    try:
        if not src.exists():
            with lock:
                time.sleep(max(0, 2 - (time.monotonic() - last)))
                last = time.monotonic()
            r = requests.get(url, headers={"User-Agent": "Leitmotiv research gallery/0.7.1 (source-linked thumbnails)"}, timeout=18, allow_redirects=False)
            r.raise_for_status()
            if not r.headers.get("Content-Type", "").startswith("image/") or len(r.content) > 24_000_000:
                raise ValueError("not a supported image")
            src.write_bytes(r.content)
        with Image.open(src) as im:
            original = im.size
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((800,1000), Image.Resampling.LANCZOS)
            b = io.BytesIO()
            for quality in (80,65,50,35):
                b = io.BytesIO(); im.save(b, "WEBP", quality=quality)
                if b.tell() <= 60_000: break
            return url, {"url": "data:image/webp;base64," + base64.b64encode(b.getvalue()).decode(), "width": im.width, "height": im.height, "sourceWidth": original[0], "sourceHeight": original[1]}
    except Exception as e:
        return url, {"error": type(e).__name__}

def main():
    DATA.mkdir(parents=True, exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    pubs=json.loads((ROOT/"publications.json").read_text())["publications"]
    have={m.get("sourceUrl") for p in pubs for m in p.get("images", [])}
    urls=list(dict.fromkeys(m["url"] for p in pubs for m in p.get("imageProperties",[]) if m.get("role") in ("publication","comment") and m.get("url") and urlsplit(m["url"]).hostname in HOSTS and m["url"] not in have))
    index={}; packs=[]; current={}; failures={}
    def flush():
        if not current:return
        name=f"pack-{len(packs)+1:02d}.json"
        (OUT/name).write_text(json.dumps(current,separators=(",",":")))
        packs.append(name); index.update({u:name for u in current}); current.clear()
        (OUT/"index.json").write_text(json.dumps({"images":index,"packs":packs,"failures":failures},separators=(",",":")))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for n,(url,result) in enumerate(pool.map(download,urls),1):
            if "error" in result: failures[url]=result["error"]
            else: current[url]=result
            if len(current)>=10: flush()
            print(f"{n}/{len(urls)}: {'failed' if 'error' in result else 'saved'}",flush=True)
    flush(); (OUT/"index.json").write_text(json.dumps({"images":index,"packs":packs,"failures":failures},separators=(",",":")))
    print(f"{len(index)} thumbnails, {len(failures)} failures")
if __name__=="__main__":main()
