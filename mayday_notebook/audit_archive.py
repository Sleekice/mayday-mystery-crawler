"""Review cached source HTML without making any network requests.

Writes a private complete dataset and a public-safe inventory, with no source
comment bodies included in the inventory. Run after scrape.py or while its cache
is filling. Not all heuristic section counts are verified human comment counts.
"""
import json
import csv
from dataclasses import asdict
from pathlib import Path
import re
from scrape import RAW, DATA, INDEX, parse_index, parse_page, decode
import verify_comments


def unlisted_links(index, html_by_id):
    """Internal .html pages linked from publications or the index that the index doesn't list."""
    ids = {r["id"] for r in index}
    found = {}
    for pid, html in html_by_id.items():
        for href in re.findall(r'(?:href|HREF)\s*=\s*"?([^"\s>]+\.html)', html):
            name = href.rsplit("/", 1)[-1][:-5]
            internal = not href.startswith("http") or "maydaymystery.org" in href or "azstarnet.com/~bhance" in href
            if internal and name not in ids and name != "index":
                found.setdefault(href, set()).add(pid)
    return {k: sorted(v) for k, v in sorted(found.items())}


def audit():
    index_html = decode((RAW / "index.html").read_bytes())
    index = parse_index(index_html)
    private, inventory = [], []
    html_by_id = {"index": index_html}
    for record in index:
        pid = record["id"]
        path = RAW / (pid + ".html")
        if not path.exists():
            inventory.append({"id": pid, "url": record["url"], "status": "not_cached"})
            continue
        try:
            html = decode(path.read_bytes())
            html_by_id[pid] = html
            page = parse_page(pid, record["url"], html)
            _, check = verify_comments.check_page(pid, record["url"], html)
        except Exception as e:
            inventory.append({"id": pid, "url": record["url"], "status": "parse_failed", "reason": type(e).__name__})
            continue
        private.append(asdict(page))
        flags = []
        if page.audit["pre_tags"] and not page.audit["comment_marker"]:
            flags.append("preformatted_content_without_comment_marker")
        if page.audit["header_candidates"] > len(page.comments):
            flags.append("possible_merged_comments")
        if page.audit["unattributed"]:
            flags.append("unattributed_sections")
        if page.audit.get("unassigned_comment_images"):
            flags.append("unassigned_comment_images")
        if not page.comments:
            flags.append("zero_comments_review")
        if not any(m["role"] == "publication" for m in page.image_properties):
            flags.append("no_publication_img_tag")
        if page.hidden_comments:
            flags.append("hidden_submissions_in_source")
        if check["words_not_captured"]:
            flags.append("uncaptured_text")
        if any(c["flags"] for c in page.comments):
            flags.append("comments_flagged_for_review")
        inventory.append({"id": pid, "url": record["url"], "status": "parsed",
                          "comments_detected": len(page.comments), "image_properties": page.image_properties,
                          "documents": page.documents, "audit": page.audit, "flags": flags,
                          "verification": {"source_words": check["source_words"],
                                           "words_not_captured": check["words_not_captured"],
                                           "issues": check["issues"]},
                          "counts": _counts(page)})
    DATA.mkdir(exist_ok=True)
    unlisted = unlisted_links(index, html_by_id)
    (DATA / "unlisted-pages.json").write_text(json.dumps(unlisted, indent=1), encoding="utf-8")
    _markdown_report(inventory, unlisted)
    (DATA / "private-publications.json").write_text(json.dumps(private, ensure_ascii=False), encoding="utf-8")
    (DATA / "source-audit.json").write_text(json.dumps(inventory, ensure_ascii=False, indent=2), encoding="utf-8")
    with (DATA / "comment-review.csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["id", "url", "status", "comments_detected", "comment_marker", "flags",
                  "webmaster", "replies", "undated", "unattributed", "headings", "flagged_comments",
                  "hidden_submissions", "words_not_captured"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in inventory:
            writer.writerow({"id":row["id"], "url":row["url"], "status":row["status"],
                             "comments_detected":row.get("comments_detected"),
                             "comment_marker":row.get("audit",{}).get("comment_marker"),
                             "flags":";".join(row.get("flags",[])),
                             **{k: row.get("counts", {}).get(k) for k in fields[6:13]},
                             "words_not_captured": row.get("verification", {}).get("words_not_captured")})
    print(f"{len(private)}/{len(index)} pages parsed; {sum(len(p['comments']) for p in private)} comment sections detected.")
    print("Private full-text dataset: data/private-publications.json; review inventory: data/source-audit.json")
    return private, inventory


def _counts(page):
    cs = page.comments
    return {"webmaster": sum(c["role"] == "webmaster" for c in cs), "replies": sum(bool(c["is_reply"]) for c in cs),
            "undated": sum(not c["date"] for c in cs), "unattributed": sum(not c["author"] for c in cs),
            "headings": sum(c["author_kind"] == "heading" for c in cs), "flagged_comments": sum(bool(c["flags"]) for c in cs),
            "hidden_submissions": len(page.hidden_comments)}


def _markdown_report(inventory, unlisted):
    rows = [r for r in inventory if r["status"] == "parsed"]
    total = sum(r["comments_detected"] for r in rows)
    lines = ["# Comment extraction audit", "",
             f"{len(inventory)} publications in the index; {len(rows)} parsed; {total} comment sections.",
             "", "Counts are machine-derived. `words_not_captured` compares every visible source word with the parse.", "",
             "| page | comments | webmaster | replies | undated | no author | flagged | hidden | uncaptured words | flags |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in inventory:
        if r["status"] != "parsed":
            lines.append(f"| {r['id']} | - | | | | | | | | {r['status']} |")
            continue
        c = r["counts"]
        lines.append(f"| {r['id']} | {r['comments_detected']} | {c['webmaster']} | {c['replies']} | {c['undated']} | "
                     f"{c['unattributed']} | {c['flagged_comments']} | {c['hidden_submissions']} | "
                     f"{r['verification']['words_not_captured']} | {', '.join(r['flags'])} |")
    lines += ["", "## Pages linked from the archive but missing from the index", ""]
    lines += [f"- `{k}` (linked from {', '.join(v)})" for k, v in unlisted.items()]
    (DATA / "audit-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    audit()
