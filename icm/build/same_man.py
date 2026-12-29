"""data/same_man.json: one man, two records: ``python -m icm build same-man`` (two minutes; after ``chain-narrators`` and the families, before sister-tags).

Noor and the knowledge graph (KG) each have their own Anas b. Malik. The merged narrator version (v1m) joins only the pairs whose fields agree
strictly (628); the hadiths themselves say more: when two copies of one hadith, one tagged by Noor and one by the KG, have the two records under the
same written name beside the same neighbour, the two are one man. A pair is taken when

    of all the families of copies that set the one record against anybody of the other database, nearly all set it against this one, and the same
    the other way (``enough``: 80% and a telling word common to both names, or 88% and any names, where five families and more have them; 75% and
    the word for three or four; for two all of them, and the same name and father; for one that too, and the merged version had proposed the pair), and
    neither is joined with someone else already (one to one), and their death years, where known, are near.

Of the first runs about 90 pairs were read by eye, and all 57 whose lines of names differ: two wrong (``NOT``).

Used by ``sister_tags.same_person`` (who counts as the same man when copies are compared) and by quran_web's ``build_hadith_chains.groups`` (one
page for one man). The table ``chain_narrator`` and the narrator wiki keep both ids.
"""
from __future__ import annotations

import collections
import json
import os
import sqlite3
import time
from typing import Dict, Optional

from .. import config, neighbours
from . import sister_tags as S

YEARS = 12
# read by eye among the pairs whose lines of names differ (55 of 57 are one man: «ابن أبي وقاص» is «ابن مالك»)
NOT = {frozenset(x) for x in (("kg:9982", "noor:545"),                      # أحمد بن عبيد بن إسماعيل (d. 345), أحمد بن عبيد بن ناصح
                              ("kg:30386", "noor:5433"))}                   # محمد بن غالب بن حرب, محمد بن عبد الله بن غالب
_COMMON = {"بن", "ابن", "ابو", "ابي", "عبد", "الله", "محمد", "احمد", "علي", "مولي", "بنت", "ام", "ال"}


def out_path() -> str:
    return S.SAME_MAN


def refused(version_db: str) -> set:
    """The pairs a person looked at and refused."""
    try:
        rows = S._ro(version_db).execute("select a, b from conflict where reason = 'manual_reject'").fetchall()
    except sqlite3.Error:
        return set()
    return {frozenset(r) for r in rows}


def proposed(version_db: str) -> set:
    """The pairs the merged version weighed and left apart for want of evidence."""
    try:
        return {frozenset(r) for r in S._ro(version_db).execute("select a, b from conflict where rule = 'noor_kg' and reason = 'threshold'")}
    except sqlite3.Error:
        return set()


def alike(a: str, b: str) -> int:
    """2 the same name and father, 1 a telling word in common, 0 neither."""
    bare = lambda p: {t[2:] if t.startswith("ال") and len(t) > 4 else t for t in neighbours.tokens(p)}
    x, y = neighbours._line(a), neighbours._line(b)
    if len(x) > 1 and len(y) > 1 and x[0] == y[0] and (x[1] == y[1] or y[1].startswith(x[1] + " ") or x[1].startswith(y[1] + " ")):
        return 2
    return 1 if (bare(a) & bare(b)) - _COMMON else 0


def enough(n: int, share: float, names: int, was_proposed: bool = False) -> bool:
    """Do ``n`` families, this ``share`` of all that have either record, prove the pair?"""
    if n >= 5:
        return share >= (0.8 if names else 0.88)
    if n >= 3:
        return share >= 0.75 and names > 0
    return share == 1 and names == 2 and (n == 2 or was_proposed)


def opposite(pl: dict, canon: Dict[str, str]) -> Dict[tuple, set]:
    """(KG record, Noor record) -> the families in which copies have them under one written name in the same company."""
    man = lambda p: canon.get(p, p)
    out = collections.defaultdict(set)
    for (f, k), g in pl.items():
        two = [[x for x in g if x[1] and x[2] in S.SURE and x[3] not in S.OWN and x[1].startswith(db)] for db in ("kg:", "noor:")]
        if not two[0] or not two[1] or k in S.RELATIVES or len(two[0]) * len(two[1]) > 20000:
            continue
        short = len(k.split()) == 1
        done = set()
        for h, p, _, _, nb in two[0]:
            for h2, q, _, _, nb2 in two[1]:
                if h == h2 or (p, q) in done:
                    continue
                nb1 = tuple((man(a) if a else None, b) for a, b in nb)
                nb3 = tuple((man(a) if a else None, b) for a, b in nb2)
                if S.beside(nb1, nb3, short) or all(x[1] and x[1] == y[1] for x, y in zip(nb1, nb3)):
                    done.add((p, q))
        for x in done:
            out[x].add(f)
    return out


def pick(opp: Dict[tuple, set], canon: Dict[str, str], death=lambda p: None, no: set = frozenset(), maybe: set = frozenset(), fits=alike) -> Dict[tuple, int]:
    """The pairs that are one man -> families."""
    a, b = collections.Counter(), collections.Counter()
    for (p, q), fs in opp.items():
        a[p] += len(fs)
        b[q] += len(fs)
    group = collections.defaultdict(set)
    for x, c in canon.items():
        group[c].add(x)
    taken = lambda x, db: any(y != x and y.startswith(db) for y in group.get(canon.get(x, x), ()))
    out = {}
    for (p, q), fs in sorted(opp.items(), key=lambda x: (-len(x[1]), x[0])):
        n = len(fs)
        share = min(n / a[p], n / b[q])
        if share < 0.75 or canon.get(p, p) == canon.get(q, q) or taken(p, "noor:") or taken(q, "kg:") or frozenset((p, q)) in no:
            continue
        x, y = death(p), death(q)
        if x and y and abs(x - y) > YEARS or not enough(n, share, fits(p, q), frozenset((p, q)) in maybe):
            continue
        out[p, q] = n
    return out


def run(src: Optional[str] = None, families: Optional[str] = None, dst: Optional[str] = None, log=print) -> dict:
    from ..identity import _death
    t0 = time.time()
    version = os.path.join(config.NARRATOR_VERSIONS_DIR, "v1m.sqlite")
    canon = S.same_person(version, joined=False)
    pl = S.places(S._ro(src or config.V02_DB), dict(S._ro(families or S.families_path()).execute("select hid, f from family")), {})
    no, maybe, all_ = refused(version) | NOT, proposed(version), {}
    for turn in range(3):                                            # (each turn the neighbours joined before help the next names)
        new = {x: n for x, n in pick(opposite(pl, canon), canon, _death, no, maybe).items() if x not in all_}
        log(f"[{time.time() - t0:.0f}s] turn {turn + 1}: {len(new)} pairs")
        all_.update(new)
        for p, q in new:
            c, old = canon.get(q, q), canon.get(p, p)
            for x in [x for x, y in canon.items() if y == old] + [p]:
                canon[x] = c
            canon[q] = c
        if len(new) < 20:
            break
    note = ("KG record -> [the Noor record of the same man, families of copies that have both under one written name in the same company] "
            "(icm/build/same_man.py). Made anew from the table chain_narrator at each run.")
    with open((dst or out_path()) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(note=note, same={p: [q, n] for (p, q), n in sorted(all_.items(), key=lambda x: -x[1])}), f, ensure_ascii=False, separators=(",", ":"))
    os.replace((dst or out_path()) + ".tmp", dst or out_path())
    log(f"{len(all_)} men -> {dst or out_path()}")
    return all_


if __name__ == "__main__":
    run()
