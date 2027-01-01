"""Isnads that hold the whole page before the hadith («… الحديث  علي بن إبراهيم عن أبيه …», «… وهي شفاء من السم - نا محمد …»): some of Rezwan's books. The earlier hadiths
have their own records, so only the last isnad is this one's. ``own`` = that isnad: chain_narrators.run_shard reads
the chain from it, and ``cut`` puts these chains in the place of the old ones. The text itself is cut only in مرآة العقول (kept in ``hadith_sanad_before``), where the earlier hadiths
all have their own records; in the other books about a quarter has none, and would be lost. Not cut: another isnad of the same hadith (a «ح», a part without a text), words between dashes."""
from __future__ import annotations

import collections
import os
import re
import sqlite3
import time
from typing import Optional

from .. import config

MIRAT = "rezwan39370"                                                        # مرآة العقول: «الحديث» stands between two hadiths
DASH = {"rezwan13070", "rezwan20100", "rezwan11720"}                          # مسند أحمد, معجم ابن الأعرابي, مصنف عبد الرزاق: a dash
_W = r"(?:عبد الرزاق|حدثن[اي]|أخبرن[اي]|اخبرن[اي]|أنبأن[اي]|انبأن[اي]|نا|أنا|ثنا|أبنا|عن|سمعت|قرأت)\b"
_SEP_M = re.compile(r"الحديث\s+")
_SEP_D = re.compile(r"(?<=[\s.)])-\s+(?=" + _W + ")")
_TEXT = re.compile(r"(?:قال|يقول|قالت|فقال|كان|نهى|أمر|سئل|سألت|رأيت|كنت|كنا)\b\s*[:،]?\s*(?!حدثن|أخبرن|أنبأن|سمعت|نا\b|أنا\b|ثنا)(.+)$", re.S)
_BACK = re.compile(r"^\W*و?بهذا الإسناد\W*(?:قال)?\W*$")
_SAID = re.compile(r"(^|\s)(عن|حدثن|أخبرن|قال|رفعه|روى|بإسناده|الإسناد)")


def opening(s: str) -> str:
    """The first three words of the first name of an isnad."""
    w = [x for x in re.findall(r"\w+", s or "")]
    while w and re.fullmatch(_W.replace("عبد الرزاق|", ""), w[0]) or w[:1] == ["قال"]:
        w = w[1:]
    return " ".join(w[:3])


def _has_text(p: str) -> bool:
    """The part is a finished hadith: words of a text after its isnad, five and more, and no «ح» at its end."""
    p = p.strip(" .-()")
    m = _TEXT.search(p)
    return bool(m) and len(re.findall(r"\w+", m.group(1))) >= 9 and not re.search(r"\sح$", p)


def own(book: str, s: Optional[str], openings=None) -> Optional[str]:
    """The hadith's own isnad, or None where nothing is to be cut. ``openings``: how the isnads of the book open; in the books with dashes («- وكان من أهل الشام - عن المخدجي»)
    the part after the dash is an isnad of the author only when others open like it."""
    s = s or ""
    if book == MIRAT:
        ps = _SEP_M.split(s)
        if len(ps) < 2:
            return None
        x = re.sub(r"^\d+\s*\]\s*\d*\s*", "", ps[-1].strip())
        if len(x.split()) < 2 or re.search(r"\b(أبي|بن|عن|ابن|أبو)\s*$", ps[-2]):     # («أبي الحديث عبد الله», «عبد الله بن | الحديث …»: a name, not the end of a hadith)
            return None
        if _BACK.match(x):                                                    # («وبهذا الإسناد» alone: the isnad it points to is the part before)
            return (ps[-2].strip() + " " + x) if len(ps) > 2 else None
        return x if _SAID.search(x) else None
    if book in DASH:
        ps = _SEP_D.split(s)
        if len(ps) < 2 or not _has_text(ps[-2]) or len(ps[-1].split()) < 4:
            return None
        if openings is not None and openings.get(opening(ps[-1]), 0) < 3:
            return None
        return ps[-1].strip()
    return None


def todo(c: sqlite3.Connection, books=None) -> dict:
    """{rowid: (id, own isnad)} of the hadiths to be cut."""
    out = {}
    for b in books or [MIRAT, *sorted(DASH)]:
        rows = c.execute("select rowid, id, sanad from hadith where book=?", (b,)).fetchall()
        op = collections.Counter(opening(s) for _, _, s in rows)
        for r, i, s in rows:
            x = own(b, s, op)
            if x and x != (s or "").strip():
                out[r] = (str(i), x)
    return out


def read(shard: int, nshard: int, out: str, books=None, log=print) -> None:
    """The chains of these hadiths into ``out`` (chain_narrators.run_shard reads them from their own isnads); the table is not touched."""
    from . import chain_narrators as cn
    os.makedirs(out, exist_ok=True)
    rows = os.path.join(out, "rows.txt")
    if not os.path.exists(rows):
        with open(rows, "w") as fh:
            fh.write("\n".join(map(str, sorted(todo(sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True), books)))))
    cn.run_shard(shard, nshard, out, log=log, only=rows)


def numbered(old: list, new: list) -> list:
    """The new rows with the numbers the same names had in the old chain (both laid beside each other from the end, by written name), so that what the later steps and the readers
    found for a place still finds it; a name that was not there gets a free number."""
    took: dict = {}
    for aid in {r[1] for r in new}:
        o = sorted((r for r in old if r[1] == aid), key=lambda r: r[3] or 0)
        j = len(o)
        for r in sorted((r for r in new if r[1] == aid), key=lambda r: -(r[3] or 0)):
            z = next((y for y in range(j - 1, -1, -1) if o[y][9] == r[9] and o[y][5] == r[5]), None)
            if z is not None:
                took[aid, r[2]], j = o[z][2], z
    used: dict = {}
    for (aid, _), i in took.items():
        used.setdefault(aid, set()).add(i)
    res = []
    for r in new:
        i, u = took.get((r[1], r[2])), used.setdefault(r[1], set())
        if i is None:
            i = r[2]
            while i in u:
                i += 1
            u.add(i)
        res.append(r[:2] + (i,) + r[3:])
    return res


def cut(out: str, db: Optional[str] = None, books=None, log=print) -> dict:
    """The own isnads into ``hadith`` (مرآة العقول) and the chains of ``out`` in the place of the old ones; the later steps (steps.py) are taken out before and come back after."""
    from . import steps
    from .chain_narrators import _rule_table
    c = sqlite3.connect(db or config.V02_DB, timeout=600, isolation_level=None)
    t = todo(c, books)
    new: dict = {}
    for f in sorted(x for x in os.listdir(out) if x.startswith("shard") and x.endswith(".sqlite")):
        for r in sqlite3.connect(os.path.join(out, f)).execute("select * from chain_narrator"):
            new.setdefault(r[0], []).append(r)
    if set(new) - set(t):
        raise ValueError(f"{len(set(new) - set(t))} hadiths of {out} are not to be cut: a directory of an older run")
    mirat = {r for r, in c.execute("select rowid from hadith where book=?", (MIRAT,))}
    n = dict(cut=0, text=0, old=0, new=0, left=len(set(t) - set(new)))                # (left: no chain was read from it, it stays as it is)
    c.execute("begin")
    were = steps.out(c)
    c.execute("create table if not exists hadith_sanad_before(hrow integer primary key, sanad text, made text)")
    for h, rows in new.items():
        rows = numbered(c.execute("select * from chain_narrator where hrow=?", (h,)).fetchall(), rows)
        if h in mirat:
            c.execute("insert or ignore into hadith_sanad_before select rowid, sanad, ? from hadith where rowid=?", (time.strftime("%Y-%m-%d"), h))
            c.execute("update hadith set sanad=? where rowid=?", (t[h][1], h))
            n["text"] += 1
        n["old"] += c.execute("delete from chain_narrator where hrow=?", (h,)).rowcount
        c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", rows)
        n["cut"] += 1
        n["new"] += len(rows)
    steps.back(c, were)
    _rule_table(c)
    c.execute("commit")
    c.close()
    log(n)
    return n
