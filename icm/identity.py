"""Step 4: who are the narrators? Candidates for every name in every chain.

For each selected witness the chains are assembled (collector first, as recorded):

  noor_slots  Noor's own parsed isnad (``narrators.sqlite`` slot rows), with the words
              between slots re-parsed so that narrators Noor folded into a connective
              («عن أبيه ع عن علي بن الحسين ع») reappear as elements
  kg          the Hadith Knowledge Graph's chains (narrator ids)
  hadithai    hadith.ai v2's narrator tags of the isnad (``icm.hadithai``; Noor books without parsed
              slots, sunnah.com), each name classified by the isnad grammar; the author as collector.
              A name whose neighbours always go with one Noor narrator in Noor's linked isnads gets him
              as a candidate (``hai``, ``hadithai.sqlite`` mention suggestions; a suggestion, never exact)
  text        everything else: ``sanad_parse.parse`` of the recorded isnad text; the work's
              author is added as the collector

Every element gets candidate persons (``noor:<RaviId>`` or ``kg:<rawi id>``) with a score
from name agreement, chain context and popularity. Elements whose id is given by the
source are *exact*. The others are grouped into **name cards** (one per distinct name) for
the user to decide; nothing is guessed silently.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import sqlite3
from functools import lru_cache
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from narrators.common import STOP, bare, name_tokens
from . import authors, bare as in_words, config, corpus, fill, hadithai, names, narrator_versions, neighbours, rawi, sanad_parse, story, widefit
from .build import corpus_ctx
from .text import norm, strip_tags, token_offsets, tokens

_IMAMS = json.load(open(config.HERE + "/narrators/data/imam_reigns.json", encoding="utf-8"))["imams"]
INFALLIBLE_IDS = {v["ravi_id"] for k, v in _IMAMS.items() if v.get("ravi_id") and k not in ("unspecified", "lam_yarwi")}
PROPHET_ID = _IMAMS["prophet"]["ravi_id"]
_INFALLIBLE_PIDS = {f"noor:{i}" for i in INFALLIBLE_IDS}
# father of each Imam (for «عن أبيه»)
FATHER = {"hasan": "ali", "husayn": "ali", "sajjad": "husayn", "baqir": "sajjad", "sadiq": "baqir", "kazim": "sadiq",
          "rida": "kazim", "jawad": "rida", "hadi": "jawad", "askari": "hadi", "mahdi": "askari", "fatima": "prophet"}
_ID2KEY = {v["ravi_id"]: k for k, v in _IMAMS.items() if v.get("ravi_id")}

_noor = None
_kg_tok = None


def _nconn() -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{config.NARRATORS_DB}?mode=ro&immutable=1", uri=True, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def noor_index() -> dict:
    global _noor
    if _noor is None:
        c = _nconn()
        ravis, post, titles = {}, defaultdict(list), defaultdict(dict)
        for r in c.execute("select ravi_id, name, kunya, laqab_json, mazhab, grade, n_slots from ravi"):
            names = [r["name"]]
            if r["laqab_json"]:
                try:
                    names += list(json.loads(r["laqab_json"]))
                except Exception:
                    pass
            toks = name_tokens(r["name"])
            alt = [name_tokens(x) for x in names[1:] if isinstance(x, str)]
            ravis[r["ravi_id"]] = dict(id=r["ravi_id"], name=r["name"], toks=toks, set=set(toks), alts=alt,
                                       n=r["n_slots"] or 0, mazhab=r["mazhab"], grade=r["grade"])
            for t in set(toks):
                post[t].append(r["ravi_id"])
        # a title under which a narrator's slot often appeared is another form of his name; rare titles are
        # mostly Noor's own linking slips (one «علي بن إبراهيم» slot on Muhammad b. Yahya), and relative or
        # anonymous titles («أبيه», «عدة من أصحابنا») are not names
        for rid, title, n in c.execute("select ravi_id, title, count(*) from slot where ravi_id is not null and title is not null "
                                       "group by ravi_id, title"):
            r = ravis.get(rid)
            if r is None or n < 2 or relative_word(title) or sanad_parse.is_anon(title):
                continue
            titles[title_key(title)][rid] = titles[title_key(title)].get(rid, 0) + n
            if n < 0.01 * r["n"]:
                continue
            toks = name_tokens(title)
            if toks and toks != r["toks"] and len(r["alts"]) < 30:
                r["alts"].append(toks)
                for t in set(toks):
                    if rid not in post[t]:
                        post[t].append(rid)
        _noor = dict(ravis=ravis, post=post, titles=dict(titles))
        c.close()
    return _noor


def title_key(name: str) -> str:
    """A name exactly as written, without honorifics: the key of Noor's title index («ابن عباس» keeps «ابن»)."""
    return names.modern(" ".join(sanad_parse._strip_honorific(norm(name or "").split())[0]))


def noor_title_hits(name: str) -> List[Tuple[int, int, float]]:
    """[(ravi_id, n, share)] of the narrators Noor's linked isnads write exactly this name for, most often first."""
    got = noor_index().get("titles", {}).get(title_key(name), {})
    tot = sum(got.values())
    return [(rid, n, n / tot) for rid, n in sorted(got.items(), key=lambda x: -x[1])]


# ---------------------------------------------------------------------------
# relatives: «عن أبيه», «حدثني أبي», «عن جده» ... name a different person in every chain
# ---------------------------------------------------------------------------
RELATION = {}
for _r, _ws in dict(father=("ابیه", "ابیها", "ابیهما", "ابی"), grandfather=("جده", "جدها", "جدی"), brother=("اخیه", "اخیها", "اخی"),
                    uncle=("عمه", "عمی"), maternal_uncle=("خاله", "خالی"), mother=("امه", "امی"), son=("ابنه", "ابنها")).items():
    RELATION.update({w: _r for w in _ws})


NOMINATIVE = {"ابوه": "ابیه", "ابوها": "ابیها", "ابوهما": "ابیهما", "اباه": "ابیه", "اخوه": "اخیه", "اخوها": "اخیها", "جدك": "جده"}


def relative_word(name: str) -> Optional[str]:
    """The relative word a name consists of («أبيه عليه السلام» -> «ابیه», «أبوه» -> «ابیه»), else None."""
    toks, _ = sanad_parse._strip_honorific(norm(name or "").split())
    s = " ".join(toks)
    if s in NOMINATIVE:
        return NOMINATIVE[s]
    return s if s in sanad_parse.RELATIVES and s != "عنه" else None


_noor_rel = None


def noor_relatives() -> Dict[Tuple[int, str], Dict[int, int]]:
    """(narrator, relation) -> {person: n}: whom Noor's linked chains resolve «his father» etc. of a narrator to.

    Learned from slots whose title starts with a relative word and whose student slot is linked; a
    grandfather right after «عن أبيه» is counted as the father of that father."""
    global _noor_rel
    if _noor_rel is None:
        c = _nconn()
        out: Dict[Tuple[int, str], Dict[int, int]] = defaultdict(lambda: defaultdict(int))
        q = ("select s2.title, s2.ravi_id, s1.ravi_id, s1.title from slot s2 "
             "join slot s1 on s1.hadith_id=s2.hadith_id and s1.sanad_idx=s2.sanad_idx and s1.pos=s2.pos-1 "
             "where s2.ravi_id is not null and (s2.title like 'أب%' or s2.title like 'جد%' or s2.title like 'أخ%' "
             "or s2.title like 'عم%' or s2.title like 'خال%' or s2.title like 'أم%' or s2.title like 'ابن%')")
        for title, r, p, ptitle in c.execute(q):
            toks, _ = sanad_parse._strip_honorific(norm(title).split())
            # «أبيه محمد بن يحيى» names the father; «أبي عبد الله» is a kunya, so «أبي» counts only alone
            rel = RELATION.get(toks[0]) if toks and (len(toks) == 1 or toks[0] != "ابی") else None
            if not rel or not p:
                continue
            if rel == "grandfather" and RELATION.get(relative_word(ptitle) or "") == "father":
                rel = "father"                         # «عن أبيه عن جده»: the father of the father
            out[(p, rel)][r] += 1
        c.close()
        _noor_rel = {k: dict(v) for k, v in out.items()}
    return _noor_rel


def _cov(q: List[str], c: List[str], patro: bool = False) -> float:
    """Share of the query's name tokens found in the candidate, with the father/son guard. ``patro``: the query is written
    «ابن X» (son of X): X is the candidate's father, so a candidate named X himself is the wrong generation."""
    if not q or not c:
        return 0.0
    cs = set(c)
    inter = [t for t in q if t in cs]
    cov = len(inter) / len(q)
    if q[0] not in cs:
        return 0.0
    if (c[0] == q[0]) if patro else (c[0] != q[0]):
        cov *= 0.4                                  # the query's first name is only the candidate's father etc.
    cov -= 0.01 * len(cs - set(q))
    return max(cov, 0.0)


def _patronymic(name: str) -> bool:
    toks, _ = sanad_parse._strip_honorific(norm(name or "").split())
    return len(toks) > 1 and toks[0] in ("ابن", "بن")


def noor_candidates(name: str, imam_hint: bool = False, k: int = 10) -> List[dict]:
    q = name_tokens(name)
    if not q:
        return []
    patro = _patronymic(name)
    idx = noor_index()
    rare = sorted(set(q), key=lambda t: len(idx["post"].get(t, ())))[:2]
    ids = set()
    for t in rare:
        ids.update(idx["post"].get(t, ()))
    out = []
    for rid in ids:
        r = idx["ravis"][rid]
        cov = max([_cov(q, r["toks"], patro)] + [_cov(q, a) for a in r["alts"]])      # (a title the narrator is often written under is his, not his father's)
        if cov < 0.5:
            continue
        inf = rid in INFALLIBLE_IDS
        score = cov + 0.03 * math.log10(1 + r["n"]) + (0.4 if (imam_hint and inf) else 0.0)
        out.append(dict(id=f"noor:{rid}", label=r["name"], cov=round(cov, 3), score=round(score, 3), n=r["n"],
                        mazhab=r["mazhab"], grade=r["grade"]))
    out.sort(key=lambda d: -d["score"])
    return out[:k]


_STOP_N = {norm(x) for x in STOP}


def _ntoks(s: str) -> List[str]:
    return [bare("ابو" if t in ("ابی", "ابا") else t) for t in norm(s).split() if t not in _STOP_N and len(t) > 1]


def kg_candidates(name: str, death: Optional[int] = None, k: int = 10) -> List[dict]:
    q = _ntoks(name)
    if not q:
        return []
    patro = _patronymic(name)
    c = corpus.conn("kg")
    cnt = {}
    for t in set(q):
        vs = {t, "ال" + t}
        n = sum(r[0] for r in c.execute("select count(*) from kg_name_token where token in (?,?)", tuple(vs)))
        cnt[t] = n
    rare = sorted((t for t in cnt if cnt[t] > 0), key=lambda t: cnt[t])[:2]
    if not rare:
        return []
    ids = set()
    for t in rare:
        ids.update(r[0] for r in c.execute("select rawi_id from kg_name_token where token in (?,?)", (t, "ال" + t)))
    out = []
    for chunk in _chunks(sorted(ids), 800):
        q_ = "select id,name,nickname,death_year,riwaya_qty,tabaka,rank from rawis where id in (%s)" % ",".join("?" * len(chunk))
        for r in c.execute(q_, chunk):
            toks = _ntoks(r["name"] or "")
            cov = _cov(q, toks, patro)
            if r["nickname"]:
                cov = max(cov, _cov(q, _ntoks(r["nickname"])))
            if cov < 0.5:
                continue
            score = cov + 0.03 * math.log10(1 + (r["riwaya_qty"] or 0))
            dy = r["death_year"]
            if death and dy:
                d = abs(dy - death)
                score += 0.6 if d <= 3 else (-0.6 if d > 10 else 0.0)
            out.append(dict(id=f"kg:{r['id']}", label=r["name"], cov=round(cov, 3), score=round(score, 3),
                            n=r["riwaya_qty"] or 0, death=dy, rank=r["rank"], tabaka=r["tabaka"],
                            **({"known": r["nickname"]} if r["nickname"] and r["nickname"] != r["name"] else {})))
    out.sort(key=lambda d: -d["score"])
    return out[:k]


def _chunks(seq, n):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ---------------------------------------------------------------------------
# chain assembly
# ---------------------------------------------------------------------------
def _elem(i: int, name: str, term, kind="name", exact=None, imam_hint=False, raw=None, **kw) -> dict:
    return dict(i=i, name=name, raw=raw or name, term=term, kind=kind, exact=exact, imam_hint=imam_hint, cands=[], **kw)


def noor_chains(rec: dict) -> List[dict]:
    hid = rec["hid"] - config.NOOR_OFFSET
    c = _nconn()
    rows = c.execute("select sanad_idx,pos,title,term,ravi_id,cand_json from slot where hadith_id=? order by sanad_idx,pos", (hid,)).fetchall()
    c.close()
    by: Dict[int, list] = defaultdict(list)
    for r in rows:
        by[r["sanad_idx"]].append(r)
    chains = []
    for sidx, slots in sorted(by.items()):
        elems: List[dict] = []
        speaker = None
        for r in slots:
            if r["term"]:                              # words before this narrator: may hide narrators
                asked = False
                for e in sanad_parse.parse(r["term"])["elems"]:
                    if e["kind"] in ("gap", "prev"):
                        continue
                    if asked and e["kind"] == "name":
                        continue                               # «أنه سئل عن الخمر فقال قال رسول الله»: what was asked, not a narrator
                    asked = bool(ASK_WORDS & set(norm(e["name"]).split()))
                    elems.append(_elem(len(elems), e["name"], e["term"], e["kind"], imam_hint=e["honorific"], raw=e["raw"], hidden=True))
            cands = json.loads(r["cand_json"]) if r["cand_json"] else []
            if r["ravi_id"] == PROPHET_ID:
                speaker = dict(kind="prophet", id=f"noor:{PROPHET_ID}")
                continue
            kind = "anon" if (not r["ravi_id"] and sanad_parse.is_anon(r["title"] or "")) else "name"
            el = _elem(len(elems), r["title"], r["term"], kind, imam_hint=bool(re.search(r"علیه|عليه|\bع\b|صلوات", r["title"] or "")),
                       raw=r["title"])
            if r["ravi_id"]:
                el["exact"] = f"noor:{r['ravi_id']}"
            elif cands:
                el["amb"] = [f"noor:{x}" for x in cands]
            elems.append(el)
        for k, e in enumerate(elems):
            e["i"] = k
        if elems:
            elems[0]["role"] = "collector"
        chains.append(dict(aid=f"{rec['wid']}#{sidx}", wid=rec["wid"], source="noor_slots", elems=elems,
                           speaker=speaker, quoted_work=None, flags=[]))
    return chains


def _kg_gap(name: str) -> bool:
    return name.startswith("موضع ") or name.strip() == "اسم مبهم"


def kg_chains(rec: dict) -> List[dict]:
    c = corpus.conn("kg")
    sids = [r[0] for r in c.execute("select id from sanads where hadith_id=? order by id", (rec["hid"],))]
    chains = []
    for sid in sids:
        rows = c.execute("select sr.pos, sr.rawi_id, r.name from sanad_rawis sr join rawis r on r.id=sr.rawi_id "
                         "where sr.sanad_id=? order by sr.pos", (sid,)).fetchall()
        if not rows:
            continue
        # the KG's gap markers («موضع تعليق», «موضع إرسال», «اسم مبهم») are unnamed narrators of this chain, not one person
        elems = [_elem(k, r["name"], None, "anon") if _kg_gap(r["name"]) else _elem(k, r["name"], None, exact=f"kg:{r['rawi_id']}")
                 for k, r in enumerate(rows)]
        if elems[0]["kind"] == "anon" and rec.get("author"):         # «موضع تعليق» at the collector: the author dropped the start
            elems.insert(0, _elem(0, rec["author"], None, kind="collector", role="collector", death=rec.get("death")))
            for k, e in enumerate(elems):
                e["i"] = k
        elems[0]["role"] = "collector"
        chains.append(dict(aid=f"{rec['wid']}#{sid}", wid=rec["wid"], source="kg", elems=elems, speaker=None,
                           quoted_work=None, flags=[]))
    return chains


def text_chain(rec: dict) -> Optional[dict]:
    p = sanad_parse.parse(rec["sanad"])
    elems = []
    if rec.get("author"):
        a = rec["author"]
        if "،" in a:                                   # "family، given" -> "given family"
            parts = [x.strip() for x in a.split("،")]
            a = " ".join(reversed(parts))
        elems.append(_elem(0, a, None, kind="collector", raw=rec["author"], role="collector", death=rec.get("death")))
    flags = list(p["flags"])
    for e in p["elems"]:
        if e["kind"] in ("gap", "prev"):
            flags.append(f"gap:{e['raw']}")
            continue
        if e["kind"] == "anon":
            elems.append(_elem(len(elems), e["name"], e["term"], "anon", raw=e["raw"]))
        else:
            elems.append(_elem(len(elems), e["name"], e["term"], e["kind"], imam_hint=e["honorific"], raw=e["raw"],
                               alts=e.get("alts")))
    if len(elems) < 2 and not p["speaker"]:
        flags.append("no_sanad")
    return dict(aid=f"{rec['wid']}#t", wid=rec["wid"], source="text", elems=elems, speaker=p["speaker"],
                quoted_work=p["quoted_work"], flags=flags)


def hadithai_chain(rec: dict) -> Optional[dict]:
    """The isnad as hadith.ai v2 tagged it (``icm.hadithai``): its narrator names, classified by the isnad grammar."""
    got = hadithai.chain_elems(rec["hid"])
    if not got:
        return None
    tagged, speaker = got
    elems = []
    if rec.get("author"):
        a = rec["author"]
        if "،" in a:                                   # "family، given" -> "given family"
            a = " ".join(reversed([x.strip() for x in a.split("،")]))
        elems.append(_elem(0, a, None, kind="collector", raw=rec["author"], role="collector", death=rec.get("death")))
    for e in tagged:
        kw = dict(hai=e["hai"]) if e.get("hai") else {}
        elems.append(_elem(len(elems), e["name"], e["term"], e["kind"], imam_hint=e.get("honorific", False), raw=e["raw"],
                           alts=e.get("alts"), **kw))
    if speaker and speaker.get("elem") is not None:
        speaker = dict(speaker, elem=speaker["elem"] + (1 if rec.get("author") else 0))
    flags = [] if len(elems) >= 2 or speaker else ["no_sanad"]
    return dict(aid=f"{rec['wid']}#t", wid=rec["wid"], source="hadithai", elems=elems, speaker=speaker,
                quoted_work=None, flags=flags)


def _with_isnad_in_text(ch: dict, more: List[dict]) -> dict:
    """The chain with the narrators of the isnad that goes on in the text («… عن شعبة قال» | «حدثنا سفيان عن عمرو …»), after its last place."""
    own = [names.written_key(e["name"] or "") for e in ch["elems"] if e.get("role") != "collector"]
    ks = [names.written_key(m["name"]) for m in more]
    n = next((j for j in range(len(ks), 0, -1) if any(own[x:x + j] == ks[:j] for x in range(len(own)))), 0)   # the isnad column holds these already
    i = max((e["i"] for e in ch["elems"]), default=-1) + 1
    if n == len(ks) or i + len(ks) - n > PAR_BASE:
        return ch
    for m in more[n:]:
        ch["elems"].append(_elem(i, m["name"], m["term"], imam_hint=m["imam"], in_text=True))
        i += 1
    if more[-1]["imam"]:
        ch["speaker"] = dict(kind="imam", raw=more[-1]["name"], term=more[-1]["term"], elem=len(ch["elems"]) - 1)
    ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


def _with_head(ch: dict, rec: dict, known) -> dict:
    """The chain of a record without any narrator that names its source in its first words (``sanad_parse.head_source``). Two and more in a row are an
    isnad like others (flag ``in_text``); a man alone has no neighbour to tell who he is (flag ``opening``: a suggestion, unless an Imam)."""
    got = sanad_parse.head_source(rec.get("sanad"), rec.get("matn"), lambda n: names.is_usual(names.written_key(n)), known)
    i = max((e["i"] for e in ch["elems"]), default=-1) + 1
    alone = sum(not g["imam"] for g in got) < 2
    for g in got:
        kind = "relative" if g.get("rel") else "name"
        ch["elems"].append(_elem(i, g["name"], g["term"], kind, imam_hint=g["imam"], **({"opening": True} if alone else {"in_text": True})))
        i += 1
    if got and got[-1]["imam"]:
        ch["speaker"] = dict(kind="imam", raw=got[-1]["name"], term=got[-1]["term"], elem=len(ch["elems"]) - 1)
    if got:
        ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


def _with_led(ch: dict, rec: dict) -> dict:
    """The chain of a record nothing else read a narrator in, with the names that stand where one who reports stands (``sanad_parse.led_names``,
    ``found_chain``). Whoever our rules read them as is a suggestion (flag ``led``), an Imam too."""
    got = _led_chain(rec.get("sanad"), rec.get("matn"), rec.get("book"))
    i = max((e["i"] for e in ch["elems"]), default=-1) + 1
    for g in got:
        ch["elems"].append(_elem(i, g["name"], g["term"], g.get("kind", "name"), imam_hint=g["imam"], opening=True, led=True))
        i += 1
    if got:
        ch["flags"] = [x for x in ch["flags"] if x != "no_sanad"]
    return ch


def _bare(sanad, matn, book=None) -> Optional[dict]:
    return in_words.named(sanad, matn, book, lambda n: names.is_usual(names.written_key(n)))


def _worded(ch: dict, rec: dict) -> bool:
    """«وقال علي ( عليه السلام )»: the only place holds wording before the man ``bare.named`` finds; the place goes, he takes one of his own."""
    els = [e for e in ch["elems"] if e.get("role") != "collector"]
    if len(els) != 1 or els[0]["kind"] != "name" or els[0].get("exact") or els[0].get("hai"):
        return False
    got, w = _bare(rec.get("sanad"), rec.get("matn"), rec.get("book")), names.written_key(els[0]["name"] or "").split()
    g = names.written_key(got["name"]).split() if got else []
    if not g or w == g or w[-len(g):] != g or not all(in_words.lead(x) for x in w[:-len(g)]):
        return False
    ch["elems"].remove(els[0])
    return True


def _with_bare(ch: dict, rec: dict) -> dict:
    """The chain of a record nobody was read in, with the man its own words name (``bare.named``): behind the text, as the one asked, as the teller of the story.
    A suggestion like ``_with_led``'s (flag ``led``); ``bare`` says where he was found."""
    got = _bare(rec.get("sanad"), rec.get("matn"), rec.get("book"))
    if got:
        ch["elems"].append(_elem(max((e["i"] for e in ch["elems"]), default=-1) + 1, got["name"], "عن", imam_hint=got["imam"], opening=True, led=True, bare=got["how"]))
        ch["flags"] = [x for x in ch["flags"] if x != "no_sanad"]
    return ch


def _with_stated(ch: dict, rec: dict) -> dict:
    """The chain with the narrator its source states beside the hadith (``icm.rawi``: Dorar's «الراوي»): the source's word, not ours. A place of the text under the
    same name is his; else he gets a place of his own, the last (``_stated_once`` takes it back when another place turns out to be him;
    ``chain_narrators.order_stated`` puts him before or behind the others)."""
    if rec["corpus"] != "v02" or not str(rec.get("book") or "").startswith(("dorar-", "sunnah-")):
        return ch
    own = {names.written_key(e["name"] or ""): e for e in ch["elems"] if e.get("role") != "collector" and e["kind"] == "name"}
    taken = {e["i"] for e in ch["elems"]}
    some = any(_may_be_named(e) for e in ch["elems"])
    for g in rawi.men(hadithai.stated(rec["hid"])):
        e = own.get(names.written_key(g["name"]))
        if e is not None:
            e.update(stated=True, sid=g["id"])
        elif not (some and g["kind"] == "anon"):
            i = next(i for i in (range(CITED_BASE - 1, SKIP_BASE + 100, -1) if some else range(1, 100)) if i not in taken)
            taken.add(i)
            ch["elems"].append(_elem(i, g["name"], None, g["kind"], stated=True, sid=g["id"], beside=some))
            ch["flags"] = [x for x in ch["flags"] if x != "no_sanad"]
    return ch


COMPANION_BOOKS = set(sanad_parse._DATA.get("companion_books", []))


def _led_chain(sanad, matn, book=None) -> List[dict]:
    text = sanad_parse.plain_ala(sanad_parse._OPEN_TAGS.sub(" ", f"{sanad or ''} {(matn or '')[:700]}"))
    return sanad_parse.found_chain(text, sanad_parse.led_names(text, lambda n: names.is_usual(names.written_key(n))), index=book in COMPANION_BOOKS)


def _may_be_named(e: dict) -> bool:
    """Whether a place is, or may be, a narrator: not the book's author, and not wording an isnad column holds instead of one («في حديث علي»,
    «في مجمع البيان», «راوي الحديث»), which ``attach_candidates`` drops later."""
    if e.get("role") == "collector":
        return False
    if e.get("exact") or e.get("hai") or e["kind"] not in ("name", "anon"):
        return True
    core = _clean(dict(e))
    return bool(core) and not not_a_narrator(core) and not names.fragment(core) and not _sentence_like(core) if e["kind"] == "name" else False


SKIP_BASE = 300                      # a name hadith.ai's tags left out of an isnad is 300 + its position in our own reading of it: no other number moves
_SKIP_LEAD = {norm(x) for x in ("كان", "ان", "انه", "قد", "و", "ف", "سمعت", "سمع", "يعني", "مولانا", "سيدنا", "الامام", "الإمام", "لي")}
_MAN_TITLES = {norm(x) for x in ("الشيخ", "السيد", "الفقيه", "العالم", "القاضي", "الحافظ", "الإمام", "المفيد", "الشريف", "الأستاذ", "الجليل", "الثقة", "الزاهد", "والده", "شيخنا", "الأجل", "الرئيس")}
_COUNTED = {norm(x) for x in ("الحديث", "الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر", "الحادي", "عشر", "العشرون", "الثلاثون", "الأربعون",
                              "الخمسون", "الستون", "السبعون", "الثمانون", "التسعون", "المائة", "المئة", "بعد")}
_SKIP_STOP = {norm(x) for x in ("رواه", "ورواه", "روى", "وروى", "مثله", "نحوه", "قيل", "وقيل")}
_NOBODY = {norm(x) for x in ("سمعته", "أروي", "فقال", "وقال", "من", "ك", "ح", "هو", "فيه", "له", "الله", "ربه", "جبرئيل", "جبرئيل الروح الأمين", "جبريل", "جبرائيل", "ميكائيل", "اسرافيل", "النبي", "الرب", "القلم", "اللوح", "جميعا",
                             "قال", "حدثت", "أخبرت", "نبئت", "لامرأته", "لابنه", "لأصحابه", "حدثناه", "حدثاه", "اخبرناه", "المعنى", "رفعه", "مرفوعا", "بعضهم", "غيره", "ابو", "ابن", "ابي", "عبد")}


def _skipped_name(e: dict) -> Optional[Tuple[str, str, bool]]:
    """(name, kind, is an Imam) of one element of ``sanad_parse.parse`` that hadith.ai did not tag, or None when it is no narrator's name for sure."""
    if e["kind"] == "relative":
        return (e["name"], "relative", bool(e.get("honorific"))) if e["name"] in sanad_parse.RELATIVES else None
    if norm(e["name"]) == norm("أبي يحدث"):
        return norm("أبي"), "relative", bool(e.get("honorific"))
    if e["kind"] == "anon":
        return (e["name"], "anon", False) if len(e["name"].split()) <= 3 and sanad_parse.is_anon(e["name"]) else None
    if e["kind"] != "name":
        return None
    toks = norm(e["name"]).split()                                     # (of «A و B» the first; ``_with_partners`` puts B beside him)
    q = 0                                                              # («السادس و الستون: ابن أبي الحديد»)
    while q < len(toks) - 1 and (toks[q] in _COUNTED or toks[q] == "و" and q and toks[q + 1] in _COUNTED):
        q += 1
    toks = toks[q:]
    if "و" in toks[1:-1]:      # («ابن أبي عمير و حماد و صفوان بن يحيى»)
        toks = toks[:toks.index("و", 1)]
    while len(toks) > 1 and toks[0] in _SKIP_LEAD:
        toks = toks[1:]
    if not names.is_written(names.written_key(" ".join(toks))):        # «الشيخ المفيد أبي علي الحسن بن محمد»: his titles
        q = next((q for q in range(1, min(4, len(toks) - 1)) if all(t in _MAN_TITLES for t in toks[:q]) and names.is_written(names.written_key(" ".join(toks[q:])))), 0)
        toks = toks[q:]
    name = " ".join(toks)
    k = names.written_key(name)
    if toks and toks[0][0] == "ل" and len(toks[0]) > 3 and names.is_usual(names.written_key(" ".join([toks[0][1:]] + toks[1:]))) and not names.is_usual(k):
        return None                                                    # «يقول لشريح»: whom he spoke to
    if not toks or len(toks) > 9 or norm(name) in _NOBODY or k in _NOBODY or not_a_narrator(name) or ASK_WORDS & set(toks):
        return None
    return (name, "name", bool(e.get("honorific"))) if k in _WORDED_NAMES or names.is_written(k) else None


_LOOKS_LIKE_A_NAME = {norm(x) for x in ("بن", "ابن", "أبو", "أبي", "أبا")}


_GLUE = {norm(x) for x in ("و", "ح", "معا", "جميعا", "بإسناده", "بإسناد", "الكافي", "التهذيب", "الفقيه", "رقم")}
_TELLS = {norm(x) for x in ("حدثنا", "حدثني", "أخبرنا", "أخبرني", "أنبأنا", "سمعت", "ثنا", "عن", "قال")}


def _unread_name(e: dict) -> Optional[str]:
    """A name no database holds («أحمد بن محمد ابن موسى الهاشمي»), after a word of telling: an open place, when the isnad goes on with known men after it."""
    if e["kind"] != "name" or e.get("alts") or not e.get("term"):
        return None
    toks = norm(e["name"]).split()
    if any(t in _GLUE or t[:1] in "وف" and t[1:] in _TELLS for t in toks):
        return None                                                    # «سفيان وأخبرنا محمد بن المثنى»: two men in one
    return " ".join(toks) if 2 <= len(toks) <= 9 and _LOOKS_LIKE_A_NAME & set(toks) and not not_a_narrator(e["name"]) and not ASK_WORDS & set(toks) else None


_TOLD_BY = {norm(x) for x in ("عن", "حدثنا", "حدثني", "أخبرنا", "أخبرني", "أنبأنا", "أنبأني", "ثنا", "سمعت", "سمع")}
_AFTER_NAME = {norm(x) for x in ("يحدث", "يحدثنا", "يقول", "يذكر", "يخبر", "معنعنا", "أنه", "جميعا", "كلاهما", "إجازة", "المذكور", "أيضا", "مرفوعا", "يرفعه", "رفعه", "مسندا", "يروي", "يرويه", "إملاء", "يحكي", "قراءة")}
_NO_MAN = {norm(x) for x in ("حاضر", "الأربعين", "السلف", "الفطحية", "الشيوخ", "الخاصة", "العامة", "مشايخه", "رجاله", "غيره", "الثقة", "الثقات", "كتاب", "حديث", "خط", "تفسير", "مسند", "قول", "قوله", "ذلك", "هذا",
                             "النبي", "الرسول", "رسول", "آل", "الكشف", "الخصائص", "المحاسن", "مصباح", "باب", "صلاة", "الصلاة", "فتنة", "مثل", "بعض", "معنى", "الناس", "أهل", "القوم", "قوم", "بن", "ابن", "أبي", "أبو", "أبا", "أباه", "أو", "ذكر", "وذكر", "ما", "لك", "كل", "أحد", "أحدهما", "جليس", "فلان", "صاحب", "هو", "وهو", "يعني")}


def _told_between(p: List[dict], j: int) -> Optional[str]:
    """A name nobody knows that the isnad itself proves to be a man («عن ثابت بن أبي صخرة عن الرعلي عن علي بن أبي طالب»): he stands behind a word of telling and somebody tells it from him, and
    both neighbours are names. One word counts when it is a nisba («الرعلي») or a word the databases' names are made of («بزرج»); more words when each is one of these.
    Words that only follow a name («محمد معنعنا», «خلاسا يحدث») are taken off. He stays an open place."""
    e = p[j]
    told = lambda x: (norm(x.get("term") or "").split() or [""])[-1] in _TOLD_BY
    if e["kind"] != "name" or not 0 < j < len(p) - 1 or not told(e) or not told(p[j + 1]):
        return None
    if ASK_WORDS & set(norm(p[j - 1]["name"] or "").split()) or not (_skipped_name(p[j - 1]) or _unread_name(p[j - 1])) or not (_skipped_name(p[j + 1]) or _unread_name(p[j + 1])):
        return None
    w = norm(e["name"]).split()
    while len(w) > 1 and w[-1] in _AFTER_NAME:
        w = w[:-1]
    v = names.vocab()
    known = lambda t: v.get(names.written_key(t), 0) >= 10
    w = [t[:-1] if len(t) > 3 and t[-1] == "ا" and not known(t) and known(t[:-1]) else t for t in w]       # («سمعت خلاسا»)
    if not w or len(w) > 5 or w[0] == "و" or any(re.search(r"\d", t) or (t in _NO_MAN and not (t in _LOOKS_LIKE_A_NAME and len(w) > 2)) or t in _NOBODY or t in _THEN_TEXT or t in ASK_WORDS or t in _SKIP_STOP or t == "و" for t in w) or not_a_narrator(" ".join(w)):
        return None
    nisba = lambda t: len(t) >= 5 and t[:2] == "ال" and t[-1] == "ی"
    if w[0] in _RELATIVE_WORDS or any(t[0] == "و" and t[1:] in _TOLD_BY or t[0] == "و" and len(t) > 3 and known(t[1:]) and not known(t) or t[0] == "و" and names.is_usual(names.written_key(t[1:])) for t in w[1:]):      # («شعبة وحجاج»: two men)
        return None
    return " ".join(w) if all(nisba(t) or known(t) for t in w) else None


def _stands(toks: List[str], words: str, at: int) -> Optional[Tuple[int, int]]:
    """Where the words stand in the text, from word ``at`` on."""
    w = norm(words or "").split()
    return next(((x, x + len(w)) for x in range(at, len(toks) - len(w) + 1) if toks[x:x + len(w)] == w), None) if w else None


def _goes_on(rest: List[dict]) -> bool:
    """After words we do not know («قراءة عليه وأنا أسمع في شهور سنة ثلاث …») the isnad goes on when the next one is a name after a word of telling, and at least two of the next three are."""
    ok = [bool(e.get("term")) and _skipped_name(e) is not None and not (set(norm(f"{e.get('term') or ''} {e['raw']}").split()) & (_SKIP_STOP | ASK_WORDS)) for e in rest[:3]]
    return len(ok) >= 2 and ok[0] and sum(ok) >= 2


def _before_that(name: Optional[str]) -> List[str]:
    """The words before «أنه» / «أن»: «ابن عمر أنه» -> ابن عمر."""
    w = norm(name or "").split()
    q = next((q for q in range(1, len(w)) if w[q] in _THEN_TEXT), 0)
    return w[:q]


_IN_A_TELLING = {norm(x) for x in ("في رواية", "وفي رواية", "في حديث", "وفي حديث", "رواية", "وروي", "روي")}


def _with_skipped(ch: dict, rec: dict) -> dict:
    """hadith.ai's chain with the names its tags left out: it often tags no Imam, at the isnad's end («… عن معاوية بن عمار» | «عن أبي عبد الله عليه السلام
    قال كان علي بن الحسين») and inside it («السكوني عن [جعفر] عن أبيه»). Our own reading of the same isnad (``sanad_parse.parse``) is laid beside the chain; a name
    is put in only where both read the same names on its two sides (or on the last side), so a place hadith.ai wrote otherwise («أبيه» as the father's name) is never doubled.
    A name of the chain our reading does not have («بإسناده إلى جابر عن أبي جعفر عن أبيه») is found by where its words stand in the isnad. A man no database holds
    does not end the reading: he is an open place, as long as known men follow."""
    p = [e for e in sanad_parse.parse(rec.get("sanad") or "")["elems"]]
    own = [(x, names.written_key(e["name"] or "")) for x, e in enumerate(ch["elems"]) if e.get("role") != "collector" and not e.get("in_text") and not e.get("opening")]
    if not p or not own:
        return ch
    if len(own) <= 2 and ch.get("source") == "hadithai":               # («عن علي بن أبي طالب …» tagged محمد ابن الحنفية: his source, whom the book's print left out; the one written goes after him)
        toks = set(norm(rec.get("sanad") or "").split())
        plain = {norm(x) for x in ("بن", "ابن", "أبو", "أبي", "أبا", "عبد", "الله")}
        theirs = {t for x, _ in own for t in norm(ch["elems"][x]["name"] or "").split()} - plain
        z = next((z for z, e in enumerate(p) if norm(e["name"] or "") not in _IN_A_TELLING), 0)
        mine = [None] * z + [_skipped_name(dict(e, name=" ".join(w)) if (w := _before_that(e["name"])) else e) for e in p[z:]]
        if theirs and not any(t in toks or any(t in y or y in t for y in toks if len(y) > 2) for t in theirs) and all(m and m[1] == "name" for m in mine[z:]) and len(mine) - z <= 2 \
                and not any(ch["elems"][x]["kind"] != "name" or ch["elems"][x].get("imam_hint") or names.written_key(ch["elems"][x]["name"] or "") in _WORDED_NAMES for x, _ in own):
            for j, m in enumerate(mine):
                if m is None:
                    continue
                ch["elems"].insert(own[-1][0] + 1 + j - z, _elem(SKIP_BASE + j, m[0], p[j].get("term"), "name", imam_hint=m[2], raw=m[0], skipped=True))
            return ch
    ks = [names.written_key(" ".join(t for t in norm(e["name"]).split())) for e in p]
    same = lambda a, b: a and b and (a == b or (min(len(a), len(b)) > 3 and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")))
    at, hit = 0, {}                                                    # own place -> element of our reading, both in order
    for n, (_, k) in enumerate(own):
        j = next((j for j in range(at, len(ks)) if ks[j] == k), None)
        j = next((j for j in range(at, len(ks)) if same(ks[j], k)), None) if j is None else j
        if j is not None:
            hit[n], at = j, j + 1
    span = {n: (j, j + 1) for n, j in hit.items()}                     # own place -> (the first element of ours that is not before it, the first that is after it)
    if len(hit) < len(own):
        toks = norm(rec.get("sanad") or "").split()
        at, stands = 0, []
        for e in p:
            stands.append(_stands(toks, e["raw"], at))
            at = stands[-1][1] if stands[-1] else at
        at = 0
        for n, (x, _) in enumerate(own):
            here = _stands(toks, ch["elems"][x]["name"], at)
            if n in hit and stands[hit[n]] and not (here and stands[hit[n]][0] <= here[0] < stands[hit[n]][1]):
                here = stands[hit[n]]
            if here is None:
                continue
            at = here[1]
            if n not in hit and None not in stands:
                lo, hi = next((j for j, q in enumerate(stands) if q[1] > here[0]), len(p)), next((j for j, q in enumerate(stands) if q[0] >= here[1]), len(p))
                if all((hit[m] <= lo) if m < n else (hit[m] >= hi) for m in hit):
                    span[n] = (lo, hi)
    later = {names.written_key(e["name"] or "") for e in ch["elems"] if e.get("in_text") or e.get("opening")}
    put: List[Tuple[int, dict]] = []                                   # (stands after this element of the chain, the new place)
    for n in sorted(span):
        end = span[n + 1][0] if n + 1 in span else len(p) if n == len(own) - 1 else None
        if end is None:
            continue
        got_here, sure = [], 0
        for j in range(span[n][1], end):
            words = set(norm(f"{p[j].get('term') or ''} {p[j]['raw']}").split())
            got = _skipped_name(p[j]) if not words & _SKIP_STOP else None
            unread = (_unread_name(p[j]) or _told_between(p, j)) if got is None and not words & _SKIP_STOP else None
            if unread and j < 100:
                got_here.append((own[n][0], _elem(SKIP_BASE + j, unread, p[j].get("term"), "name", raw=unread, skipped=True)))
                continue
            if got is None:
                if end == len(p) and n == len(own) - 1 and p[j]["kind"] != "gap" and not _goes_on(p[j + 1:]):
                    break                                              # after a word we do not know, the end of the isnad is no isnad any more
                continue
            if names.written_key(got[0]) in later or j >= 100:                          # (400–499: the places the site takes from the hadith before)
                continue
            got_here.append((own[n][0], _elem(SKIP_BASE + j, got[0], p[j].get("term"), got[1], imam_hint=got[2], raw=got[0], skipped=True)))
            sure = len(got_here)
        last = got_here[-1][1] if len(got_here) == sure + 1 else None   # («عن جابر الجعفي قال: حدثني تميم بن جذيم قال: كنا مع علي»)
        if last and end == len(p) and n == len(own) - 1 and last["i"] == SKIP_BASE + len(p) - 1 and norm("بن") in norm(last["name"]).split() and len(norm(last["name"]).split()) <= 6 \
                and re.search(re.escape(norm(last["name"])) + r"\W+(?:\S+\W+){0,3}?" + norm("قال") + r"\W*$", norm(rec.get("sanad") or "")):
            sure += 1
        got_here = got_here[:sure]                                     # (men nobody knows at the end: we cannot say that they are men)
        if n not in hit or n + 1 < len(own) and n + 1 not in hit or any(not names.is_written(names.written_key(x["name"])) for _, x in got_here):
            again = next((q for q, (_, x) in enumerate(got_here) if x["kind"] == "name" and any(names.written_key(x["name"]) == k for _, k in own)), None)
            if again is not None:                                      # a man of the chain once more: another isnad begins, or the order is not the text's
                got_here = got_here[:again] if n == len(own) - 1 else []
                while got_here and not names.is_written(names.written_key(got_here[-1][1]["name"])) and got_here[-1][1]["kind"] == "name":
                    got_here.pop()
        put += got_here
        if hit.get(n + 1) is not None and any(x == own[n][0] for x, _ in put):
            ch["elems"][own[n + 1][0]]["term"] = p[hit[n + 1]].get("term")      # its words held the name that has its own place now
    if hit.get(0) and ch["elems"][own[0][0]]["kind"] != "relative" and ch.get("source") == "hadithai" and hit[0] < 5:      # («عن معمر عن قتادة»: only قتادة was tagged)
        z = next((z for z in range(hit[0]) if not re.fullmatch(r"[\d\s/.\-]+", p[z]["name"] or "")), hit[0])          # (the hadith's number)
        ahead = [_skipped_name(e) if e["kind"] == "name" else None for e in p[z:hit[0]]]
        held = {k for _, k in own} | {names.written_key(e["name"] or "") for e in ch["elems"]} | later
        if ahead and all(a and names.written_key(a[0]) not in held for a in ahead) and not cited_books(rec.get("sanad")):
            for j in range(hit[0] - 1, z - 1, -1):
                a = ahead[j - z]
                put.append((own[0][0] - 1, _elem(SKIP_BASE + j, a[0], p[j].get("term"), a[1], imam_hint=a[2], raw=a[0], skipped=True)))
            ch["elems"][own[0][0]]["term"] = p[hit[0]].get("term")
    if hit.get(0) and ch["elems"][own[0][0]]["kind"] == "relative":       # «بإسناده عن جعفر بن محمد عن أبيه»: the chain cannot begin with somebody's father
        j = hit[0] - 1
        got = _skipped_name(p[j]) if p[j]["kind"] == "name" and j < 100 else None
        if got and names.written_key(got[0]) not in later:
            put.append((own[0][0] - 1, _elem(SKIP_BASE + j, got[0], p[j].get("term"), got[1], imam_hint=got[2], raw=got[0], skipped=True)))
            ch["elems"][own[0][0]]["term"] = p[hit[0]].get("term")
    for x, e in sorted(put, key=lambda t: (-t[0], -t[1]["i"])):
        ch["elems"].insert(x + 1, e)
    if put and (ch.get("speaker") or {}).get("elem") is not None:
        ch["speaker"]["elem"] = None                                   # (its number in the list is stale now)
    return ch


_AT_A_PLACE = {norm(x) for x in ("بمشهد", "مشهد", "دار", "مسجد", "قبر", "مجلس", "مدرسة", "منزل", "خانقاه", "حضرة", "بحضرة", "بدار", "بمسجد")}

_RELATIVE_WORDS = {norm(x) for x in sanad_parse.RELATIVES}
_RELATIVE_THEN = {norm(x) for x in ("عليه", "عليهما", "عليهم", "رضي", "رحمه", "صلوات")}


def _reread(ch: dict, rec: dict, least: int = 2) -> dict:
    """A linked isnad that lacks a good part of the names the text has: hadith.ai stopped after two men, or took «بمشهد مولانا أمير المؤمنين» for the last one; Noor's
    list is of another hadith, or ends before «عن أبيه جعفر بن محمد عن أبيه …». Then our own reading of the text is the chain; a man both have keeps his place, his number
    and what the source says of him, a man only the source has stays when his words stand in the text. The new places take the numbers after the source's last one (a place
    past 61 has none left for the men of «القميان»; ``merge_skipped`` puts the whole chain in the place of the old one: flag ``reread``)."""
    t = text_chain(rec)
    if not t:
        return ch
    ours = [e for e in t["elems"] if e.get("role") != "collector"]
    own = [e for e in ch["elems"] if e.get("role") != "collector" and not e.get("in_text") and not e.get("opening")]
    tail = [e for e in ch["elems"] if e.get("in_text") or e.get("opening")]
    ab = ABBREV.get(rec.get("book")) or {}

    def short(e):
        """The book's own short name for several men, without the references before it («7 التهذيب 1/103/121/10 الثلاثة»)."""
        w = [x for x in norm(e["name"] or "").split() if not re.search(r"\d", x) and x not in BOOKISH] if ab else []
        return w[0] if w and names.written_key(w[0]) in ab and (len(w) == 1 or w[1] == "و") else None

    def key(e):
        w = norm(e["name"] or "").split()
        return short(e) or (w[0] if w and w[0] in _RELATIVE_WORDS and (len(w) == 1 or e["kind"] == "relative" or w[1] in _RELATIVE_THEN) else names.written_key(_clean(dict(e)) if e["kind"] == "name" else " ".join(w)))
    kt, ko = [key(e) for e in ours], [key(e) for e in own]
    same = lambda a, b: bool(a and b) and (a == b or min(len(a), len(b)) > 3 and (f" {a} " in f" {b} " or f" {b} " in f" {a} "))
    n, m = len(ko), len(kt)                                            # the longest line of men both have, in order
    L = [[0] * (m + 1) for _ in range(n + 1)]
    for a in range(n - 1, -1, -1):
        for b in range(m - 1, -1, -1):
            L[a][b] = max(L[a + 1][b], L[a][b + 1], (2 if ko[a] == kt[b] else 1) + L[a + 1][b + 1] if same(ko[a], kt[b]) else 0)
    hit, a, b = {}, 0, 0
    while a < n and b < m:
        if same(ko[a], kt[b]) and L[a][b] == (2 if ko[a] == kt[b] else 1) + L[a + 1][b + 1]:
            hit[b] = a; a += 1; b += 1
        elif L[a + 1][b] >= L[a][b + 1]:
            a += 1
        else:
            b += 1
    held = f" {' | '.join(ko + [key(e) for e in tail])} "
    real = [j for j, e in enumerate(ours) if j < 100 and (_skipped_name(e) or _unread_name(e) or e["kind"] == "name" and _may_be_named(e) and names.is_written(kt[j]))]
    miss = [j for j in real if j not in hit and not (kt[j] and f" {kt[j]} " in held)]
    miss += [j for j in real if j not in hit and j not in miss and ours[j]["kind"] == "relative" and len([x for x in real if kt[x] == kt[j]]) > ko.count(kt[j])]
    several = [j for j in range(min(m, 100)) if short(ours[j]) and j not in hit]
    real, miss = sorted(set(real) | set(several)), set(miss) | set(several)
    if len(miss) + len(several) < least or 2 * len(real) < m:                    # (half of our own reading must be men, else it is no isnad we can read)
        return ch
    if not hit and own and len(real) < 3:
        return ch
    toks = norm(rec.get("sanad") or "").split()
    left = [a for a in range(n) if a not in hit.values()]
    absent = [a for a in left if _stands(toks, norm(own[a]["name"] or ""), 0) is None]
    other = len(absent) >= 2 and len(miss) >= 3 and len(absent) >= len(hit) or absent and len(miss) >= 4 and len(hit) <= 1          # (another hadith's list, though the two end with the same Imam)
    keep = {}
    for a in left:                                                     # a man only the source has
        w = norm(own[a]["name"] or "").split()
        s = _stands(toks, " ".join(w), 0)
        if hit and s and not (_AT_A_PLACE & set(toks[max(0, s[0] - 4):s[0]])) and not any(f" {ko[a]} " in f" {k} " for b, k in enumerate(kt) if k and b not in hit and not short(ours[b])):
            after = next((b for b, e in enumerate(ours) if (b in hit or short(e)) and f" {norm(own[a]['name'])} " in f" {norm(e['raw'] or '')} "), max((b for b, x in hit.items() if x < a), default=-1))
            keep.setdefault(after, []).append(own[a])
        elif hit and s is None and not other:
            return ch                                                  # (the source reads him where the text does not write him so: we do not know better)
    out = [e for e in ch["elems"] if e.get("role") == "collector"] + keep.get(-1, [])
    taken = {e["i"] for e in own} | {e["i"] for e in tail}
    for j, e in enumerate(ours):
        if j in hit:
            out.append(dict(own[hit[j]], term=e.get("term")))
        elif j < 100 and (e["kind"] != "name" or j in real or e.get("term") and kt[j] and _LOOKS_LIKE_A_NAME & set(kt[j].split()) and not re.search(r"\d", e["name"]) and _may_be_named(e)):
            i = next((x for x in [*range(max((x for x in taken if x < SKIP_BASE), default=0) + 1, (ADDED_BASE - PAR_BASE - 7) // 8), SKIP_BASE + j, *range(SKIP_BASE + m, SKIP_BASE + 100)] if x not in taken), None)
            if i is None:
                continue
            taken.add(i)
            new = _elem(i, short(e) or e["name"], e.get("term"), "name" if short(e) else e["kind"], imam_hint=bool(e.get("imam_hint")), raw=e["raw"], skipped=True, reread=True)
            if e.get("alts"):
                new["alts"] = e["alts"]
            out.append(new)
        out += keep.get(j, [])
    ch = dict(ch, elems=out + tail, flags=list(ch["flags"]) + ["reread"])
    if (ch.get("speaker") or {}).get("elem") is not None:
        ch["speaker"] = dict(ch["speaker"], elem=None)
    return ch


def _with_head_imam(ch: dict, rec: dict) -> dict:
    """The chain of a Shia hadith that names no Imam anywhere, with the Imam its text begins with as the last place («كنت مع أبي عبد الله», «قال لي الرضا»:
    ``sanad_parse.head_imam``). Words before him that make him the last man in fewer than nine of ten of Noor's isnads give a suggestion (flag ``led``)."""
    if rec.get("tradition") != "shia":
        return ch
    for e in ch["elems"]:
        if e.get("role") == "collector":
            continue
        k = names.written_key(e["name"] or "")
        if e.get("exact") in _INFALLIBLE_PIDS or e.get("imam_hint") or k in _WORDED_NAMES or k in IMAM_LINEAGE or k in IMAM_KUNYA_END or k in IMAM_TITLES or worded_imam(e["name"] or ""):
            return ch
    if sanad_parse.prophet_ends(rec.get("sanad")):
        return ch                                                      # («عن سعد عن النبي أنه قال لعلي عليه السلام»)
    g = sanad_parse.head_imam(rec.get("matn"))
    i = max((e["i"] for e in ch["elems"] if e["i"] < SKIP_BASE), default=-1) + 1
    if not g or i >= SKIP_BASE or not (g["measured"] and g["share"] >= 0.9) and not any(_may_be_named(e) for e in ch["elems"]):
        return ch                                                      # (without any isnad, only the plainest: «سئل الصادق عليه السلام», not «ولدت الحسن»)
    ch["elems"].append(_elem(i, g["name"], g["term"], imam_hint=True, opening=True, one_imam=_NOOR_OF_KEY[g["imams"][0]] if len(g["imams"]) == 1 else None,
                             **({} if g["share"] >= 0.9 else {"led": True})))
    ch["speaker"] = dict(kind="imam", raw=g["name"], term=g["term"], elem=len(ch["elems"]) - 1)
    ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


CITED_BASE = 490                     # the author of the k-th book an isnad opens with («كا، [الكافي] ، محمد بن يحيى …») is 490 + k: no other number moves
_CB = json.load(open(os.path.join(os.path.dirname(__file__), "data", "cited_books.json"), encoding="utf-8"))
_CITED_TITLES: Dict[tuple, Dict[str, str]] = {}      # title words -> {siglum or "": author}
for _pid, _ts in _CB["titles"].items():
    for _x in _ts:
        _sig, _, _x = _x.rpartition(":")
        for _y in {_x, re.sub(r"(?<= )و(?=ال)", "و ", _x)}:                      # («الخرائج والجرائح», also written «الخرائج و الجرائح»)
            _CITED_TITLES.setdefault(tuple(norm(_y).split()), {})[norm(_sig)] = _pid
_CITED_ALONE = {tuple(norm(x).split()) for x in _CB["alone"]}
_CITED_SHORT = {norm("العياشي"): "noor:5629", norm("القمي"): "noor:3915"}      # (after another book: «في الكافي و العياشي عن …»)
_CITED_LEN = max(len(k) for k in _CITED_TITLES)
_CITED_LEAD = {norm(x) for x in ("و", "في", "وفي", "من", "ومن", "ما", "رواه", "روى", "وروى", "ورواه", "عن", "وعن", "كتاب", "وكتاب", "ثم", "أيضا", "وأيضا", "قال", "وقال", "الحديث", "نقلا")}
_CITED_IN = {norm(x) for x in ("في", "وفي", "من", "ومن", "كتاب", "وكتاب", "عن", "وعن")}
_BRACKET = re.compile(r"\s*([^\]\[،,:]{0,12})\s*[،,]?\s*[،,]?\s*\[([^\]]{2,60})\]\s*[،,:]?\s*(?:و(?=\s))?")


_MARKS = "[\u064b-\u065f\u0670\u0640\u200c]*"
_REF_BOOK = re.compile(r"([^\s(]+\s+)?[(\[]?\s*(?<![^\s(\[])(" + "|".join(_MARKS.join({"ي": "[يی]", "ك": "[كک]"}.get(x, x) for x in t) for t in ("الكافي", "التهذيب", "الفقيه", "الاستبصار"))
                       + ")" + _MARKS + r"\s*[،,]?\s*\d+\s*[/:][\d\s/:]*\d(?:\s*رقم\s*\d+)?\s*\)?")


def _refs_inside(sanad: str) -> List[Tuple[int, int, int, str, str]]:
    """The books al-Wafi names inside an isnad, each with its place in the book: «… عن سعدان بن مسلم عن الفقيه ، 1/174/509 أبي بصير». (start, start of the title, end, the word before, title)."""
    return [(m.start(), m.start(2), m.end(), norm(m.group(1) or "").strip(" ،,"), norm(m.group(2))) for m in _REF_BOOK.finditer(sanad)]


def _without_refs(rec: dict) -> dict:
    """The record with an isnad that can be read: the second and later books of al-Wafi out of it, «عن الفقيه ، 1/174/509 أبي بصير» = «عن أبي بصير», «… الخمسة التهذيب ، 1/36/36/7 الحسين عن
    صفوان» = «… الخمسة و عن الحسين عن صفوان» (a new way begins)."""
    s = rec.get("sanad") or ""
    if rec.get("book") != "angel01361":
        return rec
    out, at = [], 0
    for n, (a, t, b, before, _) in enumerate(_refs_inside(s)):
        if n == 0 and len(norm(s[:t]).split()) < 3:
            continue                                                             # (the first one stands before the isnad: ``_with_cited``)
        nxt = norm(s[b:b + 40]).split()
        t -= len(s[at:t]) - len(s[at:t].rstrip(" ([")) if s[at:t].rstrip()[-1:] in ("(", "[") else 0
        out += [s[at:t], " " if before in (norm("عن"), "و", norm("وعن")) or not nxt or nxt[0] in _NO_NAME_NEXT or nxt[0] in _HE_SAID else " و عن "]
        at = b
    return dict(rec, sanad="".join(out) + s[at:]) if at else rec


def cited_books(sanad: Optional[str]) -> List[Tuple[str, str]]:
    """The books an isnad of a later compilation opens with, as [(title in normalised words, the author's id)]: «كا، [الكافي] ، محمد بن يحيى …» (the Bihar; the siglum says which
    «الأمالي»), «في أصول الكافي محمد بن يحيى …», «الكافي عن العدة …» (data/cited_books.json). A title only counts at the very beginning: later in the isnad it is a reference."""
    raw = strip_tags(sanad or "")
    m = sanad_parse._LEAD_NO.match(raw)
    raw = raw[m.end():] if m else raw
    raw = re.sub(r"^\s*\[\s*\d+\s*\]\s*", "", raw)                               # («[154] كمال الدين: بإسناده إلى …»)
    m = re.match(r"\s*(?:و\s+)?([^\s،,:]+)\s*[-–:،,]\s", raw)
    marked = norm(m.group(1)) if m else None                                     # («3 - الاحتجاج - عن الزكي»: a mark after one word says that it is the book)
    out: List[Tuple[str, str]] = []
    at = 0
    for _ in range(4):
        m = _BRACKET.match(raw, at)
        if not m:
            break
        sig, t = norm(m.group(1)).split(), tuple(norm(m.group(2)).split())
        more = norm(raw[m.end():m.end() + 40]).split()
        n = next((n for n in (3, 2, 1) if more[:1] and more[0][:1] == "ل" and t + tuple(more[:n]) in _CITED_TITLES), 0)
        t += tuple(more[:n])                                                     # («[المجالس] للمفيد», «[الغيبة] للنعماني»)
        by = _CITED_TITLES.get(t) or (_CITED_TITLES.get(t[1:]) if t and t[0] == norm("كتاب") else None) or {}
        pid = next((by[x] for x in sig if x in by), by.get(""))
        if pid:
            out.append((" ".join(t), pid))
        at = m.end()
    if at:
        return out
    toks = [t.strip("،,:.") for t in norm(re.sub(r"^\s*\[\s*(\S{1,8})\s*\]", r"\1", raw)[:160]).split()]
    toks = [t for t in toks if t]
    while toks and re.search(r"\d", toks[0]):
        toks = toks[1:]
    i = 0
    while i < min(5, len(toks)) and toks[i] in _CITED_LEAD:
        i += 1
    for n in range(min(_CITED_LEN, len(toks) - i), 0, -1):
        t = tuple(toks[i:i + n])
        by = _CITED_TITLES.get(t) or (_CITED_TITLES.get((norm("تفسير"),) + t[1:]) if t[0] == norm("تفسيره") else None)
        if by and by.get("") and (t in _CITED_ALONE or n == 1 and t[0] == marked or i and toks[i - 1] in _CITED_IN or len(t) > 1):
            out, j = [(" ".join(t), by[""])], i + n
            while j + 1 < len(toks) and toks[j] == "و" and len(out) < 4:         # («في الكافي و العياشي عن الصادق»)
                m = next((m for m in range(min(_CITED_LEN, len(toks) - j - 1), 0, -1) if (_CITED_TITLES.get(tuple(toks[j + 1:j + 1 + m])) or {}).get("") or m == 1 and toks[j + 1] in _CITED_SHORT), 0)
                if not m:
                    break
                t = tuple(toks[j + 1:j + 1 + m])
                out.append((" ".join(t), (_CITED_TITLES.get(t) or {}).get("") or _CITED_SHORT[t[0]]))
                j += 1 + m
            for _, _, _, _, t in _refs_inside(raw):                              # (al-Wafi: «الكافي ، 1/9/30/5 العدة عن التهذيب ، 1/3/139/6 أحمد …»)
                pid = (_CITED_TITLES.get((t,)) or {}).get("")
                if pid and all(pid != x for _, x in out):
                    out.append((t, pid))
            return out
    return []


_NO_NAME_NEXT = {norm(x) for x in ("أن", "أنه", "في", "وفي", "عن", "قال", "وقال", "روي", "وروي", "كلام", "حديث", "قوله", "ما", "من", "بإسناده", "مرفوعا", "رحمه", "باب", "خطبة", "دعاء", "نقلا")}
_IN_IT = re.compile(r"^(?:و )?(?:فيه|باسناده|بإسناده|منه|ومنه)(?: |$)".replace("ي", "[یي]"))
_KAFI_FROM = {names.written_key(norm(x)) for x in ("محمد بن يحيى", "عدة من أصحابنا", "علي بن إبراهيم", "الحسين بن محمد", "علي بن محمد", "أبو علي الأشعري", "حميد بن زياد", "محمد بن إسماعيل", "أحمد بن إدريس",
                                                   "محمد بن أبي عبد الله", "أحمد بن مهران", "محمد بن الحسن وعلي بن محمد")}
_CITES_ON = ("angel01904", "angel01912", "angel01407", "angel00978")       # (Nur al-thaqalayn, Kanz al-daqaiq: «في أصول الكافي محمد بن يحيى …», then «علي بن إبراهيم …», «وبإسناده إلى …» of the same book; the Bihar and the Awalim: only «ومنه …», «وفيه …»)


def _cited_before(rec: dict, els: List[dict], far: int = 12) -> List[Tuple[str, str]]:
    """The book of the hadith before, where these compilations go on in it without naming it again: «و فيه …», «و بإسناده إلى …», or an isnad that begins with a teacher
    of al-Kulayni right after one of the Kafi."""
    if rec.get("book") not in _CITES_ON or not rec.get("wid", "").startswith("v02:"):
        return []
    r, kafi = rec, False
    for _ in range(far):
        t = " ".join(x for x in norm(strip_tags(r.get("sanad") or "")).split() if not re.search(r"\d", x))
        if not _IN_IT.match(t):
            w = t.split()
            if rec["book"] in ("angel01407", "angel00978") or not any(names.written_key(" ".join(w[:n])) in _KAFI_FROM for n in range(2, 6)):
                return []
            kafi = True
        r = corpus.get(f"v02:{int(r['hid']) - 1}")
        if not r or r.get("book") != rec["book"]:
            return []
        got = cited_books(r.get("sanad"))
        if got:
            return [] if len(got) > 1 or kafi and got[0][1] != "noor:5717" else got
    return []


def _with_cited(ch: dict, rec: dict) -> dict:
    """The chain of a compilation with the author of the book it takes the hadith from, between the compiler and the first narrator: al-Majlisi | al-Kulayni | محمد بن يحيى. The place
    is the book's title in the text, its person is sure. A piece of the title read as a narrator («اشی» and «خ الطوسی» out of «[تفسير العياشي]», «[الأمالي للشيخ الطوسي]») gives its
    place to him. Not for Noor's isnads: their first man is the cited book's author already; not when the book's own author is he, or when he is named in the isnad."""
    if rec.get("book") in _SG_BOOK:
        return _with_sigla(ch, rec)
    if ch.get("source") == "noor_slots" or rec.get("tradition") != "shia":
        return ch
    els = ch["elems"]
    got = cited_books(rec.get("sanad"))
    before = not got and _cited_before(rec, els)
    got = got or before
    if not got:
        return ch
    try:
        late = float(rec.get("death") or 0) >= 500                                # (an early author's «في التوحيد» is a chapter, or a book of his own)
    except (TypeError, ValueError):
        late = False
    who = set((authors.lookup(rec.get("author"), rec.get("death")) or {}).get("ids") or [])
    if not late or who & {p for _, p in got}:
        return ch
    first = next((x for x, e in enumerate(els) if e.get("role") != "collector"), len(els))
    seen, put = set(), []
    for k, (title, pid) in enumerate(got):
        if pid in seen:
            continue
        seen.add(pid)
        put.append(_elem(CITED_BASE + k, title, None if not put else "و", exact=pid, raw=title, cited="before" if before else "here"))
    words = " ".join(t for t, _ in got)
    while first < len(els):                                                      # the title's own words, read as a man
        e = els[first]
        w = norm(e["name"] or "").split()
        if not w or e.get("exact") or not (f" {' '.join(w)} " in f" {words} " or words.endswith(" ".join(w))):
            break
        put[0]["i"] = min(put[0]["i"], e["i"])
        del els[first]
    if first < len(els) and not els[first].get("exact"):                         # («للنعماني أحمد بن هوذة», «في إرشاد المفيد»: the title's end, or the title in more words)
        w, tw = norm(els[first]["name"] or "").split(), words.split()
        n = next((n for n in range(min(4, len(w) - 1), 0, -1) if tw[-n:] == w[:n] and w[0][:1] == "ل"), 0)
        if n:
            els[first]["name"] = els[first]["raw"] = " ".join(w[n:])
        elif f" {words} " in f" {' '.join(w)} ":                                # («في مجمع البيان أن النبي», «في إرشاد المفيد الحسن بن محبوب»)
            z = next(z for z in range(len(w)) if w[z:z + len(tw)] == tw) + len(tw)
            rest = [t for t in w[z:] if not re.search(r"\d", t) and t not in BOOKISH]
            if not rest or rest[0] in _NO_NAME_NEXT:                             # (else a man stands there: «التهذيب 1/29/247/5 الحسين»)
                put[0]["i"] = min(put[0]["i"], els[first]["i"])
                del els[first]
            else:
                els[first]["name"] = els[first]["raw"] = " ".join(rest)
    if rec.get("book") == "angel01361" and len(put) > 1:                         # (al-Wafi: the first man is the first book's; the others' authors come in later, so they do not stand beside him)
        put = put[1:] + put[:1]
        put[0]["term"], put[-1]["term"] = None, "و"
    els[first:first] = put
    if (ch.get("speaker") or {}).get("elem") is not None:
        ch["speaker"] = dict(ch["speaker"], elem=None)
    ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


_SG = json.load(open(os.path.join(os.path.dirname(__file__), "data", "sigla.json"), encoding="utf-8"))
_SG_BOOK = _SG["books"]
_SG_MARKS = {k: {norm(x): v for x, v in _SG[k].items()} for k in ("suyuti", "burujirdi")}
_SG_NOT = {b: {norm(x) for x in v} for b, v in _SG["not_in"].items()}
_SG_SKIP = {norm(x) for x in _SG["burujirdi_skip"]}
_SG_GRADE = {norm(x) for x in _SG["suyuti_skip"]}                                 # («ت حسن غريب عن …»: his verdict)
_SG_TITLES = {tuple(norm(k).split()): v for k, v in _SG["burujirdi_titles"].items()}
_SG_PUNCT = re.compile(r"[()\[\]`\-–،,.:*«»\u200c\u200d\u0640]")
_SG_KUNA = norm("في الكنى").split()
_SG_MOST = 10                                                                    # (490-499)


def _sg_toks(t: str) -> List[str]:
    return norm(_SG_PUNCT.sub(" ", t)).split()


def _sg_name(toks: Sequence[str], i: int) -> Tuple[int, Optional[str], str]:
    """The collector whose name begins at ``i`` («ابن عساكر», «والضياء»): how many words it has, his id, the name."""
    for n in range(min(4, len(toks) - i), 0, -1):
        for w in (tuple(toks[i:i + n]), (toks[i][1:],) + tuple(toks[i + 1:i + n]) if toks[i][:1] == "و" else ()):
            pid = _CITED_MEN.get(w) or (_SG_NAMES.get(w) if w else None)
            if pid:
                return n, pid, " ".join(w)
    return 0, None, ""


def _sg_marks(toks: Sequence[str], marks: Dict[str, List[str]], out: List[Tuple[str, str]]) -> Tuple[bool, bool]:
    """Read «حم طب وابن عساكر في تاريخه»: the authors go to ``out``. (whether a mark stands there, whether every word was understood)"""
    i, some, whole, title = 0, False, True, False
    toks = norm(re.sub(r"(?<!\S)ط ب(?!\S)", "طب", " ".join(toks))).split()
    while i < len(toks):
        w = toks[i]
        m = w if w in marks else w[1:] if w[:1] == "و" and w[1:] in marks else None
        n, pid, name = (0, None, "") if m is not None else _sg_name(toks, i)
        if pid == "kg:29795" and toks[i + n:i + n + 2] == _SG_KUNA:                # («الحاكم في الكنى» is Abu Ahmad al-Hakim, d. 378)
            whole, i = False, i + n + 2
            continue
        if m or pid:
            ps = marks[m] if m else [pid]
            for k, p in enumerate(ps):
                if all(p != x for _, x in out):
                    out.append((name or (m[k] if len(ps) == len(m) else m), p))      # («دت»: «د», «ت»)
            some, title = some or bool(m), False
            i += n or 1
            continue
        if w == norm("في"):
            title = True                                                         # («ابن أبي الدنيا في ذم الغضب»: the title's words)
        elif not title and w not in _SG_GRADE:
            whole = False
        i += 1
    return some, whole


def sigla_head(rec: dict) -> Tuple[List[Tuple[str, str]], List[str], bool]:
    """The books a compilation names by marks: ([(mark, author's id)], the words of that head in the isnad, whether all of them were understood). «حم طب عن ابن عباس» (al-Suyuti, the Kanz),
    also behind the text («… ( ك عن أبي هريرة )», «… ( عب»); «يب صا - الحسين بن سعيد عن …» (Jami' ahadith al-Shi'a)."""
    kind = _SG_BOOK.get(rec.get("book"))
    out: List[Tuple[str, str]] = []
    if not kind:
        return out, [], False
    raw = strip_tags(rec.get("sanad") or "")
    marks = {k: [] if k in _SG_NOT.get(rec["book"], ()) else v for k, v in _SG_MARKS[kind].items()}
    if kind == "burujirdi":
        m = re.match(r"[\s\d()]*([^-–]{1,45}?)\s*[-–]", raw)
        toks = _sg_toks(m.group(1)) if m else []
        while m:                                                                 # («يب - صا - الحسين بن سعيد»)
            m = re.compile(r"\s*([^-–]{1,14}?)\s*[-–]").match(raw, m.end())
            more = _sg_toks(m.group(1)) if m else []
            if not more or not all(t in marks or t in _SG_SKIP or t.isdigit() for t in more):
                break
            toks += more
        left = [t for t in toks if t not in _SG_SKIP and not t.isdigit()]
        i = 0
        while i < len(left):
            n = next((n for n in range(min(_CITED_LEN, len(left) - i), 0, -1) if tuple(left[i:i + n]) in _SG_TITLES or (_CITED_TITLES.get(tuple(left[i:i + n])) or {}).get("")), 0)
            if left[i] in marks:
                pids, n = marks[left[i]], 1
            elif n:
                t = tuple(left[i:i + n])
                pids = [_SG_TITLES.get(t) or _CITED_TITLES[t][""]]
            else:
                return [], [], False                                             # (a hyphen inside an isnad: «علي - بن إبراهيم»)
            out += [(" ".join(left[i:i + n]), p) for p in pids if all(p != x for _, x in out)]
            i += n
        return out, toks if out else [], True
    head, whole = [], False
    first = re.match(r"(?s)(.{1,90}?)(?<![^\s()])و?عن(?!\S)", raw)
    ways = [first.group(1).rpartition("(")[2], first.group(1)] if first else []     # (behind a rest of the text: «بما شاء ) ) ( د ت حب ك هق ) عن فضالة»)
    ways += [m.group(1) for m in re.finditer(r"\(([^()]{1,60}?)\)?\s*عن\s", raw)][::-1]
    for t in ways:
        toks = [x for x in _sg_toks(t) if not (x.isdigit() and x not in marks)]
        while toks and toks[0] == norm("ز"):                                     # (al-Nabhani's mark of what al-Suyuti added later)
            toks = toks[1:]
        got: List[Tuple[str, str]] = []
        if not toks or toks[0] not in marks and not _sg_name(toks, 0)[0]:
            continue                                                             # (the head begins with a mark or a collector: «رسول الله ص عن …» does not)
        some, all_ = _sg_marks(toks, marks, got)
        if some and got:
            out, head, whole = got, toks, all_
            break
    m = re.search(r"\(([^()]{1,40})\)?[\s.`]*$", strip_tags(rec.get("matn") or ""))
    if m:
        toks, got = _sg_toks(m.group(1)), []
        some, all_ = _sg_marks(toks, marks, got)
        if some and all_ and (toks[0] in marks or _sg_name(toks, 0)[0]):
            out += [x for x in got if all(x[1] != y for _, y in out)]
    return out[:_SG_MOST], head, whole


def _with_sigla(ch: dict, rec: dict) -> dict:
    """The authors of the books a compilation cites by marks (data/sigla.json), as ``_with_cited`` puts them: between the compiler and the first narrator, their persons sure (the
    compiler says so). The marks themselves are then no place, nor part of a name («يب صا الحسين بن سعيد»). No other place changes its number."""
    if ch.get("source") == "noor_slots":
        return ch
    got, head, whole = sigla_head(rec)
    els = ch["elems"]
    kind = _SG_BOOK[rec["book"]]
    for e in els[1:]:                                                            # («… عن كا ج - محمد بن يحيى», «عن ابن مسعود، طب - عن أبي أمامة»)
        w = (e["name"] or "").split()
        if e["kind"] != "name" or e.get("exact") or len(w) < 2 or e.get("role") == "collector":
            continue
        a, z = 0, len(w)
        if kind == "burujirdi" and w[0] in _SG_MARKS[kind] and e is not next((x for x in els if x.get("role") != "collector"), None):
            while a < z - 1 and (w[a] in _SG_MARKS[kind] or w[a] == norm("ج")):
                a += 1
        while kind == "suyuti" and z > 1 and len(w[z - 1]) <= 2 and w[z - 1] in _SG_MARKS[kind] and w[z - 2] not in _SG_MARKS[kind]:
            z -= 1
        if (a or z < len(w)) and w[a] not in _NO_NAME_NEXT:
            e["name"] = e["raw"] = " ".join(w[a:z])
            e["kind"] = "anon" if sanad_parse.is_anon(e["name"]) else e["kind"]
    if not got:
        return ch
    first = next((x for x, e in enumerate(els) if e.get("role") != "collector"), len(els))
    left = list(head)
    x = first
    while x < len(els) and left and not els[x].get("exact"):                     # the places the head was read as
        w = _sg_toks(els[x]["raw"] or els[x]["name"] or "")
        while left and w and left[0] != w[0]:
            left = left[1:]
        n = next((n for n, (a, b) in enumerate(zip(w, left)) if a != b), min(len(w), len(left)))
        if not n:
            break
        if n == len(w):
            left = left[n:]
            if whole:
                del els[x]
            else:
                x += 1                                                           # («الشيرازي في الألقاب»: a collector we have no person for)
            continue
        if n == len(left) and whole:
            rest = [t for t in w[n:] if not t.isdigit()]
            while rest and rest[0] in _SG_SKIP:
                rest = rest[1:]
            if rest and rest[0] not in _NO_NAME_NEXT:
                els[x]["name"] = " ".join(rest)
                els[x]["raw"] = els[x]["name"]
                els[x]["kind"] = "anon" if sanad_parse.is_anon(els[x]["name"]) else els[x]["kind"]
            elif not rest:
                del els[x]
        break
    here = {e.get("exact") for e in els if e.get("role") != "collector"}
    put = [_elem(CITED_BASE + k, t, "و" if k else None, exact=p, raw=t, cited="here") for k, (t, p) in enumerate(got) if p not in here]
    els[first:first] = put
    if (ch.get("speaker") or {}).get("elem") is not None:
        ch["speaker"] = dict(ch["speaker"], elem=None)
    ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


def _names_an_imam(ch: dict) -> bool:
    """Whether a place of the chain already stands for one of the fourteen."""
    for e in ch["elems"]:
        if e.get("role") == "collector":
            continue
        k = names.written_key(e["name"] or "")
        if e.get("exact") in _INFALLIBLE_PIDS or e.get("imam_hint") or k in _WORDED_NAMES or k in IMAM_LINEAGE or k in IMAM_KUNYA_END or k in IMAM_TITLES or worded_imam(e["name"] or ""):
            return True
    return False


_HE_SAID = {norm(x) for x in ("قال", "قالت", "يقول", "تقول", "حدثه", "أخبره", "حدثهم", "أخبرهم", "حدثته", "أخبرته", "كتب", "كان", "كانت")}


def _with_asked(ch: dict, rec: dict) -> dict:
    """The one the last narrator asked or heard, when the isnad column itself ends with him: «… عن معمر بن خلاد قال: سألت أبا الحسن الرضا عليه السلام يقول». (``_with_opening`` reads
    the same words where they stand in the text.) Only behind the last man the chain has, and only when the chain names no Imam."""
    if any(e.get("opening") for e in ch["elems"]):
        return ch
    imam = _names_an_imam(ch)                                          # (then only «عن جعفر بن محمد عن أبيه أن عليا قال», «أن جابر بن عبد الله قال»)
    toks = norm(rec.get("sanad") or "").split()
    own = [e for e in ch["elems"] if e.get("role") != "collector" and not e.get("in_text")]
    where = anchor_elems(toks, own)
    if own and not where.get(own[-1]["i"]):
        return ch                                                      # (the source writes the last man otherwise: nobody knows where he stands)
    tail = toks[where[own[-1]["i"]]["b"] if own else 0:]
    while tail and own and tail[0] in sanad_parse.HONORIFIC | {norm("السلام"), norm("الله"), norm("عنه"), norm("عنهما"), "-"}:
        tail = tail[1:]
    if len(tail) < 2 or len(tail) > 40:
        return ch
    known = lambda n: names.is_written(names.written_key(n))
    got = None
    if tail[0] in (norm("أن"), norm("إلى")):
        w = next((tail[1:q] for q in range(2, min(9, len(tail) + 1)) if q == len(tail) or tail[q] in _HE_SAID or tail[q] in sanad_parse.HONORIFIC and any(t in _HE_SAID for t in tail[q:q + 5])), None)
        w = _after_an(w) if w else None
        if w and names.is_written(names.written_key(" ".join(w))) and (len(w) > 1 or names.is_usual(names.written_key(w[0]))) and not not_a_narrator(" ".join(w)) \
                and not sanad_parse._starts_with(w, sanad_parse.PROPHET) and w[0] not in _RELATIVE_WORDS and not sanad_parse.is_anon(" ".join(w)):
            got = dict(name=" ".join(w), term=tail[0], imam=any(t in sanad_parse.IMAM_HON for t in tail[len(w) + 1:len(w) + 2]))
    if imam and not got:
        return ch
    for j in range(len(tail) - 1) if not got else ():
        v = tail[j][1:] if tail[j][:1] in ("و", "ف") and len(tail[j]) > 3 else tail[j]
        if v in sanad_parse._OPEN_ANY or v == norm("قلت") or (v, tail[j + 1]) in sanad_parse._OPEN_IMAM:
            got = sanad_parse.opening(" ".join(tail[j:]), known)
            if got and (got["imam"] or j <= 3):
                break
            got = None
    led = False
    if not got and rec.get("tradition") == "shia" and not sanad_parse.prophet_ends(rec.get("sanad")):
        g = sanad_parse.head_imam(" ".join(tail))
        if g and g["measured"] and any(_may_be_named(e) for e in ch["elems"]):
            got, led = dict(name=g["name"], term=g["term"], imam=True), g["share"] < 0.9
    if not got:
        return ch
    k = names.written_key(got["name"])
    bare = lambda x: x[:-1] if len(x) > 4 and x.endswith("ا") else x
    if any(bare(k) == names.written_key(e["name"] or "") for e in ch["elems"]):
        return ch                                                      # («عن مجاهد … سمعت مجاهدا»)
    if any(k == names.written_key(e["name"] or "") or f" {k} " in f" {names.written_key(e['name'] or '')} " for e in ch["elems"] if e.get("role") != "collector"):
        return ch
    i = max((e["i"] for e in ch["elems"] if e["i"] < SKIP_BASE), default=-1) + 1
    if i >= SKIP_BASE:
        return ch
    x = next((x for x, e in enumerate(ch["elems"]) if e.get("in_text")), len(ch["elems"]))
    ch["elems"].insert(x, _elem(i, got["name"], got["term"], imam_hint=got["imam"], opening=True, asked=True, **({"led": True} if led else {})))
    if got["imam"]:
        ch["speaker"] = dict(kind="imam", raw=got["name"], term=got["term"], elem=None)
    ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


_ALL_OF_THEM = {norm(x) for x in ("جميعا", "معا", "كلاهما", "كلهم", "كليهما", "كلهما", "جميعهم", "قالا", "قالوا", "قال", "أنهما", "أنهم", "أنه", "أن", "رفعاه", "رفعه", "يرفعه", "بإسنادهما", "يحدثان", "المعنى")}


def _with_partners(ch: dict, rec: dict, besides: Sequence[str] = ()) -> dict:
    """The second man of «عن صفوان بن يحيى و فضالة بن أيوب عن العلاء», whom Noor's slot or hadith.ai's tag left out: a place at the same level (``par``), with the numbers of
    ``_split_parallel``. Only a name the databases write, straight after a man of the chain, and followed by the isnad's next word or by one more such name."""
    toks = norm(rec.get("sanad") or "").split()
    if not any(t[:1] == "و" for t in toks):
        return ch
    els = ch["elems"]
    where = anchor_elems(toks, [e for e in els if not (e.get("opening") or e.get("in_text"))])
    spans = {x: (where[e["i"]]["a"], where[e["i"]]["b"]) for x, e in enumerate(els) if where.get(e["i"])}
    if any(e.get("alts") for e in els):                                # (our own reading of «A و B» as one place: its words are both men's)
        for x, e in enumerate(els):
            if e.get("alts"):
                s = _stands(toks, e["name"], where[e["i"]]["a"] if where.get(e["i"]) else 0)
                if s:
                    spans[x] = s
    own = {names.written_key(e["name"] or "") for e in els} | set(besides)
    short = ABBREV.get(rec.get("book")) or {}
    taken = {e["i"] for e in els}
    begins = {s[0] for s in spans.values()}
    put = []
    ends = lambda t, prev: sanad_parse.is_transmit(prev, t) or t in _ALL_OF_THEM or t in sanad_parse.HONORIFIC
    for x, (_, j) in spans.items():
        e = els[x]
        if e["kind"] == "anon" or e.get("cited"):
            continue
        k, new = 0, []
        while j < len(toks) and k < 6:
            h = 0
            while j < len(toks) and h < 5 and toks[j] in sanad_parse.HONORIFIC | {norm("الله"), norm("عنه"), norm("عنهما")} and (h or toks[j] in sanad_parse.HONORIFIC):
                j, h = j + 1, h + 1
            if j >= len(toks) or toks[j][:1] != "و":
                break
            lone = toks[j] == "و"
            if not lone and (len(toks[j]) < 4 or names.is_usual(names.written_key(toks[j])) or toks[j] in sanad_parse._PROCLITIC):      # («وهب», «وكيع», «وعن»)
                break
            a = j + 1 if lone else j
            b = a
            while b < len(toks) and b - a < 9 and not (b > a and (toks[b] == "و" or toks[b][:1] == "و" and len(toks[b]) > 3 and not names.is_written(names.written_key(toks[b])) and names.is_written(names.written_key(toks[b][1:])))) \
                    and not (ends(toks[b], toks[b - 1] if b else None) and not (toks[b] == norm("علي") and b > a and toks[b - 1] == norm("بن"))):
                b += 1
            w = toks[a:b]
            if w and not lone:
                w = [w[0][1:]] + w[1:]
            key = names.written_key(" ".join(w))
            several = len(w) == 1 and key in short                                # («عن الوشاء و الاثنان عن الوشاء»: ``_spell_out`` makes men of the word)
            if not w or a in begins or several and key in own or not several and ( key in own or key in _NOBODY or w[0] in _RELATIVE_WORDS or not_a_narrator(" ".join(w)) or sanad_parse.is_anon(" ".join(w)) or sanad_parse.not_a_name(" ".join(w)) \
                    or not (names.is_written(key) or len(w) >= 4 and norm("بن") in w and w[0] not in sanad_parse.NON_NAME and names.is_usual(names.written_key(w[0])) if len(w) > 1 else names.is_usual(key) and w[0] not in sanad_parse.NON_NAME) or ASK_WORDS & set(w)):
                break
            hon = b < len(toks) and toks[b] in sanad_parse.IMAM_HON
            i = next((i for i in (range(PAR_BASE + 8 * e["i"] + k, PAR_BASE + 8 * e["i"] + 7) if 0 <= e["i"] <= 61 else range(SKIP_BASE + 100, CITED_BASE)) if i not in taken), None)
            if i is None:
                break
            taken.add(i); own.add(key)
            new.append(_elem(i, " ".join(w), "و", imam_hint=hon, raw=" ".join(w), par=e["i"], partner=True))
            j, k = b, k + 1
        z = j
        while z < len(toks) and (toks[z] in _ALL_OF_THEM or toks[z] in sanad_parse.HONORIFIC or toks[z] in (norm("الله"), norm("عنهما"), norm("عنهم"), norm("عنه"))):
            z += 1
        nxt = next((els[y] for y in range(x + 1, len(els)) if y in spans), None)
        if new and (z >= len(toks) or z > j or sanad_parse.is_transmit(toks[z - 1], toks[z])) and not (nxt and nxt["kind"] == "relative" and not nxt.get("exact")):     # («أحمد عن أبيه و علي عن أبيه»: whose father?)
            e.setdefault("par", e["i"])
            put.append((x, new))
    for x, new in reversed(put):
        els[x + 1:x + 1] = new
    if put and (ch.get("speaker") or {}).get("elem") is not None:
        ch["speaker"] = dict(ch["speaker"], elem=None)
    return ch


def _each_with_partners(chs: List[dict], rec: dict) -> List[dict]:
    """Noor's several isnads of one hadith: often one for each man of a pair, so only a man none of them has is put in."""
    if rec["corpus"] != "v02":
        return chs
    ks = {names.written_key(e["name"] or "") for ch in chs for e in ch["elems"]}
    pids = {k for k in ks if k}
    return [_with_partners(ch, rec, pids) for ch in chs]


def _with_opening(ch: dict, rec: dict) -> dict:
    """The chain with the person the text opens with as its last place («… عن سماعة قال» | «سألت أبا عبد الله عليه السلام»), when the isnad
    does not hold him. Not for the isnads Noor and the KG linked by hand: they count him already. The place comes last, so no other number changes."""
    known = lambda n: names.is_written(names.written_key(n))
    more = sanad_parse.isnad_in_text(rec.get("matn"), known)
    if more:
        return _with_isnad_in_text(ch, more)
    o = sanad_parse.opening(rec.get("matn"), known)
    if not o:
        named = lambda: any(_may_be_named(e) for e in ch["elems"])
        if not named():
            _with_head(ch, rec, known)
        if not named():
            _with_led(ch, rec)
        return _with_story(ch, rec) if named() and not _worded(ch, rec) else _with_bare(ch, rec)
    k = names.written_key(o["name"])
    own = [names.written_key(e["name"] or "") for e in ch["elems"] if e.get("role") != "collector"]
    if any(k == q or f" {k} " in f" {q} " or (len(q.split()) > 1 and f" {q} " in f" {k} ") for q in own if q):
        return ch
    i = max((e["i"] for e in ch["elems"]), default=-1) + 1
    if i >= PAR_BASE:
        return ch
    ch["elems"].append(_elem(i, o["name"], o["term"], imam_hint=o["imam"], opening=True))
    if o["imam"]:
        ch["speaker"] = dict(kind="imam", raw=o["name"], term=o["term"], elem=len(ch["elems"]) - 1)
    ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return ch


def _with_story(ch: dict, rec: dict) -> dict:
    """The chain with the one its last man met, asked or heard, told as a story in the first words of the text (``story.met``: «… عن نافع» | «أن رجلا أتى ابن عمر»). A suggestion (flags ``opening``, ``led``,
    ``story``); ``_story_once`` takes the place back when he stands in the chain under another name, or when nobody knows who he is."""
    own = [e for e in ch["elems"] if e.get("role") != "collector" and e["kind"] != "collector"]
    if not own or own[-1].get("imam_hint") or own[-1].get("opening") or sanad_parse.prophet_ends(rec.get("sanad")):
        return ch
    ks = [names.written_key(e["name"] or "") for e in own]
    if ks[-1] in _WORDED_NAMES or ks[-1] in IMAM_KUNYA_END or ks[-1] in IMAM_TITLES:                     # (the Imam tells of another)
        return ch
    got = story.met(rec.get("matn"), ks[-1])
    said = not got and story.said(rec.get("matn"))
    got = got or said
    if not got:
        return ch
    k = names.written_key(got["name"])
    i = max((e["i"] for e in ch["elems"]), default=-1) + 1
    if i >= PAR_BASE or any(q and (f" {k} " in f" {q} " or f" {q} " in f" {k} ") for q in ks):
        return ch
    ch["elems"].append(_elem(i, got["name"], got["term"], opening=True, led=True, story=True, **(dict(said=True) if said else {})))
    return ch


def _story_once(rows) -> int:
    """The places of ``_with_story`` that add nobody go again. Returns how many."""
    n = 0
    who = lambda e: e.get("exact") or (e.get("auto") or e.get("sugg") or {}).get("id")
    for ch, _, places, _ in rows:
        for s in [e for e in places if e.get("story")]:
            before = places[places.index(s) - 1] if places.index(s) else {}
            if not who(s) or any(who(e) == who(s) for e in places if e is not s) or s.get("said") and who(before) in _IMAMS_WHO_TELL:
                ch["elems"][:] = [x for x in ch["elems"] if x is not s]
                n += 1
    return n


def _between(here, spans, a, n, b) -> bool:
    """Does the place ``n``, whose words were not found, stand between the places ``a`` and ``b``? In the chain of either."""
    c = here[n][0]
    return (a is None or here[a][0] != c or n > a) and (b is None or here[b][0] != c or n < b) and (c in {here[q][0] for q in (a, b) if q is not None} or a is None and b is None)


def _unread(name: Optional[str]) -> bool:
    """A place's words that no list of names would know as they are, also without the wording around them."""
    if not name or not_a_narrator(name) or _sentence_like(name):
        return bool(name)
    core = sanad_parse.strip_nonname(name)["core"]
    return not core or not names.is_written(names.written_key(core)) and not (len(core.split()) == 1 and fill._known(core.split(), True))


def _filled(chs: List[dict], rec: dict) -> List[dict]:
    """The names of the isnad column no place of the chain stands on (``fill.uncovered``), each between the men it is written between. Numbers from 399 downwards: no other moves
    (flags ``skipped``, ``filled``). Of several chains of Noor's (one per man who stands beside another, one per reference) the words are laid on all of them, and a name goes into the first
    chain that holds the man before it. Not where the source has a man of its own under another name («حمدان بن سليمان» for the text's «أحمد بن سليمان»)."""
    toks = [y for t in norm(sanad_parse._OPEN_TAGS.sub(" ", rec.get("sanad") or "")).split() for y in fill.parts(t)]
    if not toks:
        return chs
    here = [(c, x) for c, ch in enumerate(chs) for x, e in enumerate(ch["elems"]) if e.get("role") != "collector" and e["kind"] != "collector" and not e.get("opening") and not e.get("in_text")]
    keys = [fill.spelled(t)[0] for t in toks]
    for ch in chs:
        for e in ch["elems"]:                                              # («سفيان وحدثنا أبو بكر بن إسحاق» read as one man: the other is found below)
            w = fill.words(e["name"]) if e["kind"] == "name" and e.get("role") != "collector" else []
            cut = fill.two_men(keys, w) if len(w) > 1 else None
            if cut:
                e["name"] = e["raw"] = " ".join(toks[cut[0]:cut[1]])
                e["recut"] = True
                continue
            w = (e["name"] or "").split()
            cut = fill.trimmed(w, e["i"] == 1) if e["kind"] == "name" and e.get("role") != "collector" and e["i"] < CITED_BASE and _unread(e["name"]) else None
            if cut and any(fill.alike(names.written_key(" ".join(w[cut[0]:cut[1]])), names.written_key(q["name"] or "")) or norm(" ".join(w[cut[0]:cut[1]])) == norm(q["name"] or "") for q in ch["elems"] if q is not e and q.get("role") != "collector"):
                cut = None                                                 # («في حديث علي», then «علي»: he has his place)
            if cut:                                                        # («حديث عمران بن حصين», «زيد بن علي و هو آخذ بشعره»)
                e["name"] = e["raw"] = " ".join(w[cut[0]:cut[1]])
                e["recut"] = True
    el = lambda n: chs[here[n][0]]["elems"][here[n][1]]
    spans = [s for c in range(len(chs)) for s in fill.lay(keys, [fill.words(el(n)["name"]) for n in range(len(here)) if here[n][0] == c])]
    for n, s in enumerate(spans):                                          # (his name found only inside a longer man's: «محمد بن الحسن» on the words of «محمد بن الحسن بن شمون»; he stands elsewhere, and has his place)
        if s and any(o and m != n and o[1] - o[0] > s[1] - s[0] and o[0] <= s[0] and s[1] <= o[1] for m, o in enumerate(spans)):
            spans[n] = None
    lost = [n for n in range(len(here)) if spans[n] is None and el(n)["kind"] == "name" and not CITED_BASE <= el(n)["i"] < PAR_BASE]
    got = fill.uncovered(toks, spans, [names.written_key(e["name"] or "") for ch in chs for e in ch["elems"]], lambda a, b: not any(_between(here, spans, a, n, b) for n in lost),
                         {names.written_key(el(n)["name"] or "") for n in range(len(here)) if spans[n]} - {names.written_key(el(n)["name"] or "") for n in lost},
                         {n for n in range(len(here)) if CITED_BASE <= el(n)["i"] < PAR_BASE},
                         lambda a, b: [(n, el(n)["name"] or "") for n in lost if _between(here, spans, a, n, b)])
    taken, put = {e["i"] for ch in chs for e in ch["elems"]}, []
    for g in got:
        i = next((i for i in range(SKIP_BASE + 99, SKIP_BASE + 39, -1) if i not in taken), None)
        a, b = g["after"], g["before"]
        c = here[a][0] if a is not None else here[b][0] if b is not None else 0
        els = chs[c]["elems"]
        if i is None or not els or not here and g["how"] != "whole":
            break
        taken.add(i)
        e = _elem(i, g["name"], g["term"] if g["term"] in sanad_parse.TRANSMIT or g["term"] == "و" else None, g["kind"], imam_hint=g["imam"] or g["how"].endswith("praise"), raw=g["name"], skipped=True, filled=True)
        x = here[a][1] + 1 if a is not None else here[b][1] if b is not None else next((x for x, q in enumerate(els) if q.get("role") != "collector"), len(els))
        if a is not None:
            while x < len(els) and els[x].get("par") == els[here[a][1]]["i"] and els[x]["i"] >= PAR_BASE:      # (after the men who stand beside him)
                x += 1
            if g["how"].startswith("pair"):
                beside = put[-1][1] if put and put[-1][2] == c and put[-1][3] == a and (put[-1][1].get("par") is None or put[-1][1]["par"] >= SKIP_BASE) else els[here[a][1]]      # («عن عامر وسالم والقاسم»: beside the new man, not the one before them)
                beside.setdefault("par", beside["i"])
                e.update(par=beside["par"], partner=True)
        put.append((x, e, c, a))
    for x, e, c, _ in sorted(put, key=lambda t: (-t[0], t[1]["i"])):             # (of two at one spot the later is put in first; numbers fall in the text's order)
        chs[c]["elems"].insert(x, e)
    for ch in [chs[c] for c in {c for _, _, c, _ in put}]:
        if (ch.get("speaker") or {}).get("elem") is not None:
            ch["speaker"] = dict(ch["speaker"], elem=None)
        ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    return chs


_TOLD_BY_NONE = {norm(x) for x in ("علي بن أبي طالب", "علي", "الحسين بن علي", "الحسن بن علي", "علي بن الحسين", "أبي عبد الله الحسين")}


def _with_text_isnads(chs: List[dict], rec: dict) -> List[dict]:
    """The isnad that goes on in the text's first words, beyond what ``isnad_in_text`` / ``opening`` dare (``fill.goes_on``: «عن الشفاء بنت عبد الله قالت», «أنه سمع سهل بن الحنظلية»,
    «دخلت على عائشة فقالت»): last places of the chain; and the isnads that begin later in it (``fill.further``: «… حدثنا عباد عن حجاج عن الحكم عن علي مثله»): chains of their own,
    ``#x1``, ``#x2`` …, flag ``in_text``. Measured on an independent reading of 5,694 texts: 152 of 157 names."""
    t = norm(sanad_parse._OPEN_TAGS.sub(" ", (rec.get("matn") or "")[:1500])).split()
    if not t:
        return chs
    keyed = lambda c: [names.written_key(e["name"] or "") for e in c["elems"] if e.get("role") != "collector" and e["kind"] != "relative"]
    same = lambda a, b: a and b and (a == b or min(len(a), len(b)) > 3 and (f" {a} " in f" {b} " or f" {b} " in f" {a} "))
    def par_of(men, i):
        """(elements, next number): the men of one run as places; those of one step stand beside each other."""
        out, first = [], None
        for m in men:
            if first is not None and m["step"] == first[0]:
                e = _elem(PAR_BASE + 8 * first[1]["i"] + first[2], m["name"], "و", m["kind"], imam_hint=m["imam"], raw=m["name"], in_text=True, par=first[1]["i"])
                first[1].setdefault("par", first[1]["i"]); first[2] += 1
            else:
                e = _elem(i, m["name"], m["term"], m["kind"], imam_hint=m["imam"], raw=m["name"], in_text=True)
                first = [m["step"], e, 0]; i += 1
            out.append(e)
        return out, i
    on = fill.goes_on(t, any(fill.bare(x, fill._ASK_OF) for x in norm(rec.get("sanad") or "").split()[-9:])) if len(chs) == 1 and not sanad_parse.prophet_ends(rec.get("sanad")) else []
    end = on[-1]["b"] if on else 0
    if on:
        ch = chs[0]
        have = keyed(ch)
        n = max((x + 1 for x, m in enumerate(on) if any(same(names.written_key(m["name"]), k) for k in have)), default=0)      # (what the chain holds already)
        if have and names.written_key(on[0]["name"]) == " ".join(have[-1].split()[:len(on[0]["name"].split())]):
            n = max(n, 1)                                                  # («أنس بن مالك», then «عن أنس»)
        if n and have and not same(names.written_key(on[n - 1]["name"]), have[-1]) and not have[-1].startswith(names.written_key(on[n - 1]["name"])):
            on, end, n = [], 0, 0                                          # (its last known man is not the chain's last: another isnad, a chain of its own below)
        last = next((e for e in reversed(ch["elems"]) if e.get("role") != "collector" and e["kind"] == "name"), None)
        if on and not n and last and on[0]["term"] and on[0]["term"] != norm("عن") and on[0]["term"] in fill.TOLD and (
                last.get("imam_hint") or norm(last["name"] or "").split()[:2] == norm("أمير المؤمنين").split() or norm(last["name"] or "") in _TOLD_BY_NONE):
            on, end = [], 0                                                # («… عن أمير المؤمنين», then «حدثنا أبو طالب محمد بن الحسين»: another isnad)
        i = max((e["i"] for e in ch["elems"] if e["i"] < SKIP_BASE), default=0) + 1
        if on[n:] and i + len(on) < 61 and not (on[n]["kind"] == "relative" and not n and not ch["elems"][1:]):
            more, _ = par_of(on[n:], i)
            if len(more) == 1 and more[0]["kind"] == "name" and not more[0]["imam_hint"]:
                more[0]["opening"] = True; more[0]["in_text"] = False      # a man alone at the end: a suggestion when nothing but the name tells who he is
            taken = {e["i"] for e in ch["elems"]}
            if not taken & {e["i"] for e in more}:
                ch["elems"] += more
                if more[-1].get("imam_hint"):
                    ch["speaker"] = dict(kind="imam", raw=more[-1]["name"], term=more[-1]["term"], elem=len(ch["elems"]) - 1)
                ch["flags"] = [f for f in ch["flags"] if f != "no_sanad"]
    have = [k for c in chs for k in keyed(c)]
    col = next((e for c in chs for e in c["elems"] if e.get("role") == "collector"), None)
    k = 0
    for run in fill.further(t, end)[:6]:
        if run[0]["kind"] == "relative":                                   # («… فإنه حدثني أبي عن ابن أبي عمير»: the father of the author cited, or of the last man; it goes on this chain)
            els = chs[0]["elems"]
            x = next((x for x, e in enumerate(els) if len(run) > 1 and e.get("role") != "collector" and same(names.written_key(e["name"] or ""), names.written_key(run[1]["name"]))), None)
            free = next((i for i in range(SKIP_BASE + 99, SKIP_BASE + 39, -1) if i not in {e["i"] for e in els}), None)
            if len(chs) == 1 and x and free and (els[x - 1]["kind"] == "name" and els[x - 1].get("role") != "collector" or x == 1 and norm(els[0]["name"] or "").startswith(norm("علي بن إبراهيم"))):      # (the chain has the men after him: only he was left out)
                chs[0]["elems"] = els[:x] + [_elem(free, run[0]["name"], run[0]["term"], "relative", raw=run[0]["name"], skipped=True, filled=True)] + els[x:]
                continue
            i = max((e["i"] for e in els if e["i"] < SKIP_BASE), default=0) + 1
            if len(chs) == 1 and len(els) > 1 and els[-1]["kind"] == "name" and not any(same(names.written_key(m["name"]), h) for m in run for h in have if m["kind"] == "name") and i + len(run) < 61:
                more, _ = par_of(run, i)
                chs[0]["elems"] = els + more
                have += [names.written_key(m["name"]) for m in run]
                continue
            run = run[1:]
        new = [m for m in run if m["kind"] == "name" and not any(same(names.written_key(m["name"]), h) for h in have)]
        if not new:
            continue
        k += 1
        els, _ = par_of(run, 1)
        if len(els) > 60:
            continue
        chs = chs + [dict(aid=f"{rec['wid']}#x{k}", wid=rec["wid"], source="text", elems=([dict(copy.deepcopy(col))] if col else []) + els, speaker=None, quoted_work=None, flags=["in_text"])]
        have += [names.written_key(m["name"]) for m in run]
    return chs


def chains_for(rec: dict) -> List[dict]:
    """``_chains_for`` and, for the hadiths of v02, the names of the text no place stands on (``_filled``, ``_with_text_isnads``)."""
    chs = _chains_for(rec)
    if rec.get("corpus") != "v02" or rec.get("host") or not chs:
        return chs
    if len(chs) == 1 or all(c["source"] == chs[0]["source"] for c in chs):
        chs = _filled(chs, rec)
    return _with_text_isnads(chs, rec)


def _chains_for(rec: dict) -> List[dict]:
    """Noor's linked isnads, then the KG's, then hadith.ai's narrator tags, then the rule-based parse of the text.

    A reference inside a record («… و رواه الصدوق عن … مثله», ``pointers.record``: wid «<host>~k») has the isnad written
    before its formula: Noor's isnad k of the host when Noor read one isnad per reference, else the parse of that isnad.
    The host then keeps only its own (first) Noor isnad."""
    if rec.get("host"):
        from . import pointers
        host = corpus.get(rec["host"])
        if host is not None and host["corpus"] == "v02" and host["hid"] >= config.NOOR_OFFSET:
            n_in = sum(1 for r in pointers.split(host)["refs"] if r["of"] == "host")
            ch = noor_chains(host)
            if n_in and len(ch) == 1 + n_in and rec["ref_k"] < len(ch):
                c = ch[rec["ref_k"]]
                return [dict(c, aid=f"{rec['wid']}#{rec['ref_k']}", wid=rec["wid"])]
        t = text_chain(rec)
        return [t] if t else []
    if rec["corpus"] == "kg":
        ch = kg_chains(rec)
        if ch:
            return ch
    elif rec["hid"] >= config.NOOR_OFFSET:
        ch = noor_chains(rec)
        if len(ch) > 1:
            from . import pointers
            n_in = sum(1 for r in pointers.split(rec)["refs"] if r["of"] == "host")
            if n_in and len(ch) == 1 + n_in:           # the others are the isnads of its inner references («<wid>~k»)
                ch = ch[:1]
        if ch:
            return [_with_partners(_with_head_imam(_with_asked(_reread(ch[0], rec), rec), rec), rec)] if len(ch) == 1 and rec["corpus"] == "v02" else _each_with_partners(ch, rec)
    if rec["corpus"] == "v02":
        h = hadithai_chain(rec)
        if h:
            r = _without_refs(rec)
            return [_with_cited(_with_partners(_with_head_imam(_with_asked(_reread(_with_skipped(_with_opening(h, r), r), r), r), r), r), rec)]
    t = text_chain(rec)
    return [_with_cited(_with_partners(_with_head_imam(_with_asked(_with_stated(_with_opening(t, rec), rec), rec), rec), rec), rec) if rec["corpus"] == "v02" else t] if t else []


# ---------------------------------------------------------------------------
# candidates and context
# ---------------------------------------------------------------------------
WORDING_START = {norm(x) for x in sanad_parse._DATA["wording_start"]}
JUNK_SINGLE = {norm(x) for x in sanad_parse._DATA["junk_single"]}
SIGLA = {norm(x) for x in sanad_parse._DATA["bihar_sigla"]}
JUNK_PHRASES = {" ".join(norm(x).split()) for x in sanad_parse._DATA["junk_phrases"]}
NUMBER_WORDS = {norm(x) for x in sanad_parse._DATA["number_words"]}
ORDINAL_WORDS = sanad_parse.ORDINALS
BOOKISH = set(sanad_parse.BOOK_TITLES) | {norm(x) for x in ("التهذیب", "الفقیه", "الکافی", "تفسیره", "کتابه", "الاستبصار", "الخصال", "الامالی", "العلل", "المحاسن", "التوحید", "الاحتجاج")}
_PLACES: Optional[set] = None


def _place_name(t: str) -> bool:
    """A glued «ب» + city («بنيسابور», «بالبصرة»), the city as the KG writes residences and places of death."""
    global _PLACES
    if _PLACES is None:
        _PLACES = set()
        try:
            for r in corpus.conn("kg").execute("select distinct iqama as p from rawis union select distinct death_place from rawis"):
                for part in (r[0] or "").split("،"):
                    w = names.written_key(part).split()
                    if len(w) == 1 and len(w[0]) > 2:
                        _PLACES.add(w[0])
        except Exception:
            pass
    k = names.written_key(t)
    if len(k) < 4 or k[0] != "ب":
        return False
    return any(c in _PLACES for c in (k[1:], "ال" + k[3:] if k.startswith("بال") else ""))


def _work_key(s: str) -> str:
    toks = names.written_key(s).split()
    while toks and toks[0] in ("كتاب", "من"):
        toks = toks[1:]
    return " ".join(bare(t) for t in toks)


_WORKS: Optional[set] = None


def work_titles() -> set:
    """The titles of the works a place may quote instead of a narrator («المحاسن», «فقه الرضا», «مجمع البيان»): the books of books_meta.json
    (without the edition in brackets) and ``work_titles_extra`` of sanad_terms.json, as ``_work_key``."""
    global _WORKS
    if _WORKS is None:
        out = {_work_key(x) for x in sanad_parse._DATA["work_titles_extra"]}
        try:
            for b in json.load(open(config.BOOKS_META, encoding="utf-8")).values():
                t = re.sub(r"\([^)]*\)", " ", b.get("title") or "")
                if len(t.split()) >= 1:
                    out.add(_work_key(t))
        except OSError:
            pass
        out.discard("")
        _WORKS = out
    return _WORKS


_BOOK_OF_HIS_NAME = {"سليم بن قيس", "سليم بن قيس الهلالي", norm("سليم بن قيس"), norm("سليم بن قيس الهلالي")}      # (his book goes by his name; in an isnad it is he)


def not_a_narrator(core: str) -> Optional[str]:
    """Why a place that reads as ``core`` is no narrator but a sentence or a quoted work: ``wording`` (it begins with a verb or a word of
    commentary: «دخلت على أبي عبد الله», «يدل على», «أخرج البخاري») or ``work`` (it is the title of a book). None for a name."""
    toks = norm(core).split()
    while toks and toks[0] in ("و", "ف"):
        toks = toks[1:]
    if not toks:
        return None
    if any(t.isdigit() or "/" in t for t in toks):
        return "reference"                                    # «4231/350/3»: the place of a hadith in a book, no name
    if " ".join(toks) in JUNK_PHRASES:
        return "wording"
    ts = [t[1:] if t[0] in "وف" and len(t) > 3 and t[1:] in BOOKISH else t for t in toks]
    if toks[0] in ("في", "فی", "ب") and len(toks) > 1:
        ts = ts[1:]
    if ts and all(t in BOOKISH or t in ("عنه", "فی", "في", "من", "و", "ف") for t in ts) and any(t in BOOKISH for t in ts):
        return "work"                                          # «والتهذيب», «في الكافي», «الكافي عنه»: the books a Bihar-style note cites
    if all(t in NUMBER_WORDS or t in ORDINAL_WORDS or (t[0] in "وب" and t[1:] in NUMBER_WORDS) or _place_name(t) for t in toks) and any(
            t in NUMBER_WORDS or t in ORDINAL_WORDS or (t[0] in "وب" and t[1:] in NUMBER_WORDS) for t in toks):
        return "date"                                          # «مائتين», «ثلاثمائة», «الرابع»
    if len(toks) == 1 and _place_name(toks[0]):
        return "place"                                         # «بنيسابور», «باصفهان»
    if len(toks) == 1 and (toks[0] in SIGLA or len(toks[0]) == 1):
        return "siglum"                                       # «ك، [إكمال الدين]»: the source Bihar cites
    if len(toks) == 1 and toks[0] in JUNK_SINGLE:
        return "wording"
    if toks[0] in WORDING_START and not (toks[0] == "قد" and len(toks) > 3):
        return "wording"
    if toks[0][0] in "وف" and len(toks[0]) > 3 and toks[0][1:] in WORDING_START:
        return "wording"
    wk = _work_key(core)
    if wk in work_titles() and wk not in _BOOK_OF_HIS_NAME and not (len(wk.split()) == 1 and names.vocab().get(names.written_key(wk), 0) >= 20) and not (
            wk.split()[1:2] in (["بن"], ["ابن"]) and names.is_written(names.written_key(wk))):
        return "work"                                         # (a one-word title that is also a name, «کامل», is a name; so is «زيد بن علي», whose Musnad goes by his name)
    return None


SENTENCE_WORDS = frozenset(norm(w) for w in "من في الي ان لا ما هذا هذه قال قلت فقال ثم او كان كانت انه انها له لها به بها هو هي ذلك الذي التي حتي اذا لم لن قد كل مع".split())
NAME_LEADS = frozenset(norm(w) for w in "ابو ابي ابا ام عبد".split())


def _sentence_like(core: str) -> bool:
    """Three words or more, no «بن», a function word of the language («من», «في», «لم», «قد» …) and no candidate: a sentence of commentary or of the text,
    not a name (3,764 open places on v02; the 45 read by hand were all sentences). A name led by a kunya («ابو هريرة مثل ذلك ولم») is left."""
    t = (core or "").split()
    return len(t) >= 3 and t[0] not in NAME_LEADS and not {"بن", "ابن", "بنت"} & set(t) and any(w in SENTENCE_WORDS for w in t)


def attach_candidates(chains: List[dict], tradition_of: Dict[str, str]) -> None:
    """Fill ``cands`` of every element; exact ones get a single certain candidate."""
    for ch in chains:
        trad = tradition_of.get(ch["wid"]) or ("sunni" if ch["source"] == "kg" else "shia")
        for e in ch["elems"]:
            if e["exact"]:
                e["cands"] = [dict(id=e["exact"], label=e["name"], score=9.0, cov=1.0, exact=True)]
            elif e.get("abbrev"):
                e["cands"] = []                             # «القميان»: said by the book itself (_spell_out)
            elif e["kind"] == "anon":
                e["cands"] = []
            elif e.get("amb"):
                idx = noor_index()["ravis"]
                e["cands"] = [dict(id=i, label=idx[int(i.split(":")[1])]["name"], score=1.0, cov=1.0, n=idx[int(i.split(":")[1])]["n"])
                              for i in e["amb"]]
            elif e["kind"] == "relative":
                e["cands"] = []                             # derived from the narrator before it (_derive_relatives)
            elif e["kind"] == "collector":
                _collector(e, trad)
            else:
                core = _clean(e)
                why = not_a_narrator(core or e["name"]) or ("reference" if not core and re.search(r"\d", e["name"]) else None) \
                    or ("wording" if not core else None)                     # (nothing but isnad words was left: «وانا اسمع», «عنه باسناده»)
                core0 = e.get("clean0")
                if not why and core0 and len(names.written_key(core).split()) < 3:
                    # «ياقوت لا يدخلها إلا نبي» cut to «ياقوت»: the head of a sentence is no narrator, unless it is a full name
                    # («حميد بن مسلم كنت معهم …»). What the uncut words were (as before identify 42), the place is.
                    why = not_a_narrator(core0) or ("wording" if not match(core0, trad, e["imam_hint"], e.get("death"))
                                                    and (names.fragment(core0) or _sentence_like(core0)) else None)
                    if why:
                        e["clean"] = core0                 # … and is keyed by them, as before (no rule knows the head as a name)
                        e.pop("k0", None)
                if why:
                    e["cands"] = []
                    e["frag"] = why                       # a sentence of commentary or a quoted work, no narrator
                    continue
                e["cands"] = match(core, trad, e["imam_hint"], e.get("death")) if core else []
                _form_cands(e, core, trad)
                if not e["cands"] and names.fragment(core or e["name"]):
                    e["frag"] = True                      # no narrator's name looks like this: a sentence of commentary, matn glued to the isnad
                elif not e["cands"] and _sentence_like(core):
                    e["frag"] = "wording"
        _derive_relatives(ch)
        for e in ch["elems"]:
            _hai_candidate(e)
        _add_context(ch)


_AFTER_AND = {names.written_key(x) for x in ("عارم", "فاروق", "عطا", "فاطمة", "الكليني", "العياشي", "مندل", "حوثرة")}      # («وعارم», «وفاروق» also stand glued in the databases' own names: by the count they look like words)


def _glued_conj(vocab: dict, t: str) -> bool:
    """«ومحمد»: a «و» glued to the next name. The word without it is far more common in the databases' names than the glued word is («ومحمد» 2376,
    «محمد» 103888), or it opens an unnamed group («وعدة من أصحابنا»); a name that begins with «و» («وهب», «وكيع») has no such stem."""
    stem = names.written_key(t[1:])
    n_stem, n_word = vocab.get(stem, 0), vocab.get(t, 0)
    return (n_stem >= 20 and n_stem >= 10 * n_word) or stem in _AFTER_AND or stem in ("عده", "عدة", "جماعه", "رجل", "رجال", "بعض")


def _split_abd(toks: List[str]) -> List[str]:
    """«عبدالله بن عباس» → «عبد الله بن عباس»: the databases write the servant-of names in two words, isnads often in one («عبدالرحمن»)."""
    out: List[str] = []
    for t in toks:
        if len(t) > 6 and t.startswith("عبدال"):
            out += ["عبد", t[3:]]
        elif t in ("امیرالمومنین", "اميرالمؤمنين", "امیرالمؤمنین"):
            out += ["امیر", "المومنین"]
        else:
            out.append(t)
    return out


_AN = norm("ان")
_MID_TRANSMIT = (sanad_parse.TRANSMIT | sanad_parse._PROCLITIC | {norm(x) for x in ("حدثناه", "اخبرناه", "فحدثناه", "وحدثناه", "واخبرناه", "حدثتنا", "ثني", "انشدنا", "قثنا", "ارنا", "فاخبرنا")}) - {norm("عن")}


def clean_parts(name: str, wide: bool = True) -> List[str]:
    """The names a reading holds, cleaned of the isnad words glued to it («قلت لابی عبد الله», «نبا عمرو بن خالد», «… انه»): split at
    a «و» (also glued to the next name, «وزکریا», when the word is no name but what follows it is one). [] when nothing is left.
    ``wide=False``: without the cut at the verbs and particles of ``cut_after_wide`` (what the place was read as before identify 42)."""
    core = sanad_parse.strip_nonname(name, wide)["core"]
    v = names.vocab()
    parts: List[List[str]] = [[]]
    for t in core.split():
        if t == "و" or (parts[-1] and (t == _AN or t in _MID_TRANSMIT)):                  # «عروة بن الزبير ان عايشه», «مالك واخبرنا أحمد بن محمد»: two narrators
            parts.append([])
            if t != "و":
                parts[-1].append("")                                   # (marks the part as one that follows a word of the isnad: cleaned below)
        elif t == _AN:
            continue
        elif t in _MID_TRANSMIT and not parts[-1]:
            continue
        elif v and t[0] == "و" and len(t) > 3 and parts[-1] and _glued_conj(v, t):
            parts.append([t[1:]])
        elif wide and v and t[0] == "و" and len(t) > 3 and parts == [[]] and _glued_conj(v, t):
            parts[-1].append(t[1:])                                    # «وعمار بن سعد» at the head of a place: the «و» of a list
        else:
            parts[-1].append(t)
    if v and parts and parts[0]:
        t0 = parts[0][0]
        rest = names.written_key(t0[1:]) if len(t0) > 3 and t0[0] == "ل" else ""
        if rest and v.get(names.written_key(t0), 0) * 20 < v.get(rest, 0) and v.get(rest, 0) >= 20:
            parts[0][0] = t0[1:]                    # «لسعد بن عبد الله»: the lam of «for» is no part of the name (as a glued «و»)
    for j, p in enumerate(parts):
        if p and p[0] == "":
            p.pop(0)
            if j:
                rest = sanad_parse.strip_nonname(" ".join(p))["core"].split()
                p[:] = [] if all(x in sanad_parse.RELATIVES or x in NOMINATIVE or x in sanad_parse.NON_NAME for x in rest) else rest
    parts = [p for p in parts if p]
    for p in parts:
        while len(p) > 2 and _place_name(p[-1]):
            p.pop()                                                # «… المفيد بجرجرايا»: where he was is no part of the name
    out = [" ".join(_split_abd(_ibn_link(p) if wide else p)) for p in parts if p]
    return [p for p in out if not sanad_parse.not_a_name(p)] or out[:1]


_NO_NAME_BEFORE_IBN = frozenset(norm(x) for x in ("و ابو ابي ابا ام اخي اخو اخ اخت مولى مولي عم خال جد صاحب غلام ابن بن بنت امرأة امراة زوج ختن صهر والد وصي كاتب جار "
                                                  "خادم ربيب سبط حفيد وراق رضيع عن").split())
_KIN_AFTER_IBN = frozenset(norm(x) for x in "بنت اخت اخي اخ عم ام امرأة امراة".split())        # «ابن بنت إلياس», «ابن أخي الزهري»: no father's name
_WIDE_ONLY = (sanad_parse.CUT_WIDE - sanad_parse.CUT_AFTER) | sanad_parse.EXPLAIN | sanad_parse.LEAD_WIDE


def _ibn_link(p: List[str]) -> List[str]:
    """«سعيد ابن المسيب» is «سعيد بن المسيب»: the first link of a name written with its alif (the print's line began there, or the
    editor's habit); the names are counted under the usual spelling. Not the «ابن» after a father («محمد بن علي ابن الحنفية»: whose son
    by another line), and not a name the databases' own isnads write so and not the usual way."""
    i = next((i for i in range(1, len(p) - 1) if p[i] in ("بن", "ابن")), None)
    if i is None or p[i] != "ابن" or p[0] in ("ابن", "بن") or p[i - 1] in _NO_NAME_BEFORE_IBN or p[i + 1] in _KIN_AFTER_IBN:
        return p                                                       # («ابن أخي ابن شهاب», «أسلم مولى ابن الحنفية»: no name before it)
    q = p[:i] + ["بن"] + p[i + 1:]
    if names.is_written(names.written_key(" ".join(p))) and not names.is_written(names.written_key(" ".join(q))):
        return p
    return q


def _clean(e: dict) -> str:
    """The name to look up for a place: the first of its cleaned parts (``e["clean"]``; the other names of a place that holds several
    are in ``e["parts"]``: the chain editor splits them)."""
    parts = clean_parts(e["name"])
    core = parts[0] if parts else ""
    if core and core != " ".join(norm(e["name"]).split()):
        e["clean"] = core
    if len(parts) > 1:
        e["parts"] = parts
    nt = norm(e["name"]).split()
    if _WIDE_ONLY & set(nt) or "ابن" in nt[1:] or (nt and nt[0][:1] == "و"):       # what the place was before the wide cut, for the hand rules written on it
        old = clean_parts(e["name"], wide=False)                     # and for a sentence the cut would turn into a name (attach_candidates)
        if old and old[0] != core:
            e["clean0"], e["k0"] = old[0], names.written_key(old[0])
    return core


def _form_cands(e: dict, core: str, trad: str) -> None:
    """Persons the name has been written for in the databases' isnads, when the name matching found no one close: «الثوري», «الشيباني»
    are nobody's *name*, but isnads write them for one person (at least 3 hadiths). They are ``low`` candidates, never a default."""
    if not core or any(c.get("cov", 0) >= 0.72 for c in e["cands"]) or not names.available():
        return
    k = names.written_key(core)
    have = {c["id"] for c in e["cands"]}
    for db in (("noor", "kg") if trad != "sunni" else ("kg", "noor")):
        for pid, n in names.persons_written(db, k, 3):
            cid = f"{db}:{pid}"
            if n >= 3 and cid not in have:
                have.add(cid)
                e["cands"].append(dict(id=cid, label=_label(cid), cov=0.5, score=round(0.5 + 0.03 * math.log10(1 + n), 3), n=n, form=True,
                                       reason=f"«{core}» در {n} حدیث برای او نوشته شده"))
    e["cands"].sort(key=lambda d: -d["score"])
    e["cands"] = e["cands"][:10]


def _collector(e: dict, trad: str) -> None:
    """The book's author. When ``icm.authors`` is sure who he is (name and death year agree with exactly one person, or a person read
    it so by hand) he is exact; a hand link marked ``unsure`` is the middle level (``author_unsure``); otherwise the name-matched
    candidates stay, except persons whose recorded death is years from the book author's."""
    hand = AUTHOR_HAND.get(names.written_key(e["name"] or ""))
    if hand:                            # the author places the catalogue check leaves open, read by hand (data/author_hand.json)
        e["cands"] = []
        if hand.get("id"):
            e["auto"] = dict(id=hand["id"], rule="author_hand", n=1, tot=1, src="author_hand", prec=AUTHOR_UNSURE_PREC)
            _auto_candidate(e)
        elif hand.get("group"):
            e["nobody"] = "author_group"
        elif hand.get("wording"):
            e["frag"] = "wording"
        return
    got = authors.lookup(e["raw"], e.get("death")) or authors.lookup(e["name"], e.get("death"))
    if got and got.get("unsure"):       # linked by hand by a reader who was not sure: the middle level (used, and waiting for approval)
        ids = sorted(got["ids"], key=lambda i: not i.startswith("noor:" if trad == "shia" else "kg:"))
        e["cands"] = [c for c in match(e["name"], trad, False, e.get("death"), True) if not authors.contradicts(c["id"], e.get("death"))]
        e["auto"] = dict(id=ids[0], rule="author_unsure", n=1, tot=1, src="author_unsure", prec=AUTHOR_UNSURE_PREC)
        _auto_candidate(e)
        return
    if got:
        ids = sorted(got["ids"], key=lambda i: not i.startswith("noor:" if trad == "shia" else "kg:"))      # his own tradition's database first
        e["exact"] = ids[0]
        e["cands"] = [dict(id=i, label=_label(i), score=9.0, cov=1.0, exact=True, author=got["by"]) for i in ids[:1]]
        return
    cs = match(e["name"], trad, False, e.get("death"), True)
    e["cands"] = [c for c in cs if not authors.contradicts(c["id"], e.get("death"))]
    nm = authors.name_link(e["raw"], e.get("death")) or authors.name_link(e["name"], e.get("death"))
    wd = None if nm else (authors.words_link(e["raw"], e.get("death")) or authors.words_link(e["name"], e.get("death")))
    if nm or wd:
        e["sugg"] = dict(id=nm or wd, rule="author_name" if nm else "author_words", src="authors", prec=AUTHOR_NAME_PREC if nm else AUTHOR_WORDS_PREC)
        _sugg_candidate(e)


def _label(pid: str) -> str:
    kind, _, raw = pid.partition(":")
    if kind == "wiki":                                  # a person made in the narrator wiki (no database holds him)
        try:
            from narwiki import lookup
            return (lookup.wiki_people([pid]).get(pid) or {}).get("name") or pid
        except Exception:
            return pid
    if kind == "noor":
        r = noor_index()["ravis"].get(int(raw))
        return r["name"] if r else pid
    r = corpus.conn("kg").execute("select name from rawis where id=?", (int(raw),)).fetchone()
    return r["name"] if r else pid


HAI_FA = {"ctx3": "با همان راوی پیش و پس از آن", "ctx_prev": "با همان راوی پیش از آن", "ctx_next": "با همان راوی پس از آن"}


def _hai_candidate(e: dict) -> None:
    """The Noor narrator a hadith.ai mention is tied to (``e['hai']``): Noor's own slot of the same record is
    exact; a context suggestion (``icm.build.hadithai``: the name with the same neighbours is this person in
    every one of at least 2-3 linked Noor isnads) is put first among the candidates, never made exact."""
    m = e.get("hai")
    if not m or e.get("exact"):
        return
    idx = noor_index()["ravis"]
    if m.get("link") == "noor_slot" and m.get("ravi_id") in idx:
        e["exact"] = f"noor:{m['ravi_id']}"
        e["cands"] = [dict(id=e["exact"], label=idx[m["ravi_id"]]["name"], score=9.0, cov=1.0, exact=True)]
        return
    rid = m.get("sugg_ravi")
    if rid not in idx:
        return
    cid, r = f"noor:{rid}", idx[rid]
    reason = f"«{e['raw'] or e['name']}» {HAI_FA.get(m['sugg'], '')} در {m['sugg_n']} سند پیوندخورده‌ی نور همیشه همین راوی است"
    top = max((c["score"] for c in e["cands"] if c["id"] != cid), default=0.0)
    c = next((c for c in e["cands"] if c["id"] == cid), None)
    if c is None:
        c = dict(id=cid, label=r["name"], cov=round(max([_cov(name_tokens(e["name"]), r["toks"])] + [_cov(name_tokens(e["name"]), a) for a in r["alts"]]), 3),
                 n=r["n"], mazhab=r["mazhab"], grade=r["grade"], score=0.0)
        e["cands"].append(c)
    c["reason"] = (c["reason"] + "؛ " + reason) if c.get("reason") else reason
    if any(x.get("derived") and x["id"] != cid for x in e["cands"]):
        return                                         # a relative already derived from a certain narrator stays first
    c.update(hai=m["sugg"], hai_n=m["sugg_n"], score=round(max(c["score"], top + 0.2), 3))
    e["cands"].sort(key=lambda d: -d["score"])


# ---------------------------------------------------------------------------
# the middle level: a person used automatically, to be approved by the user (``e["auto"]``)
# ---------------------------------------------------------------------------
AUTO_SRC_FA = dict(family="در سندی دیگر از همین پروژه، همین نام کنار همین همسایه‌ها این راوی است",
                   twin="همین حدیث در منبعی که راویانش پیوند خورده، با همین نام‌ها در همین ترتیب")
AUTO_RULE_FA = dict(ctx3="همین نام با همان راوی پیش و پس از آن", prev="همین نام با همان راوی پیش از آن", next="همین نام با همان راوی پس از آن",
                    name="این نام همیشه همین راوی است", pprev="پس از راوی شناخته‌شده‌ی پیشین", pnext="پیش از راوی شناخته‌شده‌ی پسین",
                    name_adj="تقریباً همیشه همین راوی است (در هر دسته از کتاب‌ها) و در سندهای پایگاه کنار همسایه‌های این سند آمده")
AUTO_SRC_FA["twin_fuzzy"] = "همین حدیث در منبعی دیگر از همین پروژه که راویانش پیوند خورده: نام‌های هم‌خوان (کوتاه‌شده) به همان ترتیب، کنار جایی دیگر که هم‌خوان است"
AUTO_SRC_FA["imams"] = "پدرِ امام، از جدول امامان"
AUTO_SRC_FA["author_unsure"] = ("گردآورنده‌ی کتاب با دست به این شخص رسانده شده، ولی با تردید: نام در فهرست کتاب‌ها کوتاه است یا سال وفاتش با پایگاه "
                                "نمی‌خواند یا پایگاه سال وفات ندارد (data/author_overrides.json، «unsure»)")
AUTO_SRC_FA["father"] = "پدرِ راوی پیشین: نامِ پدر در نام او و بیشترین بار استادِ او در سندهای پایگاه (با فاصله‌ی روشن از نامزد بعدی)"
try:
    AUTHOR_HAND: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "author_hand.json"), encoding="utf-8"))["authors"]
except (FileNotFoundError, KeyError, ValueError):
    AUTHOR_HAND = {}
AUTO_SRC_FA["author_hand"] = ("گردآورنده‌ای که فهرستِ کتاب‌ها می‌نویسد با دست خوانده شده است (data/author_hand.json): امامی که کتاب به نامِ او یا منسوب به اوست، "
                              "یا نویسنده‌ای که با نامِ کوتاه آمده")
AUTHOR_UNSURE_PREC = 0.9            # not measured: a hand link the reader marked as not sure (data/author_overrides.json «unsure»)
AUTHOR_WORDS_PREC = 0.94            # measured 107 of 113 (94.7%) with the death years ignored: with them it is better, this is the lower bound
AUTHOR_NAME_PREC = 0.97             # measured: name only (death years ignored) gave the same person as name + death year in 110 of 110 authors (95% lower bound 97%)
SUGG_FA = dict(author_words="همه‌ی واژه‌های نامِ گردآورنده در نامِ این شخص هست و سال وفاتش در پایگاه با کتاب سه سال فرق ندارد یا ثبت نشده؛ او تنها کسی است که می‌خواند",
               author_name="نامِ گردآورنده با آغازِ نامِ این شخص می‌خواند و او در پایگاه سال وفات ندارد (بررسی وفات ممکن نبود)",
               father_of_prev="پدرِ راوی پیشین: نامِ پدر در نام او و بیشترین بار استادِ او در سندهای پایگاه",
               name_major="«{name}» در {n} از {tot} حدیثِ پایگاه این راوی است (در هر دسته از کتاب‌ها)",
               adj="از میان نامزدهای این نام، بیشترین هم‌نشینی با راویان پیش و پس از آن در سندهای پایگاه و بیشترین نوشته‌شدن این نام برای او",
               adj_one="تنها نامزدی که در سندهای پایگاه کنار هر دو همسایه‌ی این جا آمده")
TRUSTED_NEIGHBOUR = ("family", "twin", "ctx3", "author", "table")             # an automatic link that may vouch for its neighbour's pprev / pnext


def _written(e: dict) -> str:
    if e.get("frag") and e.get("clean0"):                         # a sentence kept as wording under its uncut words is keyed by them
        return names.written_key(e["clean0"])
    raw = e.get("raw") or e["name"]
    parts = clean_parts(raw)
    return names.written_key(parts[0] if parts else raw)


def is_place(e: dict, book=None) -> bool:
    """A place of a chain the rules read as a name. Wording is not («قال», a lone «القمي» or «العالم»), unless what is left after the
    isnad's words is a name («وقال رسول الله»: the Prophet), or a hand rule reads the word as a person in this book (``manual_names.json``:
    a place rule of the book, or a name that holds in it)."""
    if not sanad_parse.not_a_name(e["name"]):
        return True
    parts = clean_parts(e.get("raw") or e["name"])
    if parts and parts[0] != (e.get("raw") or e["name"]) and len(parts[0].split()) >= 2 and not sanad_parse.not_a_name(parts[0]):
        return True
    k = _written(e)
    if any(book in r.get("books", ()) for r in MANUAL_PLACES.get(k, ())):
        return True
    v = MANUAL_NAMES.get(k)
    return bool(v) and (not isinstance(v, dict) or "books" not in v or book in v["books"])


def _auto_places(ch: dict, kgw: Optional[dict] = None, book=None) -> Tuple[List[dict], List[str]]:
    """The places of a chain that stand for names (not the collector, not isnad wording) and their written keys.
    A KG chain names its narrators by the database's name; the words the hadith wrote come from ``names.kg_written``.
    A word the lists drop when it stands alone («القمي» is a cited book in most books) stays a place in a book whose hand rules
    (``manual_names.json`` «places») read it as a person."""
    places, ks, used = [], [], {}
    for e in ch["elems"]:
        if e.get("role") == "collector" or e["kind"] == "collector":
            continue
        if not is_place(e, book):
            continue
        k = None
        ex = e.get("exact") or ""
        if kgw and ex.startswith("kg:"):
            rid = int(ex[3:])
            got = kgw.get(rid) or []
            j = used.get(rid, 0)
            used[rid] = j + 1
            k = got[j] if j < len(got) else (got[-1] if got else None)
        places.append(e)
        ks.append(k or _written(e))
    return places, ks


def _family_keys(k: str, p: str, n: str, book) -> tuple:
    """The keys a place is looked up by: with both neighbours, with the one before, with the one after. A key that leans on nothing but
    the chain's end («علي» as a chain's first name) holds inside its book only: across the books of a slice of the corpus it was right
    84-89% of the time (leave-one-hadith-out on the settled places), against 97-99.9% for the other keys."""
    return (("3", k, p, n) + ((book,) if p == "^" and n == "$" else ()),
            ("p", k, p) + ((book,) if p == "^" else ()),
            ("n", k, n) + ((book,) if n == "$" else ()))


def _family_index(rows) -> dict:
    """(written name, neighbours) -> {person: n} over the places of this project the databases already settled. ``rows``: (places,
    written keys, book of the chain)."""
    idx: Dict[tuple, Dict[str, int]] = defaultdict(dict)
    for places, ks, *book in rows:
        for i, e in enumerate(places):
            ex = e.get("exact")
            if not ex or e["kind"] == "anon":
                continue
            p, n = (ks[i - 1] if i else "^"), (ks[i + 1] if i + 1 < len(ks) else "$")
            for key in _family_keys(ks[i], p, n, book[0] if book else None):
                idx[key][ex] = idx[key].get(ex, 0) + 1
    return idx


def _family(idx: dict, k: str, p: str, n: str, book=None) -> Optional[dict]:
    one = lambda key: next(iter(idx[key])) if key in idx and len(idx[key]) == 1 else (False if key in idx else None)
    k3, kp, kn = _family_keys(k, p, n, book)
    a = one(k3)
    if a:
        return dict(id=a, rule="family", n=idx[k3][a], tot=idx[k3][a], src="family", ev=dict(by="name, the name before and the name after", key=list(k3[1:4])))
    b, c = one(kp), one(kn)
    if b is False or c is False or (b and c and b != c):
        return None
    got = b or c
    key = kp if b else kn
    return dict(id=got, rule="family", n=idx[key][got], tot=idx[key][got], src="family",
                ev=dict(by="name and the name before" if b else "name and the name after", key=list(key[1:3]))) if got else None


def _fuzzy_twins(ch: dict, places: List[dict], ks: List[str], rows, need: int = 3, debug: Optional[dict] = None,
                 src: Optional[dict] = None) -> Dict[int, set]:
    """place index -> {ids} the same hadith in another chain of the project that carries ids says for it, when the names are only
    *compatible*: the Wafi's «علي عن أبيه و محمد عن أحمد و العدة عن سهل» against the Kafi's chains «علي بن إبراهيم عن أبيه», «محمد بن يحيى عن
    أحمد بن محمد», «عدة من أصحابنا عن سهل بن زياد». The two are put in order (longest common subsequence): a pair matches when the
    written names are the same, or when the other chain's person is one of the place's own candidates (the name matching found him),
    or when both are unnamed groups. A chain counts only when at least ``need`` places match, two of them by the same written name,
    and at least half of this chain's named places. A place with two different persons from different chains gets none."""
    out: Dict[int, set] = defaultdict(set)
    named = [i for i, e in enumerate(places) if e["kind"] in ("name", "relative")]
    if len(named) < need:
        return {}
    cand = [{c["id"] for c in e.get("cands") or []} for e in places]
    for och, orec, oplaces, oks in rows:
        if och is ch or och["wid"] == ch["wid"] or not any(e.get("exact") for e in oplaces):
            continue
        n, m = len(places), len(oplaces)
        score = [[0] * (m + 1) for _ in range(n + 1)]
        how = [[None] * (m + 1) for _ in range(n + 1)]
        for i in range(n):
            for j in range(m):
                w = 0
                if ks[i] and ks[i] == oks[j]:
                    w = 2
                elif oplaces[j].get("exact") and oplaces[j]["exact"] in cand[i]:
                    w = 1
                elif places[i]["kind"] == "anon" and oplaces[j]["kind"] == "anon":
                    w = 1
                best, h = score[i][j + 1], "up"
                if score[i + 1][j] > best:
                    best, h = score[i + 1][j], "left"
                if w and score[i][j] + w > best:
                    best, h = score[i][j] + w, "diag"
                score[i + 1][j + 1], how[i + 1][j + 1] = best, h
        pairs, i, j = [], n, m
        while i and j:
            h = how[i][j]
            if h == "diag":
                pairs.append((i - 1, j - 1))
                i, j = i - 1, j - 1
            elif h == "up":
                i -= 1
            else:
                j -= 1
        same = sum(1 for a, b in pairs if ks[a] and ks[a] == oks[b])
        if len(pairs) < need or same < 2 or sum(1 for a, _ in pairs if a in named) * 2 < len(named):
            continue
        pset = set(pairs)
        for a, b in pairs:
            if oplaces[b].get("exact"):
                nb = [(a + d, b + d) for d in (-1, 1) if (a + d, b + d) in pset]
                if debug is not None:
                    debug.setdefault(a, []).append((len(pairs), same, bool(ks[a] and ks[a] == oks[b]), len(named),
                                                   len(nb), sum(1 for x, y in nb if ks[x] and ks[x] == oks[y])))
                if ks[a] in GENERIC_FIRST or places[a]["kind"] == "relative" or relative_word(places[a]["name"]):
                    continue                               # «ابو», «ابيه»: not a name of one person
                if ks[a] and ks[a] == oks[b] or nb:             # a loose match stands only next to another match (alone it is right in 62%, with one in 98%)
                    out[a].add(oplaces[b]["exact"])
                    if src is not None:
                        src.setdefault(a, set()).add(och["wid"])
    return out


def _twin_rows(rec: Optional[dict], limit: int = 8) -> list:
    """The isnads of the hadiths that are the same text and carry ids, as chains for ``_fuzzy_twins``: Noor's (the matched hadiths of the v02
    consensus sets, and the twins ``twins.sqlite`` found by the opening words) and the KG's tagged ones (their written names from the names file)."""
    if not rec or rec.get("corpus") not in ("v02", "kg"):
        return []
    from . import relations, twins
    corp, hid = rec["corpus"], int(rec["hid"])
    noor_ids: List[int] = []
    kg_ids: List[int] = []
    if corp == "v02":
        for t in sorted(relations.consensus_set(hid)):
            nid = _noor_twin(t)
            if nid is not None:
                noor_ids.append(nid)
    for db, tid in twins.of(corp, hid):
        if db == "noor" and tid not in noor_ids:
            noor_ids.append(tid)
        elif db == "kg" and not (corp == "kg" and tid == hid):
            kg_ids.append(tid)
    rows, done = [], 0
    c = _nconn()
    try:
        for nid in noor_ids:
            if done >= limit:
                break
            chains: Dict[int, list] = defaultdict(list)
            for r in c.execute("select sanad_idx, title, ravi_id, type from slot where hadith_id=? order by sanad_idx, pos", (nid,)):
                if r["type"] != 4 and r["ravi_id"] != PROPHET_ID:
                    chains[r["sanad_idx"]].append(r)
            if not chains:
                continue
            done += 1
            for idx, sl in chains.items():
                places = [dict(name=r["title"] or "", kind="anon" if sanad_parse.is_anon(r["title"] or "") else "name",
                               exact=f"noor:{r['ravi_id']}" if r["ravi_id"] else None, cands=[]) for r in sl]
                rows.append((dict(wid=f"twin:noor{nid}#{idx}"), None, places, [names.written_key(p["name"]) for p in places]))
    finally:
        c.close()
    for kid in kg_ids[:max(0, limit - done)]:
        ch = names.kg_chain(kid)
        if len(ch) >= 2:
            places = [dict(name=k, kind="name", exact=f"kg:{rid}" if rid else None, cands=[]) for k, rid in ch]
            rows.append((dict(wid=f"twin:kg{kid}"), None, places, [k for k, _ in ch]))
    return rows


def _noor_twin(hid: int) -> Optional[int]:
    o = config.NOOR_OFFSET
    return hid - o if o <= hid < o + 100_000_000 else hid if hid < 600_000_000 else None


def _twins(rec: dict, ks: List[str], limit: int = 8, src: Optional[dict] = None) -> Dict[int, set]:
    """place index -> {noor ids} the same hadith in another v02 book says for it: the other book's Noor isnad (linked by Noor), aligned
    with this chain's written names in order."""
    if rec.get("corpus") != "v02":
        return {}
    from . import relations
    from difflib import SequenceMatcher
    out: Dict[int, set] = defaultdict(set)
    c = _nconn()
    try:
        done = 0
        for t in sorted(relations.consensus_set(int(rec["hid"]))):
            nid = _noor_twin(t)
            if nid is None or done >= limit:
                continue
            chains: Dict[int, list] = defaultdict(list)
            for r in c.execute("select sanad_idx, title, ravi_id, type from slot where hadith_id=? order by sanad_idx, pos", (nid,)):
                if r["type"] != 4 and r["ravi_id"] != PROPHET_ID:
                    chains[r["sanad_idx"]].append((names.written_key(r["title"] or ""), r["ravi_id"]))
            if not chains:
                continue
            done += 1
            for sl in chains.values():
                blocks = [b for b in SequenceMatcher(None, ks, [x[0] for x in sl], autojunk=False).get_matching_blocks() if b.size]
                if sum(b.size for b in blocks) < min(2, len(ks)):
                    continue                                   # another isnad of the hadith, or another hadith
                for b in blocks:
                    for d in range(b.size):
                        if sl[b.b + d][1]:
                            out[b.a + d].add(f"noor:{sl[b.b + d][1]}")
                            if src is not None:
                                src.setdefault(b.a + d, set()).add(f"noor hadith {nid}")
    finally:
        c.close()
    return out


def _ibn(k: Optional[str]) -> Optional[str]:
    """«بن لهيعه» -> «ابن لهيعه»; «بن محمد بن علي», the rest of a name cut in two, stays."""
    return "ا" + k if k and k.startswith("بن ") and " بن " not in k[3:] else k


def auto_links(chains: List[dict], trad: Dict[str, str], wits: Sequence[dict], twins: bool = True) -> int:
    """Give every place the databases did not settle a person from what the chains that carry ids say (the middle level of certainty):
    the project's own settled chains (``family``), the same hadith in a book with linked isnads (``twin``), and the written name in
    company (``icm.names``: Noor's slots and the KG's tagged isnads, measured leave-book-out). ``e["auto"] = {id, rule, n, tot, src, prec}``
    and the person is put first among the place's candidates. Two sources that disagree give nothing. Returns the number of links."""
    recs = {w["wid"]: w for w in wits}
    kgw_of: Dict[str, dict] = {}
    rows = []
    for ch in chains:
        rec = recs.get(ch["wid"])
        kgw = None
        if ch["source"] == "kg" and rec is not None:
            kgw = kgw_of.get(ch["wid"])
            if kgw is None:
                kgw = kgw_of[ch["wid"]] = names.kg_written(rec["hid"])
        rows.append((ch, rec) + _auto_places(ch, kgw, (rec or {}).get("book")))
    wk = names.wiki()
    for ch, rec, places, ks in rows:                           # what the narrator wiki approved for a written name is as sure as the databases
        for e, k in zip(places, ks):
            i = wk["approved"].get(k)
            if i and not e.get("exact") and e["kind"] == "name":
                e["exact"], e["by"] = i, "wiki"
                e["cands"] = [dict(id=i, label=_label(i), score=9.0, cov=1.0, exact=True, tier="exact", reason="تأییدشده در ویکی راویان")]
    n_auto = _stated_names(rows) + _said_here(rows) + _gpt_places(rows) + _site_links(rows) + _sister_links(rows, wk) + _author_again(rows) + _school_imams(rows) + _manual_names(rows)
    for _, _, _, ks in rows:                                  # «عن بن لهيعة»: many editions write «بن» for «ابن»; the hand data above know both, the counts only the second
        ks[:] = [_ibn(k) for k in ks]
    fam = _family_index([(pl, ks, (rec or {}).get("book")) for _, rec, pl, ks in rows])
    gs = {db: (names._getter(db), names.cfg(db)) for db in ("noor", "kg")} if names.available() else {}
    todo = lambda e: not e.get("exact") and e["kind"] == "name" and not e.get("auto")

    def known(e: Optional[dict], db: str) -> Optional[int]:
        """The database id of a neighbour the chain knows for sure enough to vouch for a place next to it."""
        if e is None:
            return None
        a = e.get("auto")
        i = e.get("exact") or (a["id"] if a and (a["src"] in ("family", "twin", "author", "table") or a["rule"] == "ctx3") else None)
        return int(i.split(":")[1]) if i and i.startswith(db + ":") and i.split(":")[1].isdigit() else None
    skip = set()                                              # places whose sources disagreed
    for rounds in range(2):                                   # the second round knows the persons the first one found next to a place
        for ch, rec, places, ks in rows:
            tw, tw_src, fz_src = None, {}, {}
            fz = _fuzzy_twins(ch, places, ks, rows + (_twin_rows(rec) if twins and rec is not None and any(todo(e) for e in places) else []),
                              src=fz_src) if rounds == 0 else {}
            for i, e in enumerate(places):
                if not todo(e) or id(e) in skip:
                    continue
                p, n = (ks[i - 1] if i else "^"), (ks[i + 1] if i + 1 < len(ks) else "$")
                f = _family(fam, ks[i], p, n, (rec or {}).get("book")) if rounds == 0 else None
                t = None
                if rounds == 0 and rec is not None and twins:
                    tw = _twins(rec, ks, src=tw_src) if tw is None else tw
                    ids = tw.get(i) or set()
                    t = dict(id=next(iter(ids)), rule="twin", n=1, tot=1, src="twin", ev=dict(copies=sorted(tw_src.get(i) or ()))) if len(ids) == 1 else None
                    if len(ids) > 1:
                        t = False
                got = None
                if t is None and not f and len(fz.get(i) or ()) == 1:
                    t = dict(id=next(iter(fz[i])), rule="twin_fuzzy", n=1, tot=1, src="twin_fuzzy", prec=0.98, ev=dict(copies=sorted(fz_src.get(i) or ())))
                if t and _not_him(e, ks[i], t):                   # the copy has another man at this place
                    t = None
                if f and _not_him(e, ks[i], f):
                    f = None
                if f and t is not None and (t is False or f["id"] != t["id"]):
                    got = None                                   # the sources disagree: leave it to the user
                    skip.add(id(e))
                elif f or t:
                    got = f or t
                elif t is None and gs:
                    dbs = ("noor", "kg") if (trad.get(ch["wid"]) or ch.get("tradition") or "shia") == "shia" else ("kg", "noor")
                    for db in dbs:
                        g, cf = gs[db]
                        r, seen = names.decide(g, ks[i], p, n, known(places[i - 1] if i else None, db), known(places[i + 1] if i + 1 < len(places) else None, db), cf)
                        if r and ((ks[i], f"{db}:{r['id']}") in wk["rejected"] or _not_him(e, ks[i], dict(id=f"{db}:{r['id']}", rule=r["rule"], n=r["n"], tot=r["tot"], src=db))):
                            r, seen = None, True                 # the wiki refused this reading of the name
                        if r:
                            rl = ((names.meta().get("eval") or {}).get(db) or {}).get("rules", {}).get(r["rule"], {})
                            got = dict(id=f"{db}:{r['id']}", rule=r["rule"], n=r["n"], tot=r["tot"], src=db,
                                       prec=rl.get("precision_at_need", rl.get("precision")))
                            break
                        if seen:
                            break
                if got and (not e.get("amb") or got["id"] in e["amb"]):
                    e["auto"] = got
                    n_auto += 1
    n_auto += _kunya_father(rows, trad)
    n_auto += _pattern_rules(rows, trad)                       # the recurrent shapes the names left open
    n_auto += _imam_of_student(rows, trad)                     # «محمد بن الفضيل عن أبي الحسن»: which of the three, by whom he reports from
    n_auto += _manual_names(rows, late=True)                    # a book's habit for a frequent bare name, where the chains with ids said nothing
    _cited_sources(rows, trad)
    _corpus_ctx(rows)                                         # the book's / author's own usage, then the whole corpus's
    _book_names(rows)                                         # a name settled in this slice of a book, when the tables have nothing
    _joint(rows, trad)
    _book_rules(rows)
    n_auto += _clear_lead_links(rows)                           # a name only one database person fits word for word
    n_auto += _wide_lead_links(rows, trad, wk)                  # a full name against every field both databases hold of a person
    n_auto += _wide_like_links(rows, wk)                        # … and the one person it is like, when nobody fits it word for word
    n_auto += _alike_links(rows, wk)                            # … or, when several are like it, the one next to both neighbours
    n_auto += _book_alike_links(rows, wk)                       # … or the one man the same book has beside the same neighbours
    _source_links(rows)                                       # … or the one a biographical dictionary outside the databases names beside them
    n_auto += _first_father_links(rows)                         # «ومنه، عن أبيه عن سعد» in a late compilation: whose father, by the teacher after him
    n_auto += _neighbour_links(rows, trad, wk)
    n_auto += _new_persons(rows)                                # a full name no database has anyone like: the person made for it in the wiki
    _sister_names(rows, wk)                                   # an open name another copy of the hadith has settled: a suggestion
    n_auto += _worded_imam(rows)                                # «من مواعظ أبي الحسن الرضا»: an Imam behind words of speech, where nothing else read the place
    n_auto += _imam_of_student(rows, trad, late=True)          # (again: now the man before him may be a likely one)
    n_auto -= _sister_over(rows)                              # our counting against the sources' own links in the hadith's other copies: theirs
    n_auto += _bare_hasan(rows, trad) + _bare_sayyid(rows) + _father_fits(rows) + _father_known(rows)
    n_auto -= _refused(rows, again=_corpus_ctx)               # a person the written name does not name: a slip of the pen at most, else what the corpus says of the name
    _clashing(rows)                                           # a likely person who lived in another century than both his neighbours: nobody
    n_auto -= _too_late(rows)                                 # a man who lived a century after the book: nobody
    _sister_other(rows, wk)                                   # a likely person whom the hadith's other copies contradict: theirs
    _manual_unsure(rows)                                      # what a reader put on a name without being sure: a suggestion, last of all
    n_auto -= _opening_unsure(rows)
    n_auto += _sister_opening(rows, wk)                       # … unless he stands in the isnad of a copy: sure
    n_auto += _stated_once(rows)
    _story_once(rows)
    for ch, _, places, _ in rows:
        for e in places:
            _auto_candidate(e)
            _sugg_candidate(e)
    return n_auto


_LEAD_SKIP = {"بن", "ابن", "بنت", "ال", "و"}
_LEAD_KUNYA = {"ابو", "ابي", "ابا", "ام"}
AUTO_SRC_FA["clear_lead"] = ("تنها یک شخص در پایگاه با این نام می‌خواند: همه‌ی واژه‌های نام (دست‌کم دو واژه‌ی غیر از کنیه) به همان ترتیب در نامِ او هست، "
                             "میان آن‌ها نام پدری جا نیفتاده (جز پیش از نسبتِ پایانی) و هیچ نامزد دیگری (جز ثبتِ دوباره‌ی همان شخص) به همین شکل نمی‌خواند (۹۹٫۷٪ درست بر جاهای تعیین‌شده)")


def _fits_word_for_word(w: List[str], label: str) -> bool:
    """Every written word (``w``, without «بن» and «ال») is in the person's name in the same order with nothing in between, except a skipped
    ancestor before a closing nisba; at most three more words follow."""
    lab = [t for t in names.written_key(label or "").split() if t not in _LEAD_SKIP]
    if not w or not lab or lab[0] == "غير":
        return False
    if w[0] in _LEAD_KUNYA and len(w) > 1 and w[1] in lab:
        w = w[1:]
    if len([t for t in w if t not in _LEAD_KUNYA]) < 2:
        return False                                            # one word fits too many people
    nisba = len(w) > 1 and w[-1].startswith("ال") and w[-1].endswith("ي") and w[-1] == lab[-1]
    j, last = 0, -1
    for t in w:
        while j < len(lab) and lab[j] != t:
            j += 1
        if j == len(lab) or (last >= 0 and j != last + 1 and not (nisba and t == w[-1])):
            return False
        last, j = j, j + 1
    return len(lab) - 1 - last <= 3


def _lead_forms(c: dict) -> List[str]:
    """The forms of a person's name a written name may fit: his name (with his fathers'), the name the KG says he is known by («محمد بن
    الحسن الأزدي» for «محمد بن الحسن بن تسنيم»), and his name closed by the nisba of that one («محمد بن الحسن بن تسنيم الأزدي»)."""
    lab, known = c.get("label") or "", c.get("known") or ""
    out = [lab]
    if known:
        out.append(known)
        last = known.split()[-1] if known.split() else ""
        if last.startswith("ال") and last.endswith(("ي", "ى")) and last not in lab.split():
            out.append(lab + " " + last)
    return out


def _clear_lead(core: str, cands: list) -> Optional[dict]:
    """The candidate that is the only person the written name fits word for word (``_fits_word_for_word``, on any of ``_lead_forms``);
    another record of the same name (a person the databases hold twice) does not count as a second person. A name of fewer than two words
    besides a kunya fits too many people and is left alone; so is a person called «غير …». Measured on Noor's settled places: 99.7% right; with the known-by forms, on the KG's
    tagged names of two to five words: 97.2% (212 of 218), as the name alone there (97.5%)."""
    if not cands or cands[0].get("cov", 0) < 0.97:
        return None
    w = [t for t in names.written_key(core or "").split() if t not in _LEAD_SKIP]
    fits = lambda c: any(_fits_word_for_word(w, f) for f in _lead_forms(c))
    if not fits(cands[0]):
        return None
    key = lambda a: [t for t in names.written_key(a or "").split() if t not in _LEAD_SKIP]
    def same(a, b):                                             # one person held twice: the same name, or the same known-by name and one line of fathers inside the other
        la, lb = key(a.get("label")), key(b.get("label"))
        if la == lb:
            return True
        n = min(len(la), len(lb))
        return bool(a.get("known")) and key(a.get("known")) == key(b.get("known")) and n >= 2 and la[:n] == lb[:n]
    for c in cands[1:]:
        if fits(c) and not same(c, cands[0]):
            return None
    return cands[0]


def _clear_lead_links(rows) -> int:
    """``e["auto"]`` with rule ``clear_lead`` for a place nothing else settled (see ``_clear_lead``). A suggestion of the same person does
    not stand in its way (the corpus's own usage is counted over the table, and so learns the places this rule settled: left to block it,
    every rebuild would turn them from the middle level into suggestions); a suggestion of another person does."""
    n = 0
    for _, _, places, _ in rows:
        for e in places:
            if e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] != "name":
                continue
            parts = clean_parts(e.get("raw") or e["name"])
            top = _clear_lead(parts[0] if parts else e["name"], e.get("cands") or [])
            if top and e.get("sugg") and e["sugg"]["id"] != top["id"]:
                continue
            if top and (not e.get("amb") or top["id"] in e["amb"]):
                e["auto"] = dict(id=top["id"], rule="clear_lead", n=1, tot=1, src="clear_lead", prec=0.99)
                n += 1
    return n


AUTO_SRC_FA["wide_lead"] = ("نامِ کامل تنها با یک شخص در دو پایگاه می‌خواند: نام و پدر و دست‌کم یک جدّ (یا در مجموع چهار واژه) به ترتیب در نام، "
                            "نسبت یا پیشه‌ی ثبت‌شده‌ی او هست؛ لقب و کنیه‌ی آغازِ نام کنار گذاشته شده و اگر پایگاهِ همین سنت کسی را نداشت پایگاهِ دیگر خوانده شده است")
SUGG_FA["wide_lead_dots"] = "«{name}» با نام و نسبِ تنها یک شخص در دو پایگاه می‌خواند، اگر نقطه‌های حروف کنار گذاشته شود (تصحیف: «طريف» به جای «ظريف»، «حبيب» به جای «خبيب»)"
SUGG_FA["wide_lead_weak"] = "نام و پدر و یک نسبت یا پیشه‌ی «{name}» تنها با این شخص در دو پایگاه می‌خواند (سه واژه: کمتر از آن‌که خودکار پذیرفته شود)"


def _wide_lead_links(rows, trad: Dict[str, str], wk: dict) -> int:
    """The places nothing settled whose full name is one person by ``widefit.lead``: ``e["auto"]`` with rule ``wide_lead`` when the
    fit is strong, the suggestion ``wide_lead_weak`` when it is his name, his father and one nisba. A suggestion of another person
    stands in its way, as for ``clear_lead``; so does the wiki's refusal of this reading."""
    n = 0
    for ch, _, places, ks in rows:
        t = "sunni" if (trad.get(ch["wid"]) or ch.get("tradition") or "shia") == "sunni" else "shia"
        for e, k in zip(places, ks):
            if e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] != "name":
                continue
            parts = clean_parts(e.get("raw") or e["name"])
            core = parts[0] if parts else e["name"]
            top = widefit.lead(core, t)
            if not top and not e.get("sugg"):                    # nobody as written: the same words without their dots («ظريف» / «طريف»)
                dot = widefit.lead(core, t, True)
                if dot and (not e.get("amb") or dot["id"] in e["amb"]) and (k, dot["id"]) not in wk["rejected"]:
                    e["sugg"] = dict(id=dot["id"], rule="wide_lead_dots", src="wide_lead", prec=widefit.DOTS_PREC)
            if not top or (e.get("sugg") and e["sugg"]["id"] != top["id"]) or (e.get("amb") and top["id"] not in e["amb"]) \
                    or (k, top["id"]) in wk["rejected"]:
                continue
            if top["strong"]:
                e["auto"] = dict(id=top["id"], rule="wide_lead", n=1, tot=1, src="wide_lead", prec=widefit.STRONG_PREC)
                n += 1
            elif not e.get("sugg"):
                e["sugg"] = dict(id=top["id"], rule="wide_lead_weak", src="wide_lead", prec=widefit.WEAK_PREC)
    return n


AUTO_SRC_FA["wide_like"] = ("هیچ شخصی واژه‌به‌واژه با این نام نمی‌خواند، ولی تنها یک شخص در دو پایگاه هست که نام و پدر و دست‌کم یک چیزِ دیگرش (جدّ، نسبت، "
                            "پیشه یا شهرِ ثبت‌شده) همان است و هیچ‌چیزِ نام با او ناسازگار نیست؛ لقب‌های پایانِ نام («العدل»، «الحافظ») کنار گذاشته شده و اگر "
                            "راویِ پیش یا پس از او شناخته باشد، طبقه‌ی او هم با آن‌ها می‌خواند")
SUGG_FA["wide_like_weak"] = ("«{name}» به تنها یک شخص در دو پایگاه می‌ماند: نام و پدر و یک چیزِ دیگرش همان است، ولی نه واژه‌به‌واژه (یک حرف یا نقطه "
                             "فرق دارد، جدّی جا افتاده، یا نام با کنیه یا «ابن …» آمده است)")


SUGG_FA["wide_like_name"] = ("تنها یک شخص در دو پایگاه نام و پدرِ «{name}» را دارد و چیزِ دیگری از او ثبت نشده که با نسبت یا جدّ یا کنیه‌ی این نام سنجیده شود "
                             "(رکوردِ کوتاهِ پایگاه): شاید همو باشد")


def _wide_like_links(rows, wk: dict) -> int:
    """The full names nothing settled or suggested, read by ``widefit.like``: ``e["auto"]`` with rule ``wide_like`` when one person's
    name, father and one more thing agree as written with nothing against, the suggestion ``wide_like_weak`` when they agree but for a
    letter, a dot or a skipped forefather, the suggestion ``wide_like_name`` when he is the only person of that name and father and
    there is nothing more to compare (a short record of the database). A name several persons are like keeps their number in
    ``e["alike"]``: the place stays open as ``open:similar``, not as a name the databases lack."""
    people = widefit.index()[0]

    def tab(e):
        i = e.get("exact") or (e.get("auto") or {}).get("id") if e else None
        return (people.get(i) or {}).get("tab") or 0
    n = 0
    for ch, _, places, ks in rows:
        for j, (e, k) in enumerate(zip(places, ks)):
            if e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] != "name" or len(k.split()) < 3:
                continue
            parts = clean_parts(e.get("raw") or e["name"])
            got = widefit.like(parts[0] if parts else e["name"], tab(places[j + 1] if j + 1 < len(places) else None), tab(places[j - 1] if j else None))
            if not got or not got["n"]:
                continue
            sg = e.get("sugg")                                    # (the usage tables learn this rule's own places: the same man suggested is no bar)
            if not got["id"] or (e.get("amb") and got["id"] not in e["amb"]) or (k, got["id"]) in wk["rejected"]:
                if not sg:
                    e["alike"] = got["n"]
            elif sg and sg["id"] != got["id"]:
                continue                                          # another rule's suggestion of another man stands
            elif got["strong"]:
                e["auto"] = dict(id=got["id"], rule="wide_like", n=1, tot=1, src="wide_like", prec=widefit.LIKE_PREC)
                n += 1
            elif sg:
                continue
            elif got["ev"] >= 3:
                e["sugg"] = dict(id=got["id"], rule="wide_like_weak", src="wide_like", prec=widefit.LIKE_WEAK_PREC)
            else:
                e["sugg"] = dict(id=got["id"], rule="wide_like_name", src="wide_like", prec=widefit.LIKE_NAME_PREC)
    return n


ALIKE_PREC = 0.9             # both neighbours: 99.9% of 17,500 places the sources settle themselves (own hadith left out); on open places 56 of 62 read by hand
ALIKE_TOP_PREC = 0.9         # both neighbours, but another man is next to one of them too: 94-99%
ALIKE_ONE_PREC = 0.6         # one neighbour, ten times the next man: 99% where the man is in the databases, about half on open places read by hand
ALIKE_RATIO = 5
AUTO_SRC_FA["alike_both"] = ("چند شخص در دو پایگاه به این نام می‌مانند، ولی تنها یکی از آن‌ها هم شاگردِ راویِ پس از این جاست و هم استادِ راویِ پیش از آن "
                             "(در سندهای نور و گراف دانش و جاهای تعیین‌شده‌ی پیکره)؛ دیگران کنار هیچ‌یک نیستند یا پنج برابر کمتر "
                             "(بر جاهایی که پایگاه‌ها خود تعیین کرده‌اند ۹۹٫۹٪ درست؛ امامان در این قاعده نیستند)")
SUGG_FA["alike_both_top"] = ("«{name}» به چند شخص می‌ماند؛ تنها یکی از آن‌ها کنارِ هر دو راویِ همسایه آمده، ولی شخصِ دیگری هم کنارِ یکی از آن دو هست")
SUGG_FA["alike_one_side"] = ("«{name}» به چند شخص می‌ماند؛ یکی از آن‌ها دست‌کم ده بار بیشتر از دیگران کنارِ یکی از راویانِ همسایه آمده است "
                             "(راویِ دیگر تعیین نشده یا کنارِ هیچ‌کدام نیست؛ بر جاهای باز حدودِ نیمی درست)")


try:
    # v02 hadith id -> {written name: KG person}: the narrators hadith.islam-db.com tags in the same hadith (books the KG itself lacks)
    SITE_TAGS: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "site_tags.json"), encoding="utf-8"))["tags"]
except (FileNotFoundError, KeyError, ValueError):
    SITE_TAGS = {}
try:
    # the same from the KG's own tagged hadiths, found by their text (the twins the opening words miss)
    TEXT_TWINS: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "text_twins.json"), encoding="utf-8"))["tags"]
except (FileNotFoundError, KeyError, ValueError):
    TEXT_TWINS = {}
try:
    # the same again, for a place the copy writes another way: the copy's person the written name may be, beside a neighbour both chains have
    TWIN_LIKE: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "twin_like.json"), encoding="utf-8"))["tags"]
except (FileNotFoundError, KeyError, ValueError):
    TWIN_LIKE = {}
TAG_REFS: Dict[str, Dict[str, dict]] = {}     # rule -> v02 hadith id -> {written key: the copy the person was read from} (the files' "refs")
for _rule, _f in (("site_tag", "site_tags.json"), ("text_twin", "text_twins.json"), ("twin_like", "twin_like.json")):
    try:
        TAG_REFS[_rule] = json.load(open(os.path.join(os.path.dirname(__file__), "data", _f), encoding="utf-8")).get("refs") or {}
    except (FileNotFoundError, ValueError):
        TAG_REFS[_rule] = {}
TEXT_TWIN_PREC = 0.98
TWIN_LIKE_PREC = 0.97        # on places the sources tag themselves, hidden: see data/twin_like.json
AUTO_SRC_FA["twin_like"] = ("همین حدیث (به متن) در نسخه‌ای دیگر هست که سندش شخص دارد (گراف دانش، «موسوعة الحدیث»، سندهای نور یا جاهای تعیین‌شده‌ی خودِ پیکره)؛ "
                            "آن‌جا نام به صورتِ دیگری نوشته شده، ولی شخصِ آن‌جا می‌تواند همین نام باشد (نام و پدر همان، یا نامِ کوتاه با همان واژه‌ها) و "
                            "کنارِ همان راویِ همسایه آمده است (data/twin_like.json)")
AUTO_SRC_FA["text_twin"] = ("همین حدیث (به متن) در کتابی از گراف دانش هست که سندش با دست پیوند خورده، و آن‌جا همین نام همین شخص است (data/text_twins.json)؛ "
                            "نامِ کوتاه یا خویشاوند فقط وقتی که همسایه‌اش هم در آن سند به همین صورت نوشته شده باشد")
SITE_TAG_PREC = 0.99         # where the table had settled the place itself (middle level), the tag is the same man in 99 of 100 (the same man in the other database counted)
AUTO_SRC_FA["site_tag"] = ("در همین حدیث در «موسوعة الحدیث» (hadith.islam-db.com؛ داده‌ی «جوامع الکلم» که گراف دانش از آن است، برای کتاب‌هایی که "
                           "گراف دانش ندارد) همین نام با دست به این شخص پیوند خورده است (data/site_tags.json)")


try:
    # chain -> {place number: [written key, use, person, record number]}: the open places a researcher read in ChatGPT (build/gpt_research.py)
    GPT_PLACES: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "gpt_research.json"), encoding="utf-8"))["places"]
except (FileNotFoundError, KeyError, ValueError):
    GPT_PLACES = {}
try:                         # readings a second witness made usable (data/research_second.json); the first file wins at every place
    for _a, _p in json.load(open(os.path.join(os.path.dirname(__file__), "data", "research_second.json"), encoding="utf-8"))["places"].items():
        GPT_PLACES[_a] = {**_p, **GPT_PLACES.get(_a, {})}
except (FileNotFoundError, KeyError, ValueError):
    pass
GPT_PREC = 0.95              # not measured: 34 of 34 read by hand (the riskiest: not our candidate, beside neither settled neighbour)
GPT_UNSURE_PREC = 0.8
AUTO_SRC_FA["gpt_research"] = ("این جای سند را یک پژوهشگرِ هوش مصنوعی تک‌به‌تک خوانده است (متنِ حدیث، چاپ‌های دیگرِ کتاب، کتاب‌های رجال، نقل‌های همانند) "
                               "و این شخص را با منبع یافته است (data/gpt_research.json؛ شرح و منابع در جدولِ chain_narrator_research)")
AUTO_SRC_FA["gpt_cited"] = ("همان پژوهش؛ ولی این‌جا نامِ نویسنده‌ی کتابی است که نقل شده («رواه مسلم»، «أحمد في مسنده»)، نه شنیدن از او: "
                            "شخص همین است، ولی با راویِ کنارش جفتِ استاد و شاگرد شمرده نمی‌شود")
SUGG_FA["gpt_research_unsure"] = ("پژوهشگرِ هوش مصنوعی این شخص را پیشنهاد کرده، ولی گمانی است، یا از دورِ سریع‌تر و کم‌دقت‌تری است، یا خودش آن را نگه داشته، "
                                  "یا جا باید با جای دیگری یکی شود (data/gpt_research.json)")


def _gpt_places(rows) -> int:
    """The open places a researcher read in ChatGPT (``data/gpt_research.json``), each by its chain and place number and only while the
    written name there is the one read: ``auto`` / ``cited`` give the person (rules ``gpt_research`` / ``gpt_cited``, the middle level),
    ``sugg`` a suggestion (``gpt_research_unsure``), ``wording`` no narrator (frag ``gpt_wording``). First of all the rules: a reading of
    the place itself."""
    n = 0
    for ch, _, places, ks in rows:
        got = GPT_PLACES.get(ch.get("aid") or "")
        if not got:
            continue
        seq = {id(x): j for j, x in enumerate(ch["elems"])}            # the list's place number is the element's position, not its ``i``
        for e, k in zip(places, ks):
            r = got.get(str(seq.get(id(e))))
            if not r or r[0] not in (k, names.written_key(e.get("clean") or e["name"] or "")) \
                    or e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] not in ("name", "relative"):
                continue
            ev = dict(research=f"hadi:{r[3]}")
            if r[1] == "wording":
                e["frag"], e["cands"] = "gpt_wording", []
                e.pop("sugg", None)
            elif r[1] == "sugg":
                e["sugg"] = dict(id=r[2], rule="gpt_research_unsure", src="gpt_research", prec=GPT_UNSURE_PREC, ev=ev)
            else:
                e["auto"] = dict(id=r[2], rule="gpt_cited" if r[1] == "cited" else "gpt_research", n=1, tot=1, src="gpt_research", prec=GPT_PREC, ev=ev)
                e.pop("sugg", None)
                n += 1
    return n


def _site_links(rows) -> int:
    """A place whose written name is tagged by hand in the same hadith elsewhere: on the hadith site, for the books the KG lacks
    (``data/site_tags.json``: its narrator ids are the KG's; ``site_tag``), or in a KG book the text of the hadith finds
    (``data/text_twins.json``; ``text_twin``), or in such a copy under another written form (``data/twin_like.json``; ``twin_like``).
    That person, the middle level. Before every other rule, so the neighbours can lean on it."""
    n = 0
    for ch, rec, places, ks in rows:
        hid = str(rec["hid"]) if rec and rec.get("corpus") == "v02" else None
        for table, rule, prec in ((SITE_TAGS, "site_tag", SITE_TAG_PREC), (TEXT_TWINS, "text_twin", TEXT_TWIN_PREC), (TWIN_LIKE, "twin_like", TWIN_LIKE_PREC)):
            got = table.get(hid) if hid else None
            if not got:
                continue
            for e, k in zip(places, ks):
                pid = got.get(k) or got.get(names.written_key(e.get("clean") or e["name"] or ""))
                if pid and not e.get("exact") and not e.get("auto") and not e.get("frag") and e["kind"] in ("name", "relative") \
                        and not _not_him(e, k, dict(id=pid, rule=rule, n=1, tot=1, src=rule, prec=prec)):
                    e["auto"] = dict(id=pid, rule=rule, n=1, tot=1, src=rule, prec=prec)
                    ref = (TAG_REFS[rule].get(hid) or {}).get(k)
                    if ref:
                        e["auto"]["ev"] = dict(copy=ref)
                    e.pop("sugg", None)
                    n += 1
    return n


try:
    # v02 hadith id -> {written name: person}: what the hadith's other copies say (build/sister_tags.py)
    with open(os.path.join(os.path.dirname(__file__), "data", "sister_tags.json"), encoding="utf-8") as _fh:
        SISTERS: Dict[str, dict] = json.load(_fh)
except (FileNotFoundError, ValueError):
    SISTERS = {}
SISTER_PREC = 0.97           # the place's own suggestion and a copy, each on its own, name one man; copies alone: 99.9% of the names the sources tag
SISTER_NAME_PREC = 0.85      # copies alone, on names that were open and then researched one by one: 93%, without the most frequent pattern 80%
AUTO_SRC_FA["sister"] = ("دو گواه: شواهدِ خودِ این جا همین شخص را پیشنهاد کرده بود، و در نقلِ دیگری از همین حدیث (هم‌خانواده) همین نام، کنارِ همان راویِ همسایه، "
                         "همین شخص تعیین شده است (data/sister_tags.json)")
SUGG_FA["sister_name"] = ("«{name}» این‌جا باز مانده، ولی در نقلِ دیگری از همین حدیث (هم‌خانواده) همین نام، کنارِ همان راویِ همسایه، این شخص است (data/sister_tags.json)")


def _sister(rows, wk: dict, part: str):
    """The places ``data/sister_tags.json`` speaks of that are still without a sure person: (place, person, the copy)."""
    tags, refs = SISTERS.get(part) or {}, SISTERS.get("refs") or {}
    for ch, rec, places, ks in rows:
        hid = str(rec["hid"]) if rec and rec.get("corpus") == "v02" else None
        got = tags.get(hid) if hid else None
        if not got:
            continue
        for e, k in zip(places, ks):
            k = k if k in got else names.written_key(e.get("clean") or e["name"] or "")
            pid = got.get(k)
            if pid and not e.get("exact") and not e.get("auto") and not e.get("frag") and e["kind"] in ("name", "relative") \
                    and (k, pid) not in wk["rejected"] and (not e.get("amb") or pid in e["amb"]):
                yield e, pid, (refs.get(hid) or {}).get(k)


def _sister_links(rows, wk: dict) -> int:
    """A name whose own evidence suggested a person that another copy of the hadith has settled beside the same neighbour: the middle level."""
    n = 0
    for e, pid, copy in _sister(rows, wk, "sure"):
        e["auto"] = dict(id=pid, rule="sister", n=1, tot=1, src="sister", prec=SISTER_PREC, **({"ev": dict(copy=copy)} if copy else {}))
        e.pop("sugg", None)
        n += 1
    return n


def _sister_names(rows, wk: dict) -> int:
    """A name nothing decided or suggested, settled in another copy of the hadith beside the same neighbour: a suggestion."""
    n = 0
    for e, pid, copy in _sister(rows, wk, "fill"):
        if not e.get("sugg"):
            e["sugg"] = dict(id=pid, rule="sister_name", src="sister", prec=SISTER_NAME_PREC, **({"ev": dict(copy=copy)} if copy else {}))
            n += 1
    return n


SISTER_OTHER_PREC = 0.85     # 32 read by eye (identify 63): the copies' man right in about 9 of 10 once his name must fit, the replaced one in 1 of 10
SUGG_FA["sister_other"] = ("شواهدِ خودِ این جا کسِ دیگری را پیشنهاد می‌کرد، ولی در نقلِ دیگری از همین حدیث (هم‌خانواده) همین نام، کنارِ همان راویِ همسایه، این شخص است "
                           "(data/sister_tags.json)")
_SISTER_KEEPS = {"one_of_two", "gpt_research_unsure", "sister_name", "stated"}      # «أحدهما» names nobody here; a place someone read one by one stays


def _sister_opening(rows, wk: dict) -> int:
    """«| سمعت أبا ذر يقول …»: whom the text opens with is only likely a narrator of it (rule ``opening``), until a copy has him in its isnad beside the same
    man (16 of 16 read): the middle level."""
    n = 0
    for e, pid, copy in _sister(rows, wk, "sure"):
        s = e.get("sugg")
        if s and s["rule"] == "opening" and s["id"] == pid:
            e["auto"] = dict(id=pid, rule="sister", n=1, tot=1, src="sister", prec=SISTER_PREC, ev=dict(copy=copy, read="opening"))
            del e["sugg"]
            n += 1
    return n


_IMAM_LINE = [3902, 1341, 4013, 5485, 2107, 5936, 4231, 5486, 4171, 4744]           # father and son (Noor's ids); al-Hasan beside his brother
_IMAM_KUNYA = {"ابو جعفر": {5485, 5486}, "ابو عبد الله": {2107, 1341}, "ابو الحسن": {3902, 4013, 5936, 4231, 4171}, "ابو محمد": {1136, 4013, 4744}, "ابو ابراهيم": {5936}}


def _imam_stands(k: str, places: list, i: int, own: str, other: str) -> bool:
    """Must the Imam ``own`` stay although a copy has ``other`` at the place? When he stands between his son and his father («جعفر عن محمد بن علي عن علي بن
    الحسين»), or ``other`` is an Imam who is never called so («أبو جعفر» is no al-Sadiq)."""
    nr = lambda p: int(p[5:]) if p and p.startswith("noor:") and p[5:].isdigit() else -1
    if nr(other) in INFALLIBLE_IDS and nr(other) not in _IMAM_KUNYA.get(names.written_key(k), {nr(other)}):
        return True
    if nr(own) not in _IMAM_LINE:
        return False
    at = _IMAM_LINE.index(nr(own))
    who = lambda j: nr(((places[j].get("exact") or (places[j].get("auto") or places[j].get("sugg") or {}).get("id")) if 0 <= j < len(places) else None))
    son = _IMAM_LINE[at + 1] if at + 1 < len(_IMAM_LINE) else None
    father = {_IMAM_LINE[at - 1]} | ({1136} if at == 1 else set()) if at else set()
    return who(i - 1) == son and (who(i + 1) in father or i + 1 == len(places))


def _sister_over(rows) -> int:
    """A place our counting of names and pairs settled (``sister_tags.COUNTED``), while every copy the source itself linked beside the same company
    has another man this name is written for («حفص بن غياث» read as حفص بن البختري after a faulty copy): the sources' man, as a suggestion.
    Returns how many places are no longer sure."""
    tags, refs, n = SISTERS.get("over") or {}, SISTERS.get("refs") or {}, 0
    for _, rec, places, ks in rows if tags else ():
        hid = str(rec["hid"]) if rec and rec.get("corpus") == "v02" else None
        got = tags.get(hid) if hid else None
        for i, (e, k) in enumerate(zip(places, ks)) if got else ():
            k = k if k in got else names.written_key(e.get("clean") or e["name"] or "")
            pid, a = got.get(k), e.get("auto")
            if pid and a and not e.get("exact") and not e.get("frag") and a["id"] != pid and a["rule"] in _BY_COUNT and not _imam_stands(k, places, i, a["id"], pid):
                e["sugg"] = dict(id=pid, rule="sister_other", src="sister", prec=SISTER_OTHER_PREC, ev=dict(copy=(refs.get(hid) or {}).get(k), instead=a["id"]))
                del e["auto"]
                n += 1
    return n


_BY_COUNT = {"family", "twin_fuzzy", "ctx3", "ctx3_major", "prev", "prev_major", "next", "next_major", "pnext", "name", "name_major", "name_major_adj", "alike_both",
            "clear_lead", "wide_lead", "wide_like", "book_alike", "twin_like", "text_twin"}


def _sister_other(rows, wk: dict) -> int:
    """A name whose own evidence only suggests a person, while the other copies of the hadith, beside the same neighbour, have settled another
    man this name is written for: their man, still a suggestion."""
    n = 0
    at = {id(e): (places, i, ks[i]) for _, _, places, ks in rows for i, e in enumerate(places) if e.get("sugg")} if SISTERS.get("other") else {}
    for e, pid, copy in _sister(rows, wk, "other"):
        s = e.get("sugg")
        if s and s["id"] != pid and s["rule"] not in _SISTER_KEEPS and not _imam_stands(at[id(e)][2], *at[id(e)][:2], s["id"], pid):
            e["sugg"] = dict(id=pid, rule="sister_other", src="sister", prec=SISTER_OTHER_PREC, ev=dict(copy=copy, instead=s["id"]))
            n += 1
    return n


def _alike_links(rows, wk: dict) -> int:
    """A full name several persons of the databases are like (``widefit.like_fits``; ``e["alike"]``, or a usage table's suggestion of it):
    the one of them who is the teacher of the settled narrator before the place and the student of the settled narrator after it, by the
    databases' teacher / student pairs (``neighbours.around``) and v02's own settled pairs (``corpus_ctx.pair``), the others next to
    neither or five times less: rule ``alike_both``, the middle level. Next to both, another man next to one: ``alike_both_top``; one
    neighbour, ten times the next man: ``alike_one_side`` (suggestions). The Imams are left out: a hadith of the Imam's son and his
    companion is not his."""
    people = widefit.index()[0]

    def tab(x):
        i = _vouch(x)
        return (people.get(i) or {}).get("tab") or 0

    def near(c: str, stu: Optional[str], tea: Optional[str]) -> Tuple[int, int]:
        s = (neighbours.around(stu)[0].get(c, 0) + corpus_ctx.pair(stu, c)) if stu else 0
        t = (neighbours.around(tea)[1].get(c, 0) + corpus_ctx.pair(c, tea)) if tea else 0
        return s, t
    n = 0
    for ch, _, places, ks in rows:
        for j, (e, k) in enumerate(zip(places, ks)):
            sg = e.get("sugg")
            if e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] != "name" or len(k.split()) < 3 \
                    or not (e.get("alike") or (sg and sg["rule"].startswith(("corpus_", "book_")))):
                continue
            pb, nb = _beside1(places, j, -1), _beside1(places, j, +1)
            stu, tea = _vouch(pb), _vouch(nb)
            if not (stu or tea):
                continue
            parts = clean_parts(e.get("raw") or e["name"])
            groups = widefit.like_fits(parts[0] if parts else e["name"], tab(nb), tab(pb))
            if len(groups) < 2:
                continue
            sc, imam = [], False
            for g in groups:
                if any(p["id"] in _INFALLIBLE_PIDS for p in g):   # (the KG's record of an Imam goes with Noor's)
                    imam = imam or any(any(near(p["id"], stu, tea)) for p in g)
                    continue
                ids = [p["id"] for p in g if (k, p["id"]) not in wk["rejected"] and (not e.get("amb") or p["id"] in e["amb"])]
                if not ids:
                    continue
                st = [(near(i, stu, tea), i) for i in ids]
                s, t = max(x[0][0] for x in st), max(x[0][1] for x in st)
                best = max(st, key=lambda x: (x[0][0] + x[0][1], x[1]))[1]
                sc.append((s, t, best))
            act = sorted((x for x in sc if x[0] or x[1]), key=lambda x: (-(x[0] + x[1]), x[2]))
            if not act or imam:
                continue                                          # an Imam next to a neighbour: the place is left to the reader
            a, b = act[0][0] + act[0][1], (act[1][0] + act[1][1] if len(act) > 1 else 0)
            both = [x for x in act if x[0] and x[1]]
            pick = act[0][2]
            if sg and sg["id"] != pick:
                continue                                          # a usage table reads it as another man
            if len(both) == 1 and both[0] is act[0] and (len(act) == 1 or a >= ALIKE_RATIO * max(b, 0.5)):
                e["auto"] = dict(id=pick, rule="alike_both", n=a, tot=a + b, src="alike_both", prec=ALIKE_PREC)
                e.pop("sugg", None)
                n += 1
            elif sg:
                continue
            elif len(both) == 1 and both[0] is act[0]:
                e["sugg"] = dict(id=pick, rule="alike_both_top", n=a, tot=a + b, src="alike", prec=ALIKE_TOP_PREC)
            elif a >= 10 and a >= 10 * max(b, 0.5):
                e["sugg"] = dict(id=pick, rule="alike_one_side", n=a, tot=a + b, src="alike", prec=ALIKE_ONE_PREC)
    return n


BOOK_ALIKE_PREC = 0.9        # beside both neighbours in the same book: 99.5% of 60,000 settled places (their own pair taken out); read on open places 23 of 23 I could tell
BOOK_ALIKE_SIDE_PREC = 0.8   # beside one neighbour: 98% on settled places, 26 of 30 read on open ones
BOOK_ALIKE_AUTHOR_PREC = 0.75    # the first narrator, the book's author alone before him: only a name with a third thing of his (5 of 6 read)
BOOK_ALIKE_TOP = 5
AUTO_SRC_FA["book_alike"] = ("در همین کتاب، میانِ همین دو راویِ همسایه (یا پس از مؤلف و پیش از راویِ بعد) تنها یک شخص آمده که این نام می‌تواند او باشد: "
                             "نام و نامِ پدرش همان است و چیزی از نام با او ناسازگار نیست (بر جاهای تعیین‌شده ۹۹٫۵٪ درست؛ امامان و مؤلفان در این قاعده نیستند)")
SUGG_FA["book_alike_side"] = ("در همین کتاب، کنارِ یکی از دو راویِ همسایه‌ی «{name}» تنها یک شخص آمده که این نام می‌تواند او باشد (نام و نامِ پدر همان، "
                              "چیزی ناسازگار نیست)؛ همسایه‌ی دیگر تعیین نشده یا کنارِ او نیامده است")
SUGG_FA["book_alike_author"] = ("«{name}» نخستین راویِ سند است و در همین کتاب، مؤلف از تنها یک شخص با این نام و پدر و یک نشانه‌ی دیگر (جدّ، نسبت یا پیشه) روایت کرده است")


def _book_alike_links(rows, wk: dict) -> int:
    """A full name nothing settled or suggested (several persons are like it, or the lookups found nobody): of the persons the same
    book has settled right beside the same settled neighbours (``corpus_ctx.book_beside``; before the first narrator stands the
    book's author), the one man the written name may be (``widefit.may_be``: his name and his father, nothing against). Beside both
    neighbours: ``book_alike``, the middle level (also when other such men stand beside one of them only and he is there five times
    and more). Beside one: the suggestion ``book_alike_side``; when that one is the author before the first narrator, only a name
    with a third thing of his (``book_alike_author``). No Imam, none of the chain's authors; not a name the wiki holds a person for."""
    people = widefit.index()[0]
    n = 0
    for ch, rec, places, ks in rows:
        book = (rec or {}).get("book")
        if not book or rec.get("corpus") != "v02":
            continue
        els = ch["elems"]
        authors = {_vouch(x) for x in els if x.get("role") == "collector" or x["kind"] == "collector"}
        for j, (e, k) in enumerate(zip(places, ks)):
            sg = e.get("sugg")                                    # (the usage tables learn this rule's own places: the same man suggested is no bar)
            if e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] != "name" or len(k.split()) < 3 \
                    or (sg and not sg["rule"].startswith(("corpus_", "book_"))):
                continue
            if (NEW_PERSONS.get(k) or ("", "low"))[1] != "low":
                continue                                          # the wiki holds a person made for this very name (``_new_persons``)
            pb, nb = _beside1(places, j, -1), _beside1(places, j, +1)
            stu, tea, by_author = _vouch(pb), _vouch(nb), False
            if pb is None:                                        # the first narrator: the author right before him
                at = next((i for i, x in enumerate(els) if x is e), 0)
                before = [x for x in els[:at] if not x.get("frag")]
                if before and all(x.get("role") == "collector" or x["kind"] == "collector" for x in before):
                    stu, by_author = _vouch(before[-1]), True
            if not (stu or tea):
                continue
            sc: Dict[str, list] = {}
            for side, nbr in ((0, stu), (1, tea)):                # the persons after the neighbour before the place, before the one after it
                if nbr:
                    for pid, c in corpus_ctx.book_beside(book, nbr)[side].items():
                        sc.setdefault(pid, [0, 0])[side] += c
            parts = clean_parts(e.get("raw") or e["name"])
            core = parts[0] if parts else e["name"]
            groups: List[list] = []                               # one man both databases hold is one group: [(pid, beside prev, beside next, how)]
            for pid, (a, b) in sorted(sc.items()):
                if pid in _INFALLIBLE_PIDS or pid in authors or pid in (stu, tea) or (k, pid) in wk["rejected"] or (e.get("amb") and pid not in e["amb"]):
                    continue
                how = widefit.may_be(core, pid)
                if not how:
                    continue
                g = next((g for g in groups if widefit._same(people[g[0][0]], people[pid])), None)
                (g.append((pid, a, b, how)) if g else groups.append([(pid, a, b, how)]))
            if not groups:
                continue
            if len(groups) > 1:
                both = [g for g in groups if sum(x[1] for x in g) and sum(x[2] for x in g)]
                if len(both) != 1 or sum(x[1] + x[2] for x in both[0]) < BOOK_ALIKE_TOP:
                    continue
                groups = both
            g = groups[0]
            a, b, how = sum(x[1] for x in g), sum(x[2] for x in g), max(x[3] for x in g)
            pick = max(g, key=lambda x: (x[1] + x[2], x[0]))[0]
            if sg and (not (a and b) or not (any(x[0] == sg["id"] for x in g) or (sg["id"] in people and widefit._same(people[pick], people[sg["id"]])))):
                continue                                          # a usage table's suggestion stands, but for the man this rule finds beside both
            if a and b:
                e["auto"] = dict(id=pick, rule="book_alike", n=a + b, tot=a + b, src="book_alike", prec=BOOK_ALIKE_PREC)
                e.pop("sugg", None)
                n += 1
            elif by_author and not b:
                if how == 2:
                    e["sugg"] = dict(id=pick, rule="book_alike_author", n=a, tot=a, src="book_alike", prec=BOOK_ALIKE_AUTHOR_PREC)
            else:
                e["sugg"] = dict(id=pick, rule="book_alike_side", n=a + b, tot=a + b, src="book_alike", prec=BOOK_ALIKE_SIDE_PREC)
    return n


try:
    # written name -> {"student|<settled neighbour before it>" / "teacher|<after it>": [database person, [source:entry, …]]}
    SOURCE_LINKS: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "source_links.json"), encoding="utf-8"))["links"]
except (FileNotFoundError, KeyError, ValueError):
    SOURCE_LINKS = {}
SOURCE_PREC = 0.7            # read: 16 of 21 places of the first batch, 19 of 29 of the second (two of its wrong ones the era check on both sides now drops)
SUGG_FA["source_entry"] = ("«{name}» در کتاب‌های رجال و تراجم بیرون از دو پایگاه (تاریخ بغداد، تاریخ دمشق، تهذیب الکمال، سیر اعلام النبلاء، تاریخ الاسلام، "
                           "معجم رجال الحدیث، مستدرکات علم رجال الحدیث، طبقات الزیدیه، Itqan و …) شرحِ حالی دارد که راویِ همسایه را استاد یا شاگردِ او می‌شمارد، و آن شرحِ حال با نسبِ همین شخص "
                           "در پایگاه یکی است (data/source_links.json؛ سال وفات و طبقه‌ی دو راوی با هم سازگار است)")


def _source_links(rows) -> int:
    """A name the databases leave open that a biographical dictionary outside them (``data/source_links.json``) gives as the teacher or
    the student of the settled narrator beside it: the suggestion ``source_entry``. Only where nothing decided or suggested a person."""
    n = 0
    for ch, _, places, ks in rows:
        for j, (e, k) in enumerate(zip(places, ks)):
            got = SOURCE_LINKS.get(k)
            if not got or e.get("exact") or e.get("auto") or e.get("sugg") or e.get("frag") or e["kind"] != "name":
                continue
            stu, tea = _vouch(_beside1(places, j, -1)), _vouch(_beside1(places, j, +1))
            hit = got.get(f"student|{stu}") if stu else None
            hit = hit or (got.get(f"teacher|{tea}") if tea else None)
            if hit and (not e.get("amb") or hit[0] in e["amb"]):
                e["sugg"] = dict(id=hit[0], rule="source_entry", src="source", prec=SOURCE_PREC, refs=hit[1])
                n += 1
    return n


try:
    _NEW = json.load(open(os.path.join(os.path.dirname(__file__), "data", "wiki_narrators_auto.json"), encoding="utf-8"))["persons"]
except (FileNotFoundError, KeyError, ValueError):
    _NEW = []
# written name -> (the wiki person made for it, how sure: high | medium | low)
NEW_PERSONS: Dict[str, Tuple[str, str]] = {names.written_key(a): (p["id"], p["conf"]) for p in _NEW for a in [p["name"]] + (p.get("alias") or [])}
# written name -> how its wiki person was made (for the table's ``how``)
NEW_MADE: Dict[str, dict] = {names.written_key(a): {x: p[x] for x in ("conf", "why", "n", "book") if p.get(x)} for p in _NEW
                             for a in [p["name"]] + (p.get("alias") or [])}
NEW_PERSON_PREC = {"high": 0.9, "medium": 0.75, "low": 0.5}       # not measured: how sure the person is one the databases lack
AUTO_SRC_FA["new_person"] = ("نامِ کاملی که هیچ شخصِ همانند یا هم‌نام‌وپدری در نور و گراف دانش ندارد: شخصی که برای همین نام در ویکی راویان ساخته شده "
                             "(data/wiki_narrators_auto.json؛ اطمینانِ «نبودن در پایگاه‌ها» در یادداشتِ خودِ شخص آمده است)")
SUGG_FA["new_person_low"] = ("برای «{name}» شخصی در ویکی راویان ساخته شده، ولی با اطمینانِ کم: نام با کنیه یا «ابن …» آمده، واژه‌ای ناآشنا دارد، یا هم‌نام‌هایی در "
                             "پایگاه‌ها هستند که شاید یکی‌شان همین باشد")


try:
    # written name -> {"id": the person, "how": dots | typo | epithet (against a written name the table reads as him: "like") | letter (against the
    # database's own record of him, one word of the line a letter other: «عمر بن أمية الضمري» for «عمرو …») | reader (a reading agent knew
    # the man under a slip or with stray words, and the table reads the name he gave as one person)}
    LIKE_WRITTEN: Dict[str, dict] = json.load(open(os.path.join(os.path.dirname(__file__), "data", "like_written.json"), encoding="utf-8"))["names"]
except (FileNotFoundError, KeyError, ValueError):
    LIKE_WRITTEN = {}
LIKE_WRITTEN_PREC = {"epithet": 0.85, "dots": 0.8, "typo": 0.7, "letter": 0.7, "reader": 0.75}      # not measured apart (read on samples: about nine, eight and seven in ten)
SUGG_FA["like_written"] = ("«{name}» را هیچ قاعده‌ای نمی‌خواند، ولی نامی که تنها در نقطه‌ها، یک حرف یا یک لقبِ پایانی («الحافظ»، «العدل») با آن فرق دارد در جاهای دیگرِ "
                           "پیکره همیشه همین شخص خوانده شده، یا با یک حرف اختلاف در یک واژه نام و پدر و نسبتِ همین شخص در پایگاه است (data/like_written.json)")


def _new_persons(rows) -> int:
    """The persons made in the wiki for the full names no database has anyone like (``data/wiki_narrators_auto.json``, one per written
    name, each with how sure it is that the databases lack him): the middle level for the sure and the fairly sure (rule ``new_person``),
    a suggestion for the rest (``new_person_low``). Only for a place nothing else decided or suggested. Before them, a name that is a
    read name but for its dots, a letter or a closing epithet is suggested that name's person (``like_written``)."""
    n = 0
    for ch, _, places, ks in rows:
        for e, k in zip(places, ks):
            lk = LIKE_WRITTEN.get(k)
            if lk and not (e.get("exact") or e.get("auto") or e.get("sugg") or e.get("frag") or e["kind"] != "name") \
                    and (not e.get("amb") or lk["id"] in e["amb"]):
                e["sugg"] = dict(id=lk["id"], rule="like_written", src="like_written", prec=LIKE_WRITTEN_PREC.get(lk.get("how"), 0.7))
                continue
            got = NEW_PERSONS.get(k)
            sg = e.get("sugg")                                    # (the usage tables learn these places too: the same person suggested is no bar)
            if not got or e.get("exact") or e.get("auto") or (sg and sg["id"] != got[0]) or e.get("frag") or e.get("alike") or e["kind"] != "name" \
                    or (e.get("amb") and got[0] not in e["amb"]):
                continue
            if got[1] == "low":
                if not sg:
                    e["sugg"] = dict(id=got[0], rule="new_person_low", src="new_person", prec=NEW_PERSON_PREC["low"])
            else:
                e["auto"] = dict(id=got[0], rule="new_person", n=1, tot=1, src="new_person", prec=NEW_PERSON_PREC[got[1]], conf=got[1])
                n += 1
    return n


SCHOOL_IMAMS = {norm(k): v for k, v in sanad_parse._DATA["school_imams"].items()}
IMAM_TITLES = {norm(f"{t} {a}"): f"noor:{v['ravi_id']}" for k, v in _IMAMS.items()
               if v.get("ravi_id") and k not in ("prophet", "fatima", "unspecified", "lam_yarwi")
               for a0 in v.get("noor_aliases", []) if " " not in a0.strip() for a in {a0, bare(a0)} for t in ("امام", "الامام")}
_IMAMS_WHO_TELL = {f"noor:{v['ravi_id']}" for k, v in _IMAMS.items() if v.get("ravi_id") and k not in ("prophet", "fatima", "ali", "hasan", "husayn")}      # who quote others in their own words (``story.said``)
AUTO_SRC_FA["table"] = "نامِ پیشوا با لقب «الإمام»، از جدول پیشوایان (احمد، مالک، شافعی، بخاری، مسلم؛ امامان با لقبشان: «الإمام الصادق»)"


_MANUAL = json.load(open(os.path.join(os.path.dirname(__file__), "data", "manual_names.json"), encoding="utf-8"))
MANUAL_NAMES = dict(_MANUAL["names"])
MANUAL_WORDING = dict(_MANUAL.get("wording") or {})                 # written name -> True | {"books": […]}: no narrator (a sentence, a citation, a section label)
for _k, _v in list(MANUAL_WORDING.items()):                         # wording read in an old spelling is wording in the modern one the key now is
    MANUAL_WORDING.setdefault(names.modern(_k), _v)
MANUAL_PLACES: Dict[str, List[dict]] = defaultdict(list)          # written name -> the places it means one person: {id, books?, first?, prev?, next?}
for _r in _MANUAL.get("places") or []:
    MANUAL_PLACES[_r["name"]].append(_r)
AUTO_SRC_FA["manual"] = "این نام را فهرستِ نام‌های ناشناخته‌ی پایگاه‌ها که با دست بازبینی شد به این شخص می‌رساند"
AUTO_SRC_FA["manual_place"] = "این نام در این کتاب و در این جای سند (آغازِ سند، یا کنارِ همین نام) با دست به این شخص رسانده شده است: شیوه‌ی خودِ کتاب"


def _manual_place(k: str, book, i: int, ks: List[str], late: bool = False, unsure: bool = False) -> Optional[str]:
    """The person a written name means at this place by the hand rules of ``manual_names.json`` «places»: in these books (any book when
    left out), as the chain's first name (``first``), after / before one of these written names (``prev`` / ``next``; "^" and "$" are the
    chain's ends). A rule marked ``late`` is a book's habit for a frequent bare name («محمد» opening a chain of al-Wafi): it is read
    after the chains that carry ids had their say (family, twin, the name in company), for the places they left. A rule marked
    ``unsure`` (its reader was not sure) is read last of all, as a suggestion (``_manual_unsure``)."""
    for r in MANUAL_PLACES.get(k, ()):
        if bool(r.get("unsure")) != unsure or (not unsure and bool(r.get("late")) != late) or ("books" in r and book not in r["books"]):
            continue
        if r.get("first") and i:
            continue
        if "prev" in r and (ks[i - 1] if i else "^") not in r["prev"]:
            continue
        if "next" in r and (ks[i + 1] if i + 1 < len(ks) else "$") not in r["next"]:
            continue
        return r["id"]
    return None


STATED_PREC = 0.99
AUTO_SRC_FA["stated"] = "نام راوی را خودِ منبع (الدرر السنية) کنارِ حدیث نوشته است؛ شخص از روی همین نام در پایانِ سندهای کتاب‌های دیگر شناخته شده است (data/stated_names.json)"


def _stated_names(rows) -> int:
    n = 0
    for _, _, places, _ in rows:
        for e in places:
            if e.get("stated") and e.get("sid") and not e.get("exact") and not e.get("auto"):
                e["auto"] = dict(id=e["sid"], rule="stated", n=1, tot=1, src="stated", prec=STATED_PREC)
                n += 1
    return n


def _stated_once(rows) -> int:
    """The place of a stated narrator goes when the text has him already, under another name («ابن عمر» | «عبدالله بن عمر»); that place is sure then."""
    n = 0
    for ch, _, places, _ in rows:
        mine = [e for e in places if e.get("stated") and e.get("beside")]
        who = lambda e: e.get("exact") or (e.get("auto") or e.get("sugg") or {}).get("id")
        for s in mine:
            e = next((e for e in places if e is not s and not e.get("stated") and who(e) and who(e) == who(s)), None)
            if e is None:
                continue
            if not e.get("exact") and not e.get("auto") and s.get("auto"):
                e["auto"], n = dict(s["auto"]), n + 1
                e.pop("sugg", None)
            e["stated"] = True
            ch["elems"][:] = [x for x in ch["elems"] if x is not s]
    return n


def _manual_names(rows, late: bool = False) -> int:
    """The written names a person put on a database person by hand (``data/manual_names.json``, from the list of the names the databases
    do not know): ``e["auto"]`` with rule ``manual``, as sure as the middle level (the user approves). A name that means him only at a
    place of a book's chains («محمد» opening the chains of the Amali of Ahmad b. Isa) is rule ``manual_place``."""
    n = 0
    for ch, rec, places, ks in rows:
        book = (rec or {}).get("book")
        ks0 = [e.get("k0") or k for e, k in zip(places, ks)]            # the names before the wide cut: a hand rule written on them still holds
        for j, (e, k) in enumerate(zip(places, ks)):
            k0 = e.get("k0")
            w = None if late else MANUAL_WORDING.get(k) or (MANUAL_WORDING.get(k0) if k0 else None)
            if w and not e.get("exact") and not e.get("auto") and e["kind"] == "name" and (w is True or book in w["books"]):
                e["frag"], e["cands"] = "wording", []
                if k0 and not MANUAL_WORDING.get(k):                    # read as wording under its uncut words: keyed by them, as it was
                    ks[j], e["clean"] = k0, e.get("clean0") or e.get("clean")
                continue
            i = _manual_place(k, book, j, ks, late) if k in MANUAL_PLACES else None
            if not i and ks0 != ks:
                i = (_manual_place(k, book, j, ks0, late) if k in MANUAL_PLACES else None) or (_manual_place(k0, book, j, ks0, late) if k0 in MANUAL_PLACES else None)
            if i and not e.get("exact") and not e.get("auto") and e["kind"] in ("name", "relative") and (not e.get("amb") or i in e["amb"]):
                e["auto"] = dict(id=i, rule="manual_place", n=1, tot=1, src="manual_place", prec=0.97)   # «حدثني أبي» of a book's chain too
                n += 1
                continue
            if late:
                continue
            i = MANUAL_NAMES.get(k) or (MANUAL_NAMES.get(k0) if k0 else None)
            if isinstance(i, dict):                                    # {"id": …, "books": […]}: a name that means him in those books only
                i = i["id"] if not i.get("unsure") and ("books" not in i or book in i["books"]) else None
            if i and not e.get("exact") and not e.get("auto") and e["kind"] == "name" and (not e.get("amb") or i in e["amb"]):
                e["auto"] = dict(id=i, rule="manual", n=1, tot=1, src="manual", prec=0.97)
                n += 1
    return n


_WORDED_LEAD = sorted((tuple(norm(x).split()) for x in sanad_parse._DATA["worded_imam_lead"]), key=len, reverse=True)
_WORDED_NAMES = {names.written_key(norm(n)): i for i, ns in sanad_parse._DATA["worded_imam_names"].items() for n in ns}
WORDED_PREC = 0.99
AUTO_SRC_FA["worded_imam"] = "پیش از نامِ امام واژه‌ای از سخن یا احترام آمده است («من مواعظ أبي الحسن الرضا»، «مناجاة أمير المؤمنين»): آن واژه جزء نام نیست و آنچه می‌ماند نام همان امام است (sanad_terms.json، worded_imam)"


def worded_imam(name: str) -> Optional[str]:
    """The Imam a place names after words of speech or respect («من مواعظ أبي الحسن الرضا»), or None."""
    toks = norm(name).split()
    if toks and toks[0] == "و":
        toks = toks[1:]
    ph = next((p for p in _WORDED_LEAD if len(toks) > len(p) and tuple(toks[:len(p)]) == p), None)
    return _WORDED_NAMES.get(names.written_key(" ".join(toks[len(ph):]))) if ph else None


def _worded_imam(rows) -> int:
    """A place every other rule left open, or took for a sentence, that is an Imam's name behind such words: ``e["auto"]`` with rule
    ``worded_imam`` (all 262 sure places of v02 written so are that Imam, 2026-12-28). A researcher's «no narrator» stays."""
    n = 0
    for _, _, places, _ in rows:
        for e in places:
            if e["kind"] != "name" or any(e.get(x) for x in ("exact", "auto", "sugg")) or e.get("frag") not in (None, False, True, "wording"):
                continue
            pid = worded_imam(e["name"])
            if pid and (not e.get("amb") or pid in e["amb"]):
                e.pop("frag", None)                                     # («من كلام أمير المؤمنين» was dropped as a sentence, and the Imam with it)
                e["auto"] = dict(id=pid, rule="worded_imam", n=1, tot=1, src="worded_imam", prec=WORDED_PREC)
                n += 1
    return n


OPENING_PREC = 0.79          # not an Imam: 64 of 81 are the last man of Noor's own isnad; an Imam (98%) keeps the level of the rule that read his name
SUGG_FA["opening"] = ("نامِ او در سند نیست و از نخستین واژه‌های متن خوانده شده است («سمعت …»، «سألت …»): شخص با قاعده‌های نام شناخته شده، "
                      "ولی این‌که حلقه‌ی بعدیِ سند باشد احتمالی است")


def _opening_unsure(rows) -> int:
    """The person of ``_with_opening`` who is no Imam: whoever the rules read him as is a suggestion. Returns how many sure links that took back."""
    n = 0
    for _, _, places, _ in rows:
        for e in places:
            a = e.get("auto")
            if e.get("opening") and not e.get("stated") and (e.get("led") or not e.get("imam_hint")) and a:
                e["sugg"] = dict(id=a["id"], rule="opening", src="opening", prec=OPENING_PREC, ev=dict(read=a["rule"], **({"bare": e["bare"]} if e.get("bare") else {})))
                del e["auto"]
                n += 1
    return n


MANUAL_UNSURE_PREC = 0.8            # not measured: what a reader who was not sure put on a name by hand
SUGG_FA["manual_unsure"] = ("این نام با دست به این شخص رسانده شده، ولی خواننده مطمئن نبوده است (data/manual_names.json، «unsure»): "
                            "پیشنهاد است، برای جایی که هیچ قاعده‌ی دیگری چیزی نگفته")


def _manual_unsure(rows) -> int:
    """The hand rules whose reader was not sure (``"unsure": true`` on a name or on a place rule of ``manual_names.json``): a suggestion
    (rule ``manual_unsure``), and only for a place nothing else decided or suggested."""
    n = 0
    for ch, rec, places, ks in rows:
        book = (rec or {}).get("book")
        for j, (e, k) in enumerate(zip(places, ks)):
            if e.get("exact") or e.get("auto") or e.get("sugg") or e.get("frag") or e["kind"] not in ("name", "relative"):
                continue
            i = _manual_place(k, book, j, ks, unsure=True) if k in MANUAL_PLACES else None
            v = MANUAL_NAMES.get(k)
            if not i and e["kind"] == "name" and isinstance(v, dict) and v.get("unsure") and ("books" not in v or book in v["books"]):
                i = v["id"]
            if i and (not e.get("amb") or i in e["amb"]):
                e["sugg"] = dict(id=i, rule="manual_unsure", src="manual", prec=MANUAL_UNSURE_PREC)
                n += 1
    return n


def _school_imams(rows) -> int:
    """«روى الإمام أحمد»: the title «الإمام» before the name of the head of a school of the Sunnis (a short table in sanad_terms.json,
    ``school_imams``) is that person; «أحمد» alone is anybody. ``e["auto"]`` with rule ``school_imam``."""
    n = 0
    for ch, _, places, _ in rows:
        for e in places:
            if e.get("exact") or e.get("auto") or e["kind"] != "name":
                continue
            parts = clean_parts(e["name"])
            key = norm(parts[0]) if parts else ""
            pid = SCHOOL_IMAMS.get(key)
            rule = "school_imam"
            if not pid:
                pid, rule = IMAM_TITLES.get(key), "imam_title"
            if pid:
                e["auto"] = dict(id=pid, rule=rule, n=1, tot=1, src="table", prec=0.99)
                n += 1
    return n


AUTHOR_TITLES = {"شيخ", "فقيه", "امام", "علامه", "محقق", "استاد", "حافظ"}
AUTHOR_KUNYA = {"ابو", "ابي", "ام"}
AUTO_SRC_FA["author"] = "گردآورنده در سندِ خودش نام خود را نوشته («حدثنا الشيخ الفقيه أبو جعفر محمد بن علي بن …»): همه‌ی واژه‌های نامش به همان ترتیب، از آغازِ نام"


def _author_again(rows) -> int:
    """The author naming himself at the head of his own isnad («حدثنا الشيخ الفقيه أبو جعفر محمد بن علي بن الحسين بن موسى بن بابويه القمي»
    in the Amali) is the collector: the first place after a collector the databases know, whose written name (after titles and the kunya)
    begins with the collector's first word and holds the others of his name in order («محمد بن عبد الله بن جعفر الحميري» is the son
    of «عبد الله بن جعفر الحميري», not he). At least three name words. ``e["auto"]`` with rule ``author_again``; the graph drops the repeat."""
    n = 0
    for ch, _, places, _ in rows:
        col = next((e for e in ch["elems"] if e.get("role") == "collector" and e.get("exact")), None)
        if col is None or not places or places[0].get("exact") or places[0].get("auto") or places[0]["kind"] != "name":
            continue
        need = name_tokens(_label(col["exact"]))
        parts = clean_parts(places[0]["name"])
        have = name_tokens(parts[0]) if parts else []
        while have and have[0] in AUTHOR_TITLES:
            have = have[1:]
        if len(have) > 2 and have[0] in AUTHOR_KUNYA:
            have = have[2:]
        if len(need) < 3 or have[:1] != need[:1]:
            continue
        it = iter(have)
        if all(w in it for w in need):                           # need is a subsequence of have
            places[0]["auto"] = dict(id=col["exact"], rule="author_again", n=1, tot=1, src="author", prec=0.99)
            n += 1
    return n


CITED_NAMES = {names.written_key(k): v for k, v in sanad_parse._DATA["cited_names"].items()}
PROPHET_TITLES = {names.written_key(x) for x in ("رسول الله", "النبي", "نبي الله", "الرسول", "النبي الأكرم", "رسول الله ص")}
SUGG_FA["cited_source"] = "«الشيخ في التهذيب»: نویسنده‌ی کتابی که نام برده شده است"
SUGG_FA["cited_name"] = "نامِ مؤلفی که در فهرست «روى مسلم والترمذي …» یا یادداشتِ منبع آمده؛ شخص از جدولِ نام‌های مشهور"
IMAM_LINEAGE = {names.written_key(k): v for k, v in sanad_parse._DATA["imam_lineage"].items()}
IMAM_KUNYA_END = {names.written_key(k): v for k, v in sanad_parse._DATA["imam_kunya_end"].items()}
AUTO_RULE_FA.update(imam_lineage="امام با نام و نامِ پدرش («جعفر بن محمد») و پس از او «عن أبيه» یا پایانِ سند: در سندهای نور ۹۹٫۹٪ همان امام",
                    imam_kunya_end="کنیه‌ی امام در پایانِ سندِ شیعه: همان امام (نور: أبو عبد الله ۹۹٫۸٪، أبو محمد ۹۹٪، أبو إبراهیم ۱۰۰٪)",
                    imam_title="امام با لقب و لقبِ «الإمام» / «امام»")
AUTO_SRC_FA["pattern"] = "قاعده‌ی الگوی سند (امام با نام و نامِ پدر، کنیه‌ی امام در پایان سند، نویسنده در سندِ خودش، «أبي» پس از نویسنده)"
SUGG_FA.update(
    one_of_two="«أحدهما (ع)» در سندهای شیعه یکی از دو امامِ نامبرده‌شده است (باقر یا صادق)؛ پیشنهاد: «معصوم نامشخص»",
    imam_kunya_end="کنیه‌ی «أبو جعفر» در پایان سندِ شیعه در سندهای پیوندخورده‌ی نور ۹۷٪ باقر است",
    author_self="نویسنده در سندِ خودش با کنیه‌اش آمده («حدثنا أبو بكر» در مصنف ابن أبي شيبة)",
    author_father="«أبي» در آغاز سندِ نویسنده پدرِ خودِ اوست، به شمارش پایگاه‌ها",
    cited_author="نامِ نویسنده‌ای که کتابش در پایگاه هست و جز او کسی با این نام نیست، در آغاز سند")
_CITED: Optional[Dict[str, list]] = None


# authors no book of the corpus is by, first in a Sunni book: Shirawayh, whose al-Firdaws Kanz al-'Ummal cites a thousand times; «الشيرازي في الألقاب»
CITED_MORE = {("ديلمي",): ("kg:75570", 509), ("شيرازي",): ("kg:9906", 411)}
CITED_YEARS, CITED_YEARS_LONG = 70, 100
_HEARD = re.compile(r"(?:^| )(?:حدث|اخبر|انبا|سمع|ثنا$|نا$|انا$)")        # «حدثنا أبو الحسن الفارسي»: the author's teacher, nobody he cites


def _cited_index() -> Dict[str, list]:
    """{word: [(person id, the words of his name in order, death year)]} over the authors table (``authors.json``): authors with exactly one database person and no doubt."""
    global _CITED
    if _CITED is None:
        out: Dict[str, list] = defaultdict(list)
        try:
            for a in json.load(open(authors.AUTHORS_JSON, encoding="utf-8"))["authors"].values():
                if len(a.get("ids") or []) == 1 and not a.get("ambiguous"):
                    ts = authors.toks(a["author"])
                    for t in set(ts):
                        out[t].append((a["ids"][0], ts, a.get("death")))
        except OSError:
            pass
        for ts, (pid, year) in CITED_MORE.items():
            for t in ts:
                out[t].append((pid, ts, year))
        _CITED = out
    return _CITED


def _nisba(t: str) -> bool:
    return len(t) > 4 and t[-1] in "يی"


def _cited_man(toks: Sequence[str], sunni: bool, year) -> Optional[str]:
    """The author a book of the year ``year`` (its author's death) cites by these words. They stand in his name in this order («علي بن عبد الله» is not «عبد الله بن علي»), and he was dead before the citing author could
    hear him: who stands first in an author's own isnad is his teacher («أبو بكر النيسابوري» in al-Daraqutni is not Ibn al-Mundhir). A name of several words needs the word of his town or tribe. None: nobody, or several."""
    try:
        year = int(float(year or 0))
    except (TypeError, ValueError):
        return None
    if not toks or not year or not (_nisba(toks[-1]) and len(toks) != 2 or len(toks) == 2 and toks[0] == "ابو" and _nisba(toks[1])):
        return None
    need = CITED_YEARS if len(toks) == 1 else 0 if len(toks) > 3 and toks[0] == "ابو" else CITED_YEARS_LONG
    more = CITED_MORE.get(tuple(toks))
    if sunni and more and year - more[1] >= need:
        return more[0]
    ids = set()
    for pid, ts, died in _cited_index().get(toks[0], ()):
        it = iter(ts)
        if all(t in it for t in toks) and not (sunni and pid.startswith("noor:")):
            died = died or _death(pid)
            if died and year - int(died) >= need:
                ids.add(pid)
    return next(iter(ids)) if len(ids) == 1 else None


def _written_for(pid: str, k: str, need: int = 10) -> bool:
    """The databases' isnads write the name ``k`` for this person in at least ``need`` hadiths."""
    db, _, raw = pid.partition(":")
    return any(str(p) == raw and n >= need for p, n in names.persons_written(db, k, 12)) if db in ("noor", "kg") else False


_TITLES: Optional[list] = None
_SRC_CACHE: Dict[str, Optional[str]] = {}


def _title_tokens(s: str) -> frozenset:
    return frozenset(t[1:] if t.startswith("ا") and len(t) > 4 else t for t in (bare(x) for x in names.written_key(re.sub(r"\([^)]*\)", " ", s)).split()))


def _source_title(rec: Optional[dict]) -> Optional[Tuple[str, bool]]:
    """The source a note names at the head of an isnad: the bracketed title of a Bihar-style citation («ل، [الخصال]، …»), else the words before the
    first comma when they are exactly the title of a book («المحاسن، عن أبيه»)."""
    global _TITLES
    sanad = (rec or {}).get("sanad") or ""
    m = re.match(r"^\s*[^\[]{0,40}\[\s*([^\]]{3,60}?)\s*\]", sanad)
    if m:
        return m.group(1), True
    m = re.match(r"^[\s\d\-–/]*([^،\[\]:]{3,40}?)\s*،", sanad)
    return (m.group(1), False) if m else None


def _source_author(rec: Optional[dict]) -> Optional[str]:
    """The person who wrote the source a citation names, from its title against the books of ``books_meta.json`` and the authors table: the books
    whose title is exactly the words (else the ones that contain them), the author most of them have (at least 80% of those with a known person)."""
    global _TITLES
    got_t = _source_title(rec)
    if not got_t:
        return None
    t, bracket = got_t
    shia = ((rec or {}).get("tradition") or "shia") != "sunni"
    t = ("[" if bracket else "") + ("s:" if shia else "k:") + t
    if t not in _SRC_CACHE:
        if _TITLES is None:
            _TITLES = []
            try:
                for b in json.load(open(config.BOOKS_META, encoding="utf-8")).values():
                    if b.get("author") and b.get("title"):
                        _TITLES.append((_title_tokens(b["title"]), b["author"], b.get("death")))
            except OSError:
                pass
        want = _title_tokens(t.lstrip("[")[2:])
        ids: Dict[str, int] = defaultdict(int)
        for exact in (True, False) if bracket else (True,):
            for toks, au, dth in _TITLES:
                if want and (toks == want if exact else want <= toks):
                    got = authors.lookup(au, dth) if dth else None
                    if got and got.get("ids"):
                        mine = [i for i in got["ids"] if i.startswith("noor:" if shia else "kg:")]
                        if mine:
                            ids[mine[0]] += 1
            if ids:
                break
        best = max(ids.items(), key=lambda x: x[1]) if ids else None
        _SRC_CACHE[t] = best[0] if best and best[1] >= 0.8 * sum(ids.values()) else None
    return _SRC_CACHE[t]


JOINT_MARGIN, JOINT_PREC, JOINT_POOL = 4.0, 0.97, 12
SUGG_FA["chain_joint"] = "با درنظرگرفتن همه‌ی راویانِ سند با هم (هر نام: چند بار برای هر شخص نوشته شده؛ هر دو راویِ کنارِ هم: چند بار استاد و شاگردند)، این شخص با فاصله‌ی روشن از نامزد بعدی بهترین است"


def _joint(rows, trad: Dict[str, str]) -> int:
    """The chain read as a whole: for the open places of a run of names, every person the name is written for (``names.persons_written``, with
    the place's own candidates) and how often two neighbours are teacher and student in the databases' chains (``neighbours.around``); a place
    keeps the person that is best in the best reading of the whole run, when the best reading that gives the place another person is at least
    ``JOINT_MARGIN`` (natural log) worse. Settled places (exact / automatic) are fixed. Measured on v02's chains that carry ids, with the
    books left out and a chain that occurs in several books counted once: a margin of 4 or more right in 97% (4), 99.6% (5), 100% (9+) of
    the places, whether all the places of the chain were open or only the one. ``e["sugg"]`` rule ``chain_joint``: a suggestion."""
    import math
    n = 0
    for ch, rec, places, ks in rows:
        order = ("noor", "kg") if (trad.get(ch["wid"]) or ch.get("tradition") or "shia") != "sunni" else ("kg", "noor")
        states: List[Optional[List[Tuple[str, float, int]]]] = []
        for e, k in zip(places, ks):
            pid = e.get("exact") or (e["auto"]["id"] if e.get("auto") else None)
            if pid:
                states.append([(pid, 0.0, 1)])
            elif e.get("sugg") and (e["sugg"].get("prec") or 0) >= 0.99:
                states.append([(e["sugg"]["id"], 0.0, 1)])           # a suggestion this sure stands for the person
            elif e["kind"] != "name" or e.get("frag") or not k:
                states.append(None)
            else:
                pool = None
                for db in order:
                    written = dict(names.persons_written(db, k, JOINT_POOL))
                    cands = {c["id"] for c in e["cands"][:6] if c["id"].startswith(db + ":")}
                    ids = {f"{db}:{p}": w for p, w in written.items()}
                    for c in cands:
                        ids.setdefault(c, 0)
                    if e.get("amb"):
                        ids = {i: w for i, w in ids.items() if i in e["amb"]}
                    if ids:
                        tot = sum(ids.values()) + 0.5 * len(ids)
                        pool = [(i, math.log((w + 0.5) / tot), w) for i, w in ids.items()]
                        break
                states.append(pool)
        i = 0
        while i < len(places):
            if states[i] is None:
                i += 1
                continue
            j = i
            while j < len(places) and states[j] is not None:
                j += 1
            seg = states[i:j]
            if len(seg) > 1 and any(not (e.get("exact") or e.get("auto")) for e in places[i:j]):
                n += _decode_run(places[i:j], seg, math)
            i = j
    return n


def _pair_w(a: str, b: str, math) -> float:
    if a.split(":")[0] != b.split(":")[0]:
        return 0.0
    return math.log(1 + neighbours.around(a)[0].get(b, 0))


def _decode_run(pl: list, seg: list, math) -> int:
    m = len(seg)
    F = [[x[1] for x in seg[0]]]
    for t in range(1, m):
        F.append([c[1] + max(F[t - 1][q] + _pair_w(p[0], c[0], math) for q, p in enumerate(seg[t - 1])) for c in seg[t]])
    B = [None] * m
    B[m - 1] = [0.0] * len(seg[m - 1])
    for t in range(m - 2, -1, -1):
        B[t] = [max(seg[t + 1][q][1] + _pair_w(p[0], seg[t + 1][q][0], math) + B[t + 1][q] for q in range(len(seg[t + 1]))) for p in seg[t]]
    n = 0
    for t, e in enumerate(pl):
        if e.get("exact") or e.get("auto") or len(seg[t]) < 1:
            continue
        mm = sorted(((F[t][q] + B[t][q], seg[t][q]) for q in range(len(seg[t]))), key=lambda x: -x[0])
        best = mm[0][1]
        margin = mm[0][0] - mm[1][0] if len(mm) > 1 else None
        if margin is None:
            ok = best[2] >= 3                                   # the only person this name is ever written for, in at least 3 hadiths
        else:
            ok = margin >= JOINT_MARGIN
        if ok and not e.get("sugg") and (not e.get("amb") or best[0] in e["amb"]):
            e["sugg"] = dict(id=best[0], rule="chain_joint", n=best[2], tot=best[2], src=best[0].split(":")[0], prec=JOINT_PREC if margin is not None else 0.97,
                             margin=None if margin is None else round(margin, 2))
            n += 1
    return n


def _cited_sources(rows, trad: Dict[str, str]) -> None:
    """«الشيخ في التهذيب، بإسناده عن …»: a title («الشيخ», «القمي») and the book the next place's words name (``فی`` + title) is the author of
    that book (suggestion ``cited_source``). The places are read from the chain's elements: «الشيخ» is a title for ``not_a_name``."""
    for ch, rec, _, _ in rows:
        shia = (trad.get(ch["wid"]) or ch.get("tradition") or "shia") != "sunni"
        els = [e for e in ch["elems"] if e.get("role") != "collector" and e["kind"] != "collector"]
        for i, e in enumerate(els):
            if e.get("exact") or e.get("auto") or e.get("sugg") or e["kind"] != "name":
                continue
            nt = norm(e["name"]).split()
            tt = norm((els[i + 1].get("term") if i + 1 < len(els) else "") or "").split()
            who, book = None, None
            if "فی" in nt[1:3] and len(nt) > 2:
                who, book = nt[:nt.index("فی")], nt[nt.index("فی") + 1:]
            elif tt[:1] == ["فی"] and len(nt) <= 2:
                who, book = nt, tt[1:]
            if who and book:
                cut = next((j for j, t in enumerate(book) if t in ("باسناده", "بسنده", "عن", "قال", "و", "باسناد", "بإسناده")), len(book))
                au = _source_author({"sanad": "[" + " ".join(book[:cut][:3]) + "]", "tradition": "shia" if shia else "sunni"})
                if au and (who == ["الشیخ"] or all(bare(t) in {bare(x) for x in name_tokens(_label(au))} for t in who if t not in ("الشیخ", "السید"))):
                    e["sugg"] = dict(id=au, rule="cited_source", src="author", prec=0.85)       # the author of the book cited
                    _sugg_candidate(e)


_TERM_SKIP = sanad_parse.TRANSMIT | sanad_parse._PROCLITIC | {norm(x) for x in ("عن", "قال", "و", "انه", "ان", "باسناده", "بهذا", "الاسناد", "روينا", "معنعنا")}
AUTO_SRC_FA["term_imam"] = "میانِ این جا و جای پیش از آن نامِ امامی آمده که برچسبِ راوی نخورده («أبو البختري عن جعفر عن أبيه»): «أبيه» پدرِ همان امام است، از جدول امامان"


def _term_imam(term: Optional[str]) -> Optional[str]:
    """The Imam whose name stands at the end of the words between two places of a chain (hadith.ai's tags skip him: «… عن جعفر بن محمد عن»,
    «وبإسناده عن الصادق عن»): by his name with his father's, his laqab, or a kunya only he carries; a bare «جعفر» before «عن أبيه» is al-Sadiq."""
    w = [t for t in norm(term or "").split() if t not in _TERM_SKIP]
    for n in range(min(len(w), 5), 0, -1):
        tail = " ".join(w[-n:])
        k = names.written_key(tail)
        pid = IMAM_LINEAGE.get(k) or IMAM_TITLES.get(norm(tail)) or _LAQAB.get(title_key(tail))
        if not pid and k in IMAM_KUNYA_END and IMAM_KUNYA_END[k][1] == "auto":
            pid = IMAM_KUNYA_END[k][0]
        if not pid and k == "جعفر" and n == len(w):
            pid = _NOOR_OF_KEY.get("sadiq")
        if pid:
            return pid
    return None


KUNYA_FATHER = {names.written_key(k): v for k, v in {"أبو عبد الله": "sadiq", "أبو جعفر": "baqir", "جعفر": "sadiq", "جعفر بن محمد": "sadiq", "موسى بن جعفر": "kazim", "علي بن موسى": "rida"}.items()}
AUTO_SRC_FA["imam_kunya_father"] = "«أبو عبد الله»، «أبو جعفر»، «جعفر بن محمد»، «موسى بن جعفر» یا «علي بن موسى» که پس از او «عن أبيه» / «عن آبائه» آمده، در سند شیعی: همان امام (در سندهای نور ۵۵۰۶ از ۵۵۰۷)"


def _kunya_father(rows, trad: Dict[str, str]) -> int:
    """«جابر عن أبي جعفر عن أبيه عن جده», «عن أبي عبد الله عن أبيه»: a kunya before a relative of his in a Shia chain is al-Baqir / al-Sadiq, whoever else the names
    around him suggest (Noor's own links: 1,247 of 1,247 and 45 of 46; «جعفر [بن محمد]» 4,146 of 4,146, the other two
    68 of 68). «أبو جعفر» before «أبيه» and then a named man is 4 of 7, and one whose hearer is
    known to hear al-Jawad more often stays with the other rules."""
    n = 0
    for ch, rec, places, ks in rows:
        if (trad.get(ch["wid"]) or ch.get("tradition") or "shia") == "sunni":
            continue
        for k, e in zip(ks, places):                                   # «جده علي بن الحسين» read as his father by a copy whose places stand otherwise
            a = e.get("auto")
            if a and k in IMAM_LINEAGE and a["id"] in _INFALLIBLE_PIDS and a["id"] != IMAM_LINEAGE[k] and e["kind"] == "name" and not e.get("exact"):
                e["auto"] = dict(id=IMAM_LINEAGE[k], rule="imam_lineage", n=1, tot=1, src="table", prec=0.99)
        for i, e in enumerate(places[:-1]):
            key = KUNYA_FATHER.get(ks[i])
            nxt = places[i + 1]
            if not key or e["kind"] != "name" or e.get("exact") or e.get("frag") or nxt["kind"] != "relative":
                continue
            a = e.get("auto")
            if a and (a["id"] in _INFALLIBLE_PIDS or a.get("src") in ("manual", "gpt_research", "site")):
                continue
            fore = norm(nxt["name"]) in ("ابایه", "ابائه")
            if not fore and RELATION.get(nxt["name"]) not in ("father", "grandfather"):
                continue
            if key == "baqir" and not fore:
                then = places[i + 2] if i + 2 < len(places) else None
                if then is not None and then["kind"] != "relative":
                    continue
            prev = _vouch(places[i - 1]) if i else None
            pid = _NOOR_OF_KEY[key]
            if a and i + 2 < len(places) and places[i + 2]["kind"] == "name" and ks[i + 2] not in IMAM_LINEAGE and ks[i + 2] != "علي" and not places[i + 2].get("imam_hint"):
                continue                                               # (another man of the name and his father, who hears from a third: «جعفر بن محمد [بن مسعود] عن أبيه عن …»)
            if key == "baqir" and prev and neighbours.pairs(_NOOR_OF_KEY["jawad"], prev, None) > neighbours.pairs(pid, prev, None):
                continue
            e["auto"] = dict(id=pid, rule="imam_kunya_father", n=1, tot=1, src="imam_kunya_father", prec=0.99)
            e.pop("sugg", None)
            n += 1
    return n


STUDENT_KUNYA = {names.written_key(k): v for k, v in {"أبو الحسن": ("kazim", "rida", "hadi"), "أبو جعفر": ("baqir", "jawad"), "أبو محمد": ("askari", "sajjad", "hasan")}.items()}
STUDENT_PREC = 0.998          # Noor's bare «أبو الحسن» / «أبو جعفر» / «أبو محمد», the place itself left out of the counting: 28,489 of 28,500 when 97% of his (ten or more) are one Imam
AUTO_SRC_FA["imam_of_student"] = "«أبو الحسن» (یا «أبو جعفر»، «أبو محمد») در سند شیعی، بی‌آن‌که گفته شود کدام امام: راویِ پیش از او در سندهای دیگر دست‌کم در ۹۷٪ (ده سند یا بیشتر) از همین امام روایت کرده است"
SUGG_FA["imam_of_student"] = "«أبو الحسن» (یا «أبو جعفر»، «أبو محمد») در سند شیعی: امامی که راویِ پیش از او در سندهای دیگر بیشتر از او روایت کرده است"


AUTO_SRC_FA["cited_book"] = "نویسنده از روی کتابی که متن کنارش نام برده است: «الطبرسي في الاحتجاج» احمد بن علی، «… في مكارم الأخلاق» حسن بن فضل، «… في مشكاة الأنوار» علی بن حسن است، نه صاحبِ مجمع البیان؛ «في تفسير علي بن إبراهيم» قمی و «مسند أحمد بن حنبل» احمد بن حنبل است"
AUTO_SRC_FA["own_father_book"] = "«سمعت أبي» در کتاب‌های احمد بن حنبل به روایت پسرش عبد الله: خودِ احمد بن حنبل"
AUTO_SRC_FA["bare_hasan"] = SUGG_FA["bare_hasan"] = "«الحسن» بی «عليه السلام» در نقلِ اندرز و تفسیر («قال الحسن: يا ابن آدم …»): حسن بصری، نه امام حسن علیه‌السلام"
AUTO_SRC_FA["father_fits"] = SUGG_FA["father_fits"] = "پدرِ راوی به گفته‌ی نامِ خودش («أحمد بن محمد بن عيسى» ← «محمد بن عيسى»)؛ کسی که همسایه‌ها پیش می‌نهادند نام دیگری داشت"
_TABRISI = {norm("الاحتجاج"): "noor:562", norm("احتجاج"): "noor:562", norm("المكارم"): "noor:1066", norm("مكارم"): "noor:1066", norm("مشكاة"): "wiki:6b905d4b8e83", norm("المشكاة"): "wiki:6b905d4b8e83"}
_WROTE = {tuple(norm(k).split()): ({norm(b), norm("ال" + b)}, pid) for k, b, pid in (("علي بن إبراهيم", "تفسير", "noor:3915"), ("أحمد بن حنبل", "مسند", "kg:488"))}
_MURSHID, _MURSHID_BOOKS, _IBN_TAWUS = "kg:63872", ("rezwan32020", "angel10181", "angel78392"), "noor:4234"      # (al-Amali of al-Murshad bi-llah Yahya b. al-Husayn; Ibn Tawus in the other Shia books)
AUTO_SRC_FA["the_sayyid"] = "«السيد» در امالیِ المرشد بالله («وبه قال السيد: أخبرنا …»): خودِ او، یحیی بن حسین"
SUGG_FA["the_sayyid"] = "«السيد» به‌تنهایی و بی «عليه السلام» در کتاب‌های شیعی («قال السيد: روينا بإسنادنا …»): سید ابن طاوس"
_BASRI = "noor:1035"
_MUFID_WORDS = {norm(x) for x in ("الشيخ", "السعيد", "الإمام", "الأجل", "شيخنا", "الفقيه", "أبو", "أبي", "أبا", "عبد", "الله", "المفيد")}
_AHMAD = "kg:488"


_KAFI_SHORT = {norm("محمد"): "noor:5698", norm("علي"): "noor:3915"}


def _said_here(rows) -> int:
    """What the text itself says of a name that is somebody else nearly everywhere: the book named beside «الطبرسي», «أبي» in the books of Ahmad b. Hanbal."""
    n = 0
    for ch, rec, places, ks in rows:
        toks = None
        x = next((x for x, e in enumerate(ch["elems"][:-1]) if e.get("cited") and e["exact"] == "noor:5717"), None)      # («الكافي محمد عن أحمد …»: al-Fayd's and al-Majlisi's short names of al-Kulayni's teachers)
        e = ch["elems"][x + 1] if x is not None else None
        if e is not None and e["kind"] == "name" and not e.get("exact"):
            w = [t for t in norm(e["name"] or "").split() if not re.search(r"\d", t) and t not in BOOKISH]
            pid = _KAFI_SHORT.get(w[0]) if len(w) == 1 else None
            if pid == "noor:3915" and (norm((ch["elems"][x + 2]["name"] if x + 2 < len(ch["elems"]) else "") or "").split() or [""])[0] == norm("سهل"):
                pid = "noor:4219"                                                # («علي عن سهل»: Ali b. Muhammad Allan)
            if pid:
                e.pop("sugg", None)
                e["auto"] = dict(id=pid, rule="abbreviation", n=1, tot=1, src="abbreviation", prec=0.98)
                n += 1
        for i, e in enumerate(places):
            if i and e["kind"] == "name" and not e.get("exact") and norm(e["name"] or "") == norm("النخعي") and norm(places[i - 1]["name"] or "") == norm("الأسدي") and (rec or {}).get("tradition") == "shia":
                e.pop("sugg", None)                                              # («الأسدي عن النخعي عن النوفلي»: al-Majlisi's short names of al-Saduq's isnads; in full «محمد بن أبي عبد الله الأسدي عن موسى بن عمران النخعي»)
                e["auto"] = dict(id="noor:5960", rule="abbreviation", n=1, tot=1, src="abbreviation", prec=0.98)
                n += 1
            if e["kind"] == "name" and not e.get("exact") and norm(e.get("clean") or e["name"] or "") in (norm("السيد"), norm("سيد")) and (e.get("auto") or e.get("sugg") or {}).get("id", _NOOR_OF_KEY["mahdi"]) in (_NOOR_OF_KEY["mahdi"], _MURSHID):
                for y in ("auto", "sugg"):
                    e.pop(y, None)
                if str((rec or {}).get("book") or "") in _MURSHID_BOOKS:
                    e["auto"] = dict(id=_MURSHID, rule="the_sayyid", n=1, tot=1, src="the_sayyid", prec=0.97)
                n += 1
            if e.get("exact") or e.get("auto"):
                continue
            w = norm(e["name"] or "").split()
            if e["kind"] == "name" and w and len(w) <= 5 and any(x.endswith(norm("طبرسي")) for x in w) and not {norm("علي"), norm("الفضل")} & set(w):
                toks = norm((rec or {}).get("sanad") or "").split() if toks is None else toks
                for x in (x for x, y in enumerate(toks) if y.endswith(norm("طبرسي"))):
                    pid = next((_TABRISI[y] for d in (1, 2, 3) for y in (toks[x + d:x + d + 1] + toks[max(0, x - d):max(0, x - d) + 1]) if y in _TABRISI), None)
                    if pid:
                        e["auto"] = dict(id=pid, rule="cited_book", n=1, tot=1, src="cited_book", prec=0.97)
                        n += 1
                        break
            elif e["kind"] == "name" and tuple(w) in _CITED_MEN:
                toks = norm((rec or {}).get("sanad") or "").split() if toks is None else toks
                two = lambda x: toks[x] == norm("في") and toks[x - 1] in _CITING                     # («روينا في كتاب ابن السني»)
                early = int(re.sub(r"\D", "", str((rec or {}).get("death") or "").split(".")[0]) or 9999) < _CITED_DIED[_CITED_MEN[tuple(w)]] - 5      # («أخرج ابن جرير» is a compiler in any book: a modern editor's note)
                if any(toks[x:x + len(w)] == w and (toks[x - 1] in _CITING and not (early and toks[x - 1] in _RELATED) or x > 2 and toks[x - 1] == norm("كتاب") and two(x - 2)) for x in range(1, len(toks))):
                    e["auto"] = dict(id=_CITED_MEN[tuple(w)], rule="cited_collector", n=1, tot=1, src="cited_collector", prec=0.98)
                    n += 1
            elif e["kind"] == "name" and tuple(w) in _WROTE:
                toks = norm((rec or {}).get("sanad") or "").split() if toks is None else toks
                books, pid = _WROTE[tuple(w)]
                if any(toks[x - 1] in books and toks[x:x + len(w)] == w for x in range(1, len(toks))):
                    e["auto"] = dict(id=pid, rule="cited_book", n=1, tot=1, src="cited_book", prec=0.98)
                    n += 1
            elif e["kind"] == "name" and norm("المفيد") in w and len(w) > 1 and not set(w) - _MUFID_WORDS and (rec or {}).get("tradition") == "shia":
                e["auto"] = dict(id="noor:5604", rule="cited_book", n=1, tot=1, src="cited_book", prec=0.98)
                n += 1
        if places and places[0]["kind"] == "relative" and not places[0].get("exact") and norm(places[0]["name"] or "") == norm("أبي"):
            who = [e for e in ch["elems"] if e.get("role") == "collector"]
            if who and _AHMAD in (who[0].get("exact"), (who[0].get("auto") or {}).get("id")):
                places[0].pop("sugg", None)
                places[0]["auto"] = dict(id=_AHMAD, rule="own_father_book", n=1, tot=1, src="own_father_book", prec=0.99)
                n += 1
    return n


def _bare_sayyid(rows) -> int:
    """«السيد» without «عليه السلام» is not the twelfth Imam, whom Noor writes so in a few prayers: Ibn Tawus (suggestion)."""
    n = 0
    for ch, rec, places, ks in rows:
        for e in places:
            if e["kind"] != "name" or e.get("exact") or norm(e.get("clean") or e["name"] or "") not in (norm("السيد"), norm("سيد")) or (e.get("auto") or e.get("sugg") or {}).get("id") != _NOOR_OF_KEY["mahdi"]:
                continue
            for y in ("auto", "sugg"):
                e.pop(y, None)
            if (rec or {}).get("tradition") == "shia":
                e["sugg"] = dict(id=_IBN_TAWUS, rule="the_sayyid", src="the_sayyid", prec=0.8)
            n += 1
    return n


def _bare_hasan(rows, trad: Dict[str, str]) -> int:
    """«قال الحسن: يا ابن آدم …» in a Shia book: without «عليه السلام» he is al-Hasan al-Basri (read: 24 of 25), not the Imam."""
    n, me = 0, _NOOR_OF_KEY["hasan"]
    for ch, rec, places, ks in rows:
        for i, e in enumerate(places):
            a = e.get("auto") or e.get("sugg") or {}
            if a.get("id") != me or e.get("exact") or e.get("imam_hint") or norm(e["name"] or "") != norm("الحسن") or i + 1 < len(places) and i:
                continue
            t = norm(f"{(rec or {}).get('sanad') or ''} {((rec or {}).get('matn') or '')[:200]}").split()
            x = next((x for x, y in enumerate(t) if y == norm("الحسن") and (not x or t[x - 1] in _HASAN_SAYS)), None)
            if x is None or set(t[x + 1:x + 6]) & _HASAN_HON or norm("والحسين") in t or norm("الحسين") in t:
                continue
            for y in ("auto", "sugg"):
                e.pop(y, None)
            e["sugg"] = dict(id=_BASRI, rule="bare_hasan", src="bare_hasan", prec=0.9)
            n += 1
    return n


_HASAN_SAYS = {norm(x) for x in ("عن", "قال", "وقال", "وعن", "و", "ان", "روى", "كان", "يقول")}
_HASAN_HON = {norm(x) for x in ("عليه", "عليهم", "عليهما", "صلوات", "سلام", "ع", "ابن", "بن", "رضي")} - {norm("ابن")}


def _father_fits(rows) -> int:
    """A likely «أبيه» whose own name is not the name the son's says («أحمد بن محمد بن عيسى عن أبيه» is no محمد بن أبي عمير): the father his name gives."""
    n = 0
    first = lambda s: re.sub("^ال", "", (norm(s or "").split() or [""])[0])[:4]
    for _, _, places, _ in rows:
        for i in range(1, len(places)):
            e, p = places[i], places[i - 1]
            if e["kind"] != "relative" or e.get("exact") or e.get("auto") or not e.get("sugg") or RELATION.get(norm(e["name"] or "")) != "father":
                continue
            who = _vouch(p)
            if not who or who in _INFALLIBLE_PIDS or not who.startswith(("noor:", "kg:")) or p["kind"] != "name":
                continue
            rest = (_label(who) or "").split(" بن ")[1:]
            if not rest or norm(rest[0]).split()[:1] in ([norm("أبي")], [norm("أبو")]) or norm(_label(e["sugg"]["id"]) or "").split()[:1] in ([norm("أبو")], [norm("أبي")]) or first(rest[0]) == first(_label(e["sugg"]["id"])):
                continue
            f = _father_by_name(who)
            if f and f != e["sugg"]["id"]:
                e["sugg"] = dict(id=f, rule="father_fits", src="father_fits", prec=0.95)
                n += 1
    return n


try:
    with open(os.path.join(os.path.dirname(__file__), "data", "fathers.json"), encoding="utf-8") as _fh:
        FATHERS: Dict[str, list] = json.load(_fh)["fathers"]      # son -> [father, places the sources link] (build/fathers.py)
except (FileNotFoundError, ValueError):
    FATHERS = {}
FATHER_KNOWN_PREC = 0.999
AUTO_SRC_FA["father_known"] = SUGG_FA["father_known"] = ("پدرِ راویِ پیش از این جا، به شمارشِ جاهایی که نور یا hadith.ai خودشان «أبيه» را پس از همین راوی به شخصی پیوند داده‌اند "
                                                         "(data/fathers.json؛ ۹۹٫۹٪ با کنار گذاشتنِ هر جا)")
_FATHER_COUNTED = {"father_of_prev", "father_by_name", "father_by_line", "father_fits", "text_twin", "default", "book_name", "book_p", "book_n", "corpus_name", "corpus_p",
                   "corpus_n", "chain_joint", "adj", "adj_one", "sister_name"}     # (not «family» / «ctx3»: they know the second man of «أحمد وعلي بن إبراهيم عن أبيه جميعا»)


CLASH_YEARS, CLASH_PAIRS = 60, 3
_CLASH_KEEPS = {"gpt_research_unsure", "sister_name", "manual_unsure", "stated", "opening", "one_of_two"}      # (found by reading, or not by the neighbours)


@lru_cache(maxsize=200000)
def _death(pid: str) -> Optional[int]:
    """A person's death year (data/death_years.json before the databases)."""
    global _DEATH_FIX
    if _DEATH_FIX is None:
        with open(os.path.join(os.path.dirname(__file__), "data", "death_years.json"), encoding="utf-8") as f:
            _DEATH_FIX = {i: x["year"] for k, x in json.load(f)["persons"].items() for i in [k] + list(x.get("also") or [])}
    if pid in _DEATH_FIX:
        return _DEATH_FIX[pid]
    db, _, raw = pid.partition(":")
    if not raw.isdigit():
        return None
    if db == "noor":
        ds = authors.noor_deaths().get(int(raw))
        return max(ds) if ds and max(ds) - min(ds) <= 5 else None
    try:
        r = corpus.conn("kg").execute("select death_year from rawis where id=?", (int(raw),)).fetchone()
        return int(r[0]) if r and r[0] else None
    except (sqlite3.Error, ValueError):
        return None


_DEATH_FIX: Optional[dict] = None


try:
    # written name -> {person: "slip" | "no"}: whom the name does not name, by the sources' own links (build/refused_names.py)
    with open(os.path.join(os.path.dirname(__file__), "data", "refused_names.json"), encoding="utf-8") as _fh:
        REFUSED: Dict[str, Dict[str, str]] = json.load(_fh)
except (FileNotFoundError, ValueError):
    REFUSED = {}
_OWN_WORD = {"manual", "manual_place", "manual_unsure", "gpt_research", "gpt_research_unsure", "gpt_cited", "stated", "like_written", "book_cited"}


def _not_him(e: dict, k: str, got: dict) -> bool:
    """Is the person refused for this written name («محمد بن قيس», and a copy has محمد بن مسلم at the place)? One a letter or two away is kept in
    mind: when nothing else is found, he stays as a suggestion (``_refused``)."""
    v = (REFUSED.get(k) or {}).get(got["id"])
    if v == "slip" and "slip" not in e:
        e["slip"] = got
    return bool(v)


def _refused(rows, again=None) -> int:
    """The persons a later rule gave to a name that does not name them are taken back; a slip of the pen becomes a suggestion. Returns how many
    places are no longer sure."""
    n, gone = 0, 0
    for _, _, places, ks in rows:
        for e, k in zip(places, ks):
            for x in ("auto", "sugg"):
                g = e.get(x)
                if g and not e.get("exact") and g["rule"] not in _OWN_WORD and _not_him(e, k, g):
                    del e[x]
                    gone += 1
                    n += x == "auto"
    if gone and again:
        again(rows)
    for _, _, places, ks in rows:
        for e, k in zip(places, ks):
            g = e.pop("slip", None)
            if g and not (e.get("exact") or e.get("auto") or e.get("sugg") or e.get("frag")):
                e["sugg"] = dict(g, prec=SISTER_NAME_PREC)
    return n


def clashes(a: str, p: str, b: str) -> bool:
    """Did ``p`` live in another time than ``a``, who would have heard from him, and ``b``, from whom he would have heard?"""
    ya, yb, y = _death(a), _death(b), _death(p)
    if ya is None or yb is None or y is None or not -20 <= ya - yb <= 150 or not (yb - y > CLASH_YEARS or y - ya > CLASH_YEARS):
        return False
    return neighbours.pairs(p, a, b) < CLASH_PAIRS                               # (else they do belong together: it is the order of the isnad that is broken)


def _clashing(rows) -> int:
    """A suggestion between two settled neighbours who fit each other in time, while he fits neither: he died more than ``CLASH_YEARS`` before the
    man he would have heard from, or after the man who would have heard from him, and the databases (nearly) never have him beside either
    («حميد» between a pupil and النضر بن شميل is not حميد الطويل). The name is left open."""
    n = 0
    for _, _, places, _ in rows:
        for i in range(1, len(places) - 1):
            e = places[i]
            s = e.get("sugg")
            if not s or e.get("exact") or e.get("auto") or e["kind"] != "name" or s["rule"] in _CLASH_KEEPS or places[i - 1].get("role") == "collector":
                continue
            a, b = _vouch(places[i - 1]), _vouch(places[i + 1])
            if not a or not b or a == s["id"] or b == s["id"]:
                continue
            if not clashes(a, s["id"], b) or sum(((x.get("exact") or (x.get("auto") or x.get("sugg") or {}).get("id")) == s["id"]) for x in places) > 1:
                continue                                                         # («… حجاج الأسود، قال مؤمل: وكان رجلا صالحا»: he is named before too)
            del e["sugg"]
            n += 1
    return n


LATE_YEARS = 100
_BY_NAME = {"clear_lead", "wide_lead", "wide_lead_weak", "wide_lead_dots", "wide_like", "wide_like_weak", "wide_like_name", "like_written", "default", "corpus_name", "adj", "adj_one", "alike_one_side", "new_person", "new_person_low"}


def _too_late(rows) -> int:
    """A man the name alone (or one neighbour) gave, who died more than ``LATE_YEARS`` after the author of the book, while nobody else of the isnad did («أبو بكر الرازي» in al-Bayhaqi is not one of the year 786). Those who
    hand a book down died after its author too, but they stand together at its head, or within 150 years with their full names («الشيخ الإمام أبو طاهر السلفي»). The name is left open."""
    n = 0
    for _, rec, places, _ in rows:
        try:
            year = int(float((rec or {}).get("death") or 0))
        except (TypeError, ValueError):
            continue
        if not year:
            continue
        late = []
        for e in places:
            died = _death(e.get("exact") or (e.get("auto") or e.get("sugg") or {}).get("id") or "")
            if died and died > year + LATE_YEARS:
                late.append(e)
                full = died <= year + 1.5 * LATE_YEARS and len(norm(e["name"] or "").split()) > 3
        if len(late) == 1 and not full and not late[0].get("exact") and (late[0].get("auto") or late[0].get("sugg"))["rule"] in _BY_NAME:
            n += bool(late[0].pop("auto", None))
            late[0].pop("sugg", None)
    return n


def _right_after(text: str, son: str, rel: str) -> bool:
    """Does «أبيه» stand directly after the son in the text, with nothing but a word or two of transmission between?"""
    s, r = norm(son or "").split(), norm(rel or "").split()[:1]
    t = text.split()
    if not s or not r:
        return False
    return any(t[i:i + len(s)] == s and any(t[i + len(s) + g:i + len(s) + g + 1] == r and not any(x.startswith(norm("و")) and x not in _AFTER_SON for x in t[i + len(s):i + len(s) + g])
                                            for g in (1, 2, 3)) for i in range(len(t) - len(s)))


_AFTER_SON = {norm(x) for x in ("وحدثني", "وحدثنا", "وأخبرني")}


def _father_known(rows) -> int:
    """«أبيه» right after a settled narrator whose father the sources' own links give (``FATHERS``), read as another man or as nobody: his father.
    A man of the other database is left alone: he is mostly the same man under his other record."""
    n = 0
    for _, rec, places, _ in rows:
        text = None
        for i in range(1, len(places)):
            e, p = places[i], places[i - 1]
            if e["kind"] != "relative" or e.get("exact") or e.get("frag") or RELATION.get(norm(e["name"] or "")) != "father" or p["kind"] != "name":
                continue
            have = e.get("auto") or e.get("sugg")
            if have and have["rule"] not in _FATHER_COUNTED:
                continue
            who = _vouch(p) or (p.get("sugg") or {}).get("id")
            f = FATHERS.get(who or "")
            if not f or have and (have["id"] == f[0] or have["id"].split(":")[0] != f[0].split(":")[0]) or f[0] == (_vouch(places[i + 1]) if i + 1 < len(places) else None):
                continue
            if text is None:
                text = norm(f"{(rec or {}).get('sanad') or ''} {((rec or {}).get('matn') or '')[:400]}")
            if not _right_after(text, p.get("clean") or p["name"], e["name"]):
                continue
            sure = bool(_vouch(p))
            n += sure and not e.get("auto")
            n -= bool(not sure and e.get("auto"))
            for x in ("auto", "sugg"):
                e.pop(x, None)
            e["auto" if sure else "sugg"] = dict(id=f[0], rule="father_known", n=f[1], tot=f[1], src="father", prec=FATHER_KNOWN_PREC if sure else 0.95)
    return n


OPENING_IMAM = {names.written_key(k): v for k, v in {"الحسن بن علي": "hasan", "محمد بن علي": "baqir", "الحسين بن علي": "husayn", "أبو جعفر": "baqir", "أبي جعفر": "baqir"}.items()}


def _imam_of_student(rows, trad: Dict[str, str], late: bool = False) -> int:
    """Which Imam a bare «أبو الحسن» is, by the man before him: whom he reports from elsewhere (``sanad_parse.IMAMS_OF``). Only places every other rule left open."""
    n = 0
    for ch, rec, places, ks in rows:
        if (trad.get(ch["wid"]) or ch.get("tradition") or "shia") == "sunni":
            continue
        for i, e in enumerate(places):
            who = STUDENT_KUNYA.get(ks[i])
            if e.get("one_imam") and not any(e.get(x) for x in ("exact", "auto", "sugg")):
                e.pop("frag", None)
                e["sugg"] = dict(id=e["one_imam"], rule="opening", src="opening", prec=0.9)      # («الحسين عليه السلام»: no other man of an isnad is called so)
                continue
            free = not any(e.get(x) for x in ("exact", "auto", "sugg", "frag")) and e["kind"] == "name"
            if late and free and e.get("opening") and OPENING_IMAM.get(ks[i]) and not (i and who):
                e["sugg"] = dict(id=_NOOR_OF_KEY[OPENING_IMAM[ks[i]]], rule="opening", src="opening", prec=0.8)      # («دخلت على الحسن بن علي عليهما السلام»)
                continue
            last = not free and not e.get("exact") and e["kind"] == "name" and bool(e.get("sugg") or e.get("auto"))
            if not who or not i or not (free or last):
                continue
            prev = _vouch(places[i - 1])
            likely = prev or (places[i - 1].get("sugg") or places[i - 1].get("auto") or {}).get("id")
            of = sanad_parse.IMAMS_OF.get(likely or "") or {}
            cnt = {x: of.get(x, 0) for x in who}
            tot, best = sum(cnt.values()), max(cnt, key=cnt.get)
            if not tot or e.get("amb") and _NOOR_OF_KEY[best] not in e["amb"]:
                continue
            share = cnt[best] / tot
            if last:                                                    # («خرج علي أبو جعفر» after علي بن أسباط is al-Jawad, whatever the kunya mostly means)
                was = e.get("auto") or e["sugg"]
                weak = was.get("rule") == "imam_kunya_end" and not e.get("auto")
                if _NOOR_OF_KEY[best] == was["id"] or was["id"] not in _INFALLIBLE_PIDS or not (weak and tot >= 3 and share >= 0.8 or prev and tot >= 20 and share >= 0.97):
                    continue                                            # (of 31,000 settled places 110 say another Imam than nearly all else the same man reports)
                for x in ("auto", "sugg"):
                    e.pop(x, None)
            if share >= 0.97 and tot >= 10 and prev:
                e["auto"] = dict(id=_NOOR_OF_KEY[best], rule="imam_of_student", n=cnt[best], tot=tot, src="imam_of_student", prec=STUDENT_PREC)
                n += 1
            else:
                e["sugg"] = dict(id=_NOOR_OF_KEY[best], rule="imam_of_student", src="imam_of_student", prec=0.94 if share >= 0.8 else 0.72)
    return n


ABBREV = {b: {names.written_key(k): v for k, v in d.items()} for b, d in json.load(open(os.path.join(os.path.dirname(__file__), "data", "abbreviations.json"), encoding="utf-8"))["books"].items()}
AUTO_SRC_FA["abbreviation"] = "کوتاه‌نوشتِ خودِ کتاب برای چند راوی پشت سر هم («القميان» در الوافي: أحمد بن إدريس عن محمد بن عبد الجبار)، سنجیده با سندِ همان حدیث در الکافی و تهذیب (data/abbreviations.json)"


def _spell_out(chains: Sequence[dict], wits: Sequence[dict]) -> int:
    """«القميان عن صفوان» in al-Wafi is two men: the first keeps the place (and its written word), the others are new places 500 + 8 × place + k with the names the databases
    have for them. Which men, by what stands beside the word (data/abbreviations.json); nothing fits: it stays as it was."""
    book_of = {w["wid"]: w.get("book") for w in wits}
    made = 0
    for ch in chains:
        ab = ABBREV.get(book_of.get(ch["wid"]))
        if not ab:
            continue
        out: List[dict] = []
        for j, e in enumerate(ch["elems"]):
            w = [t for t in norm(e["name"] or "").split() if not re.search(r"\d", t)]
            cases = ab.get(names.written_key(" ".join(w[-1:]))) if w and e.get("role") != "collector" and not e.get("exact") and (len(w) == 1 or norm(w[0]) in BOOKISH) else None
            if not cases or PAR_BASE + 8 * e["i"] + 7 >= ADDED_BASE and not e.get("partner"):
                out.append(e)
                continue
            first = len(w) > 1 or e.get("partner") or not any(x.get("role") != "collector" and x["kind"] in ("name", "relative", "anon") and
                                          [t for t in norm(x["name"] or "").split() if not re.search(r"\d", t) and t not in BOOKISH] for x in ch["elems"][:j])
            pv, nx = ch["elems"][j - 1] if j else None, ch["elems"][j + 1] if j + 1 < len(ch["elems"]) else None
            nk = names.written_key(nx["name"] or "") if nx else ""
            imam = bool(nx) and bool(nx.get("imam_hint") or nx.get("exact") in _INFALLIBLE_PIDS or nk in _WORDED_NAMES or nk in IMAM_KUNYA_END)

            def fits(c: dict) -> bool:
                if c.get("first") and not first or "next_imam" in c and c["next_imam"] != imam:
                    return False
                return "prev" not in c or pv is not None and not first and any(names.written_key(pv["name"] or "") in ABBREV_PREV.get(p, ()) for p in c["prev"])
            case = next((c for c in cases if fits(c.get("when") or {})), None)
            if case is None:
                out.append(e)
                continue
            taken = {x["i"] for x in ch["elems"]}
            free = [n for n in (range(PAR_BASE + 8 * e["i"], PAR_BASE + 8 * e["i"] + 7) if e["i"] <= 61 else range(SKIP_BASE + 100, CITED_BASE)) if n not in taken]         # («الخمسة ومحمد»: the parallel split's numbers)
            for k, pid in enumerate(case["ids"][:1 + len(free)]):
                x = dict(e, cands=[], kind="name", auto=dict(id=pid, rule="abbreviation", n=1, tot=1, src="abbreviation", prec=0.96), abbrev=True)
                for y in ("group", "clean", "parts", "frag", "span", "span_auto"):
                    x.pop(y, None)
                if k:
                    x.update(name=_label(pid), raw=_label(pid), term="عن", i=free[k - 1])
                out.append(x)
                made += bool(k)
        ch["elems"] = out
    return made


_SHEIKH = norm("الشيخ")
_SHEIKH_THEN = {norm(x) for x in ("في", "بإسناده", "بسنده", "باسناد", "أيضا", "موثقا", "مرسلا", "مسندا", "عن", "بطريق", "وغيره")}
_SHEIKH_HEARD = {norm(x) for x in ("أخبرني", "أخبرنا", "حدثني", "حدثنا", "وأخبرني", "وأخبرنا", "فأخبرني")}
AUTO_SRC_FA["the_sheikh"] = "«الشيخ» به‌تنهایی در آغازِ سندِ کتاب‌های شیعیِ پس از سده‌ی پنجم («الشيخ في أماليه»، «روى الشيخ عن زرارة»): شیخ طوسی؛ «أخبرني الشيخ» (نقل از خودِ تهذیب و استاد طوسی و مرتضی): شیخ مفید"


def _the_sheikh(chains: Sequence[dict], wits: Sequence[dict]) -> int:
    """«الشيخ» alone where an isnad of a Shia book after the fifth century begins: al-Tusi (the men after him are his own teachers and the men his books begin with); after
    «أخبرني» it is his own word for his teacher al-Mufid."""
    recs = {w["wid"]: w for w in wits}
    n = 0
    for ch in chains:
        rec = recs.get(ch["wid"]) or {}
        d = re.sub(r"\D", "", str(rec.get("death") or ""))
        if rec.get("tradition") != "shia" or not d or int(d) < 436:
            continue
        for j, e in enumerate([x for x in ch["elems"] if x.get("role") != "collector"][:2]):
            w = [t for t in norm(e["name"] or "").split() if not re.search(r"\d", t)]
            w = w[1:] if w[:1] == ["و"] else w
            if e.get("exact") or e["kind"] != "name" or w[:1] != [_SHEIKH] or len(w) > 1 and w[1] not in _SHEIKH_THEN:
                continue
            heard = bool(_SHEIKH_HEARD & set(norm(e.get("term") or "").split())) and len(w) == 1
            if int(d) < 461 and not heard:
                continue
            e.update(auto=dict(id="noor:5604" if heard else "noor:5102", rule="the_sheikh", n=1, tot=1, src="the_sheikh", prec=0.97), abbrev=True, clean=_SHEIKH)
            n += 1
    return n


_RAISED = {norm(x) for x in ("رفعه", "يرفعه", "رفعوه", "رفعاه", "يرفعونه", "يرفعانه", "ورفعه", "مرفوعا", "رفعا")}


def _with_raised(chains: Sequence[dict], wits: Sequence[dict]) -> int:
    """«سليمان بن داود رفعه إلى علي بن الحسين»: he carried it up to him, so he is the next man of the isnad: a new place 500 + 8 × place + 7 after the one whose words stand
    before «رفعه» (the parser reads both as one name, a tagger the first only). The Prophet is no place."""
    recs = {w["wid"]: w for w in wits}
    made = 0
    for ch in chains:
        rec = recs.get(ch["wid"]) or {}
        toks = norm(re.sub(r"[\[\](),،.:؛«»\"]", " ", rec.get("sanad") or "")).split()
        if ch["source"] in ("noor_slots", "kg") or not _RAISED & set(toks):
            continue
        for x in range(1, len(toks) - 2):
            if toks[x] not in _RAISED or toks[x + 1] != norm("إلى"):
                continue
            rest = sanad_parse._strip_honorific(toks[x + 2:x + 12])
            if rest[1] == "prophet" or not rest[0] or sanad_parse._starts_with(rest[0], sanad_parse.PROPHET):
                continue
            imam = rest[1] == "imam"
            ends = next((k for k, t in enumerate(rest[0]) if k and (t in sanad_parse.TRANSMIT or t in ("قال", "انه", "ان", "فی", "یقول"))), len(rest[0]))
            cand = rest[0][:ends]
            while cand and not (names.is_written(names.written_key(" ".join(cand))) or names.written_key(" ".join(cand)) in _WORDED_NAMES):
                cand = cand[:-1]
            k = names.written_key(" ".join(cand))
            if not cand or sanad_parse.not_a_name(" ".join(cand)) or sanad_parse.is_anon(" ".join(cand)):
                continue
            own = [e for e in ch["elems"] if e.get("role") != "collector"]
            if any(k == names.written_key(e["name"] or "") for e in own):
                continue                                               # (he has his place)
            left = " ".join(toks[max(0, x - 9):x])
            at = None
            for e in own:
                nm = norm(e["name"] or "").split()
                cut = next((q for q, t in enumerate(nm) if t in _RAISED), None)
                if cut:
                    nm = nm[:cut]
                if nm and left.endswith(" ".join(nm)):
                    at = (e, " ".join(nm), cut)
            if at is None or REPORT_BASE + 8 * at[0]["i"] >= ADDED_BASE or any(e["i"] == REPORT_BASE + 8 * at[0]["i"] for e in own) or at[0]["i"] >= SKIP_BASE:
                continue
            e, nm, cut = at
            if cut and not e.get("exact"):
                e["name"] = e["raw"] = nm
                e["kind"] = "anon" if sanad_parse.is_anon(nm) else e["kind"]
            ch["elems"].insert(ch["elems"].index(e) + 1, _elem(REPORT_BASE + 8 * e["i"], " ".join(cand), "رفعه الی", "name", imam_hint=imam, raw=" ".join(cand), skipped=True))
            made += 1
    return made


ABBREV_PREV = {"noor:2921": {names.written_key(x) for x in ("سهل", "سهل بن زياد")}, "noor:1314": {names.written_key(x) for x in ("الحسين", "الحسين بن سعيد")}, "noor:5078": {names.written_key(x) for x in ("الصفار", "محمد بن الحسن الصفار")}}


def _pattern_rules(rows, trad: Dict[str, str]) -> int:
    """Rules for the recurrent shapes of the places the names left open (``src="pattern"`` or ``"table"``):

    ``imam_lineage``     «جعفر بن محمد» / «علي بن الحسين» / … when the next place is a relative («عن أبيه») or he ends the chain
    ``imam_kunya_end``   «أبو عبد الله» / «أبو إبراهيم» / «أبو محمد» as the last narrator of a Shia chain is that Imam; «أبو جعفر» a suggestion
    ``one_of_two``       «أحدهما (ع)» in a Shia chain: the unspecified Imam (suggestion)
    ``author_self``      a short name at the head of the author's own isnad that the databases write for the author («حدثنا أبو بكر» in Ibn Abi
                         Shayba's Musannaf: his kunya, in 1218 hadiths): the collector himself (suggestion)
    ``author_father``    «أبي» at the head of the author's isnad: his father by the databases' pairs (suggestion)
    ``cited_author``     the first place is the name of an author who died long before the book's author, and only one of the authors table has it (_cited_man; suggestion)"""
    n = 0
    for ch, rec, places, ks in rows:
        shia = (trad.get(ch["wid"]) or ch.get("tradition") or "shia") != "sunni"
        live = [j for j, e in enumerate(places) if e["kind"] in ("name", "relative") and not e.get("frag")]
        last = live[-1] if live else -1
        col = next((e for e in ch["elems"] if e.get("role") == "collector" and e.get("exact")), None)
        cite = _source_author(rec)                                             # the source a citation names («ع، [علل الشرائع]، أبي عن سعد»)
        src = None if col is not None else cite                                # … stands in for the collector when the book has none
        for i, e in enumerate(places):
            if e.get("exact") or e.get("auto") or e.get("frag") or e["kind"] not in ("name", "relative"):
                continue
            k = ks[i]
            nxt = places[i + 1] if i + 1 < len(places) else None
            if e["kind"] == "relative" and shia and norm(e["name"]) in ("ابایه", "ابائه"):
                e["auto"] = dict(id=f"noor:{_IMAMS['unspecified']['ravi_id']}", rule="forefathers", n=341, tot=343, src="table", prec=0.99)
                n += 1                                         # «عن آبائه»: the Imams before him, Noor links 341 of 343 to the unspecified Imam
                continue
            if e["kind"] == "relative" and shia:
                rel = RELATION.get(e["name"])                  # «أبو البختري عن جعفر عن أبيه», the Imam's name left among the words between two places
                imam = _term_imam(e.get("term")) if rel in ("father", "grandfather") else None
                pid = _father_of(imam) if imam else None
                pid = _father_of(pid) if pid and rel == "grandfather" else pid
                if pid:
                    e["auto"] = dict(id=pid, rule="term_imam", n=1, tot=1, src="term_imam", prec=0.99)
                    n += 1
                    continue
            if e["kind"] == "name" and k in PROPHET_TITLES:
                e["auto"] = dict(id=f"noor:{PROPHET_ID}", rule="prophet", n=1, tot=1, src="table", prec=0.99)
                n += 1                                         # «رسول الله» in a narrator's place is the Prophet
                continue
            if e["kind"] == "name" and shia and k in ("امير المومنين", "امير المؤمنين"):
                e["auto"] = dict(id=f"noor:{_IMAMS['ali']['ravi_id']}", rule="imam_title", n=1, tot=1, src="table", prec=0.99)
                n += 1
                continue
            if e["kind"] == "name" and k in CITED_NAMES and not e.get("sugg") and (
                    len(live) <= 4 or norm(e.get("term") or "").split()[:1] in (["و"], ["رواه"], ["روی"], ["اخرجه"])):
                e["sugg"] = dict(id=CITED_NAMES[k], rule="cited_name", src="table", prec=0.85)
                continue
            if e["kind"] == "name" and shia and (i == last or (nxt is not None and nxt["kind"] == "relative")):
                pid = IMAM_LINEAGE.get(k)
                if pid:
                    e["auto"] = dict(id=pid, rule="imam_lineage", n=1, tot=1, src="table", prec=0.99)
                    n += 1
                    continue
            if e["kind"] == "name" and shia and i == last and k in IMAM_KUNYA_END:
                pid, how = IMAM_KUNYA_END[k]
                if how == "auto":
                    e["auto"] = dict(id=pid, rule="imam_kunya_end", n=1, tot=1, src="table", prec=0.99)
                    n += 1
                elif not e.get("sugg"):
                    e["sugg"] = dict(id=pid, rule="imam_kunya_end", src="table", prec=0.97)
                continue
            if e["kind"] == "name" and shia and k == "احدهما" and not e.get("sugg"):
                e["sugg"] = dict(id=f"noor:{_IMAMS['unspecified']['ravi_id']}", rule="one_of_two", src="table", prec=0.9)
                continue
            if i == 0 and cite and (col is None or cite != col["exact"]) and e["kind"] == "relative" and RELATION.get(e["name"]) == "father" \
                    and not e.get("sugg"):                     # (a compilation's author is the collector: the father is the cited book's author's)
                link, hint = neighbours.father_rule(cite)
                got = link or hint
                if link and (_source_title(rec) or ("", False))[1]:           # a bracketed citation names its book: the middle level
                    e["auto"] = dict(id=link["id"], rule="author_father", n=link.get("n") or 1, tot=link.get("tot") or 1, src="author_father", prec=link.get("prec"))
                    n += 1
                elif got:
                    e["sugg"] = dict(id=got["id"], rule="author_father", src="author", prec=got.get("prec"))
                continue
            if i == 0 and col is not None and not e.get("sugg"):
                if e["kind"] == "name" and len(k.split()) <= 2 and _written_for(col["exact"], k):
                    e["sugg"] = dict(id=col["exact"], rule="author_self", src="author", prec=0.9)
                    continue
                if e["kind"] == "relative" and RELATION.get(e["name"]) == "father":
                    link, hint = neighbours.father_rule(col["exact"])
                    got = link or hint
                    if got:
                        e["sugg"] = dict(id=got["id"], rule="author_father", src="author", prec=got.get("prec"))
                    continue
            if i == 0 and e["kind"] == "name" and nxt is not None and not e.get("sugg"):
                parts = clean_parts(e["name"])
                toks = [t for t in (authors.toks(parts[0]) if parts else ()) if t]
                pid = None if _HEARD.search(norm(e.get("term") or "")) else _cited_man(toks, not shia, (rec or {}).get("death"))
                if pid:
                    e["sugg"] = dict(id=pid, rule="cited_author", src="authors", prec=0.9)
    return n


BOOK_NAME_NEED, BOOK_NAME_SHARE = 3, 0.95
SUGG_FA["book_name"] = "در همین کتاب این نام در دست‌کم سه جا تعیین‌شده و ۹۵٪ آن‌ها همین شخص است («حدثنا أبو بكر» در مصنف ابن أبي شيبة)"


def _book_names(rows) -> int:
    """A name that is one person in a book: in the places of one book that an id settled (exact or automatic) at least three times the written
    name is the same person in 95% of them (measured on v02, leaving each place out: 99.3% at 3 places, 99.4% at 10), so the places of that name still open in the book get him as a
    suggestion (``e["sugg"]`` rule ``book_name``)."""
    seen: Dict[tuple, Counter] = {}
    for ch, rec, places, ks in rows:
        book = (rec or {}).get("book")
        if not book:
            continue
        for e, k in zip(places, ks):
            pid = e.get("exact") or (e["auto"]["id"] if e.get("auto") else None)
            if pid and k and e["kind"] == "name":
                seen.setdefault((book, k), Counter())[pid] += 1
    n = 0
    for ch, rec, places, ks in rows:
        book = (rec or {}).get("book")
        for e, k in zip(places, ks):
            if e.get("exact") or e.get("auto") or e.get("sugg") or e.get("frag") or e["kind"] != "name" or e.get("amb"):
                continue
            c = seen.get((book, k))
            if not c or len(k.split()) > 3:
                continue
            tot = sum(c.values())
            pid, sup = c.most_common(1)[0]
            if tot >= BOOK_NAME_NEED and sup / tot >= BOOK_NAME_SHARE:
                e["sugg"] = dict(id=pid, rule="book_name", n=sup, tot=tot, src="book", prec=0.99)
                n += 1
    return n


SUGG_FA["corpus_pn"] = "در کلِ پیکره، همین نام میان همین دو همسایه‌ی تعیین‌شده در دست‌کم ۳ جا و دو کتاب (≥۹۵٪) همین شخص است"
SUGG_FA["corpus_p"] = "در کلِ پیکره، همین نام پس از همین همسایه‌ی تعیین‌شده در دست‌کم ۳ جا و دو کتاب (≥۹۵٪) همین شخص است"
SUGG_FA["corpus_n"] = "در کلِ پیکره، همین نام پیش از همین همسایه‌ی تعیین‌شده در دست‌کم ۳ جا و دو کتاب (≥۹۵٪) همین شخص است"


SUGG_FA["book_pn"] = "در همین کتاب، این نام میان همین دو همسایه‌ی تعیین‌شده در دست‌کم ۲ جا و ۹۰٪ همین شخص است"
SUGG_FA["book_p"] = "در همین کتاب، این نام پس از همین همسایه‌ی تعیین‌شده در دست‌کم ۲ جا و ۹۰٪ همین شخص است («محمد» پس از «بعض أصحابنا» در الوافی)"
SUGG_FA["book_n"] = "در همین کتاب، این نام پیش از همین همسایه‌ی تعیین‌شده در دست‌کم ۲ جا و ۹۰٪ همین شخص است («الضحاك» در مصنف ابن أبي شيبة)"
SUGG_FA["author_pn"] = "در کتاب‌های همین نویسنده، این نام میان همین دو همسایه‌ی تعیین‌شده در دست‌کم ۳ جا و ۹۵٪ همین شخص است"
SUGG_FA["author_p"] = "در کتاب‌های همین نویسنده، این نام پس از همین همسایه‌ی تعیین‌شده در دست‌کم ۳ جا و ۹۵٪ همین شخص است"
SUGG_FA["author_n"] = "در کتاب‌های همین نویسنده، این نام پیش از همین همسایه‌ی تعیین‌شده در دست‌کم ۳ جا و ۹۵٪ همین شخص است"
SUGG_FA["author_name"] = "در کتاب‌های همین نویسنده، این نام در دست‌کم ۳ جای تعیین‌شده و ۹۵٪ آن‌ها همین شخص است"


SUGG_FA["corpus_name"] = "در کلِ پیکره، این نام (بدون همسایه) در دست‌کم ۳ جای تعیین‌شده و دو کتاب، ۹۵٪ همین شخص است"
SUGG_FA["corpus_wpn"] = "در کلِ پیکره، همین نام میان همین دو نامِ نوشته‌شده‌ی همسایه (که خودشان ممکن است باز باشند) در دست‌کم ۳ جا و دو کتاب (≥۹۵٪) همین شخص است"
SUGG_FA["corpus_wp"] = "در کلِ پیکره، همین نام پس از همین نامِ نوشته‌شده‌ی همسایه در دست‌کم ۵ جا و دو کتاب (≥۹۸٪) همین شخص است"
SUGG_FA["book_full"] = "همین نامِ کامل (سه واژه و بیشتر) در همین کتاب جای دیگری تعیین شده و همه‌جا همین شخص است"
SUGG_FA["corpus_full"] = "همین نامِ کامل (سه واژه و بیشتر) در پیکره دست‌کم دو جا تعیین شده و همه‌جا همین شخص است"
SUGG_FA["corpus_wn"] = "در کلِ پیکره، همین نام پیش از همین نامِ نوشته‌شده‌ی همسایه در دست‌کم ۵ جا و دو کتاب (≥۹۸٪) همین شخص است"
HOP2_PREC = 0.95                        # a neighbour's own suggestion (they are 97-99% right) when it carries no number


def _corpus_ctx(rows) -> int:
    """A written name beside settled neighbours that v02's own settled places (``icm/build/corpus_ctx.py``) read as one person every time
    (at least 3 places in 2 books, 95%): that person, a suggestion (``corpus_pn`` / ``corpus_p`` / ``corpus_n``; measured leaving each book
    out: 99.7% / 98.2% / 98.7%), read in the place's own book and its author's books first (``book_*`` / ``author_*``), and by the name alone or
    the neighbours' *written* names when no neighbour is settled (``corpus_name`` / ``corpus_wpn`` / ``corpus_wp`` / ``corpus_wn``). A second pass lets a
    place whose neighbour got a suggestion in the first pass read that person as the neighbour (``hop``; 99% on settled places, the prec is
    multiplied by the neighbour's): the second pass's suggestions do not vouch for anything. The chain is the narrators' (collectors, frags left
    out), as in the table the contexts were counted on."""
    if not corpus_ctx.available():
        return 0
    n = 0
    metas = corpus.books_meta()
    later = []
    for ch, rec, places, ks in rows:
        book = (rec or {}).get("book")
        author = (metas.get(book) or {}).get("author")
        author = "A:" + author if author else None
        live = [j for j, e in enumerate(places) if not e.get("frag") and e["kind"] != "collector" and e.get("role") != "collector"]
        pos = {j: t for t, j in enumerate(live)}

        def around(t):
            pj = live[t - 1] if t else None
            nj = live[t + 1] if t + 1 < len(live) else None
            return pj, nj
        for j in live:
            e = places[j]
            if e.get("exact") or e.get("auto") or e.get("sugg") or e["kind"] != "name" or e.get("amb") or not ks[j]:
                continue
            pj, nj = around(pos[j])
            p = _vouch(places[pj]) if pj is not None else "^"
            nx = _vouch(places[nj]) if nj is not None else "$"
            pk = ks[pj] if pj is not None else "^"
            nk = ks[nj] if nj is not None else "$"
            got = corpus_ctx.lookup(ks[j], p, nx, book, author, pk or None, nk or None)
            if got and _not_him(e, ks[j], dict(got, src="corpus")):                # (counted while a copy's man still stood there)
                got = corpus_ctx.lookup(ks[j], None, None, book, author, None, None)
                got = None if got and _not_him(e, ks[j], dict(got, src="corpus")) else got
            if got:
                e["sugg"] = dict(id=got["id"], rule=got["rule"], n=got["n"], tot=got["tot"], src="corpus", prec=got["prec"])
                n += 1
            else:
                later.append((j, e, places, live, pos, ks, book, author))
    done = []
    for j, e, places, live, pos, ks, book, author in later:
        t = pos[j]
        pe = places[live[t - 1]] if t else None
        ne = places[live[t + 1]] if t + 1 < len(live) else None

        def vouch(x, edge):
            if x is None:
                return edge, 1.0, False
            v = _vouch(x)
            if v:
                return v, 1.0, False
            sg = x.get("sugg")
            return (sg["id"], min(sg.get("prec") or HOP2_PREC, 0.995), True) if sg and not sg.get("hop") else (None, 1.0, False)
        (p, pp, pv), (nx, np_, nv) = vouch(pe, "^"), vouch(ne, "$")
        if not (pv or nv) or (p is None and nx is None):          # no suggestion in play (the first pass saw the same), or nothing to go on
            continue
        got = corpus_ctx.lookup(ks[j], p, nx, book, author)
        if got and got["rule"].rsplit("_", 1)[-1] in ("pn", "p", "n"):
            done.append((e, dict(id=got["id"], rule=got["rule"], n=got["n"], tot=got["tot"], src="corpus", hop=True,
                                 prec=round((got["prec"] or 0.95) * pp * np_, 4))))
    for e, sg in done:
        if not e.get("sugg"):
            e["sugg"] = sg
            n += 1
    return n


BOOK_RULES = json.load(open(os.path.join(os.path.dirname(__file__), "data", "book_rules.json"), encoding="utf-8"))


def _book_rules(rows) -> int:
    """What a book says about its own names (``data/book_rules.json``). Al-Kulayni: «whenever I say in my book: a group of our companions
    from Ahmad b. Muhammad b. Isa (b. Khalid al-Barqi, Sahl b. Ziyad), they are …»: an unnamed «عدة من أصحابنا» (no narrator by itself) before
    one of the three, as the first place of the chain or after al-Kulayni, is that group: ``e["group"]`` = {rule, of, source, members: [[name, id]]}."""
    r = BOOK_RULES["kafi_adda"]
    written = {names.written_key(x) for x in r["written"]}
    n = 0
    for ch, rec, places, ks in rows:
        live = [j for j, e in enumerate(places) if not e.get("frag")]
        for t, j in enumerate(live):
            e = places[j]
            if ks[j] not in written or e["kind"] != "anon" or e.get("group") or t + 1 >= len(live):
                continue
            of = _vouch(places[live[t + 1]])
            if of in r["groups"] and (t == 0 or _vouch(places[live[t - 1]]) == r["kulayni"]):
                e["group"] = dict(rule="kafi_adda", of=of, source=r["source"], members=r["groups"][of])
                n += 1
    return n


def _vouch(e: Optional[dict]) -> Optional[str]:
    """The person a neighbour place stands for, when it is settled enough to vouch for the place next to it."""
    if e is None:
        return None
    return e.get("exact") or (e["auto"]["id"] if e.get("auto") else None)


SUGG_FA["father_by_name"] = "پدرِ راوی پیشین: نامِ او «X بن Y …» است و Y … نامِ یک شخصِ یگانه در پایگاه است (در سندهای نور ۹۷٪ درست)"


_KG_NAMES: Optional[dict] = None


def _kg_by_name() -> dict:
    global _KG_NAMES
    if _KG_NAMES is None:
        _KG_NAMES = defaultdict(list)
        for r in corpus.conn("kg").execute("select id, name from rawis where name is not null"):
            _KG_NAMES[r["name"].strip()].append(r["id"])
    return _KG_NAMES


def _father_by_name(pid: str) -> Optional[str]:
    """The father of a person as his own name says («احمد بن محمد بن عيسى …» is the son of «محمد بن عيسى …»): the one person of the database
    whose name is the rest. KG names are whole nasabs, matched exactly; Noor's by the name matching with a clear lead (measured on Noor's linked
    «عن أبيه» after a linked narrator: right 1427, wrong 39)."""
    try:
        if pid.startswith("kg:") and pid[3:].isdigit():
            kg = corpus.conn("kg")
            r = kg.execute("select name from rawis where id=?", (int(pid[3:]),)).fetchone()
            parts = (r["name"] or "").split(" بن ", 1) if r else []
            if len(parts) < 2 or len(parts[1].split()) < 2:
                return None
            ids = _kg_by_name().get(parts[1].strip(), [])
            return f"kg:{ids[0]}" if len(ids) == 1 else None
        if pid.startswith("noor:") and pid[5:].isdigit():
            parts = _label(pid).split(" بن ", 1)
            if len(parts) < 2:
                return None
            cs = noor_candidates(" بن ".join(parts[1].split(" بن ")[:3]), False, 3)
            if cs and cs[0]["cov"] >= 0.95 and (len(cs) == 1 or cs[0]["score"] - cs[1]["score"] >= 0.2) and cs[0]["id"] != pid:
                return cs[0]["id"]
    except Exception:
        return None
    return None


MANUAL_RELATIVES = {(r["of"], r["rel"]): r["id"] for r in json.load(open(os.path.join(os.path.dirname(__file__), "data", "relatives.json"), encoding="utf-8"))["relatives"]}
AUTO_SRC_FA["relative_by_hand"] = "خویشاوندِ راویِ پیش از این جا («عن عمه»، «حدثني جدي»، «عن أمه») با دست خوانده شده است (data/relatives.json)"
AUTO_SRC_FA["father_by_line"] = "«عن أبيه» پس از راویِ تعیین‌شده‌ی گراف دانش: پدر کسی است که سلسله‌ی پدرانش با سلسله‌ی پدرانِ او (از پدر به بعد) در دست‌کم سه نام یکی است («عبد الله بن بريدة بن الحصيب بن عبد الله» ← «بريدة بن الحصيب بن عبد الله»)"
AUTO_SRC_FA["author_father"] = "«أبي» پس از منبعی که در کروشه نام برده شده («ع، [علل الشرائع]، أبي عن سعد»): پدرِ نویسنده‌ی همان کتاب، به شمارش پایگاه‌ها"
SUGG_FA["grandfather_by_name"] = "پدربزرگِ راوی: پدرِ پدرش، هر بار از نامِ او (X بن Y بن Z …) در پایگاه"


def _father_of(pid: Optional[str]) -> Optional[str]:
    """The father of a person: an Imam's from the table, else the databases' pairs (a clear lead), else the person his name says."""
    if not pid:
        return None
    if pid.startswith("noor:") and pid[5:].isdigit():
        key = _ID2KEY.get(int(pid[5:]))
        if key:
            return _NOOR_OF_KEY.get(FATHER.get(key) or "")
    link, hint = neighbours.father_rule(pid)
    return (link or hint or {}).get("id") or _father_by_name(pid)


# The fathers a quoted source opens its isnad with («حدثنا أبي», «أبي عن سعد», «عن أبيه عن ابن أبي عمير»): of al-Saduq, of Ali b. Ibrahim,
# of al-Barqi. A late compilation quotes such isnads without their son (Bihar's «ومنه، عن أبيه», a tafsir's «حدثنا أبي رحمه الله»).
FIRST_FATHERS = ("noor:25744", "noor:203", "noor:5282")
FIRST_FATHER_PREC = 0.96      # on the table's settled first-place fathers with a settled teacher after: 2,686 of 2,809 (of the 123, 74 are the table's own misreadings)
FIRST_FATHER_MIN, FIRST_FATHER_RATIO, FIRST_FATHER_LATE = 10, 20, 450
AUTO_SRC_FA["father_by_teacher"] = ("«أبي / عن أبيه» در آغازِ سندی که کتابی متأخر از منبعی نقل کرده و پسر را ننوشته است: از پدرِ صدوق، پدرِ علی بن ابراهیم "
                                    "و پدرِ برقی، آن که راویِ پس از او در سندهای پایگاه استادِ اوست و بیست برابرِ دو تنِ دیگر")


def _first_father_links(rows) -> int:
    """«أبي» / «أبيه» as the first narrator of a chain: the son is the author the place stands after. When that author is a person the
    databases know the father of (the quoted author Wasa'il names before the isnad: «أحمد بن محمد بن عيسى في نوادره عن أبيه»), his
    father (``father_of_prev``). In a compilation written after the sources it quotes (its author died after 450, or the catalogue
    gives no year) the son is the quoted source's author, whom the place does not name: of the three fathers such sources open with
    (``FIRST_FATHERS``), the one the settled narrator after the place is a teacher of in the databases' pairs, when the others have a
    twentieth of his count at most: ``father_by_teacher``. Both the middle level."""
    n = 0
    for ch, _, places, ks in rows:
        e = next((x for x in places if not x.get("frag")), None)                 # the first narrator place of the chain
        if e is None or e["kind"] != "relative" or RELATION.get(e["name"]) != "father" or e.get("exact") or e.get("auto"):
            continue
        els = ch["elems"]
        at = next((j for j, x in enumerate(els) if x is e), None)
        before = [x for x in els[:at or 0] if not x.get("frag")]
        if any(not (x.get("role") == "collector" or x["kind"] == "collector") for x in before):
            continue                                                              # a narrator the place list left out stands before it
        if len(before) >= 2:                                                      # a quoted author after the book's own: his father
            fid = _father_of(_vouch(before[-1]))
            if fid:
                e["auto"] = dict(id=fid, rule="father_of_prev", n=0, tot=0, src="father", prec=0.97)
                e.pop("sugg", None)
                n += 1
            continue
        if before and before[0].get("death") and int(before[0]["death"]) <= FIRST_FATHER_LATE:
            continue                                                              # an early author's own «حدثنا أبي»: the rules for his father
        nxt = _vouch(_beside1(places, places.index(e), +1))
        if nxt:
            sc = sorted(((neighbours.around(f)[0].get(nxt, 0), f) for f in FIRST_FATHERS), reverse=True)
            if sc[0][0] >= FIRST_FATHER_MIN and sc[0][0] >= FIRST_FATHER_RATIO * max(1, sc[1][0]):
                e["auto"] = dict(id=sc[0][1], rule="father_by_teacher", n=sc[0][0], tot=sc[0][0] + sc[1][0], src="father_by_teacher", prec=FIRST_FATHER_PREC)
                e.pop("sugg", None)
                n += 1
    return n


def _neighbour_links(rows, trad: Dict[str, str], wk: dict) -> int:
    """What the databases' teacher/student pairs (``icm.neighbours``) say for the places the written names did not settle:
    «عن أبيه» after a known narrator is his father when the databases show one person with the father's name next to him far more
    than any other (``father_of_prev``: the middle level); a name one person dominates (``name_major``) is that person when he is also
    next to a neighbour in at least 3 hadiths (``name_major_adj``: middle level); the weaker readings of both and the ambiguous-name
    ranking (``adj``, ``adj_one``) are ``e["sugg"]``, a suggestion that is used nowhere until the user approves it."""
    n = 0
    have = names.available()
    for _ in range(3):                                          # «عن أبيه عن جده»: the second relative needs the first
        changed = 0
        for ch, rec, places, ks in rows:
            order = ("noor", "kg") if (trad.get(ch["wid"]) or ch.get("tradition") or "shia") == "shia" else ("kg", "noor")
            for i, e in enumerate(places):
                if e.get("exact") or e.get("auto") or e["kind"] == "anon" or e.get("frag"):
                    continue
                pb, nb = _beside1(places, i, -1), _beside1(places, i, +1)
                prev = _vouch(pb) if pb else None
                nxt = _vouch(nb) if nb else None
                if e["kind"] == "relative":
                    rel = RELATION.get(e["name"])
                    base = pb
                    hand = MANUAL_RELATIVES.get((prev, rel)) if prev else None
                    if hand:                                      # an uncle, a mother, a grandfather by the mother: read by hand (data/relatives.json)
                        e["auto"] = dict(id=hand, rule="relative_by_hand", n=1, tot=1, src="relative_by_hand", prec=0.99)
                        e.pop("sugg", None)
                        n += 1
                        changed += 1
                        continue
                    if base is None or any(c.get("derived") for c in e["cands"]) or rel not in ("father", "grandfather"):
                        continue
                    weak = None
                    if not prev and base.get("sugg") and (base["sugg"].get("prec") or 0) >= 0.9:
                        weak = base["sugg"]["id"]                 # counted from a suggestion: a suggestion, not a link
                    if not (prev or weak):
                        continue
                    if rel == "grandfather" and base["kind"] == "relative" and RELATION.get(base["name"]) == "father":
                        rel = "father"                            # «عن أبيه عن جده»: the father of the father
                    elif rel == "grandfather":                    # «عن جده» counted from a person: the father of his father (suggestion)
                        g = _father_of(_father_of(prev or weak))
                        if g and not e.get("sugg"):
                            e["sugg"] = dict(id=g, rule="grandfather_by_name", src="father", prec=0.9)
                        continue
                    key = _ID2KEY.get(int((prev or weak).split(":")[1])) if (prev or weak).startswith("noor:") and (prev or weak).split(":")[1].isdigit() else None
                    if key:                                    # an Imam's father is in the table of Imams, not in the isnads (Sadiq's father is not a «محمد» who sat next to him)
                        fid = _NOOR_OF_KEY.get(FATHER.get(key) or "")
                        if fid:
                            if prev:
                                e["auto"] = dict(id=fid, rule="father_of_prev", n=0, tot=0, src="imams", prec=0.999)
                                e.pop("sugg", None)
                                n += 1
                                changed += 1
                            elif not e.get("sugg"):
                                e["sugg"] = dict(id=fid, rule="father_of_prev", src="imams", prec=0.97)
                        continue
                    link, hint = neighbours.father_rule(prev or weak)
                    if link and prev:
                        e["auto"] = dict(link, src="father")
                        e.pop("sugg", None)
                        n += 1
                        changed += 1
                    elif (link or hint) and not e.get("sugg"):
                        e["sugg"] = dict(link or hint, src="father")
                    elif not e.get("sugg"):
                        fid = _father_by_name(prev or weak)
                        line = None if fid else widefit.father(prev or weak)        # the KG's lines of fathers, where the names do not meet
                        if line and line[1] and prev:
                            e["auto"] = dict(id=line[0], rule="father_by_line", n=1, tot=1, src="father_by_line", prec=widefit.FATHER_PREC)
                            n += 1
                            changed += 1
                        elif line:
                            e["sugg"] = dict(id=line[0], rule="father_by_name", src="father", prec=widefit.FATHER_WEAK_PREC)
                        elif fid:
                            e["sugg"] = dict(id=fid, rule="father_by_name", src="father", prec=0.97 if fid.startswith("noor:") else 0.9)
                    continue
                if e["kind"] != "name" or not have:
                    continue
                k = ks[i]
                got, best = None, None
                for db in order:
                    m = names.major_of(db, k)
                    if m and (k, m["id"]) not in wk["rejected"] and (not e.get("amb") or m["id"] in e["amb"]):
                        pr = neighbours.pairs(m["id"], prev, nxt)
                        if pr >= 3 and m["share"] >= 0.99:
                            got = dict(id=m["id"], rule="name_major_adj", n=m["n"], tot=m["tot"], src=db, pairs=pr, prec=neighbours.MAJOR_ADJ_PREC[db])
                            break
                        if m.get("prec") is not None and (best is None or m["prec"] > best["prec"]):
                            best = dict(m, src=db)
                    h = neighbours.hint(db, k, [c["id"] for c in e["cands"][:8]], prev, nxt)
                    if h and (not e.get("amb") or h["id"] in e["amb"]) and (best is None or h["prec"] > best["prec"]):
                        best = dict(h, src=db)
                if got:
                    e["auto"] = got
                    e.pop("sugg", None)
                    n += 1
                    changed += 1
                elif best and not e.get("sugg"):
                    e["sugg"] = best
        if not changed:
            break
    return n


def _sugg_candidate(e: dict) -> None:
    """The person of ``e["sugg"]`` first among the place's candidates (tier ``sugg``, between the automatic links and the name matches),
    with the reason. A place that has an automatic link has no suggestion."""
    a = e.get("sugg")
    if not a:
        e.pop("sugg", None)
        return
    if e.get("exact") or e.get("auto"):
        del e["sugg"]
        return
    cid = a["id"]
    why = SUGG_FA.get(a["rule"], "").format(name=e.get("clean") or e["name"], n=a.get("n"), tot=a.get("tot"))
    if a.get("prec") is not None:
        why += f" (دقت سنجیده‌شده {round(100 * a['prec'])}٪)"
    c = next((c for c in e["cands"] if c["id"] == cid), None)
    if c is None:
        c = dict(id=cid, label=_label(cid), cov=0.0, score=0.0, n=0)
        e["cands"].append(c)
    top = max((x["score"] for x in e["cands"] if x is not c), default=0.0)
    c.update(tier="sugg", sugg=a["rule"], score=round(max(c["score"], top + 0.2), 3), reason=why if not c.get("reason") else c["reason"] + "؛ " + why)
    e["cands"].sort(key=lambda d: -d["score"])


def _auto_candidate(e: dict) -> None:
    """The person of ``e["auto"]`` first among the place's candidates, with the reason and the new tier ``auto``."""
    a = e.get("auto")
    if not a:
        return
    cid = a["id"]
    why = AUTO_SRC_FA.get(a["src"]) or (f"«{e.get('raw') or e['name']}» {AUTO_RULE_FA.get(a['rule'].replace('_major', ''), '')} "
                                       f"در {a['n']} از {a['tot']} حدیث{' (بیشتر)' if a['rule'].endswith('_major') else ''} {'نور' if a['src'] == 'noor' else 'گراف دانش'}")
    c = next((c for c in e["cands"] if c["id"] == cid), None)
    if c is None:
        label = _label(cid)
        cov = 0.0
        if cid.startswith("noor:") and int(cid[5:]) in noor_index()["ravis"]:
            r = noor_index()["ravis"][int(cid[5:])]
            cov = round(max([_cov(name_tokens(e["name"]), r["toks"])] + [_cov(name_tokens(e["name"]), x) for x in r["alts"]]), 3)
        c = dict(id=cid, label=label, cov=cov, score=0.0, n=0)
        e["cands"].append(c)
    top = max((x["score"] for x in e["cands"] if x is not c), default=0.0)
    c.update(tier="auto", auto=a["rule"], score=round(max(c["score"], top + 0.3), 3), reason=why if not c.get("reason") else c["reason"] + "؛ " + why)
    e["cands"].sort(key=lambda d: -d["score"])


def _veto_defaults(cards: Dict[str, dict], trad: Dict[str, str]) -> int:
    """A card's default (a ``high`` name match) is taken back when the databases say the written name means someone else: one of its
    places has an automatic link to another person, or the name alone is, in at least 20 hadiths and 80% of them, another person
    («ابن عمر» is عبد الله بن عمر, not عمر بن الخطاب, who matches it by name). Its places then follow their own links."""
    n = 0
    gs = {db: names._getter(db) for db in ("noor", "kg")} if names.available() else {}
    for cd in cards.values():
        d = cd.get("default")
        if not d or cd.get("kind") == "relative":
            continue
        top = next((c for c in cd["candidates"] if c["id"] == d), None)
        mine = {d} | set((top or {}).get("also") or [])
        if any(i not in mine for i in (cd.get("autos") or {})):
            cd["default"], cd["veto"] = None, "auto"
            n += 1
            continue
        k = names.written_key(sanad_parse.strip_nonname(cd["name"])["core"] or cd["name"])
        for db, g in gs.items():
            r = g("name", (k,))
            if r and r[2] >= 20 and r[1] / r[2] >= 0.8 and f"{db}:{r[0]}" not in mine and d.startswith(db + ":"):
                cd["default"], cd["veto"] = None, db
                n += 1
                break
    return n


_LAQAB: Dict[str, str] = {}                  # an Imam's laqab written alone («الصادق») -> his noor id
for _k, _v in _IMAMS.items():
    if _v.get("ravi_id") and _k not in ("prophet", "fatima", "unspecified", "lam_yarwi"):
        for _a in _v.get("noor_aliases", []):
            if " " not in _a.strip():
                _LAQAB[title_key(_a)] = f"noor:{_v['ravi_id']}"


def match(name: str, trad: str, imam_hint: bool = False, death=None, collector: bool = False) -> List[dict]:
    """Candidate persons for a name in a chain of this tradition: the KG for Sunni chains (Noor too for an Imam),
    Noor for Shia chains (the KG too for a collector)."""
    name = names.modern(norm(name or ""))                # «إسحق», «الحرث», «عطا ء» as the databases write them
    if trad == "sunni":
        cs = kg_candidates(name, death) + (noor_candidates(name, imam_hint, 4) if imam_hint else [])
    else:
        cs = noor_candidates(name, imam_hint) + (kg_candidates(name, death, 3) if collector else [])
    lk = _LAQAB.get(title_key(name)) if trad != "sunni" and not collector else None
    if lk:                                         # «الصادق» written alone in an Imami chain is the Imam, whatever else it matches
        rid = int(lk.split(":")[1])
        cs = [c for c in cs if c["id"] != lk]
        r = noor_index()["ravis"].get(rid)
        cs.insert(0, dict(id=lk, label=r["name"] if r else lk, cov=1.0, score=3.0, n=r["n"] if r else 0, laqab=True,
                          reason="لقب امام در سند شیعه", **({"mazhab": r["mazhab"], "grade": r["grade"]} if r else {})))
    cs.sort(key=lambda d: -d["score"])
    return cs[:10]


_NOOR_OF_KEY = {k: f"noor:{v['ravi_id']}" for k, v in _IMAMS.items() if v.get("ravi_id")}


def _derive_relatives(ch: dict) -> None:
    """Who «عن أبيه», «عن جده» ... is, from the narrator the relative is counted from.

    An Imam's father and grandfather come from the table of Imams; anyone else's from Noor's linked chains
    (``noor_relatives``). The person is taken automatically (``derived``) only when the narrator it is
    counted from is itself certain and Noor (nearly) always names the same person; otherwise the people
    Noor names are offered as candidates."""
    els = ch["elems"]
    idx = None
    for k, e in enumerate(els):
        rel = RELATION.get(e["name"]) if e["kind"] == "relative" else None
        if not rel or k == 0 or rel not in ("father", "grandfather", "brother", "uncle", "maternal_uncle", "mother", "son"):
            continue
        base = _beside1(els, k, -1)
        if base is None:
            continue
        if rel == "grandfather" and RELATION.get(relative_word(base["name"]) or "") == "father":
            rel = "father"                             # «عن أبيه عن جده»: the father of the father
        bc = [c for c in base["cands"][:3] if c.get("exact") or c.get("derived") or c.get("cov", 0) >= 0.88]
        if not bc:
            continue
        certain = bool(bc[0].get("exact") or bc[0].get("certain"))
        out: Dict[str, dict] = {k_["id"]: k_ for k_ in e["cands"]}
        for j, p in enumerate(bc):
            pid = p["id"]
            if not pid.startswith("noor:"):
                continue
            key = _ID2KEY.get(int(pid.split(":")[1]))
            anc = FATHER.get(key) if rel in ("father", "grandfather") else None
            if anc and rel == "grandfather":
                anc = FATHER.get(anc)
            if anc and anc in _NOOR_OF_KEY:
                out[_NOOR_OF_KEY[anc]] = dict(id=_NOOR_OF_KEY[anc], label=_IMAMS[anc]["canonical"], score=5.0 - j, cov=1.0,
                                              derived=j == 0 and certain, certain=j == 0 and certain,
                                              reason=f"{'پدرِ' if rel == 'father' else 'پدربزرگِ'} {p['label']} (جدول امامان)")
                continue
            got = noor_relatives().get((int(pid.split(":")[1]), rel), {})
            tot = sum(got.values())
            for r, n in sorted(got.items(), key=lambda x: -x[1])[:4]:
                idx = idx or noor_index()["ravis"]
                if r not in idx or f"noor:{r}" in out:
                    continue
                share = n / tot
                auto = j == 0 and certain and share >= 0.8 and n >= 3
                out[f"noor:{r}"] = dict(id=f"noor:{r}", label=idx[r]["name"], score=round(3.0 - j + share, 3), cov=round(share, 3),
                                        n=idx[r]["n"], mazhab=idx[r]["mazhab"], grade=idx[r]["grade"], derived=auto, certain=auto,
                                        reason=f"«{e['raw'] or e['name']}» پس از {p['label']} در {n} از {tot} سند نور")
        e["cands"] = sorted(out.values(), key=lambda d: -d["score"])


def _adjacent(pairs: Iterable[Tuple[str, str]]) -> set:
    """Set of (teacher_id, student_id) pairs attested in Noor's or the KG's chains."""
    pairs = list(set(pairs))
    out = set()
    noor = [(int(a.split(":")[1]), int(b.split(":")[1])) for a, b in pairs if a.startswith("noor:") and b.startswith("noor:")]
    kg = [(int(a.split(":")[1]), int(b.split(":")[1])) for a, b in pairs if a.startswith("kg:") and b.startswith("kg:")]
    if noor:
        c = _nconn()
        ids = sorted({x for p in noor for x in p})
        q = "select teacher, student from adjacency where n_exact >= 1 and teacher in (%s) and student in (%s)" % (",".join("?" * len(ids)), ",".join("?" * len(ids)))
        have = {(r[0], r[1]) for r in c.execute(q, ids + ids)}
        c.close()
        out |= {(f"noor:{a}", f"noor:{b}") for a, b in noor if (a, b) in have}
    if kg:
        c = corpus.conn("kg")
        ids = sorted({x for p in kg for x in p})
        q = "select teacher, student from kg_adjacency where teacher in (%s) and student in (%s)" % (",".join("?" * len(ids)), ",".join("?" * len(ids)))
        have = {(r[0], r[1]) for r in c.execute(q, ids + ids)}
        out |= {(f"kg:{a}", f"kg:{b}") for a, b in kg if (a, b) in have}
    return out


def _level(els: Sequence[dict], k: int) -> List[int]:
    """Indices of the places standing at the same level as place ``k``: itself, or its parallel narrators («A و B عن C», ``par``)."""
    g = els[k].get("par")
    return [k] if g is None else [j for j, e in enumerate(els) if e.get("par") == g]


def _beside(els: Sequence[dict], k: int, d: int) -> List[dict]:
    """The places of the level before (``d`` = -1: the teachers' side of the isnad's text order) or after (+1) place ``k``, all the
    members of a parallel level."""
    lv = _level(els, k)
    j = lv[0] - 1 if d < 0 else lv[-1] + 1
    return [els[x] for x in _level(els, j)] if 0 <= j < len(els) else []


def _beside1(els: Sequence[dict], k: int, d: int) -> Optional[dict]:
    """The nearest place of that level (the last member before, the first after), None at the end of the chain."""
    b = _beside(els, k, d)
    return (b[-1] if d < 0 else b[0]) if b else None


def _top(e: dict, n: int = 3) -> List[str]:
    """Neighbour candidates that may vouch for context: exact, derived, or a strong name match."""
    return [c["id"] for c in e["cands"][:n] if c.get("exact") or c.get("derived") or c.get("cov", 0) >= 0.88]


def _add_context(ch: dict) -> None:
    els = ch["elems"]
    pairs = []
    for k in range(len(els)):                        # els[k] is the student of every place of the level after it
        for t_el in _beside(els, k, +1):
            for s in _top(els[k]):
                for t in _top(t_el):
                    pairs.append((t, s))
    adj = _adjacent(pairs)
    for k, e in enumerate(els):
        before, after = _beside(els, k, -1), _beside(els, k, +1)
        for c in e["cands"]:
            ctx = 0
            if any((c["id"], s) in adj for b in before for s in _top(b)):
                ctx += 1
            if any((t, c["id"]) in adj for a in after for t in _top(a)):
                ctx += 1
            c["ctx"] = ctx
            if not c.get("exact"):
                c["score"] = round(c["score"] + 0.35 * min(ctx, 3), 3)
        e["cands"].sort(key=lambda d: -d["score"])
        for j, c in enumerate(e["cands"]):
            c["tier"] = tier(c, e["cands"][j + 1] if j + 1 < len(e["cands"]) else None, first=(j == 0))


def tier(c: dict, nxt: Optional[dict], first: bool) -> str:
    if c.get("exact"):
        return "exact"
    if c.get("laqab"):
        return "high"
    if c.get("sugg"):
        return "sugg"
    if c.get("form"):
        return "low"
    if c.get("hai"):                                   # measured leave-book-out: 99.7% (ctx3), 99.2% (one neighbour)
        t = "high" if first and c["hai"] == "ctx3" else "medium"
        own = tier(dict(c, hai=None), nxt, first)      # the name and Noor-context evidence may say more on its own
        return own if _TIER_RANK.get(own, 0) > _TIER_RANK[t] else t
    cov, ctx = c.get("cov", 0), c.get("ctx", 0)
    margin = (c["score"] - nxt["score"]) if nxt else 1.0
    if first and cov >= 0.88 and ctx >= 1 and margin >= 0.15:
        return "high"
    if cov >= 0.72 and ctx >= 1 or cov >= 0.6 and ctx >= 2:
        return "medium"
    return "low"


# ---------------------------------------------------------------------------
# cards and decisions
# ---------------------------------------------------------------------------
def card_key(trad: str, e: dict) -> str:
    return f"{trad}:{' '.join(norm(e['name']).split())}"


_TIER_RANK = {"exact": 4, "auto": 3.5, "high": 3, "derived": 3, "sugg": 2.5, "medium": 2, "low": 1}


def make_cards(chains: Sequence[dict], trad: Dict[str, str]) -> Dict[str, dict]:
    """One card per (tradition, name): the places it occurs and its candidates merged over them; a relative
    («أبيه») is its own card in every chain.

    A candidate keeps its best score, context and tier over the places; the list is ordered by tier, then
    score, so a candidate that is ``high`` in one chain (its neighbours vouch for it) is not pushed under a
    looser name match that scored higher elsewhere (e.g. a collector matched against another database)."""
    cards: Dict[str, dict] = {}
    for ch in chains:
        t = trad.get(ch["wid"], "shia")
        for e in ch["elems"]:
            if e["exact"] or e["kind"] == "anon":
                continue
            key = card_key(t, e) + (f"@{ch['aid']}|{e['i']}" if e["kind"] == "relative" else "")
            e["card"] = key
            cd = cards.setdefault(key, dict(key=key, name=e["name"], kind=e["kind"], tradition=t, occurrences=[], candidates={}))
            cd["occurrences"].append([ch["aid"], e["i"]])
            if e.get("auto"):
                cd.setdefault("autos", {}).setdefault(e["auto"]["id"], []).append([ch["aid"], e["i"]])
            elif e.get("sugg"):
                cd.setdefault("suggs", {}).setdefault(e["sugg"]["id"], []).append([ch["aid"], e["i"]])
            for c in e["cands"]:
                old = cd["candidates"].get(c["id"])
                if old is None:
                    cd["candidates"][c["id"]] = dict(c)
                    continue
                best = dict(c) if c["score"] > old["score"] else old
                best["ctx"] = max(c.get("ctx", 0), old.get("ctx", 0))
                best["tier"] = max(c.get("tier"), old.get("tier"), key=lambda x: _TIER_RANK.get(x, 0))
                cd["candidates"][c["id"]] = best
    for cd in cards.values():
        cl = sorted(cd["candidates"].values(), key=lambda c: (-_TIER_RANK.get(c.get("tier"), 0), -c["score"]))[:8]
        cd["candidates"] = cl
        top = cl[0] if cl else None
        cd["default"] = top["id"] if top and (top.get("tier") == "high" or top.get("derived")) else None
        cd["tier"] = (top.get("tier") if top else None) or ("derived" if top and top.get("derived") else "none")
    return cards


def collapse(cands: List[dict], version) -> List[dict]:
    """One candidate per person of the narrator database version: the best (tier, then score) of the ids that
    version treats as one, under the group's canon id, with ``also`` naming the group's other ids. The list keeps
    the position of each group's best candidate. A candidate outside every group is left as it is."""
    canon = version.canon(c["id"] for c in cands)
    if not canon:
        return cands
    groups: Dict[str, List[Tuple[int, dict]]] = {}
    for k, c in enumerate(cands):
        groups.setdefault(canon.get(c["id"], c["id"]), []).append((k, c))
    out = []
    for cid, grp in groups.items():
        if cid not in canon.values():
            out.append(grp[0])
            continue
        k, best = max(grp, key=lambda kc: (_TIER_RANK.get(kc[1].get("tier"), 0), kc[1]["score"], -kc[0]))
        seen = {m["id"] for m in version.members(cid) if m["kind"] in ("noor", "kg")} | {c["id"] for _, c in grp}
        out.append((k, dict(best, id=cid, also=sorted(seen - {cid}))))
    out.sort(key=lambda kc: kc[0])
    return [c for _, c in out]


def _collapse_chains(chains: List[dict], version) -> None:
    """Express every element in the version's ids: candidates collapsed, an exact id canonicalised (the original
    stays in ``exact_src``)."""
    for ch in chains:
        for e in ch["elems"]:
            e["cands"] = collapse(e["cands"], version)
            if e["exact"]:
                c = version.canon([e["exact"]]).get(e["exact"])
                if c and c != e["exact"]:
                    e["exact_src"], e["exact"] = e["exact"], c
            for key in ("auto", "sugg"):
                if e.get(key):
                    c = version.canon([e[key]["id"]]).get(e[key]["id"])
                    if c and c != e[key]["id"]:
                        e[key] = dict(e[key], id=c, id_src=e[key]["id"])


def apply_renames(chains: Sequence[dict], renames: Optional[dict]) -> int:
    """The user's reading of a place (``"<aid>|<i>"`` -> ``{name, term}``): which words are the name and which the
    transmission phrase («قرأت على» + «أبو محمد»). The place keeps its index, so decisions made on it stay valid; a place
    the source fixed (``exact``) is left alone. Returns how many places changed."""
    n = 0
    for ch in chains:
        for e in ch["elems"]:
            r = (renames or {}).get(f"{ch['aid']}|{e['i']}")
            name = " ".join(norm(r.get("name", "")).split()) if r else ""
            if not name or e.get("exact"):
                continue
            e.update(name=name, raw=name, term=" ".join(norm(r.get("term", "")).split()) or None, renamed=True,
                     kind="collector" if e["kind"] == "collector" else "name")
            for k in ("hai", "alts", "amb"):                # tied to the words the source tagged, not to these
                e.pop(k, None)
            n += 1
    return n


# ---------------------------------------------------------------------------
# the chain in its text: where each place stands (token spans), and the user's reading of it (parts.chain)
# ---------------------------------------------------------------------------
ADDED_BASE = 1000                     # a place the user added is 1000 + its position in parts.chain[aid].add, for good
_EQUIV = {"ابن": "بن", "ابی": "ابو", "ابا": "ابو"}
_EDGE_PUNCT = re.compile(r"^[\s،,.:;؛؟?!«»()\[\]{}\"'\-–—/]+|[\s،,.:;؛؟?!«»()\[\]{}\"'\-–—/]+$")   # not \W: harakat are not word characters


def hadith_words(rec: dict):
    """(tokens, words, n_sanad): the whole text of a hadith as ``tokens(sanad) + tokens(matn)``, with the raw spelling
    of each token (the normalised token when several tokens come from one raw word), and how many are the sanad's."""
    toks: List[str] = []
    words: List[str] = []
    n_sanad = 0
    for seg in ("sanad", "matn"):
        s = strip_tags(rec.get(seg) or "")
        tk, offs = tokens(s), token_offsets(s)
        for j, t in enumerate(tk):
            o = offs[j] if j < len(offs) else None
            w = s[o[0]:o[1]] if o and not (j and offs[j - 1][0] == o[0]) else t
            words.append(_EDGE_PUNCT.sub("", w) or w)
        toks += tk
        if seg == "sanad":
            n_sanad = len(tk)
    return toks, words, n_sanad


def _akey(t: str) -> str:
    return _EQUIV.get(t, t)


def _find(keys: List[str], nm: List[str], start: int) -> Optional[int]:
    n = len(nm)
    for p in range(start, len(keys) - n + 1):
        if keys[p:p + n] == nm:
            return p
    return None


def anchor_elems(toks: List[str], elems: Sequence[dict]) -> Dict[int, Optional[dict]]:
    """``{i: {t, a, b} | None}``: where each place of a chain stands in ``toks`` (``hadith_words``), left to right, each
    after the one before: the name as written without honorifics (ابن≡بن, ابی/ابا≡ابو), the transmission phrase
    [t, a) in front of it (the source's words when they are there, else the transmission words directly before it). The collector (the book's author) is never looked for."""
    keys = [_akey(t) for t in toks]
    out: Dict[int, Optional[dict]] = {}
    cur = 0
    for e in elems:
        if e.get("role") == "collector" or e.get("kind") == "collector":
            out[e["i"]] = None
            continue
        nm = [_akey(t) for t in sanad_parse._strip_honorific(norm(e.get("raw") or e.get("name") or "").split())[0]]
        a = _find(keys, nm, cur) if nm else None
        if a is None:
            out[e["i"]] = None
            continue
        b = a + len(nm)
        tm = [_akey(t) for t in norm(e.get("term") or "").split()]
        if tm and a - len(tm) >= cur and keys[a - len(tm):a] == tm:
            t = a - len(tm)
        else:                                                              # the source gave no phrase (KG): the transmission words in front of the name
            t = a
            while t > cur and a - t < 4 and sanad_parse.is_transmit(toks[t - 2] if t >= 2 else None, toks[t - 1]):
                t -= 1
        out[e["i"]] = dict(t=t, a=a, b=b)
        cur = b
    return out


def _span_ok(s, top: int) -> bool:
    return (isinstance(s, dict) and all(isinstance(s.get(k), int) and not isinstance(s.get(k), bool) for k in ("t", "a", "b"))
            and 0 <= s["t"] <= s["a"] < s["b"] <= top)


def merge_drops(chain_edits: Optional[dict], drops: Optional[Sequence[str]]) -> Optional[dict]:
    """``chain_edits`` (parts.chain) with the places removed on step 4's main page (identities.drops, ``"<aid>|<i>"``)
    added to their chain's ``drop``: one meaning for a removal wherever it was made, the place leaves the chain."""
    out = {aid: dict(ed) for aid, ed in (chain_edits or {}).items()}
    for occ in drops or ():
        aid, _, i = str(occ).rpartition("|")
        if aid and i.isdigit():
            ed = out.setdefault(aid, {})
            ed["drop"] = sorted(set(ed.get("drop") or []) | {int(i)})
    return out or None


def fill_terms(elems: Sequence[dict], toks: List[str], words: List[str], n_sanad: int, pins: dict) -> None:
    """The transmission phrase of each placed name: the words between it and the name before it in the text (never
    reaching back over the start of the matn; a blessing such as «رضي الله عنه» right after the name before belongs to
    that name, so the phrase then starts at the first transmission word), or the user's choice among those words
    (``pins`` {i: [t, e]}: words [t, e), t == e: no phrase). A choice no longer inside them (a name moved, added or
    removed) falls back to the default."""
    prev = 0
    for e in sorted((e for e in elems if e.get("span") and e.get("role") != "collector"), key=lambda e: e["span"]["a"]):
        a = e["span"]["a"]
        lo = n_sanad if prev < n_sanad <= a else prev
        p = pins.get(str(e["i"]), pins.get(e["i"]))
        if isinstance(p, (list, tuple)) and len(p) == 2 and lo <= p[0] <= p[1] <= a:
            t, te = p
        else:
            t, te = lo, a
            if t < a and toks[t] in sanad_parse.HONORIFIC:
                t = next((j for j in range(t + 1, a) if sanad_parse.is_transmit(toks[j - 1], toks[j])), t)
        e["span"] = dict(e["span"], t=t, **({"te": te} if te != a else {}))
        e["term"] = " ".join(norm(" ".join(words[t:te])).split()) or None
        prev = e["span"]["b"]


def apply_chain_edits(chains: Sequence[dict], texts: Dict[str, tuple], edits: Optional[dict]) -> int:
    """The user's reading of a chain in its text (``parts.chain``, keyed by chain ``aid``): ``span`` ``{i: {t, a, b}}``
    moves the boundaries of a place (transmission phrase [t, a), name [a, b), in the tokens of ``hadith_words``);
    ``add`` ``[{t, a, b}]`` are places the user added (the k-th is place ``1000 + k``, for good); ``drop`` ``[i]``
    removes places, ``term`` ``{i: [t, e]}`` is the user's choice of a place's transmission phrase (``fill_terms``: by
    default every word between it and the name before it). Place ids never change, so decisions keyed by ``aid|i`` stay valid; the chain is reordered by
    position in the text (a place not found in the text stays behind the one before it). A place whose words the
    user changed loses the source's link (kept as ``exact_was``). The collector is left alone. ``texts`` maps wid ->
    (tokens, words). Every place keeps its automatic reading in ``span_auto`` (what «back to automatic» would give).
    No two places share a word: an unedited place whose automatic words a user span now covers is left unplaced
    (``span`` None, behind the place before it) and the chain is flagged ``chain_overlap``. Returns how many places changed."""
    n = 0
    for ch in chains:
        ed = (edits or {}).get(ch["aid"])
        if not ed or ch["wid"] not in texts:
            continue
        tw = texts[ch["wid"]]
        toks, words, n_sanad = tw[0], tw[1], (tw[2] if len(tw) > 2 else 0)
        spans = anchor_elems(toks, ch["elems"])
        for e in ch["elems"]:
            e["span"] = e["span_auto"] = spans.get(e["i"])

        def set_words(e: dict, s: dict):
            raw = " ".join(words[s["a"]:s["b"]])
            e.update(raw=raw, name=" ".join(norm(raw).split()), term=" ".join(norm(" ".join(words[s["t"]:s["a"]])).split()) or None,
                     span=dict(t=s["t"], a=s["a"], b=s["b"]), renamed=True, kind="collector" if e.get("kind") == "collector" else "name",
                     imam_hint=s["b"] < len(toks) and toks[s["b"]] in sanad_parse.IMAM_HON)
            if e.get("exact"):
                e["exact_was"], e["exact"] = e["exact"], None
            for k in ("hai", "alts", "amb"):
                e.pop(k, None)

        by_i = {e["i"]: e for e in ch["elems"]}
        edited = set()
        for i, s in (ed.get("span") or {}).items():
            e = by_i.get(int(i))
            if e is None or e.get("role") == "collector" or not _span_ok(s, len(toks)):
                continue
            set_words(e, s)
            edited.add(e["i"])
            n += 1
        added = []
        for k, s in enumerate(ed.get("add") or []):
            if not _span_ok(s, len(toks)):
                continue
            e = _elem(ADDED_BASE + k, "", None, "name", added=True)
            e["span_auto"] = None
            set_words(e, s)
            added.append(e)
            n += 1
        drop = {int(i) for i in (ed.get("drop") or [])}
        orig = {id(e): k for k, e in enumerate(ch["elems"])}
        keep = [e for e in ch["elems"] if e["i"] not in drop or e.get("role") == "collector"]
        n += len(ch["elems"]) - len(keep)
        added = [e for e in added if e["i"] not in drop]
        # no two places share a word: the user's spans win over the automatic reading of a place they did not touch
        mine = [e["span"] for e in keep + added if e["i"] in edited or e.get("added")]
        for e in keep:
            sp = e.get("span")
            if sp and e["i"] not in edited and e.get("role") != "collector" and any(sp["a"] < u["b"] and u["a"] < sp["b"] for u in mine):
                e["span"] = None
                if "chain_overlap" not in ch["flags"]:
                    ch["flags"].append("chain_overlap")
        pos: Dict[int, float] = {}
        last = -1
        for e in keep:
            if e.get("role") == "collector":
                pos[id(e)] = -2
                continue
            if e.get("span"):
                last = e["span"]["a"]
            pos[id(e)] = last
        for e in added:
            pos[id(e)] = e["span"]["a"]
        if added or ed.get("span"):                    # a removal alone leaves the order as the source gave it
            ch["elems"] = sorted(keep + added, key=lambda e: (pos[id(e)], 1 if e.get("added") else 0, orig.get(id(e), 10 ** 9)))
        else:
            ch["elems"] = keep
        fill_terms(ch["elems"], toks, words, n_sanad, ed.get("term") or {})
        if ch.get("speaker"):
            ch["speaker"]["elem"] = None                   # written by the parser, read nowhere; stale after a reorder
        if len(ch["elems"]) < 2 and not ch.get("speaker") and "no_sanad" not in ch["flags"]:
            ch["flags"].append("no_sanad")
    return n


GENERIC_FIRST = {names.written_key(x) for x in sanad_parse._DATA["generic_first"]}
MATN_OPEN = {norm(x) for x in sanad_parse._DATA["matn_open"]}
ASK_WORDS = {norm(x) for x in ("سئل", "وسئل", "سأل", "سألت", "سألته", "وسألت", "فسألت", "سألنا")}      # the isnad turns into a question


def _asks(e: dict) -> bool:
    """The place is the one asked: «سئل» or «سألت» stands in its words or in the transmission phrase before it."""
    return bool(ASK_WORDS & set(norm(f"{e.get('raw') or ''} {e.get('term') or ''}").split()))


def _without_wording(elems: List[dict]) -> List[dict]:
    """The places without isnad wording read as narrators: words Noor kept between two narrators that are no name
    («قال سئل»: they stay in the link's phrase), and what follows the one asked («سئل أبو عبد الله عن الخمر فقال»): «عن»
    there introduces the question's subject, not a narrator. A place with a database id is never removed."""
    out, asked, imam = [], False, False
    for e in elems:
        free = not e["exact"] and e.get("role") != "collector"
        if free and e.get("hidden") and sanad_parse.not_a_name(e["name"]):
            continue
        w = norm(e["name"]).split()
        if free and imam and norm(e.get("term") or "").split()[:1] in (["قال"], ["وقال"], ["فقال"]) and w and (w[0] in MATN_OPEN or w[0] in ("وقال", "فقال", "قال")):
            continue                       # «عن أبي عبد الله قال ما بعث الله …»: the Imam's words, not a narrator (several Imams may follow one another)
        imam = bool(w) and e.get("role") != "collector" and (sanad_parse._starts_with(w, sanad_parse.IMAM_KUNYA) or bool(e.get("imam_hint")))
        if free and asked and norm(e.get("term") or "").split()[:1] == ["عن"]:
            asked = False
            continue
        asked = _asks(e) and not sanad_parse.not_a_name(e["name"])
        out.append(e)
    return out


BACKREF = set(sanad_parse.GAPS_STRIP) | {norm(x) for x in sanad_parse._DATA["back_ref"]}


def _without_backref(ch: dict) -> int:
    """«وبه قال: حدثنا …», «وبهذا الإسناد», «وعنه» as the first words of an isnad point to the isnad of the hadith before it in the book:
    they name nobody. The place is taken out (its number stays unused, as for any removal) and the chain says it begins by pointing back
    (flag ``gap:…``, as the parser does for «بهذا الاسناد»). A place with a database id is never taken out. Returns 1 when one was."""
    for k, e in enumerate(ch["elems"]):
        if e.get("role") == "collector" or e.get("kind") == "collector":
            continue
        if e["exact"] or e["kind"] != "name" or norm(e["name"]) not in BACKREF:
            return 0
        del ch["elems"][k]
        ch["flags"] = list(ch.get("flags") or []) + [f"gap:{e['raw']}"]
        return 1
    return 0


PAR_BASE = 500                       # the k-th further name of a place that held several is 500 + 8 × place + k − 1: below ADDED_BASE, stable


REPORT_BASE = PAR_BASE + 7             # the place a report names («… أن X حدثهم») is 500 + 8 × place + 7: the parallel split's own numbers stop at +5
REPORT_VERBS = {norm(x) for x in sanad_parse._DATA["report_verbs"]}


_ACCUSATIVE = {"ابا": "ابو", "ابنا": "ابن", "اباه": "ابیه", "اخاه": "اخیه"}


def _after_an(toks: Sequence[str]) -> List[str]:
    """The words after «أن» are in the accusative: «ابا هريرة» is «ابو هريره», «مالكا» is «مالك» (when the shorter word is the name the
    databases write), «اباه» is «ابیه» (his father)."""
    v = names.vocab()
    out = []
    for t in toks:
        if t in _ACCUSATIVE:
            t = _ACCUSATIVE[t]
        elif v and len(t) >= 4 and t.endswith("ا") and v.get(names.written_key(t[:-1]), 0) > 3 * v.get(names.written_key(t), 0):
            t = t[:-1]
        out.append(t)
    return out


def _is_nameish(toks: Sequence[str]) -> bool:
    """At most one word that no narrator's written name has (the vocabulary is empty without the names file: then no test)."""
    v = names.vocab()
    return not v or sum(1 for t in toks if v.get(names.written_key(t), 0) < 3) <= (1 if len(toks) > 1 else 0)


_THEN_TEXT = {norm(x) for x in ("ان", "انه", "انها", "انهم", "انهما", "إن", "إنه")}
_THEN_TEXT2 = {norm(x) for x in ("موقوفا", "مرفوعا", "إملاء", "حديث", "يرفعه", "قال", "قالت")}
_BEFORE_NAME = {norm(x) for x in ("كنت", "كنا", "عند", "مع", "دخلت", "دخلنا", "دخل", "على", "سأل", "سألت", "رجل", "رجلا", "خرجت", "خرج", "كان", "وكان", "في", "وفي", "رواية", "وفي", "زعم", "تفسير", "من", "ومن", "طريق",
                                  "مسند", "لقيت", "أتيت", "صحبت", "حججت", "رأيت", "سمعت", "حضرت", "شهدت", "الأول", "الثاني", "الثالث", "الرابع", "حديث", "وحديث", "رواية", "إلى", "كتب", "كتبت", "بعث", "أرسل", "باب", "كلام",
                                  "أرى", "أراه", "ذكر", "وذكر")}


_CITES = {norm(x) for x in ("أخرج", "وأخرج", "أخرجه", "وأخرجه", "روى", "وروى", "رواه", "ورواه", "روينا", "وروينا", "في", "من", "طريق", "صحيح", "سنن", "كتاب", "جامع", "مسند", "ذلك", "بإسنادنا", "إلى", "ك", "أيضا")}
# the authors who are cited so («أخرج الحاكم», «روينا في صحيح مسلم», «وروى ابن السني بإسناده»); the longer name first
_CITED_MEN = {tuple(norm(n).split()): pid for ns, pid in (
    ("البخاري", "kg:6817"), ("مسلم", "kg:7457"), ("أحمد|أحمد بن حنبل", "kg:488"), ("أبو داود|أبي داود", "kg:3567"), ("الترمذي", "kg:30371"), ("النسائي", "kg:9880"), ("ابن ماجه", "kg:31013"), ("مالك", "kg:6659"),
    ("الدارمي", "kg:4900"), ("الحاكم", "kg:29795"), ("البيهقي", "kg:9624"), ("الطبراني", "kg:18570"), ("الدارقطني", "kg:24549"), ("البزار", "kg:10089"), ("ابن السني", "kg:10233"), ("أبو نعيم|أبي نعيم", "kg:9927"),
    ("ابن عساكر", "kg:46607"), ("ابن أبي شيبة", "kg:5049"), ("ابن جرير", "kg:28842"), ("عبد الرزاق", "kg:4533"), ("ابن مردويه", "noor:8620"), ("أبو يعلى|أبي يعلى", "kg:10025"), ("ابن عدي", "kg:22580"), ("ابن سعد", "kg:29199"),
    ("ابن أبي حاتم", "kg:20916"), ("ابن أبي الدنيا", "kg:23092"), ("ابن المنذر", "kg:28540"), ("ابن حبان", "kg:28916"), ("ابن خزيمة", "kg:28668"), ("سعيد بن منصور", "kg:3401"), ("عبد بن حميد", "kg:4232"),
    ("نعيم بن حماد", "kg:7912"), ("الصدوق|ابن بابويه|أبي جعفر بن بابويه", "noor:5507"), ("الكليني", "noor:5717"), ("العياشي", "noor:5629")) for n in ns.split("|")}
_SG_NAMES = {tuple(norm(k).split()): v for k, v in _SG["suyuti_names"].items()}
_COLLECTORS = sorted(_CITED_MEN, key=len, reverse=True)
# when they died: a book whose author died before that does not cite them («حديث رواه أبو نعيم عن سفيان» in Ibn Abi Hatim's Ilal, d. 327, is al-Fadl b. Dukayn)
_CITED_DIED = {"kg:6817": 256, "kg:7457": 261, "kg:488": 241, "kg:3567": 275, "kg:30371": 279, "kg:9880": 303, "kg:31013": 273, "kg:6659": 179, "kg:4900": 255, "kg:29795": 405, "kg:9624": 458, "kg:18570": 360, "kg:24549": 385,
               "kg:10089": 292, "kg:10233": 364, "kg:9927": 430, "kg:46607": 571, "kg:5049": 235, "kg:28842": 310, "kg:4533": 211, "noor:8620": 410, "kg:10025": 307, "kg:22580": 365, "kg:29199": 230, "kg:20916": 327, "kg:23092": 282,
               "kg:28540": 318, "kg:28916": 354, "kg:28668": 311, "kg:3401": 227, "kg:4232": 249, "kg:7912": 228, "noor:5507": 381, "noor:5717": 329, "noor:5629": 320}
_CITING = {norm(x) for x in ("أخرج", "وأخرج", "أخرجه", "وأخرجه", "أخرجها", "رواه", "ورواه", "روينا", "وروينا", "صحيح", "سنن", "مسند", "جامع", "ك")}      # (not «روى»: «روى أحمد عن أبيه» is a narrator of the isnad)
_RELATED = {norm(x) for x in ("رواه", "ورواه", "روينا", "وروينا")}                                    # (a narrator «روى» as well)
AUTO_SRC_FA["cited_collector"] = "نویسنده‌ی کتابِ حدیث که متن از او نقل می‌کند: «أخرج مسلم عن …»، «رواه الترمذي»، «روينا في سنن ابن ماجه»"


def _name_in_wording(chains: Sequence[dict]) -> int:
    """«عن أبيه أن رسول الله», «عائشة أنها سئلت», «كنت عند أبي عبد الله», «في تفسير علي بن إبراهيم»: places that are dropped as wording though a narrator stands in them.
    The name goes in the place, the words stay in ``raw``. Not when the man stands beside it already."""
    n = 0
    for ch in chains:
        els = ch["elems"]
        for j, e in enumerate(list(els)):
            if e["kind"] != "name" or e.get("exact") or e.get("role") == "collector" or e.get("alts") or e.get("hai"):
                continue
            j = next(x for x, y in enumerate(els) if y is e)
            t = norm(e["name"] or "").split()
            also, told = [], None
            if not 2 <= len(t) <= 40 or names.is_written(names.written_key(" ".join(t))):
                continue
            got, kind = None, "name"
            q = next((q for q in range(1, min(9, len(t))) if t[q] in _THEN_TEXT or t[q] in _THEN_TEXT2 and (q + 1 == len(t) or t[q] != norm("حديث") or t[q + 1] in (norm("طويل"), norm("قال")))), 0)
            if t[0] in _NOBODY or t[0].startswith(norm("عنه")):
                continue
            if q and (q == 1 and t[0] in _RELATIVE_WORDS):
                got, kind = t[:1], "relative"
            elif q and names.is_written(names.written_key(" ".join(t[:q]))) and t[0] not in _THEN_TEXT and not not_a_narrator(" ".join(t[:q])) and (q > 1 or names.is_usual(names.written_key(t[0]))):
                got = t[:q]
                r = _after_an(t[q + 1:]) if t[q] in (norm("أن"), norm("إن")) else []      # («عبيد الله بن عبد الله أن ابن عباس قال»: the next narrator)
                if r and len(r) <= 8 and names.is_written(names.written_key(" ".join(r))) and (len(r) > 1 or names.is_usual(names.written_key(r[0]))) and not not_a_narrator(" ".join(r)) \
                        and not sanad_parse._starts_with(r, sanad_parse.PROPHET) and r[0] not in _RELATIVE_WORDS:
                    told = r
            elif not q:
                q = next((q for q in range(1, min(6, len(t) - 1)) if t[q] not in _BEFORE_NAME or t[q + 1] == norm("بن")), 0)       # («في تفسير علي بن إبراهيم»: his name, no preposition)
                rest = t[q:]
                if q and all(x in _BEFORE_NAME for x in t[:q]) and 2 <= len(rest) <= 9 and names.is_written(names.written_key(" ".join(rest))) and not not_a_narrator(" ".join(rest)) \
                        and (_LOOKS_LIKE_A_NAME & set(rest) or names.written_key(" ".join(rest)) in _WORDED_NAMES):
                    got = rest
            if not got and t[0] in _CITES:
                q = next((q for q in range(1, len(t)) if t[q] not in _CITES), 0)
                r = [norm("ابن")] + t[q + 1:] if t[q] == norm("بن") else t[q:]
                got = next((list(x) for x in _COLLECTORS if q and tuple(r[:len(x)]) == x), None)
                kind = "name"
                r = r[len(got):] if got else []
                while r and len(also) < 6:
                    y = next((y for y, z in enumerate(r[:5]) if z[:1] == "و"), None)     # («وأبو نعيم في الطب والديلمي»)
                    if y is None:
                        break
                    r = r[y + 1:] if r[y] == "و" else [r[y][1:]] + r[y + 1:]
                    x = next((x for x in _COLLECTORS if tuple(r[:len(x)]) == x), None)
                    if x and list(x) != got and list(x) not in also:
                        also.append(list(x))
                    r = r[len(x):] if x else r[1:]
            if not got:
                continue
            k = names.written_key(" ".join(got))
            near = [names.written_key(x["name"] or "") for x in els[max(0, j - 1):j] + els[j + 1:j + 2]]
            if kind == "name" and any(k == x or f" {k} " in f" {x} " or x and f" {x} " in f" {k} " for x in near):
                continue
            if kind == "relative" and (not j or els[j - 1].get("role") == "collector"):
                continue
            e["name"], e["kind"] = " ".join(got), kind
            for y in ("clean", "parts", "frag", "clean0", "k0"):
                e.pop(y, None)
            if also and 0 <= e["i"] <= 61:
                e["par"] = e["i"]
                els[j + 1:j + 1] = [_elem(PAR_BASE + 8 * e["i"] + z, " ".join(x), "و", raw=" ".join(x), par=e["i"], partner=True) for z, x in enumerate(also)]
            if told and 0 <= e["i"] <= 61:
                els[j + 1:j + 1] = [_elem(PAR_BASE + 8 * e["i"], " ".join(told), norm("أن"), raw=" ".join(told), imam_hint=bool(e.get("imam_hint")))]
                e["imam_hint"] = False
            n += 1
    return n


def _split_reported(chains: Sequence[dict], wits: Sequence[dict]) -> int:
    """«قرأت على أحمد بن قاسم أن قاسم بن اصبغ حدثهم»: A says that B told them, so B is the next narrator, A's teacher. The parser keeps
    «A أن B» as one place (the words «حدثهم» are left out of it). It is split in two when the words after the place are an isnad verb
    of that kind (a plain «قال» or «كان» is the story's, not the isnad's: «أن عمر سأل النبي» stays as it is). A keeps the place's
    number, B is a new place 500 + 8 × place + 7 with the phrase «ان». Places with a database id, the user's own readings and the
    places already split are left alone. Returns the number of places made."""
    made = 0
    recs = {w["wid"]: w for w in wits}
    for ch in chains:
        if ch["wid"] not in recs or not any(e["kind"] == "name" and not e["exact"] and "ان" in (e.get("name") or "").split()[1:-1] for e in ch["elems"]):
            continue
        tw = hadith_words(recs[ch["wid"]])
        spans = anchor_elems(tw[0], ch["elems"])
        out = []
        for e in ch["elems"]:
            sp = spans.get(e["i"])
            t = (e.get("name") or "").split()
            k = t.index("ان", 1) if "ان" in t[1:-1] else 0
            left, right = " ".join(t[:k]), " ".join(_after_an(t[k + 1:]))
            ok = (k and sp and not e["exact"] and e.get("role") != "collector" and e["kind"] == "name" and not e.get("renamed") and not e.get("added")
                  and not e.get("par") and sp["b"] < len(tw[0]) and tw[0][sp["b"]] in REPORT_VERBS
                  and REPORT_BASE + 8 * e["i"] < ADDED_BASE
                  and sanad_parse.strip_nonname(left, False)["core"] == left and sanad_parse.strip_nonname(right, False)["core"] == right
                  and not sanad_parse.not_a_name(left) and not sanad_parse.not_a_name(right) and "ان" not in right.split()
                  and len(right.split()) <= 8 and _is_nameish(left.split()) and _is_nameish(right.split()))
            if not ok:
                out.append(e)
                continue
            out.append(dict(e, name=left, raw=" ".join(e["raw"].split()[:k]) if len(e["raw"].split()) == len(t) else left, cands=[],
                            kind="anon" if sanad_parse.is_anon(left) else "name", **{"report_of": REPORT_BASE + 8 * e["i"]}))
            out.append(dict(e, name=right, raw=right, cands=[], i=REPORT_BASE + 8 * e["i"], term="ان", report_from=e["i"],
                            kind="anon" if sanad_parse.is_anon(right) else "name"))
            for x in out[-2:]:
                for key in ("clean", "parts", "frag", "span", "span_auto"):
                    x.pop(key, None)
            made += 1
        ch["elems"] = out
    return made


def _split_parallel(chains: Sequence[dict]) -> int:
    """«ابيه ومحمد بن يحيى» is two places, narrators at the same level (``par`` = the first one's place number on all of them): each
    its own name card, its own person; the isnad's other places see the level as one (``_beside``) and the graph makes one chain
    of every combination. The first name keeps the place's number, so decisions made on the place stay with it. Places with a
    database id are never split. Returns the number of places made."""
    made = 0
    for ch in chains:
        out = []
        for e in ch["elems"]:
            # (without the wide cut: which places a chain has, and their numbers, are as they were; a part is cut when it is read)
            parts = clean_parts(e["name"], wide=False) if (not e["exact"] and e.get("role") != "collector" and e["kind"] == "name"
                                                           and not e.get("par") and not e.get("added")) else []
            if len(parts) < 2 or len(parts) > 7 or PAR_BASE + 8 * e["i"] + len(parts) - 1 >= ADDED_BASE:
                out.append(e)
                continue
            for j, part in enumerate(parts):
                x = dict(e, name=part, raw=part, cands=[], par=e["i"], term=e["term"] if j == 0 else "و",
                         i=e["i"] if j == 0 else PAR_BASE + 8 * e["i"] + j - 1,
                         kind="anon" if sanad_parse.is_anon(part) or sanad_parse.is_anon_group(part) else "name")
                for k in ("clean", "parts", "frag", "span", "span_auto"):
                    x.pop(k, None)
                out.append(x)
            made += len(parts) - 1
        ch["elems"] = out
    return made


def build(wits: Sequence[dict], version=None, renames: Optional[dict] = None, chain_edits: Optional[dict] = None) -> dict:
    """identities.json: chains with candidates, and the name cards to decide.

    ``wits`` are witness records (``corpus.get``) of the selected witnesses (copies excluded). ``version`` is a
    ``narrator_versions.Version`` (None: raw, every id apart). ``renames`` are the user's corrections of where a name
    begins and ends in a place (``apply_renames``); ``chain_edits`` their reading of whole chains in the text
    (``apply_chain_edits``), which wins over a rename of the same place."""
    version = version or narrator_versions.RAW
    chains: List[dict] = []
    trad = {w["wid"]: (w.get("tradition") or ("sunni" if w["corpus"] == "kg" else "shia")) for w in wits}
    flags: List[dict] = []
    for w in wits:
        ch = chains_for(w)
        if not ch:
            flags.append(dict(kind="no_chain", ref=w["wid"], message="no isnad could be read for this witness"))
        chains.extend(ch)
    for ch in chains:                                  # Places keep their numbers, as with a removal in the chain editor.
        ch["elems"] = _without_wording(ch["elems"])
        _without_backref(ch)
    if chain_edits:
        wids = {aid.split("#")[0] for aid in chain_edits}
        apply_chain_edits(chains, {w["wid"]: hadith_words(w) for w in wits if w["wid"] in wids}, chain_edits)
        moved = {f"{aid}|{i}" for aid, ed in chain_edits.items() for i in (ed.get("span") or {})}
        renames = {k: v for k, v in (renames or {}).items() if k not in moved}
    apply_renames(chains, renames)
    _name_in_wording(chains)                          # «أبيه أن رسول الله», «كنت عند أبي عبد الله»
    _split_reported(chains, wits)
    _with_raised(chains, wits)
    _split_parallel(chains)
    _spell_out(chains, wits)
    _the_sheikh(chains, wits)
    for ch in chains:                                  # «أبيه عليه السلام» in Noor's slots, «حدثني أبي» ...
        for e in ch["elems"]:
            if e.get("abbrev"):
                continue
            if not e["exact"] and e["kind"] == "name" and (sanad_parse.is_anon_group(e["name"]) or any(
                    sanad_parse.is_anon_group(p) or sanad_parse.is_anon(p) for p in clean_parts(e["name"])[:1])):
                e["kind"] = "anon"                                 # «العدة» (the Kafi's abbreviation): an unnamed group
            if not e["exact"] and e["kind"] == "name" and relative_word(e["name"]):
                e["kind"], e["name"] = "relative", relative_word(e["name"])
    attach_candidates(chains, trad)
    n_auto = auto_links(chains, trad, wits)
    _collapse_chains(chains, version)
    for ch in chains:
        ch["tradition"] = trad.get(ch["wid"]) or ("sunni" if ch["source"] == "kg" else "shia")
    cards = make_cards(chains, trad)
    n_veto = _veto_defaults(cards, trad)
    n_exact = sum(1 for ch in chains for e in ch["elems"] if e["exact"])
    n_el = sum(len(ch["elems"]) for ch in chains)
    return dict(chains=chains, cards=cards, flags=flags,
                stats=dict(chains=len(chains), elements=n_el, exact=n_exact, cards=len(cards),
                           undecided_by_default=sum(1 for c in cards.values() if not c["default"]), auto=n_auto, vetoed=n_veto,
                           sugg=sum(1 for ch in chains for e in ch["elems"] if e.get("sugg"))))


def resolve(ident: dict, decisions: Optional[dict] = None, version=None) -> dict:
    """Apply the user's choices. Returns chains of node ids plus the node table.

    decisions = {choices: {card_key: "noor:12" | "kg:7" | "none"}, merges: [[nid, nid]], overrides: {"aid|i": nid},
                 drops: ["aid|i"], splits: {"split:1": {label, from}}}
    Merges may name any node (noor:/kg: people, name:/rel:/anon: places with no person, split: people). A split
    person is a set of places the user moved off an identity (``overrides[place] = "split:<n>"``); ``splits`` only
    labels them.
    A card without a choice takes its default (a ``high`` candidate), else becomes a name-only node
    and is listed in ``undecided``. A dropped place is no narrator (isnad wording read as a name): it stays in
    the chain with ``dropped`` and no node. Merged ids are one person, named by the Noor id when there is one.
    The narrator database ``version`` decides which Noor/KG ids are one person (``same``: id -> canon id); a node's
    ``ext`` lists every id of its person, which is where the graph looks facts up."""
    version = version or narrator_versions.RAW
    d = decisions or {}
    choices, overrides = d.get("choices", {}), d.get("overrides", {})
    drops = set(d.get("drops", []))
    approved = d.get("approved", {}) or {}                  # place -> the person the user confirmed for an automatic link
    splits = d.get("splits", {}) or {}
    cards = ident["cards"]
    nodes: Dict[str, dict] = {}
    chains_out = []
    undecided = set()
    all_ids = [c["id"] for ch in ident["chains"] for e in ch["elems"] for c in e["cands"][:1]]
    all_ids += [v for v in choices.values() if isinstance(v, str)]
    all_ids += [v for v in overrides.values() if isinstance(v, str)] + [x for m in d.get("merges", []) for x in m]
    all_ids += [v for v in approved.values() if isinstance(v, str)]
    all_ids += list((d.get("dates") or {}))
    same = version.canon(all_ids)
    # the user's merges are taken after the version's mapping, so a merge naming any member id still applies
    canon = _union([[same.get(a, a), same.get(b, b)] for a, b in d.get("merges", [])])
    for ch in ident["chains"]:
        out = []
        for e in ch["elems"]:
            occ = f"{ch['aid']}|{e['i']}"
            tier = None
            if occ in drops:
                out.append(dict(i=e["i"], nid=None, tier="dropped", name=e["name"], collector=e.get("role") == "collector", dropped=True,
                                **({"par": e["par"]} if e.get("par") is not None else {}), **({"rep": 1} if e.get("report_from") else {})))
                continue
            if occ in overrides:
                v = overrides[occ]
                nid, tier = (None, "name") if v in (None, "none") else (v, "chosen")
            elif e["exact"]:
                nid, tier = e["exact"], "exact"
            elif e["kind"] == "anon":
                nid, tier = f"anon:{ch['aid']}:{e['i']}", "anon"
            else:
                cd = cards.get(e.get("card"))
                if occ in approved and (e.get("auto") or e.get("sugg")):
                    nid, tier = approved[occ], "chosen"
                elif e["kind"] == "relative" and e["cands"] and e["cands"][0].get("derived") and e.get("card") not in choices:
                    nid, tier = e["cands"][0]["id"], "derived"
                elif cd is not None and cd["key"] in choices:
                    v = choices[cd["key"]]
                    nid, tier = (None, "name") if v in (None, "none") else (v, "chosen")
                elif e.get("auto"):                           # the middle level: used, and waiting for the user's approval
                    nid, tier = e["auto"]["id"], "default"
                elif cd is not None and cd["default"]:
                    nid, tier = cd["default"], "default"
                else:
                    nid, tier = None, "name"
                    if cd is not None:
                        undecided.add(cd["key"])
            if nid is None:
                nid = (f"rel:{ch['aid']}:{e['i']}" if e["kind"] == "relative"
                       else f"name:{' '.join(norm(e['name']).split())}")      # = node_name (anon places have their id)
            src = nid
            nid = same.get(nid, nid)
            nid = canon.get(nid, nid)
            node = nodes.setdefault(nid, dict(id=nid, names=[], tiers=set(), n=0, ext=[]))
            for x in (nid, src):
                for m in _ext_ids(x, version):
                    if m not in node["ext"]:
                        node["ext"].append(m)
            if nid.startswith("split:") and "label" not in node:
                node["label"] = str((splits.get(nid) or {}).get("label") or e["name"])
            if e["name"] not in node["names"]:
                node["names"].append(e["name"])
            node["tiers"].add(tier)
            node["n"] += 1
            out.append(dict(i=e["i"], nid=nid, tier=tier, name=e["name"], collector=e.get("role") == "collector",
                            **({"par": e["par"]} if e.get("par") is not None else {}), **({"rep": 1} if e.get("report_from") else {}),
                            **({"auto": e["auto"]["rule"]} if tier == "default" and e.get("auto") and nid == e["auto"]["id"] else {})))
        chains_out.append(dict(aid=ch["aid"], wid=ch["wid"], source=ch["source"], elems=out, speaker=ch["speaker"],
                               quoted_work=ch["quoted_work"], flags=ch["flags"]))
    for n in nodes.values():
        n["tiers"] = sorted(n["tiers"])
        if n.get("label") and n["label"] in n["names"]:     # a split person is named by the user's label
            n["names"].remove(n["label"])
        if n.get("label"):
            n["names"].insert(0, n["label"])
    alias = dict(same)
    alias.update({a: canon.get(b, b) for a, b in same.items()})
    alias.update(canon)
    return dict(chains=chains_out, nodes=nodes, undecided=sorted(undecided), same_person=same, alias=alias,
                dropped=sorted(drops & {f"{ch['aid']}|{e['i']}" for ch in ident["chains"] for e in ch["elems"]}))


def _ext_ids(nid: str, version) -> List[str]:
    """Every database id of the person ``nid`` stands for (itself, for an id the version does not merge)."""
    mem = [m["id"] for m in version.members(nid)]
    return mem or ([nid] if nid.startswith(("noor:", "kg:", "wiki:")) else [])


def node_name(ch: dict, e: dict) -> str:
    """The node id a place resolves to when no person is chosen for it (what ``resolve`` falls back to)."""
    if e.get("kind") == "anon":
        return f"anon:{ch['aid']}:{e['i']}"
    if e.get("kind") == "relative":
        return f"rel:{ch['aid']}:{e['i']}"
    return f"name:{' '.join(norm(e['name']).split())}"


def with_node_ids(ident: dict) -> dict:
    """Add ``node_name`` to every element (for display, not stored): the step-4 page merges and splits
    name-only people by these ids and must not recompute ``norm`` in JavaScript."""
    for ch in ident.get("chains", []):
        for e in ch["elems"]:
            e["node_name"] = node_name(ch, e)
    return ident


def _union(pairs) -> Dict[str, str]:
    """id -> the id its group is known by (Noor id first, then kg, a split person, a name, ...) for the user's merges."""
    up: Dict[str, str] = {}

    def find(x):
        while up.setdefault(x, x) != x:
            x = up[x]
        return x
    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            up[ra] = rb
    groups: Dict[str, List[str]] = defaultdict(list)
    for x in list(up):
        groups[find(x)].append(x)
    out = {}
    rank = {"noor": 0, "kg": 1, "wiki": 1.5, "split": 2, "name": 3, "rel": 4, "anon": 5}
    for g in groups.values():
        name = min(g, key=lambda x: (rank.get(x.split(":")[0], 6), x))
        out.update({x: name for x in g if x != name})
    return out


def approved_pins(ident: dict, approved: Optional[dict]) -> dict:
    """The approvals the graph has to know: those naming another person than the place's automatic link, and every approval of a
    suggestion (below the middle level: used nowhere until it is approved). An approval of the automatic link itself changes nothing in
    the tree, so it is not part of the graph's key; one the model has since left behind is."""
    auto = {f"{ch['aid']}|{e['i']}": e["auto"]["id"] for ch in ident.get("chains", []) for e in ch["elems"] if e.get("auto")}
    sugg = {f"{ch['aid']}|{e['i']}" for ch in ident.get("chains", []) for e in ch["elems"] if e.get("sugg") and not e.get("auto")}
    return {k: v for k, v in (approved or {}).items() if (k in auto and auto[k] != v) or k in sugg}      # (a suggestion used nowhere until approved: it changes the tree)
