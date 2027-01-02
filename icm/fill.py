"""Names of an isnad that no place of its chain covers (since identify 61).

The other rules lay lists beside lists (``identity._with_skipped``: our reading beside hadith.ai's); a man both lists miss stays missing. Here the *words* are walked: a stretch of
the isnad column no place stands on, behind a word of transmission («عن», «حدثنا») or behind «و» after a man of the chain, and before the isnad's next word, that holds a name the
databases write, is a narrator («عن جابر الجعفي قال حدثني وصي الوصيين … أبو جعفر محمد بن علي باقر علم النبيين عن أبيه», «صفوان عن سعيد بن محمد الطاطري عن أبيه»).

``uncovered(toks, spans, keys)`` is grammar and names only; ``identity._filled`` puts what it finds into the chain. How right it is is measured with somebody else's reading of the
same texts (``build/reader_diff.py``), not with our parser's.
"""
from __future__ import annotations

import difflib
import re
from typing import Dict, List, Optional, Sequence, Tuple

from . import names, sanad_parse
from .text import norm

# ---------------------------------------------------------------------------
# laying names on the words of a text (also used by build/reader_diff.py)
# ---------------------------------------------------------------------------
_EQUIV = {norm("ابن"): norm("بن"), norm("أبي"): norm("أبو"), norm("أبا"): norm("أبو")}


def akey(t: str) -> str:
    return _EQUIV.get(t, t)


def parts(t: str) -> List[str]:
    """«عبدالله» is two words, as «عبد الله»."""
    return ["عبد", t[3:]] if t.startswith("عبدال") and len(t) > 6 else [t]


def words(name: Optional[str]) -> List[str]:
    """A name's words as they are looked for: normalised, without honorifics, «ابن» = «بن», «أبي» = «أبو»."""
    out: List[str] = []
    for t in sanad_parse._strip_honorific(norm(name or "").split())[0]:
        out += spelled(t)
    return out


def spelled(t: str) -> List[str]:
    """One word as it is compared: «عبدالله» = «عبد الله», «طاووس» = «طاوس», «العلا» = «العلاء»."""
    if t.startswith("عبدال") and len(t) > 6:
        return ["عبد", t[3:]]
    return [akey(t.replace("وو", "و").rstrip("ء"))] if len(t) > 3 else [akey(t)]


def same_man(a: str, b: str) -> bool:
    """The same name in another spelling, by its letters («عياضا الأشعري» / «عياض الأشعري», «خلاس» / «خلاص»), «يعني» and «هو» left out."""
    x, y = ("".join(t for t in q.split() if t not in _MEANS) for q in (a, b))
    return alike(a, b) or min(len(x), len(y)) > 3 and difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.72


_MEANS = {norm(q) for q in ("يعني", "هو", "وهو", "الإمام", "الشيخ")}


def find(keys: Sequence[str], w: Sequence[str], start: int = 0) -> Optional[int]:
    """Where the words stand from ``start`` on; a glued «و» / «ف» / «ل» before the first one is allowed («والفضل بن دكين», «لأبي عبد الله»)."""
    n = len(w)
    if not n:
        return None
    f, rest = w[0], list(w[1:])
    return next((p for p in range(start, len(keys) - n + 1) if (keys[p] == f or keys[p][1:] == f and keys[p][:1] in "وفل" or keys[p][2:] == f and keys[p][:2] in ("ول", "فل")
                 or keys[p][:1] == "ل" and akey(keys[p][1:]) == f or f[:2] == "ال" and keys[p] in ("ل" + f[1:], "ول" + f[1:])) and list(keys[p + 1:p + n]) == rest), None)


def keys_of(sanad: str, matn: str) -> List[str]:
    """The words of a hadith (isnad and the text's first 1,500 letters) as names are looked for in them."""
    return [y for x in (sanad or "", (matn or "")[:1500]) for t in norm(sanad_parse._OPEN_TAGS.sub(" ", x)).split() for y in spelled(t)]


def alike(a: str, b: str) -> bool:
    return bool(a and b) and (a == b or min(len(a), len(b)) > 3 and (f" {a} " in f" {b} " or f" {b} " in f" {a} "))


def lay(keys: Sequence[str], lists: Sequence[List[str]]) -> List[Optional[Tuple[int, int]]]:
    """Where each name stands, in order; one that is not found after the one before is looked for from the start."""
    out, at = [], 0
    for w in lists:
        p = find(keys, w, at)
        if p is None:
            p = find(keys, w)
        elif w:
            at = p + len(w)
        out.append((p, p + len(w)) if p is not None else None)
    return out




_N = lambda *x: {norm(y) for y in x}
TOLD = _N("عن", "حدثنا", "حدثني", "أخبرنا", "أخبرني", "أنبأنا", "أنبأني", "ثنا", "نا", "أنا", "أبنا", "سمعت", "حدثناه", "أخبرناه", "حدثنيه", "أخبرنيه", "أنبأ", "نبأ", "حدثه", "حدثهم", "أخبره", "أخبرهم")      # a narrator follows
SAID = _N("قال", "قالا", "قالوا", "قالت", "يقول", "يرفعه", "رفعه", "جميعا", "كلاهما", "كلهم", "معا", "بإسناده", "أنه", "أنها", "أنهما", "أنهم", "يحدث", "يرويه", "مرفوعا", "ح", "أن", "واللفظ", "قراءة", "إملاء", "إجازة")
IBN = _N("بن", "ابن", "بنت")
KUNYA = _N("أبو", "أبي", "أبا", "أم")
NO_END = IBN | KUNYA | _N("عبد", "مولى", "المعروف", "الملقب", "يعني", "هو", "وهو")
CITES = _N("كتاب", "كتابه", "كتابي", "تفسير", "تفسيره", "مسند", "صحيح", "سنن", "تاريخ", "باب", "حديث", "الحديث", "خبر", "قصة", "سورة", "خط", "بخط", "نسخة", "ترجمة", "فضائل", "مناقب", "مقتل", "أخبار", "دعاء", "خطبة", "ولد", "آل", "بني",
           "بنو", "أصحاب", "بيت", "قبر", "مسجد", "دار", "زمن", "عهد", "أيام", "قوم", "قرية", "بحق", "فضل", "شأن", "ذكر", "وصية", "أهل", "صاحب", "طريق", "زيارة", "رسالة", "نهج", "رواية", "مجلس", "بمشهد", "مشهد", "سنة", "شهر", "حق", "قول")
PRAISE = _N("وصي", "الوصيين", "الأوصياء", "وارث", "النبيين", "المرسلين", "زين", "العابدين", "سيد", "سيدي", "مولاي", "مولانا", "سيدنا", "حجة", "الإمام", "العبد", "الصالح", "خير", "البرية", "قرة", "إمام", "المتقين", "المسلمين", "باقر", "علم", "صادق", "الأئمة", "الأتقياء")
_HON = sanad_parse.HONORIFIC | _N("الله", "عنه", "عنهما", "عنها", "عنهم", "السلام", "وآله", "آله", "وسلم", "وعلى", "وأرضاه", "الصلاة", "والسلام", "أجمعين", "تعالى", "وجل", "ورضوانه", "وبركاته", "ورحمة", "روحه", "سره", "وجهه")
_GLUE = "وف"
_BEFORE_HEAD = _N("قال", "وقال", "روى", "وروى", "حديث", "طريق", "رواية", "ثم", "الحديث", "وقد", "ومنه", "منه", "وفيه", "فيه")
_ASK_OF = _N("سألت", "سألته", "سألنا", "سألناه", "سئل", "سأل", "سأله", "يسأل", "قوله", "سألها", "سؤال")
_TO = _N("باسناده", "بإسنادنا", "بإسناد", "بالإسناد", "إسناده", "مرفوعا", "يرفعه", "رفعه", "رفعوه", "المتصل", "مسندا", "بسنده", "بسندهم", "بأسانيده", "بأسانيدهم", "بأسانيدنا", "بإسنادهم", "أسنده", "ينتهي", "ينميه", "يسنده")      # … «إلى» a narrator
_KIN = [norm(x).split() for x in ("ابن عم", "ابن عمي", "ابن أخي", "ابن أخ", "عم لي", "خال لي", "ابن أخت", "ابن خالي", "ابن أبيه", "ابن أخيه", "ابن عمه", "ابن أخته")]      # («حدثني ابن عم لي»: no name)
_NUMBERS = {norm(x) for x in sanad_parse._DATA["number_words"]}
_INTO = _N("في", "إلى")
_NO_HEAD = _N("رجل", "رجلا", "رجال", "بعض", "الثقة", "ثقة", "غيره", "غيرهم", "الثقات", "قوم", "جماعة", "صالح", "هاشم")
_ANON = tuple(norm(x) for x in ("رجل من أصحابنا", "بعض أصحابنا", "بعض أصحابه", "عدة من أصحابنا", "عدة من أصحابه", "غير واحد من أصحابنا", "غير واحد", "جماعة من أصحابنا", "رجل", "رجلا", "رجال", "شيخ من أصحابنا"))


def bare(t: str, words) -> bool:
    return t in words or len(t) > 2 and t[0] in _GLUE and t[1:] in words


def bared(t: str, words) -> str:
    return t if t in words or not (len(t) > 2 and t[0] in _GLUE and t[1:] in words) else t[1:]


def _known(w: Sequence[str], alone: bool) -> bool:
    """A name the databases write; a single word only where ``alone`` (behind a word of transmission) and usual, and no word that is another thing as often."""
    if not w or w[0] in sanad_parse.NON_NAME or w[-1] in NO_END or any(re.search(r"\d", t) for t in w) or any(t in _INTO for t in w[1:]) or sanad_parse.not_a_name(" ".join(w)):
        return False
    if w[0] in _NUMBERS or list(w[:2]) in _KIN or w[0] in _HON or w[0] in CITES or sanad_parse._starts_with(w, sanad_parse.PROPHET) or w[0] in sanad_parse.RELATIVES and (len(w) == 1 or w[0] != norm("أبي")):      # («أبي عبد الله» is a kunya)
        return False
    k = names.written_key(" ".join(w))
    if len(w) == 1:
        return alone and len(w[0]) > 2 and (names.is_usual(k) or w[0][-1] == "ا" and len(w[0]) > 3 and names.is_usual(names.written_key(w[0][:-1])))      # («سمع مكحولا»)
    return names.is_written(k)


_NOT_IN_A_NAME = _N("به", "بهذا", "ما", "لا", "في", "من", "إلى", "على", "كان", "وقع", "ووقع", "كلاهما", "هذا", "هذه", "الذي", "التي", "وهو", "عن", "أول", "أحد", "وأول")


def _ali(t: Sequence[str], q: int) -> bool:
    """The word «علی» (as normalised) is the name, not «على»: after «بن», before «بن», or first."""
    return t[q] == norm("علي") and (q == 0 or t[q - 1] in IBN or q + 1 < len(t) and t[q + 1] in IBN)


def _long(w: Sequence[str]) -> bool:
    """«أحمد بن محمد بن موسى بن هارون الطاطري»: a full name nobody has written so, whose first word is a usual name and that has a father."""
    return 3 <= len(w) <= 18 and w[0] not in CITES and w[0] not in sanad_parse.NON_NAME and w[-1] not in NO_END and bool(IBN & set(w[1:4])) and (w[0] in KUNYA or names.is_usual(names.written_key(w[0]))) \
        and not any(re.search(r"\d", t) or t in CITES or t in _HON or t in SAID or t in TOLD or t in _NOT_IN_A_NAME and not _ali(w, q) or q > 1 and t[0] == "ی" and len(t) > 3 and not names.is_usual(names.written_key(t)) for q, t in enumerate(w))


def read(w: List[str], alone: bool) -> Optional[Tuple[int, int, str]]:
    """(from, to, how) of the man in a stretch of words, or None. ``whole``: the stretch is his name (with a word of description after it at most); ``praise``: it stands inside words of
    praise («وصي الوصيين … أبو جعفر محمد بن علي باقر علم النبيين»)."""
    if _known(w, alone) or _long(w):
        return 0, len(w), "whole"
    if len(w) > 2 and w[0] in sanad_parse.RELATIVES and w[0] != norm("أبي") and (_known(w[1:], False) or _long(w[1:])):
        return 1, len(w), "whole"                                          # («و عن أبيه و أخيه علي بن محمد و …»)
    praise = len(PRAISE & {t[1:] if t[0] in _GLUE and t[1:] in PRAISE else t for t in w})
    best = None
    for n in range(min(12, len(w)), 1, -1):
        for a in range(0, len(w) - n + 1):
            x = w[a:a + n]
            if _known(x, False):
                best = (a, a + n); break
        if best:
            break
    if not best:
        return (0, 1, "first") if alone and _known(w[:1], True) and len(w) > 1 and w[1] not in IBN and (w[1] in _N("هو", "وهو", "يعني", "المعروف", "مولى", "صاحب", "الملقب") ) else None
    a, b = best
    if a == 0 and (b == len(w) or len(w) - b <= 6 and w[b] not in IBN):
        return a, b, "whole"
    if praise >= 2 and b - a >= 3:
        return a, b, "praise"
    if a <= 2 and all(t in PRAISE or t in _N("الشيخ", "السيد", "القاضي", "الحافظ", "الفقيه", "الشريف", "العالم", "الثقة", "الرئيس", "الزاهد", "الأستاذ", "المفيد", "الأديب", "شيخنا", "الأجل") for t in w[:a]):
        return a, b, "titled"
    return None


_OF = [norm(x).split() for x in ("حديث", "وفي حديث", "في حديث", "من حديث", "وحديث", "خبر", "وفي خبر", "في خبر", "طريق", "من طريق", "ومن طريق", "من طرق", "رواية", "في رواية", "وفي رواية", "من رواية", "ذكر", "وذكر", "روى", "وروى", "عنه", "ذلك عنه", "الثقة", "العشرون",
                                 "حديث حسن", "هذا الحديث", "بسند", "بإسناد", "إسناد", "بالإسناد", "أسنده", "أسند", "أخرج", "وأخرج")]
_THEN = _N("في", "وهو", "رمز", "بضم", "بفتح", "بكسر", "بسند", "بإسناد", "بأسانيد", "باسانید", "رفعه", "مرفوعا", "موقوفا", "ثقة", "من", "ثم", "وكان", "وكانت", "وقد", "أخذ", "إملاء", "لفظا", "الصحابي", "أيضا", "صحيح", "نحوه", "مثله", "بنحوه", "بمثله", "بلفظ", "واللفظ", "فذكره", "فذكر", "وفيه", "وسنده", "وإسناده", "وغيره", "وغيرهما", "وغيرهم", "حيث", "لما", "حين")


_OF_FIRST = [norm(x).split() for x in ("ذكر", "وذكر", "أخرج", "وأخرج", "روى", "وروى")]      # (in the middle of an isnad «ذكر أبا حنيفة» is one spoken of)


def trimmed(w: Sequence[str], first: bool = True) -> Optional[Tuple[int, int]]:
    """A name inside a place read with words of the sentence («حديث عمران بن حصين», «زيد بن علي و هو آخذ بشعره», «عمران بن الحصين رمز المصنف لحسنه»): where it stands in the words, or None
    (it is a name as it is, or no name)."""
    if len(w) < 2 or _known(w, True) or _long(w):
        return None
    a = next((len(x) for x in sorted(_OF, key=len, reverse=True) if (first or x not in _OF_FIRST) and len(w) > len(x) and list(w[:len(x)]) == x), 0)
    if a and (_known(w[a:], True) or _long(w[a:])):
        return a, len(w)
    for b in range(a + 2, min(len(w), a + 13)):
        if (w[b] in _THEN and not (w[b] == norm("من") and w[b + 1:b + 2] and w[b + 1] in _N("أهل", "آل", "ولد", "بني")) or w[b] == "و" and w[b + 1:b + 2] and w[b + 1] in _N("هو", "هي", "كان", "كانت", "قد")) and (_known(w[a:b], False) or _long(w[a:b])):
            return a, b
    return None


def two_men(keys: Sequence[str], w: List[str]) -> Optional[Tuple[int, int]]:
    """A name whose words do not stand together, with a word of transmission between them, is two men of two isnads («سفيان وحدثنا أبو بكر بن إسحاق»): the first of them, or the second
    where the first is no name («وأما حديث حبيب بن أبي ثابت فأخبرنا أبو عبد الله الصفار»). As the words' place in the text; None: it is one man."""
    if find(keys, w) is not None:
        return None
    for a in range(len(w) - 1, 0, -1):
        p = find(keys, w[:a])
        while p is not None:
            for g in range(1, 7):
                if list(keys[p + a + g:p + a + g + len(w) - a]) == w[a:]:
                    gap = keys[p + a:p + a + g]
                    if not any(bare(t, TOLD - _N("نا", "أنا")) for t in gap) or not all(bare(t, TOLD) or bare(t, SAID) or t in _HON for t in gap):
                        return None
                    return (p, p + a) if _known(w[:a], True) or _long(w[:a]) else (p + a + g, p + g + len(w))
            p = find(keys, w[:a], p + 1)
    return None


_SONS = _N("ابني", "ابنا", "ابنى", "أبناء", "أخوي")
_LIST_ENDS = _N("قالا", "قالوا", "جميعا", "كلاهما", "كلهم", "معا", "قال", "قالت", "يقولان", "يقولون", "أنهما", "أنهم")
_NO_PIECE = _N("يقال", "هو", "هي", "النبي", "رسول", "الرسول", "جبريل", "جبرئيل", "ميكائيل", "فلان", "أبيه", "جده", "عمه", "أخيه", "أمه", "أبوه", "أخوه", "رجل", "سنة", "لفظه", "حفظه", "سنده", "غير", "اللفظ", "كتابه", "أصله")


_EVERYONE = {akey(norm(y)) for y in ("بن", "أبو", "أم", "عبد", "الله", "محمد", "أحمد", "علي", "الحسن", "الحسين", "عبيد", "جعفر", "موسى", "عيسى", "إبراهيم", "يحيى")}
_OTHERS = _N("غيره", "غيرهم", "غيرهما", "جماعة", "آخرون", "آخرين")


def _built(w: Sequence[str]) -> bool:
    """Built like a name, of words names are made of, though nobody has written it so («غالب بن هذيل», «سلم بن رزين»). Only trusted in a list the isnad itself closes (``listed``)."""
    v = names.vocab()
    return 3 <= len(w) <= 9 and (w[1] in IBN or w[0] in KUNYA and w[2] in IBN) and w[-1] not in NO_END and not any(
        re.search(r"\d", t) or t in CITES or t in _HON or t in SAID or t in TOLD or t in _NO_PIECE or t in _NOT_IN_A_NAME and not _ali(w, q) or t not in IBN | KUNYA and v.get(names.written_key(t), 0) < 10
        for q, t in enumerate(w))


def listed(toks: Sequence[str], a: int, b: int, conj: bool) -> List[Tuple[int, int, str]]:
    """[(from, to, first word)] of the men of a list that fills the words a..b to its end: «[زرارة] و بكير ابني أعين و الفضيل بن يسار و محمد بن مسلم و بريد بن معاوية كلهم عن». Every piece must be a name
    the databases write or built like one; one piece that is not, and the list is nobody's ([]: the words are read one by one, as before). ``conj``: the list goes on after a man of the chain."""
    out, q = [], a
    if conj and not (toks[a] == "و" or toks[a][:1] == "و"):
        return []
    while q < b:
        glued = toks[q] != "و" and toks[q][0] == "و" and len(toks[q]) > 3 and (q > a or conj)
        s = q + 1 if toks[q] == "و" else q
        if s >= b:
            return out if out else []                                      # («… و», and then the chain's next man)
        z = s + 1
        while z < b and not (toks[z] == "و" or toks[z][0] == "و" and len(toks[z]) > 3 and not names.is_usual(names.written_key(toks[z])) and (toks[z][1:] in _OTHERS or _known([toks[z][1:]], True) or _known([toks[z][1:]] + list(toks[z + 1:z + 3]), False) or _built([toks[z][1:]] + list(toks[z + 1:z + 3])))):
            z += 1
        w = [toks[s][1:] if glued else toks[s]] + list(toks[s + 1:z])
        end = next((x for x in range(1, len(w)) if w[x] in _SONS), len(w))
        w = w[:end]
        if w and w[0] in _OTHERS and len(w) == 1:                  # («… و غيرهم عن»)
            q = z
            continue
        if not (_known(w, True) or _long(w) or _built(w)) or w[0] in _NO_PIECE:
            return []
        out.append((s, s + end, w[0]))
        q = z
    return out


def uncovered(toks: Sequence[str], spans: Sequence[Optional[Tuple[int, int]]], held: Sequence[str], follows=lambda x, y: True, stands: Sequence[str] = (), books: Sequence[int] = (), lost=lambda x, y: []) -> List[dict]:
    """[{a, b, name, after, term, how, and}] in the text's order. ``spans``: where the places stand (None: nowhere), ``held``: their written keys; ``follows(x, y)``: may a man be put
    between the places number x and y (not when the source wrote a man of its own there under another name); ``stands``: names of ``held`` that were
    found at other words, so that a man beside another («عن أبي جعفر و أبي عبد الله … عن المفضل عن أبي عبد الله») is not taken for them; ``books``: the places that are the cited book («عقاب الأعمال: ابن المتوكل
    عن محمد العطار»)."""
    # ``lost(x, y)``: [(place, name)] of the men between two places whose names stand nowhere in the text so
    n = len(toks)
    cover = [None] * n
    for x, s in enumerate(spans):
        if s:
            for q in range(s[0], min(s[1], n)):
                cover[q] = x
    to = lambda q: q > 0 and (toks[q] == norm("إلى") and (bare(toks[q - 1], _TO) or q > 1 and bare(toks[q - 2], _TO)) or toks[q] == norm("طريق") and bare(toks[q - 1], _N("من")))      # («بإسناده إلى فلان», «من طريق فلان»)
    link = lambda q: to(q) or bare(toks[q], TOLD) or bare(toks[q], SAID) or sanad_parse.is_transmit(toks[q - 1] if q else None, toks[q])
    out: List[dict] = []
    held, held_anon, stands = set(held), {norm(h) for h in held}, set(stands)
    q = 0
    while q < n:
        if cover[q] is not None or link(q) or toks[q] in _HON:
            q += 1
            continue
        e = q                                                              # a stretch of words nobody covers
        while e < n and cover[e] is None and not (link(e) and not (toks[e] == norm("علي") and toks[e - 1] in IBN)) and not (e > q and honours(toks, e)):
            e += 1
        a, b = q, e
        q = e
        at = cover[a - 1] if a else None                                   # a whole list, closed by the isnad's next word
        told = bool(a) and bare(toks[a - 1], TOLD) and not any(bare(x, _ASK_OF) for x in toks[max(0, a - 8):a - 1])
        if (told or at is not None and at not in books and spans[at][0] and (bare(toks[spans[at][0] - 1], TOLD) or toks[spans[at][0] - 1] == "و" or toks[spans[at][0]][:1] == "و") and not any(bare(x, _ASK_OF) for x in toks[max(0, spans[at][0] - 8):spans[at][0]])) \
                and (b >= n and told or b < n and (bare(toks[b], TOLD) or toks[b] in _LIST_ENDS or cover[b] is not None and toks[b - 1] == "و")):
            men = listed(toks, a, b, not told)
            if men and (not told or len(men) > 1):
                x = max((i for i, sp in enumerate(spans) if sp and sp[1] <= men[0][0]), key=lambda i: spans[i][1], default=None)
                y = min((i for i, sp in enumerate(spans) if sp and sp[0] >= men[-1][1]), key=lambda i: spans[i][0], default=None)
                his = {}                                                   # a man of the source's under another name («زرارة بن أعين» for «زرارة و بكير ابني أعين») is one of the list's
                gone = lost(x, y)
                for m, h in gone:
                    j = next((j for j, (f, t, head) in enumerate(men) if j not in his and {akey(head), *map(akey, toks[f + 1:t])} & set(words(h)) - _EVERYONE), None)
                    if j is not None:
                        his[j] = m
                    elif not (b >= n - 1 and bool(_HON & set(norm(h).split()))):      # (an Imam the text names after the isnad)
                        men = []
                if men and (gone or follows(x, y)):
                    x = his.get(0, x)
                    for j, (f, t, head) in enumerate(men):
                        if j in his:
                            continue
                        name = " ".join([head] + list(toks[f + 1:t])); k = names.written_key(name)
                        if k and not any(k == h or min(len(k), len(h)) > 3 and (f" {k} " in f" {h} " or f" {h} " in f" {k} ") for h in (held if told and not j else held - stands)):
                            held.add(k); held_anon.add(norm(name))
                            out.append(dict(a=f, b=t, name=name, after=x, before=y, term="و" if j or not told else toks[a - 1], kind="name", how="pair list" if j or not told else "list", imam=b < n and toks[b] in sanad_parse.IMAM_HON))
                    continue
        # the men in it, one after the other («و مندل بن علي و جرير بن عبد الحميد»)
        while a < b:
            lead = toks[a - 1] if a else ""
            prev = next((cover[p] for p in range(a - 1, -1, -1) if cover[p] is not None and all(cover[z] is None and (toks[z] in _HON) for z in range(p + 1, a))), None)
            conj = toks[a] == "و" or toks[a][0] == "و" and len(toks[a]) > 3 and not names.is_usual(names.written_key(toks[a])) and not names.is_usual(names.written_key(" ".join(toks[a:a + 3])), more=1)
            s = a
            if conj:
                s = a + 1 if toks[a] == "و" else a
            first = [toks[s][1:] if conj and toks[a] != "و" else toks[s]] if s < b else []
            z = s + 1
            while z < b and not (toks[z] == "و" or toks[z][0] == "و" and len(toks[z]) > 3 and _known([toks[z][1:]] + list(toks[z + 1:z + 3]), False) and not names.is_usual(names.written_key(toks[z]))):
                z += 1
            if bare(lead, TOLD) and len(PRAISE & {bared(x, PRAISE) for x in toks[a:b]}) >= 2:      # («وصي الوصيين و وارث علم النبيين و ابن سيد المرسلين أبو جعفر …»: its «و» join praise, not men)
                s, z, first, conj = a, b, [toks[a]], False
            w = first + list(toks[s + 1:z])
            asked = bare(lead, _N("عن")) and any(bare(x, _ASK_OF) for x in toks[max(0, a - 8):a - 1])      # («سألت عليا عن كثير بن زيد»: he is asked about)
            sons = lead == norm("أبنا") and any(t[0] == "و" for t in toks[max(0, a - 6):a - 1])      # («أحمد و عبد الله ابنا محمد بن عيسى»: the two sons of)
            told = bare(lead, TOLD) and not asked and not sons or a > 0 and to(a - 1) or lead == norm("علي") and a > 1 and toks[a - 2] in _N("قرأت", "قراءة")
            tail = z >= n or link(z) and toks[z] not in _N("أن", "واللفظ") or toks[z] in _HON or toks[z][0] == "و" and z < b or cover[z] is not None and spans[cover[z]][0] == z and False
            pair = conj and (prev is not None or out and out[-1]["b"] == a)
            anon = next((g for g in _ANON if " ".join(w) == g or " ".join(w).startswith(g + " ")), None) if w and (told or pair) else None
            if w and tail and (told or pair) and w[0] not in _N("غيره", "غيرهم", "غيرهما", "غير", "بعض") or anon:
                r = (0, len(anon.split()), "anon") if anon else read(w, told and (z >= n or bare(toks[z], TOLD) or bare(toks[z], SAID)) or pair and (z < n and bare(toks[z], TOLD | _N("قالا", "قالوا", "جميعا", "كلاهما", "كلهم"))))
                x = max((i for i, sp in enumerate(spans) if sp and sp[1] <= s), key=lambda i: spans[i][1], default=None)
                y = min((i for i, sp in enumerate(spans) if sp and sp[0] >= z), key=lambda i: spans[i][0], default=None)
                if r and follows(x, y):
                    name = " ".join(w[r[0]:r[1]])
                    k = names.written_key(name)
                    if k and (anon and norm(name) not in held_anon or not anon) and not any(not anon and k == h or not anon and min(len(k), len(h)) > 3 and (f" {k} " in f" {h} " or f" {h} " in f" {k} ") for h in (held - stands if pair and not told else held)):
                        held.add(k); held_anon.add(norm(name))
                        out.append(dict(a=s + r[0], b=s + r[1], name=name, after=x, before=y, term="و" if pair and not told else lead, kind="anon" if anon else "name", how=("pair " if pair and not told else "") + r[2],
                                        imam=z < n and toks[z] in sanad_parse.IMAM_HON))
            elif w and not told and not pair and z < n and z == b and (a == 0 or cover[a - 1] is None or cover[a - 1] in books) and (bare(toks[z], TOLD) or toks[z] in SAID and z + 1 < n and bare(toks[z + 1], TOLD)):
                # the first man of an isnad has no word before him: «الحديث الحادي و العشرون عوانة عن سماك», «النعماني في غيبته أحمد بن هوذة الباهلي قال حدثنا»
                m = next((m for m in range(max(s, z - 9), z) if (_known(toks[m:z], True) or _long(list(toks[m:z]))) and toks[m] not in PRAISE), None)
                ahead = [t for t in toks[max(0, a - 1 if m == s else a):m] if m is not None and not re.search(r"\d", t)] if m is not None else []
                x = max((i for i, sp in enumerate(spans) if sp and sp[1] <= s), key=lambda i: spans[i][1], default=None)
                y = min((i for i, sp in enumerate(spans) if sp and sp[0] >= z), key=lambda i: spans[i][0], default=None)
                if m is not None and toks[m][0] == "و" and len(toks[m]) > 3 and _known([toks[m][1:]] + list(toks[m + 1:z]), True):
                    toks = list(toks); toks[m] = toks[m][1:]                # («والخطيب وابن عساكر عن أسماء»)
                if m is not None and (z - m == 1 and (toks[m] in _NO_HEAD or ahead and not bare(ahead[-1], _BEFORE_HEAD | SAID)) or m and toks[m - 1] in _N("بني", "بنو", "آل")):
                    m = None
                if m is not None and y is not None and spans[y][0] - z <= 3 and (m > s or not ahead or bare(ahead[-1], _BEFORE_HEAD)) and not (m > s and toks[m - 1] in IBN | KUNYA | _N("مولى", "عبد", "هو", "وهو", "يعني")) and follows(x, y) and (x is None or m - spans[x][1] >= 1):
                    name = " ".join(toks[m:z]); k = names.written_key(name)
                    if k and not any(alike(k, h) for h in held):
                        held.add(k)
                        out.append(dict(a=m, b=z, name=name, after=x, before=y, term=None, kind="name", how="head", imam=False))
            a = z if z > a else a + 1
    return out


# ---------------------------------------------------------------------------
# isnads in the text itself
# ---------------------------------------------------------------------------
_LEADS = _N("قال", "قالت", "قالا", "قالوا", "أنه", "أنها", "ثم", "و", "ح", "أيضا", "وقال", "قد", "فقال", "أنهما")
_HEARD = TOLD | _N("سمع", "سمعت", "سمعنا", "حدث", "أخبر", "حدثت", "أخبرته", "سألت", "سألنا") - _N("نا", "أنا")
_START = (TOLD | _N("سمع", "روى", "روي", "رواه")) - _N("نا", "أنا")
_STOP = _N("كان", "كانت", "كنت", "كنا", "في", "من", "ما", "ان", "إن", "لما", "إذا", "هل", "يا", "إلى", "على", "صاحب", "زوج", "وكان", "وكانت", "وهو", "هو", "يعني", "مثله", "نحوه", "بمثله", "بنحوه", "فقال", "فقالت", "وقال", "لا", "أو", "الذي", "التي",
          "وقد", "قد", "لم", "حتى", "عند", "فسألته", "فسألت", "فأخبرني", "فذكر", "فذكرت", "وذكر", "ذكر", "مولى", "حين", "قوله", "بهذا", "بذلك", "غير", "يسأل", "سئل", "حديث", "الحديث", "ذلك", "تعالى", "نهى", "رأى", "مر", "صلى", "قرأ", "قضى")
_ASKED = _N("سألته", "سألت", "سأله", "سئل", "يسأل", "سألني", "نهى", "ينهى", "سألوه", "سؤال", "أخبرني", "حدثني", "عدل", "رضي", "كشف", "وسألته", "فسألته", "سألناه", "سألهم", "غنى", "فضلا", "عبارة")
_ENDS_WELL = TOLD | SAID | _HON | _N("يقول", "فقال", "وقال", "فقالت", "كان", "يقرأ", "مثله", "نحوه", "بمثله", "بنحوه", "كانا", "صاحب", "أن", "إن", "في", "عن")


_OF_GOD = _N("عبد", "عبيد", "هبة", "فضل", "سعد", "نصر", "حمد", "ولي", "أمة", "أسد", "عطاء", "ضياء", "فتح", "رزق", "خلف")


def honours(t: Sequence[str], z: int) -> bool:
    """An honorific at word ``z``; «الله» after «عبد / هبة …» is the name's, «سلام» after «بن» too, and «السلام» after «عبد»."""
    return t[z] in _HON and not (t[z] == norm("السلام") and z and t[z - 1] == norm("عبد")) and not (t[z] == norm("الله") and z and t[z - 1] in _OF_GOD) and not (t[z] == "سلام" and (z and t[z - 1] in IBN or z + 1 >= len(t) or t[z + 1] not in _HON))


_MY_FATHER = _N("حدثني", "أخبرني", "حدثنا")                                  # («حدثني أبي عن ابن أبي عمير» may begin an isnad)
_ALONE = _N("رجل", "رجلا", "امرأة")                                           # («عن رجل قال لامرأته»: may be the case asked about)


def _step(t: Sequence[str], p: int, first: bool, loose: bool, asked: bool = False) -> Optional[Tuple[List[dict], int]]:
    """One step of an isnad at word ``p``: a word of transmission and the man (or men) behind it -> ([{name, kind, term, a, b, imam}], where it ends)."""
    j = p
    while j < len(t) and j - p < 3 and (t[j] in _LEADS or not first and t[j] in _N("يقول", "تقول", "يحدث")) and not (first and j > p + 1):
        j += 1
    if j + 1 >= len(t):
        return None
    v = t[j][1:] if t[j][0] in _GLUE and t[j][1:] in _START | _HEARD else t[j]
    if v not in (_HEARD if loose or not first else _START):
        return None
    if t[j + 1] in _N("عن", "من", "إلى") and v in _N("روى", "روي", "سمع", "سمعت"):
        j += 1
    men, a = [], j + 1
    while a < len(t) and len(men) < 5:
        z = a
        while z < len(t) and z - a < 14 and not (z > a and (bare(t[z], TOLD | _HEARD | SAID) or honours(t, z) or t[z] in _STOP and not _ali(t, z) or t[z] == "و")) and not (z > a and t[z][0] == "و" and len(t[z]) > 3 and (_known([t[z][1:]] + list(t[z + 1:z + 3]), False) or _known([t[z][1:]], True)) and not names.is_usual(names.written_key(t[z]))):
            z += 1
        w = list(t[a:z])
        if men and w and w[0][0] == "و" and w[0] != "و" and len(w[0]) > 3:
            w[0] = w[0][1:]
        s = " ".join(w)
        if not w or sanad_parse._starts_with(w, sanad_parse.PROPHET) or z < len(t) and t[z] in sanad_parse.PROPHET_HON:
            break
        ends = z >= len(t) or bare(t[z], _ENDS_WELL) or t[z] == "و" or t[z][0] == "و"
        imam = z < len(t) and t[z] in sanad_parse.IMAM_HON
        if s in sanad_parse.RELATIVES:
            if first and not men and not (s == norm("أبي") and v in _MY_FATHER and z < len(t) and bare(t[z], _N("عن"))):
                break
            men.append(dict(name=s, kind="relative", a=a, b=z, imam=imam))
        elif sanad_parse.is_anon(s):                                       # (one who is asked about is no narrator: «سألته عن رجل طاف …»; the isnad must go on after him)
            if asked or not (z < len(t) and (bare(t[z], TOLD) or t[z] in _N("قال", "أنه", "قالت") and s not in _ALONE)) or len(w) > 4:
                break
            men.append(dict(name=s, kind="anon", a=a, b=z, imam=False))
        else:
            r = read(w, ends)
            if not r or r[0] > 2 or not (ends or r[1] >= 3 or t[z] in _N("كان", "صاحب", "في", "أن", "إن")) or w[r[0]] in _STOP and not _ali(w, r[0]):
                break
            men.append(dict(name=" ".join(w[r[0]:r[1]]), kind="name", a=a + r[0], b=a + r[1], imam=imam))
        while z < len(t) and t[z] in _HON:
            z += 1
        if z < len(t) and (t[z] == "و" or t[z][0] == "و" and not bare(t[z], TOLD | SAID | _HEARD | _STOP) and len(t[z]) > 3 and _known([t[z][1:]] + list(t[z + 1:z + 2]), True)):
            a = z + 1 if t[z] == "و" else z
            continue
        a = z
        break
    if not men:
        return None
    for q, m in enumerate(men):
        m["term"] = "و" if q else v
    return men, max(a, men[-1]["b"])


def run_at(t: Sequence[str], p: int, loose: bool = False, asked: bool = False) -> List[dict]:
    """The men of an isnad that begins at word ``p``, each step a list position; ``seq`` numbers the steps (two men of «A و B» share one)."""
    out: List[dict] = []
    n = 0
    while n < 14:
        got = _step(t, p, not out, loose, asked)
        if not got:
            break
        asked |= any(bare(x, _ASK_OF) for x in t[p:got[0][0]["a"]])
        out += [dict(m, step=n) for m in got[0]]
        p, n = got[1], n + 1
        if got[0][-1]["imam"] and not (p < len(t) and bare(t[p], TOLD)):
            break
    return out


def goes_on(t: Sequence[str], asked: bool = False) -> List[dict]:
    """The isnad that goes on in the text's first words («عن الشفاء بنت عبد الله قالت», «أنه سمع سهل بن الحنظلية», «قال: دخلت على عائشة فقالت»)."""
    got = run_at(t, 0, loose=True, asked=asked)
    if got:
        return got if got[0]["a"] <= 5 else []
    j = 0
    while j < min(3, len(t)) and t[j] in _LEADS:
        j += 1
    if t[j:j + 2] and (t[j], (t[j + 1:j + 2] or [""])[0]) in ((norm("دخلت"), norm("على")), (norm("دخلنا"), norm("على")), (norm("أتيت"), norm("إلى")), (norm("كنا"), norm("عند")), (norm("كنت"), norm("عند"))):
        for e in range(min(j + 9, len(t) - 1), j + 2, -1):                 # the one visited then speaks
            if _known(t[j + 2:e], True):
                h = e
                while h < len(t) and t[h] in _HON:
                    h += 1
                if h < len(t) and t[h] in _N("فقال", "فقالت", "قال", "قالت", "فسألته", "فسألتها", "فقلت", "فأخرجت", "فأخرج", "فسمعته", "فسمعتها", "فحدثنا", "فحدثتنا", "فأخبرني", "فأخبرتني", "فسألناه", "فسألناها"):
                    return [dict(name=" ".join(t[j + 2:e]), kind="name", a=j + 2, b=e, imam=t[e] in sanad_parse.IMAM_HON, term=f"{t[j]} {t[j + 1]}", step=0)]
                return []
    if j < len(t) and t[j] in _N("سئل", "سأل"):                            # («قال: سئل ابن عباس عن …»)
        for e in range(min(j + 8, len(t) - 1), j + 1, -1):
            if t[j] == norm("سئل") and _known(t[j + 1:e], True) and (t[e] == norm("عن") or t[e] in _HON):
                return [dict(name=" ".join(t[j + 1:e]), kind="name", a=j + 1, b=e, imam=t[e] in sanad_parse.IMAM_HON, term=t[j], step=0)]
    return []


def further(t: Sequence[str], start: int = 0) -> List[List[dict]]:
    """Isnads that begin later in the text («… حدثنا أبو بكر قال حدثنا عباد عن حجاج عن الحكم عن علي مثله»): runs of two steps and more; the man right before the first word of
    transmission heads it («الحديث محمد بن يحيى عن أحمد بن محمد عن …»)."""
    out, p = [], start
    while p < len(t):
        v = t[p][1:] if t[p][0] in _GLUE and t[p][1:] in _START else t[p]
        if v not in _START or p and (t[p - 1] in _ASKED or p > 1 and v == norm("عن") and t[p - 2] in _ASKED):
            p += 1
            continue
        got = run_at(t, p)
        head = None
        if got:
            q = p - 1 if p and t[p - 1] in SAID else p
            for n in range(min(8, q - start), 0, -1):
                w = list(t[q - n:q])
                if n == 1 and not (q - 2 >= start and t[q - 2] in _N("قال", "وقال", "روى", "وروى")):
                    break
                x = _known(w, True) and w or (w[0][0] == "و" and len(w[0]) > 3 and _known([w[0][1:]] + w[1:], True) and [w[0][1:]] + w[1:])
                if x and (x[0] not in _STOP | SAID | TOLD | _HON or _ali(x, 0) and len(x) > 1):
                    head = dict(name=" ".join(x), kind="name", a=q - n, b=q, imam=False, term=None, step=-1)
                    break
        run = ([head] if head else []) + got
        told_of = p and (t[p] in _N("روي", "وروي") or t[p - 1] in _N("المروي", "روي", "وروي", "مروي"))
        if told_of and got and got[-1]["imam"] and all(m["kind"] == "name" for m in got) and not head:
            for m in got:
                m["imam"] = True
            out.append(got); p = got[-1]["b"]
        elif len({m["step"] for m in run if m["kind"] != "anon"}) >= 2 and sum(m["kind"] == "name" for m in run) >= (1 if run[0]["kind"] == "relative" else 2):
            out.append(run)
            p = run[-1]["b"]
        else:
            p = max(p + 1, got[0]["a"] if got else 0)
    return out
