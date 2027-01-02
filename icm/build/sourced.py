"""A hadith that names the book it takes from and leaves out its isnad, or a part of it («و فيه: …» in Kanz al-Daqa'iq after al-Kafi, «كا، محمد بن يحيى …», a commentary): the men stand in that book's own isnad of the same hadith.
``python -m icm build sourced`` (after ``merged``, before ``roads``). Taken from the book's nearly identical hadith (85% of the word pairs) whose isnad Noor tagged by hand, when what we have stands in it in the same order and the book
has it with one isnad only. Of 692 hand-tagged hadiths that name the book and give the isnad themselves 98% have that isnad (whole 74%), 1.9% another. Every man is a suggestion and the page says where he comes from.
    sourced       his name is not in our words: number 410 + k (beside the 400-489 of the other men the text does not name)
    sourced_text  his name stands in our words behind our last narrator («سأل أبو حنيفة أبا جعفر محمد بن النعمان»)
data/sourced.json: chain -> [the copy, [[number and key of the place he stands behind, name, key, man or -1 (no one man: «عدة من أصحابنا»), in our words?], …]]; made by external/icm/merged/source.py, makesource.py."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import paths, rijal

RULE, IN_TEXT, BASE, MOST = "sourced", "sourced_text", 410, 70
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sourced.json")
_AID = re.compile(r"v02:(\d+)#")


def take_out(c: sqlite3.Connection) -> int:
    return paths.take_out(c, RULE) + paths.take_out(c, IN_TEXT)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = (rijal.load(DATA) if data is None else data) or {}
    n = dict(added=0, open=0, chains=0, gone=0, there=0)
    want = {_AID.match(a).group(1) for a in data.get("added", ())}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want} if want else {}
    for aid, (copy, new) in data.get("added", {}).items():
        h = hrow.get(_AID.match(aid).group(1))
        rows = [list(r) for r in c.execute("select i, k, pid, seq, src from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
        if not rows or any((i, k) not in {(r[0], r[1]) for r in rows} for i, k, *_ in new):
            n["gone"] += 1                                                       # (the chain reads otherwise since: nothing of it is sure)
            continue
        have, behind, put = {r[2] for r in rows if r[2]}, {}, 0
        for q, (i, k, name, key, who, text) in enumerate(new[:MOST]):
            pid = data["men"][who] if who >= 0 else None
            if pid in have and pid or any(r[0] == BASE + q for r in rows):
                n["there"] += 1
                continue
            z = behind.get((i, k)) or next(x for x, r in enumerate(rows) if (r[0], r[1]) == (i, k))
            seq = rows[z][3] + 1
            c.execute("update chain_narrator set seq=seq+1 where hrow=? and aid=? and seq>=?", (h, aid, seq))
            for r in rows[z + 1:]:
                r[3] += 1
            rows.insert(z + 1, [BASE + q, key, pid, seq, rows[z][4]])
            behind = {a: b + (b > z) for a, b in behind.items()}
            behind[i, k] = z + 1
            c.execute("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, clean, k, pid, tier, rule, how) values (?,?,?,?,?,'narrator','name',?,?,?,?,?,?,?)",
                      (h, aid, BASE + q, seq, "copies", name, name, key, pid, "suggested" if pid else "anon", IN_TEXT if text else RULE, json.dumps(dict(copy=copy))))
            have.add(pid)
            put += 1
            n["added" if pid else "open"] += 1
        n["chains"] += bool(put)
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import sourced, steps
    return steps.run(sourced, db, data, log)
