"""The narrators «جوامع الكلم» (Offok / Islamweb, 4.5) numbers in the same text: ``python -m icm build jawami`` (a minute; after ``ifta``, before ``picked``).

Our KG is a part of that database: 425 of its 1,400 books, with the same numbers for the same men. external/icm/jawami takes the 975 books the KG lacks (109,051 hadiths, 61,213 isnads) and lays their names beside
ours wherever a hadith of ours is the same text. The 425 books are left out there: the KG has them, they would be no second witness. No hadith and no person is new.

What it does at a place (``what``), always as a suggestion (rule ``jawami``):
    fill    the name was open: he is put in
    other   we had a suggestion, it names another man, and nothing around the place speaks for ours: he takes the place
    added   a man between two names of ours whom our chain lacks, his name in our own text there (``jawami_added``; number 1600 + n: no other number moves)
A name we are sure of is never touched, nor a place the Ifta has spoken about, nor one where theirs is only a second record of our man. Every place keeps what it was in ``how``, so it can be taken out. The data file is not
in the repository (the rights in the compilation are Offok's and Islamweb's; to be credited wherever it is shown); without it nothing happens."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import ifta

RULE, ADDED, BASE = "jawami", "jawami_added", 1600
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "external", "icm", "jawami", "jawami_names.json")
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def take_out(c: sqlite3.Connection) -> int:
    """Every place answered here is as the rules and the Ifta left it (before ``ifta.take_out``)."""
    n = 0
    for rid, how in c.execute("select rowid, how from chain_narrator where rule=?", (RULE,)).fetchall():
        c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*json.loads(how)["was"], rid))
        n += 1
    for hrow, aid, seq, rid in c.execute("select hrow, aid, seq, rowid from chain_narrator where rule=? order by hrow, aid, seq desc", (ADDED,)).fetchall():
        c.execute("delete from chain_narrator where rowid=?", (rid,))
        c.execute("update chain_narrator set seq=seq-1 where hrow=? and aid=? and seq>?", (hrow, aid, seq))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = load() if data is None else data
    n = dict(fill=0, other=0, added=0, gone=0, changed=0, beside=0)
    if not data:
        return n
    men = data["men"]
    want = {m.group(1) for part in ("places", "added") for a in data.get(part, ()) for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, ps in data["places"].items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        rows = [list(r) for r in c.execute("select rowid, i, k, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
        for i, k, what, who, had, texts in ps:
            r = next((r for r in rows if r[1] == i and r[2] == k), None)
            if r is None:                                                        # (the places of the chain have new numbers: the same name, if it stands there once)
                same = [r for r in rows if r[2] == k]
                r = same[0] if len(same) == 1 else None
            if r is None:
                n["gone"] += 1
                continue
            if r[4] != ("none" if what == "fill" else "suggested") or r[3] != (None if had is None else men[had]) or (r[5] or "").startswith("ifta"):
                n["changed"] += 1                                                # (read otherwise since: the answer was judged against the man we had)
                continue
            j = rows.index(r)
            if any(x[3] == men[who] for x in rows[max(0, j - 1):j + 2] if x is not r):
                n["beside"] += 1
                continue
            how = json.dumps(dict(src=RULE, n=texts, him=men[who], was=r[3:8]), ensure_ascii=False, separators=(",", ":"))
            r[3:6] = [men[who], "suggested", RULE]
            c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=null, how=? where rowid=?", (r[3], r[4], r[5], how, r[0]))
            n[what] += 1
    for aid, new in data.get("added", {}).items():
        m = _AID.match(aid)
        if m and m.group(1) in hrow:
            for x, y in ifta._add(c, hrow[m.group(1)], aid, new, men, ADDED, BASE, RULE).items():
                n[x] += y
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import jawami, steps
    return steps.run(jawami, db, data, log)
