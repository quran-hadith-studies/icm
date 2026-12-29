"""data/fathers.json: whose son is whose father, by the sources' own links: ``python -m icm build fathers`` (a minute; after ``chain-narrators``).

Noor and hadith.ai link many an «أبيه» to its person. A son whose «أبيه» they link at least ``LEAST`` times, ``SHARE`` of them to one man, has that
man for a father wherever he stands (each such place hidden and asked of the others: 99.9% of 53,165). ``identity._father_known`` uses it where the
father counted from pairs and names is another man («أحمد بن محمد بن عيسى عن أبيه» is no محمد بن أبي عمير), or nobody.
"""
from __future__ import annotations

import collections
import json
import os
from typing import Dict, Optional

from .. import config
from .sister_tags import SURE, _ro, same_person

LEAST, SHARE = 2, 0.9
FATHER_KEYS = ("ابيه", "ابوه", "ابو")                           # («أبي» alone is kept under the key «ابو»)


def out_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fathers.json")


def table(pairs, canon: Dict[str, str]) -> Dict[str, list]:
    """[(son, father)] of linked places -> {son (every id he is written under): [father, places]}."""
    man = lambda p: canon.get(p, p)
    got, raw, ids = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter), collections.defaultdict(set)
    for s, f in pairs:
        got[man(s)][man(f)] += 1
        raw[man(s), man(f)][f] += 1
        ids[man(s)].add(s)
    out = {}
    for s, c in got.items():
        f, n = c.most_common(1)[0]
        if sum(c.values()) >= LEAST and n >= SHARE * sum(c.values()) and f != s:
            for i in ids[s] | {s}:
                out[i] = [raw[s, f].most_common(1)[0][0], n]
    return dict(sorted(out.items()))


def run(src: Optional[str] = None, dst: Optional[str] = None, log=print) -> dict:
    db = _ro(src or config.V02_DB)
    q = ("select p.pid, f.pid from chain_narrator f join chain_narrator p on p.hrow = f.hrow and p.aid = f.aid and p.i = f.i - 1 "
         "where f.k in (?,?,?) and f.role = 'narrator' and f.tier = 'exact' and f.i < 480 and p.role = 'narrator' and p.tier in (?,?) and p.pid is not null and f.pid is not null")
    t = table(db.execute(q, FATHER_KEYS + SURE), same_person(os.path.join(config.NARRATOR_VERSIONS_DIR, "v1m.sqlite")))
    note = ("Son -> [his father, linked places]: the «أبيه» after a settled narrator that Noor or hadith.ai links themselves (icm/build/fathers.py). "
            "Only ids; made anew from the table chain_narrator at each run.")
    with open((dst or out_path()) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(note=note, fathers=t), f, ensure_ascii=False, separators=(",", ":"))
    os.replace((dst or out_path()) + ".tmp", dst or out_path())
    log(f"{len(t)} sons -> {dst or out_path()}")
    return t


if __name__ == "__main__":
    run()
