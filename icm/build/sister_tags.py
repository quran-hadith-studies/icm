"""data/sister_tags.json: what the other copies of a hadith say about a name its own chain leaves open or only suggests.

``python -m icm build sister-tags`` (a minute; run after ``chain-narrators``, before the next one) reads v02's table ``chain_narrator`` and
the hadith reader's families (``families.sqlite`` of quran_web: every hadith in one family of copies at most). A place of a hadith and a
place of another hadith of its family are sisters when the written name is the same and at least one settled neighbour is the same person
(or both neighbours are written the same way). When the settled sisters of a place are one person:

    sure    the table's own suggestion, found without the copies, is that very person: two witnesses (rule ``sister``, the middle level)
    fill    the table has nobody: the sisters' person as a suggestion (rule ``sister_name``)

and when the suggestion is another person the place is only listed (``external/icm/sister_disagree.tsv``) and keeps what it has.

An Imam as the only common neighbour says nothing about a name of one word.
Never evidence: a place these two rules settled themselves (they would vouch for each other at the next build). A sure place of an
earlier run stays while its sisters still name the person. A written name that is two persons in one hadith is left out.
"""
from __future__ import annotations

import collections
import itertools
import json
import os
import sqlite3
import time
from typing import Dict, Optional

from .. import config

OWN = ("sister", "sister_name")
SURE = ("exact", "auto")
# an Imam's record in Noor and in the KG (as the hadith reader joins them)
IMAMS = {3902: 5722, 1136: 1281, 1341: 1336, 4013: 5739, 5485: 7187, 2107: 2163, 5936: 7728, 4231: 5818, 5486: 36196, 4171: 54201, 4744: 6388}

_IMAM_IDS = {f"noor:{n}" for n in IMAMS}


def out_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sister_tags.json")


def families_path() -> str:
    return os.environ.get("ICM_FAMILIES_DB") or os.path.join(os.path.dirname(os.path.dirname(config.V02_DB)), "quran-web", "hadith", "v02", "families.sqlite")


def _ro(p: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True)


def same_person(version_db: Optional[str]) -> Dict[str, str]:
    """database id -> the id that stands for the man, where the databases hold him more than once (the merged narrator version)."""
    out: Dict[str, str] = {}
    if version_db and os.path.exists(version_db):
        for k, e, canon in _ro(version_db).execute("select e.kind, e.ext_id, p.canon from ext e join person p on p.id = e.person_id where p.n_ext > 1"):
            out[f"{k}:{e}"] = canon
    for n, k in IMAMS.items():
        out[f"noor:{n}"] = out[f"kg:{k}"] = f"noor:{n}"
    return out


def beside(a: tuple, b: tuple, short: bool = False) -> bool:
    """Do two places stand in the same company? ``a`` / ``b``: ((person or None, written key) before, … after). For a ``short`` name (one
    word) an Imam alone is no company: half the «إبراهيم» of the corpus stand before al-Sadiq."""
    same = [x[0] for x, y in zip(a, b) if x[0] and x[0] == y[0]]
    if len(same) == 2 or any(not (short and p in _IMAM_IDS) for p in same):
        return True
    return all(x[1] and x[1] == y[1] and not (x[0] and y[0]) for x, y in zip(a, b))


def places(db: sqlite3.Connection, fam: Dict[int, int], canon: Dict[str, str]) -> Dict[tuple, list]:
    """(family, written key) -> [(hadith, person as stored, tier, rule, company)] over the narrator places of the families' hadiths."""
    hid = {r: int(i) for r, i in db.execute("select rowid, id from hadith") if str(i).isdigit() and int(i) in fam}
    got = collections.defaultdict(list)
    man = lambda p: canon.get(p, p)
    for (hrow, _), g in itertools.groupby(db.execute("select hrow, aid, k, pid, role, tier, rule from chain_narrator where tier != 'frag' "
                                                     "order by hrow, aid, i"), lambda r: r[:2]):
        h = hid.get(hrow)
        if h is None:
            continue
        pl = list(g)
        for j, (_, _, k, pid, role, tier, rule) in enumerate(pl):
            if role != "narrator" or not k or tier == "anon":
                continue
            nb = tuple((None, None) if q is None or q[4] != "narrator" else (man(q[3]) if q[5] in SURE and q[3] and q[6] not in OWN else None, q[2])
                       for q in (pl[j - 1] if j else None, pl[j + 1] if j + 1 < len(pl) else None))
            got[fam[h], k].append((h, pid, tier, rule, nb))
    return got


def decide(group: list, canon: Dict[str, str], short: bool = False) -> Dict[int, tuple]:
    """hadith -> ("sure" | "fill" | "other", person, the copy, its own suggestion) for one written name of one family."""
    man = lambda p: canon.get(p, p)
    out: Dict[int, tuple] = {}
    bad = set()
    for h, pid, tier, rule, nb in group:
        if tier in SURE and rule not in OWN:
            continue
        votes = collections.defaultdict(collections.Counter)
        copy = {}
        for h2, p2, t2, r2, nb2 in group:
            if h2 != h and p2 and t2 in SURE and r2 not in OWN and beside(nb, nb2, short):
                votes[man(p2)][p2] += 1
                copy[man(p2)] = min(copy.get(man(p2), h2), h2)
        if len(votes) != 1:
            bad.add(h)                                               # (nobody, or the copies disagree)
            continue
        m, ids = next(iter(votes.items()))
        if pid and rule != "sister_name":
            v = ("sure" if man(pid) == m else "other", pid if man(pid) == m else min(ids, key=lambda x: (-ids[x], x)), copy[m], pid)
        else:
            v = ("fill", min(ids, key=lambda x: (-ids[x], x)), copy[m], None)
        if h in out and out[h][:2] != v[:2]:
            bad.add(h)
        out[h] = v
    for h, pid, tier, rule, _ in group:                              # the same name settled as another man in the same hadith
        if h in out and tier in SURE and pid and man(pid) != man(out[h][1]):
            bad.add(h)
    return {h: v for h, v in out.items() if h not in bad}


def run(src: Optional[str] = None, families: Optional[str] = None, dst: Optional[str] = None, log=print) -> dict:
    t0 = time.time()
    db = _ro(src or config.V02_DB)
    fam = dict(_ro(families or families_path()).execute("select hid, f from family"))
    canon = same_person(os.path.join(config.NARRATOR_VERSIONS_DIR, "v1m.sqlite"))
    pl = places(db, fam, canon)
    log(f"{len(pl)} names in {len(set(fam.values()))} families ({time.time() - t0:.0f}s)")
    kinds: Dict[str, dict] = dict(sure={}, fill={}, other={})
    refs: Dict[str, dict] = {}
    for (_, k), group in pl.items():
        if all(t in SURE and r not in OWN for _, _, t, r, _ in group):
            continue
        for h, (kind, pid, copy, own) in decide(group, canon, len(k.split()) == 1).items():
            kinds[kind].setdefault(str(h), {})[k] = pid if kind != "other" else (own, pid, copy)
            if kind != "other":
                refs.setdefault(str(h), {})[k] = f"v02:{copy}"
    n = {x: sum(len(v) for v in d.values()) for x, d in kinds.items()}
    note = ("What the other copies of a hadith say about a name (icm/build/sister_tags.py). v02 hadith id -> {written key: person}: «sure», the copies' "
            "person is the one the place's own evidence suggested (rule sister, middle level); «fill», the place had nobody (rule sister_name, a "
            "suggestion). «refs»: the copy. Only ids; made anew from the table chain_narrator at each run.")
    dst = dst or out_path()
    with open(dst + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(note=note, sure=dict(sorted(kinds["sure"].items())), fill=dict(sorted(kinds["fill"].items())), refs=dict(sorted(refs.items()))),
                  f, ensure_ascii=False, separators=(",", ":"))
    os.replace(dst + ".tmp", dst)
    if dst == out_path():
        with open(os.path.join(os.path.dirname(config.NAMES_DB), "sister_disagree.tsv"), "w", encoding="utf-8") as f:
            f.write("hadith\tname\tsuggested\tsister_person\tsister_hadith\n")
            f.writelines(f"{h}\t{k}\t{a}\t{b}\t{c}\n" for h, d in sorted(kinds["other"].items()) for k, (a, b, c) in d.items())
    log(f"{n} ({time.time() - t0:.0f}s) -> {dst}")
    return n
