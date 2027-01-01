"""Open "narrators" that are words of the text («یجلس», «رکعتی الفجر», «قال لبیک وسعدیک»): ``python -m icm build wording`` (the last step before ``roads``). They become ``frag`` (no narrator), which the page and
the tree leave out. Only places nobody was found for are touched; a man who was given to a place stays, also where its key is such a word («ومنها أن صفوان بن يحيى» is keyed «منها», and the man is right).

``find()`` (``python -m icm.build.wording``) decides and writes data/wording_places.json. A word is known by where it stands in all the texts: «حمزة» stands behind «بن», «أبو», «عن», «حدثنا» or before «بن» in
most of its uses, «نحبها» never. A place goes when none of its words, in the key and in the whole written piece, is a word of names, and it is no word nobody knows. Kept on purpose:
    unnamed people («رجلا», «فقهاء أهل المدينة», «بعض أصحابنا»), angels, titles of Imams; names with a letter glued on («لعطاء», «سليكا»)
    a single word behind «عن», «حدثنا» … with a narrator after it: a man written wrongly («عن سمعي عن أبي صالح» = سمي)
    a short piece before «عن», «قال» … or «و» and a name: the end of a name that was cut off («ییل عن جابر» = إسرائیل)
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import re
import sqlite3
from collections import Counter
from typing import Dict, List, Optional, Sequence

from .. import config, fill, identity
from ..text import norm
from . import rijal

RULE = "wording_word"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "wording_places.json")
_AID = re.compile(r"v02:(\d+)#")
_A = lambda x: fill.akey(norm(x))
_W = lambda s: {y for x in s.split() for y in (_A(x), *fill.words(x))}

_BEFORE = _W("بن ابن بنت ابنة أبو أبي أبا أم")
_TELL = _W("عن حدثنا حدثني أخبرنا أخبرني أنبأنا أنبأني ثنا أنبأ سمعت سمع")
_AFTER = _W("بن بنت ابن")
_KIN = _BEFORE | _W("عبد ابنا ابني بني آل مولى أخو أخي عم خال جد غلام امرأة زوج")
_ANGEL = _W("جبرئيل جبرائيل جبراييل جبريل ميكائيل ميكاييل إسرافيل عزرائيل الخضر إبليس")
_TITLE = _W("الحجة القائم القايم المهدي العالم الإمام النبي نبي رسول أمير المؤمنين الصادق الباقر الكاظم الرضا الجواد الهادي العسكري السجاد الزهراء البتول الأمير الوصي الخليفة الفقيه الشيخ السيد القاضي الحافظ سيد "
            "سيدنا مولانا مولاي شيخنا مولاك سيدي الإمامين الصادقين أحدهما الصالح السبط الشهيد الدين")
_FOLK = _W("رجل رجلا رجال رجلان رجلين امرأة امراه نسوة نساء شيخ شيوخ أشياخ مشيخة مشايخ قوم ناس أناس نفر رهط جماعة بعض بعضهم أصحاب أصحابنا أصحابه أصحابي الصحابة صحابي التابعين التابعون فقهاء الفقهاء علماء العلماء "
           "جارية أعرابي إنسان إنسانا أهل شاب فتى عجوز خادم خادمه جار جيراننا جدة جدته جده جدهن أمه عمته عمتي خالته خالتي خالي عمي أخته أخوه أخيه أخاه ابنته بنتي ابنك ولدي ولده ولد زوجته زوجي زوجك زوجها امراته والدي والده "
           "والدته والدتي والدك أباه أبوه أبيه بيه ابيها أبيك صاحب صاحبها صاحبه صاحبنا صاحبي رفيقي صديق ربيبة ربيبه راهب يهودي نصراني غير غيره غيرهم أحد الثقة ثقة ثقاته ثقاتي أمهات آباء آبائه أبائي عدة سائل رسولا كاتب مؤذن "
           "حرسي خصي فلان فلانة الأنصار المهاجرين الأزواج أزواج بنو ملك الملك مولاه مولاته جاريته جاريتي حاجب وكيل السفير عبدة "
           "شقران الحي يثق أثق آباؤه آباؤنا محدث مورخ شارح المظهر الكاشف النصيف هرقل قيصر المقوقس الأسقف الحبر الحواريين الملا القطب كاتبه شخص الثبت الثقات شيوخنا شيوخه مشايخه مشايخنا امراتي زوجاته نساؤه أولاده أبناؤه")
_SPEAKS = _W("عن قال قالت يقول أنه أنها أن حدثنا حدثني أخبرنا أخبرني أنبأنا أنبأ ثنا نا أنا سمعت رضي ع عليه عليها عليهما رحمه")
_LETTERS = "ابتثجحخدذرزسشصضطظعغفقکلمنهوی"
_ALI, _ALLAH, _SERVANT, _AND = _A("علي"), _A("الله"), _W("عبد عبيد"), "و"


def _count_part(args) -> List[Counter]:
    db, lo, hi = args
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    n, at = Counter(), Counter()
    for s, m in c.execute("select sanad, substr(matn, 1, 3000) from hadith where rowid between ? and ?", (lo, hi)):
        w = fill.keys_of(s or "", m or "")
        n.update(w)
        for x, y in zip(w, w[1:]):
            if x in _BEFORE or x in _TELL:
                at[y] += 1
            if y in _AFTER:
                at[x] += 1
    return [n, at]


_SIGLA = {y for z in identity.SIGLA for y in fill.words(z)}


class Words:
    """``n``: how often a word stands in the texts; ``at``: how often where a name stands; ``linked`` / ``wording``: in how many different written names, of men found and of pieces that are no names."""

    def __init__(self, n: Counter, at: Counter, linked: Counter, wording: Counter):
        self.n, self.at, self.linked, self.wording = n, at, linked, wording

    def share(self, w: str) -> float:
        return self.at[w] / self.n[w] if self.n[w] else 0.0

    def kind(self, w: str) -> str:
        """``name``, ``text`` or ``?`` (too rare to tell)"""
        if w in _KIN or w in _ANGEL or w in _TITLE or w in _FOLK:
            return "name"
        bare = [x for x in (w[1:] if w[:1] in "ولبفک" and len(w) > 3 else "", w[:-1] if w[-1:] == "ا" and len(w) > 3 else "", w[1:-1] if w[:1] in "ولبف" and w[-1:] == "ا" and len(w) > 5 else "",
                            w[2:] if w[:2] in ("یا", "ول", "وب", "فل") and len(w) > 4 else "") if x]
        if w[:2] == "ال" and len(w) > 4:
            bare.append(w[2:])                                                   # («الشقران»)
        if any(x[:2] == "ال" and (x[-1:] == "ی" and len(x) > 4 or x[-2:] == "یه" and len(x) > 6) for x in [w] + bare):       # («والعیاشی», «رابعه القیسیه»)
            return "name"
        if w[-1:] == "ی" and self.linked["ال" + w] >= 2 or w[:3] in ("ابو", "ابی", "ابن") and len(w) > 5 and self.n[w] < 1000:       # («عیاشی», «ابوموسی» in one word)
            return "name"
        if any(x in _KIN or x in _ANGEL or x in _TITLE or x in _FOLK or self.n[x] >= 3 and self.share(x) >= .25 and self.at[x] >= 3 for x in bare):
            return "name"
        if self.n[w] < 6:
            return "?"
        return "name" if self.share(w) >= .08 or self.linked[w] >= 3 and self.linked[w] > self.wording[w] / 2 else "text"

    def kinds(self, w: Sequence[str]) -> List[str]:
        """Word by word; «علی» and «الله» are words of names only beside others («علی بن …», «عبد الله»)"""
        out = []
        for q, x in enumerate(w):
            if x == _ALI and len(w) > 1 and 0 < q and not (q + 1 < len(w) and w[q + 1] in _KIN) and w[q - 1] not in _KIN:
                out.append("text")
            elif x == _ALLAH and len(w) > 1 and not (q and w[q - 1] in _SERVANT):
                out.append("text")
            else:
                out.append(self.kind(x))
        return out

    def no_name(self, key: str, written: str) -> bool:
        w = fill.words(key)
        if not w:
            return False
        k = self.kinds(w)
        if "name" in k or not ("?" not in k or k.count("text") >= 2 and k.count("?") == 1 and len(k) >= 3):
            return False
        if len(w) > 1 and (self.linked["".join(w[:2])] >= 2 or self.linked["".join(w[-2:])] >= 2):      # a name broken in two («العمر کی»)
            return False
        if len(w) == 2 and w[1][:2] == "ال" and any(self.linked[x] >= 3 and self.share(x) >= .01 for x in (w[0], w[0][:-1] if w[0][-1:] == "ا" else "")):          # («خیرا النساج»)
            return False
        return "name" not in self.kinds(fill.words(written)[:12])


def words_of(db: str, workers: int = 6) -> Words:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    top = c.execute("select max(rowid) from hadith").fetchone()[0] or 0
    size = top // (workers * 4) + 1
    parts = [(db, a, a + size - 1) for a in range(1, top + 1, size)]
    n, at = Counter(), Counter()
    if workers < 2:
        got = map(_count_part, parts)
        for x, y in got:
            n.update(x); at.update(y)
    else:
        with mp.get_context("fork").Pool(workers) as pool:
            for x, y in pool.imap_unordered(_count_part, parts):
                n.update(x); at.update(y)
    sets = [Counter(), Counter()]
    for j, q in enumerate(("kind = 'name' and tier in ('auto', 'exact')", f"tier = 'frag' and coalesce(rule, '') <> '{RULE}'")):
        for k, in c.execute(f"select distinct coalesce(k, clean, name) from chain_narrator where role = 'narrator' and {q}"):
            sets[j].update(set(fill.words(k or "")))
    return Words(n, at, *sets)


def keys_next(h: int, x: str, c: sqlite3.Connection, w: Words) -> bool:
    """Does the word make a name together with the letters behind it («بلا ل»)?"""
    s, m = c.execute("select sanad, substr(matn, 1, 3000) from hadith where rowid = ?", (h,)).fetchone()
    keys = fill.keys_of(s or "", m or "")
    p = fill.find(keys, [x], 0)
    return p is not None and p + 1 < len(keys) and len(keys[p + 1]) <= 2 and keys[p + 1] not in _SPEAKS and w.linked[x + keys[p + 1]] >= 3 and w.share(x + keys[p + 1]) >= .25


def find(db: Optional[str] = None, w: Optional[Words] = None, workers: int = 6) -> dict:
    """{chain: [[number, key], …]} of the open places that are words of the text"""
    db = db or config.V02_DB
    w = w or words_of(db, workers)
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    maybe = set(c.execute("select aid, i from chain_narrator_maybe")) if c.execute("select 1 from sqlite_master where name = 'chain_narrator_maybe'").fetchone() else set()
    out: Dict[str, list] = {}
    rows = c.execute("select hrow, aid, i, seq, k, name, term from chain_narrator where role = 'narrator' and kind = 'name' and tier = 'none' and coalesce(rule, '') not in ('missed', 'picked', 'mended') "
                     "and coalesce(flag, '') not like '%stated%' and k is not null order by hrow, aid, seq").fetchall()
    for h, aid, i, seq, k, name, term in rows:
        if (aid, i) in maybe or not w.no_name(k, name or ""):
            continue
        x = fill.words(k)
        if len(x) == 1:
            last = fill.words(term or "")[-1:]
            if last and last[0] in _TELL and (w.n[x[0]] < 30 or c.execute("select 1 from chain_narrator where hrow = ? and aid = ? and seq > ? and pid is not null limit 1", (h, aid, seq)).fetchone()):
                continue
            if len(x[0]) <= 4 or w.n[x[0]] < 20:
                s, m = c.execute("select sanad, substr(matn, 1, 3000) from hadith where rowid = ?", (h,)).fetchone()
                keys = fill.keys_of(s or "", m or "")
                p = fill.find(keys, x, 0)
                if p is None or p + 1 < len(keys) and x[0] not in _SIGLA and (keys[p + 1] in _SPEAKS or keys[p + 1][:1] == _AND and (w.kind(keys[p + 1]) == "name" or keys[p + 1][1:] in _KIN | {"ابی", "ابا"})):
                    continue
            if keys_next(h, x[0], c, w):
                continue
        elif len(x) == 2:                                                        # a name cut off at the start of the text («بید الله عن إبراهيم» = عبيد الله)
            s, m = c.execute("select sanad, substr(matn, 1, 3000) from hadith where rowid = ?", (h,)).fetchone()
            keys = fill.keys_of(s or "", m or "")
            if keys[:2] == x and keys[2:3] and keys[2] in _SPEAKS and not all(y in _SIGLA for y in x) and (len(x[0]) <= 4 or any(w.share(z + x[0]) >= .25 and w.at[z + x[0]] >= 20 for z in _LETTERS)):
                continue
        out.setdefault(aid, []).append([i, k])
    return out


def take_out(c: sqlite3.Connection) -> int:
    return rijal.take_out(c, RULE)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    data = rijal.load(DATA) if data is None else data
    n = dict(no_name=0, gone=0)
    want = {m.group(1) for a in data or {} for m in (_AID.match(a),) if m}
    hrow = {str(i): r for r, i in c.execute("select rowid, id from hadith") if str(i) in want} if want else {}
    for aid, ps in (data or {}).items():
        m = _AID.match(aid)
        h = hrow.get(m.group(1)) if m else None
        for i, k in ps:
            r = c.execute("select rowid, pid, tier, rule, score, how from chain_narrator where hrow = ? and aid = ? and i = ? and k = ? and tier = 'none' and pid is null", (h, aid, i, k)).fetchone() if h else None
            if r is None:                                                        # (a man was found for it since, or it is read otherwise)
                n["gone"] += 1
                continue
            how = json.dumps(dict(src=RULE, was=list(r[1:])), ensure_ascii=False, separators=(",", ":"))
            c.execute("update chain_narrator set tier = 'frag', rule = ?, how = ? where rowid = ?", (RULE, how, r[0]))
            n["no_name"] += 1
    return n


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import steps, wording
    return steps.run(wording, db, data, log)


if __name__ == "__main__":
    got = find()
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False, separators=(",", ":"))
    print(sum(map(len, got.values())), "places in", len(got), "chains ->", DATA)
