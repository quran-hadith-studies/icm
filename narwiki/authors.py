"""Book authors that no narrator database holds, as persons of the narrator wiki (a new source: the book catalogue).

The catalogue (``books_meta.json``: every book's author and his death year) names ~1,100 authors. ``icm/authors.json`` links
those that Noor or the knowledge graph know (name and death year agree with one person). The rest wrote after the databases end
(Fayd Kashani, d. 1091) or are not in them; each of those becomes a person here, with the information the catalogue has:

    name     the spelling used by most books (``family، given`` turned into ``given family``)
    alias    the other spellings of the same author (spellings with the same death year and one name inside the other are one author)
             and the spellings joined by hand in ``icm/data/author_aliases.json`` («الحر العاملي» / «حر عاملی، محمد بن حسن»); a
             spelling the catalogue gives no year is an author only through such a group
    death    the hijri year of the books' author (the year a hand group of ``author_aliases.json`` gives, when the catalogue's is wrong)
    note     how many books, and the first titles
    ext      ``author:<key>`` for every spelling (``icm.authors.key_of``), ``openiti:<id>`` when OpenITI knows him

The source of every field is ``books`` (not ``noor`` / ``kg``: OpenITI gives names and years only, not enough to be the source).
``python3 -m narwiki authors`` shows the plan, ``--yes`` writes it (idempotent: a spelling that is already an ``author`` ext is skipped;
a person's wiki token comes from his spellings (``token_of``), so the laptop's wiki and the server's give the same person the same id).
With ``--yes`` it also makes the narrators of ``icm/data/wiki_narrators.json`` (persons no database holds, read by hand from the chains:
the transmitter of a book, a shaykh a book names often), whose ids the hand rules of ``icm/data/manual_names.json`` use.
It also writes ``author_wiki.json`` next to ``authors.json``: {spelling key: {ids: [wiki:<token>]}}, which ICM reads as the link of an
author the databases do not know.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict
from typing import Dict, List, Optional

from . import config, store

SOURCE = "books"
USER = "books-catalogue"
SKIP = re.compile(r"\(\s*ع\s*\)|\(\s*عج\s*\)|الإمام|الامام|امام |المنسوب|مؤسس|منسوب|\(\s*ص\s*\)"
                  # not one person: several authors of one volume, a group, an unknown author, the editor instead of the author
                  r"|\s[/–]\s|مجهول|مجموعة |جماعة من |جمعى |جمعی |^\s*عدة |إخوان الصفاء|من قدماء|رواية كبار|نويسندگان|نویسندگان|^\s*تحقيق |ابني ")
COMMON = {"محمد", "احمد", "علي", "حسن", "حسين", "عبد", "الله", "ابن", "ابو", "ابي", "بن", "يحيي", "يوسف", "ابراهيم", "جعفر", "موسي", "عمر", "عثمان", "سليمان", "داود", "اسماعيل", "ابا"}


def _title(t: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", " ", t or "").strip()


PAREN = re.compile(r"[(（]([^)）]*)[)）]")
NOTE = re.compile(r"^\s*(تحقيق|مترجم|ترجمه|ترجمة|شرح|جمع|اعداد|إعداد|ع|عج|ص)\b")


def display(author: str) -> str:
    """«family، given» is turned into «given family»; a note in brackets («مترجم: …», «تحقيق …») is left out."""
    a = PAREN.sub(lambda m: " " if NOTE.match(m.group(1)) or len(m.group(1).split()) < 2 else m.group(0), (author or "").strip())
    a = re.sub(r"\s+", " ", a).strip()
    if "،" in a and "(" not in a.split("،")[0]:
        a = " ".join(reversed([x.strip() for x in a.split("،")]))
    return re.sub(r"\s+", " ", a)


def _existing(clusters, window: int = 3):
    """{first key of a cluster: [person ids]} the narrator databases may already hold: every word of one spelling is in a person's
    name (two words at least; a lone word needs a death year within ``window`` of the book's), and the person has no death year of
    his own or one within ``window``. Such an author is not made again: he is for a person to link (or to mark ``absent`` in
    ``icm/data/author_overrides.json`` once someone has read that none of them is he)."""
    from icm.build import authors as ba
    from icm.authors import toks
    found = {}
    people = {"noor": ba._noor(True), "kg": ba._kg(True)}
    inv = {k: defaultdict(list) for k in people}
    for k, ps in people.items():
        for p in ps:
            for v in p.variants:
                for t in set(v):
                    inv[k][t].append((p, set(v)))
    df = {k: defaultdict(int) for k in people}
    for k in people:
        for t, l in inv[k].items():
            df[k][t] = len(l)
    for cl in clusters:
        hits = set()
        for key in cl["keys"]:
            for form in ba.forms(cl["spellings"][key]):
                ts = set(form)
                if not ts:
                    continue
                for db in people:
                    rare = min(ts, key=lambda t: df[db].get(t, 0) or 10 ** 9)
                    for p, vs in inv[db].get(rare, ()):
                        if ts <= vs and (len(ts) >= 2 or (p.deaths and min(abs(d - cl["death"]) for d in p.deaths) <= window)):
                            if not p.deaths or min(abs(d - cl["death"]) for d in p.deaths) <= window:
                                hits.add(p.id)
        if hits:
            found[cl["keys"][0]] = sorted(hits)[:5]
    return found


def plan(authors_path: str, books_path: str, with_databases: bool = True) -> dict:
    from icm.authors import alias_deaths, alias_groups, key_of, toks
    hand_death = alias_deaths()                            # the year a hand group gives an author whose catalogue year is wrong
    table = json.load(open(authors_path, encoding="utf-8"))["authors"]
    books = json.load(open(books_path, encoding="utf-8"))
    titles: Dict[str, list] = defaultdict(list)
    for v in books.values():
        if v.get("author"):
            titles[key_of(v["author"], v.get("death"))].append(_title(v.get("title")))
    joined = {k for ks in alias_groups() for k in ks} | set(hand_death)      # a spelling without a year counts when a person put it in a group
    skipped, cand = [], {}
    for key, v in table.items():
        if v["ids"] or v.get("by_name"):
            continue                                       # a person the databases hold (or a suggestion for one)
        if SKIP.search(v["author"]) or not (0 < (v["death"] or 0) < 3000 or (not v["death"] and key in joined)):
            skipped.append(v)
            continue
        cand[key] = v
    # spellings of one author: same death year, one name inside the other (two words at least, one of them not a common first name)
    parent = {k: k for k in cand}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    by_death = defaultdict(list)
    for k, v in cand.items():
        if v["death"]:
            by_death[v["death"]].append(k)
    for ks in by_death.values():
        sets = {k: set(toks(display(cand[k]["author"]))) for k in ks}
        for a in ks:
            for b in ks:
                if a < b:
                    sa, sb = sets[a], sets[b]
                    s, t = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
                    shared_known = set(cand[a]["known"]) & set(cand[b]["known"])
                    if shared_known or (s and s <= t and any(x not in COMMON and len(x) >= (4 if len(s) >= 2 else 5) for x in s)):
                        parent[find(a)] = find(b)
    for ks in alias_groups():                              # spellings a person joined by hand: Arabic and Persian forms, a differing year
        ks = [k for k in ks if k in cand]
        for k in ks[1:]:
            parent[find(k)] = find(ks[0])
    groups: Dict[str, list] = defaultdict(list)
    for k in cand:
        groups[find(k)].append(k)
    persons = []
    for ks in groups.values():
        ks.sort(key=lambda k: (-cand[k]["n_books"], k))
        main = cand[ks[0]]
        seen = {" ".join(sorted(toks(main["author"])))}
        alias = []
        for k in ks[1:]:
            sig = " ".join(sorted(toks(cand[k]["author"])))
            if sig not in seen:
                seen.add(sig)
                alias.append(display(cand[k]["author"]))
        all_titles = [t for k in ks for t in titles.get(k, [])]
        uniq = list(dict.fromkeys(t for t in all_titles if t))
        n = sum(cand[k]["n_books"] for k in ks)
        note = f"گردآورنده‌ی {n} کتاب از کتابخانه‌ی ایبادالله (فهرست کتاب‌ها، نه نور یا گراف دانش): " + "؛ ".join(uniq[:8]) + (" …" if len(uniq) > 8 else "")
        known = sorted({x for k in ks for x in cand[k]["known"] if x.startswith("openiti:")})
        death = next((hand_death[k] for k in ks if k in hand_death), None) or next((cand[k]["death"] for k in ks if cand[k]["death"]), None)
        if not death:                                      # spellings without a year that no group gives one
            skipped += [cand[k] for k in ks]
            continue
        persons.append(dict(name=display(main["author"]), alias=alias, death=death, n_books=n, note=note, keys=ks, openiti=known,
                            spellings={k: cand[k]["author"] for k in ks}))
    maybe = _existing(persons) if with_databases else {}
    for p in persons:                                      # read by hand: no database holds him (author_overrides.json «absent»)
        if any(cand[k].get("absent") for k in p["keys"]):
            maybe.pop(p["keys"][0], None)
    kept = [p for p in persons if p["keys"][0] not in maybe]
    for p in persons:
        if p["keys"][0] in maybe:
            p["maybe"] = maybe[p["keys"][0]]
    kept.sort(key=lambda p: -p["n_books"])
    return dict(persons=kept, skipped=skipped, maybe_existing=[p for p in persons if p["keys"][0] in maybe])


def token_of(keys: List[str]) -> str:
    """The wiki token of an author's person, from his spellings: the same on the laptop (where v02's table is built with it) and on the
    server's wiki, so the command can be run on both."""
    return hashlib.md5(("author:" + min(keys)).encode("utf-8")).hexdigest()[:12]


def apply(c, persons: List[dict], user: str = USER) -> dict:
    """Write the persons; returns {spelling key: {"ids": ["wiki:<token>"], "by": "catalogue", "person_id": n}} (also for those already there)."""
    out, made = {}, 0
    for p in persons:
        have = [store.by_ext(c, "author", k) for k in p["keys"]]
        have = [h for h in have if h]
        if have:
            pid = have[0]
            tok = next((e for kind, e in store.ext_of(c, pid) if kind == "wiki"), None)
            for k in p["keys"]:
                out[k] = dict(ids=[f"wiki:{tok}"] if tok else [], by="catalogue", person_id=pid)
            continue
        with c:
            pid = store.create_person(c, p["name"][:300])
            tok = token_of(p["keys"])
            if store.by_ext(c, "wiki", tok) is not None:
                tok = store._wiki_token()
            exts = [("wiki", tok)] + [("author", k) for k in p["keys"]] + [("openiti", o.split(":", 1)[1]) for o in p["openiti"]
                                                                               if store.by_ext(c, "openiti", o.split(":", 1)[1]) is None]
            for kind, e in exts:
                c.execute("insert into person_ext(kind, ext_id, person_id) values (?,?,?)", (kind, e, pid))
            rev = store._rev(c, pid, "add", None, None, None, user, "از فهرست کتاب‌ها: گردآورنده‌ای که نور و گراف دانش ندارند")
            fields = [("name", p["name"])] + [("alias", a) for a in p["alias"]] + [("death_lo", str(p["death"])), ("death_hi", str(p["death"])), ("note", p["note"])]
            for f, v in fields:
                store._add_field(c, pid, f, v, SOURCE, rev)
            op = dict(op="add", display_name=p["name"], fields=[[f, v] for f, v in fields], ext=[[k, e] for k, e in exts], source=SOURCE)
            c.execute("update revision set after_json=?, op_json=? where id=?",
                      (json.dumps(dict(persons=[store.snapshot(c, pid)]), ensure_ascii=False), json.dumps(op, ensure_ascii=False), rev))
            store.refresh_fts(c, pid)
        made += 1
        for k in p["keys"]:
            out[k] = dict(ids=[f"wiki:{tok}"], by="catalogue", person_id=pid)
    out["_made"] = made
    return out


NARRATORS_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icm", "data", "wiki_narrators.json")


def narrator_token(key: str) -> str:
    """The wiki token of a narrator of ``icm/data/wiki_narrators.json``, from his key there: the same on every machine."""
    return hashlib.md5(("narrator:" + key).encode("utf-8")).hexdigest()[:12]


NARRATORS_AUTO_JSON = os.path.join(os.path.dirname(NARRATORS_JSON), "wiki_narrators_auto.json")
BY_HAND = "راوی‌ای که نور و گراف دانش ندارند؛ با دست از سندها خوانده شده"
BY_RULE = "راوی‌ای که نور و گراف دانش کسی همانندِ او ندارند؛ خودکار از نامِ کاملِ او در سندها ساخته شده (اطمینان در یادداشت)"


AUTO_CONF = {"high": "بالا", "medium": "متوسط", "low": "پایین"}
AUTO_WHY = {"": "هیچ شخصی با این نام و پدر در نور و گراف دانش نیست (مقایسه با همه‌ی فیلدهای هر دو پایگاه، بی‌نقطه و با یک حرف اختلاف)",
            "near": "هم‌نام‌وپدرهایی در پایگاه‌ها هستند، ولی نسبت یا جدّ یا کنیه‌ی ثبت‌شده‌شان با این نام نمی‌خواند",
            "era": "هم‌نام‌وپدرهایی در پایگاه‌ها هستند، ولی طبقه‌شان با راویانِ کنارِ او در سند نمی‌خواند",
            "rare": "هیچ شخصی با این نام و پدر در پایگاه‌ها نیست، ولی یک واژه‌ی نام کمیاب است و با یک حرف اختلاف نامی رایج می‌شود (شاید تصحیف)",
            "short": "هیچ شخصی با این نام و پدر در پایگاه‌ها نیست، ولی نام جز نام و پدر چیزی ندارد",
            "kunya": "نام با کنیه آمده و پایگاه‌ها کنیه‌ها را کامل ندارند: شاید همان کسی باشد که با نامش ثبت است",
            "ibn": "نام با «ابن …» آمده: شاید همان کسی باشد که با نامش ثبت است",
            "second": "در نام دو رشته‌ی «بن» هست (کنیه و نسبت میانِ نام، یا دو نام در یک جا)",
            "nofather": "نام بی‌پدر آمده است",
            "odd": "نام واژه‌ای دارد که در هیچ نامی از پایگاه‌ها نیست (نامی کمیاب، تصحیف، یا بریده‌ی نادرستِ سند)"}


def auto_note(p: dict) -> str:
    """The wiki note of a person made by rule (``wiki_narrators_auto.json``): where the name stands and how sure it is that the databases
    lack him."""
    return (f"خودکار از نامِ کامل در سندهای v02 ساخته شده (۲۰۲۶-۱۱-۲۷): {p.get('n', 1)} جا، نخست در «{p.get('book', '')}». اطمینان به نبودنش در پایگاه‌ها: "
            f"{AUTO_CONF.get(p.get('conf'), p.get('conf'))} — {AUTO_WHY.get(p.get('why') or '', '')}" + (f"؛ {p['more']}" if p.get("more") else "") + ".").replace("..", ".")


def narrators_apply(c, path: Optional[str] = None, user: str = USER, why: str = BY_HAND) -> dict:
    """The narrators no database holds, as persons of the wiki: name, other names, a note that says where he stands. Those read by hand
    from the chains (``icm/data/wiki_narrators.json``) or, with ``path`` = ``NARRATORS_AUTO_JSON``, those made by rule for the full names
    no database has anyone like (their note says how sure that is). {key: "wiki:<token>"}, with ``_made`` = how many were new (a person
    that exists only gets the spellings the list has gained since)."""
    try:
        persons = json.load(open(path or NARRATORS_JSON, encoding="utf-8"))["persons"]
    except (FileNotFoundError, KeyError, ValueError):
        persons = []
    out, made = {}, 0
    for p in persons:
        tok = narrator_token(p["key"])
        pid = store.by_ext(c, "wiki", tok)
        if pid is None:
            note = p.get("note") or (auto_note(p) if p.get("conf") else "")
            fields = [("name", p["name"])] + [("alias", a) for a in p.get("alias") or []] + ([("note", note)] if note else [])
            store.add_person(c, p["name"], fields, user, why, wiki=tok)
            made += 1
        else:                                                    # a spelling read later is added to the person made before
            have = {f["value"] for f in store.fields_of(c, pid)}
            more = [("alias", a) for a in p.get("alias") or [] if a not in have]
            if more:
                store.edit_fields(c, pid, user, add=more, note="نگارشِ دیگرِ نام در سندها", source=SOURCE)
        out[p["key"]] = "wiki:" + tok
    out["_made"] = made
    return out


BY_RIJAL = "راوی‌ای که نور و گراف دانش ندارند؛ از یک کتاب رجال که شاگرد، استاد یا جای او را می‌گوید"


def rijal_main(args) -> int:
    """``python3 -m narwiki rijal [--db PATH] [--yes]``: the men of ``icm build rijal`` whom no database holds, as persons (the same tokens on every machine)."""
    import argparse
    from icm.build import rijal
    a = argparse.ArgumentParser(prog="narwiki rijal"); a.add_argument("--db", default=None); a.add_argument("--yes", action="store_true"); a = a.parse_args(args)
    c = store.connect(a.db) if a.db else store.connect()
    persons = rijal.load().get("persons") or []
    new = [p for p in persons if store.by_ext(c, "wiki", narrator_token(p["key"])) is None]
    print(f"{len(persons)} persons, {len(new)} not in the wiki yet" + ("" if a.yes else "; nothing written (--yes writes)"))
    if a.yes:
        print(narrators_apply(c, rijal.DATA, why=BY_RIJAL)["_made"], "made")
    return 0


SURE = ("name+death", "prefix+death", "hand")


def enrich_plan(c, authors_path: str, books_path: str) -> List[dict]:
    """What the catalogue adds to the persons the databases already hold for book authors: the author's other spellings (as aliases), his death
    year when the wiki has none for him, and how many books he wrote with their first titles (source ``books``). Only for authors linked
    surely (name + death year, prefix + death year, by hand), never for a suggestion. [{pid, keys, add: [(field, value)]}]"""
    from icm.authors import key_of, toks
    table = json.load(open(authors_path, encoding="utf-8"))["authors"]
    books = json.load(open(books_path, encoding="utf-8"))
    titles: Dict[str, list] = defaultdict(list)
    for v in books.values():
        if v.get("author") and v.get("death"):
            titles[key_of(v["author"], v["death"])].append(_title(v.get("title")))
    by_pid: Dict[int, list] = defaultdict(list)
    for key, r in table.items():
        if not r["ids"] or not str(r.get("by") or "").startswith(SURE) or not (0 < (r["death"] or 0) < 3000):
            continue
        for i in r["ids"]:
            kind, _, ext = i.partition(":")
            if kind in ("noor", "kg"):
                pid = store.by_ext(c, kind, ext)
                if pid and key not in by_pid[pid]:
                    by_pid[pid].append(key)
    out = []
    for pid, keys in by_pid.items():
        have = store.fields_of(c, pid)
        sigs = {" ".join(sorted(toks(f["value"]))) for f in have if f["field"] in ("name", "alias") and f["value"]}
        sigs.add(" ".join(sorted(toks(store.get_person(c, pid)["display_name"]))))
        add = []
        for k in keys:
            sig = " ".join(sorted(toks(table[k]["author"])))
            if sig and sig not in sigs:
                sigs.add(sig)
                add.append(("alias", display(table[k]["author"])))
        death = table[keys[0]]["death"]
        if not any(f["field"] == "death_lo" for f in have):
            add += [("death_lo", str(death)), ("death_hi", str(death))]
        if not any(f["source"] == SOURCE and f["field"] == "note" for f in have):
            ts = list(dict.fromkeys(t for k in keys for t in titles.get(k, []) if t))
            n = sum(table[k]["n_books"] for k in keys)
            add.append(("note", f"گردآورنده‌ی {n} کتاب از کتابخانه‌ی ایبادالله: " + "؛ ".join(ts[:8]) + (" …" if len(ts) > 8 else "")))
        if add:
            out.append(dict(pid=pid, keys=keys, add=add, death_missing=any(f == "death_lo" for f, _ in add)))
    return out


def enrich_apply(c, items: List[dict], user: str = USER) -> int:
    for it in items:
        store.edit_fields(c, it["pid"], user, add=it["add"], note="از فهرست کتاب‌ها: اطلاعات گردآورنده", source=SOURCE)
    return len(items)


def main(argv=None) -> int:
    import argparse
    from icm import config as icm_config
    ap = argparse.ArgumentParser(prog="narwiki authors")
    ap.add_argument("--yes", action="store_true", help="write the persons (default: only show the plan)")
    ap.add_argument("--authors", default=os.path.join(icm_config.DATA_DIR, "authors.json"))
    ap.add_argument("--books", default=icm_config.BOOKS_META)
    ap.add_argument("--out", default=None, help="author_wiki.json (default: next to --authors)")
    ap.add_argument("--enrich", action="store_true", help="instead: add the catalogue's facts to the persons the databases already hold for authors")
    a = ap.parse_args(argv)
    if a.enrich:
        c = store.connect(readonly=not a.yes)
        items = enrich_plan(c, a.authors, a.books)
        n = lambda f: sum(1 for it in items for x, _ in it["add"] if x == f)
        print(f"{len(items)} persons to enrich: {n('alias')} spellings, {n('death_lo')} death years, {n('note')} notes")
        if a.yes:
            print(f"{enrich_apply(c, items)} persons edited in {config.DB}")
        else:
            print("preview only; --yes writes to", config.DB)
        return 0
    pl = plan(a.authors, a.books)
    ps = pl["persons"]
    print(f"{len(pl['maybe_existing'])} authors left out: the databases may hold them (a person with the same words and no death year, or within 3 years)")
    print(f"{len(ps)} persons for {sum(len(p['keys']) for p in ps)} spellings, {sum(p['n_books'] for p in ps)} books; {len(pl['skipped'])} authors skipped (imams, institutions, no year)")
    for p in ps[:15]:
        print(f"  {p['n_books']:4d} ف {p['death']}  {p['name']}   (+{len(p['alias'])} spellings)")
    if not a.yes:
        print("preview only; --yes writes to", config.DB)
        return 0
    c = store.connect()
    got = apply(c, ps)
    made = got.pop("_made")
    out = a.out or os.path.join(os.path.dirname(a.authors), "author_wiki.json")
    json.dump(dict(authors=got), open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"{made} persons made in {config.DB}; {len(got)} spellings -> {out}")
    nr = narrators_apply(c)
    print(f"{nr.pop('_made')} narrators made by hand ({len(nr)} in {os.path.basename(NARRATORS_JSON)})")
    nr = narrators_apply(c, NARRATORS_AUTO_JSON, why=BY_RULE)
    print(f"{nr.pop('_made')} narrators made by rule ({len(nr)} in {os.path.basename(NARRATORS_AUTO_JSON)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
