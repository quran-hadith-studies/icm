"""Narrators for the hadiths that name none: ``python -m icm build copies`` (two minutes; after ``chain-narrators`` and quran_web's ``build_hadith_copies``).

Two sources, both always a suggestion («احتمالی») that says where it comes from. The rows are taken out and made anew at each run, nothing else of the table changes.

    copies         the last narrator (who tells the text: the companion, the Imam) of the other copies of the text in other books of the same tradition. One man in all of them, or in 80% and
                   more of at least four authors' books (``voices``). First the copies that are one text (consensus.sqlite), then the family (families.sqlite), where ``FAMILY_NEED`` books must agree.
    unnamed_imam   «وقال عليه السلام», «ومن كلام له» in a Shia book: the Imam of the whole book (Nahj al-balagha and its commentaries), else he whom two of these name alike: the hadith
                   before, the other hadiths of the section, its heading.

Measured at each run on what is known: the narrators of hadiths that have one, hidden (copies); the sayings whose copies agree in two books (unnamed_imam). Kinds of evidence under ``LEAST`` are not used.
Evidence are only sure places, and never the rows of this file. A copy that ends with the author of a cited book («نهج البلاغة: …», «المفيد في الإرشاد») or with no one man («رجل», «آبائه») says nothing."""
from __future__ import annotations

import collections
import json
import os
import random
import re
import sqlite3
import time
from typing import Dict, Optional

from .. import config
from ..names import written_key
from ..text import norm
from .sister_tags import IMAMS, families_path, same_person

OWN = ("copies", "unnamed_imam")
PLACE = {"copies": 480, "unnamed_imam": 481}                                     # (place numbers nothing else uses)
SURE = ("exact", "auto")
LEAST = 0.85
FAMILY_NEED = 3
NOBODY = {"kg:1131", "noor:1651"}                                                # («رجل», «الثقة»; «آبائه», «أحدهما»: records that name no one man)
CITES = ("book_cited", "cited_book", "cited_author", "the_sheikh")               # (rules that read a book's name as its author)
IMAM = {f"noor:{n}" for n in IMAMS}
RADI = "noor:5113"                                                               # (the compiler of Nahj al-balagha: books that quote it end with him)
_HE = r"(?:ع|علیه السلام|علیهم السلام|صلوات الله علیه|رضی الله عنه)"
UNNAMED = re.compile(rf"^(?:و ?)?(?:(?:الکافی والتهذیب |الکافی |التهذیب |الفقیه )?(?:عنه|قال|یقول)(?: ایضا| انه)?|(?:من )?قوله|من (?:کلامه|کلام له|خطبه له|وصیه له|کتاب له|دعا له)|کان|سیل|روی عنه) {_HE}(?: |$)"
                     r"|^(?:و ?)?من (?:کلام|خطبه|وصیه|کتاب|دعا) له(?: |$)")
_HEAD = {"noor:3902": ("امیر المومنین", "علی بن ابی طالب", "الامام علی"), "noor:1136": ("الحسن بن علی", "الامام الحسن", "المجتبی"), "noor:1341": ("الحسین", "سید الشهدا"),
         "noor:4013": ("علی بن الحسین", "السجاد", "زین العابدین"), "noor:5485": ("الباقر",), "noor:2107": ("الصادق", "جعفر بن محمد", "ابی عبد الله"), "noor:5936": ("الکاظم", "موسی بن جعفر"),
         "noor:4231": ("الرضا", "علی بن موسی"), "noor:5486": ("الجواد",), "noor:4171": ("الهادی",), "noor:4744": ("العسکری",)}


def heading(entry: Optional[str]) -> Optional[str]:
    t = norm(entry or "")
    got = [p for p, ns in _HEAD.items() if any(re.search(rf"(?:^| )و?{n}(?: |$)", t) for n in ns)]
    return got[0] if len(got) == 1 else None


def unnamed(sanad: Optional[str], matn: Optional[str]) -> bool:
    return bool(UNNAMED.match(norm(re.sub(r"<[^>]+>|[^\w\s\u064b-\u065f\u0670]", " ", f"{(sanad or '')[:90]} {(matn or '')[:60]}"))))


def voices(hid: int, pool, last: dict, book: dict, author: dict, trad: dict) -> Dict[str, dict]:
    """person -> {the author of the book: a copy} over the copies that end with a sure narrator."""
    out: Dict[str, dict] = collections.defaultdict(dict)
    for x in pool:
        l = last.get(x)
        if x != hid and l and l[0] and book[x] != book[hid] and trad.get(book[x]) == trad.get(book[hid]):
            out[l[0]].setdefault(author.get(book[x]) or book[x], x)
    return out


def agree(v: Dict[str, dict]) -> Optional[tuple]:
    """(person, kind of evidence, his copies) when the copies speak with one voice, or nearly."""
    if not v:
        return None
    p, c = max(v.items(), key=lambda x: (len(x[1]), x[0]))
    n, t = len(c), sum(map(len, v.values()))
    if n == t:
        return p, f"one voice, {min(n, 4)}{'+' if n >= 4 else ''}", c
    return (p, "80%, 4+", c) if n >= 4 and n >= 0.8 * t else None


def _ro(p: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True)


def run(db: Optional[str] = None, side: Optional[str] = None, write: bool = True, log=print) -> dict:
    t0 = time.time()
    db = db or config.V02_DB
    side = side or os.path.dirname(families_path())
    c = _ro(db)
    canon = same_person(os.path.join(config.NARRATOR_VERSIONS_DIR, "v1m.sqlite"))
    meta = json.load(open(os.path.join(config.DATA_DIR, "books_meta.json"), encoding="utf-8"))
    trad, author = {b: m.get("tradition") for b, m in meta.items()}, {b: m.get("author") for b, m in meta.items()}
    rows, book, hrow = [], {}, {}
    for r, i, b, vol, s, m, e in c.execute("select rowid, id, book, coalesce(vol, 0), substr(sanad, 1, 300), substr(matn, 1, 300), entry from hadith order by book, coalesce(vol, 0), rowid"):
        if str(i).isdigit():
            i = int(i)
            book[i], hrow[i] = b, r
            rows.append((i, b, vol, e or "", trad.get(b) == "shia" and unnamed(s, m)))
    hid = {r: i for i, r in hrow.items()}
    last: Dict[int, tuple] = {}                                                  # hadith -> (who stands for the man | None, his id as stored, seq, the written name)
    some, coll, wrote = set(), {}, set()                                         # wrote: the authors of Shia books, those of the base and those its books cite
    for r, aid, i, seq, role, pid, tier, rule, name in c.execute("select hrow, aid, i, seq, role, pid, tier, coalesce(rule, ''), name from chain_narrator where tier <> 'frag'"):
        h = hid.get(r)
        if h is None or rule in OWN:
            continue
        if pid and trad.get(book[h]) == "shia" and (role != "narrator" or 490 <= i < 500 or rule in CITES):
            wrote.add(canon.get(pid, pid))
        if role != "narrator":
            coll.setdefault(book[h], r)
            continue
        if 490 <= i < 500:
            continue
        some.add(h)
        if "#x" not in aid and (h not in last or seq > last[h][2]):
            ok = pid and tier in SURE
            last[h] = (canon.get(pid, pid) if ok else None, pid, seq, name)
    for h, l in last.items():                                                    # «نهج البلاغة: …», «المفيد في الإرشاد: …»: whose book it is, not who told it
        if l[0] in NOBODY or l[0] in wrote and l[0] not in IMAM and trad.get(book[h]) == "shia":
            last[h] = (None,) + l[1:]
    log(f"[{time.time() - t0:4.0f}s] {len(book)} hadiths, {len(book) - len(some)} without a narrator")
    group = {}
    for kind, f, q in (("set", "consensus.sqlite", "select hid, cid from membership"), ("family", "families.sqlite", "select hid, f from family")):
        of = dict(_ro(os.path.join(side, f)).execute(q))
        ms = collections.defaultdict(list)
        for h, g in of.items():
            if h in book:
                ms[g].append(h)
        group[kind] = (of, ms)

    def ask(h: int, kind: str) -> Optional[tuple]:
        of, ms = group[kind]
        got = agree(voices(h, ms.get(of.get(h), ()), last, book, author, trad))
        return got if got and (kind == "set" or len(got[2]) >= FAMILY_NEED) else None

    # how often the copies are right: the narrators we know, hidden
    test = collections.defaultdict(lambda: [0, 0])
    known = sorted(h for h, l in last.items() if l[0])
    for h in random.Random(1).sample(known, min(len(known), 150000)):
        for kind in ("set", "family"):
            got = ask(h, kind)
            if got:
                n = test[f"{trad.get(book[h])}, {kind}: {got[1]}"]
                n[0] += 1
                n[1] += got[0] == last[h][0]
                break
    prec = {k: o / n for k, (n, o) in test.items() if n >= 30}
    for k, (n, o) in sorted(test.items()):
        log(f"    {k:34} {o / n:.3f} of {n}")
    new: Dict[int, tuple] = {}                                                   # hadith -> (rule, person, precision, evidence)
    told: Dict[int, str] = {}                                                    # what the copies of two books say of a saying without a name
    for h in book:
        if h in some:
            continue
        for kind in ("set", "family"):
            got = ask(h, kind)
            if got:
                p = prec.get(f"{trad.get(book[h])}, {kind}: {got[1]}", 0)
                if p >= LEAST:
                    new[h] = ("copies", got[0], p, dict(copies=[f"v02:{x}" for x in list(got[2].values())[:5]], books=len(got[2]), kind=kind))
                if kind == "set" and len(got[2]) >= 2 and got[1].startswith("one"):
                    told[h] = got[0]
                break
    # the Imam a saying does not name
    who = lambda h: (last.get(h) or (None,))[0] or told.get(h)
    of_book, of_sec = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for h, b, vol, e, un in rows:
        p = who(h)
        if p and trad.get(b) == "shia":
            of_sec[b, vol, e][p] += 1
            if un and h in told and p != RADI:
                of_book[b][p] += 1

    def most(cnt: collections.Counter, h: int, need: int, share: float, less: bool) -> Optional[str]:
        if less:                                                                 # (tested on itself: his own answer is hidden)
            cnt = cnt.copy()
            cnt[told[h]] -= 1
        n = sum(cnt.values())
        p, m = cnt.most_common(1)[0] if n else (None, 0)
        return p if n >= need and m >= share * n and p in IMAM else None

    def before(k: int) -> Optional[str]:
        for q in range(k - 1, max(-1, k - 13), -1):
            y = rows[q]
            if y[1:3] != rows[k][1:3]:
                return None
            if who(y[0]):
                return who(y[0]) if who(y[0]) in IMAM else None
            if not y[4]:
                return None
        return None

    seen = {"book": [0, 0], "two of heading, section, before": [0, 0]}
    found = []
    for k, (h, b, vol, e, un) in enumerate(rows):
        if not un or h in some:
            continue
        known_ = h in told and told[h] != RADI
        p, how = most(of_book[b], h, 10, 0.95, known_), "book"
        if not p:
            got = [x for x in (before(k), most(of_sec[b, vol, e], h, 3, 0.9, h in told) if e else None, heading(e)) if x]
            p, how = (got[0], "two of heading, section, before") if len(got) >= 2 and len(set(got)) == 1 else (None, None)
        if p:
            if known_:
                seen[how][0] += 1
                seen[how][1] += p == told[h]
            if h not in new:
                found.append((h, p, how))
    for how, (n, o) in seen.items():
        log(f"    unnamed Imam, {how:34} {o / n if n else 0:.3f} of {n}")
    for h, p, how in found:
        n, o = seen[how]
        if n >= 30 and o / n >= LEAST:
            new[h] = ("unnamed_imam", p, o / n, dict(by=how))
    count = collections.Counter((r, trad.get(book[h])) for h, (r, *_) in new.items())
    log(f"[{time.time() - t0:4.0f}s] {dict(count)}")
    if write:
        _write(db, new, hrow, book, coll, last, canon)
        log(f"[{time.time() - t0:4.0f}s] written")
    return dict(new=new, precision=prec, unnamed=seen, count=count)


def _write(db: str, new: dict, hrow: dict, book: dict, coll: dict, last: dict, canon: dict) -> None:
    names: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)      # how the man is written most, and under which id
    ids: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for man, pid, _, name in last.values():
        if man:
            names[man][re.sub(r"^(?:أ|ا|إ)ن ", "", name)] += 1                    # («أن رسول الله», as the isnad has it)
            ids[man][pid] += 1
    from .chain_narrators import _rule_table
    c = sqlite3.connect(db, timeout=600, isolation_level=None)
    c.execute("begin")
    c.execute("delete from chain_narrator where rule in (?,?) or src = 'copies'", OWN)
    author = {b: c.execute("select * from chain_narrator where hrow=? and role='collector' limit 1", (r,)).fetchone() for b, r in coll.items()}
    out = []
    for h, (rule, man, p, how) in new.items():
        r, aid = hrow[h], f"v02:{h}#t"
        have = c.execute("select aid, max(seq), max(role='collector') from chain_narrator where hrow=? group by aid order by aid limit 1", (r,)).fetchone()
        if have:
            aid, seq = have[0], have[1] + 1
        else:
            seq = 0
            a = author.get(book[h])
            if a:                                                                # (a hadith with no chain has no place for its book's author either)
                out.append((r, aid, a[2], 0, "copies") + tuple(a[5:]))
                seq = 1
        name = names[man].most_common(1)[0][0]
        out.append((r, aid, PLACE[rule], seq, "copies", "narrator", "name", name, name, written_key(name), None, ids[man].most_common(1)[0][0], "suggested", rule, round(p, 3), None, None, f"copies:{how['copies'][0].split(':')[1]}" if rule == "copies" else rule,
                    json.dumps(dict(src=rule, prec=round(p, 3), **how), ensure_ascii=False, separators=(",", ":"))))
    c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", out)
    _rule_table(c)
    c.execute("commit")
    c.close()


if __name__ == "__main__":
    import sys
    run(write="--dry" not in sys.argv)
