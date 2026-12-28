#!/usr/bin/env python3
"""The persons a researcher named without an id, linked with the chain's help (the second reading after ``link_research_names.py``).

``link_research_names`` takes only a name that fits one person word for word. The rest («أبو خالد الأحمر سليمان بن حيان الأزدي الكوفي»)
has its words in another order than the databases, or fits several. Here every person who shares his first name and his father is weighed:

    words   the share of the researcher's words found in his names, nisbas, kunyas and written forms (rare words weigh more)
    beside  how often he stands next to the settled narrators before and after the place in all other hadiths (table ``pair``)
    death   the year the researcher gives against his

A link needs one person clearly first. ``--test``: the same reading over the places whose researcher did give an id, that id hidden.
Without ``--test`` writes ``--out`` (json: [[chain, place, id, level, score …], …]).

    python scripts/link_research_context.py --root .. [--test] [--out FILE]
"""
import argparse
import collections
import json
import math
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icm import names, widefit  # noqa: E402

CUT = re.compile(r"[(\[،,؛;:/=+«»…]|\s-\s|\s(?:وهو|أي|يعني|ويقال|وقيل|المعروف|صاحب|مؤلف|راوي|الراوي|من رجال|والد|ابن أخي|ت\s*\d|المتوفى|أو|او|يروي|وعنه|شيخ|تلميذ|جد|زوج|أخو|حفيد)\s")
YEAR = re.compile(r"(?:ت|توفي|المتوفى|وفاته|سنة|d\.)\D{0,12}(\d{2,4})")
SKIP = {"بن", "ابن", "بنت", "و", "ابي", "ال"}
TITLE = widefit.TITLES | {"سيد", "شيخ", "امام", "حافظ", "قاضي"}


def toks(s: str) -> list:
    """Written words -> the index's tokens: no «ال», «ابو خالد» and «عبد الله» as one."""
    w = names.written_key(s or "").split()
    out, i = [], 0
    while i < len(w):
        t = w[i]
        if t in ("ابو", "ابي", "ابا", "ام", "عبد", "عبيد") and i + 1 < len(w) and w[i + 1] not in SKIP:
            out.append(("ابو" if t in ("ابي", "ابا") else t) + "_" + widefit._bare(w[i + 1]))
            i += 2
            continue
        if t not in SKIP:
            out.append(widefit._bare(t))
        i += 1
    return [t for t in out if t]


class People:
    def __init__(self, site_of: dict, death: dict):
        self.words, self.first = {}, collections.defaultdict(set)
        df = collections.Counter()
        by = collections.defaultdict(list)
        for pid, p in widefit.index()[0].items():
            if pid in site_of:
                by[site_of[pid]].append((pid, p))
        self.ids, self.lines, self.death = {}, {}, death
        for s, ps in by.items():
            w = set()
            lines = []
            for _, p in ps:
                L = [t for t in p["L"] if t]
                lines.append(L)
                w |= set(L) | {widefit._bare(t) for t in p["A"]} | set(p["KU"]) | {t for f in p["F"] for t in f} | set(p.get("T") or ())
                w |= set(toks(p.get("label"))) | set(toks(p.get("known")))
            self.ids[s], self.lines[s], self.words[s] = [i for i, _ in ps], lines, w
            for t in w:
                self.first[t].add(s)
            df.update(w)
        n = len(by)
        self.idf = collections.defaultdict(lambda: math.log(n), {t: math.log(n / c) for t, c in df.items()})

    def rank(self, person: str, beside: dict) -> list:
        """[(total, words' share, beside, person)] best first."""
        head = CUT.split(" " + person)[0].strip()
        q = [t for t in toks(head) if t not in TITLE]
        extra = {t for t in toks(re.sub(CUT, " ", person)) if t not in TITLE}
        if not q:
            return []
        plain = [t for t in q if not t.startswith(("ابو_", "ام_"))]
        rare = sorted(set(q), key=lambda t: len(self.first.get(t, ())) or 10 ** 9)[:3]
        cand = set().union(*(self.first.get(t, set()) for t in rare if len(self.first.get(t, ())) < 6000))
        tot = sum(self.idf[t] for t in q)
        y = [int(x) for x in YEAR.findall(person)]
        out = []
        for s in cand:
            w = self.words[s]
            if plain and plain[0] not in w and not any(L and L[0] == plain[0] for L in self.lines[s]):
                continue
            if len(plain) > 1 and plain[0] in {L[0] for L in self.lines[s] if L}:
                # his father: the word after his name, when both have one and neither is a nisba of the other
                fa = {L[1] for L in self.lines[s] if len(L) > 1}
                if fa and plain[1] not in w and re.search(r"\sبن\s", head):
                    continue
            sh = sum(self.idf[t] for t in q if t in w) / tot
            more = sum(self.idf[t] for t in extra if t in w) / max(1e-9, sum(self.idf[t] for t in extra))
            d = self.death.get(s)
            year = 0 if not y or not d else 1 if min(abs(d - v) for v in y) <= 5 else -1
            b = beside.get(s, 0)
            out.append((sh + 0.25 * more + 0.25 * min(1.0, math.log1p(b) / 3) + 0.2 * year, sh, b, s, year))
        out.sort(reverse=True)
        return out[:5]


def level(r: list, n: int) -> str:
    """sure | likely | '' for a ranking (thresholds from --test)."""
    if not r:
        return ""
    t, sh, b, _, y = r[0]
    gap = t - (r[1][0] if len(r) > 1 else 0)
    if sh >= 0.75 and gap >= 0.25 and (b >= 2 or y > 0) and y >= 0 and n >= 2:
        return "sure"
    if sh >= 0.6 and gap >= 0.12 and y >= 0 and n >= 2 and (b >= 1 or sh >= 0.8):
        return "likely"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    v2 = os.path.join(a.root, "ebadollah-data")
    ro = lambda p: sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    h, c = ro(os.path.join(v2, "v02/hadith.sqlite")), ro(os.path.join(v2, "quran-web/hadith/v02/chains.sqlite"))
    sys.path[:0] = [os.path.join(a.root, "quran"), os.path.join(a.root, "core")]
    from pathlib import Path
    from quran_web.tools.build_hadith_chains import groups
    wiki = ro(os.path.expanduser("~/Downloads/hadith-project/narwiki-data/wiki.sqlite"))
    site_of, _ = groups(wiki, Path("external/icm/narrators_versions/v1m.sqlite"))
    pp = People(site_of, dict(c.execute("select id, death from person where death is not null")))
    want = "r.pid is not null and r.decision='identified' and r.settled='yes'" if a.test else \
        "r.decision in ('identified','provisional','merge_required') and c.tier='none' and length(r.person)>3"
    rows = h.execute(f"""select h.id, r.aid, r.i, r.person, r.pid, r.decision, r.conf, r.batch, c.name, c.rule from chain_narrator_research r
        join hadith h on h.id=substr(r.aid,5,instr(r.aid,'#')-5) join chain_narrator c on c.hrow=h.rowid and c.aid=r.aid and c.i=r.i where {want}""").fetchall()
    out, st = [], collections.defaultdict(collections.Counter)
    for hid, aid, i, person, pid, dec, conf, batch, written, rule in rows:
        near = c.execute("select person, g from place where hid=? and a=? and tier in ('exact','auto') and person is not null and i between ? and ? and i<>?",
                         (hid, aid.split("#")[1], i - 2, i + 2, i)).fetchall()
        beside = collections.Counter()
        for p, _ in near:
            for q, n in c.execute("select teacher, n from pair where student=? union all select student, n from pair where teacher=?", (p, p)):
                beside[q] += n
        gold = site_of.get(pid) if pid else None
        if a.test and gold:
            for p, _ in near:                                         # this very place may have given one pair with each neighbour
                beside[gold] -= 1
            beside[gold] = max(0, beside[gold])
        r = pp.rank(person, beside)
        lv = level(r, len(toks(CUT.split(" " + person)[0])))
        if a.test:
            if gold:
                st[lv or "none"][bool(r) and r[0][3] == gold] += 1
                if lv and r[0][3] != gold:
                    out.append((lv, person[:70], pp.ids[r[0][3]], pid, [round(x, 2) for x in r[0][:3]]))
        elif lv:
            sid = r[0][3]
            ids = pp.ids[sid]
            out.append([aid, i, next((x for x in ids if x.startswith("noor:")), ids[0]) if hid else None, lv, dec, conf, written, person[:120], round(r[0][1], 2), r[0][2], r[0][4], batch[:12]])
            st[lv][dec] += 1
        else:
            st["none"][dec] += 1
    print(len(rows), "rows")
    for k, x in st.items():
        print(k, dict(x), round(x[True] / max(1, x[True] + x[False]), 4) if a.test else "")
    if a.out:
        json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
