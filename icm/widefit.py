"""A full written name against everything both databases hold of a person.

The candidates of a place (``identity.match``) are the persons of the chain's own tradition whose name shares the written words, and
``identity._clear_lead`` takes the one whose name the written words fit with nothing else in the way. A long name of a late chain fits
nobody that way although its person is in a database: it opens with a title and a kunya («الشيخ الثقة أبو ياسر عبد الوهاب بن هبة
الله …»), closes with a nisba or a craft the KG keeps in other fields («محمد بن سفيان الصفار» is the KG's «محمد بن سفيان بن موسى»,
nisba «المصيصي», craft «الصفار»), skips a forefather, or names a man only the other database holds (a Sunni narrator in a Shia
compilation). Here every person of both databases is read with all his fields, and a written name is his when he is the only one it
fits.

Measured on the written names the databases themselves tie to a person (``names.sqlite`` «form», where ``_clear_lead`` says nothing):
see ``STRONG_PREC`` / ``WEAK_PREC``. On v02's table (identify 40) it reads about 12,000 of the open places and 7,000 more as suggestions.

``like`` (identify 42) is the second reading, for a name nobody fits word for word: the one person it is *like* (his name, his father
and one more thing of his, nothing against), with epithets set aside, the KG's towns as nisbas and the neighbours' layers.
"""
import itertools
import re
import threading
from collections import defaultdict
from functools import lru_cache
from typing import List, Optional, Tuple

from . import corpus, names, sanad_parse

# measured on the written names the databases tie to a person themselves, where the word-for-word rule says nothing: kg 157 of 171
# (91.8%; the word-for-word rule itself is 91.1% right against the same tags, which are noisy), noor 42 of 42
STRONG_PREC = 0.95
WEAK_PREC = 0.9         # his name, his father and one nisba / craft: kg 50 of 55, noor 55 of 55; three words, so a suggestion

SKIP = {"بن", "ابن", "بنت", "و"}
_wk = names.written_key
TITLES = {_wk(x) for x in ("الشيخ السيد الامام الحافظ القاضي الحاكم الفقيه الاستاذ الشريف الاجل الزاهد العالم الرئيس رئيس شيخنا الثقة الجليل "
                           "العلامة الخطيب الوزير الامير المحدث الاديب الصدوق الاوحد العدل الاستاد المقرئ المفسر الواعظ الصالح الامين النقيب الزكي").split()}
# where the name ends and the isnad's own words go on («… الخلال إجازة», «كريب فدخلت على عائشة», «… المعروف بابن زينب»)
GLUE = {_wk(x) for x in ("اجازة بقراءتي سماعا معنعنا باسناده قراءة لفظا املاء مناولة كتابة مكاتبة مشافهة واه رفعه يرفعه مرفوعا مرسلا حدث يحدث "
                         "فيما المعروف يعني هو وهو فانه بسنده من في الي ان لا ما هذا هذه قال قلت فقال ثم او كان كانت انه انها له لها به بها هي ذلك "
                         "الذي التي حتي اذا لم لن قد كل مع").split()}          # (not «على»: written as the name «علي»)

_lock = threading.Lock()
_index: Optional[tuple] = None
_index_dots: Optional[tuple] = None
# letters that differ only by their dots: a copyist's or a scanner's slip turns «ظريف» into «طريف», «خبيب» into «حبيب», «بخيت» into «نجيب»
_RASM = {ch: g[0] for g in ("بتثني", "جحخ", "دذ", "رز", "سش", "صض", "طظ", "عغ", "فق") for ch in g}
DOTS_PREC = 0.9         # not measured apart: a strong fit once the dots are set aside; a suggestion


def rasm(t: str) -> str:
    """A word without its dots (the letter skeleton)."""
    return "".join(_RASM.get(ch, ch) for ch in t)


def _bare(t: str) -> str:
    return t[2:] if t.startswith("ال") and len(t) > 4 else t


def _nisba(t: str) -> bool:
    return t.startswith("ال") and t.endswith(("ي", "ى")) and len(t) > 4


def words(s: str) -> List[str]:
    """The words of a name as written; «عبد الله», «أبو بكر», «أبو عبد الله», «هبة الله» are one word each: one name, one piece of evidence."""
    w, out, i = _wk(s or "").split(), [], 0
    while i < len(w):
        if w[i] in ("ابو", "ام") and i + 2 < len(w) and w[i + 1] == "عبد" and w[i + 2] not in SKIP:
            out.append(f"{w[i]}_عبد_{_bare(w[i + 2])}")
            i += 3
        elif w[i] in ("عبد", "ابو", "ام") and i + 1 < len(w) and w[i + 1] not in SKIP:
            out.append(f"{w[i]}_{_bare(w[i + 1])}")
            i += 2
        elif i + 1 < len(w) and w[i + 1] == "الله" and w[i] not in SKIP:
            out.append(f"{w[i]}_الله")
            i += 2
        else:
            out.append(w[i])
            i += 1
    return out


def kg_person(rid, name: str, nickname: str = "", nasab: str = "", profession: str = "", iqama: str = "", tabaka: int = 0) -> Optional[dict]:
    """A KG person's fields: ``L`` his name with his fathers', ``F`` the name he is known by, ``A`` his nisbas and crafts (the KG keeps
    them apart), ``KU`` the kunya his known-by name opens with; ``T`` the towns he lived in and ``tab`` his layer (for ``like``)."""
    l0, k0 = words(name), words(nickname)
    a = {_bare(t) for t in words(re.sub("[،,:؛]", " ", f"{nasab or ''} {profession or ''}")) if t not in SKIP}
    a |= {_bare(t) for t in k0 + l0 if _nisba(t)}
    lab = [_bare(t) for t in l0 if t not in SKIP]
    if not lab:
        return None
    ku = {k0[0]} if k0 and k0[0].startswith("ابو_") and not lab[0].startswith("ابو_") else set()
    return dict(id=f"kg:{rid}", db="kg", label=name, known=nickname or None, L=lab, A=a, KU=ku, tab=tabaka or 0,
                T={_bare(t) for t in words(re.sub("[،,:؛]", " ", iqama or "")) if t not in SKIP},
                F=[[_bare(t) for t in k0 if t not in SKIP]] if k0 and k0 != l0 else [])


def noor_person(rid, name: str, alts=()) -> Optional[dict]:
    """A Noor person's fields. Noor writes one line («عبد الله بن سليمان بن الأشعث أبو بكر السجستاني»): his fathers (``L``) up to the
    first nisba or kunya, then what he is called (``A``, ``KU``); ``alts`` are the titles his places are written under (``F``)."""
    l0 = words(name)
    cut = next((i for i, t in enumerate(l0) if i >= 2 and (_nisba(t) or t.startswith("ابو_") and l0[i - 1] not in SKIP)), len(l0))
    lab = [_bare(t) for t in l0[:cut] if t not in SKIP]
    if not lab:
        return None
    forms = [f for f in ([_bare(t) for t in words(" ".join(x))] for x in alts) if len(f) >= 2]
    a = {_bare(t) for t in l0[cut:] if t not in SKIP and not t.startswith("ابو_")}
    a |= {t for f in forms for t in f if t.endswith("ي") and len(t) > 3 and t not in lab}
    ku = {t for i, t in enumerate(l0) if t.startswith("ابو_") and i >= 2 and l0[i - 1] not in SKIP}
    return dict(id=f"noor:{rid}", db="noor", label=name, known=None, L=lab, A=a, KU=ku, F=forms)


def make_index(persons) -> tuple:
    people = {p["id"]: p for p in persons if p}
    post = defaultdict(set)
    for pid, p in people.items():
        for t in set(p["L"]) | p["A"] | {t for f in p["F"] for t in f}:
            post[t].add(pid)
    return people, dict(post)


def index() -> tuple:
    """({person id: his fields}, {word: person ids}) over both databases."""
    global _index
    with _lock:
        if _index is None:
            from . import identity
            kg = [kg_person(r["id"], r["name"], r["nickname"], r["nasab"], r["profession"], r["iqama"], r["tabaka"])
                  for r in corpus.conn("kg").execute("select id, name, nickname, nasab, profession, iqama, tabaka from rawis")]
            noor = [noor_person(rid, r["name"], r["alts"]) for rid, r in identity.noor_index()["ravis"].items()]
            _index = make_index(kg + noor)
    return _index


def index_dots() -> tuple:
    """``index()`` with every word reduced to its letter skeleton."""
    global _index_dots
    people, _ = index()
    with _lock:
        if _index_dots is None:
            r = lambda ts: [rasm(t) for t in ts]
            _index_dots = make_index(dict(p, L=r(p["L"]), F=[r(f) for f in p["F"]], A={rasm(t) for t in p["A"]}, KU={rasm(t) for t in p["KU"]})
                                     for p in people.values())
    return _index_dots


def clean(core: str) -> Tuple[Optional[str], List[Tuple[str, bool]]]:
    """(the kunya written before the name, the name's words each with whether it is a nisba): titles off the head, cut where the isnad's
    wording goes on, without the town he was heard in."""
    from . import identity
    w, i = words(core), 0
    while i < len(w) - 1 and w[i] in TITLES:
        i += 1
    ku = None
    if i < len(w) - 2 and w[i].startswith("ابو_") and w[i + 1] not in SKIP and not w[i + 1].startswith("ابو_"):
        ku, i = w[i], i + 1                                     # «أبو بكر بن عياش» is his name, «أبو بكر محمد بن …» a kunya before one
    j = i + 1
    while j < len(w) and w[j] not in GLUE:
        j += 1
    body = w[i:j]
    while len(body) > 2 and identity._place_name(body[-1]):
        body.pop()
    return ku, [(_bare(t), _nisba(t)) for t in body if t not in SKIP]


def fit(name: List[Tuple[str, bool]], ku: Optional[str], p: dict) -> Optional[tuple]:
    """How a written name fits a person: (words of his own name it holds, nisbas / crafts of his it holds, forefathers it skips, words
    that are not his), or None. His own name first; then his father, never skipped; then forefathers in order, a skipped one only when
    four words fit; a word that is none of his is borne only as one nisba the database did not record, beside four that fit. A kunya the
    database gives another way rules him out."""
    r = [t for t, _ in name]
    best = None
    if r and r[0] == p["L"][0] and r[0] != "غير":
        j, nas, gaps, attr, un = 1, 1, 0, 0, []
        for t, nb in name[1:]:
            try:
                i = p["L"].index(t, j)
            except ValueError:
                i = -1
            if i >= 0 and (i == j or nas >= 2):
                gaps, j, nas = gaps + (i > j), i + 1, nas + 1
            elif t in p["A"]:
                attr += 1
            else:
                un.append(nb)
        best = (nas, attr, gaps, un)
    for f in p["F"]:                                             # the form he is known by, word for word; what is left must be his too
        if r[:len(f)] == f or (len(r) >= 2 and f[:len(r)] == r and len(f) - len(r) <= 1):
            m = min(len(f), len(r))
            nas = sum(1 for t in r[:m] if t in p["L"])
            attr, un = m - nas, []
            for t, nb in name[m:]:
                if t in p["A"] or t in p["L"]:
                    attr += 1
                else:
                    un.append(nb)
            c = (nas, attr, 0, un)
            if best is None or (len(c[3]), c[2], -c[0] - c[1]) < (len(best[3]), best[2], -best[0] - best[1]):
                best = c
    if best is None or (ku and p["KU"] and ku not in p["KU"]):
        return None
    nas, attr, gaps, un = best
    if nas < 2 or nas + attr < (4 if gaps or un else 3) or len(un) > 1 or (un and not un[0]):
        return None
    return nas, attr, gaps, len(un)


def _same(a: dict, b: dict) -> bool:
    """One man held twice: the same line of fathers, or its first three in both databases / under the same known-by name."""
    la, lb = a["L"], b["L"]
    n = min(len(la), len(lb), 3)
    return la == lb or (n >= 2 and la[:n] == lb[:n] and (a["db"] != b["db"] or bool(a.get("known")) and _wk(a["known"]) == _wk(b.get("known") or "")))


@lru_cache(maxsize=400_000)
def lead(core: str, trad: str, dots: bool = False) -> Optional[dict]:
    """The one person of the databases a written name is: {id, label, strong, other}. The chain's own database first (the KG for a Sunni
    chain, Noor for a Shia one); the other only when nobody of this one fits. ``strong``: his name and two fathers, or four words in all;
    else his name, his father and one nisba or craft. None when nobody or more than one man fits. ``dots``: the words are compared
    without their dots (for a name nobody fits as written)."""
    people, post = index_dots() if dots else index()
    ku, name = clean(core)
    if dots:
        ku, name = (rasm(ku) if ku else ku), [(rasm(t), nb) for t, nb in name]
    if len(name) < 2:
        return None
    ts = sorted({t for t, _ in name if t in post}, key=lambda t: len(post[t]))[:4]
    if not ts:
        return None
    ids = set()
    for a, b in itertools.combinations(ts, 2):
        ids |= post[a] & post[b]
    if len(post[ts[0]]) <= 400:
        ids |= post[ts[0]]
    fits = [(f, people[i]) for i in sorted(ids) for f in (fit(name, ku, people[i]),) if f]
    own = "kg" if trad == "sunni" else "noor"
    mine = [x for x in fits if x[1]["db"] == own]
    fits = mine or fits
    if not fits or any(not _same(fits[0][1], p) for _, p in fits[1:]):
        return None
    (nas, attr, gaps, un), p = max(fits, key=lambda x: (x[0][0] + x[0][1] - x[0][3], x[1]["id"]))
    return dict(id=p["id"], label=p["label"], strong=nas >= 3 or nas + attr - un >= 4, other=not mine)


FATHER_PREC = 0.99      # measured on the table's own «عن أبيه» after a settled KG narrator: 17,698 of 17,833 agree (three words of the line and more)
FATHER_WEAK_PREC = 0.9  # two words only: 93% (the short record and a longer one of the same two words are two men, «عبد الله بن ذكوان»)


@lru_cache(maxsize=100_000)
def father(pid: str) -> Optional[Tuple[str, bool]]:
    """The father of a KG person by his own line of fathers («عبد الله بن بريدة بن الحصيب …» is the son of the person whose line opens
    «بريدة بن الحصيب …»): (his id, whether three words of the line and more agree). The KG writes a person's own name without its article
    («قاسم بن محمد») and cuts the lines at different lengths, so the names themselves seldom meet. None when no one or two different men
    open that way."""
    people, post = index()
    me = people.get(pid)
    line = me["L"][1:] if me and me["db"] == "kg" else []
    if len(line) < 2:
        return None

    def common(p):
        n = 0
        while n < min(len(p["L"]), len(line)) and p["L"][n] == line[n]:
            n += 1
        return n
    fits = [p for p in (people[i] for i in post.get(line[0], set()) & post.get(line[1], set()))
            if p["db"] == "kg" and p["id"] != pid and common(p) == min(len(p["L"]), len(line)) >= 2]
    if not fits:
        return _father_known(pid, line, people, post)
    fits.sort(key=lambda p: (-common(p), -len(p["L"]), p["id"]))
    best = fits[0]
    if any(p["L"] != best["L"][:len(p["L"])] and best["L"] != p["L"][:len(best["L"])] for p in fits[1:]):
        return None
    return best["id"], common(best) >= 3


def _father_known(pid: str, line: List[str], people: dict, post: dict) -> Optional[Tuple[str, bool]]:
    """The father the son's line names by what he is known by («عبد الله بن بريدة بن الحصيب بن عبد الله …»: the KG holds Burayda as
    «عامر بن الحصيب بن عبد الله …», known as «بريدة بن الحصيب»; «عمر بن أبي سلمة بن عبد الرحمن بن عوف»: Abu Salama is «عبد الله بن
    عبد الرحمن بن عوف»): the one KG person whose known-by name or kunya opens with the father's name and whose own line then goes on as
    the son's does, in two names at least."""
    if len(line) < 3:
        return None
    fits = []
    for i in post.get(line[1], set()) & post.get(line[2], set()):
        p = people[i]
        if p["db"] != "kg" or i == pid or len(p["L"]) < 3 or p["L"][0] == line[0]:
            continue
        if not ((p["F"] and p["F"][0] and p["F"][0][0] == line[0]) or line[0] in p["KU"]):
            continue
        rest, mine = p["L"][1:], line[1:]
        n = 0
        while n < min(len(rest), len(mine)) and rest[n] == mine[n]:
            n += 1
        if n == min(len(rest), len(mine)) and n >= 2:
            fits.append(p)
    return (fits[0]["id"], True) if len(fits) == 1 else None


# ---- a name like a person's: what ``lead`` asks for, loosened ---------------------------------------------------------------------
# ``lead`` wants every written word to be the person's, as written. A name of a late chain misses that by little: an epithet after the
# name («… بن بشران العدل»), a kunya before it the database gives too, a town for a nisba («البغدادي» of a man the KG says lived in
# «بغداد»), a letter or a dot («غطيف» for «غضيف»). ``like`` counts such evidence and says who the name may be: one person (surely, or
# as a suggestion) or several.
EPITHETS = TITLES | {_wk(x) for x in ("الحافظ العدل المعدل الثقة الفقيه القاضي المقري المقرئ الزاهد الصوفي الواعظ الخطيب الاديب النحوي اللغوي المحدث المزكي "
                                      "الشاهد الامين الشيخ الصالح العابد الورع الامام الاصم الضرير الاعور الاعرج المكفوف المفسر المذكر الوراق المؤدب المعلم "
                                      "الكاتب الاخباري النسابة الشاعر المتكلم الطبيب الصدوق الدين التاجر الامير الوزير الحاجب الرئيس الاجل السيد الشريف").split()}
# «مولى فلان», «صاحب …»: what follows is another man's name, no evidence for this one
RELATED = {_wk(x) for x in "مولى صاحب اخو اخي اخت جد عم خال ختن صهر كاتب غلام وراق امام قاضي خادم مؤذن خطيب نزيل راوي والد وصي ربيب زوج جار شيخ امرأة سبط حفيد مستملي بياع".split()}
LINKS = {"بن", "ابن", "بنت"}
# measured on the written names the databases tie to a person themselves and no other rule reads: strong 43 of 51 (84%; of the 8, 5 are
# the same man held twice or under the name the tag does not use), three things of his but not as written (a letter, a dot, a skipped
# forefather) 162 of 204 (79%), his name and his father and nothing more to tell, when he is the only such man, 701 of 977 (72%: of names
# the databases hold; in a late chain, whose men they often lack, less)
LIKE_PREC = 0.9
LIKE_WEAK_PREC = 0.8
LIKE_NAME_PREC = 0.6
_like_idx: Optional[dict] = None
_eq_memo: dict = {}


def _lw(t: str) -> str:
    """A word as loosely as two spellings of a name differ: no article, no hamza, no dots."""
    return rasm(_bare(t).replace("ء", "").replace("ئ", "ي").replace("ؤ", "و"))


def _ed1(a: str, b: str) -> bool:
    """One letter apart (changed, dropped, added, or two neighbours swapped)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return len(d) <= 1 or (len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]


def like_index() -> dict:
    """What ``like`` looks persons up by: loose first name, loose kunya, loose word of the line; how many persons carry a word."""
    global _like_idx
    people, _ = index()
    with _lock:
        if _like_idx is None:
            ism, kun, anyw, freq = defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(int)
            for pid, p in people.items():
                ism[_lw(p["L"][0])].add(pid)
                for f in p["F"]:
                    if f:
                        ism[_lw(f[0])].add(pid)
                for t in p["KU"]:
                    kun[_lw(t)].add(pid)
                for t in p["L"][1:]:
                    anyw[_lw(t)].add(pid)
                for t in set(p["L"]) | p["A"]:
                    freq[t] += 1
            near = defaultdict(set)                             # a word less one letter -> the words it may be
            for w in set(ism) | set(anyw):
                if len(w) >= 4:
                    near[w].add(w)
                    for i in range(len(w)):
                        near[w[:i] + w[i + 1:]].add(w)
            _like_idx = dict(ism=dict(ism), kun=dict(kun), anyw=dict(anyw), freq=dict(freq), near=dict(near),
                             first={p["L"][0] for p in people.values()})
    return _like_idx


def _eq(a: str, b: str) -> float:
    """How two words agree: 2 the same word, 1.5 the same but for dots / hamza, 1 a letter apart when one of the two is a word the
    databases hardly have (a slip of the pen gives a rare word; «عمر» and «عمرو» are two names), 0."""
    if a == b:
        return 2
    key = (a, b) if a < b else (b, a)
    v = _eq_memo.get(key)
    if v is None:
        x, y, freq = _lw(a), _lw(b), like_index()["freq"]
        if a.replace("_", "") == b.replace("_", ""):
            v = 2
        elif x == y:
            v = 1.5
        elif min(len(x), len(y)) >= 4 and _ed1(x, y) and min(freq.get(_bare(a), 0), freq.get(_bare(b), 0)) < 5 and ("_" in a) == ("_" in b):
            v = 1
        else:
            v = 0
        _eq_memo[key] = v
    return v


def shape(core: str) -> Optional[dict]:
    """A written name by its parts: ``form`` name («محمد بن أحمد …»), kunya («أبو بكر بن عياش», «أبو حمزة الأسدي») or ibn («ابن عقيل
    الأنصاري»); ``ku`` the kunyas written with it; ``line`` he and his fathers; ``attrs`` his nisbas, crafts and the forefather he is
    known by («… ابن بشران»), without epithets; ``second`` when a second line of fathers stands among them (two names in one place, or
    the name after the kunya and the nisba)."""
    first = like_index()["first"]
    w, i = words(core), 0
    n = len(w)
    if not n:
        return None
    while i < n - 1:
        if i < n - 2 and w[i + 1] == "الدين":                   # «العلامة نجم الدين …»
            i += 2
        elif w[i] in TITLES:
            i += 1
        else:
            break
    kus = []
    if i < n - 1 and w[i].startswith("ابو_") and w[i + 1] not in LINKS and not w[i + 1].startswith("ابو_") and not _nisba(w[i + 1]) \
            and (_bare(w[i + 1]) in first or w[i + 1].startswith("عبد_")):
        kus.append(w[i])
        i += 1
    form = "name"
    if w[i] in ("ابن", "بن") and i + 1 < n:
        form, i = "ibn", i + 1
    elif w[i].startswith(("ابو_", "ام_")):
        form = "kunya"
    if w[i] in LINKS:
        return None
    line = [_bare(w[i])]
    i += 1
    while i + 1 < n and w[i] in LINKS and w[i + 1] not in LINKS:
        line.append(_bare(w[i + 1]))
        i += 2
    attrs, second = [], False
    while i < n:
        t = w[i]
        if t in LINKS:
            second = True
            if i + 1 < n:
                attrs.append(_bare(w[i + 1]))
            i += 2
            continue
        if t in RELATED:
            break
        if t.startswith("ابو_"):
            kus.append(t)
        elif t not in EPITHETS:
            attrs.append(_bare(t))
        i += 1
    return dict(form=form, ku=kus, line=line, attrs=attrs, second=second)


def compare(P: dict, p: dict) -> Optional[dict]:
    """How a written name (``shape``) and a person stand: ``v`` same (his name, his father and one more thing of his: a forefather, a
    nisba, a craft, a town; nothing against), possible (nothing against, nothing more for), unlikely (his name and father,
    but the nisba written is none of the ones the database gives him), or None: another man (another first name or father, a forefather
    the line has otherwise, another kunya). ``tight``: every word agrees as written."""
    line, at = P["line"], P["attrs"]
    L, A = p["L"], p["A"] | p.get("T", set())
    fw = {t for f in p["F"] for t in f}
    tight, gaps, miss, m, fskip = True, 0, [], 1, False
    if P["form"] == "name":
        e0 = _eq(line[0], L[0])
        if not e0:
            return None
        tight, j, father = e0 == 2, 1, False
        for n, w in enumerate(line[1:]):
            hit = next(((i, e) for i in range(j, len(L)) for e in (_eq(w, L[i]),) if e), None)
            if hit:
                father |= n == 0 and hit[0] == 1
                gaps += hit[0] > j
                j, m, tight = hit[0] + 1, m + 1, tight and hit[1] == 2
            else:
                miss.append((w, j < len(L)))
        fskip = len(line) >= 2 and not father and not any(len(f) >= 2 and _eq(f[0], line[0]) and _eq(f[1], line[1]) for f in p["F"])
    elif P["form"] == "kunya":
        k = line[0]
        own = _eq(k, L[0]) == 2
        if not (own or k in p["KU"] or any(f and f[0] == k for f in p["F"])):
            return None
        for w in line[1:]:                                      # «أبو بكر بن عياش»: the father after the kunya
            if any(_eq(w, x) for x in L[1 if own else 0:]):
                m += 1
            else:
                miss.append((w, True))
    else:                                                       # «ابن عقيل»: a forefather he is known by
        k = line[0]
        if not (any(_eq(k, x) for x in L[1:]) or any(len(f) >= 2 and f[0] in ("ابن", "بن") and _eq(k, f[1]) for f in p["F"])):
            return None
        miss = [(w, True) for w in line[1:] if not any(_eq(w, x) for x in L)]
    am = au = 0
    his = A | fw | set(L[1:])
    for a in at:
        e = max((_eq(a, x) for x in his), default=0)
        if e:
            am, tight = am + 1, tight and e == 2
        else:
            au += 1
    for w, inside in list(miss):                                # a forefather the line does not reach, but the man is known by him
        e = max((_eq(w, x) for x in A | fw), default=0)
        if e:
            am, tight = am + 1, tight and e == 2
            miss.remove((w, inside))
    kum = kuc = 0
    for k in P["ku"]:
        if p["KU"]:
            kum, kuc = (1, kuc) if k in p["KU"] else (kum, 1)
    if kuc or any(inside for _, inside in miss):
        return None
    ev = m + am                                                 # (his kunya is no third thing: the KG gives few men theirs, so the one
    if fskip:                                                   #  it gives it to is not the only «أبو حفص عمر بن محمد»)
        v = "possible" if ev >= 3 else None
    elif P["form"] == "ibn":
        v = "possible" if am else None
    elif P["form"] == "kunya":
        v = "same" if ev >= 3 and not au else "possible" if ev >= 2 and (am or m >= 2) else None
    elif ev >= 3 and not P["second"] and (not au or (ev >= 4 and not gaps)):
        v = "same"
    elif ev >= 3:
        v = "unlikely" if gaps and au and A else "possible"
    elif m >= 2:
        v = "unlikely" if (au and A) or (miss and len(L) > 2) else "possible"
    elif (am or kum) and len(line) == 1:
        v = "possible"
    else:
        v = None
    return dict(v=v, ev=ev + kum, tight=tight and not gaps) if v else None


def _like_candidates(P: dict) -> set:
    x, people = like_index(), index()[0]

    def spellings(w, table):
        y = _lw(w)
        out = {y} if y in table else set()
        if len(y) >= 4:
            for v in [y] + [y[:i] + y[i + 1:] for i in range(len(y))]:
                out |= {z for z in x["near"].get(v, ()) if z in table and _ed1(y, z)}
        return out
    line = P["line"]
    if P["form"] == "kunya":
        k = _lw(line[0])
        return x["kun"].get(k, set()) | x["ism"].get(k, set())
    if P["form"] == "ibn":
        return x["anyw"].get(_lw(line[0]), set())
    ids = set()
    for y in spellings(line[0], x["ism"]):
        ids |= x["ism"][y]
    if len(line) >= 2:
        f = set()
        for y in spellings(line[1], x["anyw"]):
            f |= x["anyw"][y]
        return (ids & f) | {i for i in ids - f if any(len(fm) >= 2 and _eq(fm[1], line[1]) for fm in people[i]["F"])}
    g, post = set(), index()[1]
    for a in P["attrs"]:                                        # no father written: the men of that name with one of his nisbas, his kunya
        g |= ids & post.get(a, set())
    for k in P["ku"]:
        g |= ids & x["kun"].get(_lw(k), set())
    return g


@lru_cache(maxsize=300_000)
def _like_fits(core: str) -> tuple:
    """(the name's shape, every person it may be with how they compare): the part of ``like`` that does not hang on the neighbours."""
    people = index()[0]
    P = shape(core)
    if not P or (len(P["line"]) < 2 and not P["attrs"] and not P["ku"]):
        return None, ()
    return P, tuple((c, people[pid]) for pid in sorted(_like_candidates(P)) for c in (compare(P, people[pid]),) if c)


def _like_window(core: str, lo: int, hi: int) -> tuple:
    """(shape, [(how, person)] same, [(how, person)] possible, how many the nisba speaks against) of the persons a name is like, the KG
    persons outside the neighbours' layers left out."""
    P, found = _like_fits(core)
    if not P:
        return None, [], [], 0
    same, poss, near = [], [], 0
    for c, p in found:
        t = p.get("tab") or 0
        if t and ((lo and not lo - 1 <= t <= lo + 5) or (hi and not hi - 5 <= t <= hi + 1)):
            continue
        if c["v"] == "unlikely":
            near += 1
        else:
            (same if c["v"] == "same" else poss).append((c, p))
    return P, same, poss, near


def like_fits(core: str, lo: int = 0, hi: int = 0) -> List[List[dict]]:
    """The men ``like`` weighs for a name (those agreeing with nothing against, else the possible ones), as groups of records: one man
    both databases hold, or one database twice (``_same``), is one group. What a name several persons are like (``n`` > 1) may be."""
    P, same, poss, _ = _like_window(core, lo, hi)
    out: List[List[dict]] = []
    for _, p in same or poss:
        g = next((g for g in out if _same(g[0], p)), None)
        if g is None:
            out.append([p])
        else:
            g.append(p)
    return out


def like(core: str, lo: int = 0, hi: int = 0) -> Optional[dict]:
    """Who a written name may be when nobody fits it word for word (``lead``): {id, label, strong, n, near, ev}. ``n`` persons it may
    be; with one, ``id`` is he, and ``strong`` says his name, his father and one more thing of his agree as written with nothing against
    (``LIKE_PREC``); with ``ev`` 3 and more (three things of his) he is a suggestion; with 2 (his name and his father, nothing more to
    tell) only a man the name may be. ``near``: men of his name and father the nisba speaks against (``unlikely``). ``lo`` /
    ``hi``: the KG layers of the settled narrators after / before him in the chain (0 unknown): two neighbours stand 0 to 4 layers
    apart in 97% of the chains, so a man of the KG outside that window is another."""
    P, same, poss, near = _like_window(core, lo, hi)
    if not P:
        return None
    fits = same or poss
    if not fits:
        return dict(id=None, label=None, strong=False, n=0, near=near, ev=0) if near else None
    if any(not _same(fits[0][1], p) for _, p in fits[1:]):
        return dict(id=None, label=None, strong=False, n=len(fits), near=near, ev=0)
    c, p = max(fits, key=lambda x: (x[0]["tight"], x[0]["ev"], x[1]["id"]))
    return dict(id=p["id"], label=p["label"], n=1, near=near, ev=c["ev"] if same else min(c["ev"], 3) if c["ev"] >= 3 else 2,
                strong=bool(same) and c["tight"] and P["form"] == "name" and len(P["line"]) >= 2 and not P["second"])


def may_be(core: str, pid: str) -> int:
    """Whether a written name with its father may be this person (``compare``): 2 his name, his father and one more thing of his agree
    with nothing against, 1 his name and his father with nothing against, 0 another man, a father skipped, or a name written without
    its father (nothing to tell by). For a man a rule already found another way: beside the same neighbours in the same book
    (``identity._book_alike_links``), in the same hadith under another written form (the twins of ``data/twin_like.json``)."""
    p = index()[0].get(pid)
    P = shape(core)
    if not p or not P or P["form"] != "name" or len(P["line"]) < 2:
        return 0
    c = compare(P, p)
    if not c or c["v"] == "unlikely":
        return 0
    if not (len(p["L"]) >= 2 and _eq(P["line"][1], p["L"][1])) \
            and not any(len(f) >= 2 and _eq(f[0], P["line"][0]) and _eq(f[1], P["line"][1]) for f in p["F"]):
        return 0
    return 2 if c["v"] == "same" else 1
