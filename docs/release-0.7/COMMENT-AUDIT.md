# Comment and attachment audit (v0.7)

Audited on 2026-12-17 against the cached source HTML supplied by the project owner
(`data/raw/`, 128 publications plus the archive index). The original site could not be reached
from the development environment, so every finding below comes from those files.

## How the audit was done

1. **Coverage, automated (`mayday_notebook/verify_comments.py`).** Every visible word of every page is aligned
   against the parsed page text plus all parsed comments. Invisible content (`display:none`,
   `<!-- -->`) is excluded on both sides. A run of missing words whose letters appear contiguously in
   the parse is treated as a spacing artifact, for example `<b>V</b>alley` is "Valley" on screen.
2. **Boundaries, automated with an independent method.** A plain regular expression over the raw
   HTML (no HTML parser) finds every `<b>name</b> [date] <pre>` submission. Each one must start its own
   parsed comment.
3. **Attachment ownership, automated (`python -m mayday_research verify`).** For every link or image assigned
   to a comment, the owning comment's header, date or opening words must appear between the `<hr>`
   that opens that chunk of the raw HTML and the link itself.
4. **Manual review.** Every disagreement from steps 1–3 was opened in the raw HTML and compared with
   the parser output by hand, with the exceptions listed under "Not reviewed by hand".

## Results

| Measure | Before (v0.6) | After (v0.7) |
|---|---|---|
| Comment sections | 3,081 | 3,080 |
| Visible source words not captured | 359 of 331,209, mostly from one deletion bug (see below) | 5 of 331,106, all explained |
| Regex-detected submissions not starting a comment | not measured | 0 real (11 are the "Clues people have sent in" heading or inline emphasis, all checked) |
| Authors recovered from the form's `name=` field | 0 | 116 |
| Attachments with ownership confirmed automatically | not measured | 670 of 689 locatable (14 to review, 5 not found literally) |
| Honeypot links wrongly attached to the last comment | 13 pages | 0 |
| Submissions hidden in `<!-- -->` recovered privately | 0 | 4 blocks on 2 pages (+1 removed hate-site link recorded, not shown) |

The five uncaptured words: `vv` written after `</html>` on 89-may1 (stray characters outside the
document), and `92's` on 92-dec2 twice, where a link tag splits "5/1/92" from "'s". That second case is a
tokenisation artifact; the text is captured.

## Parser defects found and fixed

| Page(s) | Defect | Fix |
|---|---|---|
| 91-aug28 | A comment sentence containing "submit a clue" was deleted (the filter removed any line mentioning it) | Only whole navigation lines are removed (`NAV_LINE`) |
| 04-jun16, 92-may1 | A date written above or before the name was lost or became its own fake comment | The date is carried into the following header (`date_written_before_name` flag) |
| 16-mar23, 91-dec4, 05-dec7 | `<b>date</b> name`: the date became the author | Bold dates are dates; the name after them is the author |
| 91-jan16, 93-dec1 | "From **name**:" inside a list item was merged into the previous comment | The lead-in "From" is part of the header (`header_raw` keeps it) |
| 81-may1, 15-may1, 17-may1 | Sentence-long pseudonyms were treated as text, merging submissions | A bold run followed by a date and `<pre>` is a submission whatever its length (`long_or_unusual_name`) |
| 90-oct24, 06-may1, 92-jan22 | Bold initials and emphasis mid-sentence (`<b>V</b>alley`, `<b>C</b>ivil`) created fake authors "V", "C" | Bold inside a line is inline emphasis |
| 91-jan16 | "10/8/00 - <b>yeah, right</b> - …" made "yeah, right" an author | Emphasis inside a dated note stays text |
| 91-dec4 | Two submissions inside one `<pre>` | Split when a name/date line is followed by `clue:`/`Comments:` (`split_inside_pre`); a quoted old header is not split (Guy Swisek, 01.22.2025) |
| 88-may1 | "Name: Cythère 12/17/2011" submission-form lines merged | `NAME_FORM` lines always start a submission |
| 89-may1 | "IP: n.n.n.n" printed above a name hid the header | The IP line is stored privately (`ip_line`), never published |
| 00-sept20 | Broken tag debris `hr>` and a typo date `10/123/2019` hid a header | Debris kept in `header_raw`; the date is kept as written and flagged `unparsed_date` |
| 01-dec5, 02-may1, 03-may1 (+10 pages) | Invisible anti-spam honeypot text "sulky sulky" appended to the last comment; 1×1 honeypot image attached to it | Hidden elements are logged in the audit, never comment text; the image's role is `hidden` and it belongs to the page |
| 90-mar21 | The heading "What people have submited for this page" counted as a comment | Recognised as navigation |
| 99-may1 | `<a href="">` around constants counted as links to the page itself | Empty links are not attachments |
| 83-nov22 and 115 others | Name only in the trailing `name=` field of early submissions | Read as author, flagged `author_from_name_field` |

## Not defects: checked and left as they are

- **Zero-comment pages** 21-may01, 23-jun25, 25-may1, 26-may1, 26-dec6: confirmed by reading the raw HTML.
  These pages contain only images or a PDF link and the submission link. 21-may01's submission link points to
  `20-may01.html`, a typo in the source.
- **10 duplicates** (81-may1 #71, 87-sept14 #16, 88-apr4 #12, 89-may1 #16, 91-may1 #27, 97-dec3 #16, 02-dec4 #20,
  06-may1 #10, #17, 20-may1 #49): each text occurs twice in the source. These are real double posts, kept and
  flagged `duplicate_of:n`.
- **"Possible merge" flags inside comments** (83-nov22 #37, 85-may1 #41, 88-may1 #49, 92-may1 #28, 92-sep1 #17,
  99-may1 #66, 01-may1 #16, 03-dec3 #4, 06-dec6 #14, #23, 17-may1 #5, 20-may1 #40, 20-jun23 #13): each is a
  commenter quoting a date or someone else's header ("I agree with Juls on her post of 04.18.2005").
  The boundaries are correct.
- **Regression pages named in the specification:** 81-aug24 (43 sections; Carlos/Webmaster exchange and inline
  Webmaster replies correct), 83-nov22 (54 sections, matching the supplied transcript), 22-jun25 (6 sections,
  all dated). These are pinned by tests in `mayday_notebook/test_layouts.py`.

## Hidden content found in the source

| Page | What | Handling |
|---|---|---|
| 04-may1 | A submission by Laura (03.14.2005) and a reply by bhance, inside an HTML comment opened by the webmaster ("wtf. I get offended by websites waaaaahhhhhh") | Parsed into `hidden_comments` (private). The public site shows only a count. |
| 91-dec4 | A Webmaster note on JSPEPPER's Hebrew translation, commented out | As above |
| 06-may1 | A link to an antisemitic website, commented out by the webmaster | Recorded as an HTML comment in the private audit only; never shown, linked or fetched |
| index.html | A commented-out entry: "NEW: letter020800/thepage.gif UNKNOWN" | Listed for research in `data/audit-report.md` |
| 13 pages | `<!-- see notes about PH-->` and three invisible links to `/mayday/stick/reachcircuit.php` | An anti-spam (Project Honey Pot style) trap, **not puzzle content**. Never fetched; the URL is withheld from the public export. Crawlers must not follow it. |

## Pages linked from inside the archive but missing from the index

`audit_archive.py` writes the full list to `data/unlisted-pages.json` and `data/audit-report.md`. Examples include
`26-feb8-encouragement.html` (linked from 25-dec7 and 26-may1), `26-jun22.html`, `81-may2.html`, `92-dec1.html`,
`freaks174.html`, `letter.html`, `pcard.html`, `map.html`, `wedding_in_cana.html` and `delivery11182003.html`. None of
these was fetched (no network access); they are candidates for the next crawl.

## Not reviewed by hand

- **The 14 remaining attachment-ownership disagreements** in `data/attachment-verification.json`. Five were
  opened by hand (85-may1 #7, 99-dec1 #8, 00-sept20 #18, and the two e-mail links on 89-feb8/90-may1) and the
  parser was right each time; these are comments without a header, which the checker cannot anchor. The other 9
  are listed for review.
- **3,080 comment bodies were not each read in full.** Completeness is established by the coverage check
  (every visible word accounted for) and boundaries by the independent regex check. Comments the tools flag
  (83 in the public review dashboard) are the ones to read first.
- **Author/heading classification** is heuristic. "Mathematical constants" (99-may1) is still classed as a
  name because it looks like one (two capitalised words). Reviewers can correct these in the private archive.
