"""Men whose names stand in our own isnad and whom no list has: ``python -m icm build written`` (after ``sourced``, before ``roads``). Noor's record of an isnad sometimes lost words, and ``identity._filled`` leaves a gap alone as soon as anything
beside it is unclear. Found by laying every list on the words of its isnad (external/icm/gaps/gaps2.py), a name of ours that stands nowhere in the same gap counting as the same man written otherwise:
    written_and     he stands beside one of ours: «زرارة و محمد بن مسلم و أبي بصير» (``term`` «و», so ``roads`` lets them narrate side by side)
    written_imam    an Imam in «عن أبيه … عن أبيه …»: known by his place in the row
    written_letter  the man an Imam answers in a letter: «كتب الرضا إلى محمد بن سنان فيما كتب من جواب مسائله»
    written_one     one more «عن فلان» between two of ours, or behind the last; only where he is known beside them
Three more kinds are wrong persons the words themselves correct (``places``; what stood there is kept in ``how``; never a hand tag):
    written_row     right behind an Imam: «أبيه» is his father, and his father's full name is his father (800439377: علي بن الحسين behind al-Baqir was Ibn Babawayh's father)
    written_spoken  the same inside the Imam's own words: «إن أبي حدثني عن أبيه عن جده عن علي»
    written_book    a man who died long after the book's author, where the book has the same name beside the same man by hand for another («أبي و محمد بن الحسن» in al-Saduq is Ibn al-Walid, not al-Tusi)
And a whole chain: ``written_chain``, where the source's chain belongs to another text (most of its names stand nowhere, and others stand there): the isnad as our own reader has it, chain «#w» beside the source's, which stays (misfit.py).
Who an added man is, is said by the sure places of the whole table with the same name and the same neighbours (link.py); where they do not agree the name stands alone, without a man. Always a suggestion. No number moves: 1770 + n.
data/written_names.json, added: chain -> [[number and key of the place he stands beside, 1 behind it / -1 before it, name, key, man or -1, rule], …] in the order of the text; places: chain -> [[number, key, our man, the man, kind], …]; chains: chain -> [[number, role, kind, name, clean, key, term, man or -1], …]; made by external/icm/gaps (make.py, wrong.py, misfit.py, data.py)."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import paths, rijal

CHANGED = ("written_row", "written_spoken", "written_book")
RULES, BASE, MOST = ("written_and", "written_imam", "written_letter", "written_one"), 1770, 30
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "written_names.json")
_AID = re.compile(r"v02:(\d+)#")


def take_out(c: sqlite3.Connection) -> int:
    n = sum(paths.take_out(c, r) for r in RULES) + c.execute("delete from chain_narrator where rule='written_chain'").rowcount
    for rid, how in c.execute("select rowid, how from chain_narrator where rule in (?, ?, ?)", CHANGED).fetchall():
        c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*json.loads(how)["was"], rid))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = (rijal.load(DATA) if data is None else data) or {}
    n = dict(added=0, open=0, chains=0, gone=0, there=0, changed=0, read=0)
    want = {_AID.match(a).group(1) for a in [*data.get("added", ()), *data.get("places", ()), *data.get("chains", ())]}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want} if want else {}
    for aid, ps in data.get("places", {}).items():
        h = hrow.get(_AID.match(aid).group(1))
        for i, k, ours, who, rule in ps:
            r = c.execute("select rowid, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? and i=? and k=?", (h, aid, i, k)).fetchone() if h else None
            if r is None or r[1] != ours or r[2] not in ("auto", "suggested"):
                n["gone"] += 1
                continue
            c.execute("update chain_narrator set pid=?, tier='suggested', rule=?, score=null, how=? where rowid=?", (data["men"][who], CHANGED[rule], json.dumps(dict(was=r[1:]), ensure_ascii=False), r[0]))
            n["changed"] += 1
    for aid, els in data.get("chains", {}).items():
        h = hrow.get(_AID.match(aid).group(1))
        if h:
            c.executemany("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, clean, k, term, pid, tier, rule) values (?,?,?,?,'text',?,?,?,?,?,?,?,?,'written_chain')",
                          [(h, aid, i, q, role, kind, name, clean, key, term, data["men"][who] if who >= 0 else None, "none" if who < 0 else "exact" if role == "collector" else "suggested") for q, (i, role, kind, name, clean, key, term, who) in enumerate(els)])
            n["read"] += 1
    for aid, new in data.get("added", {}).items():
        h = hrow.get(_AID.match(aid).group(1))
        rows = [list(r) for r in c.execute("select i, k, pid, seq, src, tier from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
        put, last = 0, {}
        for q, (i, k, side, name, key, who, rule) in enumerate(new[:MOST]):
            at = next((x for x, r in enumerate(rows) if (r[0], r[1]) == (i, k)), None)
            if at is None:                                                       # (a rule reads the place otherwise since)
                n["gone"] += 1
                continue
            pid = data["men"][who] if who >= 0 else None
            if any(r[5] != "frag" and (pid and r[2] == pid or not pid and r[1] == key) for r in rows):
                n["there"] += 1
                continue
            z = (last.get((i, k), at) + 1) if side > 0 else at                   # behind those put in behind the same place
            if z < len(rows):
                seq = rows[z][3]
                c.execute("update chain_narrator set seq=seq+1 where hrow=? and aid=? and seq>=?", (h, aid, seq))
                for r in rows[z:]:
                    r[3] += 1
            else:
                seq = rows[-1][3] + 1
            rows.insert(z, [BASE + q, key, pid, seq, rows[at][4], "suggested"])
            last = {a: b + (b >= z) for a, b in last.items()}
            if side > 0:
                last[i, k] = z
            rule = RULES[rule]
            c.execute("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, clean, k, term, pid, tier, rule) values (?,?,?,?,?,'narrator','name',?,?,?,?,?,?,?)",
                      (h, aid, BASE + q, seq, "text", name, name, key, "و" if rule == "written_and" else None, pid, "suggested" if pid else "none", rule))
            put += 1
            n["added" if pid else "open"] += 1
        n["chains"] += bool(put)
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import steps, written
    return steps.run(written, db, data, log)
