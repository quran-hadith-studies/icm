"""The narrators the Saudi Ifta's «جامع السنة» tags by hand in the same hadith: ``python -m icm build ifta`` (a minute; after the rules, before ``picked``).

Its 33 Sunni books hold 257,840 hadiths in which every name carries the number of a man (sunna.alifta.gov.sa; the files are Jehad Oumer's on Kaggle, «Ifta Hadith Isnad Linked Graph Data», CC BY-NC-SA 3.0 IGO,
and «Ifta Sunnah Hadith & Narrators Dataset», CC BY-SA 4.0). external/icm/ifta lays them on our copies of these books, name beside name; which of our persons a number is, the places both know say (two
hadiths or more, four of five the same man; the hadith itself left out). On the names we were sure of it names the same man in 99.4%, so it is a witness of its own.

What it does at a place (``what``):
    fill    the name was open: he is put in, a suggestion (rule ``ifta``)
    other   we had a suggestion, it names another man: he takes the place, a suggestion (``ifta``)
    same    it names the man we suggested: he is no suggestion any more (``ifta_same``, the middle level)
    wrong   we were sure, it names another man, and he is the one who stands beside these neighbours in the corpus, ours is not: he takes the place, a suggestion (``ifta_other``)
    doubt   we were sure, it names another man, and the neighbours do not tell who is right: our man stays, as a suggestion (``ifta_doubt``)
    added   it has a man in the path of transmitters whom our chain lacks, and his name stands in our own text there: a new place, a suggestion (``ifta_added``; number 1500 + n: no other number moves)
And in the copies of these hadiths in other books (``copies``, ifta_copies.json; the witness is a man of the Ifta at the same written name in the same company, build/sister_tags.py; asked about the Ifta's
own places, its word there left out, this names its man in 97-100%):
    copy_fill, copy_other   as fill and other (rule ``ifta_copy``, a suggestion)
    copy_same               as same (``ifta_copy_same``, the middle level)
Every place keeps what it was in ``how``, so it can be taken out. An answer holds while the place has the written name it was found with; where we were sure, also the man. The data file is not in the repository (the licence
of the source: non-commercial, share alike); without it nothing happens."""
from __future__ import annotations

import itertools
import json
import os
import re
import sqlite3
from typing import Dict, Optional


RULES = {"fill": "ifta", "other": "ifta", "same": "ifta_same", "wrong": "ifta_other", "doubt": "ifta_doubt", "copy_fill": "ifta_copy", "copy_other": "ifta_copy", "copy_same": "ifta_copy_same"}
LEVEL = {"fill": "none", "copy_fill": "none", "other": "suggested", "same": "suggested", "copy_other": "suggested", "copy_same": "suggested"}      # what the place must be before (else: sure)
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "external", "icm", "ifta", "ifta_names.json")
COPIES = "ifta_copies.json"                                                      # (beside DATA)
ADDED, BASE = "ifta_added", 1500
RELATIVES = {"ابی", "ابیه", "ابیها", "جده", "جدی", "جدته", "جدتی", "عمه", "عمی", "امه", "امی", "خاله", "خالی", "اخیه", "اخی", "ابوه", "اباه"}
_AID = re.compile(r"v02:(\d+)#")


def load(path: Optional[str] = None) -> dict:
    p = path or DATA
    d = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    q = os.path.join(os.path.dirname(p), COPIES)
    if d and os.path.exists(q):
        d["copies"] = json.load(open(q, encoding="utf-8"))
    return d


def take_out(c: sqlite3.Connection) -> int:
    """Every place answered here is as the rules left it."""
    n = 0
    for rid, how in c.execute(f"select rowid, how from chain_narrator where rule in ({','.join('?' * len(set(RULES.values())))})", sorted(set(RULES.values()))).fetchall():
        c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=?, how=? where rowid=?", (*json.loads(how)["was"], rid))
        n += 1
    for hrow, aid, seq, rid in c.execute("select hrow, aid, seq, rowid from chain_narrator where rule=? order by hrow, aid, seq desc", (ADDED,)).fetchall():
        c.execute("delete from chain_narrator where rowid=?", (rid,))
        c.execute("update chain_narrator set seq=seq-1 where hrow=? and aid=? and seq>?", (hrow, aid, seq))
        n += 1
    return n


def _add(c: sqlite3.Connection, h: int, aid: str, new: list, men: list, rule: str = ADDED, base: int = BASE, src: str = "ifta") -> Dict[str, int]:
    """New places in one chain: ``new`` = [number and written name of the place he stands behind (or before: side -1), name, key, man, votes, «و»?, named again?], in the order of the text."""
    n = dict(added=0, gone=0, beside=0)
    for q, (i, k, side, name, key, who, votes, par, *again) in enumerate(new):
        rows = c.execute("select rowid, i, k, pid, seq, rule, term from chain_narrator where hrow=? and aid=? order by seq", (h, aid)).fetchall()
        at = next((x for x, r in enumerate(rows) if r[1] == i and r[2] == k), None)
        if at is None:
            n["gone"] += 1
            continue
        z = at + (side > 0)
        while side > 0 and z < len(rows) and (rows[z][5] == rule or rows[z][6] == "و"):                # (behind those already put in there, and behind «الزهري وقتادة»)
            z += 1
        if not again and any(r[3] == men[who] or r[2] == key for r in rows[max(0, z - 1):z + 1]) or any(r[1] == base + q for r in rows):
            n["beside"] += 1
            continue
        seq = rows[z][4] if z < len(rows) else rows[-1][4] + 1
        c.execute("update chain_narrator set seq=seq+1 where hrow=? and aid=? and seq>=?", (h, aid, seq))
        c.execute("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, clean, k, term, pid, tier, rule, how) values (?,?,?,?,?,'narrator',?,?,?,?,?,?,'suggested',?,?)",
                  (h, aid, base + q, seq, src, "relative" if name in RELATIVES else "name", name, name, key, "و" if par else None, men[who], rule, json.dumps(dict(src=src, n=votes), separators=(",", ":"))))
        n["added"] += 1
    return n


def _put(c: sqlite3.Connection, places: dict, men: list, hrow: Dict[str, int], n: Dict[str, int]) -> None:
    """The answers for places that are there: chain -> [number, written name, what, the man, the man we had, witnesses]."""
    for aid, ps in places.items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        rows = [list(r) for r in c.execute("select rowid, i, k, pid, tier, rule, score, how from chain_narrator where hrow=? and aid=? order by seq", (h, aid))] if h else []
        for i, k, what, who, had, votes in ps:
            r = next((r for r in rows if r[1] == i and r[2] == k), None)
            if r is None:                                                        # (the places of the chain have new numbers: the same name, if it stands there once)
                same = [r for r in rows if r[2] == k]
                r = same[0] if len(same) == 1 else None
            if r is None:
                n["gone"] += 1
                continue
            if what in LEVEL and r[4] in ("none", "suggested") and r[5] not in RULES.values() and r[3] != (None if had is None else men[had]):
                what = ("copy_" if what.startswith("copy_") else "") + ("fill" if not r[3] else "same" if r[3] == men[who] else "other")      # (our own reading is another one since: his man is the same)
            elif r[3] != (None if had is None else men[had]):
                n["changed"] += 1                                                # (sure since, or a rule reads the place otherwise)
                continue
            level = LEVEL.get(what)
            if (r[4] != level if level else r[4] not in ("exact", "auto")) or r[5] in RULES.values():
                n["changed"] += 1                                                # (a rule reads the place otherwise since)
                continue
            j = rows.index(r)
            if what not in ("same", "doubt", "copy_same") and any(x[3] == men[who] for x in rows[max(0, j - 1):j + 2] if x is not r):
                n["beside"] += 1
                continue
            keep = what in ("same", "doubt", "copy_same")
            how = json.dumps(dict(src="ifta", n=votes, him=men[who], was=r[3:8]), ensure_ascii=False, separators=(",", ":"))
            r[3:6] = [r[3] if keep else men[who], "auto" if what in ("same", "copy_same") else "suggested", RULES[what]]
            c.execute("update chain_narrator set pid=?, tier=?, rule=?, score=null, how=? where rowid=?", (r[3], r[4], r[5], how, r[0]))
            n[what] += 1


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = load() if data is None else data
    n = dict(fill=0, other=0, same=0, wrong=0, doubt=0, added=0, copy_fill=0, copy_other=0, copy_same=0, gone=0, changed=0, beside=0)
    if not data:
        return n
    men, copies = data["men"], data.get("copies") or dict(men=[], places={})
    want = {m.group(1) for a in itertools.chain(data["places"], data.get("added", ()), copies["places"]) for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want}
    _put(c, data["places"], men, hrow, n)
    for aid, new in data.get("added", {}).items():
        m = _AID.match(aid)
        if m and m.group(1) in hrow:
            for x, y in _add(c, hrow[m.group(1)], aid, new, men).items():
                n[x] += y
    _put(c, copies["places"], copies["men"], hrow, n)
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import ifta, steps
    return steps.run(ifta, db, data, log)
