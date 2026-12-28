"""The linked chains of the big hadith database, for the narrator wiki: his hadiths, books, teachers and students.

Reads ``chains.sqlite`` (written by ``quran_web.tools.build_hadith_chains`` of the ebadollah/quran repository;
``config.chains_db()``) and, for the texts, the v02 hadith database. Both are optional: without the first every
function answers None (the wiki then shows only its older source lists), without the second the texts are missing.

Persons there are wiki persons already unified through merges the wiki does not hold itself, so a wiki id is first
looked up in ``person_alias``. In a chain the step ``g`` grows from the collector to the source: a teacher stands at g+1
(names joined by «و» share a step).
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Dict, List, Optional

from . import config

SURE = ("exact", "auto")
# reliability words of the two databases as the few classes a list can be filtered by (first match wins in the UI order)
GRADES = {
    "infallible": ("معصوم", "h.grade='معصوم'"),
    "companion": ("صحابی", "(h.rank like 'صحاب%' or h.rank like '%صحبته%' or h.rank like 'له رؤية%')"),
    "thiqa": ("ثقه", "(h.grade like 'ثقة%' or h.rank like 'ثقة%')"),
    "saduq": ("صدوق / مقبول", "(h.rank like 'صدوق%' or h.rank like 'مقبول%')"),
    "weak": ("ضعیف", "(h.grade like 'ضعی%' or h.grade like 'ضعي%' or h.rank like 'ضعيف%' or h.rank like 'منكر%' or h.rank like 'متروك%')"),
    "liar": ("متهم / کذاب", "(h.rank like 'متهم%' or h.rank like 'كذاب%' or h.rank like '%وضع%' or h.rank like 'وضاع%')"),
    "unknown": ("مجهول", "(h.grade like '%مجهول%' or h.rank like 'مجهول%')"),
}
TRADITIONS = {"shia": "h.n_shia > h.n_sunni", "sunni": "h.n_sunni > h.n_shia", "both": "h.n_shia > 0 and h.n_sunni > 0"}
SORTS = {"hadith": "coalesce(h.n_hadith, 0) desc", "books": "coalesce(h.n_books, 0) desc",
         "death": "h.death is null, h.death", "students": "coalesce(h.n_students, 0) desc", "teachers": "coalesce(h.n_teachers, 0) desc"}
_NOTE = re.compile(r"<footnote>.*?</footnote>", re.S)
_TAG = re.compile(r"<[^>]+>")


def _open(path: str) -> Optional[sqlite3.Connection]:
    if not os.path.isfile(path):
        return None
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def shown(c, pid: int) -> Optional[int]:
    r = c.execute("select id from person_alias where wiki_id=?", (pid,)).fetchone()
    return r[0] if r else None


def members(wiki_id: int) -> List[int]:
    """The wiki persons shown as one with this one, the person they are shown as first; [wiki_id] when there is no such group."""
    c = _open(config.chains_db())
    if c is None:
        return [wiki_id]
    try:
        pid = shown(c, wiki_id)
        return [pid] + [r[0] for r in c.execute("select wiki_id from person_alias where id=? and wiki_id<>? order by 1", (pid, pid))] if pid else [wiki_id]
    finally:
        c.close()


def _neigh(c, pid: int, role: str, limit: int) -> List[dict]:
    me, other = ("student", "teacher") if role == "teachers" else ("teacher", "student")
    return [dict(person_id=r["id"], name=r["label"] or r["name"], death=r["death"], n=r["n"]) for r in c.execute(
        f"select p.id, p.name, p.label, p.death, t.n from pair t join person p on p.id=t.{other} where t.{me}=? order by t.n desc, p.id limit ?",
        (pid, limit))]


def overview(wiki_id: int, limit: int = 400) -> Optional[dict]:
    """Counts, books, teachers and students of a person over the linked chains; None when there is nothing."""
    c = _open(config.chains_db())
    if c is None:
        return None
    try:
        pid = shown(c, wiki_id)
        p = c.execute("select * from person where id=?", (pid,)).fetchone() if pid else None
        if p is None:
            return None
        # n_hadith counts the sure links; the few others have their own small index (place_guess)
        guess = c.execute("select count(distinct hid) from place where person=? and role='narrator' and tier not in ('exact','auto')", (pid,)).fetchone()[0]
        books = [dict(code=r["code"], title=r["title"], death=r["death"], tradition=r["tradition"], n=r["n"]) for r in c.execute(
            "select b.code, b.title, b.death, b.tradition, bp.n from book_person bp join book b on b.b=bp.b where bp.person=? order by bp.n desc, b.b", (pid,))]
        return dict(id=pid, n_hadith=p["n_hadith"], n_sure=p["n_hadith"] or 0, n_suggested=guess, n_books=p["n_books"],
                    n_teachers=p["n_teachers"], n_students=p["n_students"], n_shia=p["n_shia"], n_sunni=p["n_sunni"], books=books,
                    teachers=_neigh(c, pid, "teachers", limit), students=_neigh(c, pid, "students", limit))
    finally:
        c.close()


def _cite(r) -> str:
    out = [f"ج {r['vol']}" if r["page"] else f"ش {r['vol']}"] if r["vol"] else []
    return "، ".join(out + ([f"ص {r['page']}"] if r["page"] else []))


def hadiths(wiki_id: int, offset: int = 0, limit: int = 30, sure: str = "", book: str = "",
            teacher: Optional[int] = None, student: Optional[int] = None) -> dict:
    """His hadiths, one row per hadith, oldest book first. ``sure``: '' all | '1' sure links | '0' suggested ones only;
    ``teacher`` / ``student``: only chains where that person stands directly above / below him."""
    c = _open(config.chains_db())
    empty = dict(total=0, items=[])
    if c is None:
        return empty
    try:
        pid = shown(c, wiki_id)
        if pid is None:
            return empty
        joins, where, args = "", ["m.person=?", "m.role='narrator'"], [pid]
        if sure in ("0", "1"):
            where.append(f"m.tier {'in' if sure == '1' else 'not in'} ('exact','auto')")
        for who, step, al in ((teacher, 1, "t"), (student, -1, "s")):
            if who:
                joins += f" join place {al} on {al}.hid=m.hid and {al}.a=m.a and {al}.g=m.g+({step})"
                where.append(f"{al}.person=?"); args.append(shown(c, int(who)) or -1)
        if book:
            where.append("b.code=?"); args.append(book)
        base = f"from place m{joins} join pos x on x.hid=m.hid join book b on b.b=x.b where {' and '.join(where)}"
        total = c.execute(f"select count(distinct m.hid) {base}", args).fetchone()[0]
        rows = c.execute(f"select m.hid, min(m.a) a, x.vol, x.page, b.title, b.death {base} group by m.hid "
                         f"order by b.death is null, b.death, x.b, x.ord limit ? offset ?", (*args, limit, offset)).fetchall()
        matn = _texts([r["hid"] for r in rows])
        items = []
        for r in rows:
            ch = c.execute("select l.i, l.role, l.name, l.term, l.tier, l.person, p.label from place l left join person p on p.id=l.person "
                           "where l.hid=? and l.a=? and l.tier<>'frag' order by l.g, l.i", (r["hid"], r["a"])).fetchall()
            items.append(dict(src="v02", hadith_id=r["hid"], book=r["title"], cite=_cite(r), url=f"/h/i/{r['hid']}", matn=matn.get(r["hid"]),
                              chain=[dict(term=x["term"], title=x["name"] or x["label"], label=x["label"], person_id=x["person"],
                                          me=x["person"] == pid, sugg=bool(x["person"]) and x["tier"] not in SURE) for x in ch if x["role"] != "collector"]))
        return dict(total=total, items=items)
    finally:
        c.close()


def _texts(hids: List[int]) -> Dict[int, str]:
    c = _open(config.v02_db())
    if c is None or not hids:
        return {}
    try:
        rows = c.execute(f"select id, matn from hadith where id in ({','.join('?' * len(hids))})", [str(h) for h in hids]).fetchall()
        return {int(r[0]): _TAG.sub(" ", _NOTE.sub(" ", r[1] or "")).strip()[:320] for r in rows}
    except sqlite3.Error:
        return {}
    finally:
        c.close()


def generations() -> List[dict]:
    """The generations at least 40 narrators have: the numbered ones in order, then those named after an Imam."""
    c = _open(config.chains_db())
    if c is None:
        return []
    try:
        rows = [(r[0], r[1]) for r in c.execute("select tabaqa, count(*) n from person where tabaqa<>'' group by 1 having n >= 40 order by n desc")]
    finally:
        c.close()
    num = lambda t: int(m.group(1)) if (m := re.fullmatch(r"الطبقة (\d+)", t)) else None
    return [dict(value=t, n=n) for t, n in sorted((x for x in rows if num(x[0]) is not None), key=lambda x: num(x[0]))] + \
           [dict(value=t, n=n) for t, n in rows if num(t) is None]


def attach(c: sqlite3.Connection) -> bool:
    """Make the chains database readable as ``ch`` on a wiki connection."""
    if not os.path.isfile(config.chains_db()):
        return False
    c.execute("attach ? as ch", (config.chains_db(),))
    return True


def brief(c, wiki_id: int) -> Optional[dict]:
    """What a row of the list shows, on a connection with ``ch`` attached."""
    r = c.execute("select h.n_hadith, h.n_books, h.tabaqa, h.death from ch.person_alias a join ch.person h on h.id=a.id where a.wiki_id=?", (wiki_id,)).fetchone()
    return dict(r) if r else None


def list_filter(tradition: str = "", grade: str = "", tabaqa: str = "", death_from: Optional[int] = None, death_to: Optional[int] = None):
    """(sql conditions on ch.person h, arguments) of the list's filters."""
    where, args = [], []
    if tradition in TRADITIONS:
        where.append(TRADITIONS[tradition])
    if grade in GRADES:
        where.append(GRADES[grade][1])
    if tabaqa:
        where.append("h.tabaqa=?"); args.append(tabaqa)
    if death_from is not None:
        where.append("h.death>=?"); args.append(death_from)
    if death_to is not None:
        where.append("h.death<=?"); args.append(death_to)
    return where, args
