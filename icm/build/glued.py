"""Names glued to the words before them, and the «أبيه» after such a name: ``python -m icm build glued`` (a minute; the first step after the rules).

Some books come to us with the end of one hadith and the isnad of the next in one line («… يجب عليه التوسعة عن عياله الحديث علي بن إبراهيم عن أبيه عن النوفلي», «الأصل علي بن إبراهيم», «ابن أبي عمير يب محمد بن أحمد»: Mir'at
al-uqul, al-Wafi, Jami' ahadith al-Shia). The son is then no name of ours, and «أبيه» stays open or is read as the father of the man before him, often an Imam. external/icm/father/measure.py reads the son in the text right before
«عن أبيه» and takes the father the sure places give the same son before the same next man, when they agree in 95% (5 places at least). Asked about 12,000 places we are sure of, it answers 5,017 and names our man in 98.8%; most of the
rest were our own mistakes. glued.py does the same for an open name whose end is a known name after a word that parts two hadiths (40 read by eye: 38 right; the words of the two others are no longer among them).

What a place gets: ``father`` an open «أبيه», ``wrong`` an «أبيه» a rule had read as somebody else's father (only after «علي بن إبراهيم», or read by eye one by one), ``son`` «… الحديث علي بن إبراهيم» before «أبيه»: sure (tier auto,
rule ``glued_father``); ``name`` any other glued name: a suggestion (rule ``glued``). ``how`` keeps what the place was. The numbers are places of our own table: a place that is read otherwise since is left alone."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

RULE, FATHER = "glued", "glued_father"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "glued_names.json")
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def take_out(c: sqlite3.Connection) -> int:
    from . import rijal
    return rijal.take_out(c, RULE) + rijal.take_out(c, FATHER)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    """``data``: men = person ids; places = chain -> [number, written name, man, what, the man a wrong place had]."""
    data = load() if data is None else data
    n = dict(father=0, wrong=0, son=0, name=0, gone=0, changed=0, beside=0)
    if not data:
        return n
    men = data["men"]
    want = {m.group(1) for a in data["places"] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, ps in data["places"].items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        rows = [list(r) for r in c.execute("select rowid, i, k, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
        for i, k, who, what, had in ps:
            r = next((r for r in rows if r[1] == i and r[2] == k), None)
            if r is None:
                n["gone"] += 1
                continue
            if r[3] != had or r[4] != ("auto" if what == "wrong" else "none"):          # (a rule reads him now, or reads him otherwise)
                n["changed"] += 1
                continue
            j = rows.index(r)
            if any(x[3] == men[who] for x in rows[max(0, j - 1):j + 2] if x is not r):
                n["beside"] += 1
                continue
            how = json.dumps(dict(src=RULE, what=what, was=r[3:8]), ensure_ascii=False, separators=(",", ":"))
            r[3:6] = [men[who], "suggested" if what == "name" else "auto", RULE if what == "name" else FATHER]
            c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=null, how=? where rowid=?", (r[3], r[4], r[5], how, r[0]))
            n[what] += 1
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import glued, steps
    return steps.run(glued, db, data, log)
