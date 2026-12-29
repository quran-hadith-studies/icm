"""data/head_imam.json: which words before an Imam in the first words of a Shia text make him the last man of its isnad («كنت مع أبي عبد الله», not «من زار الحسين»),
measured on Noor's own linked isnads; and which Imams each narrator reports from (a bare «أبو الحسن» is read by the man before him).

    python -m icm.build.head_imams            (after a new chain_narrator table; ~1 minute)
"""
from __future__ import annotations

import collections
import json
import os
import sqlite3

from .. import config, identity, sanad_parse

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "head_imam.json")


def main() -> None:
    c = sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True)
    key = {v: k for k, v in identity._NOOR_OF_KEY.items()}
    seen: dict = collections.defaultdict(lambda: [0, 0])
    for (h,) in c.execute("select distinct hrow from chain_narrator where src='noor_slots'").fetchall():
        g = sanad_parse.head_imam(c.execute("select substr(matn,1,400) from hadith where rowid=?", (h,)).fetchone()[0], every=True)
        if not g:
            continue
        got = {key.get(p) for p, in c.execute("select pid from chain_narrator where hrow=? and role='narrator' and coalesce(flag,'') not like '%opening%'", (h,))}
        for w in g["before"]:
            seen[w][0] += 1
            seen[w][1] += bool(got & set(g["imams"]))
    before = {w: v for w, v in sorted(seen.items(), key=lambda x: -x[1][0]) if v[0] >= 4}
    rows = c.execute(
        "select b.pid, a.pid, count(*) from chain_narrator a join chain_narrator b on b.hrow=a.hrow and b.aid=a.aid and b.seq=a.seq-1 where a.pid in (%s) and a.tier in ('exact','auto') "
        "and coalesce(a.rule,'')<>'imam_of_student' and b.pid is not null and b.tier in ('exact','auto') and b.role='narrator' group by 1,2" % ",".join("?" * len(key)), list(key)).fetchall()
    of: dict = {}
    for b, a, n in rows:
        of.setdefault(b, {})[key[a]] = n
    json.dump(dict(_comment="made by icm/build/head_imams.py: before = {words before the Imam: [Noor isnads whose text begins so, … with him in the isnad]}; "
                            "imams_of = {narrator: {Imam: sure places right before that Imam}}", before=before, imams_of=of),
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(len(before), "phrases;", len(of), "narrators ->", OUT)


if __name__ == "__main__":
    main()
