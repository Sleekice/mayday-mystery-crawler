"""Independent check of comment extraction against the raw HTML.

It doesn't reuse the parser's logic for deciding what a comment is. Instead it asks:

1. Coverage: does every word of visible page text end up in the page body or in
   some comment? Anything missing is listed with its context (dropped content).
2. Boundaries: does any comment contain an <hr>-separated chunk boundary, or a
   line that looks like another comment's header? (possible merge)
   Is any comment tiny, or does it have an author that isn't a name? (possible split)
3. Duplicates: identical comment text appearing twice on a page.

    python mayday_notebook/verify_comments.py            # all cached pages
    python mayday_notebook/verify_comments.py 81-aug24   # some pages, with detail

Writes data/comment-verification.json and prints a summary.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
from collections import Counter

from bs4 import BeautifulSoup, Comment as HtmlComment

from scrape import RAW, DATA, parse_index, parse_page, decode, HEADER

WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)?", re.UNICODE)
NOT_NAMES = {"ok", "note", "update", "clue", "comments", "comment", "ps", "p.s", "re", "nb", "edit",
             "added", "correction", "hint", "answer", "question", "yes", "no", "see", "also"}
NAV_TEXT = re.compile(r"(?:click\s+here\s+to\s+)?submit\s+a\s+clue(?:\s+for\s+this\s+page)?|clues\s+people\s+have\s+sent\s+in(?:\s+for\s+this\s+page)?|what\s+people\s+have\s+submit+ed\s+for\s+this\s+page", re.I)


def visible_words(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "title", "head", "map"]):
        t.decompose()
    for c in soup.find_all(string=lambda s: isinstance(s, HtmlComment)):
        c.extract()
    for t in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        t.decompose()     # invisible to readers
    text = NAV_TEXT.sub(" ", soup.get_text(" "))
    return [w.lower() for w in WORD.findall(text)]


def parsed_words(page) -> list[str]:
    parts = [page.body_text or ""]
    for c in page.comments:
        header = c.get("header_raw") or " ".join(x for x in (c["author"], c.get("heading")) if x)
        if c.get("ip_line"):
            parts.append(c["ip_line"])
        if "date_written_before_name" in (c.get("flags") or []):
            parts += [c["date_raw"] or "", header, c["text"]]
        else:
            parts += [header, c["date_raw"] or "", c["text"]]
    return [w.lower() for w in WORD.findall(NAV_TEXT.sub(" ", " ".join(parts)))]


def coverage(src: list[str], got: list[str]):
    """Runs of source words absent from the parse, as (position, missing words, context).
    A run whose letters appear contiguously in the parse is a spacing artifact
    ("<b>V</b>alley" is "Valley" on screen) and is not reported."""
    glued = "".join(got)
    missing = []
    sm = difflib.SequenceMatcher(None, src, got, autojunk=False)
    for tag, i1, i2, _, _ in sm.get_opcodes():
        if tag in ("delete", "replace"):
            words = src[i1:i2]
            if "".join(words) in glued:
                continue
            missing.append((i1, words, " ".join(src[max(0, i1 - 6):i2 + 6])))
    return missing


def check_page(pid, url, html):
    page = parse_page(pid, url, html)
    issues = []
    src, got = visible_words(html), parsed_words(page)
    miss = coverage(src, got)
    lost = sum(len(words) for _, words, _ in miss)
    for pos, words, ctx in miss[:20]:
        issues.append({"type": "dropped_text", "word_index": pos, "missing": " ".join(words), "context": ctx})
    seen = {}
    for c in page.comments:
        t, a = c["text"], (c["author"] or "").strip()
        lines = t.split("\n")
        for ln in lines[1:]:
            if HEADER.match(ln) and len(ln.strip()) < 60 and not ln.strip().startswith((">", "-", "*")):
                issues.append({"type": "possible_merge", "comment": c["n"], "line": ln.strip()})
                break
        if a and (a.lower().strip(" .:") in NOT_NAMES or len(a) > 45 or re.fullmatch(r"[\d\W]+", a)):
            issues.append({"type": "suspicious_author", "comment": c["n"], "author": a})
        if len(t.split()) <= 2 and not a.lower().startswith("webmaster"):
            issues.append({"type": "tiny_comment", "comment": c["n"], "text": t[:80], "author": a})
        key = re.sub(r"\s+", " ", t.strip().lower())
        if len(key) > 30:
            if key in seen:
                issues.append({"type": "duplicate", "comment": c["n"], "same_as": seen[key]})
            seen[key] = c["n"]
    return page, {"id": pid, "comments": len(page.comments), "source_words": len(src),
                  "parsed_words": len(got), "words_not_captured": lost, "issues": issues}


def main(argv):
    index = parse_index(decode((RAW / "index.html").read_bytes()))
    only = set(argv)
    report = []
    for rec in index:
        if only and rec["id"] not in only:
            continue
        path = RAW / f"{rec['id']}.html"
        if not path.exists():
            report.append({"id": rec["id"], "status": "not_cached"})
            continue
        _, r = check_page(rec["id"], rec["url"], decode(path.read_bytes()))
        report.append(r)
        if only:
            print(json.dumps(r, indent=1, ensure_ascii=False))
    DATA.mkdir(exist_ok=True)
    (DATA / "comment-verification.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    types = Counter(i["type"] for r in report for i in r.get("issues", []))
    lost = sum(r.get("words_not_captured", 0) for r in report)
    total = sum(r.get("source_words", 0) for r in report)
    print(f"{len(report)} pages; {sum(r.get('comments', 0) for r in report)} comments; "
          f"{lost} of {total} source words not captured ({100 * lost / max(total, 1):.3f}%)")
    print("issues:", dict(types))
    worst = sorted(report, key=lambda r: -r.get("words_not_captured", 0))[:10]
    print("most uncaptured words:", [(r["id"], r.get("words_not_captured")) for r in worst if r.get("words_not_captured")])


if __name__ == "__main__":
    main(sys.argv[1:])
