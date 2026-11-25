"""The corpus's own name-in-company model: ``external/icm/corpus_ctx.sqlite`` (``python -m icm build corpus-ctx``).

``icm/names.py`` counts, over Noor's linked isnads and the KG's tagged ones, which person a written name stood for in which company. The
table ``chain_narrator`` of v02 (``icm/build/chain_narrators.py``) holds the same for the whole corpus: a million places the databases or the
middle level settled (exact / auto), most of them in books Noor and the KG never linked. This file counts, over them,

    pn   the written name with the settled person before it and the settled person after it
    p    the name with the settled person before it
    n    the name with the settled person after it

and keeps a context that is one person in at least 95% of at least 3 places in at least 2 books. Measured leaving each place's book out
(on the places that carry ids): pn 99.7%, p 98.4%, n 98.8%. Used as a *suggestion* (``identity._corpus_ctx``), never as a link: its evidence is
itself partly automatic. A neighbour counts only when it is settled, so a suggestion never rests on another suggestion; the places a
frag («وقال», a sigla) stands between are skipped.

    available() / key() / meta()
    lookup(k, p, n) -> {id, rule, n, tot, prec} | None      (p, n: settled person ids or None; "^" / "$" at the ends of a chain)
"""
from __future__ import annotations

import collections
import itertools
import json
import os
import sqlite3
import threading
import time
from typing import Dict, Optional

from .. import config
from ..names import hkey

NEED, SHARE, BOOKS = 3, 0.95, 2
_local = threading.local()


def path() -> str:
    return os.path.join(os.path.dirname(config.NAMES_DB), "corpus_ctx.sqlite")


def _conn() -> Optional[sqlite3.Connection]:
    c = getattr(_local, "c", False)
    if c is False or getattr(_local, "p", None) != path():
        c = None
        if os.path.exists(path()):
            c = sqlite3.connect(f"file:{path()}?mode=ro&immutable=1", uri=True, check_same_thread=False)
        _local.c, _local.p = c, path()
    return c


def available() -> bool:
    return _conn() is not None


_META: Dict[str, tuple] = {}


def meta() -> dict:
    p = path()
    try:
        st = os.stat(p)
    except OSError:
        return {}
    sig = (st.st_mtime_ns, st.st_size)
    got = _META.get(p)
    if got is None or got[0] != sig:
        c = _conn()
        out = {}
        if c is not None:
            for k, v in c.execute("select k, v from meta"):
                try:
                    out[k] = json.loads(v)
                except ValueError:
                    out[k] = v
        _META[p] = got = (sig, out)
    return got[1]


def key() -> str:
    """Goes into the identify stage's key (with ``names.key()``): the stage is rebuilt when the file is."""
    return str(meta().get("built") or "")


def lookup(k: str, p, n) -> Optional[dict]:
    c = _conn()
    if c is None or not k:
        return None
    prec = meta().get("prec") or {}
    for tier, parts in (("pn", (k, p, n)), ("p", (k, p)), ("n", (k, n))):
        if any(x is None for x in parts[1:]):
            continue
        r = c.execute("select pid, sup, tot from ctx where h=?", (hkey("v02", tier, *parts),)).fetchone()
        if r:
            return dict(id=r[0], rule="corpus_" + tier, n=r[1], tot=r[2], prec=prec.get(tier))
    return None


def _chains(db: sqlite3.Connection):
    """{(hadith row, chain): [(written key, settled person or None, kind)]} of the narrators, the frags left out."""
    chains = collections.defaultdict(list)
    for h, aid, k, pid, tier, kind in db.execute("select hrow, aid, k, pid, tier, kind from chain_narrator where role='narrator' and tier!='frag' "
                                                 "order by hrow, aid, seq"):
        chains[(h, aid)].append((k, pid if tier in ("exact", "auto") else None, kind))
    return chains


def _contexts(pl, i):
    k = pl[i][0]
    p = pl[i - 1][1] if i else "^"
    n = pl[i + 1][1] if i + 1 < len(pl) else "$"
    out = []
    if p is not None and n is not None:
        out.append(("pn", (k, p, n)))
    if p is not None:
        out.append(("p", (k, p)))
    if n is not None:
        out.append(("n", (k, n)))
    return out


def build(dst: Optional[str] = None, src: Optional[str] = None, log=print) -> dict:
    src = src or config.V02_DB
    dst = dst or path()
    db = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    book = {r[0]: r[1] for r in db.execute("select rowid, book from hadith where rowid in (select distinct hrow from chain_narrator)")}
    chains = _chains(db)
    log(f"{len(chains)} chains")
    cnt: Dict[tuple, Dict[str, collections.Counter]] = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for (h, _), pl in chains.items():
        b = book.get(h)
        for i, (k, pid, kind) in enumerate(pl):
            if pid and kind == "name" and k:
                for tier, parts in _contexts(pl, i):
                    cnt[(tier,) + parts][b][pid] += 1

    def predict(cx, exclude=None):
        books = cnt.get(cx)
        if not books:
            return None
        tot: collections.Counter = collections.Counter()
        nb = 0
        for b, c in books.items():
            if b != exclude:
                tot.update(c)
                nb += 1
        t = sum(tot.values())
        if t < NEED or nb < BOOKS:
            return None
        pid, top = tot.most_common(1)[0]
        return (pid, top, t) if top / t >= SHARE else None

    right, seen = collections.Counter(), collections.Counter()      # leaving each place's book out, every 7th chain
    for (h, _), pl in itertools.islice(chains.items(), 0, None, 7):
        b = book.get(h)
        for i, (k, pid, kind) in enumerate(pl):
            if pid and kind == "name" and k:
                for tier, parts in _contexts(pl, i):
                    got = predict((tier,) + parts, b)
                    if got:
                        seen[tier] += 1
                        right[tier] += got[0] == pid
                        break
    prec = {t: round(right[t] / seen[t], 4) for t in seen}
    log(f"leave-book-out precision {prec} over {dict(seen)}")
    tmp = dst + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    out = sqlite3.connect(tmp)
    out.executescript("create table ctx(h integer primary key, tier text, pid text, sup integer, tot integer) without rowid;"
                      "create table meta(k text primary key, v text);")
    rows = []
    for cx in cnt:
        got = predict(cx)
        if got:
            rows.append((hkey("v02", cx[0], *cx[1:]), cx[0], got[0], got[1], got[2]))
    out.executemany("insert or replace into ctx values (?,?,?,?,?)", rows)
    m = dict(built=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), contexts=len(rows), prec=prec, seen=dict(seen),
             need=NEED, share=SHARE, books=BOOKS)
    out.executemany("insert into meta values (?,?)", [(k, json.dumps(v)) for k, v in m.items()])
    out.commit()
    out.close()
    os.replace(tmp, dst)
    _META.clear()
    log(f"{len(rows)} contexts -> {dst}")
    return m
