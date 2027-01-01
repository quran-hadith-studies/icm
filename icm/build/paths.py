"""The other men on the Ifta's paths: ``python -m icm build paths`` (after ``picked``). Step ``ifta`` took in one man where our chain had one gap; here are all whom the Ifta's «جامع السنة» has on a path
of the same hadith, whose name stands in our own text beside a man of that path, and who have no place with us («أن عمر بن الخطاب سئل …», the teller's own source, two men in a row). external/icm/ifta:
``complete.py`` (every man of every path against our places), ``export_more.py`` -> ifta_more.json. New places, suggestions, rule ``ifta_path``, number 1550 + n: no other number moves."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import ifta

RULE, BASE = "ifta_path", 1550
DATA = os.path.join(os.path.dirname(ifta.DATA), "ifta_more.json")
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def take_out(c: sqlite3.Connection, rule: str = RULE) -> int:
    n = 0
    for hrow, aid, seq, rid in c.execute("select hrow, aid, seq, rowid from chain_narrator where rule=? order by hrow, aid, seq desc", (rule,)).fetchall():
        c.execute("delete from chain_narrator where rowid=?", (rid,))
        c.execute("update chain_narrator set seq=seq-1 where hrow=? and aid=? and seq>?", (hrow, aid, seq))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None, rule: str = RULE, base: int = BASE) -> Dict[str, int]:
    data = load() if data is None else data
    n = dict(added=0, gone=0, beside=0)
    if not data:
        return n
    want = {m.group(1) for a in data["added"] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, new in data["added"].items():
        m = _AID.match(aid)
        if m and m.group(1) in hrow:
            for x, y in ifta._add(c, hrow[m.group(1)], aid, new, data["men"], rule, base).items():
                n[x] += y
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import paths, steps
    return steps.run(paths, db, data, log)
