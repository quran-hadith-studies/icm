"""data/sister_tags.json: what the other copies of a hadith say about a name its own chain leaves open or only suggests.

``python -m icm build sister-tags`` (a minute; run after ``chain-narrators``, before the next one) reads v02's table ``chain_narrator`` and
the hadith reader's families (``families.sqlite`` of quran_web: every hadith in one family of copies at most). A place of a hadith and a
place of another hadith of its family are sisters when the written name is the same and at least one settled neighbour is the same person
(or both neighbours are written the same way). When the settled sisters of a place are one person:

    sure    the table's own suggestion, found without the copies, is that very person: two witnesses (rule ``sister``, the middle level)
    fill    the table has nobody: the sisters' person as a suggestion (rule ``sister_name``)
    other   the table's suggestion is another person: the sisters' person instead, a suggestion too (rule ``sister_other``), when the name is
            written for him elsewhere (the copies of ``AGAIN`` other families, or the words of his own name), and he stands between both
            neighbours, or the source itself links him in a copy, or two copies name him

    over    our counting of names and pairs made the place sure (``COUNTED``), and every copy the source itself linked beside the same company
            has another man of the same database: the sources' man instead, a suggestion (rule ``sister_other``; the name must be written for him)

Every place where they disagree is listed in ``external/icm/sister_disagree.tsv``. «أبيه» has company only beside the same son.

An Imam as the only common neighbour says nothing about a name of one word.
Never evidence: a place these two rules settled themselves (they would vouch for each other at the next build). A sure place of an
earlier run stays while its sisters still name the person. A written name that is two persons in one hadith is left out.
"""
from __future__ import annotations

import collections
import itertools
import json
import os
import sqlite3
import time
from typing import Dict, Optional

from .. import config

OWN = ("sister", "sister_name", "sister_other", "ifta_copy_same")
RELATIVES = {"ابيه", "ابوه", "ابي", "ابو", "جده", "جدي", "عمه", "عمي", "اخيه", "اخي", "امه", "امي", "خاله", "جدته", "عمته", "ابيها"}
# the rules that count: names in company, our own chains, a copy with a like name. Not: a reader, the source, the father of a settled son.
COUNTED = {"family", "twin_fuzzy", "ctx3", "ctx3_major", "prev", "prev_major", "next", "next_major", "pnext", "name", "name_major", "name_major_adj", "alike_both",
           "clear_lead", "wide_lead", "wide_like", "book_alike", "twin_like", "text_twin"}
AGAIN = 2
SURE = ("exact", "auto")
# an Imam's record in Noor and in the KG (as the hadith reader joins them)
IMAMS = {3902: 5722, 1136: 1281, 1341: 1336, 4013: 5739, 5485: 7187, 2107: 2163, 5936: 7728, 4231: 5818, 5486: 36196, 4171: 54201, 4744: 6388}

SAME_MAN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "same_man.json")
_IMAM_IDS = {f"noor:{n}" for n in IMAMS}


def out_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sister_tags.json")


def families_path() -> str:
    return os.environ.get("ICM_FAMILIES_DB") or os.path.join(os.path.dirname(os.path.dirname(config.V02_DB)), "quran-web", "hadith", "v02", "families.sqlite")


def _ro(p: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True)


def same_person(version_db: Optional[str], joined: bool = True) -> Dict[str, str]:
    """database id -> the id that stands for the man, where the databases hold him more than once (the merged narrator version, and with
    ``joined`` the pairs the copies of hadiths prove: data/same_man.json, build/same_man.py)."""
    out: Dict[str, str] = {}
    if version_db and os.path.exists(version_db):
        for k, e, canon in _ro(version_db).execute("select e.kind, e.ext_id, p.canon from ext e join person p on p.id = e.person_id where p.n_ext > 1"):
            out[f"{k}:{e}"] = canon
    for n, k in IMAMS.items():
        out[f"noor:{n}"] = out[f"kg:{k}"] = f"noor:{n}"
    if joined and os.path.exists(SAME_MAN):
        with open(SAME_MAN, encoding="utf-8") as f:
            pairs = json.load(f)["same"]
        up = {}
        for p, (q, _) in pairs.items():
            a, b = out.get(p, p), out.get(q, q)
            if a != b:
                up[a] = b
        for x in list(out) + [i for p, (q, _) in pairs.items() for i in (p, q)]:
            c = out.get(x, x)
            out[x] = up.get(c, c)
    return out


def beside(a: tuple, b: tuple, short: bool = False) -> bool:
    """Do two places stand in the same company? ``a`` / ``b``: ((person or None, written key) before, … after). For a ``short`` name (one
    word) an Imam alone is no company: half the «إبراهيم» of the corpus stand before al-Sadiq."""
    same = [x[0] for x, y in zip(a, b) if x[0] and x[0] == y[0]]
    if len(same) == 2 or any(not (short and p in _IMAM_IDS) for p in same):
        return True
    return all(x[1] and x[1] == y[1] and not (x[0] and y[0]) for x, y in zip(a, b))


def places(db: sqlite3.Connection, fam: Dict[int, int], canon: Dict[str, str]) -> Dict[tuple, list]:
    """(family, written key) -> [(hadith, person as stored, tier, rule, company)] over the narrator places of the families' hadiths."""
    hid = {r: int(i) for r, i in db.execute("select rowid, id from hadith") if str(i).isdigit() and int(i) in fam}
    got = collections.defaultdict(list)
    man = lambda p: canon.get(p, p)
    for (hrow, _), g in itertools.groupby(db.execute("select hrow, aid, k, pid, role, tier, rule from chain_narrator where tier != 'frag' "
                                                     "order by hrow, aid, i"), lambda r: r[:2]):
        h = hid.get(hrow)
        if h is None:
            continue
        pl = list(g)
        for j, (_, _, k, pid, role, tier, rule) in enumerate(pl):
            if role != "narrator" or not k or tier == "anon":
                continue
            nb = tuple((None, None) if q is None or q[4] != "narrator" else (man(q[3]) if q[5] in SURE and q[3] and q[6] not in OWN else None, q[2])
                       for q in (pl[j - 1] if j else None, pl[j + 1] if j + 1 < len(pl) else None))
            got[fam[h], k].append((h, pid, tier, rule, nb))
    return got


def decide(group: list, canon: Dict[str, str], short: bool = False, relative: bool = False) -> Dict[int, tuple]:
    """hadith -> ("sure" | "fill" | "other", person, the copy, its own suggestion, strong) for one written name of one family. ``strong``: more
    than one weak witness (between both neighbours, linked by the source itself, or in two copies)."""
    man = lambda p: canon.get(p, p)
    out: Dict[int, tuple] = {}
    over: Dict[int, Optional[tuple]] = {}
    bad = set()
    for h, pid, tier, rule, nb in group:
        if tier in SURE and rule not in OWN and not (tier == "auto" and rule in COUNTED and pid):
            continue
        votes = collections.defaultdict(collections.Counter)
        copy, strong = {}, set()
        linked = collections.defaultdict(collections.Counter)         # … of the copies the source itself linked
        for h2, p2, t2, r2, nb2 in group:
            if h2 != h and p2 and t2 in SURE and r2 not in OWN and beside(nb, nb2, short) and (not relative or nb[0][0] and nb[0][0] == nb2[0][0]):
                if t2 == "exact" or all(x[0] and x[0] == y[0] for x, y in zip(nb, nb2)) or copy.get(man(p2), h2) != h2:
                    strong.add(man(p2))
                votes[man(p2)][p2] += 1
                if t2 == "exact" and not r2:
                    linked[man(p2)][p2] += 1
                copy[man(p2)] = min(copy.get(man(p2), h2), h2)
        if tier in SURE and rule not in OWN:                         # our counting against the sources' own links
            if len(linked) == 1 and man(pid) not in linked:
                m, ids = next(iter(linked.items()))
                q = min(ids, key=lambda x: (-ids[x], x))
                if q.split(":")[0] == pid.split(":")[0]:
                    over[h] = None if h in over and (over[h] or ("", ""))[1] != q else ("over", q, copy[m], pid, True)
            continue
        if rule == "sister_other" and len(votes) != 1 and len(linked) == 1:
            votes = linked
        if len(votes) != 1:
            bad.add(h)                                               # (nobody, or the copies disagree)
            continue
        m, ids = next(iter(votes.items()))
        if rule == "sister_other":                                   # (put there by the copies: they still say so)
            v = ("other", min(ids, key=lambda x: (-ids[x], x)), copy[m], None, m in strong)
        elif pid and rule != "sister_name":
            v = ("sure" if man(pid) == m else "other", pid if man(pid) == m else min(ids, key=lambda x: (-ids[x], x)), copy[m], pid, m in strong)
        else:
            v = ("fill", min(ids, key=lambda x: (-ids[x], x)), copy[m], None, m in strong)
        if h in out and out[h][:2] != v[:2]:
            bad.add(h)
        out[h] = v
    for h, pid, tier, rule, _ in group:                              # the same name settled as another man in the same hadith
        if h in out and tier in SURE and pid and man(pid) != man(out[h][1]):
            bad.add(h)
    men = collections.defaultdict(set)
    for h, pid, tier, rule, _ in group:
        men[h].add(man(pid) if pid else None)
    return {**{h: v for h, v in out.items() if h not in bad}, **{h: v for h, v in over.items() if v and len(men[h]) == 1}}


def _named(k: str, pid: str) -> bool:
    """Are the words of the written name words of the person's own name?"""
    from .. import names, neighbours
    have = {t[2:] if t.startswith("ال") else t for t in neighbours.tokens(pid)}
    return bool(have) and all((t[2:] if t.startswith("ال") else t) in have for t in names.written_key(k).split() if t not in ("بن", "ابن"))


def run(src: Optional[str] = None, families: Optional[str] = None, dst: Optional[str] = None, log=print) -> dict:
    t0 = time.time()
    db = _ro(src or config.V02_DB)
    fam = dict(_ro(families or families_path()).execute("select hid, f from family"))
    canon = same_person(os.path.join(config.NARRATOR_VERSIONS_DIR, "v1m.sqlite"))
    pl = places(db, fam, canon)
    log(f"{len(pl)} names in {len(set(fam.values()))} families ({time.time() - t0:.0f}s)")
    kinds: Dict[str, dict] = dict(sure={}, fill={}, other={}, over={})
    listed = []
    man = lambda p: canon.get(p, p)
    called = collections.defaultdict(set)                            # (written key, person) -> families in which a sure place has them
    for (f, k), group in pl.items():
        for _, p, t, r, _ in group:
            if p and t in SURE and r not in OWN and len(called[k, man(p)]) <= AGAIN:
                called[k, man(p)].add(f)
    refs: Dict[str, dict] = {}
    for (fam_, k), group in pl.items():
        if all(t in SURE and r not in OWN and (t == "exact" or r not in COUNTED) for _, _, t, r, _ in group):
            continue
        for h, (kind, pid, copy, own, strong) in decide(group, canon, len(k.split()) == 1, k in RELATIVES).items():
            use = kind in ("sure", "fill") or strong and (k in RELATIVES or len(called[k, man(pid)] - {fam_}) >= AGAIN or _named(k, pid))
            if kind in ("other", "over"):
                listed.append((h, k, own or "", pid, copy, "used" if use else ""))
            if use:
                kinds[kind].setdefault(str(h), {})[k] = pid
                refs.setdefault(str(h), {})[k] = f"v02:{copy}"
    n = {x: sum(len(v) for v in d.values()) for x, d in kinds.items()}
    n["listed"] = len(listed)
    note = ("What the other copies of a hadith say about a name (icm/build/sister_tags.py). v02 hadith id -> {written key: person}: «sure», the copies' "
            "person is the one the place's own evidence suggested (rule sister, middle level); «fill», the place had nobody (rule sister_name, a "
            "suggestion); «other», its own evidence suggested someone else, «over», our counting made someone else sure against the sources' own links (rule sister_other, a suggestion). «refs»: the copy. Only ids; made anew from the table chain_narrator at each run.")
    dst = dst or out_path()
    with open(dst + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(note=note, sure=dict(sorted(kinds["sure"].items())), fill=dict(sorted(kinds["fill"].items())), other=dict(sorted(kinds["other"].items())), over=dict(sorted(kinds["over"].items())), refs=dict(sorted(refs.items()))),
                  f, ensure_ascii=False, separators=(",", ":"))
    os.replace(dst + ".tmp", dst)
    if dst == out_path():
        with open(os.path.join(os.path.dirname(config.NAMES_DB), "sister_disagree.tsv"), "w", encoding="utf-8") as f:
            f.write("hadith\tname\tsuggested\tsister_person\tsister_hadith\tused\n")
            f.writelines("\t".join(map(str, r)) + "\n" for r in sorted(listed))
    log(f"{n} ({time.time() - t0:.0f}s) -> {dst}")
    return n
