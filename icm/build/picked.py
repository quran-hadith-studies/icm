"""The names several men fit, chosen among them: ``python -m icm build picked`` (a minute; after everything else that writes narrators).

A name stays open when more than one man can be meant, or when it fits the only man just in part. For these places two readers that know different things were asked: a chooser that learned from
the places whose man is known (who carries this name in this book, beside these neighbours, in these years), and a language model that read the isnad, the text and what the databases say of each man
(external/icm/pick). Where both name one man, and the years allow him, he is put in. Where they differ, a third reader that searches the web decides, if it is sure or agrees with one of them (of 45
questions with a known answer it got 38; most of the others were the same man under a second record). He is always put in as a suggestion («احتمالی»), under the rule ``picked``. For the rest the men who
remain possible are kept in the table ``chain_narrator_maybe`` and the place stays open.

The answers are kept in ``data/picked_names.json`` by the address of the place and the written name, so they outlive a new build of the table: a place whose name reads otherwise now, or which a rule has answered
since, does not take them. Nothing here is evidence for another rule."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional


RULE = "picked"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "picked_names.json")
MAYBE = "create table chain_narrator_maybe(hrow integer, aid text, i integer, n integer, pid text, score real, primary key (hrow, aid, i, n)) without rowid"
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def take_out(c: sqlite3.Connection) -> int:
    """Every place answered here is open again, as it was: the state the other rules know."""
    n = 0
    for rid, how in c.execute("select rowid, how from chain_narrator where rule=? and pid is not null", (RULE,)).fetchall():
        was = json.loads(how)["was"]
        c.execute("update chain_narrator set pid=null, tier='none', rule=?, score=?, how=? where rowid=?", (was[0], was[1], was[2], rid))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    """The answers and the possible men, at the places that are open and carry the same written name."""
    data = load() if data is None else data
    n = dict(picked=0, maybe=0, answered=0, gone=0, beside=0)
    c.execute("drop table if exists chain_narrator_maybe")
    c.execute(MAYBE)
    if not data:
        return n
    men, places = data["men"], data["places"]
    want = {m.group(1) for a in places for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    for aid, ps in places.items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        rows = c.execute("select rowid, i, k, pid, tier, rule, score, how, seq from chain_narrator where hrow=? and aid=? order by seq", (h, aid)).fetchall() if h else []
        for i, k, who, maybe in ps:
            r = next((r for r in rows if r[1] == i and r[2] == k), None)
            if r is None:                                                        # (the places of the chain have new numbers: the same name, if it stands there once)
                same = [r for r in rows if r[2] == k]
                r = same[0] if len(same) == 1 else None
            if r is None or r[4] != "none":
                n["gone" if r is None else "answered"] += 1
                continue
            j = rows.index(r)
            if who and any(x[3] == men[who[0]] for x in rows[max(0, j - 1):j + 2] if x is not r):
                n["beside"] += 1                                                 # (a rule has put the same man beside him since)
                continue
            if who:
                how = json.dumps(dict(src=RULE, p=who[1], model=data["models"][who[2]], was=[r[5], r[6], r[7]]), ensure_ascii=False, separators=(",", ":"))
                c.execute("update chain_narrator set pid=?, tier='suggested', rule=?, score=?, how=? where rowid=?", (men[who[0]], RULE, who[1], how, r[0]))
                n["picked"] += 1
            for o, (x, p) in enumerate(maybe or ()):
                c.execute("insert or ignore into chain_narrator_maybe values (?,?,?,?,?,?)", (h, aid, r[1], o, men[x], p))
            n["maybe"] += bool(maybe)
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import picked, steps
    return steps.run(picked, db, data, log)
