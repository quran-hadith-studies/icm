"""The names v02's table left open, as lists a rijal expert can work through.

``python -m icm build open-names`` reads the table ``chain_narrator`` (run it after ``build chain-narrators``) and writes, beside the
other data files (``external/icm``):

    open_names_for_expert.csv   the open names (≥2 words) that have candidates, one row per written name and tradition
    open_names_top2000.csv      its 2,000 rows with the most places (a file a spreadsheet opens at once)
    open_bare_names.csv         one-word names («محمد», «عبد الله»): open because nothing in the chain tells which one
    open_no_candidate_names.csv names no database person matches at all (a person to create, or wording the parser kept)

A row: the group, the number of places, the candidates (with what the databases say about each: the name he is known by, death year,
generation, city, grade, number of narrations), the books the name is in with their authors, the names usually written before and after
it, and two examples from its two main books: the hadith's id, the book, its author and his death year, the library, volume, page and
chapter, where the name stands in the chain, the whole chain as the identify stage reads it (who every other place is and how sure),
the isnad and the whole text of the hadith.

Groups: ``1_ambiguous`` (two or more persons carry every written word), ``2_one_ahead_not_word_for_word`` (one person carries every
word, but not as written: an ancestor skipped, another order), ``3_partial_match``, ``4_weak_probably_not_in_databases``,
``5_known_name_plus_extra_words`` (a person's whole name, then more words: a nisba that picks another person, or wording to cut).
"""
from __future__ import annotations

import collections
import csv
import functools
import os
import sqlite3

from .. import config

CELL = 30000                                                   # a spreadsheet cell holds 32,767 characters
SKIP = {"بن", "ابن", "بنت", "ال", "و"}
TIER_FA = {"exact": "قطعی", "auto": "خودکار", "suggested": "پیشنهاد", "none": "نامعلوم", "anon": "مبهم", "frag": "راوی نیست"}
EX = ["hadith_id", "book_code", "book_title", "author", "author_death", "library", "volume", "page", "chapter", "place_in_chain",
      "chain_as_read", "isnad", "text"]
HEAD = ["group", "places", "tradition", "written_name", "why_open", "extra_words_after_candidate", "candidates_may_be_one_person_held_twice",
        "candidate_1", "candidate_2", "candidate_3", "n_books", "main_books", "usual_name_before", "usual_name_after"] \
    + [f"example{j}_{c}" for j in (1, 2) for c in EX]


def out_dir() -> str:
    return os.path.dirname(config.NAMES_DB)


def group_of(written: str, cands: list) -> tuple:
    """(group, extra words, may be one person held twice) of an open name with its candidates (``identity.match``)."""
    from .. import names
    tk = lambda s: [t for t in names.written_key(s or "").split() if t not in SKIP]
    if not cands:
        return "6_no_candidate", "", ""
    top = cands[0]["cov"]
    full = sum(1 for c in cands if c["cov"] >= 0.95)
    g = ("1_ambiguous" if full >= 2 else "2_one_ahead_not_word_for_word" if full == 1 and top >= 0.95 else "3_partial_match" if top >= 0.7
         else "4_weak_probably_not_in_databases")
    w, extra, dup = tk(written), "", ""
    for c in cands[:3]:
        l = tk(c["label"])
        if len(l) >= 2 and len(w) > len(l) and w[:len(l)] == l:
            g, extra = "5_known_name_plus_extra_words", " ".join(w[len(l):])
            break
    if g.startswith("1") and len(cands) > 1:
        a, b = tk(cands[0]["label"]), tk(cands[1]["label"])
        if a == b or (len(set(a) & set(b)) >= 2 and (set(a) <= set(b) or set(b) <= set(a)) and abs(len(a) - len(b)) <= 2):
            dup = "yes"
    return g, extra, dup


def build(log=print) -> dict:
    from .. import corpus, identity, names, narrator_info, sanad_parse
    from . import chain_narrators
    chain_narrators.memoise()
    bm = corpus.books_meta()
    db = sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True)
    book = {r[0]: r[1] for r in db.execute("select rowid,book from hadith")}
    trad = lambda h: (bm.get(book.get(h), {}).get("tradition")) or "shia"
    kg = corpus.conn("kg")

    @functools.lru_cache(None)
    def label(pid):
        try:
            return identity._label(pid)
        except Exception:
            return pid

    @functools.lru_cache(None)
    def person(pid):
        kind, _, raw = pid.partition(":")
        try:
            if kind == "kg":
                r = kg.execute("select name,nickname,death_year,tabaka,rank,iqama,riwaya_qty from rawis where id=?", (int(raw),)).fetchone()
                bits = [f"{pid} {r['name']}"] + ([f"المشهور: {r['nickname']}"] if r["nickname"] and r["nickname"] != r["name"] else []) \
                    + ([f"ت {r['death_year']}"] if r["death_year"] else []) + ([f"الطبقة {r['tabaka']}"] if r["tabaka"] else []) \
                    + ([r["iqama"]] if r["iqama"] else []) + ([r["rank"]] if r["rank"] else []) + [f"روایات {r['riwaya_qty'] or 0}"]
                return " | ".join(bits)
            if kind == "noor":
                c = narrator_info.card(pid, 10)
                bits = [f"{pid} {c['name']}"]
                if c.get("laqab"):
                    bits.append("لقب: " + "، ".join(x["text"] for x in c["laqab"][:4]))
                if c.get("tabaqa"):
                    bits.append("طبقه: " + "، ".join(x["text"] for x in c["tabaqa"][:3]))
                bits += [c[f] for f in ("mazhab", "eval_summary") if c.get(f)]
                return " | ".join(bits + [f"روایات {c.get('n_hadith') or c.get('n_slots') or 0}"])
        except Exception:
            pass
        return f"{pid} {label(pid)}"

    def book_line(b):
        m = bm.get(b, {})
        return f"{m.get('title') or b} — {m.get('author') or '؟'}" + (f" (ت {m['death']})" if m.get("death") else "")

    def render(chain, at):
        out = []
        for n, (i, role, kind, name, clean, k, pid, tier, rule) in enumerate(chain, 1):
            s = f"{n}. {name}" + (" (مؤلف)" if role == "collector" else "")
            if pid:
                s += f" ⇐ {pid} {label(pid)} [{TIER_FA.get(tier, tier)}{':' + rule if rule and tier != 'exact' else ''}]"
            else:
                s += f" [{TIER_FA.get(tier, tier)}]"
            out.append("►► " + s + " ◄◄" if i == at else s)
        return "  ‖  ".join(out)

    def neighbour(p):
        if p is None:
            return "(ابتدا/انتهای سند)"
        i, role, kind, name, clean, k, pid, tier, rule = p
        return f"{pid} {label(pid)}" if pid and tier in ("exact", "auto") else f"«{clean or name}»"

    # 1. the open names: places, books, why open
    agg = collections.defaultdict(lambda: [0, collections.Counter(), None, collections.Counter()])
    for h, k, clean, rule in db.execute("select hrow,k,clean,rule from chain_narrator where tier='none' and role='narrator' and kind='name'"):
        a = agg[(k, trad(h))]
        a[0] += 1
        a[1][book[h]] += 1
        a[2] = clean
        a[3][rule or ""] += 1
    log(f"{len(agg)} open names, {sum(a[0] for a in agg.values())} places")
    # 2. their candidates and groups
    info = {}
    for n, ((k, t), (cnt, bk, clean, why)) in enumerate(sorted(agg.items(), key=lambda x: -x[1][0])):
        core = (identity.clean_parts(clean) or [clean])[0]
        cs = [] if sanad_parse.not_a_name(clean) else (identity.match(core, t, False, None) or [])
        if cs and identity._clear_lead(core, cs):
            continue                                            # the next build settles it (rule clear_lead)
        g, extra, dup = group_of(clean, cs)
        w = [x for x in k.split() if x not in SKIP]
        bare = len(w) <= 1 or (len(w) == 2 and w[0] == "عبد")     # «عبد الله» is one name
        info[(k, t)] = dict(g=g, extra=extra, dup=dup, bare=bare, clean=clean, places=cnt, books=bk, why=why.most_common(1)[0][0],
                            cands=[f"{person(c['id'])} | تطابق {round(c['cov'], 2)}" for c in cs[:3]])
        if n % 10000 == 0:
            log(f"  candidates {n}")
    top2 = {kk: [b for b, _ in v["books"].most_common(2)] for kk, v in info.items()}
    # 3. the chains: the neighbours of every open place, an example per main book
    prev, nxt, ex = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter), collections.defaultdict(dict)
    cur, chain = None, []

    def flush():
        if not chain:
            return
        chain.sort()
        h = cur[0]
        t, b = trad(h), book[h]
        body = [c[1:] for c in chain]                           # (i, role, kind, name, clean, k, pid, tier, rule)
        for n, c in enumerate(body):
            kk = (c[5], t)
            if c[7] != "none" or c[1] != "narrator" or kk not in info:
                continue
            prev[kk][neighbour(body[n - 1] if n else None)] += 1
            nxt[kk][neighbour(body[n + 1] if n + 1 < len(body) else None)] += 1
            if b in top2[kk] and b not in ex[kk]:
                ex[kk][b] = (h, n + 1, len(body), render(body, c[0]))
    for n, r in enumerate(db.execute("select hrow,aid,seq,i,role,kind,name,clean,k,pid,tier,rule from chain_narrator order by hrow,aid")):
        if (r[0], r[1]) != cur:
            flush()
            cur, chain = (r[0], r[1]), []
        chain.append(r[2:])
    flush()
    # 4. the files
    top = lambda c: " ؛ ".join(f"{v} ×{n}" for v, n in c.most_common(3))
    rows = {"main": [], "bare": [], "none": []}
    for kk, v in info.items():
        o = [v["g"], v["places"], kk[1], v["clean"], v["why"], v["extra"], v["dup"]] + (v["cands"] + ["", "", ""])[:3]
        o += [len(v["books"]), " ؛ ".join(f"{book_line(b)} ×{n}" for b, n in v["books"].most_common(3)), top(prev[kk]), top(nxt[kk])]
        for b in (top2[kk] + [None, None])[:2]:
            e = ex[kk].get(b) if b else None
            if not e:
                o += [""] * len(EX)
                continue
            h, pos, tot, chain_txt = e
            hid, vol, page, entry, matn, sanad = db.execute("select id,vol,page,entry,matn,sanad from hadith where rowid=?", (h,)).fetchone()
            m = bm.get(b, {})
            o += [hid, b, m.get("title") or "", m.get("author") or "", m.get("death") or "", m.get("source") or "", vol if vol else "", page or "",
                  (entry or "")[:500], f"{pos} از {tot}", chain_txt[:CELL], (sanad or "")[:CELL], (matn or "")[:CELL]]
        rows["none" if v["g"].startswith("6") else "bare" if v["bare"] else "main"].append(o)
    out, stats = out_dir(), {}
    files = {"main": "open_names_for_expert.csv", "bare": "open_bare_names.csv", "none": "open_no_candidate_names.csv"}
    for key, fn in files.items():
        rs = sorted(rows[key], key=lambda r: (r[0], -r[1]))
        _write(os.path.join(out, fn), rs)
        g = collections.Counter()
        p = collections.Counter()
        for r in rs:
            g[r[0]] += 1
            p[r[0]] += r[1]
        stats[fn] = {x: dict(names=g[x], places=p[x]) for x in sorted(g)}
    _write(os.path.join(out, "open_names_top2000.csv"), sorted(rows["main"], key=lambda r: -r[1])[:2000])
    return stats


def _write(path: str, rows: list) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(HEAD)
        w.writerows(rows)
