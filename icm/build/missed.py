"""Men who stand in the text and in no list of ours: ``python -m icm build missed`` (after ``rezwan``, before ``picked``).

Language models read whole isnads beside the names we have and are asked who is missing (external/icm/pick/web_loop.py ``chains:``; asked about hidden men they notice about 80-95%). external/icm/missed/find.py keeps a name only when its
words stand in the text uncovered, a word of telling or meeting stands before it («سمعت», «عن», «أن», «دخلت على»), it has one clear place between the men of the chain and follows the man before it (``linked``); of 45 read about 40 were
narrators (31 December 2026). Who he is, the sure places say: the same name beside the same men, 95% of them the same person (99.4% right at 19,000 known places).

He gets a place of his own (numbers from 1700; the rule ``missed``), a suggestion when we know who he is, else an open name. Nobody else's answer changes; taking the step out deletes the places."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

RULE, BASE = "missed", 1700
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "missed_names.json")
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def take_out(c: sqlite3.Connection) -> int:
    n = 0
    for hrow, aid, seq, rid in c.execute("select hrow, aid, seq, rowid from chain_narrator where rule=? order by hrow, aid, seq desc", (RULE,)).fetchall():
        c.execute("delete from chain_narrator where rowid=?", (rid,))
        c.execute("update chain_narrator set seq=seq-1 where hrow=? and aid=? and seq>?", (hrow, aid, seq))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    """``data``: men = person ids; places = chain -> [number and written name of the place he stands behind, name, key, man or null, «و»?, how many readers], in the order of the text."""
    data = load() if data is None else data
    n = dict(known=0, open=0, gone=0, there=0)
    if not data:
        return n
    men = data["men"]
    want = {m.group(1) for a in data["places"] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, new in data["places"].items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        for q, (i, k, name, key, who, par, readers) in enumerate(new):
            rows = c.execute("select i, k, pid, seq, rule from chain_narrator where hrow=? and aid=? order by seq", (h, aid)).fetchall() if h else []
            z = next((x for x, r in enumerate(rows) if r[0] == i and r[1] == k), None)
            if z is None:
                n["gone"] += 1
                continue
            z += 1
            while z < len(rows) and rows[z][4] == RULE:
                z += 1
            pid = None if who is None else men[who]
            if any(r[1] == key or pid and r[2] == pid for r in rows[max(0, z - 1):z + 1]):          # (a rule or another source has put him in since)
                n["there"] += 1
                continue
            seq = rows[z][3] if z < len(rows) else rows[-1][3] + 1
            c.execute("update chain_narrator set seq=seq+1 where hrow=? and aid=? and seq>=?", (h, aid, seq))
            c.execute("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, clean, k, term, pid, tier, rule, how) values (?,?,?,?,?,'narrator','name',?,?,?,?,?,?,?,?)",
                      (h, aid, BASE + q, seq, RULE, name, name, key, "و" if par else None, pid, "suggested" if pid else "none", RULE, json.dumps(dict(src=RULE, n=readers), separators=(",", ":"))))
            n["known" if pid else "open"] += 1
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import missed, steps
    return steps.run(missed, db, data, log)
