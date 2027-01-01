"""Open names that are a known man with other words before him in the same place («السعيد الوالد أبو جعفر الطوسي», «كا محمد بن يعقوب», «عمي وهب بن منبه»), or behind another man («مسدد عبد الوارث بن سعيد»):
``python -m icm build lead``. external/icm/lead/lead.py asks for the end of the name together with the man who follows or stands before: when the sure places name one man in 95% (2 at least), it is he (asked about 54,000
sure places: 99.7% right). Left out are the words that make him somebody else's («سرية الربيع», «كاتب المغيرة»). The place gets him (rule ``lead``); a man who stands before him in the same place gets
a place of his own (rule ``lead_added``). All are suggestions; data/lead_names.json: men, places = chain -> [number, written name, man], first = chain -> [number, written name, his name, man]."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import ifta, rijal

RULE, ADDED, BASE = "lead", "lead_added", 1650
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "lead_names.json")
_AID = re.compile(r"v02:(\d+)#")


def take_out(c: sqlite3.Connection) -> int:
    for hrow, aid, seq, rid in c.execute("select hrow, aid, seq, rowid from chain_narrator where rule=? order by hrow, aid, seq desc", (ADDED,)).fetchall():
        c.execute("delete from chain_narrator where rowid=?", (rid,))
        c.execute("update chain_narrator set seq=seq-1 where hrow=? and aid=? and seq>?", (hrow, aid, seq))
    return rijal.take_out(c, RULE)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = rijal.load(DATA) if data is None else data
    if not data:
        return dict(filled=0, answered=0, gone=0, beside=0, first=0)
    n = rijal.put_in(c, dict(men=data["men"], places={a: [[*p, None, None] for p in ps] for a, ps in data["places"].items()}), RULE)
    n["first"] = 0
    want = {m.group(1) for a in data["first"] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, ps in data["first"].items():
        m = _AID.match(aid)
        if not m or m.group(1) not in hrow:
            continue
        h = hrow[m.group(1)]
        ours = {r[0] for r in c.execute("select i from chain_narrator where hrow=? and aid=? and rule=?", (h, aid, RULE))}      # (only before a place this step has just named)
        n["first"] += ifta._add(c, h, aid, [[i, k, -1, name, name, who, None, 0] for i, k, name, who in ps if i in ours], data["men"], ADDED, BASE, RULE)["added"]
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import lead, steps
    return steps.run(lead, db, data, log)
