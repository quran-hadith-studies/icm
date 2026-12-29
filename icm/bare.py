"""The narrator a record without an isnad names in its own words, where ``sanad_parse.head_source`` / ``led_names`` do not look (identify 62): at the very end in the books that sign
their hadiths so («إنه عمك فليلج عليك عائشة»), behind a title («قال الإمام الرضا عليه السلام»), as the one who is quoted («أن ابن مسعود رضي الله عنه قال»), as the teller inside the
text («صحبنا عقبة بن عامر في سفر … قال: إني سمعت رسول الله»). Always a suggestion; who he is stays with ``identity``."""
from __future__ import annotations

import re
from typing import Callable, List, Optional

from . import sanad_parse
from .text import norm

_N = lambda s: {norm(x) for x in s.split("|")}
# books that write the narrator's name behind the text, instead of an isnad: the index editions of Ibn Majah and Abu Dawud, Rumuz al-kunuz (the authority of the reading)
SIGNED = {"rezwan14870", "rezwan15030", "rezwan33440"}
INDEXED = {"rezwan42020"}                                        # (the hadith index of al-Ghadir: «الإمام الباقر عليه السلام يا فاسق لئن ظفرت بك», the name before or behind the words)
_SINGLE = _N("عائشة|أنس|جابر|حذيفة|عمر|عثمان|مجاهد|قتادة|السدي|عكرمة|الضحاك|الحسن|مقاتل|الكلبي|عطاء|الزهري|الشعبي|معاوية|معاذ|ميمونة|حفصة|سلمان|بريدة|سمرة|طاوس|مسروق|الأوزاعي|الزجاج|الفراء|البراء|علي|أسماء|زينب|الربيع|النخعي")
_NOT_BEFORE = _N("و|يا|بن|ابن|بنت|من|في|إلى|الى|على|فوق|عن|هذا|وهذا|هو|هي|مثل|مع|بين|عند|غير|آل|بني|إلا|أو|أم|ولا|لا|رواه|أنت|أنا|كان|ابو|ابي|صاحب|بيت|قبر|حديث|قال|وقال|فقال|قالت|فقالت|له|لها|عبد|أن|ان|يعني|سورة|رأى|رأيت|أمر|أهل|خلف|وفوق|عليه|عليها|به|سيدنا")
_TITLES = _N("الإمام|امام|مولانا|سيدنا|سيدي|مولاي|سيدتنا|السيدة|الإمامين|أمير")
_LEADS = _N("روي|وروي|يروى|ويروى|روينا|وروينا|أن|وأن|قال|وقال|قالت|وقالت|حديث|وحديث|نبئت|بلغني|بلغنا|أنه|وبلغنا|وعن|عن|و|وفي|في|الخبر|الحديث|رواية|قول|وقول|كلام|ومن|من|كان|وكان|فيه|وفيه|أيضا|مثله|ثم|جاء|وجاء|ورد|وورد|لفظ|مسند|أثر|يرفعه")
_SAYS = _N("قال|قالت|يقول|تقول|سئل|سئلت|مرفوعا|موقوفا|أنه|أنها|قرأ|قرأت|يقرأ|يقرآن|حدث|حدثهم|حدثه|روى|يروي|حدثنا|أخبر|أخبرهم|يحدث|كتب")
_FULL = {norm("معاوية"): norm("معاوية بن أبي سفيان")}              # alone in the text, reporting the Prophet or quoted
_READING = {norm(a): norm(b) for a, b in (("الحسن", "الحسن البصري"), ("الضحاك", "الضحاك بن مزاحم"), ("الربيع", "الربيع بن أنس"), ("عطاء", "عطاء بن أبي رباح"))}     # the exegetes of Rumuz al-kunuz
_USED = _N("كان|كانت")                                           # («أن عائشة كانت تصوم الدهر»: what is told of her by nobody named: only with a word of saying behind)
_QUOTED = _N("حديث|وحديث|عن|وعن|قول|وقول|مسند|أثر|رواية")
_PROPHETS = sanad_parse._HEAD_PROPHETS | _N("إبراهيم|موسى|عيسى|سليمان|داود|يوسف|يعقوب|آدم|نوح|لقمان|الخضر|يونس|أيوب|زكريا|يحيى|إدريس|إسماعيل|إسحاق|هارون|يوشع|جبريل|جبرئيل|الله|إبليس|فرعون|عيسى بن مريم|عيسى ابن مريم|يحيى بن زكريا|سليمان بن داود|محمد|ذو القرنين|الشيخ|القائم|المهدي|رجل|بعض")
_HON = sanad_parse.HONORIFIC
_HON_END = _N("السلام|الله|عنه|عنها|عنهما|عنهم|وجهه|وسلم|وآله|واله|و|سره|سلامه|رضوانه|الصلاة|والسلام|أجمعين|تعالى|أيضا")     # what follows the first word of an honorific


def _past(t: List[str], z: int) -> int:
    """The first word behind the honorific that begins at ``z``."""
    e = z
    while e < len(t) and (t[e] in _HON or e > z and t[e] in _HON_END and not (t[e] == norm("و") and not (e + 1 < len(t) and (t[e + 1] in _HON or t[e + 1] in _HON_END)))):
        e += 1
    return e


def _without_honour(t: List[str]) -> List[str]:
    """The words without the honorific they end in («الإمام علي عليه السلام»)."""
    for k in range(max(1, len(t) - 7), len(t)):
        if t[k] in _HON and _past(t, k) == len(t):
            return t[:k]
    return t


_WITNESS = re.compile(r"(?:^| )(?:ف?قال(?:ت)?|ثم قال)(?: \w+){0,4}? (?:سمعت|رایت|شهدت|سالت|سمعنا|راینا|حدثنی|اخبرنی|قال|ان|رایتنا مع|کنا مع|کنا عند|کنت مع|کنت عند) (?:من )?(?:رسول الله|النبی|نبی الله)(?= |$)")
_ASKED = _N("قيل|وقيل|سئل|وسئل|قلت|وقلت|سألت|وسألت|سئلت|قالوا|كتبت|وكتبت")          # («قيل لأبي عبد الله عليه السلام: … قال»: he answers)
_ANSWERS = _N("قال|فقال|قالت|فقالت|فأجاب|أجاب|فكتب|كتب")


WASAIL = "angel01405"                                             # begins with the author it quotes, who is place 0 already («محمد بن محمد المفيد في المقنعة قال»)
_NO_NAME = _N("من|أصحاب|بعض|أهل|آل|غير|أئمة|جماعة|قوم|الناس")
_SADUQ = norm("محمد بن علي بن الحسين")                             # («محمد بن علي بن الحسين قال: قال رسول الله» in al-Wasa'il: the book's author, place 0 already)


def _toks(text: str) -> List[str]:
    return [x for x in re.sub(r"[^\w\s]", " ", norm(sanad_parse.plain_ala(sanad_parse._OPEN_TAGS.sub(" ", text or "")))).split() if not re.search(r"\d", x)]


def _longest(t: List[str], j: int, known: Callable[[str], bool], n: int = 8) -> int:
    """Where the longest known name that begins at word ``j`` ends, or 0."""
    if t[j][:1] in "لب" and known(t[j][1:]) or t[j] == "بن":       # («قال لعمر بن الخطاب»: who is spoken to)
        return 0
    for e in range(min(len(t), j + n), j, -1):
        if not any(x in _HON or x in _SAYS for x in t[j:e]) and t[e - 1] not in ("بن", "ابن", "ابی", "ابو", "عبد") and known(" ".join(t[j:e])):
            return e
    return 0


def named(sanad: str, matn: str, book: Optional[str], known: Callable[[str], bool]) -> Optional[dict]:
    """{name, imam, how} or None. ``known``: is this the usual writing of somebody's name."""
    s, m = _toks(sanad), _toks((matn or "")[:900])
    def mk(n, imam, how):
        return None if sanad_parse.is_anon(n) or len(n) < 3 or n.split()[0] in _NO_NAME or book == WASAIL and " ".join(s).startswith(n + " ") else dict(name=(_READING if book == "rezwan33440" else {}).get(n) or _FULL.get(n, n), imam=imam, how=how)
    if book in SIGNED or book in INDEXED:
        end = _without_honour(_toks((matn or "")[-160:]))
        if book in INDEXED:                                      # «… الإمام علي عليه السلام» behind the words or before them, nothing else
            for w in (end[-6:], m[:7]):
                z = next((k for k, x in enumerate(w) if x == norm("الإمام")), None)
                e = z is not None and next((k for k in range(z + 1, len(w)) if w[k] in _HON), len(w)) or 0
                if z is not None and (w is not end and z == 0 and e < len(w) or w[-1:] == end[-1:] and e == len(w)) and 0 < e - z - 1 < 5 and (known(" ".join(w[z + 1:e])) or w[z + 1] in _SINGLE | _N("الباقر|الصادق|الكاظم|الرضا|الجواد|الهادي|العسكري|الحسين|السجاد") and e - z == 2):
                    return mk(" ".join(w[z + 1:e]), True, "signed")
            return None
        for k in range(min(7, len(end) - 1), 0, -1):
            n = " ".join(end[-k:])
            if end[-k] in ("بن", "ابن") and end[-k - 1] not in _NOT_BEFORE and end[-k] == "بن" or any(x in _HON for x in end[-k:]):
                continue
            if (known(n) and (k > 1 or n in _SINGLE)) and end[-k - 1] not in _NOT_BEFORE and n not in _PROPHETS and not (k > 1 and end[-k] in _TITLES):
                return mk(n, False, "signed")
        return None
    t = s + m
    j = 0
    while j < min(len(t), 7) and (t[j] in _LEADS or t[j] in _TITLES or t[j] in _HON):
        j += 1
    titled = bool(j) and t[j - 1] in _TITLES
    e = _longest(t, j, known) if j < len(t) else 0
    if e:
        n = " ".join(t[j:e])
        z = _past(t, e)
        imam = z > e and t[e:e + 2] in ([norm("عليه"), norm("السلام")], [norm("عليها"), norm("السلام")], [norm("صلوات"), norm("الله")])
        lead = next((x for x in reversed(t[:j]) if x not in _TITLES), "")
        nxt = t[z:z + 4]
        says = bool(nxt) and (nxt[0] in _SAYS or nxt[0] in _USED and len(nxt) > 1 and nxt[1] in _SAYS) or lead in _QUOTED and (j < 2 or z == len(s)) or lead in (norm("قال"), norm("وقال"), norm("قالت")) and (z > e or titled)
        to = next((x for x in nxt[1:3] if x[:1] == "ل" and len(x) > 2 and (known(x[1:]) or x in _N("لي|له|لها|لأبي|لعبد|لابن|لأهل|لأصحابه|للنبي|لرسول|لرجل|لابنه|لامرأته"))), None) if nxt and nxt[0] in _SAYS | _USED else None
        if says and not to and n != _SADUQ and n not in _PROPHETS and (e - j > 1 or z > e or titled or n in _SINGLE) and not (n in _N("من|غيره|بعض|أصحاب رسول الله|أهل البيت") or t[j] in _N("من|بعض")):
            return mk(n, imam, "head")
    if len(s) > 1:                                               # («و في الأمالي عن أمير المؤمنين عليه السلام في حديث»: the last word of the isnad column)
        end = list(_without_honour(s))
        while end and (end[-1] in _HON and end[-2:-1] != ["ابن"] or end[-1] in _SAYS or end[-1] in _N("في|حديث|طويل|خطبة|له|أن|انه|كلام|جملة|ذكر|وقد|مرسلا|رفعه")):
            end.pop()
        for k in range(min(8, len(end) - 1), 0, -1):
            n = " ".join(end[-k:])
            if end[-k - 1] in _N("عن|وعن|روايات|مواعظ") and known(n) and n not in _PROPHETS and n not in _N("أهل البيت|غيره|بعض|ابن|أهل بيته|أئمة الهدى|الأئمة|آبائه|أبيه|جده") and end[-k] != norm("بعض") and not any(x in _HON for x in end[-k:]) and (k > 1 or n in _SINGLE or s[len(end):len(end) + 1] and s[len(end)] in _HON):
                return mk(n, s[len(end):len(end) + 1] == [norm("عليه")], "column")
    for j in range(min(len(t) - 2, 5)):
        if t[j] in _ASKED and all(x in _LEADS or x in _ASKED for x in t[:j]):
            q = list(t)
            if q[j + 1][:1] == "ل" and len(q[j + 1]) > 2:
                q[j + 1] = q[j + 1][1:]
            elif t[j] in _N("قيل|وقيل|قلت|وقلت|قالوا"):
                break
            elif q[j + 1] == norm("إلى"):
                j += 1
            elif t[j] in _N("كتبت|وكتبت"):
                break
            e = _longest(q, j + 1, known)
            n = " ".join(q[j + 1:e])
            hon = bool(e) and q[e:e + 1] != [] and q[e] in _HON
            if e and n not in _PROPHETS and q[j + 1] not in _N("رجل|بعض|أبي|أبيه") and (e - j > 2 or n in _SINGLE or hon) and any(x in _ANSWERS for x in q[e:e + 40]) and not any(x in _N("رسول|النبي") for x in q[e:e + 40]):
                return mk(n, q[e:e + 2] == [norm("عليه"), norm("السلام")], "asked")
            break
    text = " ".join(t[:90])
    w = _WITNESS.search(text)
    if w:                                                         # the only man before he says «سمعت رسول الله»
        p = re.split(r" (?:سمعت|رایت|شهدت|سالت|سمعنا|راینا|حدثنی|اخبرنی|رایتنا|کنا|کنت|قال|ان) (?:مع |عند |من )*(?:رسول الله|النبی|نبی الله)", text[:w.end()] + " ")[0].split(); men, j = [], 0
        while j < len(p):
            e = _longest(p, j, known)
            if e and (e - j > 1 or p[j] in _SINGLE or p[e:e + 1] and p[e] in _HON):
                men.append((j, e)); j = e
            else:
                j += 1
        men = [(a, b) for a, b in men if " ".join(p[a:b]) not in _PROPHETS]
        men = [m for x, m in enumerate(men) if " ".join(p[m[0]:m[1]]) not in {" ".join(p[a:b]) for a, b in men[:x]} and not (m[0] and p[m[0] - 1] == norm("يا"))]
        spoken = [x for x in p if x[:1] in "لب" and len(x) > 3 and (known(x[1:]) or x[1:] in _SINGLE or x[1:] in ("ابن", "ابی")) or x[-1:] == "ا" and x[:-1] in _SINGLE]   # («مر عمر بن الخطاب بطلحة … فقال»: another man is there)
        n = " ".join(p[men[0][0]:men[0][1]]) if men else ""
        if len(men) == 1 and not spoken and n not in (_SADUQ, norm("علي"), norm("غير واحد")) and p[men[0][0]] != norm("بعض") and (not men[0][0] or p[men[0][0] - 1] not in _N("خالتي|عمتي|إليه|قراءة|اقراءة|أقراءة|إن|ابن|آل|بيت|أهل|مولى|مولاة")) and not any(x in _N("النبي|رسول") for x in p[:men[0][0]]) and not any(x in _N("ابنه|ابنته|رجل|رجلا|أبي|أبوه|غلام|جابر بن|امرأة|بعضهم") for x in p) and p[men[0][0]][:1] != "ل":
            return mk(n, False, "witness")
    return None


def lead(word: str) -> bool:
    """A word that stands before a quoted name, never part of one («وقال علي»)."""
    return word in _LEADS or word in _SAYS or word in _TITLES or word in _ASKED
