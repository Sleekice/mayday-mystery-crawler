"""Phase 1: collect a bounded index of public archive links."""
import argparse
import json
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urldefrag
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

HOST = "maydaymystery.org"
AGENT = "ProjectLeitmotivResearchCrawler/0.1"
START = "https://maydaymystery.org/mayday/"


def allowed_url(url):
    parsed = urlsplit(url)
    return (parsed.scheme in ("http", "https")
            and parsed.hostname in (HOST, "www." + HOST)
            and parsed.netloc in (HOST, "www." + HOST)
            and parsed.path.startswith("/mayday/")
            and not parsed.query)


def parse_page(html, url):
    soup = BeautifulSoup(html, "html.parser")
    links = {urldefrag(urljoin(url, a["href"]))[0]
             for a in soup.select("a[href]")}
    images = {urldefrag(urljoin(url, img["src"]))[0]
              for img in soup.select("img[src]")}
    return {"url": url, "title": soup.title.get_text(strip=True) if soup.title else "",
            "links": sorted(u for u in links if allowed_url(u)),
            "image_urls": sorted(u for u in images if allowed_url(u)),
            "collected_at": datetime.now(timezone.utc).isoformat()}


def run(start, limit, delay):
    session = requests.Session()
    session.headers["User-Agent"] = AGENT
    robots = {}
    queue = deque([start])
    seen, records = set(), []
    last_request = None

    def get(url):
        nonlocal last_request
        if last_request is not None:
            time.sleep(max(0, delay - (time.monotonic() - last_request)))
        last_request = time.monotonic()
        response = session.get(url, timeout=20, allow_redirects=False)
        if 300 <= response.status_code < 400:
            raise RuntimeError(f"Redirect not followed: {url} ({response.status_code})")
        return response

    while queue and len(seen) < limit:
        url = queue.popleft()
        if url in seen or not allowed_url(url):
            continue
        seen.add(url)
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in robots:
            rp = RobotFileParser()
            response = get(origin + "/robots.txt")
            if response.status_code == 404:
                rp.parse([])
            else:
                response.raise_for_status()
                rp.parse(response.text.splitlines())
            robots[origin] = rp
            delay = max(delay, rp.crawl_delay(AGENT) or 0, rp.crawl_delay("*") or 0)
        if not robots[origin].can_fetch(AGENT, url):
            continue
        response = get(url)
        if response.status_code == 404:
            continue
        response.raise_for_status()
        if "html" not in response.headers.get("Content-Type", "").lower():
            continue
        record = parse_page(response.content, url)
        records.append(record)
        queue.extend(u for u in record["links"] if u not in seen)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default=START)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--delay", type=float, default=3)
    parser.add_argument("--output", type=Path, default=Path("data/index.json"))
    args = parser.parse_args()
    if not allowed_url(args.start) or not 1 <= args.limit <= 100 or not args.delay >= 3:
        parser.error("Use an archive URL, a limit of 1–100, and delay of at least 3 seconds.")
    records = run(args.start, args.limit, args.delay)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Indexed {len(records)} pages into {args.output}")


if __name__ == "__main__":
    main()
