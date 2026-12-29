"""Our narrator places against an independent reading of the same text (``scripts/llm_finder/reader.py``), by where the words stand.

    python -m icm.build.reader_diff [--models A,B] [--part pilot] [--table NAME]     external/icm/reader/reader.sqlite: table ``diff`` (``--table``) + the report

A program that compares the places with the names its own parser sees cannot find what the parser is blind to (identify 59). Here somebody else read the text.
Both lists are laid on the normalised words; one row per finding:

    agree     a name of the reader stands on a place of ours, or is a place's name written elsewhere in the text
    missing   a name of the reader where no place of ours stands (``n``: how many readers list it)
    dropped   … but one we threw away as wording (tier ``frag``)
    cut       one place of ours holds two names of the reader
    extra     a named place of ours in the part the readers saw that none of them lists
    after     a relative («أبيه») directly after a missing name: his person is suspect
    gap       no reader needed: words between two places that no place covers and that are more than wording of transmission and honorifics

The place of a book's author (0), of a cited book (490-499) and persons put in by hand are not looked for in ``extra``. Nothing here changes the narrators.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import time
from multiprocessing import Pool
from typing import Dict, List, Optional, Sequence, Tuple

from .. import config, identity, names, sanad_parse
from ..fill import akey, alike, find, keys_of, lay, same_man, words
from ..text import norm

DB = os.path.join(os.path.dirname(config.NAMES_DB), "reader", "reader.sqlite")
SHOWN = 420                                                             # letters of the text the readers saw (reader.MATN)
_IMAM_HEAD = {norm(x) for x in ("الإمام", "مولانا", "سيدنا", "السيد", "الشيخ", "أمير", "المؤمنين")}
_NOT_ASKED = {norm(x) for x in ("رجل", "أبيه", "أبي", "جده", "عمه", "أخيه", "أمه", "جدته", "النبي", "رسول الله", "عنه", "بعض أصحابنا", "بعض أصحابه", "عدة من أصحابنا", "آبائه", "محمد رسول الله", "الله", "جبرئيل", "جبريل")}
_LINK = sanad_parse.TRANSMIT | sanad_parse.HONORIFIC | {norm(x) for x in ("و", "ف", "ثم", "ح", "الله", "عنه", "عنهما", "عنها", "السلام", "وآله", "آله", "وسلم", "قال", "أنه", "أن", "ان", "بن", "به", "له", "لي", "لنا", "في", "من", "كتاب",
                "كتابه", "إلى", "على", "هذا", "وبهذا", "بهذا", "الإسناد", "بإسناده", "رفعه", "جميعا", "كلهم", "كلاهما", "قالا", "قالوا", "يقول", "عليه", "تعالى", "عنهم", "أجمعين", "الصلاة", "وعلى", "أيضا", "وغيره", "غيره",
                "وعن", "مثله", "نحوه", "يعني", "هو", "وهو", "ابن", "إجازة", "قراءة", "سنة", "حديث", "الحديث", "رواية", "روى", "وروى", "روي", "وروي", "رواه", "مرفوعا", "مرسلا", "يرفعه", "معنعنا", "المتقدم", "السابق", "يا")}


def holds_a_name(t: Sequence[str]) -> Optional[str]:
    """The longest run of words that the databases write as a person's name (two words and more), or a usual single name after a word of transmission."""
    for n in range(min(7, len(t)), 1, -1):
        for a in range(len(t) - n + 1):
            w = list(t[a:a + n])
            for v in (w, [w[0][1:]] + w[1:] if w[0][:1] in "وف" and len(w[0]) > 3 else None):
                if v and v[0] not in _LINK and v[-1] not in ("بن", "ابو", "عبد") and not v[0] in sanad_parse.NON_NAME and names.is_written(names.written_key(" ".join(v))) and not identity.not_a_narrator(" ".join(v)):
                    return " ".join(v)
    for a in range(1, len(t)):
        if t[a - 1] in _TOLD and names.is_usual(names.written_key(t[a])) and t[a] not in _LINK:
            return t[a]
    return None


_TOLD = {norm(x) for x in ("عن", "حدثنا", "حدثني", "أخبرنا", "أخبرني", "ثنا", "أنبأنا", "سمعت", "سمع")}


_SAYS = {norm(x) for x in ("قال", "قالت", "يقول", "تقول", "وقال", "وقالت", "فقال", "روى", "وروى", "رواه", "ورواه", "حديث", "رواية", "طريق", "سألت", "سمعت", "أن", "لأبي")}


def strength(toks: Sequence[str], a: int, n_sanad: int) -> str:
    """Where a reader's name stands, as a mark before it: ``S:`` in the isnad column behind a word of transmission (or «و»), ``s:`` elsewhere in the isnad, ``T:`` in the text
    behind «عن / حدثنا / سمعت …», ``t:`` in the text behind «قال …» or as its first word, ``-:`` anywhere else in the text (mostly people of the story)."""
    b = toks[a - 1] if a else ""
    told = b in _TOLD or b[1:] in _TOLD and b[:1] in "وف"
    if a < n_sanad:
        return "S:" if told or b == "و" or toks[a][:1] == "و" else "s:"
    return "T:" if told else "t:" if b in _SAYS or a == n_sanad else "-:"


def compare(sanad: str, matn: str, places: Sequence[tuple], reads: Dict[str, List[str]]) -> List[tuple]:
    """[(kind, name, a, b, n readers, words before, place after)]. ``places``: (i, role, kind, name, tier, pid) in the chain's order (all chains of the hadith)."""
    st = keys_of(sanad, "")
    keys = toks = keys_of(sanad, matn)
    seen_to = len(st) + len(keys_of("", sanad_parse._OPEN_TAGS.sub(" ", (matn or "")[:1500])[:SHOWN]))
    pl = [p for p in places if p[1] == "narrator"]
    at = lay(keys, [words(p[3]) for p in pl])
    pk = [" ".join(words(p[3])) for p in pl]
    col = [" ".join(words(p[3])) for p in places if p[1] != "narrator"]
    out: List[tuple] = []
    good = [j for j, p in enumerate(pl) if p[4] != "frag"]
    found: Dict[tuple, dict] = {}                                          # (a, b) of a reader's name -> who lists it
    for m, ns in reads.items():
        ws = [w for w in (words(n) for n in ns) if w and not (len(w) > 14)]
        for w, s in zip(ws, lay(keys, ws)):
            if s is None or " ".join(w) in _NA or sanad_parse._starts_with(w, sanad_parse.PROPHET):
                continue
            h = next((x for x in found if x[0] < s[1] and s[0] < x[1]), None)   # (the other reader's borders: the same man)
            d = found.setdefault(h or s, dict(who=set(), w=w))
            d["who"].add(m)
            if len(w) > len(d["w"]):
                d["w"] = w
    hit: Dict[int, set] = collections.defaultdict(set)
    for s, d in sorted(found.items()):
        k = " ".join(d["w"])
        on = [j for j in good if at[j] and at[j][0] < s[1] and s[0] < at[j][1]]
        if not on:
            on = [j for j in good if alike(pk[j], k)] or [j for j in good if at[j] is None and same_man(pk[j], k)]
            if on:
                out.append(("agree", k, *s, len(d["who"]), "", ""))
                for j in on:
                    hit[j].add(None)
                continue
            dropped = [j for j in range(len(pl)) if pl[j][4] == "frag" and at[j] and at[j][0] < s[1] and s[0] < at[j][1]]
            if any(alike(c, k) for c in col):
                continue                                                   # (the book's own author, named in the isnad)
            nxt = min((j for j in good if at[j] and at[j][0] >= s[1]), key=lambda j: at[j][0], default=None)
            k = strength(toks, s[0], len(st)) + k
            out.append(("dropped" if dropped else "missing", k, *s, len(d["who"]), " ".join(toks[max(0, s[0] - 3):s[0]]), f"{pl[nxt][0]}:{pl[nxt][3]}" if nxt is not None else ""))
            if nxt is not None and pl[nxt][2] == "relative" and not any(at[j] and s[1] <= at[j][0] < at[nxt][0] for j in good if j != nxt):
                out.append(("after", pl[nxt][3], *at[nxt], len(d["who"]), k, str(pl[nxt][5] or "")))
            continue
        out.append(("agree", k, *s, len(d["who"]), "", ""))
        for j in on:
            hit[j].add(s)
    for j in good:
        real = [s for s in hit[j] if s]
        if len(real) > 1 and pl[j][2] == "name":
            out.append(("cut", pl[j][3], *at[j], len(real), " | ".join(" ".join(toks[a:b]) for a, b in sorted(real)), ""))
        if reads and j not in hit and pl[j][2] == "name" and pl[j][4] != "anon" and at[j] and at[j][1] <= seen_to and not 490 <= pl[j][0] < 500:
            out.append(("extra", pl[j][3], *at[j], len(reads), " ".join(toks[max(0, at[j][0] - 3):at[j][0]]), pl[j][4]))
    line = sorted({at[j]: j for j in range(len(pl)) if at[j] and at[j][1] <= len(st)}.items())
    lost = [j for j in good if at[j] is None]                              # (places the source writes otherwise than the text: «حمدان بن سليمان» for «أحمد بن سليمان»)
    for (x, jx), (y, jy) in zip(line, line[1:]):                           # (inside the isnad only; the text's own words are no gap)
        rest = [t for t in toks[x[1]:y[0]] if t not in _LINK and not (t[:1] in "وف" and t[1:] in _LINK) and not re.search(r"\d", t)]
        if len(rest) < 1 or any(jx < j < jy for j in lost):
            continue
        name = holds_a_name(toks[x[1]:y[0]])
        w = (name or "").split()
        if w and (w[0] in sanad_parse.RELATIVES and not sanad_parse.is_transmit(None, toks[y[0] - 1]) or sanad_parse._starts_with(w, sanad_parse.PROPHET) or set(w) & sanad_parse.HONORIFIC):
            continue                                                       # («عن جده علي بن الحسين»: he is the grandfather; the Prophet is never a place)
        if name and not any(alike(k, " ".join(words(name))) for k in pk + col):
            out.append(("gap", name, x[1], y[0], 0, " ".join(toks[x[1]:y[0]])[:300], f"{' '.join(toks[x[0]:x[1]])} … {' '.join(toks[y[0]:y[1]])}"))
    return out


_NA = {" ".join(words(x)) for x in _NOT_ASKED}


def _job(a) -> list:
    rows, models, src_db = a
    c = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True)
    r = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    q = ",".join("?" * len(rows))
    hs = c.execute(f"select rowid, id, book, coalesce(sanad,''), substr(coalesce(matn,''),1,1500) from hadith where rowid in ({q})", rows).fetchall()
    pl = collections.defaultdict(list)
    src = {}
    for x in c.execute(f"select hrow, i, role, kind, name, tier, pid, src from chain_narrator where hrow in ({q}) order by hrow, aid, seq", rows):
        pl[x[0]].append(x[1:7]); src[x[0]] = x[7]
    ids = {int(h[1]): h[0] for h in hs if str(h[1]).isdigit()}
    rd = collections.defaultdict(dict)
    if models:
        for hid, m, n in r.execute(f"select m.hid, r.model, r.names from map m join read r on r.key=m.key where m.hid in ({','.join(map(str, ids))}) and r.model in ({','.join('?' * len(models))})", models):
            rd[ids[hid]][m] = json.loads(n)
    out = []
    for row, hid, book, s, m in hs:
        for f in compare(s, m, pl.get(row, ()), rd.get(row, {})):
            out.append((row, hid, book, src.get(row, "none"), len(rd.get(row, {}))) + f)
    return out


def run(models: Sequence[str] = (), only: Optional[Sequence[int]] = None, table: str = "diff", src: Optional[str] = None, workers: int = 8, log=print) -> dict:
    t0 = time.time()
    src = src or config.V02_DB
    c = sqlite3.connect(DB, timeout=300)
    rows = list(only) if only is not None else [r[0] for r in sqlite3.connect(f"file:{src}?mode=ro", uri=True).execute("select rowid from hadith")]
    c.execute(f"drop table if exists {table}")
    c.execute(f"create table {table}(hrow integer, hid text, book text, src text, readers integer, kind text, name text, a integer, b integer, n integer, before text, after text)")
    n = collections.Counter()
    with Pool(workers) as p:
        for out in p.imap_unordered(_job, [(rows[k:k + 900], list(models), src) for k in range(0, len(rows), 900)]):
            c.executemany(f"insert into {table} values ({','.join('?' * 12)})", out)
            n.update((x[5], x[9] >= 2) for x in out)
    c.execute(f"create index {table}_kind on {table}(kind, n)")
    c.commit()
    log(f"{len(rows)} hadiths ({time.time() - t0:.0f}s):", dict(n))
    return dict(n)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=""); ap.add_argument("--part", help="pilot: only the pilot's hadiths"); ap.add_argument("--table", default="diff"); ap.add_argument("--src")
    a = ap.parse_args()
    only = None
    if a.part:
        hids = [str(r[0]) for r in sqlite3.connect(DB).execute("select distinct hid from pilot")]
        s = sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True)
        only = [r[0] for k in range(0, len(hids), 900) for r in s.execute(f"select rowid from hadith where id in ({','.join('?' * len(hids[k:k + 900]))})", hids[k:k + 900])]
    run([m for m in a.models.split(",") if m], only, a.table, a.src)
