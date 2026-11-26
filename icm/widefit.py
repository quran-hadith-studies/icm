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


def kg_person(rid, name: str, nickname: str = "", nasab: str = "", profession: str = "") -> Optional[dict]:
    """A KG person's fields: ``L`` his name with his fathers', ``F`` the name he is known by, ``A`` his nisbas and crafts (the KG keeps
    them apart), ``KU`` the kunya his known-by name opens with."""
    l0, k0 = words(name), words(nickname)
    a = {_bare(t) for t in words(re.sub("[،,:؛]", " ", f"{nasab or ''} {profession or ''}")) if t not in SKIP}
    a |= {_bare(t) for t in k0 + l0 if _nisba(t)}
    lab = [_bare(t) for t in l0 if t not in SKIP]
    if not lab:
        return None
    ku = {k0[0]} if k0 and k0[0].startswith("ابو_") and not lab[0].startswith("ابو_") else set()
    return dict(id=f"kg:{rid}", db="kg", label=name, known=nickname or None, L=lab, A=a, KU=ku,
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
            kg = [kg_person(r["id"], r["name"], r["nickname"], r["nasab"], r["profession"])
                  for r in corpus.conn("kg").execute("select id, name, nickname, nasab, profession from rawis")]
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
        return None
    fits.sort(key=lambda p: (-common(p), -len(p["L"]), p["id"]))
    best = fits[0]
    if any(p["L"] != best["L"][:len(p["L"])] and best["L"] != p["L"][:len(best["L"])] for p in fits[1:]):
        return None
    return best["id"], common(best) >= 3
