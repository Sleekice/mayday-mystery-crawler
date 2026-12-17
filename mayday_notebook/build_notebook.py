"""Generates mayday_study.ipynb. Edit the cells here or just edit the notebook directly."""
import nbformat as nbf
from pathlib import Path

md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
cells = [
md("""# Mayday Mystery study notebook

Data comes from `scrape.py`, which writes `data/mayday.sqlite`. Your own notes live in
`data/notes.sqlite`, a separate file, so re-scraping never wipes them.

Run the scraper first (from the repo root):
```
pip install -r mayday_notebook/requirements.txt
python mayday_notebook/scrape.py
```"""),
code("""import sqlite3, re, textwrap
from collections import Counter
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

DATA = Path('data') if Path('data/mayday.sqlite').exists() else Path('../data')
db = sqlite3.connect(DATA / 'mayday.sqlite')
pages = pd.read_sql('select * from pages', db, parse_dates=['date'])
comments = pd.read_sql('select * from comments', db, parse_dates=['date'])
refs = pd.read_sql('select * from refs', db)
pd.set_option('display.max_colwidth', 120)
print(f"{len(pages)} publications, {pages.n_comments.notna().sum()} fetched, {len(comments)} comments, "
      f"{comments.author.nunique()} distinct commenters")"""),

md("## 1. Is the scrape complete?\nPages that weren't fetched, or where the parser found fewer comments than header-looking lines. Open those in `data/raw/` to see what's going on."),
code("""pages.loc[pages.parse_warning.notna(), ['id', 'label', 'n_comments', 'parse_warning']]"""),

md("## 2. Reading a publication\n`show('83-nov22')` prints the page text, image links and every comment in order."),
code("""def show(page_id, width=100, max_comments=None):
    p = pages.set_index('id').loc[page_id]
    print(f"== {page_id}  ({p.label})  updated {p.updated}\\n{p.url}\\n")
    if isinstance(p.body_text, str) and p.body_text:
        print(textwrap.fill(p.body_text, width), '\\n')
    for (u,) in db.execute('select url from images where page_id=? order by n', (page_id,)):
        print('  image:', u)
    cs = comments[comments.page_id == page_id].sort_values('n')
    for c in cs.head(max_comments).itertuples():
        print(f"\\n--- #{c.n} {c.author or '(no name)'}  {c.date_raw or ''}")
        for para in str(c.text).split('\\n'):
            print(textwrap.fill(para, width) if para.strip() else '')

show(pages.dropna(subset=['n_comments']).iloc[0].id, max_comments=5)"""),

md("## 3. Search every comment\nSQLite full-text search: supports `\"exact phrase\"`, `luther OR calvin`, `prefix*`, `NEAR(a b, 10)`."),
code("""def search(q, limit=50):
    return pd.read_sql(
        "select page_id, n, author, snippet(comments_fts, 3, '[', ']', ' … ', 18) as hit "
        "from comments_fts where comments_fts match ? order by rank limit ?", db, params=(q, limit))

search('luther')"""),

md("## 4. The shape of the archive"),
code("""fig, ax = plt.subplots(1, 2, figsize=(14, 4))
pages.dropna(subset=['date']).groupby(pages.date.dt.year).size().plot.bar(ax=ax[0], title='Publications per year')
(pages.dropna(subset=['date', 'n_comments']).set_index('date').n_comments
      .plot(ax=ax[1], style='o', title='Comments per publication'))
plt.tight_layout()
pages.sort_values('n_comments', ascending=False)[['id', 'label', 'n_comments']].head(10)"""),

md("## 5. Who comments, and when\nComment dates are what commenters typed, so expect some gaps and typos."),
code("""top = (comments.dropna(subset=['author'])
        .assign(author=lambda d: d.author.str.strip().str.lower())
        .groupby('author')
        .agg(comments=('n', 'size'), pages=('page_id', 'nunique'),
             first=('date', 'min'), last=('date', 'max'), words=('words', 'sum'))
        .sort_values('comments', ascending=False))
top.head(20)"""),
code("""comments.dropna(subset=['date']).groupby(comments.date.dt.year).size().plot.bar(
    figsize=(12, 3), title='Comments by year written')"""),

md("## 6. Which publications point at each other\nBuilt from dates written in comments (\"May 1, 1982\") and page ids (\"83-nov22\")."),
code("""most_cited = refs.groupby('dst_page').size().sort_values(ascending=False).rename('mentions')
pairs = refs.groupby(['src_page', 'dst_page']).size().sort_values(ascending=False).rename('times')
display(most_cited.head(15).to_frame())
pairs.head(20).to_frame()"""),
code("""# Optional network view: pip install networkx
try:
    import networkx as nx
    G = nx.DiGraph()
    for (s, d), w in pairs.items():
        G.add_edge(s, d, weight=w)
    plt.figure(figsize=(12, 12))
    pos = nx.spring_layout(G, k=0.6, seed=1)
    nx.draw_networkx(G, pos, node_size=[80 + 40 * G.in_degree(n) for n in G], font_size=7,
                     edge_color='#999', arrowsize=6)
    plt.axis('off')
except ImportError:
    print('pip install networkx for the graph view')"""),

md("## 7. Distinctive words per publication\nWords that show up a lot in one page's comments compared with the whole archive. A fast way to see what readers latched onto."),
code("""STOP = set('the a an and or of to in is it that this for on with as be are was were i you he she they we at by from not but have has had his her their its if so what which who there my me your can will would could just about also one all any more some no do does did than then them these those into out up only like very much may'.split())
tok = lambda s: [w for w in re.findall(r"[a-z][a-z'-]{2,}", str(s).lower()) if w not in STOP]
corpus = Counter(w for t in comments.text for w in set(tok(t)))
N = len(comments)

def distinctive(page_id, k=20):
    c = Counter(w for t in comments[comments.page_id == page_id].text for w in tok(t))
    import math
    score = {w: n * math.log(N / (1 + corpus[w])) for w, n in c.items() if n >= 2}
    return sorted(score, key=score.get, reverse=True)[:k]

for pid in pages.sort_values('n_comments', ascending=False).id.head(5):
    print(pid, ':', ', '.join(distinctive(pid)))"""),

md("## 8. Your notes\nStored in `data/notes.sqlite`. Tag them however you like (`symbol`, `hypothesis`, `translation`…)."),
code("""notes_db = sqlite3.connect(DATA / 'notes.sqlite')
notes_db.execute('''create table if not exists notes (id integer primary key, created text default current_timestamp,
                    page_id text, comment_n integer, tags text, note text)''')

def note(page_id, text, tags='', comment_n=None):
    notes_db.execute('insert into notes (page_id, comment_n, tags, note) values (?,?,?,?)',
                     (page_id, comment_n, tags, text))
    notes_db.commit()

def notes(page_id=None, tag=None):
    q, args = 'select * from notes where 1=1', []
    if page_id: q += ' and page_id=?'; args.append(page_id)
    if tag: q += ' and tags like ?'; args.append(f'%{tag}%')
    return pd.read_sql(q + ' order by created', notes_db, params=args)

# note('81-may1', 'Chinese characters read "Long live Chairman Mao"', tags='translation')
notes()"""),
]
nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
out = Path(__file__).with_name("mayday_study.ipynb")
nbf.write(nb, out)
print("wrote", out)
