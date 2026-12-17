"""Merge audited factual metadata into the public archive, preserving curated text.

Full third-party source comment bodies stay in data/private-publications.json.
This is an explicit local publishing preparation step; no network/commit.
"""
import json
import re
from pathlib import Path
from audit_archive import audit
from scrape import ROOT, DATA

# Transcriptions from the screenshots provided by the project owner, and
# paraphrases of the visible June 2022 discussion. Other rows are metadata.
SCREENSHOT_NOTES = {
    "81-aug24": {
        1: ("I think the small add of 1981 has cuneiform numbers in it. It's been ages since I last read about that numbering system, but some of the cuneiform in there are numerals. Will try to find a book about mesopotamic maths in the local math library and see if I can actually find out what the numbers are.", "User-supplied screenshot transcription"),
        2: ("The webmaster points readers toward references for Old Persian cuneiform but says they are of limited help.", "Paraphrase of supplied screenshot"),
        3: ("Carlos recognizes potential numerals, including four and a half sign, and wonders whether the text refers to a known tablet or uses a substitution cipher.", "Paraphrase of supplied screenshot"),
        4: ("The webmaster reports difficulty matching the symbols and suggests comparing early Babylonian or Assyrian writing.", "Paraphrase of supplied screenshot"),
    },
    "22-jun25": {
        1: ("Shaina suspects the fifth message contains a histology image and asks for another opinion.", "Paraphrase of supplied screenshot"),
        2: ("Tijm notes a phrase attributed to Lenin, the red lettering and the absence of the recurring smiley symbol on this page.", "Paraphrase of supplied screenshot"),
        3: ("The commenter identifies a possible source article for the cell image in message five.", "Paraphrase of supplied screenshot"),
        4: ("The globe-shaped illustration is identified as a Pacific RISA social network research map covering December 2012 to April 2013.", "Paraphrase of supplied screenshot"),
        5: ("The commenter responds to Shaina, affirming her interpretation of the image as histology.", "Paraphrase of supplied screenshot"),
        6: ("The commenter offers a translation of the foreign characters as a travel farewell and identifies a possible source for the network image.", "Paraphrase of supplied screenshot"),
    }
}


# Flags that are safe to publish. Values that could identify someone (IP lines) are reduced to a flag name.
PUBLIC_FLAGS = ("duplicate_of", "possible_merge", "implausible_date", "unparsed_date", "split_inside_pre",
                "date_written_before_name", "long_or_unusual_name", "empty_body", "contains_ip_address")


# Public labels preserve the first/last character and top-level domain only.
# The original address remains in the private raw HTML and parsed dataset.
EMAIL_LABEL = re.compile(r"([\w.+-]+)@([\w-]+(?:\.[\w-]+)*)(\.[a-z]{2,})", re.I)

def mask_email_label(value):
    if not isinstance(value, str):
        return value
    def mask(match):
        local = match.group(1)
        return local[0] + "****" + (local[-1] if len(local) > 1 else "") + "@****" + match.group(3)
    return EMAIL_LABEL.sub(mask, value)

def public_image_properties(m):
    allowed = ("src", "srcset", "alt", "title", "width", "height", "border", "align",
               "background", "usemap", "ismap", "loading", "sizes", "class", "id")
    attrs = {k:v for k,v in m["attrs"].items() if k in allowed}
    result = {**m, "attrs": attrs}
    if m.get("role") == "hidden":
        result.update(url=None, linked_url=None,
                      attrs={k:v for k,v in attrs.items() if k in ("width", "height", "border")})
    return result

def public_comment_fields(c):
    flags = []
    for f in c.get("flags", []):
        name = f.split(":", 1)[0]
        if name in PUBLIC_FLAGS:
            flags.append(name if name in ("possible_merge", "contains_ip_address") else f)
    return {"role": c.get("role"), "authorKind": c.get("author_kind"), "heading": mask_email_label(c.get("heading")),
            "isoDate": c.get("date"), "isReply": bool(c.get("is_reply")), "replyTo": mask_email_label(c.get("reply_to")),
            "words": c.get("words"), "reviewFlags": flags}


def public_audit(a):
    """The parser audit without the honeypot URLs (never published, so no crawler follows them)."""
    out = {k: v for k, v in a.items() if k != "hidden_elements"}
    out["hidden_elements"] = len(a.get("hidden_elements") or [])
    return out


def main():
    private, inv = audit()
    index_path = ROOT / "publications.json"
    data = json.loads(index_path.read_text())
    by_id = {p["id"]: p for p in private}
    audit_by_id = {p["id"]: p for p in inv}
    media_file = DATA / "new-media.json"
    media = json.loads(media_file.read_text()) if media_file.exists() else []
    for record in data["publications"]:
        pid = record["id"]
        p = by_id.get(pid)
        status = audit_by_id.get(pid, {})
        record["commentReviewStatus"] = status.get("status", "not_cached")
        record["commentReviewFlags"] = status.get("flags", [])
        if not p:
            continue
        safe = []
        for m in p["image_properties"]:
            safe.append(public_image_properties(m))
        record["imageProperties"] = safe
        record["sourceStatus"] = "retrieved"
        record["sourceCommentBlocks"] = len(p["comments"])
        record["sourceImages"] = list(dict.fromkeys(m["url"] for m in safe if m["role"] in ("publication", "comment") and m["url"]))
        record["sourceDocuments"] = p["documents"]
        record["sourceAudit"] = public_audit(p["audit"])
        record["evidence"] = "Publication HTML retrieved from the original source. Image metadata and comment sections were parsed from legacy HTML; boundaries are provisional."
        if not record.get("fullTranscript"):
            if record.get("summary", "").startswith(("Listed in", "Original page retrieved")):
                record["summary"] = f'{sum(m["role"] == "publication" for m in safe)} publication image references; {len(p["comments"])} detected discussion sections.'
            # Preserve earlier curated content if available; otherwise list source
            # authors/dates, not verbatim unlicensed third-party text.
            prior = record.get("comments", [])
            excerpts = [c for c in prior if "excerpt" in (c.get("kind") or "").lower()]
            used = set()
            record["comments"] = []
            for c in p["comments"]:
                text, kind = SCREENSHOT_NOTES.get(pid, {}).get(c["n"], ("Full text available in the local research archive.", "Source comment metadata; provisional boundary"))
                for i, old in enumerate(excerpts):
                    if i not in used and old.get("author") and c["author"] and old["author"].casefold() == c["author"].casefold():
                        text, kind = old["text"], old["kind"]
                        used.add(i)
                        break
                record["comments"].append({"number":c["n"], "author":mask_email_label(c["author"]) or "Unattributed", "date":c["date_raw"],"text":text,"kind":kind,"attachmentPositions":c.get("attachment_positions",[]),
                                           **public_comment_fields(c)})
        if record.get("fullTranscript") and len(record.get("comments",[])) == len(p["comments"]):
            for comment, source_comment in zip(record["comments"], p["comments"]):
                comment["attachmentPositions"] = source_comment.get("attachment_positions", [])
                comment.update(public_comment_fields(source_comment))
                comment["author"] = mask_email_label(comment.get("author"))
        cache = {x.get("sourceUrl"):x for x in record.get("images",[])}
        lookup = {m["url"]:m["role"] for m in safe}
        for item in media:
            if item["id"] != pid: continue
            x = {k:v for k,v in item.items() if k!="id"}
            x["role"] = lookup.get(x["sourceUrl"], "publication")
            x["caption"] = ("Discussion image " if x["role"]=="comment" else "Page image ") + str(next((m["position"] for m in safe if m["url"]==x["sourceUrl"]),1))
            cache[x["sourceUrl"]] = x
        for item in cache.values():
            item["role"] = lookup.get(item.get("sourceUrl"),item.get("role","publication"))
        record["images"] = list(cache.values())
    index_path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":"))+"\n")
    print("Public metadata updated; full source text remains private.")

if __name__=="__main__":
    main()
