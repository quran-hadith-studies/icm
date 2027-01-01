"""Open names that a biographical work settles: ``python -m icm build rijal`` (a minute; after ``jawami``, before ``picked``).

Namazi's «مستدركات علم رجال الحديث» names for many a man of the Shia books, most of them men the older works leave out, his student, his teacher and the page of Bihar he stands on. external/icm/rijal lays these
beside the open names of the main isnads. An entry is taken for a place when it is the only one that fits and two of the three agree, or one of them and the whole name of the entry is written there (58 read by eye:
57 right, one doubtful). The man is then one of ours (his first name, and the entry's student and teacher both in common, or one of them and the same name; the 57 pairs read, 12 refused), or, when nobody in Noor, the KG and the wiki can be he (the very name, a fuller one, other dots, a letter other, a
shorter one standing in the Shia books), a person made for him in the wiki (``python -m narwiki rijal --yes``; all read, 5 refused). Where a namesake exists the place stays open: no man is made twice.

Always a suggestion (rule ``rijal``), only at open names; ``how`` keeps what the place was, so it can be taken out. The data file is not in the repository (the licence of the digital text is not settled); without it nothing happens."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional


RULE = "rijal"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "external", "icm", "rijal", "rijal_names.json")
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def take_out(c: sqlite3.Connection, rule: str = RULE) -> int:
    """Every place answered here is open again, as the steps before left it (before ``jawami.take_out``)."""
    n = 0
    for rid, how in c.execute("select rowid, how from chain_narrator where rule=?", (rule,)).fetchall():
        c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*json.loads(how)["was"], rid))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None, rule: str = RULE) -> Dict[str, int]:
    data = load() if data is None else data
    n = dict(filled=0, answered=0, gone=0, beside=0)
    if not data:
        return n
    men = data["men"]
    want = {m.group(1) for a in data["places"] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, ps in data["places"].items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        rows = [list(r) for r in c.execute("select rowid, i, k, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
        for i, k, who, entry, signs in ps:
            r = next((r for r in rows if r[1] == i and r[2] == k), None)
            if r is None:                                                        # (the places of the chain have new numbers: the same name, if it stands there once)
                same = [r for r in rows if r[2] == k]
                r = same[0] if len(same) == 1 else None
            if r is None or r[4] != "none":
                n["gone" if r is None else "answered"] += 1
                continue
            j = rows.index(r)
            if any(x[3] == men[who] for x in rows[max(0, j - 1):j + 2] if x is not r):
                n["beside"] += 1
                continue
            how = json.dumps(dict(src=rule, entry=entry, signs=signs, was=r[3:8]), ensure_ascii=False, separators=(",", ":"))
            r[3:6] = [men[who], "suggested", rule]
            c.execute("update chain_narrator set pid=?, tier='suggested', rule=?, score=null, how=? where rowid=?", (men[who], rule, how, r[0]))
            n["filled"] += 1
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import rijal, steps
    return steps.run(rijal, db, data, log)
