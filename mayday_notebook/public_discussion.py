"""Build bounded discussion previews from private cache; never export full comment bodies."""
import json
import re
from pathlib import Path
from collections import defaultdict
ROOT=Path(__file__).resolve().parent.parent
PRIVATE=ROOT/"data/private-publications.json"
PUBLIC=ROOT/"research/comment-public.json"
EMAIL=re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",re.I)
IP=re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
URL=re.compile(r"(?:https?://|www\.)\S+",re.I)
PHONE=re.compile(r"\b(?:\+?\d[ .()-]*){8,}\d\b")
def excerpt(text):
    text=EMAIL.sub("[email removed]",text)
    text=IP.sub("[address removed]",text)
    text=URL.sub("[link]",text)
    text=PHONE.sub("[number removed]",text)
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    lines=[x for x in lines if not re.match(r"^(?:name\s*[:=]|ip\s*[:=]|email\s*[:=]|date\s*[:=])",x,re.I)]
    text=" ".join(lines)
    text=re.sub(r"^(?:clue|comments?)\s*[:=]\s*","",text,flags=re.I)
    words=text.split()
    if not words:return ""
    phrase=" ".join(words[:10])[:110].rstrip()
    return phrase+("…" if len(words)>10 or len(phrase)<len(" ".join(words[:10])) else "")
def build():
    source={p["id"]:p for p in json.loads(PRIVATE.read_text())}
    pub=json.loads((ROOT/"publications.json").read_text())["publications"]
    research=json.loads((ROOT/"research/research-public.json").read_text())
    ents={e["id"]:e["name"] for e in research["entities"]}
    topics=defaultdict(list)
    for m in research["mentions"]:
        key=(m["p"],m.get("c"));name=ents.get(m["e"])
        if m.get("src")=="comment" and name and name not in topics[key] and len(topics[key])<6:
            topics[key].append(name)
    out={}
    for p in pub:
        raw=source[p["id"]]["comments"]
        assert len(raw)==len(p["comments"])
        entries={}
        for c,meta in zip(raw,p["comments"]):
            assert c["n"]==meta["number"]
            if not meta.get("kind","").startswith("Source comment metadata"):continue
            terms=[x for x in topics[(p["id"],c["n"])] if not EMAIL.search(x) and not IP.search(x)]
            preview=excerpt(c["text"])
            entries[str(c["n"]) ]={"excerpt":preview,"topics":terms,"words":c.get("words",0)}
        if entries:out[p["id"]]=entries
    PUBLIC.write_text(json.dumps(out,ensure_ascii=False,separators=(",",":"))+"\n")
    print(sum(map(len,out.values())),"bounded public comment previews")
if __name__=="__main__":build()
