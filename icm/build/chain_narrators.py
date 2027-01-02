"""v02's narrators: for every place of every isnad of the hadith with a text isnad, who the identify stage reads it as, and how sure.

``python -m icm build chain-narrators`` runs ``identity.build`` over the whole v02 corpus (slices of 1000 hadiths in book order, 8
processes, resumable) and writes the table ``chain_narrator`` into v02's ``hadith.sqlite``. One row per place of a chain
(``hrow`` is the hadith's rowid, ``aid`` the chain, ``i`` the place's number in the chain as everywhere in ICM):

    tier   exact      a database id (Noor slot, KG tag, hadith.ai link, a book's author)
           auto       the middle level: a rule found him (``rule``: family, twin, ctx3, prev, next, author_again, imam_title, derived …)
           suggested  a suggestion, not a sure one: ``e["sugg"]`` (author_name, adj, …) or the name's best candidate when the name
                      matching is clear (``rule`` = ``default``, ``derived`` for «أبيه» read from the narrator before)
           none       nothing decided; ``cand`` / ``cand_tier`` hold the best candidate of the name matching, if any; ``rule`` says
                      why it is open (``open:relative`` / ``open:similar`` / ``open:unlisted`` / ``open:no_candidate`` / ``open:one_candidate`` / ``open:ambiguous``)
           anon       an unnamed narrator («رجل», «عدة من أصحابنا»)
           frag       no narrator: a sentence of commentary, a quoted work (``rule`` = wording / work / frag), a word the rules never read as
                      a name (``not_a_name``: «الله», a cut «أبو», «عليهم»)

Only ``exact`` and ``auto`` are what a project uses without the user; the rest waits for a person. The slice is the project of the
``family`` rule (the same name beside the same neighbour in a chain with ids), so a row is a function of the corpus and the data files.

``how`` (JSON) is the process that gave a place its person (or its group, or its «no narrator»): ``by`` for a sure link (Noor's own
linked isnad, hadith.ai's link, the book catalogue, the narrator wiki), and for a rule what it counted (``n`` of ``tot``), its measured
precision (``prec``), the settled neighbours it stood between (``before`` / ``after``), and its evidence (``ev``: the copy of the
hadith a tag was read from, the key the project's own chains gave, the reader's note, how a wiki person was made, the outside entries).
What each rule does is said once in the table ``chain_narrator_rule``; ``chain_narrator_added`` holds every item added by hand or made
by a rule (wiki persons, hand readings, authors read by hand, wording) with the process that made it.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from typing import Dict, List, Optional

from .. import config

TABLE = """
create table chain_narrator(
  hrow integer, aid text, i integer, seq integer, src text, role text, kind text,
  name text, clean text, k text, term text,
  pid text, tier text, rule text, score real, cand text, cand_tier text, flag text, how text);
"""
BATCH = 1000


def work_dir() -> str:
    return os.path.join(os.path.dirname(config.NAMES_DB), "chain_narrators.work")


def memoise() -> None:
    """The name lookups are deterministic per name: remember them over a whole run (a speed-up of ~5×)."""
    from .. import identity, names

    def memo(mod, fn):
        orig, cache = getattr(mod, fn), {}

        @functools.wraps(orig)
        def w(*a, **kw):
            key = (a, tuple(sorted(kw.items())))
            try:
                hit = cache[key]
            except KeyError:
                hit = cache[key] = orig(*a, **kw)
            except TypeError:
                return orig(*a, **kw)
            return copy.deepcopy(hit)
        setattr(mod, fn, w)
    for m, f in ((identity, "kg_candidates"), (identity, "noor_candidates"), (identity, "_father_by_name"), (names, "persons_written")):
        memo(m, f)


UNLISTED_COV = 0.85                  # below this share of the written words, the nearest person of the databases is another man


def OPEN_WHY(e: dict, cands: list, clean: Optional[str] = None) -> str:
    """Why a place is still open (``rule`` of a ``none`` row): ``open:relative`` (the person before him is not settled), ``open:similar`` (a full
    name several persons of the databases are like: ``widefit.like``), ``open:unlisted`` (a full
    name, three words and more, that no person of the databases fits: a person to add, not a choice to make), ``open:no_candidate`` (no database
    has the name, and it is short: a person to add, or not a name), ``open:one_candidate`` (one weak match) or ``open:ambiguous`` (several persons
    carry the name, nothing in the book, the author, the corpus or the neighbours tells which)."""
    from .. import names
    if e["kind"] == "relative":
        return "open:relative"
    if e.get("alike"):
        return "open:similar"
    full = len(names.written_key(clean or e.get("clean") or e["name"] or "").split()) >= 3
    if full and max((c.get("cov") or 0 for c in cands), default=0) < UNLISTED_COV:
        return "open:unlisted"
    return "open:no_candidate" if not cands else "open:one_candidate" if len(cands) == 1 else "open:ambiguous"


# rules that read a written name or a data file only: the neighbours they stood between are no part of their process
NO_CONTEXT = {"sister", "sister_name", "sister_other", "site_tag", "text_twin", "twin_like", "twin", "twin_fuzzy", "manual", "manual_unsure", "author_hand", "author_unsure", "author_again",
              "author_name", "author_words", "author_self", "imam_title", "imam_lineage", "prophet", "school_imam", "new_person", "new_person_low",
              "wide_lead", "wide_lead_weak", "wide_lead_dots", "wide_like", "wide_like_weak", "wide_like_name", "clear_lead", "like_written",
              "cited_name", "cited_source", "term_imam", "worded_imam", "gpt_research", "gpt_cited", "gpt_research_unsure"}
_EXACT_BY = {"noor_slots": "Noor's own linked isnad (the slot's narrator id)", "hadithai": "hadith.ai's link of the narrator",
             "kg": "the KG's hand tag", "text": "a sure link of the identify stage"}


def _how(e: dict, role: str, src: Optional[str], tier: str, rule: Optional[str], k: str, beside: tuple, c0: Optional[dict] = None) -> Optional[str]:
    """The ``how`` of a row: the process that gave the place what the row says (see the module's doc)."""
    from .. import identity
    h: dict = {}
    if tier == "exact":
        if rule == "book_cited":
            h["by"] = "the author of the book the isnad opens with (data/cited_books.json)"
        elif e.get("by") == "wiki":
            h["by"] = "the narrator wiki approved this written name for this person"
        elif role == "collector":
            a = next((c.get("author") for c in e.get("cands") or [] if c.get("author")), None)
            h["by"] = "the book's author: name and death year in the catalogue agree with exactly one person" + (f" ({a})" if a else "")
        else:
            h["by"] = _EXACT_BY.get(src or "", f"a sure link ({src})")
    elif tier in ("auto", "suggested") and (e.get("auto") if tier == "auto" else e.get("sugg")):
        a = e["auto"] if tier == "auto" else e["sugg"]
        h = {x: a[x] for x in ("src", "n", "tot", "prec", "conf", "refs", "from", "ev") if a.get(x) not in (None, "", [], {})}
        if rule in ("manual", "manual_unsure", "manual_place"):
            note = identity._MANUAL.get("notes", {}).get(k)
            h["ev"] = dict(h.get("ev") or {}, read="by hand (data/manual_names.json)", **({"note": note} if note else {}))
        elif rule in ("new_person", "new_person_low"):
            got = identity.NEW_MADE.get(k)
            if got:
                h["ev"] = dict(made="a wiki person made for this written name (data/wiki_narrators_auto.json)", **got)
        elif rule in ("author_hand",):
            got = identity.AUTHOR_HAND.get(k) or {}
            h["ev"] = dict(read="by hand (data/author_hand.json)", **({"note": got["why"]} if got.get("why") else {}))
    elif tier in ("auto", "suggested") and c0 is not None:                # a card's default: the name matching's best candidate
        h = dict(by="counted from the narrator before (a relative, from the Imams' table or the databases' pairs)" if c0.get("derived")
                 else "the best candidate of the name matching, clear enough to be the card's default",
                 **{x: round(c0[x], 3) for x in ("score", "cov") if isinstance(c0.get(x), (int, float))})
    elif tier == "anon" and e.get("group"):
        h = dict(by="the book's own rule names the group (data/book_rules.json)", source=e["group"].get("source"))
    elif tier == "anon" and e.get("nobody"):
        got = identity.AUTHOR_HAND.get(k) or {}
        h = dict(by="read by hand: no single person (data/author_hand.json)", **({"note": got["why"]} if got.get("why") else {}))
    if not h:
        return None
    if tier in ("auto", "suggested") and rule not in NO_CONTEXT and any(beside):
        h.update({x: v for x, v in zip(("before", "after"), beside) if v})
    return json.dumps(h, ensure_ascii=False, separators=(",", ":"))


def _beside(elems: list, j: int) -> tuple:
    """(person, person): the nearest settled places before and after place ``j`` of a chain, frags skipped."""
    def find(rng):
        for x in rng:
            o = elems[x]
            if o.get("frag"):
                continue
            return o.get("exact") or (o.get("auto") or {}).get("id")
        return None
    return find(range(j - 1, -1, -1)), find(range(j + 1, len(elems)))


def rows_of(res: dict, hrow_of: dict, book_of: Optional[dict] = None) -> list:
    """The table rows of one ``identity.build`` result (``book_of``: the book of each hadith, for the hand rules that hold in one book)."""
    from .. import identity, names
    out = []
    cards = res["cards"]
    for ch in res["chains"]:
        hrow = hrow_of.get(ch["wid"])
        if hrow is None:
            continue
        book = (book_of or {}).get(ch["wid"])
        for seq, e in enumerate(ch["elems"]):
            role = "collector" if (e.get("role") == "collector" or e["kind"] == "collector") else "narrator"
            clean = e.get("clean")
            if clean is None:
                parts = identity.clean_parts(e["name"]) if e["kind"] == "name" else []
                clean = parts[0] if parts else e["name"]
            cands = e.get("cands") or []
            pid = rule = cand = cand_tier = None
            score = c0 = None
            if e.get("exact"):
                tier, pid, rule = "auto" if e.get("cited") == "before" else "exact", e["exact"], "book_cited" if e.get("cited") else None
            elif e.get("auto"):
                tier, pid, rule, score = "auto", e["auto"]["id"], e["auto"]["rule"], e["auto"].get("prec")
            elif e.get("nobody"):                                        # an author that is not one person (data/author_hand.json)
                tier, rule = "anon", e["nobody"]
            elif e["kind"] == "anon":
                tier = "anon"
                if e.get("group"):                                       # a book's own rule names the group (data/book_rules.json)
                    rule, cand = "group:" + e["group"]["rule"], ";".join(m[1] or m[0] for m in e["group"]["members"])
            elif e.get("frag"):
                tier, rule = "frag", e["frag"] if isinstance(e["frag"], str) else "frag"
            elif e.get("sugg"):
                tier, pid, rule, score = "suggested", e["sugg"]["id"], e["sugg"]["rule"], e["sugg"].get("prec")
            else:
                cd = cards.get(e.get("card") or "")
                top = (cd or {}).get("candidates") or []
                if cd and cd.get("default"):
                    c0 = next((c for c in top if c["id"] == cd["default"]), top[0])  # (its process goes into ``how``)
                    tier, pid = "suggested", cd["default"]
                    rule, score = ("derived" if c0.get("derived") else "default"), c0.get("score")
                    if c0.get("certain"):
                        tier, rule = "auto", "derived"                   # a relative counted from an exact narrator (Imams' table, Noor's pairs)
                elif role == "narrator" and e["kind"] == "name" and not identity.is_place(e, book):
                    tier, rule = "frag", "not_a_name"                    # a word the rules never read as a name («الله», a cut «أبو», «عليهم»)
                else:
                    tier = "none"
                    rule = OPEN_WHY(e, cands, clean)
                    if cands:
                        cand, cand_tier, score = cands[0]["id"], cands[0].get("tier"), cands[0].get("score")
            if tier == "none" and e.get("hidden") and not names.is_written(names.written_key(e["name"] or "")) and not identity._LOOKS_LIKE_A_NAME & set((e["name"] or "").split()):
                tier, rule = "frag", "wording"                           # (a scrap between two of Noor's tags: «عمي حماما», «بالمدينة فأرسل إلى»)
            flag = ",".join(k for k in ("rep", "par", "hidden", "imam_hint", "opening", "in_text", "skipped", "reread", "partner", "filled", "recut", "stated") if e.get(k)) or None
            k = names.written_key(clean or "")
            how = _how(e, role, ch.get("source"), tier, rule, k, _beside(ch["elems"], seq) if tier in ("auto", "suggested") else (None, None), c0)
            out.append((hrow, ch["aid"], e["i"], seq, ch.get("source"), role, e["kind"], e["name"], clean, k,
                        e.get("term"), pid, tier, rule, score, cand, cand_tier, flag, how))
    return out


def todo(c: sqlite3.Connection, lo: int = 0, hi: int = 1 << 60) -> List[int]:
    """The hadiths a chain can be read of: an isnad of any length («عن ابن عباس قال»; until identify 54 only those over 20 characters), or a text that
    opens with whom the narrator asked (``sanad_parse.opening``) or goes on with the isnad (``isnad_in_text``)."""
    from .. import identity, sanad_parse
    known = lambda n: True
    linked = linked_ids()
    said = stated_ids()
    out = []
    for r, isnad, matn, i, book in c.execute("select rowid, length(sanad) > 0, matn, id, book from hadith where rowid between ? and ? order by rowid", (lo, hi)):
        t = (matn or "")[:700]
        if isnad or i in linked or sanad_parse.opening(t, known) or sanad_parse.isnad_in_text(t, known) or sanad_parse.head_source("", t, known) or identity._led_chain("", t, book) or i in said or identity._bare("", matn, book):
            out.append(r)
    return out


def stated_ids() -> set:
    """The hadiths whose narrator the source states beside them (``icm.rawi``)."""
    from .. import hadithai, rawi
    if not hadithai.available():
        return set()
    try:
        return {str(h) for h, n in hadithai._conn().execute("select hid, name from stated") if rawi.men(n)}
    except sqlite3.OperationalError:
        return set()


def linked_ids() -> set:
    """The hadiths whose isnad Noor linked by hand or hadith.ai tagged, also when the corpus has it inside the text and the isnad column is empty (Wasail, the Faqih):
    18,630 of them had no narrator until identify 56."""
    from .. import hadithai
    if not os.path.exists(config.NARRATORS_DB):
        return set()
    n = sqlite3.connect(f"file:{config.NARRATORS_DB}?mode=ro", uri=True)
    try:
        out = {str(config.NOOR_OFFSET + r[0]) for r in n.execute("select distinct hadith_id from slot")}
    finally:
        n.close()
    if hadithai.available():                                    # hadith.ai's own tags, under the bare number and Noor's
        for (h,) in hadithai._conn().execute("select distinct hid from mention where i >= 0"):
            out |= {str(h), str(config.NOOR_OFFSET + h)}
    return out


def bare(rows) -> set:
    """The chains with no narrator in them: the book's author alone, or wording only («وروي»). A short isnad gives no chain then."""
    return {r[1] for r in rows} - {r[1] for r in rows if r[5] == "narrator" and r[12] != "frag"}


def run_shard(shard: int, nshard: int, out: str, log=print, only: Optional[str] = None) -> None:
    from .. import corpus, identity
    from . import own_isnad
    memoise()
    os.makedirs(out, exist_ok=True)
    db = sqlite3.connect(os.path.join(out, f"shard{shard}.sqlite"))
    db.executescript(TABLE.replace("create table", "create table if not exists", 1)
                     + "create table if not exists done(lo integer primary key, n_hadith integer, n_rows integer, secs real);")
    c = corpus.conn("v02")
    rows = [int(x) for x in open(only)] if only else todo(c)
    per = (len(rows) + nshard - 1) // nshard
    rows = rows[shard * per:(shard + 1) * per]
    have = {r[0] for r in db.execute("select lo from done")}
    his = {"v02:" + i: x for i, x in own_isnad.todo(c).values()}               # (isnads that hold the page before them)
    for b in range(0, len(rows), BATCH):
        lo = rows[b]
        if lo in have:
            continue
        t = time.time()
        pairs = c.execute(f"select id, rowid from hadith where rowid in ({','.join(map(str, rows[b:b + BATCH]))})").fetchall()
        got = {"v02:" + str(i): corpus.get("v02:" + str(i)) for i, _ in pairs}
        got = {w: dict(r, sanad=his[w]) if r and w in his else r for w, r in got.items()}
        recs = [r for r in got.values() if r]
        hrow_of = {"v02:" + str(i): rid for i, rid in pairs}
        book_of = {w: r.get("book") for w, r in got.items() if r}
        try:
            res = identity.build(recs)
        except Exception as x:                                   # a slice that fails is left for the next run
            log(f"shard {shard} slice {lo} failed {x!r}")
            continue
        ins = rows_of(res, hrow_of, book_of)
        short = {hrow_of[w] for w, r in got.items() if r and len(r.get("sanad") or "") <= 20}
        empty = bare(ins)
        ins = [r for r in ins if r[0] not in short or r[1] not in empty]
        db.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", ins)
        db.execute("insert into done values (?,?,?,?)", (lo, len(recs), len(ins), time.time() - t))
        db.commit()
        log(f"shard {shard} slice {lo}: {len(recs)} hadiths, {len(ins)} places ({time.time() - t:.0f}s)")
    log(f"shard {shard} finished")


def merge(out: str, dst: Optional[str] = None, log=print) -> dict:
    """The shards' rows into ``dst``'s table ``chain_narrator`` (replaced), in one transaction."""
    from .. import STAGE_VERSIONS
    dst = dst or config.V02_DB
    c = sqlite3.connect(dst, timeout=600, isolation_level=None)
    shards = sorted(f for f in os.listdir(out) if f.startswith("shard") and f.endswith(".sqlite"))
    for k, f in enumerate(shards):
        c.execute(f"attach ? as s{k}", (os.path.join(out, f),))
    c.execute("begin")
    c.execute("drop table if exists main.chain_narrator")
    c.execute("drop table if exists main.chain_road")
    c.execute(TABLE.replace("create table chain_narrator", "create table main.chain_narrator"))
    n = 0
    for k, f in enumerate(shards):
        n += c.execute(f"insert into main.chain_narrator select * from s{k}.chain_narrator").rowcount
        log(f"  {f}: {n} rows so far")
    c.execute("create index main.chain_narrator_hrow on chain_narrator(hrow, aid, i)")
    c.execute("create index main.chain_narrator_pid on chain_narrator(pid)")
    c.execute("create index main.chain_narrator_k on chain_narrator(k)")
    c.execute("create table if not exists chain_narrator_meta(k text primary key, v text)")
    _rule_table(c)
    _added_table(c)
    tiers = dict(c.execute("select tier, count(*) from main.chain_narrator group by 1").fetchall())
    meta = dict(built=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), identify=STAGE_VERSIONS["identify"], rows=n, tiers=tiers)
    c.executemany("insert or replace into chain_narrator_meta values (?,?)", [(k, json.dumps(v)) for k, v in meta.items()])
    c.execute("commit")
    c.close()
    return meta


def rule_texts() -> dict:
    """rule -> (what it does, measured precision or tier) from the help page's table of rules (``static/help_fa.js``), the reason a
    candidate shows (``identity.AUTO_SRC_FA`` / ``SUGG_FA``) where the help page has none."""
    import re
    from .. import identity
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "help_fa.js")
    out = {}
    for m in re.finditer(r"^\s*\['([a-z0-9_:]+)',\s*'((?:[^'\\]|\\.)*)',\s*'((?:[^'\\]|\\.)*)'\]", open(path, encoding="utf-8").read(), re.M):
        out.setdefault(m.group(1), (m.group(2), m.group(3)))
    for d, tier in ((identity.AUTO_SRC_FA, "خودکار"), (identity.SUGG_FA, "پیشنهاد")):
        for r, t in d.items():
            out.setdefault(r, (t, tier))
    return out


OPEN_TEXT = {"open:relative": "a relative («أبيه», «جده») of a narrator who is not settled, or whose relative no source gives",
             "open:similar": "a full name several database persons are like (widefit.like); nothing told which",
             "open:unlisted": "a full name no database person fits: a person to add",
             "open:no_candidate": "no database person carries the name, and it is short: a person to add, or not a name",
             "open:one_candidate": "one weak match only",
             "open:ambiguous": "several persons carry the name; nothing in the book, the author, the corpus or the neighbours told which"}


# the rules the help page and the reasons do not describe (a frag, an unnamed place, the names model's tiers)
RULE_TEXT = {"": "an unnamed narrator: the written words name nobody («رجل», «بعض أصحابنا», «عدة من أصحابنا» without the book's rule)",
             "wording": "no narrator: words of the isnad or of the text the parser kept as a place (data/sanad_terms.json, read by hand)",
             "work": "no narrator: the title of a book («المحاسن», «فقه الرضا»)",
             "frag": "no narrator: a piece the parser cut wrongly",
             "gpt_wording": "no narrator: a researcher in ChatGPT read the place and found no transmitter there (a citation, a person spoken "
                            "about, words; data/gpt_research.json, the reading in the table chain_narrator_research)", "siglum": "no narrator: a siglum of a source (Bihar's «ل»، «ب»)",
             "reference": "no narrator: a reference to a volume and page («الكافي 1/3/303/6»)", "date": "no narrator: a date or a number",
             "place": "no narrator: a town or a place («بنيسابور»)", "not_a_name": "no narrator: a word no rule reads as a name («الله», a cut «أبو»)",
             "author_group": "an author that is no single person, read by hand (data/author_hand.json): a group, two authors, unknown",
             "ctx3_major": "the names model (icm/names.py): the written name between the same two written neighbours is this person in most of the "
                           "databases' tagged chains (Noor's slots, the KG's tags), measured leaving each book out",
             "next_major": "the names model: the written name before the same written neighbour is mostly this person in the databases' tagged chains",
             "pprev": "the names model: the written name after a settled person is this person in the databases' tagged chains",
             "pnext": "the names model: the written name before a settled person is this person in the databases' tagged chains",
             "forefathers": "«عن آبائه»: the unspecified Imam (the forefathers)", "prophet": "the Prophet, by the words written («رسول الله»)",
             "default": "the best candidate of the name matching, clear enough to be the card's default (a suggestion)",
             "copies": "the hadith names nobody: the last narrator of its other copies in other books, who agree (icm/build/copies.py); a suggestion",
             "unnamed_imam": "a saying with «عليه السلام» but no name: the Imam of the whole book, or the one two of heading, section and the hadith before agree on; a suggestion",
             "wording_word": "no narrator: words of the text («یجلس», «رکعتی الفجر»); none of them stands where names stand in all the texts (icm/build/wording.py, data/wording_places.json)",
             "mended": "another man than the rules gave: the author's book is named with him, or the years of the men around him forbid the other (icm/build/mended.py); open where nobody fits",
             "ifta_regained": "dropped as wording before; the Ifta's «جامع السنة» names a man there and his name stands in the words (build/regained.py)",
             "regained": "dropped as wording before; the words are a name, or a name behind «ذكر», «حدث», «دخلت على» …, and both neighbours know him (build/regained.py)",
             "merged": "the nearly identical copies of the hadith have another man, or one where we had nobody, at the same place of the same isnad, tagged there by hand (an open name: also our own sure man of a copy); a suggestion (icm/build/merged.py)",
             "merged_added": "a new place: a hand-tagged, nearly identical copy of the hadith has him, and his name stands in our words at that place (icm/build/merged.py); a suggestion",
             "book_base": "a new place: the book is a commentary, and he is the author of the book whose isnads it repeats (icm/build/conventions.py, data/book_conventions.json); a suggestion",
             "sourced": "a new place: the hadith names the book it takes from and leaves him out; he stands in that book's own hand-tagged isnad of the same hadith (icm/build/sourced.py); a suggestion",
             "sourced_text": "the same, and his name stands in our words behind our last narrator; a suggestion",
             "written_and": "a new place: he stands in our isnad beside one of ours, joined by «و», and the source's list lost him (icm/build/written.py); a suggestion",
             "written_imam": "a new place: an Imam in «عن أبيه … عن أبيه …» the source's list lost, known by his place in the row; a suggestion",
             "written_letter": "a new place: the man an Imam answers in a letter («كتب الرضا إلى محمد بن سنان»); a suggestion",
             "written_one": "a new place: he stands in our isnad between two of ours (or behind the last), and the source's list lost him; a suggestion",
             "written_row": "another man: right behind an Imam «أبيه» is his father, and his father's full name is his father; a suggestion",
             "written_spoken": "another man: the same inside the Imam's own words («إن أبي حدثني عن أبيه عن جده»); a suggestion",
             "written_book": "another man: the one before died long after the book's author, and the book has this name beside the same man by hand for him; a suggestion",
             "written_chain": "the source's chain belongs to another text; this is the isnad our own reader has in this one (icm/build/written.py); a suggestion",
             "merged_same": "our suggestion, and a hand-tagged copy of the hadith has the same man at the same place (icm/build/merged.py)",
             "opener": "a new place: the text opens with him («أن عمر سئل …») where the isnad stops; the verb is one with which the Ifta counts him as a narrator, and the last man narrates from him elsewhere (icm/build/opener.py); a suggestion",
             "ifta_path": "a new place: the Ifta's «جامع السنة» has him on a path of the same hadith and his name stands in our text there (icm/build/paths.py); a suggestion",
             "picked": "several men fit the name: the chooser that learned from the known places and a language model name the same one, and the years allow him "
                       "(icm/build/picked.py, data/picked_names.json); a suggestion. The others who are possible: chain_narrator_maybe",
             "ifta": "the Saudi Ifta's «جامع السنة» tags the name in the same hadith with this man: an open name, or another man than the suggestion we had (icm/build/ifta.py)",
             "ifta_same": "the man we suggested is the one the Ifta's «جامع السنة» tags in the same hadith (icm/build/ifta.py)",
             "ifta_other": "we were sure of another man; the Ifta's «جامع السنة» tags this one, and he is the one who stands beside these neighbours elsewhere (icm/build/ifta.py); a suggestion",
             "ifta_doubt": "we were sure of him; the Ifta's «جامع السنة» tags another man, and the neighbours do not tell who is right (icm/build/ifta.py); a suggestion since",
             "ifta_copy": "in another book's copy of this hadith the Ifta's «جامع السنة» tags the same written name, in the same company, with this man (icm/build/ifta.py); a suggestion",
             "ifta_copy_same": "the man we suggested is the one the Ifta's «جامع السنة» tags in another book's copy of this hadith (icm/build/ifta.py)",
             "jawami": "«جوامع الكلم» (Offok / Islamweb) numbers the name in the same text with this man: an open name, or another man than the suggestion we had (icm/build/jawami.py); a suggestion",
             "jawami_added": "a man our reading left out: «جوامع الكلم» has him between these two in an isnad of the same text, and his name stands in our text there (icm/build/jawami.py); a suggestion",
             "missed": "a language model saw him in the text, no list of ours had him; who he is, by the same written name beside the same men (icm/build/missed.py); a suggestion, or an open name",
             "glued_father": "the end of the hadith before is glued to the son («… الحديث علي بن إبراهيم عن أبيه»): his father, or he himself, by the sure places of the same son before the same next man (icm/build/glued.py)",
             "glued": "the end of the written name, after a word that parts two hadiths («الأصل», «يب», «الحديث»), is a name the sure places know before the same next man (icm/build/glued.py); a suggestion",
             "lead": "the end of the written name is a man the sure places know beside the same neighbour; other words, or another man, stand before him in the place (icm/build/lead.py); a suggestion",
             "lead_added": "the first of two men who stood in one place («مسدد عبد الوارث بن سعيد»; icm/build/lead.py); a suggestion",
             "rezwan": "in a hadith Rezwan links with this one as alike or as a part of it, the name stands beside the same man, and there we are sure who he is (icm/build/rezwan.py); a suggestion",
             "rijal": "Namazi's «مستدركات علم رجال الحديث» has one man who fits: two of his student, his teacher and his page of Bihar agree, or one and his whole name (icm/build/rijal.py); a suggestion",
             "ifta_added": "a man our reading left out: the Ifta's «جامع السنة» has him in the path of this hadith, and his name stands in our text there (icm/build/ifta.py); a suggestion",
             "derived": "a relative («أبيه», «جده») counted from the narrator before, by the Imams' table or the databases' pairs"}


def _rule_table(c: sqlite3.Connection) -> None:
    """``chain_narrator_rule``: every rule and reason the table uses, with how many rows, the tier and what it does."""
    texts = rule_texts()
    c.execute("drop table if exists main.chain_narrator_rule")
    c.execute("create table main.chain_narrator_rule(rule text, tier text, rows integer, precision real, process text, measured text, "
              "primary key (rule, tier)) without rowid")
    rows = []
    for rule, tier, n, prec in c.execute("select coalesce(rule, ''), tier, count(*), max(score) from main.chain_narrator group by 1, 2"):
        if tier == "exact":
            txt = ("the source's own link: " + "; ".join(_EXACT_BY.values()) + "; a book's author by the catalogue; a name the narrator wiki approved", "")
        elif rule.startswith("open:"):
            txt = (OPEN_TEXT.get(rule, ""), "")
        else:
            txt = texts.get(rule) or texts.get(rule.split(":")[0]) or (RULE_TEXT.get(rule, ""), "")
        rows.append((rule, tier, n, prec if tier in ("auto", "suggested") else None, txt[0], txt[1]))
    c.executemany("insert into main.chain_narrator_rule values (?,?,?,?,?,?)", rows)


def _added_table(c: sqlite3.Connection) -> None:
    """``chain_narrator_added``: the items added by hand or made by a rule, each with the process that added it and its places now."""
    from .. import identity
    data = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    load = lambda f: json.load(open(os.path.join(data, f), encoding="utf-8"))
    c.execute("drop table if exists main.chain_narrator_added")
    c.execute("create table main.chain_narrator_added(kind text, k text, id text, name text, process text, detail text, file text, places integer)")
    used = dict(c.execute("select pid, count(*) from main.chain_narrator where pid like 'wiki:%' group by 1"))
    by_k = dict(c.execute("select k, count(*) from main.chain_narrator where rule in ('manual','manual_unsure','manual_place','author_hand','author_group') "
                          "group by 1"))
    rows = []
    j = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":")) if d else None
    for p in load("wiki_narrators_auto.json")["persons"]:
        rows.append(("person_made_by_rule", names_key(p["name"]), p["id"], p["name"],
                     "a full name no database person is like, in v02's undecided places: a narrator wiki person made for it (rule new_person); "
                     "conf high / medium / low says how sure it is that the databases lack him",
                     j({x: p[x] for x in ("conf", "why", "n", "book", "alias") if p.get(x)}), "wiki_narrators_auto.json", used.get(p["id"], 0)))
    for p in load("wiki_narrators.json")["persons"]:
        pid = p.get("id") or "wiki:" + hashlib.md5(("narrator:" + p["key"]).encode("utf-8")).hexdigest()[:12]   # (narwiki.authors.narrator_token)
        rows.append(("person_added_by_hand", names_key(p["name"]), pid, p["name"], "a person added to the narrator wiki by hand (a reader found no "
                     "database person)", j({x: p[x] for x in ("note", "alias", "key") if p.get(x)}), "wiki_narrators.json", used.get(pid, 0) if pid else None))
    m = load("manual_names.json")
    notes = m.get("notes") or {}
    for k, v in m["names"].items():
        pid = v if isinstance(v, str) else v.get("id")
        d = dict({"note": notes[k]} if k in notes else {}, **({} if isinstance(v, str) else {x: y for x, y in v.items() if x != "id"}))
        rows.append(("name_read_by_hand", k, pid, None, "a written name the databases left open, read by hand with its places, books and "
                     "neighbours and put on a person (rule manual)", j(d), "manual_names.json", by_k.get(k, 0)))
    for k, v in m.get("wording", {}).items():
        d = dict({"note": notes[k]} if k in notes else {}, **({} if v is True else {"books": v.get("books")}))
        rows.append(("wording_read_by_hand", k, None, None, "read by hand: no narrator (a sentence, a citation, a section label)", j(d),
                     "manual_names.json", None))
    for r in m.get("places") or []:
        rows.append(("place_read_by_hand", names_key(r["name"]), r["id"], None, "a name that means this person at one place of a book's chains, "
                     "read by hand (rule manual_place)", j({x: r[x] for x in ("books", "first", "prev", "next", "why") if r.get(x)}), "manual_names.json", None))
    for k, v in identity.AUTHOR_HAND.items():
        kind = "author_read_by_hand" if v.get("id") else "author_group_by_hand" if v.get("group") else "author_wording_by_hand"
        rows.append((kind, k, v.get("id"), None, "an author the catalogue check left open, read by hand (rule author_hand; a group is nobody)",
                     j({"note": v["why"]} if v.get("why") else None), "author_hand.json", by_k.get(k, 0)))
    c.executemany("insert into main.chain_narrator_added values (?,?,?,?,?,?,?,?)", rows)


def names_key(s: str) -> str:
    from .. import names
    return names.written_key(s or "")


def merge_part(out: str, dst: Optional[str] = None, log=print, second: bool = False, fresh: Optional[int] = None, correct: bool = False,
               drop=()) -> dict:
    """The rows of a run over a few hadiths (``--only``) into the table: new places are added, open places get what was found; a place that had
    an answer keeps it (the slices of a part are not the slices of the whole, so its rules may lean on other neighbours). ``second``: the run knows more than the
    one before (new copies, a larger corpus_ctx): a suggestion becomes sure when it is the same person (``raised``); in the hadiths from row ``fresh`` on, which no
    earlier work depends on, also when it is another one (``changed``), and elsewhere when the rule is one of ``FIRMER``. Else such places are only counted (``other``). ``correct``: the
    rules that find a wrong person may take the old answer away (``corrects``; also a suggestion at one of the places ``drop`` = (hrow, aid, i) that the run left
    open); every such place goes into ``corrected.tsv`` beside the part, to be read. A chain whose places are
    numbered otherwise in the run (the table holds places that were put in later: ``moved``) is left as it is: a number would meet another name, or a man come twice."""
    from .. import STAGE_VERSIONS
    c = sqlite3.connect(dst or config.V02_DB, timeout=600, isolation_level=None)
    c.execute("begin")
    from . import steps
    were = steps.out(c)                                                      # (what the later steps put in: open places for every rule; they come back at the end where still open)
    n = dict(added=0, filled=0, kept=0, bare=0, raised=0, changed=0, other=0)
    drop, wrong = set(drop), []
    if correct:
        from .. import identity
        n["corrected"] = 0
        said = {(h, k): p for part in ("other", "over") for h, d in (identity.SISTERS.get(part) or {}).items() for k, p in d.items()}      # whom the copies name
        his = {r: str(h) for r, h in c.execute("select rowid, id from hadith")} if said else {}
    asked = {int(x) for x in open(os.path.join(out, "rows.txt")).read().split()} if os.path.exists(os.path.join(out, "rows.txt")) else None
    for f in sorted(x for x in os.listdir(out) if x.startswith("shard") and x.endswith(".sqlite")):
        rows = sqlite3.connect(os.path.join(out, f)).execute("select * from chain_narrator").fetchall()
        empty = bare(rows)
        moved = _moved(c, rows)
        for r in rows:
            if asked is not None and r[0] not in asked:
                raise ValueError(f"{f} holds hadith {r[0]}, which rows.txt does not: a directory of an older run")
            if r[:2] in moved:
                n["moved"] = n.get("moved", 0) + 1
                continue
            old = c.execute("select tier, pid, rule, k from chain_narrator where hrow=? and aid=? and i=?", r[:3]).fetchone()
            if correct and old and old[1] and (old[1] != r[11] or old[0] != r[12]) and (corrects(old, r, bool(said) and said.get((his.get(r[0]), r[9]), "") == r[11]) or old[0] == "suggested" and r[12] == "none" and r[:3] in drop):
                wrong.append(r[:3] + (r[9],) + old[:3] + (r[12], r[11], r[13]))
                c.execute("delete from chain_narrator where hrow=? and aid=? and i=?", r[:3])
                c.execute("insert into chain_narrator values (" + ",".join("?" * 19) + ")", r)
                n["corrected"] += 1
                continue
            up = second and old and old[0] == "suggested" and r[12] in ("auto", "exact")
            how = None if not up else "raised" if old[1] == r[11] else "changed" if fresh is not None and r[0] >= fresh or r[13] in FIRMER and old[2] not in BY_HAND and "unsure" not in (old[2] or "") else "other"
            if how in ("raised", "changed"):
                c.execute("delete from chain_narrator where hrow=? and aid=? and i=?", r[:3])
                c.execute("insert into chain_narrator values (" + ",".join("?" * 19) + ")", r)
                n[how] += 1
                continue
            n["other"] += how == "other"
            told = r[13] == "stated" and old and old[0] in ("suggested", "none", "auto")     # (the source itself says who he is)
            if old and not told and (old[0] != "none" or r[12] == "none") or not old and r[1] in empty:
                n["kept" if old else "bare"] += 1
                continue
            if old:
                c.execute("delete from chain_narrator where hrow=? and aid=? and i=?", r[:3])
            c.execute("insert into chain_narrator values (" + ",".join("?" * 19) + ")", r)
            n["filled" if old else "added"] += 1
    steps.back(c, were)
    _rule_table(c)
    tiers = dict(c.execute("select tier, count(*) from chain_narrator group by 1").fetchall())
    c.executemany("insert or replace into chain_narrator_meta values (?,?)", [(k, json.dumps(v)) for k, v in dict(
        part=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), identify=STAGE_VERSIONS["identify"], tiers=tiers, rows=sum(tiers.values())).items()])
    c.execute("commit")
    if correct:
        with open(os.path.join(out, "corrected.tsv"), "w", encoding="utf-8") as fh:
            fh.write("hrow\taid\ti\tname\told_tier\told_person\told_rule\ttier\tperson\trule\n")
            fh.writelines("\t".join("" if x is None else str(x) for x in w) + "\n" for w in wrong)
    log(n)
    return dict(n, tiers=tiers)


def _moved(c: sqlite3.Connection, rows: list) -> set:
    """The chains (hrow, aid) the table has with other names at the numbers of ``rows``, or with one of the new places already under another number."""
    new: Dict[tuple, dict] = {}
    for r in rows:
        new.setdefault(r[:2], {})[r[2]] = (r[9], r[11])
    out = set()
    hs = sorted({h for h, _ in new})
    for b in range(0, len(hs), 500):
        have: Dict[tuple, dict] = {}
        for h, a, i, k, pid in c.execute(f"select hrow, aid, i, k, pid from chain_narrator where hrow in ({','.join(map(str, hs[b:b + 500]))})"):
            if (h, a) in new:
                have.setdefault((h, a), {})[i] = (k, pid)
        for key, old in have.items():
            now = new[key]
            if any(i in now and (now[i][0] or "") != (k or "") for i, (k, _) in old.items()):
                out.add(key)
                continue
            names_, men = {k for k, _ in old.values() if k}, {p for _, p in old.values() if p}
            if any(i not in old and (k in names_ or p in men) for i, (k, p) in now.items()):
                out.add(key)
    return out


# the rules whose sure answer is better than an earlier suggestion of another man (24 read; ``twin_fuzzy`` is not: «ابن وهب» became أبو وهب)
FIRMER = {"twin", "clear_lead", "alike_both", "wide_lead", "wide_like", "new_person"}


def corrects(old: tuple, new: tuple, copies: bool = False) -> bool:
    """May the new answer take the place of ``old`` = (tier, person, rule, key)? Never of a source's own link or a reader's word. Yes for a hand entry; for the
    man of the copies the sources linked (rule ``sister_other``, or any rule when it is he: ``copies``); for a person the written name does not name (``identity.REFUSED``), whatever is said now; and for the father the
    sources' links or the son's line give."""
    from .. import identity
    tier, pid, rule, k = old
    if tier == "exact" or rule in BY_HAND or rule in SAID:
        return False
    if copies or new[13] in ("sister_other", "manual", "manual_place") or pid in (identity.REFUSED.get(k) or {}):
        return True
    return rule in identity._FATHER_COUNTED and bool(new[11]) and new[11] != pid and new[13] in ("father_known", "father_of_prev", "father_by_line")


def order_stated(c: sqlite3.Connection, log=print) -> dict:
    """``seq`` of the narrators a source states beside a hadith whose text names others: before the man he tells it to, behind the man he has it from. By the
    isnads of the whole table (who stands right before whom), else by how often each is an isnad's last man; else last."""
    hs = [r[0] for r in c.execute("select distinct hrow from chain_narrator where i >= 400 and i < 490 and flag like '%stated%'")]
    c.execute("create temp table if not exists ost(p text primary key)")
    c.execute("delete from ost")
    ch: Dict[tuple, list] = {}
    for b in range(0, len(hs), 500):
        for r in c.execute(f"select hrow, aid, i, seq, pid, flag, tier from chain_narrator where hrow in ({','.join(map(str, hs[b:b + 500]))}) order by hrow, aid, seq"):
            ch.setdefault(r[:2], []).append(r[2:])
    ps = {r[2] for v in ch.values() for r in v if r[2] and r[0]}
    c.executemany("insert or ignore into ost values (?)", [(p,) for p in ps])
    pair: Dict[tuple, int] = {}
    last: Dict[str, List[int]] = {p: [0, 0] for p in ps}
    prev = None
    for r in c.execute("select hrow, aid, seq, pid from chain_narrator where i > 0 and i < 300 and tier in ('exact', 'auto') order by hrow, aid, seq"):
        if prev is not None:
            if prev[3] in ps:
                last[prev[3]][1] += 1
                if prev[:2] != r[:2]:
                    last[prev[3]][0] += 1
                elif r[3] in ps and r[2] == prev[2] + 1:
                    pair[prev[3], r[3]] = pair.get((prev[3], r[3]), 0) + 1
        prev = r
    n = dict(before=0, behind=0)
    end = lambda p: last[p][0] / last[p][1] if last.get(p, (0, 0))[1] >= 5 else 0.5
    for (h, a), v in ch.items():
        mine = [r for r in v if r[0] >= 400 and r[0] < 490 and "stated" in (r[3] or "")]
        rest = [r for r in v if r not in mine]
        for s in mine:
            at = len(rest)
            for k, r in enumerate(rest):
                if r[0] == 0 or r[4] == "frag" or not r[2]:
                    continue
                f, g = pair.get((s[2], r[2]), 0), pair.get((r[2], s[2]), 0)
                if f > 2 * g and f > 1 or f == g and end(s[2]) + 0.2 < end(r[2]):
                    at = k
                    break
            rest.insert(at, s)
            n["before" if at < len(rest) - 1 else "behind"] += 1
        c.executemany("update chain_narrator set seq=? where hrow=? and aid=? and i=?", [(q, h, a, r[0]) for q, r in enumerate(rest) if q != r[1]])
    log(n)
    return n


NEXT_TO_NEW = {"ctx3", "family", "next", "prev", "imam_lineage", "imam_title", "father_of_prev"}      # rules that read a name by its neighbours
SAID = {"book_cited", "abbreviation", "the_sheikh", "relative_by_hand", "cited_book", "cited_collector", "the_sayyid", "own_father_book", "bare_hasan", "father_fits", "stated"}               # what the book itself or a reader says a word means: stronger than any neighbour
BY_HAND = {"gpt_research", "manual", "manual_place", "site_tag", "text_twin", "gpt_wording", "gpt_cited"}


from ..text import norm  # noqa: E402


def _misnamed(name: Optional[str], pid: str) -> bool:
    """«X بن Y» on a person whose name begins otherwise and has no Y: surely somebody else."""
    from .. import identity, names
    w = [t for t in names.written_key(name or "").split()]
    if len(w) < 3 or w[1] != names.written_key("بن") or pid in identity._INFALLIBLE_PIDS:
        return False
    bare = lambda t: t[2:] if t.startswith("ال") and len(t) > 4 else t
    has = [bare(t) for t in names.written_key(norm(identity._label(pid) or "")).split()]
    return bool(has) and bare(w[0]) not in has and bare(w[2]) not in has


def better(old: tuple, new: tuple, before: Optional[tuple], after: Optional[tuple], rebuilt: Optional[str] = None) -> bool:
    """Whether the answer ``new`` = (name, kind, pid, tier, rule) of a place takes the place of ``old`` in ``merge_skipped``. ``before`` / ``after``: the rebuilt
    places beside it as (i, kind, pid, tier). Only what the restored neighbour itself explains: an Imam's father and grandfather (the table of Imams), a relative counted
    from the wrong man until now, a name read by the neighbour it did not have. Whatever else a rebuild of a part changes is chance (it sees other neighbours)."""
    from .. import identity
    sure = ("exact", "auto")
    fresh = lambda x: x is not None and identity.SKIP_BASE <= x[0] < identity.PAR_BASE       # (a name the tags skipped, a pair's second man, the author of the book cited)
    if old[3] == "exact":
        return False
    if before is not None and new[2] and new[2] == before[2] and new[1] != "relative" and old[2] != new[2]:
        return False                                                   # (the man beside it once more: «في المحاسن» after al-Barqi)
    if new[4] in SAID and old[4] != new[4]:
        return True
    if before is not None and before[4:5] == ("book_cited",) and new[3] == "auto" and new[2] and old[4] not in BY_HAND:
        return True                                                    # (the first man after the author of the book cited: read by him; «أبي» after كامل الزيارات is his father)
    if new[3] == "auto" and new[2] and old[2] and new[2] != old[2] and old[4] not in BY_HAND and _misnamed(new[0], old[2]) and not _misnamed(new[0], new[2]):
        return True                                                    # («المفضل بن عمر» on عبد الله بن شريك: a copy laid one place off)
    if new[4] == "manual" and (old[4] or "").startswith("wide_"):
        return True                                                    # (a reader's word against a likeness of names)
    if new[4] == "imam_of_student" and old[4] != new[4] and old[2] and (new[3] == "auto" or old[4] == "imam_kunya_end"):
        return True
    if old[3] == "frag" and new[3] != "frag" and new[0] != old[0]:
        return True                                                    # (identity._name_in_wording: «أبيه» out of «أبيه أن رسول الله»; open is better than unread)
    if new[0] and old[0] and new[0] != old[0] and new[2] and new[1] != "relative" and old[4] not in BY_HAND and old[3] != "auto" and (new[3] == "auto" or old[4] != "gpt_research_unsure") and f" {norm(new[0])} " in f" {norm(old[0])} ":
        return True                                                    # (fill.two_men, fill.trimmed: «سفيان وحدثنا أبو بكر بن إسحاق» was one man; «حديث عمران بن حصين»)
    if new[1] == "relative":
        key = {v: k for k, v in identity._NOOR_OF_KEY.items()}
        k = key.get(before[2]) if before and (before[3] in sure or old[3] != "auto") else None      # (an Imam who is only likely: his father is, too, and likelier than the last man's)
        rel = identity.RELATION.get(new[0])
        if k and rel in ("father", "grandfather"):
            f = identity.FATHER.get(k)
            f = identity.FATHER.get(f) if rel == "grandfather" and before[1] != "relative" else f
            return bool(f) and new[2] == identity._NOOR_OF_KEY.get(f)
        if rebuilt is not None and (before is None or before[2] != rebuilt):
            return False                                               # read by a man who does not stay there
        return fresh(before) and old[4] == "father_of_prev" and new[2] != old[2] and (new[3] == "auto" or old[3] != "auto")
    if old[3] == "none":
        return bool(new[2]) and new[4] != "alike_one_side"             # (one side alike is half right when read)
    if old[3] == "frag":
        return old[4] == "work" and (new[3] == "auto" or bool(new[2]) and " بن " in norm(new[0] or "").replace(" ابن ", " بن "))      # («زيد بن علي» is a book's title, too)
    if old[4] not in BY_HAND and (new[4] == "imam_kunya_father" or new[4] == "imam_lineage" and old[2] in identity._INFALLIBLE_PIDS):
        return True
    if new[2] == identity._NOOR_OF_KEY["ali"] and after and after[1] == "relative":
        return False                                                   # («علي عن أبيه عن السراد»: علي بن إبراهيم)
    if new[3] != "auto" or new[4] not in NEXT_TO_NEW or old[4] in BY_HAND:
        return False
    imams = identity._INFALLIBLE_PIDS
    if new[2] in imams and old[2] in imams and not fresh(before) and (fresh(after) or new[4] != "ctx3"):
        return False                                                   # (one Imam for another, only for the name after him: a guess)
    if fresh(before) or fresh(after):
        return True
    # an Imam for a man of the same name in another text: only in a line of Imams («سعد عن إبراهيم بن مهزيار عن أخيه علي» stays علي بن مهزيار)
    return new[2] in imams and old[4] == "twin_fuzzy" and (new[4] == "ctx3" or before is not None and (before[2] in imams or before[2] == "noor:1651"))


def merge_skipped(out: str, dst: Optional[str] = None, log=print) -> dict:
    """``merge_part`` for the names hadith.ai skipped (``identity._with_skipped``): the new places go in, every place of these hadiths gets its new order and words, and an
    answer changes only where ``better`` says so. The changed answers are kept in the table ``chain_narrator_before57``."""
    from .. import STAGE_VERSIONS, identity
    c = sqlite3.connect(dst or config.V02_DB, timeout=600, isolation_level=None)
    c.execute("begin")
    from . import steps
    were = steps.out(c)                                                      # (what the later steps put in: open places for every rule; they come back at the end where still open)
    c.execute("create table if not exists chain_narrator_before57 as select * from chain_narrator where 0")
    n: Dict[str, int] = {}
    count = lambda k: n.__setitem__(k, n.get(k, 0) + 1)
    for f in sorted(x for x in os.listdir(out) if x.startswith("shard") and x.endswith(".sqlite")):
        by: Dict[tuple, list] = {}
        for r in sqlite3.connect(os.path.join(out, f)).execute("select * from chain_narrator order by hrow, aid, seq"):
            by.setdefault(r[:2], []).append(r)
        for (hrow, aid), rows in by.items():
            old = {r[2]: r for r in c.execute("select * from chain_narrator where hrow=? and aid=?", (hrow, aid))}
            if old and any("reread" in (r[17] or "") for r in rows):       # (identity._reread: the source's list was cut short or another hadith's; ours is the chain now)
                count("read anew")
                n["places read anew"] = n.get("places read anew", 0) + len(rows) - len(old)
                c.executemany("insert into chain_narrator_before57 values (" + ",".join("?" * 19) + ")", list(old.values()))
                c.execute("delete from chain_narrator where hrow=? and aid=?", (hrow, aid))
                c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", rows)
                continue
            cited = next((r[2] for r in rows if r[13] == "book_cited"), None)
            for i in [i for i in old if cited is not None and i not in {r[2] for r in rows}]:
                o = old[i]                                                 # («في إرشاد المفيد», «الشيخ الطوسي»: a piece of the title, read as a man until now)
                if o[3] <= 2 and any(o[7] and (norm(o[7]) in norm(r[7]) or norm(r[7]) in norm(o[7])) for r in rows if r[13] == "book_cited"):
                    count("a piece of the title taken out")
                    c.execute("insert into chain_narrator_before57 values (" + ",".join("?" * 19) + ")", old.pop(i))
            moved = {}
            if set(old) - {r[2] for r in rows}:                            # the same men under other numbers (our own reading, a man added at the end): each keeps his answer
                free = {}
                for r in rows:
                    if r[2] not in old:
                        free.setdefault(norm(r[7] or ""), []).append(r[2])
                for i in sorted(set(old) - {r[2] for r in rows}, key=lambda i: old[i][3]):
                    f = free.get(norm(old[i][7] or ""))
                    if f:
                        moved[i] = f.pop(0)
                if set(old) - {r[2] for r in rows} == set(moved):
                    count("chains with new numbers")
                    for i, k in moved.items():
                        c.execute("insert into chain_narrator_before57 values (" + ",".join("?" * 19) + ")", old[i])
                        old[k] = old[i][:2] + (k,) + old.pop(i)[3:]
            if set(old) - {r[2] for r in rows}:
                for r in rows:                                             # («أخرج أبو داود والترمذي»: only the author who stood in the dropped words)
                    o = old.get(r[2])
                    if o and o[12] == "frag" and r[13] == "cited_collector":
                        count("author put in a chain left as it was")
                        c.execute("insert into chain_narrator_before57 values (" + ",".join("?" * 19) + ")", o)
                        c.execute("delete from chain_narrator where hrow=? and aid=? and i=?", o[:3])
                        old[r[2]] = r[:3] + (o[3],) + r[4:]
                        c.execute("insert into chain_narrator values (" + ",".join("?" * 19) + ")", old[r[2]])
                more = [(j, r) for j, r in enumerate(rows) if r[2] not in old and r[2] >= identity.SKIP_BASE and r[12] in ("exact", "auto", "suggested", "none") and r[6] != "relative"
                        and (r[13] == "book_cited" or r[10] == "و") and not (r[11] and any(r[11] == o[11] for o in old.values()))]
                if more:                                                   # (the chain keeps all it has; the cited author and the second man of a pair go beside the man they follow)
                    line = sorted(old.values(), key=lambda o: o[3])
                    for j, r in more:
                        x = next((x for x, o in enumerate(line) if j and o[2] == rows[j - 1][2]), None)
                        if x is not None:
                            line.insert(x + 1, r)
                            count("put in a chain that keeps its places")
                    c.execute("delete from chain_narrator where hrow=? and aid=?", (hrow, aid))
                    c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", [o[:3] + (n_,) + o[4:] for n_, o in enumerate(line)])
                count("chains left as they were")
                continue
            side = lambda x: (x[2], x[6], x[11], x[12], x[13])
            put = []

            def stays(j):
                """The place before, as it will stand in the table; a relative is read by it. None when it does not take the man the new reading had there."""
                b = side(put[-1]) if put else None
                return b if b and rows[j][6] == "relative" or j and b and b[2] == rows[j - 1][11] else None
            for j, r in enumerate(rows):
                o = old.get(r[2])
                if o is None:
                    beside = [x for x in rows[max(0, j - 1):j + 2] if x is not r]
                    if r[12] == "frag" or r[6] != "relative" and norm(r[7] or "") in identity._NOBODY or r[11] and any(x[11] == r[11] and not (identity.SKIP_BASE <= x[2] < r[2]) for x in beside):
                        count("not put in: wording, or the man beside it once more")
                        continue
                    if identity.SKIP_BASE <= r[2] < identity.SKIP_BASE + 100 and "skipped" not in (r[17] or ""):
                        r = r[:17] + (",".join(x for x in (r[17], "skipped") if x),) + r[18:]
                    count("added")
                    put.append(r)
                    continue
                pick = lambda x: (x[7], x[6], x[11], x[12], x[13])
                if (o[11], o[12]) != (r[11], r[12]) and better(pick(o), pick(r), stays(j), side(rows[j + 1]) if j + 1 < len(rows) else None, rows[j - 1][11] if j else None):
                    count("open answered" if o[12] == "none" else "surer" if o[11] == r[11] else "corrected")
                    c.execute("insert into chain_narrator_before57 values (" + ",".join("?" * 19) + ")", o)
                    if r[6] == "relative" and r[12] == "suggested" and rows[j - 1][12] in ("exact", "auto") and rows[j - 1][11] in identity._INFALLIBLE_PIDS:
                        r = r[:12] + ("auto", "father_of_prev") + r[14:]
                else:
                    cut = r[7] != o[7] and (o[7] or "").startswith((r[7] or "") + " ") and any(x[2] == identity.REPORT_BASE + 8 * r[2] for x in rows)     # («… رفعه إلى X»: X has a place now)
                    r = o[:3] + (r[3],) + (o[4:7] + r[7:10] if cut else o[4:10]) + (r[10],) + o[11:17] + (",".join(dict.fromkeys(x for x in ((o[17] or "").split(",") + (["par"] if "par" in (r[17] or "").split(",") else [])) if x)) or None,) + o[18:]         # its own answer, in its new order and with its own words
                put.append(r)
            c.execute("delete from chain_narrator where hrow=? and aid=?", (hrow, aid))
            c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", put)
    steps.back(c, were)
    _rule_table(c)
    tiers = dict(c.execute("select tier, count(*) from chain_narrator group by 1").fetchall())
    c.executemany("insert or replace into chain_narrator_meta values (?,?)", [(k, json.dumps(v)) for k, v in dict(
        part=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), identify=STAGE_VERSIONS["identify"], tiers=tiers, rows=sum(tiers.values())).items()])
    c.execute("commit")
    log(n)
    return dict(n, tiers=tiers)


def run(shards: int = 8, dst: Optional[str] = None, log=print) -> dict:
    out = work_dir()
    os.makedirs(out, exist_ok=True)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = dict(os.environ, PYTHONPATH=root + os.pathsep + os.environ.get("PYTHONPATH", ""))
    procs = [subprocess.Popen([sys.executable, "-m", "icm.build.chain_narrators", "--shard", str(k), "--of", str(shards), "--out", out],
                              cwd=root, env=env, stdout=open(os.path.join(out, f"log{k}.txt"), "a"), stderr=subprocess.STDOUT)
             for k in range(shards)]
    log(f"{shards} shards running, logs in {out}")
    for p in procs:
        p.wait()
    bad = [k for k, p in enumerate(procs) if p.returncode]
    if bad:
        raise SystemExit(f"shards {bad} failed; run again to resume")
    return merge(out, dst, log)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, required=True)
    ap.add_argument("--of", type=int, default=8)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", help="a file of hadith rowids, one a line: these hadiths alone (then merge_part)")
    a = ap.parse_args()
    run_shard(a.shard, a.of, a.out, only=a.only, log=lambda s: print(s, flush=True))
