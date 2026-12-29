"""data/stated_names.json: who the narrators are whom a source states beside its hadiths (``icm.rawi``), from whom the same written name means at the end of the
isnads of the non-Shia books (sure places of ``chain_narrator``), the databases' doubles counted as one man.

    python -m icm.build.stated HUB.sqlite [VERSION.sqlite]        (HUB: table r(rawi), the field of every raw record)"""
from __future__ import annotations

import collections
import json
import sqlite3
import sys
import time
from typing import Dict

from .. import config, names, rawi
from .sister_tags import same_person

SHARE, NEED = 0.95, 3


def ends(db: str, canon: Dict[str, str]):
    """written name -> Counter(man) at the end of an isnad / anywhere, and man -> the id most used for him in these books."""
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    last, anyw, ids = (collections.defaultdict(collections.Counter) for _ in range(3))
    prev = None
    for r in c.execute("""select n.hrow, n.aid, n.k, n.pid, n.tier from chain_narrator n join hadith h on h.rowid = n.hrow where n.i > 0 and n.i < 300 and n.role = 'narrator'
                          and n.tier <> 'frag' and (n.rule is null or n.rule <> 'stated') and (h.book like 'dorar%' or h.book like 'sunnah%' or h.book like 'rezwan%' or h.book like 'hadithai%')
                          order by n.hrow, n.aid, n.i"""):
        sure = r[4] in ("exact", "auto")
        if prev and prev[:2] != r[:2] and prev[4] in ("exact", "auto"):
            last[prev[2]][canon.get(prev[3], prev[3])] += 1
        prev = r
        if sure:
            anyw[r[2]][canon.get(r[3], r[3])] += 1
            ids[canon.get(r[3], r[3])][r[3]] += 1
    return last, anyw, ids


KUNYA = {names.written_key(x) for x in ("أبو", "أم", "ابن", "عم", "جد", "والد", "بنت")}
WIFE = names.written_key("أم المؤمنين").split()


def who(k: str, last, anyw, ids):
    """(man, share, n, where) or None. A longer writing («مالك بن نضلة الجشمي», «أم حبيبة أم المؤمنين») is read by its beginning, a kunya only before «أم المؤمنين»:
    «أبو سعيد الأعشم» is not al-Khudri. The Shia database's own man is no rival here: he is the same man once more, or stands in the Shia books («جابر» الجعفي)."""
    w = k.split()
    kg = lambda p: any(x.startswith("kg:") for x in ids[p])
    for cut in range(0, max(1, min(4, len(w) - 1))):
        left = w[:len(w) - cut]
        if cut and w[len(w) - cut:] != WIFE and (w[0] in KUNYA or len(left) < 3 or left[-1] in ("بن", "ابن", "ابو", "ام", "عبد", "بنت")):
            continue
        for name, t, need in (("last", last, NEED), ("any", anyw, NEED + 3)):
            c = {p: m for p, m in (t.get(" ".join(left)) or {}).items() if kg(p)}
            n = sum(c.values())
            if n >= need * (2 if cut else 1):
                p, m = max(c.items(), key=lambda x: x[1])
                return (p, m / n, n, name + (f"-{cut}" if cut else "")) if m / n >= (0.98 if cut else SHARE) else None
    return None


def run(hub: str, version: str = None, log=print, got=None) -> dict:
    t = time.time()
    last, anyw, ids = got or ends(config.V02_DB, same_person(version))
    count: collections.Counter = collections.Counter()
    for (x,) in sqlite3.connect(hub).execute("select rawi from r where source = 'dorar' and rawi is not null"):
        for m in rawi.men(x):
            if m["kind"] == "name":
                count[names.written_key(m["name"])] += 1
    out, st = {}, collections.Counter()
    for k, n in count.items():
        w = who(k, last, anyw, ids)
        st["settled" if w else "open"] += n
        if w:
            out[k] = dict(id=ids[w[0]].most_common(1)[0][0], share=round(w[1], 4), n=w[2], by=w[3])
    old = json.load(open(rawi.HERE, encoding="utf-8")) if __import__("os").path.exists(rawi.HERE) else {}
    hand = old.get("hand", {})
    for k, v in hand.items():
        out[names.written_key(k)] = dict(id=v["id"], by="hand")
    json.dump(dict(about="who the narrators stated beside a hadith (Dorar's «الراوي») are; built by icm.build.stated; «hand» is kept", hand=hand, names=dict(sorted(out.items()))),
              open(rawi.HERE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    log(st, len(out), "names", f"{time.time() - t:.0f}s")
    return dict(count=count, out=out, last=last, anyw=anyw)


if __name__ == "__main__":
    run(*sys.argv[1:3])
