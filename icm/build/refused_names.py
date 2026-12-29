"""data/refused_names.json: persons a written name does not name, though a rule once gave them to it: ``python -m icm build refused-names``
(about 40 seconds; after ``chain-narrators``).

A copy of a hadith may have another man at the same place («محمد بن قيس» here, محمد بن مسلم there), and what is carried over from it is then not
the man written here. Such a pair contradicts itself: neither the person's line of fathers nor any other form of his fits the written name and
father. But a second name contradicts too («يزيد بن أبي حبيب» is يزيد بن سويد), so a pair is refused only when the sources' own links and our sure
places both (nearly) never read the name so (``RARE``), among at least ``LEAST`` places of that name. ``slip``: the two names differ by a letter or two
(«الحسن»/«الحسين»), which may be a copyist's slip, and the person stays as a suggestion; ``no``: another man altogether.

A pair once refused stays in the file: after a new build the table no longer holds it.
"""
from __future__ import annotations

import collections
import json
import os
from typing import Dict, List, Optional

from .. import config, widefit
from .sister_tags import _ro, same_person

LEAST, RARE = 5, 0.2
# a person put on the very place by a reader, or a rule that looks for a name written otherwise on purpose
OWN_WORD = {"manual", "manual_place", "manual_unsure", "gpt_research", "gpt_research_unsure", "gpt_cited", "stated", "like_written", "book_cited"}


def out_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "refused_names.json")


def _near(a: str, b: str) -> bool:
    """One letter apart, or the same letters with other dots."""
    return a == b or widefit._ed1(a, b) or widefit.rasm(a) == widefit.rasm(b) or a.replace("ابو_", "") == b.replace("ابو_", "")


def verdict(line: List[str], own: List[str], forms: List[List[str]]) -> Optional[str]:
    """The written name and fathers against a person's: None when they fit (or nothing can be said), else ``slip`` / ``no``."""
    if len(line) < 2 or len(own) < 2:
        return None
    a, b = line[0], line[1]
    fits = lambda l: bool(l) and widefit._eq(a, l[0]) and any(widefit._eq(b, y) for y in l[1:])
    if fits(own) or any(fits(f) for f in forms):
        return None
    return "slip" if _near(a, own[0]) and any(_near(b, y) for y in own[1:3]) or a == own[1] and b == own[0] else "no"


def refuse(places, look, canon: Optional[Dict[str, str]] = None) -> Dict[str, Dict[str, str]]:
    """[(name, person, tier, rule, places)] -> {name: {person: verdict}}; ``look(name, person)`` is ``verdict`` with the names looked up."""
    man = lambda p: (canon or {}).get(p, p)
    linked, sure, seen = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter), collections.defaultdict(set)
    for k, p, tier, rule, n in places:
        if tier in ("exact", "auto"):
            sure[k][p] += n
            if tier == "exact" and not rule:
                linked[k][p] += n
        if tier != "exact" and rule not in OWN_WORD:
            seen[k].add(p)
    out: Dict[str, Dict[str, str]] = {}
    for k, ps in seen.items():
        for p in ps:
            db = p.split(":")[0]
            total = lambda c: sum(n for q, n in c.items() if q.split(":")[0] == db)
            his = lambda c: sum(n for q, n in c.items() if man(q) == man(p))
            a, l = total(sure[k]), total(linked[k])
            if a < LEAST or his(sure[k]) >= RARE * a or l and his(linked[k]) >= RARE * l:
                continue
            v = look(k, p)
            if v:
                out.setdefault(k, {})[p] = v
    return out


def run(path: Optional[str] = None, log=print) -> dict:
    idx = widefit.index()[0]
    shapes: Dict[str, Optional[list]] = {}

    def look(k, p):
        x = idx.get(p)
        if not x:
            return None
        if k not in shapes:
            s = widefit.shape(k)
            shapes[k] = s["line"] if s and s["form"] == "name" else None
        return verdict(shapes[k], x["L"], x["F"]) if shapes[k] else None
    q = "select k,pid,tier,rule,count(*) from chain_narrator where k like '% بن %' and pid is not null and role='narrator' group by 1,2,3,4"
    new = refuse(_ro(path or config.V02_DB).execute(q), look, same_person(os.path.join(config.NARRATOR_VERSIONS_DIR, "v1m.sqlite")))
    old = json.load(open(out_path(), encoding="utf-8")) if os.path.exists(out_path()) else {}
    for k, ps in new.items():
        old.setdefault(k, {}).update(ps)
    with open(out_path(), "w", encoding="utf-8") as fh:
        json.dump(dict(sorted(old.items())), fh, ensure_ascii=False, indent=0, sort_keys=True)
    res = dict(new=sum(map(len, new.values())), pairs=sum(map(len, old.values())), slips=sum(v == "slip" for x in old.values() for v in x.values()))
    log(res)
    return res


if __name__ == "__main__":
    run()
