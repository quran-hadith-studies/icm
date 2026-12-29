"""How many of the persons a hadith names have a place of ours, and what the independent readers saw: ``python -m icm.build.gold_score [--use score] [--models A,B] [--show]``.

The truth is ``tests/gold_narrators.json`` (400 hadiths read by eye). Of the half «score» only the numbers are printed, never the cases: they must stay unread, or the number stops being honest."""
from __future__ import annotations

import argparse
import collections
import json
import os
import sqlite3

from .. import config, identity
from . import reader_diff as R

GOLD = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tests", "gold_narrators.json")


def score(use=None, models=(), show=False, src=None, places=None) -> dict:
    db = sqlite3.connect(f"file:{src or config.V02_DB}?mode=ro", uri=True)
    rd = sqlite3.connect(f"file:{R.DB}?mode=ro", uri=True) if models else None
    n = collections.defaultdict(collections.Counter)
    for g in json.load(open(GOLD))["hadiths"]:
        if use and g["use"] != use:
            continue
        row, s, m = db.execute("select rowid, coalesce(sanad,''), substr(coalesce(matn,''),1,1500) from hadith where id=?", (g["id"],)).fetchone()
        pl = places[row] if places is not None else db.execute("select i, role, kind, name, tier, pid from chain_narrator where hrow=? order by aid, seq", (row,)).fetchall()
        keys = R.keys_of(s, m)
        good = [p for p in pl if p[4] != "frag"]
        at = R.lay(keys, [R.words(p[3]) for p in good]); pk = [" ".join(R.words(p[3])) for p in good]
        ga = R.lay(keys, [R.words(x["n"]) for x in g["names"]]); gk = [" ".join(R.words(x["n"])) for x in g["names"]]
        reads = {q: [" ".join(R.words(y)) for y in json.loads(z)] for q in models for (z,) in rd.execute("select r.names from map m join read r on r.key=m.key where m.hid=? and r.model=?", (int(g["id"]), q))}
        c = n[g["source"]]; free = collections.Counter(pk[j] for j in range(len(good)) if good[j][2] == "relative")
        cites = {pid for _, pid in identity.cited_books(s)}                # (Noor's chain begins with the cited book's author himself: he needs no place of the book's)
        whole = True; hitp = set()
        for x, a, k in zip(g["names"], ga, gk):
            on = [j for j, b in enumerate(at) if a and b and a[0] < b[1] and b[0] < a[1]] or [j for j, q in enumerate(pk) if R.alike(q, k) or at[j] is None and R.same_man(q, k)]
            hitp.update(on)
            if x.get("opt"):
                continue
            if x["k"] == "cited":
                ok = bool(on) or any(490 <= p[0] < 500 for p in good) or bool(cites & {p[5] for p in good})
            else:
                ok = bool(on)
            c["names"] += 1; c["found"] += ok; c["named"] += x["k"] in ("name", "imam"); c["named found"] += ok and x["k"] in ("name", "imam")
            c["open"] += bool(ok and on and all(good[j][4] == "none" for j in on))
            seen = {q for q, ns in reads.items() if any(R.alike(y, k) for y in ns)}
            if x["k"] in ("name", "imam"):
                for q in reads:
                    c["reader " + q[-14:]] += q in seen
                if not ok:
                    c["missed"] += 1; c["missed, no reader saw him"] += not seen; c["missed, all readers saw him"] += bool(reads) and len(seen) == len(reads)
            whole &= ok
            if show and not ok and g["use"] == "open":
                print(g["id"], g["source"], x["k"], x["n"], "| seen by", len(seen), "|", " ".join(keys[max(0, (a or (0, 0))[0] - 5):(a or (0, 9))[1] + 3]))
        extra = [j for j, p in enumerate(good) if p[1] == "narrator" and j not in hitp and p[2] == "name" and p[4] != "anon" and at[j] and not 490 <= p[0] < 500]
        c["extra places"] += len(extra)
        if show and g["use"] == "open":
            for j in extra:
                print("   extra", g["id"], g["source"], good[j][3], good[j][4])
        c["hadiths"] += 1; c["whole"] += whole and not extra
        for q in reads:
            false = [y for y in reads[q] if not any(R.alike(y, k) for k in gk)]
            c["false " + q[-14:]] += len(false)
    tot = collections.Counter()
    for c in n.values():
        tot.update(c)
    n["ALL"] = tot
    return {k: dict(v) for k, v in n.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--use"); ap.add_argument("--models", default=""); ap.add_argument("--show", action="store_true"); ap.add_argument("--src")
    a = ap.parse_args()
    for k, c in score(a.use, [m for m in a.models.split(",") if m], a.show, a.src).items():
        print(f"{k:11s} {c['hadiths']} hadiths | persons found {c['found']}/{c['names']} = {c['found'] / max(1, c['names']):.1%} | named {c['named found']}/{c['named']} | open {c['open']} | whole hadiths {c['whole'] / c['hadiths']:.0%} | "
              + ", ".join(f"{x} {y}" for x, y in c.items() if x.startswith(("reader", "false", "missed", "extra"))))
