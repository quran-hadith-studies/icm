"""What was done for each hadith, and what comes next: ``python -m icm build process`` (some minutes the first time, then one; ``--show ID`` prints one hadith).

``v02/hadith_process.sqlite`` (beside the hadiths; its history is only added to, never thrown away):

    hadith   one line a hadith: the key of its text, where its chain comes from, its names (all, sure, «احتمالی», open), the version of the rules, and ``next``: what it needs now
    done     one line a step: (id, step, by, at, result). A step is written once for each reader, and again only when he reads anew.
             research  the one-by-one research of its open names            open     an open name put to the chooser and a model: [[place, written name, person | "none", how sure], ...]
             names     a model listed the names of the isnad by itself       missing  a model was asked who is missing from our list: the names it gave that stand in the text ([] = nobody)
             gold      read strictly by two readers, every name             copies   it names nobody: the narrator came from its copies or surroundings
             changed   the rules of a version changed its list
    same     a hadith with the very same text and the very same names as one that was read: the reading counts for both

``next``, the first that is true:
    add      a missing man was found and is not on the list yet             open     an open name no model has been asked about, though men of this name are known
    web      the first readers did not settle an open name: ask the web    read     nobody has looked whether a narrator is missing (``why`` = suspicious | no narrator | open name | not yet)
    fill     an open name has an answer that is not put in yet (external/icm/pick/decide.py --write, build picked)
    hand     every reader left a name open, or no database man has it       ready    nothing is known to be left"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import pickle
import re
import sqlite3
import time
from multiprocessing import Pool
from typing import Dict, Optional

from .. import config, sanad_parse
from ..text import _HARAKAT, norm

HERE = os.path.dirname(config.NAMES_DB)
OUT = os.path.join(os.path.dirname(config.V02_DB), "hadith_process.sqlite")
SCHEMA = """
create table if not exists hadith(id integer primary key, key text, book text, src text, names integer, sure integer, maybe integer, open integer, list text, rules integer, next text, why text);
create table if not exists done(id integer, step text, by text, at text, result text, primary key (id, step, by)) without rowid;
create table if not exists same(id integer primary key, as_ integer);
create table if not exists meta(k text primary key, v text);
"""
PLAIN = {c: None for c in _HARAKAT}


def text_key(row) -> tuple:
    """(id, the key of its text): two hadiths with one key say the same words, isnad and beginning (as scripts/llm_finder/reader.py)."""
    i, s, m = row
    clean = lambda x: sanad_parse._OPEN_TAGS.sub(" ", x or "").translate(PLAIN)
    t = re.sub(r"\s+", " ", clean(s) + " | " + clean((m or "")[:1500])[:420]).strip()
    return int(i), hashlib.md5(norm(t).encode()).hexdigest()[:16]


def list_key(names: Optional[str]) -> str:
    return hashlib.md5("|".join(sorted(set((names or "").split("\x1f")))).encode()).hexdigest()[:12]


def next_step(h: dict) -> tuple:
    """(next, why) of one hadith: ``h`` = names, open, todo (open names with candidates nobody was asked about), unsettled (asked first, not the web), found (missing men not on the list), asked, suspicious."""
    if h["found"]:
        return "add", None
    if h["todo"]:
        return "open", None
    if h["unsettled"]:
        return "web", None
    if not h["asked"]:
        return "read", "suspicious" if h["suspicious"] else "no narrator" if not h["names"] else "open name" if h["open"] else "not yet"
    if h.get("fill"):
        return "fill", None
    return ("hand", None) if h["open"] else ("ready", None)


def _ro(p: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=120)


def _steps(c: sqlite3.Connection, src: sqlite3.Connection, hid: dict, log) -> dict:
    """The records of every reader into ``done``. Gives what ``next_step`` needs of the open names: {hrow: {place: state}}."""
    put = lambda rows, new=False: c.executemany(f"insert or {'replace' if new else 'ignore'} into done values (?,?,?,?,?)", rows)
    num = lambda aid: int(aid.split(":", 1)[1].split("#")[0])
    res = collections.defaultdict(lambda: [0, 0, ""])
    for aid, pid, date in src.execute("select aid, pid, date from chain_narrator_research"):
        r = res[num(aid)]
        r[0] += 1
        r[1] += bool(pid)
        r[2] = max(r[2], date or "")
    put((i, "research", "chatgpt, claude, perplexity", r[2], json.dumps(dict(places=r[0], persons=r[1]))) for i, r in res.items())
    for v in ("57", "64"):
        if src.execute("select 1 from sqlite_master where name=?", (f"chain_narrator_before{v}",)).fetchone():
            put((hid[r], "changed", f"identify {v}", None, None) for r, in src.execute(f"select distinct hrow from chain_narrator_before{v}") if r in hid)
    put((hid[r], "copies", "rules", None, rule) for r, rule in src.execute("select hrow, rule from chain_narrator where rule in ('copies','unnamed_imam')") if r in hid)
    from .. import story
    put((hid[r], "changed", "identify 65", "2026-12-30", "the last link, from the text's first words") for r, t in src.execute("select hrow, term from chain_narrator where rule='opening' and flag='opening'") if r in hid and t in story.VERBS)
    said = os.path.join(os.path.dirname(__file__), "..", "..", "external/icm/reader/part66/b/added.tsv")
    if os.path.exists(said):
        put((hid[r], "changed", "identify 66", "2026-12-30", "the last link, whose words the text is") for r in {int(l.split("\t", 1)[0]) for l in open(said, encoding="utf-8") if l.strip()} if r in hid)
    gold = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tests", "gold_narrators.json")
    if os.path.exists(gold):
        put((int(g["id"]), "gold", "two readers", "2026-12-29", None) for g in json.load(open(gold, encoding="utf-8"))["hadiths"])
    p = os.path.join(HERE, "reader", "reader.sqlite")
    if os.path.exists(p):
        rd = _ro(p)
        put((i, "names", m.split("/")[-1], None, str(n)) for i, m, n in rd.execute("select map.hid, model, json_array_length(names) from read join map using(key)"))
    state: Dict[int, dict] = collections.defaultdict(dict)
    d = os.path.join(HERE, "pick")
    if os.path.exists(os.path.join(d, "run.sqlite")):
        import numpy as np
        z, kn = np.load(os.path.join(d, "arrays.npz")), pickle.load(open(os.path.join(d, "words.pkl"), "rb"))["k"]
        h, i_, k = z["h"], z["i"], z["k"]
        r = _ro(os.path.join(d, "run.sqlite"))
        first, web = collections.defaultdict(dict), {q: (p_, s, at, by) for q, p_, s, at, by in r.execute("select q, pick, sure, at, by from web")}
        for q, m, p_, s in r.execute("select q, model, pick, sureness from ans"):
            first[q][m.split("/")[-1]] = (p_, s)
        ours = {q: json.loads(ids)[o] for q, ids, o in r.execute("select id, ids, ours from q")}
        file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "picked_names.json")
        settled = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(file))) if os.path.exists(file) else ""      # (what was answered before the picks were written has had its chance)
        settled = "99" if settled and not any(w[2] > settled for w in web.values()) else settled
        out = collections.defaultdict(list)
        for j, q in r.execute("select j, q from place"):
            hr, name = int(h[j]), kn[k[j]]
            if hr not in hid:
                continue
            for m, (p_, s) in first[q].items():
                out[hid[hr], m, None].append([int(i_[j]), name, p_, s])
            if q in web:
                out[hid[hr], web[q][3], web[q][2]].append([int(i_[j]), name, web[q][0], web[q][1]])
            agree = any(p_ == ours[q] for p_, _ in first[q].values())
            named = web[q][0] != "none" and web[q][1] != "low" if q in web else agree
            state[hr][int(i_[j]), name] = "fill" if named and (web[q][2] if q in web else "9") > settled else "asked" if q in web or agree else "web" if first[q] else "todo"
        when = {(x, by): at for x, by, at in c.execute("select id, by, at from done where step='open'")}
        today = time.strftime("%Y-%m-%d")
        put(((x, "open", by, at or when.get((x, by)) or today, json.dumps(v, ensure_ascii=False, separators=(",", ":"))) for (x, by, at), v in out.items()), True)
        if r.execute("select 1 from sqlite_master where name='missing'").fetchone():
            got = collections.defaultdict(list)
            for hr, name, by, at in r.execute("select hrow, name, by, at from missing where kept"):
                got[hr, by.split(",")[0]].append(name)
            put(((hid[hr], "missing", by, at, json.dumps(got.get((hr, by), []), ensure_ascii=False)) for hr, by, at in r.execute("select hrow, by, at from chain_read") if hr in hid), True)
            read = {(hr, by) for hr, by in r.execute("select hrow, by from chain_read")}
            asked = dict(r.execute("select q, max(at) from web where at >= '2026-12-30 00:33' group by q"))
            mine = {hr for hr, in r.execute("select hrow from asked")}
            by_q = {int(h[j]): q for q, j in r.execute("select id, j from q")}
            for hr in mine:
                by = "perplexity" if by_q.get(hr) in asked else "chatgpt instant"
                if hr in hid and (hr, by) not in read:
                    put([(hid[hr], "missing", by, asked.get(by_q.get(hr)), json.dumps(got.get((hr, by), []), ensure_ascii=False))])
    log("steps written")
    return state


def run(out: Optional[str] = None, texts: bool = False, log=print) -> dict:
    t0 = time.time()
    say = lambda *a: log(f"[{time.time() - t0:4.0f}s]", *a)
    c, src = sqlite3.connect(out or OUT, timeout=120), _ro(config.V02_DB)
    c.executescript(SCHEMA)
    rows = [(r, int(i), b) for r, i, b in src.execute("select rowid, id, book from hadith") if str(i).isdigit()]
    hid = {r: i for r, i, _ in rows}
    key = {} if texts else dict(c.execute("select id, key from hadith where key is not null"))
    todo = sum(i not in key for _, i, _ in rows)
    if todo:
        cur = src.execute("select id, sanad, substr(matn, 1, 1500) from hadith")
        with Pool(3) as pool:
            while (part := cur.fetchmany(60000)):                                # (a piece at a time: the texts together are some gigabytes)
                key.update(pool.map(text_key, [x for x in part if str(x[0]).isdigit() and int(x[0]) not in key], 2000))
        say(todo, "texts read,", len(set(key.values())), "different")
    names, version = {}, json.loads(src.execute("select v from chain_narrator_meta where k='identify'").fetchone()[0])
    for r, n, sure, may, op, ls, s in src.execute("select hrow, sum(role='narrator' and tier<>'frag'), sum(role='narrator' and tier in ('exact','auto')), sum(role='narrator' and tier='suggested'), "
                                                  "sum(role='narrator' and tier='none'), group_concat(case when tier<>'frag' then name end, char(31)), max(src) from chain_narrator group by hrow"):
        names[r] = (n, sure, may, op, list_key(ls), s)
    say(len(names), "lists read")
    state = _steps(c, src, hid, say)
    keyed = lambda s: norm(re.sub("[\u064b-\u0652\u0670\u200c]", "", s or "")).replace("ابی ", "ابو ").replace("ابا ", "ابو ")
    asked, found = {}, collections.defaultdict(list)
    for i, res in c.execute("select id, result from done where step='missing'"):
        asked[i] = i
        found[i] += json.loads(res or "[]")
    twin = {}                                                                    # (text, list) -> a hadith that was read
    for r, i, _ in rows:
        if i in asked:
            twin.setdefault((key[i], names.get(r, (0, 0, 0, 0, ""))[4]), i)
    suspect = set()
    p = os.path.join(HERE, "reader", "suspects.txt")
    if os.path.exists(p):
        suspect = {int(x) for x in open(p).read().split()}
    same, count = [], collections.Counter()

    def line(r, i, b):
        n, sure, may, op, lk, s = names.get(r, (0, 0, 0, 0, "", None))
        t = i if i in asked else twin.get((key[i], lk))
        if t and t != i:
            same.append((i, t))
        new = []
        if found.get(t):
            mine = {keyed(x) for x, in src.execute("select name from chain_narrator where hrow=? and tier<>'frag'", (r,))}
            new = [m for m in found[t] if keyed(m) not in mine]
        st = collections.Counter(state[r].values()) if r in state else {}
        nx, why = next_step(dict(names=n, open=op, todo=op and st.get("todo", 0), unsettled=op and st.get("web", 0), fill=op and st.get("fill", 0), found=new, asked=bool(t), suspicious=i in suspect))
        count[nx, why] += 1
        return i, key[i], b, s, n, sure, may, op, lk, version, nx, why

    c.execute("delete from hadith")
    c.executemany("insert into hadith values (?,?,?,?,?,?,?,?,?,?,?,?)", (line(*x) for x in rows))
    c.execute("delete from same")
    c.executemany("insert into same values (?,?)", same)
    c.execute("create index if not exists hadith_next on hadith(next, why)")
    c.execute("create index if not exists hadith_key on hadith(key)")
    c.execute("insert or replace into meta values ('made', ?)", (time.strftime("%Y-%m-%d %H:%M"),))
    c.commit()
    for (nx, why), n in count.most_common():
        say(f"{nx:6} {why or '':12} {n:9,}")
    return dict(count)


def show(i: int, out: Optional[str] = None) -> str:
    c = _ro(out or OUT)
    h = c.execute("select book, src, names, sure, maybe, open, rules, next, why from hadith where id=?", (i,)).fetchone()
    if not h:
        return f"{i}: not in the register"
    t = c.execute("select as_ from same where id=?", (i,)).fetchone()
    s = [f"{i} ({h[0]}, chain from {h[1] or '-'}): {h[2]} names, {h[3]} sure, {h[4]} probable, {h[5]} open; rules {h[6]}", f"next: {h[7]}" + (f" ({h[8]})" if h[8] else "")] + ([f"same text and names as {t[0]}"] if t else [])
    return "\n".join(s + [f"  {at or '':16} {st:9} {by}: {r or ''}" for st, by, at, r in c.execute("select step, by, at, result from done where id in (?, ?) order by at", (i, t[0] if t else i))])
