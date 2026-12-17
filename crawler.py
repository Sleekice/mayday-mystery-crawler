"""Collect a bounded, private research index of archive links, image references and comments."""
import argparse
import hashlib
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
AGENT = "ProjectLeitmotivResearchCrawler/0.2"
START = "https://maydaymystery.org/mayday/"


def allowed_url(url):
    parsed = urlsplit(url)
    return (parsed.scheme in ("http", "https")
            and parsed.hostname in (HOST, "www." + HOST)
            and parsed.netloc in (HOST, "www." + HOST)
            and parsed.path.startswith("/mayday/")
            and not parsed.query)


# Explicit selectors are deliberately narrow; inspect the original HTML before
# adding a site-specific selector. Never guess that arbitrary page text is a comment.
COMMENT_SELECTOR = ".comment, [data-comment-id], article.comment, li.comment, .comment-entry"


def parse_page(html, url, comment_selector=COMMENT_SELECTOR):
    soup = BeautifulSoup(html, "html.parser")
    links = {urldefrag(urljoin(url, a["href"]))[0]
             for a in soup.select("a[href]")}
    images = {urldefrag(urljoin(url, img["src"]))[0]
              for img in soup.select("img[src]")}
    media = []
    media_seen = set()
    for node in soup.select("img[src]"):
        src = urldefrag(urljoin(url, node["src"]))[0]
        if not allowed_url(src) or src in media_seen:
            continue
        media_seen.add(src)
        media.append({"url": src, "alt": node.get("alt", ""),
                      "caption": node.get("title", ""),
                      "position": len(media) + 1})
    comments = []
    comment_nodes = soup.select(comment_selector)
    comment_ids = {id(node) for node in comment_nodes}
    for node in comment_nodes:
        if any(id(parent) in comment_ids for parent in node.parents):
            continue
        author = node.select_one(".comment-author, .author, [rel='author']")
        body = node.select_one(".comment-body, .comment-content, .comment-text")
        text = (body or node).get_text(" ", strip=True)
        if text:
            comments.append({"author": author.get_text(" ", strip=True) if author else "",
                             "text": text, "source_url": url})
    return {"url": url, "title": soup.title.get_text(strip=True) if soup.title else "",
            "links": sorted(u for u in links if allowed_url(u)),
            "image_urls": sorted(u for u in images if allowed_url(u)),
            "images": media, "comments": comments,
            "comment_selector": comment_selector, "source_status": "retrieved",
            "collected_at": datetime.now(timezone.utc).isoformat()}


def run(start, limit, delay, comment_selector=COMMENT_SELECTOR, media_dir=None):
    session = requests.Session()
    session.headers["User-Agent"] = AGENT
    robots = {}
    queue = deque([start])
    seen, records = set(), []
    last_request = None
    media_budget = 25

    def get(url, stream=False):
        nonlocal last_request
        if last_request is not None:
            time.sleep(max(0, delay - (time.monotonic() - last_request)))
        last_request = time.monotonic()
        response = session.get(url, timeout=20, allow_redirects=False, stream=stream)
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
            if 300 <= response.status_code < 400:
                records.append({"url": url, "source_status": "robots-redirect",
                                "redirect_url": urljoin(origin, response.headers.get("Location", "")),
                                "images": [], "comments": [], "links": []})
                continue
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
        if 300 <= response.status_code < 400 or response.status_code == 404:
            record = {"url": url, "source_status": "redirect" if response.is_redirect else "not-found",
                      "http_status": response.status_code, "images": [], "comments": [], "links": []}
            if response.is_redirect:
                record["redirect_url"] = urljoin(url, response.headers.get("Location", ""))
            records.append(record)
            continue
        response.raise_for_status()
        if "html" not in response.headers.get("Content-Type", "").lower():
            continue
        record = parse_page(response.content, url, comment_selector)
        if media_dir is not None:
            media_dir.mkdir(parents=True, exist_ok=True)
            for image in record["images"]:
                if media_budget <= 0:
                    break
                target = image["url"]
                # Reuse the checked robots policy only for this exact origin.
                target_parts = urlsplit(target)
                if f"{target_parts.scheme}://{target_parts.netloc}" != origin or not robots[origin].can_fetch(AGENT, target):
                    continue
                media_budget -= 1
                with get(target, stream=True) as media_response:
                    if media_response.status_code in (401, 403, 429):
                        media_response.raise_for_status()
                    if media_response.status_code != 200:
                        continue
                    mime = media_response.headers.get("Content-Type", "").split(";")[0].lower()
                    extensions = {"image/jpeg": ".jpg", "image/png": ".png",
                                  "image/webp": ".webp", "image/gif": ".gif", "image/avif": ".avif"}
                    if mime not in extensions:
                        continue
                    payload = bytearray()
                    for chunk in media_response.iter_content(65536):
                        payload.extend(chunk)
                        if len(payload) > 20 * 1024 * 1024:
                            break
                    if not payload or len(payload) > 20 * 1024 * 1024:
                        continue
                    filename = hashlib.sha256(target.encode()).hexdigest()[:24] + extensions[mime]
                    destination = media_dir / filename
                    destination.write_bytes(payload)
                    image["local_file"] = str(destination)
        records.append(record)
        queue.extend(u for u in record["links"] if u not in seen)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default=START)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--delay", type=float, default=3)
    parser.add_argument("--comment-selector", default=COMMENT_SELECTOR, help="CSS selector for original comment containers; inspect source markup first")
    parser.add_argument("--download-images", action="store_true", help="Save permitted image copies privately; never commit these automatically")
    parser.add_argument("--media-dir", type=Path, default=Path("data/media"))
    parser.add_argument("--output", type=Path, default=Path("data/index.json"))
    args = parser.parse_args()
    if not allowed_url(args.start) or not 1 <= args.limit <= 100 or not args.delay >= 3:
        parser.error("Use an archive URL, a limit of 1–100, and delay of at least 3 seconds.")
    records = run(args.start, args.limit, args.delay, args.comment_selector,
                  args.media_dir if args.download_images else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Indexed {len(records)} pages into {args.output}")


if __name__ == "__main__":
    main()
