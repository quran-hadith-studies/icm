"""python3 -m narwiki deaths [--db PATH] [--file PATH] [--yes]

Puts the corrected death years of ``icm/data/death_years.json`` into the narrator wiki. Without ``--yes`` it only says what it would do.

The wiki was seeded with every year a source gave, and three kinds of them were wrong: a year an automatic link took from another man of a
similar name (al-Tusi 525), a year read from a sentence about somebody else («مات الحسن سنة 224» at every al-Hasan) or that only says he was
alive then, and a year the book catalogue copied from its neighbour row (al-Mubarakfuri 1282). Each entry of the file is one person:

    "<ext id>": {"name": ..., "year": 460 | null, "was": 525 | null, "why": ..., "source": ..., "also": ["wiki:<token>", ...]}

``year`` null takes the year away (none is known). ``was`` is the year the entry answers: when the wiki holds another one by now (an editor
changed it), the entry is left alone and reported. Every change is an ordinary revision: it stands in the person's history and can be reverted.
"""
from __future__ import annotations

import argparse
import json
import os
from typing import List, Optional

from . import config, store

FILE = os.path.join(config.HERE, "icm", "data", "death_years.json")
USER = "death_years.json"
FIELDS = ("death_lo", "death_hi")
# what the wiki's readers see in the person's history (the file's reasons are in English, its fixed openings are said in Persian)
FA = {"the year belongs to another man an automatic link took him for": "سال از آنِ راوی هم‌نام دیگری بود که پیوند خودکار با او یکی گرفته بود",
      "the sentence is about another man": "جمله‌ی منبع درباره‌ی شخص دیگری است",
      "the catalogue has another author's year": "فهرست کتاب‌ها سال نویسنده‌ی دیگری را آورده بود",
      "no year before": "پیش‌تر سالی ثبت نشده بود",
      "his own record in the KG": "سال از شناسه‌ی خود او در گراف دانش",
      "the source only says he lived then": "منبع فقط می‌گوید در این سال زنده بوده است",
      "1499 is the catalogue's sign for an author still living": "۱۴۹۹ در فهرست کتاب‌ها نشانه‌ی نویسنده‌ی زنده است",
      "the KG's year contradicts its own generation (tabaqa) and his teachers and students": "سال گراف دانش با طبقه، استادان و شاگردان او نمی‌سازد",
      "no known year; the catalogue's is a guess or another man's": "سال معلومی ندارد؛ سال فهرست حدس یا از شخص دیگری بود",
      "a slip, or another man's year": "سال پیشین لغزش یا از شخص دیگری بود"}


def note_of(e: dict) -> str:
    head, colon, rest = (e.get("why") or "").partition(": ")
    why = FA.get(head, head) + colon + rest
    return "سال وفات: " + why + (f" (منبع: {e['source']})" if e.get("source") else "")


def load(path: Optional[str] = None) -> dict:
    with open(path or FILE, encoding="utf-8") as f:
        return json.load(f)


def _s(year) -> Optional[str]:
    return str(year) if year else None


def _hi(fields) -> Optional[str]:
    return next((str(f["value"]) for f in fields if f["field"] == "death_hi"), None)


def _person(c, key: str, entry: dict) -> Optional[int]:
    for x in [key, *(entry.get("also") or [])]:
        kind, _, ext = x.partition(":")
        pid = store.by_ext(c, kind, ext)
        if pid is not None:
            return store.resolve_id(c, pid)
    if key.startswith("wiki:"):                           # a person made by hand gets a new token in every seeding: the one of that name and year
        same = [r[0] for r in c.execute("select p.id from person p join person_ext x on x.person_id = p.id and x.kind = 'wiki' where p.status = 'active' "
                                        "and p.display_name = ?", (entry["name"],))]
        ok = [p for p in dict.fromkeys(same) if _hi(store.fields_of(c, p)) in (_s(entry.get("was")), _s(entry["year"]))]
        if len(ok) == 1:
            return ok[0]
    return None


def plan(c, data: Optional[dict] = None) -> dict:
    """{"do": [...], "done": n, "changed": [...], "missing": [...]}: nothing is written."""
    out: dict = dict(do=[], done=0, changed=[], missing=[])
    for key, e in (data or load())["persons"].items():
        pid = _person(c, key, e)
        if pid is None:
            out["missing"].append((key, e["name"]))
            continue
        cur = [f for f in store.fields_of(c, pid) if f["field"] in FIELDS]
        years = {str(f["value"]) for f in cur}
        want, hi = e["year"], _hi(cur)
        if years == ({str(want)} if want else set()):
            out["done"] += 1
        elif hi != _s(e.get("was")):
            out["changed"].append((key, e["name"], hi, want))
        else:
            out["do"].append(dict(pid=pid, key=key, name=e["name"], was=hi, year=want, retire=[f["id"] for f in cur],
                                  note=note_of(e)))
    return out


def apply(c, items: List[dict]) -> int:
    for x in items:
        add = [(f, str(x["year"])) for f in FIELDS] if x["year"] else []
        store.edit_fields(c, x["pid"], USER, add=add, retire=x["retire"], note=x["note"][:500])
    return len(items)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m narwiki deaths", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db")
    ap.add_argument("--file")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    c = store.connect(a.db or config.DB, readonly=not a.yes)
    p = plan(c, load(a.file))
    n = lambda f: sum(1 for x in p["do"] if f(x))
    print(f"to change: {len(p['do'])} (taken away {n(lambda x: not x['year'])}, corrected {n(lambda x: x['year'] and x['was'])}, "
          f"new {n(lambda x: x['year'] and not x['was'])}); already right: {p['done']}; changed by an editor, left alone: {len(p['changed'])}; "
          f"not in this wiki: {len(p['missing'])}")
    for x in p["changed"][:20]:
        print("  left alone:", *x)
    for x in p["missing"][:20]:
        print("  missing:", *x)
    if a.yes:
        print("written:", apply(c, p["do"]))
    return 0
