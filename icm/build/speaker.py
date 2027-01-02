"""Whose words the isnad ends with: ``python -m icm build speaker`` (after the last step, beside ``roads``). «… عن آبائه قال قال رسول الله»: the Prophet is no narrator of ours (``identity.noor_chains`` takes him out of Noor's isnad,
and the parser ends before him), so page and tree ended with the man before him. He stands in a table of his own, ``chain_speaker`` (hrow, aid, name, pid, tier, rule), and no narrator, count or measure moves:
    noor    Noor links «رسول الله ص» as the last name of the isnad: exact
    words   he is named right behind the chain's last narrator, in the isnad or the first words of the text, with nothing but words of telling and honorifics between, and he is the one told of: «قال رسول الله», «عن النبي»,
            «أن رسول الله …», «سمعت النبي», «نهى رسول الله»; also when the text names the last narrator again («فقال عمر سمعت رسول الله»). Not «رأيت النبي», «أتى رجل النبي»: the story of another man
Not where a chain has him as a place already."""
from __future__ import annotations

import sqlite3
import time
from typing import List, Optional, Tuple

from .. import config, sanad_parse
from ..text import norm

N = lambda s: {norm(x) for x in s.split("|")}
HON = N("صلى|الله|عليه|عليها|عليهم|عليهما|وآله|آله|واله|اله|و|وسلم|سلم|السلام|سلام|ص|ع|صلعم|رضي|رضى|عنه|عنها|عنهم|عنهما|تعالى|رحمه|رحمة|رحمت|كرم|وجهه|صلوات|صلواته|وعلى|على|أهل|بيته|الطاهرين|الطيبين|وصحبه|أجمعين|عز|وجل|ورضي|وعليه|ذريته")
TELL = N("قال|قالت|قالا|قالوا|وقال|فقال|يقول|تقول|يقولون|أنه|أنها|أنهما|أنهم|إنه|إن|أن|وأن|عن|وعن|سمعت|سمع|سمعه|سمعنا|يحدث|حدث|حدثني|حدثنا|حدثه|حدثهم|أخبرني|أخبرنا|أخبره|أخبرهم|يخبر|ذكر|يذكر|روى|يروي|رفعه|يرفعه|رفع|يرفع|مرفوعا|الحديث|إلى|به|"
         "لي|لنا|أيضا|جميعا|كلهم|كلاهما|أظنه|قد|جدي|جده|جدنا|حدثاه|أنبأنا|أنبأه|قلت|يبلغ|يأثره|يسنده|أسنده|بلغني|بلغنا|لما|في|حديث|قوله|رضوان|أبيه|آبائه|ما|أنا|إنا|معاشر|الناس|يا|بإسناده|بالإسناد|حديثه")
# he is its subject: «نهى رسول الله», «صلى النبي» (who «أتى» or «رأى» him is another man)
ACTS = N("كان|وكان|كانت|نهى|أمر|قضى|لعن|رخص|أوصاني|أمرني|أمرنا|نهاني|نهانا|علمني|علمنا|خطبنا|وقت|فرض|حرم|جعل|سن|وضع|صلى|خرج|دخل|بعث|بعثني|بعثنا|سئل|اعتمر|حج|طاف|قطع|رجم|أقطع|قام|خطب|مر|نظر|كتب|أوصى|قرأ|دعا|دعاني|قسم|عق|احتجم|نحر|ضحى|تزوج|أكل|شرب|أطعم|توضأ|"
         "اغتسل|أعطى|أعطاني|آلى|أجرى|عرض|لقي|نزل|قدم|ركب|أخذ|ترك|سمى|كسا|استعمل|أجاز|رد|حكم|عهد|آخى|أخبر|بشر|شبر|استسقى|غزا|حاصر|أوتر|قنت|سجد|سها|جمع|قصر|أفطر|صام|اعتكف|بايع|بايعنا|أسرى|نهانى|حدث|يأمر|ينهى|يصلي|يصوم|يقرأ|قبل|مسح|لبى|أهل|استقبل|رأى|افتتح")
BEFORE = N("قال|قالت|وقال|فقال|يقول|عن|وعن|إلى|أن|وأن|إن|سمعت|سمع|حدثني|حدثنا|أخبرني|أخبرنا|جدي|جده|جدنا|لي|لنا|بلغني|يحدث|قول|قوله") | ACTS
RAISED = N("رفعه|يرفعه|رفع|يرفع|مرفوعا|أسنده|يسنده|بإسناده|بالإسناد|رفعوه|رفعاه|يبلغ")                     # «يرفعه إلى النبي»; «أهدى إلى النبي» is a story
COMPOUND = N("ابن|أبو|أبي|أبا|عبد|بن|أم")
SAID = N("قال|فقال|وقال|قالت|فقالت|ثم|إن|أن|يا")
TITLES = [norm(x).split() for x in ("رسول الله", "النبي", "نبي الله", "رسول رب العالمين", "رسولنا", "نبينا")]
PROPHET = "noor:2512"


def title_at(t: List[str], k: int) -> int:
    """The number of words of his title at ``k``; 0: none."""
    return max((len(w) for w in TITLES if t[k:k + len(w)] == w), default=0)


def told(t: List[str], at: int) -> Optional[Tuple[int, int]]:
    """Behind the narrator that ends before ``t[at]``: where he is named, when he is the one quoted."""
    k = at
    while k < len(t) and k - at < 24:
        n = title_at(t, k)
        if n:
            if k == at or t[k - 1] not in BEFORE or t[k - 1] == norm("إلى") and not any(x in RAISED for x in t[max(0, at - 3):k]):
                return None
            return k, k + n
        if t[k] not in TELL and t[k] not in HON and not (t[k] in ACTS and title_at(t, k + 1)):
            return None
        k += 1
    return None


def find(sanad: str, matn: str, last: List[str]) -> Optional[str]:
    """His written title when he is quoted right behind one of the names ``last`` (the last step's narrators), or None."""
    t = norm(sanad or "").split()
    cut = len(t)
    t += norm((matn or "")[:400 if sanad else 1200]).split()
    for name in last:
        w = norm(name or "").split()
        while w and w[-1] in HON and len(w) > 1:
            w.pop()
        if not w:
            continue
        for k in range(min(len(t), cut + 12) if cut else len(t), len(w) - 1, -1):    # (the last place he is written at; an isnad that stands in the text has no end we know)
            if t[k - len(w):k] == w:
                got = told(t, k)
                if got:
                    return " ".join(t[got[0]:got[1]])
    # he is named once more in the story, and tells then: «… أن عمر بن الخطاب سئل عن هذه الآية، فقال عمر سمعت رسول الله»
    m = norm((matn or "")[:1200]).split()
    for name in last if sanad else ():
        w = norm(name or "").split()
        while w and w[-1] in HON and len(w) > 1:
            w.pop()
        short = w[:2] if w and w[0] in COMPOUND else w[:1]
        for k in range(len(short) + 1, len(m)):
            if short and len(short[-1]) > 2 and m[k - len(short):k] == short and m[k - len(short) - 1] in SAID and m[k:k + 1] != [norm("بن")]:
                got = told(m, k)
                if got:
                    return " ".join(m[got[0]:got[1]])
    return None


def slots(ids) -> dict:
    """(Noor's hadith number, isnad) -> the title, where its last name is he."""
    from .. import identity
    c = identity._nconn()
    return {(h, s): title for h, s, title in c.execute("select hadith_id, sanad_idx, title from slot where ravi_id=?", (identity.PROPHET_ID,))}


def rows(c: sqlite3.Connection, lo: int, hi: int, noor: dict, every: bool = False):
    """(hrow, aid, name, rule) of the chains of the rows lo..hi. ``every``: what the words say, beside Noor's answer (to measure)."""
    import itertools
    tx = {r: (i, sa, ma) for r, i, sa, ma in c.execute("select rowid, id, sanad, substr(matn, 1, 1200) from hadith where rowid between ? and ?", (lo, hi))}
    q = c.execute("select hrow, aid, name, pid, tier, role, term, src from chain_narrator where hrow between ? and ? order by hrow, aid, seq", (lo, hi))
    for (h, aid), pl in itertools.groupby(q, key=lambda r: r[:2]):
        pl = list(pl)
        live = [p for p in pl if p[5] == "narrator" and p[4] != "frag"]
        if h not in tx or any(p[3] == PROPHET for p in live):
            continue
        hid, sa, ma = tx[h]
        x = aid.partition("#")[2]
        tag = noor.get((int(hid) - config.NOOR_OFFSET, int(x))) if str(hid).isdigit() and x.isdigit() else None
        last, z = [], len(live) - 1
        while z >= 0:
            last.append(live[z][2])
            if live[z][6] != "و":
                break
            z -= 1
        said = find(sa, ma, last) if last and (every or not tag) else None
        if every:
            yield h, aid, tag, said, pl[0][7] == "noor_slots", hid, live
        elif tag or said:
            yield h, aid, tag or said, "noor" if tag else "words"


_db = None
_noor = None


def _part(ab: Tuple[int, int]) -> list:
    global _noor
    if _noor is None:
        _noor = slots(None)
    c = sqlite3.connect(f"file:{_db}?mode=ro", uri=True)
    return list(rows(c, *ab, _noor))


def _init(db: str) -> None:
    global _db
    _db = db


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print, workers: int = 6, noor: Optional[dict] = None) -> dict:
    """The table anew. ``noor``: Noor's answers, when they are given (tests); then in this process."""
    global _noor
    from multiprocessing import get_context
    t0 = time.time()
    db = db or config.V02_DB
    c = sqlite3.connect(db, timeout=600)
    top = c.execute("select max(rowid) from hadith").fetchone()[0] or 0
    parts = [(a, a + 9999) for a in range(1, top + 1, 10000)]
    if noor is not None or top < 20000:
        _init(db)
        _noor = noor or {}
        got = [x for p in parts for x in _part(p)]
    else:
        with get_context("spawn").Pool(workers, _init, (db,)) as pool:
            got = [x for part in pool.imap_unordered(_part, parts) for x in part]
    c.execute("drop table if exists chain_speaker")
    c.execute("create table chain_speaker(hrow integer, aid text, name text, pid text, tier text, rule text, primary key (hrow, aid)) without rowid")
    c.executemany("insert or ignore into chain_speaker values (?,?,?,?,?,?)", [(h, a, name, PROPHET, "exact" if rule == "noor" else "auto", rule) for h, a, name, rule in sorted(got)])
    c.commit()
    n = dict(c.execute("select rule, count(*) from chain_speaker group by 1"), hadiths=c.execute("select count(distinct hrow) from chain_speaker").fetchone()[0])
    c.close()
    log(f"[{time.time() - t0:4.0f}s] {n}")
    return n
