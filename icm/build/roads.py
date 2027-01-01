"""The roads of an isnad: ``python -m icm build roads`` (the last of all, after every step; a few minutes). The table ``chain_narrator`` holds an isnad as one list of names in the order of the text. Many isnads
are more than one road («حدثنا أ حدثنا ب ح وحدثنا ج حدثنا ب»), and read as one chain the list makes ب narrate from ج. ``chain_road`` has, for the chains that are no plain list, the roads:

    chain_road(hrow, aid, n, seq, src, i, g)    road ``n`` of chain ``aid``: its places (``src``, ``i``) in order; equal ``g`` = side by side («A و B»); n = -1: a place that is the same words again

Before that, the word between two names that were cut out of one written piece is set right (``_terms_part``: «مسلم بن يسار الجهني، أن عمر بن الخطاب» was stored as «مسلم و عمر»).
They come from (1) the words between the names (icm/routes.py), and (2) where the Ifta's «جامع السنة» has the paths of the same hadith (external/icm/ifta/ifta_more.json) and (1) says otherwise, from those.
A chain begun in the isnad and ended in the text («… زيد بن أبي أنيسة | أن عبد الحميد … أخبره عن مسلم بن يسار») is one: (2) says so."""
from __future__ import annotations

import multiprocessing as mp
import sqlite3
import time
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from .. import config, fill, routes

TABLE = "create table chain_road(hrow integer, aid text, n integer, seq integer, src text, i integer, g integer, primary key (hrow, aid, n, seq)) without rowid"
_near: Dict[Tuple[str, str], int] = {}
_db = ""
_his: Dict[int, list] = {}
Place = Tuple[str, int]


def _pairs_part(args: Tuple[int, int]) -> Counter:
    lo, hi = args
    c = sqlite3.connect(f"file:{_db}?mode=ro", uri=True)
    begun = [f"sanad like '%{x}%'" for x in ("وَحَدَّثَنَا", "وَأَخْبَرَنَا", "وحدثنا", "وأخبرنا")]
    many = {r[0] for r in c.execute("select rowid from hadith where rowid between ? and ? and (sanad glob '* ح *' or sanad glob '*(ح*' or sanad glob '*حوَ*' or " + " or ".join(begun) + ")", (lo, hi))}
    out: Counter = Counter()
    prev = None
    for h, a, p, t, i in c.execute("select hrow, aid, pid, term, i from chain_narrator where hrow between ? and ? order by hrow, aid, seq", (lo, hi)):
        if prev and prev[0] == h and prev[1] == a and p and prev[2] and t != "و" and h not in many and i < 490 and p != prev[2]:
            out[prev[2], p] += 1
        prev = (h, a, p)
    return out


def _terms_part(args: Tuple[int, int]) -> List[tuple]:
    """Names cut out of one written piece got «و» between them, whatever stands there: where the text has «أن», «قثنا» … the second is the first one's source. -> the places' true word"""
    lo, hi = args
    c = sqlite3.connect(f"file:{_db}?mode=ro", uri=True)
    out = []
    for (h,) in c.execute("select distinct hrow from chain_narrator where hrow between ? and ? and term = 'و' and role = 'narrator' and flag like '%par%'", (lo, hi)).fetchall():
        keys = fill.keys_of(*(x or "" for x in c.execute("select sanad, substr(matn, 1, 6000) from hadith where rowid = ?", (h,)).fetchone()))
        chains: Dict[str, List[tuple]] = {}
        for r in c.execute("select aid, i, coalesce(k, clean, name), term, role, flag from chain_narrator where hrow = ? order by aid, seq", (h,)):
            chains.setdefault(r[0], []).append(r)
        for aid, rows in chains.items():
            at = routes.places(keys, [r[2] or "" for r in rows])
            for j in range(1, len(rows)):
                r, a, b = rows[j], at[j - 1], at[j]
                if r[3] != "و" or r[4] != "narrator" or rows[j - 1][4] != "narrator" or "par" not in (r[5] or "").split(",") or not a or not b or routes._glued(keys, b[0], r[2] or ""):
                    continue
                t = routes.told(keys[a[1]:b[0]])
                if t:
                    out.append((t, h, aid, r[1]))
    return out


def _all(work, parts: list, workers: int):
    if workers < 2:
        yield from map(work, parts)
        return
    with mp.get_context("fork").Pool(workers) as pool:
        yield from pool.imap(work, parts)


def near(student, teacher) -> int:
    return _near.get((student, teacher), 0)


def steps_of(road: Sequence[int], beside: Sequence[bool], head: int) -> List[int]:
    """The step of each place of a road: the places side by side share one."""
    g: List[int] = []
    for z, j in enumerate(road):
        g.append(0 if not z else g[-1] + (not (beside[j] and road[z - 1] == j - 1 and z > head)))
    return g


def links(roads: Sequence[Sequence[Tuple[Place, int]]]) -> set:
    return {(x, y) for r in roads for a, (x, g) in enumerate(r) for y, k in r[a + 1:] if k == g + 1}


def merged(lines: List[List[Place]], side: set) -> List[List[List[Place]]]:
    """Lines that differ in one man only, who stands beside the other in the text, are one road."""
    roads = [[[p] for p in r] for r in lines]
    again = True
    while again:
        again = False
        for a in range(len(roads)):
            for b in range(a + 1, len(roads)):
                if len(roads[a]) != len(roads[b]):
                    continue
                d = [z for z in range(len(roads[a])) if roads[a][z] != roads[b][z]]
                if len(d) == 1 and any((x, y) in side or (y, x) in side for x in roads[a][d[0]] for y in roads[b][d[0]]):
                    roads[a][d[0]] += [x for x in roads[b][d[0]] if x not in roads[a][d[0]]]
                    del roads[b]
                    again = True
                    break
            if again:
                break
    return roads


def theirs(paths: List[List[Place]], mine: List[List[Tuple[Place, int]]], head: List[Place], side: set, man: Dict[Place, object]) -> Optional[List[List[Tuple[Place, int]]]]:
    """The roads of the paths (author -> source), with our places the paths do not have put where our own reading has them."""
    on = {p for r in paths for p in r}
    roads = merged([list(r) for r in paths], side)
    rest = []
    for r in mine:                                                       # our places that are on no path
        for z, (p, g) in enumerate(r):
            if p in on or p in head or any(p == q for q, _, _ in rest):
                continue
            u = next((q for q, k in reversed(r[:z]) if k < g and q in on), None)
            v = next((q for q, k in r[z + 1:] if k > g and q in on), None)
            b = next((q for q, k in r if k == g and q != p and q in on), None)
            rest.append((p, (u, v, b), r))
    for p, (u, v, b), r in rest:
        put = False
        for s in roads:
            at = {q: z for z, x in enumerate(s) for q in x}
            if b in at:
                s[at[b]].append(p)
            elif u in at and v in at and at[v] > at[u]:
                s.insert(at[v], [p])
            elif u in at and v is None and at[u] == len(s) - 1:
                s.append([p])
            elif v in at and u is None and at[v] == 0:
                s.insert(0, [p])
            else:
                continue
            put = True
        if not put and not (man.get(p) is not None and any(man.get(q) == man[p] for q in on)):       # (he has a place on the paths: this is his name once more)
            return None                                                  # he belongs to a road the paths do not know
    return [[(p, 0) for p in head[:1]] + [(p, z + 1) for z, p in enumerate(head[1:])] + [(p, len(head) + z) for z, x in enumerate(s) for p in x] for s in roads]


def read(keys: Sequence[str], rows: List[tuple], given: Optional[List[List[Place]]] = None) -> Optional[Tuple[List[List[Tuple[Place, int]]], List[Place]]]:
    """``rows``: the places of a chain in order: (src, i, written name, person, term, role). The roads and the places that are the same words again, or None: one plain chain."""
    head = 0
    while head < len(rows) and (rows[head][5] == "collector" or 490 <= rows[head][1] < 500):
        head += 1
    if len(rows) - head < 2:
        return None
    order = routes.arranged(keys, [r[2] for r in rows], [r[3] for r in rows], head)
    R = [rows[j] for j in order] if order is not None else rows
    names, who = [r[2] for r in R], [r[3] for r in R]
    jn = routes.joined(keys, names)
    beside = [j > head and R[j][5] == "narrator" and (R[j][4] == "و" or not R[j][4] and jn[j]) for j in range(len(R))]
    ref = [(r[0], r[1]) for r in R]
    cut = routes.split(keys, names, who, head, near, beside)
    out = [[(ref[j], g) for j, g in zip(r, steps_of(r, beside, head))] for r in cut or [list(range(len(R)))]]
    dropped = [(r[0], r[1]) for r in rows if (r[0], r[1]) not in set(ref)]
    if given:
        here = set(ref)
        alias = {}                                                       # a place that is the same words again -> the one that stands for him
        for r in rows:
            if (r[0], r[1]) not in here:
                q = next((x for x in R if x[2] == r[2] or r[3] and x[3] == r[3]), None)
                if q:
                    alias[r[0], r[1]] = (q[0], q[1])
        given = [[alias.get(p, p) for p in r] for r in given]
        given = [r for r in ([p for p in r if p in here and p not in ref[:head]] for r in given) if len(r) > 1]
        on = {p for r in given for p in r}
        L = {(x, y) for r in given for x, y in zip(r, r[1:])}
        M = {(x, y) for x, y in links(out) if x in on and y in on}
        if given and M != L:
            side = {(ref[j - 1], ref[j]) for j in range(1, len(ref)) if jn[j] or beside[j]}
            new = theirs(given, out, ref[:head], side, {(r[0], r[1]): r[3] for r in R})
            if new and len(new) <= 24:
                out = new
                there = {p for r in out for p, _ in r}
                dropped += [p for p in ref if p not in there]
    plain = [((r[0], r[1]), g) for r, g in zip(rows, _plain(rows))]
    return None if out == [plain] and not dropped else (out, dropped)


def without_words(keys: Sequence[str], rows: List[tuple], words: set) -> List[tuple]:
    """A record of several hadiths (routes.whole): words of a text that stand in the list as no narrators («الميت يعذب») hide where the next isnad begins, and are left out. Elsewhere they stay: some are men."""
    bare = [r for r in rows if (r[0], r[1]) not in words]
    head = next((z for z, r in enumerate(bare) if r[5] != "collector" and not 490 <= r[1] < 500), len(bare))
    if len(bare) == len(rows) or len(bare) - head < 3:
        return rows
    return bare if routes.whole(keys, [r[2] for r in bare], [r[3] for r in bare], head, near) else rows


def _plain(rows: List[tuple]) -> List[int]:
    g: List[int] = []
    for z, r in enumerate(rows):
        g.append(0 if not z else g[-1] + (not (r[4] == "و" and r[5] == "narrator" and rows[z - 1][5] == "narrator")))
    return g


def one_list(keys: Sequence[str], chains: Dict[str, List[tuple]], given: List[List[Place]]) -> Tuple[List[tuple], set]:
    """The main chain with the places of the further chains the paths lead to behind it; what stands on words a place has already is left out. -> rows, the chains used up"""
    rows = list(chains["t"])
    mine = {(r[0], r[1]) for r in rows}
    more = {a for r in given for a, _ in r if a != "t" and a in chains and any(p in mine for p in r)}
    if not more:
        return rows, set()
    on = {p for r in given for p in r}
    spans = [s for r, s in zip(rows, fill.lay(keys, [fill.words(r[2]) for r in rows])) if s]
    last = max((s[1] for s in spans), default=0)
    for a in sorted(more):
        for r in chains[a]:
            w = fill.words(r[2])
            p = fill.find(keys, w, last) if w else None
            if (r[0], r[1]) not in on and (p is None or _tail(rows, w) or any(x < p + len(w) and p < y for x, y in spans)):
                continue                                                 # («زيد بن الخطاب», the end of «عبد الحميد بن عبد الرحمن بن زيد بن الخطاب»)
            rows.append(r)
            if p is not None:
                last = p + len(w)
    return rows, more


def _tail(rows: List[tuple], w: List[str]) -> bool:
    return bool(w) and any(fill.words(r[2])[-len(w):] == w for r in rows)


def _part(args: Tuple[int, int]) -> Tuple[list, Counter]:
    lo, hi = args
    c = sqlite3.connect(f"file:{_db}?mode=ro", uri=True)
    out, n = [], Counter()
    texts = c.execute("select rowid, id, sanad, substr(matn, 1, 6000) from hadith where rowid between ? and ? order by rowid", (lo, hi))
    places = c.execute("select hrow, aid, i, coalesce(k, clean, name), pid, term, role, tier, name from chain_narrator where hrow between ? and ? order by hrow, aid, seq", (lo, hi))
    row = next(places, None)
    for h, hid, sanad, matn in texts:
        chains: Dict[str, List[tuple]] = {}
        words: set = set()
        while row is not None and row[0] <= h:
            if row[0] == h:
                a = row[1].partition("#")[2]
                chains.setdefault(a, []).append((a, row[2], row[3] or row[8] or "", row[4], row[5], row[6]))
                if row[7] == "frag":
                    words.add((a, row[2]))
            row = next(places, None)
        if not chains:
            continue
        given = _his.get(int(hid)) if str(hid).isdigit() else None
        if not given and max(map(len, chains.values())) < 3:
            continue
        keys = fill.keys_of(sanad or "", matn or "")
        gone: set = set()
        for a in sorted(chains, key=lambda a: a != "t"):
            if a in gone:
                continue
            rows = chains[a]
            if a == "t" and given and len(chains) > 1:
                rows, gone = one_list(keys, chains, given)
            if words:
                rows = without_words(keys, rows, words)
            r = read(keys, rows, given if a == "t" else None)
            if r is None:
                if not gone or a != "t":
                    continue
                r = [[((x[0], x[1]), g) for x, g in zip(rows, _plain(rows))]], []
            n["chains"] += 1
            n["roads"] += len(r[0])
            n["chains of more than one road"] += len(r[0]) > 1
            aid = f"v02:{hid}#{a}"
            for q, road in enumerate(r[0]):
                out += [(h, aid, q, s, src, i, g) for s, ((src, i), g) in enumerate(road)]
            out += [(h, aid, -1, s, src, i, None) for s, (src, i) in enumerate(r[1])]
            for b in (gone if a == "t" else ()):                          # (the whole chain is in the roads of the main one)
                out += [(h, f"v02:{hid}#{b}", -1, s, b, x[1], None) for s, x in enumerate(chains[b])]
                n["chains joined"] += 1
    return out, n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print, workers: int = 7) -> dict:
    global _near, _db, _his
    from . import paths
    t0 = time.time()
    _db = db or config.V02_DB
    data = paths.load() if data is None else data
    _his = {int(h): [[(a, i) for a, i in r] for r in R] for h, R in (data or {}).get("roads", {}).items()}
    c = sqlite3.connect(_db, timeout=600)
    top = c.execute("select max(rowid) from hadith").fetchone()[0] or 0
    size = max(1, min(20000, top // max(1, workers) + 1))
    parts = [(a, a + size - 1) for a in range(1, top + 1, size)]
    n: Counter = Counter()
    count: Counter = Counter()                                           # student, teacher -> how often they are neighbours, in the isnads that hold one road
    told = [x for got in list(_all(_terms_part, parts, workers)) for x in got]
    c.executemany("update chain_narrator set term = ? where hrow = ? and aid = ? and i = ? and term = 'و'", told)
    c.commit()
    n["«و» that is «أن», «حدثنا» …"] = len(told)
    log(f"[{time.time() - t0:4.0f}s] {len(told)} places stand after the man before them, not beside him")
    for x in _all(_pairs_part, parts, workers):
        count.update(x)
    _near = dict(count)
    log(f"[{time.time() - t0:4.0f}s] {len(_near)} pairs")
    c.execute("drop table if exists chain_road")
    c.execute(TABLE)
    c.commit()
    got = list(_all(_part, parts, workers))                              # (written when nobody reads any more)
    for rows, k in got:
        c.executemany("insert into chain_road values (?,?,?,?,?,?,?)", rows)
        n.update(k)
    c.commit()
    c.close()
    log(f"[{time.time() - t0:4.0f}s] {dict(n)}")
    return dict(n)
