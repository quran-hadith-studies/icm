"""The narrators of all copies of a hadith laid side by side: ``python -m icm build merged`` (after ``regained``, before ``roads``). A copy is another hadith of the family with nearly the same text (85% of its word pairs, honorifics
and the free «و» left out) whose isnad has the same name at the same place: the whole isnad written the same, or both neighbours the same man or name. Where Noor or the Ifta tagged that name by hand, their man counts here too:
    merged_same   he is the man we had as a suggestion: sure now
    merged        he is another man than ours, or we had nobody: a suggestion. For open names our own sure man in a copy counts as well
Not taken: a man whom the written name does not fit while ours does, «أبيه» beside another son, a man who stands in the chain already, a place settled by hand or by other copies. Asked about hand-tagged names with their own tag left
out, the copies name the same man in 99.8% or more (external/icm/merged/measure.py). The places: data/merged_names.json, and the Ifta's in external/icm/ifta/ifta_merged.json; made by external/icm/merged/make.py.
    merged_added  he is not in our list at all, but his name stands in our words at that place («سأل أبو حنيفة أبا جعفر محمد بن النعمان»): a new place, a suggestion. Of two hand-tagged copies both have such a man in 94%; by the
                  word before his name (ends.py: «سألت» 100%, «في» 29%) the others are left out. data/merged_added.json, external/icm/ifta/ifta_merged_added.json; gaps.py, added.py
A place our rules read otherwise since is left as it is. Every place keeps what it was in ``how``."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, Optional

from . import ifta, paths, rijal

RULE, SAME, ADDED, BASE = "merged", "merged_same", "merged_added", 1800
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "merged_names.json")
TAGGED = os.path.join(os.path.dirname(ifta.DATA), "ifta_merged.json")
NEW = os.path.join(os.path.dirname(DATA), "merged_added.json")
NEW_TAGGED = os.path.join(os.path.dirname(ifta.DATA), "ifta_merged_added.json")
_AID = re.compile(r"v02:(\d+)#")


def take_out(c: sqlite3.Connection) -> int:
    n = paths.take_out(c, ADDED)
    for rid, how in c.execute("select rowid, how from chain_narrator where rule in (?, ?)", (RULE, SAME)).fetchall():
        c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*json.loads(how)["was"], rid))
        n += 1
    return n


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    """``data``: {"copies" / "ifta": {"men": [id, …], "places": {chain: [[number, key, our man before or None, the copies' man, the copy, 0 same / 1 other / 2 open], …]}}}"""
    data = dict(ifta=rijal.load(TAGGED), copies=rijal.load(DATA), ifta_new=rijal.load(NEW_TAGGED), new=rijal.load(NEW)) if data is None else data
    n = dict(same=0, other=0, filled=0, there=0, gone=0, added=0, beside=0, no_place=0)
    want = {m.group(1) for d in data.values() for a in [*(d or {}).get("places", ()), *(d or {}).get("added", ())] for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want} if want else {}
    for src, d in data.items():
        for aid, ps in (d or {}).get("places", {}).items():
            m = _AID.match(aid)
            h = hrow.get(m.group(1)) if m else None
            rows = [list(r) for r in c.execute("select rowid, i, k, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? and role='narrator'", (h, aid))] if h else []
            for i, key, ours, who, copy, kind in ps:
                r = next((r for r in rows if r[1] == i and r[2] == key and (None if r[3] == "none" else r[3]) == ours and r[4] not in ("exact", "frag")), None)
                if r is None or kind == 0 and r[4] != "suggested":
                    n["gone"] += 1
                    continue
                pid = d["men"][who]
                if kind and any(x is not r and x[4] != "frag" and x[3] == pid for x in rows):
                    n["there"] += 1
                    continue
                how = json.dumps(dict(src=src, copy=copy, was=r[3:]), ensure_ascii=False, separators=(",", ":"))
                r[3:] = [pid if kind else r[3], "suggested" if kind else "auto", RULE if kind else SAME, None, how]
                c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*r[3:], r[0]))
                n[("same", "other", "filled")[kind]] += 1
    for x, (src, d) in enumerate((s, d) for s, d in data.items() if (d or {}).get("added")):           # (two sources may speak of one chain: numbers of their own)
        for aid, new in d["added"].items():
            m = _AID.match(aid)
            h = hrow.get(m.group(1)) if m else None
            if h is None:
                n["no_place"] += 1
                continue
            have = {r[0] for r in c.execute("select pid from chain_narrator where hrow=? and aid=? and tier != 'frag'", (h, aid))}
            got = ifta._add(c, h, aid, [a for a in new if d["men"][a[5]] not in have], d["men"], ADDED, BASE + 50 * x, "ifta" if src.startswith("ifta") else "copies")
            n["added"] += got["added"]
            n["beside"] += got["beside"]
            n["no_place"] += got["gone"]
    for rid, how in c.execute("select rowid, how from chain_narrator where rule=?", (ADDED,)).fetchall():      # (the votes are the copy he comes from)
        h = json.loads(how)
        c.execute("update chain_narrator set how=? where rowid=?", (json.dumps(dict(src=h["src"], copy=h["n"]), separators=(",", ":")), rid))
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import merged, steps
    return steps.run(merged, db, data, log)
