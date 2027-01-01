"""Narrators whom the rules had dropped as wording: ``python -m icm build regained`` (after ``wording``, before ``roads``). «سمعت شهر بن حوشب», «معمر رجل من قريش», «صليت إلى جنب ابن عمر» stood in the lists as
no narrators (``frag``), and page and tree left them out. The Ifta's «جامع السنة» names a man in a quarter of such places in its hadiths, so they are read again:
    ifta_regained   the Ifta names a man there and his name stands in the dropped words: he is put in (external/icm/ifta/ifta_dropped.json, not in the repository); nobody, when we do not know who its man is
    regained        elsewhere, only the plainest: the words are a name, or a name behind «ذكر», «حدث», «زعم», «دخلت على», «كنت عند» …, and both neighbours know him (data/regained_places.json)
Always a suggestion, and never a man who stands in the chain already. Every place keeps what it was in ``how``. external/icm/dropped: cand.py, rule2.py, make.py."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import ifta, rijal

RULE, IFTA = "regained", "ifta_regained"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "regained_places.json")
TAGGED = os.path.join(os.path.dirname(ifta.DATA), "ifta_dropped.json")
_AID = re.compile(r"v02:(\d+)#")
_WAS = "name, clean, k, kind, pid, tier, rule, score, how"


def take_out(c: sqlite3.Connection) -> int:
    n = 0
    for rid, how in c.execute("select rowid, how from chain_narrator where rule in (?, ?)", (RULE, IFTA)).fetchall():
        c.execute("update chain_narrator set name=?, clean=?, k=?, kind=?, pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*json.loads(how)["was"], rid))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    """``data``: {rule: {"men": [id, …], "places": {chain: [[number, the dropped words, name, key, man or None, votes], …]}}}"""
    data = {RULE: rijal.load(DATA), IFTA: rijal.load(TAGGED)} if data is None else data
    n = dict(named=0, open=0, there=0, gone=0)
    want = {m.group(1) for d in data.values() for a in (d or {}).get("places", ()) for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want} if want else {}
    for rule in (IFTA, RULE):
        d = data.get(rule) or {}
        for aid, ps in d.get("places", {}).items():
            m = _AID.match(aid)
            h = hrow.get(m.group(1)) if m else None
            rows = [list(r) for r in c.execute(f"select rowid, i, {_WAS} from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
            for i, words, name, key, who, votes in ps:
                r = next((r for r in rows if r[1] == i and r[2] == words and r[7] == "frag"), None)
                if r is None:                                                    # (a rule reads the place otherwise since)
                    n["gone"] += 1
                    continue
                pid = None if who is None else d["men"][who]
                if any(x is not r and x[7] != "frag" and (pid and x[6] == pid or x[4] == key) for x in rows):
                    n["there"] += 1
                    continue
                how = json.dumps(dict(src="ifta" if rule == IFTA else rule, n=votes, was=r[2:]), ensure_ascii=False, separators=(",", ":"))
                new = [name, name, key, "relative" if name in ifta.RELATIVES else "name", pid, "suggested" if pid else "none", rule, None, how]
                c.execute("update chain_narrator set name=?, clean=?, k=?, kind=?, pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*new, r[0]))
                r[2:] = new
                n["named" if pid else "open"] += 1
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import regained, steps
    return steps.run(regained, db, data, log)
