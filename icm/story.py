"""Whom the last man of a chain met, asked or heard, when only the first words of the text say so: «… عن نافع» | «أن رجلا أتى ابن عمر فقال …», «رأيت أبا أمامة يمسح على العمامة»,
«دخلت على عائشة وعليها درع قطري». ``sanad_parse.opening`` reads «سألت» and «سمعت»; here are the other verbs.

A name counts only when chains end with it (``data/story_ends.json``: written names that are the last of at least 10 sure chains, nearly always the same man, who is the last of his chains in 45% of his
places or more), so a man of the story who hands on nothing («فلان بن فلان») is no find. Never the Prophet: he is no narrator. «أن عليا …», «كان عمر …» are left out: more often a story about him.
Measured (2026-12-30): 12 of 12 on the open half of the gold set, all known already; of 60 new ones read by eye behind a man of the middle of chains 58 right."""
from __future__ import annotations

import functools
import json
import os
from typing import Optional

from . import names
from .sanad_parse import _OPEN_TAGS, PROPHET_HON, norm, plain_ala

_W = lambda s: {norm(x) for x in s.split()}
LEAD = _W("قال قالت وقال فقال انه انها و اني لقد قالا قد قالوا ثم فقد انهم")
_ON = {norm("على"), "فوق"}                               # («فوق»: ``plain_ala``'s word for the preposition)
VERBS: dict = {}                                        # verb -> what may stand between it and the name («-»: nothing)
for _v, _p in (("رأيت رايت", "-"), ("رأى راى", "-"), ("سأل سألنا", "-"), ("أتيت", "- الى"), ("أتينا أتى", "-"), ("لقيت لقينا", "-"), ("دخلت دخلنا دخل", "على"), ("قدمت قدمنا", "على"), ("شهدت شهدنا", "- مع"),
               ("شهد", "-"), ("صليت", "مع خلف وراء الى"), ("صلينا صلى", "مع خلف وراء"), ("صحبت جالست", "-"), ("سمع سمعنا", "-"), ("خرجت خرجنا", "مع"), ("كنت كنا", "مع عند"), ("كان", "مع عند"),
               ("جلست", "الى عند"), ("حججت سافرت طفت مررت مشيت", "مع"), ("انطلقت", "مع الى"), ("بت", "عند"), ("أرسلني بعثني", "-"), ("أرسلت كتبت كتبنا", "الى"), ("كتب", "- الى"), ("جاء جئت", "- الى"),
               ("سئل سئلت", "-"), ("خطبنا خطب وعظنا", "-"), ("أمرني أمرنا نهاني أوصاني", "-"), ("قلت قلنا قيل", "ل"), ("قرأت", "على"), ("حضرت", "-")):
    for _x in _v.split():
        VERBS.setdefault(norm(_x), set()).update(y for z in _p.split() for y in (_ON if z == "على" else {"" if z == "-" else norm(z)}))
ONESELF = _W("رأيت سألنا أتيت أتينا لقيت لقينا دخلت دخلنا قدمت قدمنا شهدت صليت صحبت جالست كنت كنا جلست حججت قلت كتبت")      # behind a man who is himself the last of chains (a companion): only what he did himself
SOMEBODY = _W("رجلا رجل امراة ناسا قوما نفرا اعرابيا رجلين اناسا")
SITTING = _W("جالسا قاعدا جلوسا قعودا يوما")
_NOT_AFTER = _W("بن ابن بنت")


@functools.lru_cache(1)
def ends() -> frozenset:
    with open(os.path.join(os.path.dirname(__file__), "data", "story_ends.json"), encoding="utf-8") as f:
        return frozenset(json.load(f)["names"])


def _name(t, j, lam=False) -> Optional[str]:
    """The longest name at ``t[j]`` that chains end with."""
    u = t[j:j + 7]
    if u and lam:
        x = u[0]
        if x[:1] != "ل" or len(x) < 4:
            return None
        u = [("ال" + x[2:]) if x[1] == "ل" else x[1:]] + u[1:]
    for n in range(len(u), 0, -1):
        if not (n < len(u) and u[n] in _NOT_AFTER) and names.written_key(" ".join(u[:n])) in ends():
            k = names.written_key(" ".join(u[:n]))
            return " ".join(u[:next(m for m in range(1, n + 1) if names.written_key(" ".join(u[:m])) == k)])      # (without «عليه السلام»)
    return None


def _met(t, i) -> Optional[tuple]:
    v = t[i] if i < len(t) else ""
    if v not in VERBS and v[:1] in ("و", "ف") and v[1:] in VERBS:
        v = v[1:]
    if v not in VERBS:
        return None
    j = i + 1
    while j < len(t) and t[j] in SITTING and j < i + 3:
        j += 1
    for p in VERBS[v]:
        if p == "ل" or p == "" or j < len(t) and t[j] == p:
            got = _name(t, j + (p not in ("", "ل")), p == "ل")
            if got:
                return v, got
    return None


def met(matn: Optional[str], last: str = "") -> Optional[dict]:
    """{name, term} of the one the first words tell of. ``last``: the written key of the chain's last man."""
    t = norm(plain_ala(_OPEN_TAGS.sub(" ", (matn or "")[:600]))[:320]).split()
    i, other = 0, False
    while i < min(4, len(t)) and t[i] in LEAD:
        i += 1
    got = _met(t, i)
    if not got and i < len(t) and (t[i] in SOMEBODY or t[i] in (norm("أن"), norm("إن")) and t[i + 1:i + 2] and t[i + 1] in SOMEBODY):
        other = True
        got = next((x for x in (_met(t, j) for j in range(i + 1, min(i + 7, len(t)))) if x), None)
    if not got or last in ends() and (other or got[0] not in ONESELF):
        return None
    return dict(name=got[1], term=got[0])


SAID = _W("قال قالت وقال وقالت فقال فقالت")
_TO_ME, _WAS, _SAYS = _W("لي لنا"), _W("كان وكان كانت وكانت"), _W("يقول تقول")
_HONOUR = _W("رضي الله عنه عنها عنهما عنهم عليه السلام عليهما عليها عليهم رحمه تعالى ع صلوات كرم وجهه")
_TOLD = _W("يوم يوما ذات له لها لهم لنا")
_SIR = _W("رسول نبي امير رب ايها")
_LI = _W("ابي ابن بني عبد رسول امراته ابنه ابنته اخيه ابيه امه عمه اصحابه جلسايه رجل")
_NOBODY_SAID = {names.written_key(x) for x in ("أبو القاسم", "أبو محمد")}              # the Prophet; and a kunya whose man the databases get wrong here (3 of 4)
_NOT_TO = _W("لما لقد لان لكل ليس لولا لعن لعل لكن لكم لنا")


def _known(n) -> bool:
    return names.is_written(names.written_key(n))


def _told_to(t, z) -> bool:
    """«قال معاوية لأبي الطفيل», «قال المقداد يا رسول الله»: a man of the story who talks to another, no link of the chain."""
    while z < len(t) and t[z] in _HONOUR:
        z += 1
    if z >= len(t):
        return False
    w = t[z]
    if w in _TOLD or w == norm("يا") and z + 1 < len(t) and t[z + 1] in _SIR:
        return True
    if len(w) < 4 or w[0] != "ل" or w in _NOT_TO:
        return False
    return w[1:] in _LI or names.written_key(w[1:]) in ends() or w[1] == "ل" and len(w) > 4 and _known("ال" + w[2:]) or w[1:3] != "ال" and _known(w[1:])


def _nobody(t, n, z) -> bool:
    more = t[z] if z < len(t) else ""                       # («أبو بكر» of «قال أبو بكر الحميدي»: another man)
    return names.written_key(n) in _NOBODY_SAID or more in PROPHET_HON or (more[:2] == "ال" and more[-1] == "ی" and more != norm("النبي") and (_known(f"{n} {more}") or n.startswith("ابو ") and _known(more)))


def said(matn: Optional[str]) -> Optional[dict]:
    """{name, term} of the one whose words the text is, when it opens with him: «… عن مجاهد» | «قال عمر: أنا فئة كل مسلم», «قال لي ابن عباس …», «كان معاذ بن جبل يقول …». The same names as in ``met``.
    Only behind a man who is no Imam (``identity._with_story``). Measured 2026-12-30 on isnads Noor linked by hand: he is their last man in 137 of 145; the other 8 all stand behind an Imam."""
    t = norm(plain_ala(_OPEN_TAGS.sub(" ", (matn or "")[:600]))[:320]).split()
    i = 0
    while i < min(4, len(t)) and t[i] in LEAD:
        i += 1
    if i and t[i - 1] in SAID:
        me = i < len(t) and t[i] in _TO_ME
        n = _name(t, i + me)
        z = i + len(n.split()) if n else 0
        if n and not _nobody(t, n, z + me) and (me or not _told_to(t, z)):
            return dict(name=n, term=t[i - 1])
    if i < len(t) and t[i] in _WAS:
        n = _name(t, i + 1)
        if n:
            z = i + 1 + len(n.split())
            while z < len(t) and t[z] in _HONOUR:
                z += 1
            if z < len(t) and t[z] in _SAYS and not _nobody(t, n, z):
                return dict(name=n, term=t[z])
    return None
