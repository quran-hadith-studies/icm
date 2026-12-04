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

The same is counted inside one book and inside one author's books («محمد» in the Wafi is al-Attar, «الضحاك» in Ibn Abi Shayba is b. Muzahim):
a book (or author) context is kept at 2 places and 90% (name alone: 3 and 95%), the author's at 3 and 95%, and each tier's precision is measured
leaving the place itself out. The book's own usage is read first and the corpus-wide one after it. Corpus-wide there are also the name alone and the name
with the neighbours' written names (``name``, ``wpn``, ``wp``, ``wn``: a neighbour that is itself open still tells), measured leaving the book out.

It also keeps, for ``identity._alike_links``, how often two settled narrators stand side by side (``pair``: the student, the teacher after
him, in how many hadiths), the places of that rule itself left out; and the same inside each book, the book's author before the first
narrator of his chains (``bpair``, for ``identity._book_alike_links``).

    available() / key() / meta()
    lookup(k, p, n, book=None, author=None) -> {id, rule, n, tot, prec} | None      (p, n: settled person ids or None; "^" / "$" at the ends of a chain)
    pair(student, teacher) -> hadiths
    book_beside(book, person) -> ({the person after him: hadiths}, {the person before him: hadiths})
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
SCOPE_NEED = {"book_pn": (2, 0.9), "book_p": (2, 0.9), "book_n": (2, 0.9), "book_name": (3, 0.95),
              "author_pn": (3, 0.95), "author_p": (3, 0.95), "author_n": (3, 0.95), "author_name": (3, 0.95),
              "book_full": (1, 1.0)}
FULL_WORDS = 3                              # a name of three words and more («علي بن الجعد») says who he is: one settled place of it in the book is enough (book_full), two in the corpus (full)
# the whole corpus, no settled neighbour needed: the name alone, and with the neighbours' *written* names (a neighbour that is itself open)
EXTRA_NEED = {"name": (3, 0.95), "wpn": (3, 0.95), "wp": (5, 0.98), "wn": (5, 0.98), "full": (2, 1.0)}
EXTRA_BOOKS = {"full": 1}                   # (the other tiers: BOOKS)
SCOPE_ORDER = ("book_pn", "book_p", "book_n", "book_name", "author_pn", "author_p", "author_n", "author_name", "book_full")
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


def _scoped(c, prec, tier, scope, k, p, n):
    parts = {"pn": (k, p, n), "p": (k, p), "n": (k, n), "name": (k,), "full": (k,)}[tier.split("_", 1)[1]]
    if any(x is None for x in parts[1:]) or (tier == "book_full" and len(k.split()) < FULL_WORDS):
        return None
    r = c.execute("select pid, sup, tot from ctx where h=?", (hkey("v02", tier, scope, *parts),)).fetchone()
    return dict(id=r[0], rule=tier, n=r[1], tot=r[2], prec=prec.get(tier)) if r else None


def lookup(k: str, p, n, book=None, author=None, pk=None, nk=None) -> Optional[dict]:
    c = _conn()
    if c is None or not k:
        return None
    prec = meta().get("prec") or {}
    scopes = {"book": book, "author": author}
    # the book's own usage first, then the corpus-wide one, then the book / author on the name alone
    seq = ["book_pn", "pn", "book_p", "p", "book_n", "n", "wpn", "book_name", "author_pn", "author_p", "author_n", "name", "author_name", "wp", "wn",
           "book_full", "full"]
    for tier in seq:
        if tier in ("pn", "p", "n"):
            parts = {"pn": (k, p, n), "p": (k, p), "n": (k, n)}[tier]
            if any(x is None for x in parts[1:]):
                continue
            r = c.execute("select pid, sup, tot from ctx where h=?", (hkey("v02", tier, *parts),)).fetchone()
            if r:
                return dict(id=r[0], rule="corpus_" + tier, n=r[1], tot=r[2], prec=prec.get(tier))
            continue
        if tier in EXTRA_NEED:
            parts = {"name": (k,), "wpn": (k, pk, nk), "wp": (k, pk), "wn": (k, nk), "full": (k,)}[tier]
            if any(x is None for x in parts) or (tier == "full" and len(k.split()) < FULL_WORDS):
                continue
            r = c.execute("select pid, sup, tot from ctx where h=?", (hkey("v02", tier, *parts),)).fetchone()
            if r:
                return dict(id=r[0], rule="corpus_" + tier, n=r[1], tot=r[2], prec=prec.get(tier))
            continue
        scope = scopes[tier.split("_", 1)[0]]
        if scope:
            got = _scoped(c, prec, tier, scope, k, p, n)
            if got:
                return got
    return None


PAIR_SKIP = ("alike_both", "book_alike",   # the rules that read these pairs: their own places would vouch for themselves at the next build
             "gpt_cited")                  # a cited book's author: no teacher of the narrator beside him


def pair(student: Optional[str], teacher: Optional[str]) -> int:
    """Hadiths of v02 in which the settled ``teacher`` stands right after the settled ``student`` (0 when either is missing)."""
    c = _conn()
    if c is None or not student or not teacher:
        return 0
    try:
        r = c.execute("select n from pair where a=? and b=?", (student, teacher)).fetchone()
    except sqlite3.Error:
        return 0                                    # a file built before the pairs were counted
    return r[0] if r else 0


def book_beside(book: Optional[str], pid: Optional[str]) -> tuple:
    """({person: hadiths} settled right after ``pid`` in the chains of one book of v02, {person: hadiths} settled right before him). The
    book's author (and an author he quotes) stands before the first narrator of his chains."""
    c = _conn()
    if c is None or not book or not pid:
        return {}, {}
    memo = getattr(_local, "beside", None)
    if memo is None or getattr(_local, "beside_p", None) != path() or len(memo) > 50_000:
        memo = _local.beside = {}
        _local.beside_p = path()
    if (book, pid) not in memo:
        try:
            memo[(book, pid)] = (dict(c.execute("select b, n from bpair where book=? and a=?", (book, pid))),
                                 dict(c.execute("select a, n from bpair where book=? and b=?", (book, pid))))
        except sqlite3.Error:
            memo[(book, pid)] = ({}, {})                # a file built before the books' pairs were counted
    return memo[(book, pid)]


def _book_pairs(db: sqlite3.Connection, book: dict, log) -> list:
    """[(book, the person before, the person after, hadiths)]: two settled places side by side in a chain, collectors and narrators
    alike (the frags between them skipped)."""
    cnt: Dict[tuple, set] = collections.defaultdict(set)
    last = (None, None, None)
    rule = "rule" if "rule" in {r[1] for r in db.execute("pragma table_info(chain_narrator)")} else "null"
    for h, aid, pid, tier, rule in db.execute(f"select hrow, aid, pid, tier, {rule} from chain_narrator where tier!='frag' order by hrow, aid, seq"):
        cur = pid if tier in ("exact", "auto") and pid and rule not in PAIR_SKIP else None
        if last[2] and cur and (h, aid) == last[:2] and cur != last[2] and book.get(h):
            cnt[(book[h], last[2], cur)].add(h)
        last = (h, aid, cur)
    log(f"{len(cnt)} pairs inside a book")
    return [(b, x, y, len(hs)) for (b, x, y), hs in cnt.items()]


def _pairs(db: sqlite3.Connection, log) -> list:
    """[(student, teacher, hadiths)]: two settled narrators side by side in a chain of v02 (the frags between them skipped)."""
    cnt: Dict[tuple, set] = collections.defaultdict(set)
    last = (None, None, None)
    rule = "rule" if "rule" in {r[1] for r in db.execute("pragma table_info(chain_narrator)")} else "null"
    for h, aid, pid, tier, rule in db.execute(f"select hrow, aid, pid, tier, {rule} from chain_narrator where role='narrator' and tier!='frag' "
                                              "order by hrow, aid, seq"):
        cur = pid if tier in ("exact", "auto") and pid and rule not in PAIR_SKIP else None
        if last[2] and cur and (h, aid) == last[:2] and cur != last[2]:
            cnt[(last[2], cur)].add(h)
        last = (h, aid, cur)
    log(f"{len(cnt)} teacher / student pairs")
    return [(a, b, len(hs)) for (a, b), hs in cnt.items()]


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


def _scoped_build(chains, book, log):
    """Contexts inside one book and inside one author's books: (rows for ``ctx``, {tier: precision}, {tier: places measured})."""
    from ..corpus import books_meta
    bm = books_meta()
    author = {b: "A:" + a for b in set(book.values()) for a in [(bm.get(b) or {}).get("author")] if a}
    cnt: Dict[int, Dict[str, int]] = {}
    info: Dict[int, tuple] = {}

    def add(tier, scope, parts, pid):
        h = hkey("v02", tier, scope, *parts)
        d = cnt.get(h)
        if d is None:
            cnt[h] = d = {}
            info[h] = tier
        d[pid] = d.get(pid, 0) + 1

    def contexts(pl, i):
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
        out.append(("name", (k,)))
        if len(k.split()) >= FULL_WORDS:
            out.append(("full", (k,)))
        return out

    for (h, _), pl in chains.items():
        b = book.get(h)
        a = author.get(b)
        for i, (k, pid, kind) in enumerate(pl):
            if pid and kind == "name" and k:
                for tier, parts in contexts(pl, i):
                    add("book_" + tier, b, parts, pid)
                    if a and tier != "full":
                        add("author_" + tier, a, parts, pid)
    log(f"{len(cnt)} book / author contexts")

    def predict(h, tier, own):
        d = cnt.get(h)
        if not d:
            return None
        need, share = SCOPE_NEED[tier]
        tot = sum(d.values()) - (1 if own else 0)
        if tot < need:
            return None
        pid, top = max(((v - (1 if own == p else 0), p) for p, v in d.items()))[::-1]
        return (pid, top, tot) if top / tot >= share else None

    right, seen = collections.Counter(), collections.Counter()     # leaving the place itself out, every 5th chain
    for (h, _), pl in itertools.islice(chains.items(), 0, None, 5):
        b = book.get(h)
        a = author.get(b)
        for i, (k, pid, kind) in enumerate(pl):
            if not (pid and kind == "name" and k):
                continue
            ctx = dict(contexts(pl, i))
            for tier in SCOPE_ORDER:
                scope = b if tier.startswith("book") else a
                parts = ctx.get(tier.split("_", 1)[1])
                if not scope or parts is None:
                    continue
                got = predict(hkey("v02", tier, scope, *parts), tier, pid)
                if got:
                    seen[tier] += 1
                    right[tier] += got[0] == pid
                    break
    prec = {t: round(right[t] / seen[t], 4) for t in seen}
    log(f"leave-one-out precision of the book / author tiers {prec} over {dict(seen)}")
    rows = []
    for h, d in cnt.items():
        got = predict(h, info[h], None)
        if got:
            rows.append((h, info[h], got[0], got[1], got[2]))
    return rows, prec, dict(seen)


def _extra_build(chains, book, log):
    """The tiers of ``EXTRA_NEED``, one pass each (rows for ``ctx``, {tier: precision}, {tier: places measured}); precision leaves each place's book out."""
    rows, prec, seen_out = [], {}, {}
    wpn = None                                  # (predict, parts_of) of the two-neighbour tier: the one-neighbour tiers are measured where it says nothing
    for tier in EXTRA_NEED:
        need, share = EXTRA_NEED[tier]
        cnt: Dict[int, Dict[tuple, int]] = {}

        def parts_of(pl, i, t=None, tier=tier):
            k = pl[i][0]
            pk = pl[i - 1][0] if i else "^"
            nk = pl[i + 1][0] if i + 1 < len(pl) else "$"
            return {"name": (k,), "wpn": (k, pk, nk), "wp": (k, pk), "wn": (k, nk), "full": (k,)}[t or tier]

        for (h, _), pl in chains.items():
            b = book.get(h)
            for i, (k, pid, kind) in enumerate(pl):
                if pid and kind == "name" and k and (tier != "full" or len(k.split()) >= FULL_WORDS):
                    d = cnt.setdefault(hkey("v02", tier, *parts_of(pl, i)), {})
                    d[(b, pid)] = d.get((b, pid), 0) + 1

        def predict(h, exclude, cnt=cnt, need=need, share=share, nbooks=EXTRA_BOOKS.get(tier, BOOKS)):        # (bound now: the wpn one is used in later passes)
            d = cnt.get(h)
            if not d:
                return None
            tot: Dict[str, int] = {}
            books = set()
            for (b, pid), v in d.items():
                if b != exclude:
                    tot[pid] = tot.get(pid, 0) + v
                    books.add(b)
            t = sum(tot.values())
            if t < need or len(books) < nbooks:
                return None
            top, pid = max((v, p) for p, v in tot.items())
            return (pid, top, t) if top / t >= share else None

        right = seen = 0
        for (h, _), pl in itertools.islice(chains.items(), 0, None, 6):
            b = book.get(h)
            for i, (k, pid, kind) in enumerate(pl):
                if pid and kind == "name" and k and (len(k.split()) <= 3 if tier != "full" else len(k.split()) >= FULL_WORDS):
                    if tier in ("wp", "wn") and wpn and wpn[0](hkey("v02", "wpn", *wpn[1](pl, i, "wpn")), b):
                        continue
                    got = predict(hkey("v02", tier, *parts_of(pl, i)), b)
                    if got:
                        seen += 1
                        right += got[0] == pid
        if tier == "wpn":
            wpn = (predict, parts_of)
        prec[tier] = round(right / seen, 4) if seen else None
        seen_out[tier] = seen
        n0 = len(rows)
        for h, d in cnt.items():
            got = predict(h, None)
            if got:
                rows.append((h, tier, got[0], got[1], got[2]))
        log(f"{tier}: {len(cnt)} contexts, {len(rows) - n0} kept, leave-book-out precision {prec[tier]} over {seen}")
        if tier != "wpn":
            del cnt
    return rows, prec, seen_out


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
    scoped_rows, sprec, sseen = _scoped_build(chains, book, log)
    extra_rows, eprec, eseen = _extra_build(chains, book, log)
    prec.update(sprec)
    prec.update(eprec)
    seen.update(sseen)
    seen.update(eseen)
    tmp = dst + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    out = sqlite3.connect(tmp)
    out.executescript("create table ctx(h integer primary key, tier text, pid text, sup integer, tot integer) without rowid;"
                      "create table pair(a text, b text, n integer, primary key (a, b)) without rowid;"
                      "create table bpair(book text, a text, b text, n integer, primary key (book, a, b)) without rowid;"
                      "create table meta(k text primary key, v text);")
    out.executemany("insert into pair values (?,?,?)", _pairs(db, log))
    out.executemany("insert into bpair values (?,?,?,?)", _book_pairs(db, book, log))
    out.execute("create index bpair_b on bpair(book, b)")
    rows = []
    for cx in cnt:
        got = predict(cx)
        if got:
            rows.append((hkey("v02", cx[0], *cx[1:]), cx[0], got[0], got[1], got[2]))
    rows += scoped_rows + extra_rows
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
