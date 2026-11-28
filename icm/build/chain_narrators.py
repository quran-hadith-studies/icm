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
"""
from __future__ import annotations

import copy
import functools
import json
import os
import sqlite3
import subprocess
import sys
import time
from typing import List, Optional

from .. import config

TABLE = """
create table chain_narrator(
  hrow integer, aid text, i integer, seq integer, src text, role text, kind text,
  name text, clean text, k text, term text,
  pid text, tier text, rule text, score real, cand text, cand_tier text, flag text);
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
            score = None
            if e.get("exact"):
                tier, pid = "exact", e["exact"]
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
                    c0 = next((c for c in top if c["id"] == cd["default"]), top[0])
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
            flag = ",".join(k for k in ("rep", "par", "hidden", "imam_hint") if e.get(k)) or None
            out.append((hrow, ch["aid"], e["i"], seq, ch.get("source"), role, e["kind"], e["name"], clean, names.written_key(clean or ""),
                        e.get("term"), pid, tier, rule, score, cand, cand_tier, flag))
    return out


def run_shard(shard: int, nshard: int, out: str, log=print) -> None:
    from .. import corpus, identity
    memoise()
    os.makedirs(out, exist_ok=True)
    db = sqlite3.connect(os.path.join(out, f"shard{shard}.sqlite"))
    db.executescript(TABLE.replace("create table", "create table if not exists", 1)
                     + "create table if not exists done(lo integer primary key, n_hadith integer, n_rows integer, secs real);")
    c = corpus.conn("v02")
    rows = [r[0] for r in c.execute("select rowid from hadith where length(sanad) > 20 order by rowid")]
    per = (len(rows) + nshard - 1) // nshard
    rows = rows[shard * per:(shard + 1) * per]
    have = {r[0] for r in db.execute("select lo from done")}
    for b in range(0, len(rows), BATCH):
        lo = rows[b]
        if lo in have:
            continue
        t = time.time()
        pairs = c.execute(f"select id, rowid from hadith where rowid in ({','.join(map(str, rows[b:b + BATCH]))})").fetchall()
        got = {"v02:" + str(i): corpus.get("v02:" + str(i)) for i, _ in pairs}
        recs = [r for r in got.values() if r]
        hrow_of = {"v02:" + str(i): rid for i, rid in pairs}
        book_of = {w: r.get("book") for w, r in got.items() if r}
        try:
            res = identity.build(recs)
        except Exception as x:                                   # a slice that fails is left for the next run
            log(f"shard {shard} slice {lo} failed {x!r}")
            continue
        ins = rows_of(res, hrow_of, book_of)
        db.executemany("insert into chain_narrator values (" + ",".join("?" * 18) + ")", ins)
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
    c.execute(TABLE.replace("create table chain_narrator", "create table main.chain_narrator"))
    n = 0
    for k, f in enumerate(shards):
        n += c.execute(f"insert into main.chain_narrator select * from s{k}.chain_narrator").rowcount
        log(f"  {f}: {n} rows so far")
    c.execute("create index main.chain_narrator_hrow on chain_narrator(hrow, aid, i)")
    c.execute("create index main.chain_narrator_pid on chain_narrator(pid)")
    c.execute("create index main.chain_narrator_k on chain_narrator(k)")
    c.execute("create table if not exists chain_narrator_meta(k text primary key, v text)")
    tiers = dict(c.execute("select tier, count(*) from main.chain_narrator group by 1").fetchall())
    meta = dict(built=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), identify=STAGE_VERSIONS["identify"], rows=n, tiers=tiers)
    c.executemany("insert or replace into chain_narrator_meta values (?,?)", [(k, json.dumps(v)) for k, v in meta.items()])
    c.execute("commit")
    c.close()
    return meta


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
    a = ap.parse_args()
    run_shard(a.shard, a.of, a.out, log=lambda s: print(s, flush=True))
