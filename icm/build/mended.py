"""Men who cannot be meant: ``python -m icm build mended`` (after ``picked``, before ``paths``). A name was given to a well-known bearer of it, and the place says it is another:

    title   the author is named with his book («الحميدي في الجمع بين الصحيحين» is محمد بن فتوح of the year 488, not al-Bukhari's teacher), or the word is part of a title («طب الأئمة»)
    years   he died long before or long after both the men he stands between on his road (``chain_road``), who fit each other («أبو عبد الله» between al-Bayhaqi and al-Asamm is al-Hakim, not the Imam)

The right man is put in when one other bearer of the name is known beside these neighbours and the years allow him: a suggestion (the title's men, whose book is named, are the middle level). When the name is a
bare one several men carry and nobody fits, the place is open. Where only one man has such a name, he stays (then the order of the isnad is broken, not the name). external/icm/user_finds: ``links.py``,
``mend.py`` -> data/mended_names.json: men, places = chain -> [number, written name, the man we had, the man, level, why]. ``how`` keeps what the place was."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import rijal

RULE = "mended"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "mended_names.json")
_AID = re.compile(r"v02:(\d+)#")


def take_out(c: sqlite3.Connection) -> int:
    return rijal.take_out(c, RULE)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = rijal.load(DATA) if data is None else data
    n = dict(other=0, open=0, gone=0, changed=0)
    if not data:
        return n
    men = data["men"]
    want = {m.group(1) for a in data["places"] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, ps in data["places"].items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        for i, k, had, who, level, why in ps:
            r = c.execute("select rowid, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? and i=? and k=?", (h, aid, i, k)).fetchone() if h else None
            if r is None:
                n["gone"] += 1
                continue
            if r[1] != men[had]:                                                 # (a rule or the sources say otherwise since)
                n["changed"] += 1
                continue
            how = json.dumps(dict(src=RULE, why=why, was=list(r[1:])), ensure_ascii=False, separators=(",", ":"))
            c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=null, how=? where rowid=?", (None if who is None else men[who], level, RULE, how, r[0]))
            n["open" if who is None else "other"] += 1
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import mended, steps
    return steps.run(mended, db, data, log)
