"""Review cached source HTML without making any network requests.

Writes a private complete dataset and a public-safe inventory, with no source
comment bodies included in the inventory. Run after scrape.py or while its cache
is filling. Not all heuristic section counts are verified human comment counts.
"""
import json
import csv
from dataclasses import asdict
from pathlib import Path
from scrape import RAW, DATA, INDEX, parse_index, parse_page, decode


def audit():
    index = parse_index(decode((RAW / "index.html").read_bytes()))
    private, inventory = [], []
    for record in index:
        pid = record["id"]
        path = RAW / (pid + ".html")
        if not path.exists():
            inventory.append({"id": pid, "url": record["url"], "status": "not_cached"})
            continue
        try:
            page = parse_page(pid, record["url"], decode(path.read_bytes()))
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
        inventory.append({"id": pid, "url": record["url"], "status": "parsed",
                          "comments_detected": len(page.comments), "image_properties": page.image_properties,
                          "documents": page.documents, "audit": page.audit, "flags": flags})
    DATA.mkdir(exist_ok=True)
    (DATA / "private-publications.json").write_text(json.dumps(private, ensure_ascii=False), encoding="utf-8")
    (DATA / "source-audit.json").write_text(json.dumps(inventory, ensure_ascii=False, indent=2), encoding="utf-8")
    with (DATA / "comment-review.csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["id", "url", "status", "comments_detected", "comment_marker", "flags"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in inventory:
            writer.writerow({"id":row["id"], "url":row["url"], "status":row["status"],
                             "comments_detected":row.get("comments_detected"),
                             "comment_marker":row.get("audit",{}).get("comment_marker"),
                             "flags":";".join(row.get("flags",[]))})
    print(f"{len(private)}/{len(index)} pages parsed; {sum(len(p['comments']) for p in private)} comment sections detected.")
    print("Private full-text dataset: data/private-publications.json; review inventory: data/source-audit.json")
    return private, inventory


if __name__ == "__main__":
    audit()
