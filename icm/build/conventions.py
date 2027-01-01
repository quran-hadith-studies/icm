"""What holds in one book only (data/book_conventions.json, one entry a book): ``python -m icm build conventions`` (after ``regained``). Now: commentaries. «مرآة العقول» repeats al-Kafi with its isnads, «علي رفعه» there is al-Kulayni's
teacher; the list had only al-Majlisi before him, 700 years later. The author of the book commented on is put between the two, at the number of a cited book's author (490), which page, tree and roads know. A suggestion (``book_base``);
never where he stands in the chain already, or where the isnad opens with a cited book."""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Dict, Optional, Set

from . import paths, rijal, sister_tags

RULE, PLACE = "book_base", 490
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "book_conventions.json")


def take_out(c: sqlite3.Connection) -> int:
    return paths.take_out(c, RULE)


def with_copy(c: sqlite3.Connection, books: dict, families: Optional[str] = None) -> Set[int]:
    """The rows of hadiths of these books in whose family the author's own book (any edition) stands."""
    p = families or sister_tags.families_path()
    if not os.path.exists(p):
        return set()
    fam = dict(sister_tags._ro(p).execute("select hid, f from family"))
    want = {b["author"] for b in books.values()}
    by = dict(c.execute(f"select hrow, pid from chain_narrator where role='collector' and pid in ({','.join('?' * len(want))})", sorted(want)))
    has, mine = set(), []
    for r, i, b in c.execute("select rowid, id, book from hadith"):
        f = fam.get(int(i)) if str(i).isdigit() else None
        if f is None:
            continue
        if r in by:
            has.add((f, by[r]))
        if b in books:
            mine.append((r, f, books[b]["author"]))
    return {r for r, f, a in mine if (f, a) in has}


def put_in(c: sqlite3.Connection, data: Optional[dict] = None, families: Optional[str] = None) -> Dict[str, int]:
    books = (rijal.load(DATA) if data is None else data).get("books") or {}
    books = {b: d for b, d in books.items() if d.get("author")}
    n = dict(added=0, there=0, no_copy=0)
    if not books:
        return n
    some = {b: d for b, d in books.items() if d.get("where") != "all"}
    copied = with_copy(c, some, families) if some else set()
    for b, d in books.items():
        for h, in c.execute("select rowid from hadith where book=?", (b,)).fetchall():
            if b in some and h not in copied:
                n["no_copy"] += 1
                continue
            chains: Dict[str, list] = {}
            for r in c.execute("select aid, i, seq, role, pid, tier, src from chain_narrator where hrow=? order by aid, seq", (h,)):
                chains.setdefault(r[0], []).append(r)
            for aid, rows in chains.items():
                if rows[0][3] != "collector" or rows[0][4] == d["author"] or not any(r[3] == "narrator" and r[5] != "frag" for r in rows):
                    continue
                if any(r[4] == d["author"] or PLACE <= r[1] < 500 for r in rows):
                    n["there"] += 1
                    continue
                seq = rows[0][2] + 1
                c.execute("update chain_narrator set seq=seq+1 where hrow=? and aid=? and seq>=?", (h, aid, seq))
                c.execute("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, clean, k, pid, tier, rule, how) values (?,?,?,?,?,'narrator','name',?,?,?,?,'suggested',?,?)",
                          (h, aid, PLACE, seq, rows[0][6], d["name"], d["name"], _key(d["name"]), d["author"], RULE, json.dumps(dict(by=f"the book is a commentary on «{d['text_of']}» (data/book_conventions.json)"), ensure_ascii=False)))
                n["added"] += 1
    return n


def _key(name: str) -> str:
    from .. import names
    return names.written_key(name)


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import conventions, steps
    return steps.run(conventions, db, data, log)
