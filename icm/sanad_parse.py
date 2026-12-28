"""Rule-based parser of isnad text.

    parse(text) -> {number, quoted_work, elems, speaker, flags}

``elems`` lists the narrators in the order of the text (collector side first). Each is
  {kind: name | relative | anon | gap | prev, raw, name, term, honorific, alts?}
``name`` is the normalised, honorific-free name; ``term`` the transmission word that
introduced it (حدثنا, عن, ...); ``honorific`` is true when «عليه السلام» etc. followed the
name (a hint that the person is an Imam). ``speaker`` is the person the matn is attributed
to when the chain ends in the Prophet or an Imam (``kind`` prophet | imam), else None; a
companion who ends a Sunni chain stays in ``elems``.

Everything is grammar: no name database. Resolving names to persons is ``identity.py``.
"""
from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional

from .text import norm

_DATA = json.load(open(os.path.join(os.path.dirname(__file__), "data", "sanad_terms.json"), encoding="utf-8"))
TRANSMIT = {norm(x) for x in _DATA["transmit"]}
HONORIFIC = {norm(x) for x in _DATA["honorific_start"]}
RELATIVES = {norm(x) for x in _DATA["relatives"]}
ANON = [norm(x) for x in _DATA["anonymous"]]
BOOK_TITLES = {norm(x) for x in _DATA["book_titles"]}
ANON_GROUP = {norm(x) for x in _DATA["anon_group"]}
ORDINALS = {norm(x) for x in _DATA["ordinals"]}
TAIL_WORDS = {norm(x) for x in _DATA["tail_words"]}
ANON_FIRST = {norm(x) for x in ("غيره", "غيرهم", "غيرهما")}         # «غيرهم كلهم»: the others, whatever follows
ANON_EXTRA = {norm(x) for x in _DATA.get("anon_extra", [])}
GAPS = [norm(x) for x in _DATA["gap_markers"]]
GAPS_STRIP = GAPS + ["و" + g for g in GAPS]             # «وبهذا الاسناد», «وباسناده»: the same markers after a «و» (only strip_nonname reads them: parse() stays as it was)
PROPHET = [norm(x) for x in _DATA["prophet"]]
IMAM_KUNYA = [norm(x) for x in _DATA["imam_kunya"]]
NON_NAME = {norm(x) for x in _DATA.get("non_name", [])}
LEAD = {norm(x) for x in _DATA.get("lead_words", [])}                  # «قلت», «نبا»: glued before a name, not part of it
LEAD_LAM = {norm(x) for x in _DATA.get("lead_lam", [])}                # «قلت لابی عبد الله»: the «ل» is the preposition
CUT_AFTER = {norm(x) for x in _DATA.get("cut_after", [])}              # «… انه», «… ببغداد»: the name ends before them
CUT_WIDE = CUT_AFTER | {norm(x) for x in _DATA.get("cut_after_wide", [])}     # … and «… قدم علينا», «… يسأل»: may leave the head of a sentence
LEAD_WIDE = {norm(x) for x in _DATA.get("lead_words_wide", [])}         # «أنبأناه أبو بكر …», «لنا إبراهيم بن …»
LEAD_TITLES_WIDE = {norm(x) for x in _DATA.get("lead_titles_wide", [])}  # «المناقب حفص بن غياث», «كا علي بن إبراهيم»: the book before the name
LEAD_TITLES_NOT_BEFORE = {norm(x) for x in _DATA.get("lead_titles_not_before", [])}      # «كنز العمال»: a title, not «كنز» + a name
LEAD_PHRASES_WIDE = sorted((tuple(norm(x).split()) for x in _DATA.get("lead_phrases_wide", [])), key=len, reverse=True)
REPAIR_WIDE = {norm(k): norm(v).split() for k, v in _DATA.get("first_repair_wide", {}).items()}         # «بو بكر» -> «ابو بكر»
REPAIR_IBN_WIDE = {norm(k): norm(v).split() for k, v in _DATA.get("first_repair_ibn_wide", {}).items()}  # «الرحمن بن …» -> «عبد الرحمن بن …»
EXPLAIN_KIN = {norm(x) for x in "عم اخو اخي اخ مولى مولي جد صاحب والد خال ختن زوج امرأة امراة ابو ام ابن بن من".split()}    # «أبو سهيل هو عم مالك بن أنس»: who he is to another man
EXPLAIN = {norm(x) for x in "هو وهو يعني يعنون يعنيان اظنه احسبه اراه".split()}      # «حماد هو ابن زيد», «يحيى يعني القطان»: who is meant, said in passing
JUNK_ALONE = {norm(x) for x in _DATA.get("junk_alone", [])}            # not a name when it is all there is («الله», «الفقیه والتهذیب»)
READ_ON = {norm(x) for x in ("قرانا", "قرا", "قرات", "وقرانا", "وقرات", "فقرات")}   # «قرانا علی X»: the «علی» goes with the verb
REL_LEAD = {t for t in RELATIVES if " " not in t} - {norm("ابی"), norm("عنه")}             # «ابیه حذیفه بن الیمان»: the relative is named
IMAM_LAQAB = {t for t in IMAM_KUNYA if " " not in t and t.startswith("ال")}
_PROCLITIC = {p + t for p in ("و", "ف") for t in TRANSMIT}
# «قرأت على X», «سمعت من X», «كتب إلي X»: the preposition belongs to the transmission phrase, not to the name
PREP = {norm(k): {norm(x) for x in v} for k, v in _DATA.get("transmit_prep", {}).items()}

_LEAD_NO = re.compile(r"^\s*\(?\d+\)?\s*[-–ـ.:]\s*")
_SIGLA = re.compile(r"^\s*([^\]\[،,:]{0,30})[،,]?\s*\[([^\]]{2,60})\]\s*[،,:]?\s*")
_PAREN = re.compile(r"\([^)]{0,40}\)|\[[^\]]{0,40}\]")


IMAM_HON = {"علیه", "علیها", "علیهما", "علیهم", "ع", "سلام", "صلوات"}
PROPHET_HON = {"صلی", "ص", "صلعم"}
# companions written "ابن X" with no father, which glue onto the previous name when «عن» is missing
GLUED = {("ابن", "عباس"), ("ابن", "عمر"), ("ابن", "مسعود"), ("ابن", "الزبیر"), ("ابن", "عمرو")}


def _strip_honorific(toks: List[str]):
    """Cut the name at the first honorific/blessing word.

    Returns (name tokens, kind) with kind in {None, 'imam', 'prophet', 'blessing'}: «عليه السلام»
    follows Imams (and prophets), «صلى الله عليه وآله» the Prophet, «رضي الله عنه» anyone."""
    for i, t in enumerate(toks):
        if t in ("علیه", "علیها") and i and toks[i - 1] in ("ابن", "بن") and len(toks) == i + 1:
            continue                                       # «ابن علية» (Ismail ibn 'Ulayya) is a name, not «ابن» + «عليه [السلام]»
        if t == "سلام" and not (toks[i + 1:i + 2] and toks[i + 1] in ("الله", "علیه", "علیها", "علیهم", "علیهما")):
            continue                                       # «عبد الله بن سلام», «سلام بن مسكين»: a name; the blessing is «سلام الله عليه»
        if t in HONORIFIC and (i > 0 or len(toks) > 1):
            if t in PROPHET_HON:
                return toks[:i], "prophet"
            if t in IMAM_HON:
                return toks[:i], "imam"
            return toks[:i], "blessing"
    return toks, None


def is_transmit(prev: Optional[str], tok: str) -> bool:
    """Whether ``tok`` (a normalised token) is a transmission word («حدثنا», «عن», «وعن»), or the preposition that
    joins the one before it («قرأت علی»)."""
    return tok in TRANSMIT or tok in _PROCLITIC or (prev in PREP and tok in PREP[prev])


def _starts_with(toks: List[str], phrases: List[str]) -> bool:
    s = " ".join(toks)
    return any(s == p or s.startswith(p + " ") for p in phrases)


def parse(text: str) -> dict:
    flags: List[str] = []
    raw = text or ""
    number = None
    m = _LEAD_NO.match(raw)
    if m:
        number = re.sub(r"\D", "", m.group(0)) or None
        raw = raw[m.end():]
    quoted = None
    m = _SIGLA.match(raw)
    if m:
        quoted = m.group(2).strip()
        raw = raw[m.end():]
    raw = _PAREN.sub(" ", raw)
    toks = norm(raw).split()
    # split into segments at transmission terms
    segs: List[Dict] = []
    cur: List[str] = []
    term = None
    for t in toks:
        if t in TRANSMIT:
            if cur:
                segs.append(dict(term=term, toks=cur))
            cur, term = [], t
        else:
            cur.append(t)
    if cur:
        segs.append(dict(term=term, toks=cur))
    for sg in segs:                  # the preposition joins the term; «علی بن …» stays a name; «… قراءة عليه» leaves nothing
        t0 = sg["toks"]
        if t0 and t0[0] in PREP.get(sg["term"], ()) and not (len(t0) > 1 and t0[1] in ("بن", "ابن")):
            sg["term"], sg["toks"] = f"{sg['term']} {t0[0]}", t0[1:]

    elems: List[dict] = []
    speaker = None
    k = -1
    while k + 1 < len(segs):
        k += 1
        sg = segs[k]
        toks_, term = sg["toks"], sg["term"]
        while toks_ and toks_[0] in ("و", "ف", "ثم"):
            toks_ = toks_[1:]
        toks_, hon_kind = _strip_honorific(toks_)
        honorific = hon_kind == "imam"
        while toks_ and toks_[-1] in ("و", "ف", "ثم"):
            toks_ = toks_[:-1]
        if not toks_:
            if hon_kind in ("prophet", "imam") and k > 0:       # "و صلى الله عليه وآله" after «عنه»
                pass
            continue
        # split a glued "… ابن عباس" companion
        for gi in range(2, len(toks_) - 1):
            if (toks_[gi], toks_[gi + 1]) in GLUED and len(toks_) == gi + 2:
                segs.insert(k + 1, dict(term=None, toks=toks_[gi:]))
                toks_ = toks_[:gi]
                flags.append("glued_companion")
                break
        last = (k == len(segs) - 1)
        s = " ".join(toks_)
        if _starts_with(toks_, PROPHET) or (toks_[0] in ("النبی", "رسول") and "الله" in toks_[:3]):
            if last or all(not segs[j]["toks"] or True for j in range(k + 1, len(segs))):
                speaker = dict(kind="prophet", raw=s, term=term)
                if last:
                    continue
            continue
        if any(s == g or s.startswith(g + " ") for g in GAPS):
            elems.append(dict(kind="gap", raw=s, name=s, term=term, honorific=False))
            continue
        if s in RELATIVES and s != "عنه":
            elems.append(dict(kind="relative", raw=s, name=s, term=term, honorific=honorific))
            continue
        if s == "عنه":
            if hon_kind == "prophet":
                speaker = dict(kind="prophet", raw=s, term=term, anaphoric=True)
            elif hon_kind == "imam":
                speaker = dict(kind="imam", raw=s, term=term, anaphoric=True)
            else:
                elems.append(dict(kind="prev", raw=s, name=s, term=term, honorific=False))
            continue
        if _starts_with(toks_, ANON) or toks_[0] in ("رجل", "رجال") or s.startswith("عده من") or s.startswith("بعض "):
            elems.append(dict(kind="anon", raw=s, name=s, term=term, honorific=False))
            continue
        # co-narrators joined by a bare «و»: "محمد بن یحیی و احمد بن ادریس"
        parts = _split_conj(toks_)
        if len(parts) > 1:
            elems.append(dict(kind="name", raw=s, name=" ".join(parts[0]), term=term, honorific=honorific,
                              blessing=hon_kind == "blessing", alts=[" ".join(p) for p in parts]))
            flags.append("co_narrators")
            continue
        elems.append(dict(kind="name", raw=s, name=s, term=term, honorific=honorific, blessing=hon_kind == "blessing"))

    # an Imam as the last element of an Imami chain is the speaker when nothing follows
    if speaker is None and elems and elems[-1]["kind"] == "name" and elems[-1]["honorific"] \
            and (_starts_with(elems[-1]["name"].split(), IMAM_KUNYA) or elems[-1]["name"].split()[0] in ("ابی", "الصادق", "الباقر")):
        speaker = dict(kind="imam", raw=elems[-1]["raw"], term=elems[-1]["term"], elem=len(elems) - 1)
    return dict(number=number, quoted_work=quoted, elems=elems, speaker=speaker, flags=flags)


def _split_conj(toks: List[str]) -> List[List[str]]:
    parts: List[List[str]] = [[]]
    for t in toks:
        if t == "و":
            parts.append([])
        else:
            parts[-1].append(t)
    parts = [p for p in parts if p]
    if len(parts) > 1 and all(len(p) >= 2 for p in parts):
        return parts
    return [[t for t in toks if t != "و"]] if len(parts) <= 1 else [toks]


def is_anon_group(name: str) -> bool:
    """«العدة» alone: the Kafi's abbreviation of «عدة من أصحابنا». (parse() does not know it: places keep their numbers.)"""
    toks = norm(name).split()
    return " ".join(toks) in ANON_GROUP or (bool(toks) and (toks[0] in ANON_FIRST or toks[0] in ANON_EXTRA))


def is_anon(name: str) -> bool:
    """True for an unnamed narrator: «رجل», «عدة من أصحابنا», «من ذكره», ..."""
    toks = norm(name).split()
    while toks and toks[0] in ("و", "ف", "عمن", "من"):
        if toks[0] == "من" and len(toks) > 1 and toks[1] in ("ذکره", "حدثه", "رواه", "سمع", "اخبره", "انباه", "حدثهم", "اخبرهم"):
            return True
        toks = toks[1:] if toks[0] != "من" else toks
        if toks and toks[0] == "من":
            break
    s = " ".join(toks)
    return bool(toks) and (_starts_with(toks, ANON) or toks[0] in ("رجل", "رجال", "ذکره", "بعض") or s.startswith("عده من"))


def strip_nonname(name: str, wide: bool = True) -> dict:
    """What remains of a parsed name once isnad words glued to it are cut off (for step-4 suggestions only).

    «عایشه ان رسول الله» -> core «عایشه», «سفیان الثوری باسناده» -> «سفیان الثوری», «علی بن الحسین یحدث» ->
    «علی بن الحسین». Returns {core, stripped: [words], reasons: [prophet | gap | connective]}."""
    toks = norm(name).split()
    stripped: List[str] = []
    reasons: List[str] = []
    lam = False
    while toks and (toks[0] in _PROCLITIC or toks[0] in TRANSMIT or toks[0] in LEAD or (wide and toks[0] in LEAD_WIDE) or toks[0] in ("و", "ف", "ثم")
                    or (len(toks) > 1 and (toks[0].isdigit() or toks[0] in BOOK_TITLES or toks[0] in ORDINALS))          # «الکافی 1 1 396 6 علی», «الرابع ابو نعیم»
                    or (len(toks) > 1 and len(toks[0]) <= 2 and toks[0] in NON_NAME)):          # (a siglum: «خ ونا موسی …»)
        lam = toks[0] in LEAD_LAM
        stripped.append(toks.pop(0))
        reasons.append("connective")
    while wide and len(toks) > 1:                                      # the book, the siglum or the verb of meeting before the name
        ph = next((p for p in LEAD_PHRASES_WIDE if len(toks) > len(p) and tuple(toks[:len(p)]) == p), None)
        cut = len(ph) if ph else 1 if (toks[0] in LEAD_TITLES_WIDE and toks[1] not in LEAD_TITLES_NOT_BEFORE) or toks[0] in LEAD_WIDE else 0
        if not cut:
            break
        stripped += toks[:cut]
        reasons.append("connective")
        toks = toks[cut:]
    if wide and toks:                                                  # a first word a cut or a print broke
        if toks[0] in REPAIR_WIDE and len(toks) > 1:
            toks = REPAIR_WIDE[toks[0]] + toks[1:]
        elif toks[0] in REPAIR_IBN_WIDE and len(toks) > 2 and toks[1] == "بن":
            toks = REPAIR_IBN_WIDE[toks[0]] + toks[1:]
    if toks and toks[0] == norm("عنه") and len(toks) > 2:
        stripped.append(toks.pop(0))                                   # «عنه سفیان الثوری»: from him, then the name
        reasons.append("connective")
    if len(toks) > 2 and toks[0] in READ_ON and toks[1] == norm("علی"):
        stripped += toks[:2]
        reasons.append("connective")
        toks = toks[2:]
    if toks and toks[0] in REL_LEAD and toks[1:2] and toks[1][0] != "و" and (len(toks) > 2 or toks[1] in IMAM_LAQAB):   # (not «ابیه ومحمد بن یحیی»: two narrators)
        stripped.append(toks.pop(0))                                   # «ابیه حذیفه بن الیمان», «جده انس بن مالک», «ابیه الرضا»: the one named
        reasons.append("relative")
    if stripped and stripped[-1] in ORDINALS and toks and toks[0] == "عشر":
        stripped.append(toks.pop(0))                                   # «الثامن عشر ابن بابویه»
    if toks and _starts_with(toks, GAPS_STRIP) and "الی" in toks[:6] and toks.index("الی") + 1 < len(toks):
        j = toks.index("الی") + 1                                       # «وبالاسناد الی ابی عبد الله»: the isnad of the one named
        stripped += toks[:j]
        reasons.append("gap")
        toks = toks[j:]
    if lam and toks and toks[0][:2] == "لا" and len(toks[0]) > 3:              # «قلت لابی عبد الله» -> «ابی عبد الله»
        stripped.append("ل")
        toks[0] = toks[0][1:]
    if toks and toks[0][:2] == "لل" and len(toks[0]) > 4:                  # «لي، الأمالي، للصدوق» -> «الصدوق» (ل + ال…)
        stripped.append("ل")
        toks[0] = "ال" + toks[0][2:]
    if wide:
        for i in range(1, len(toks) - 1):
            if toks[i] in EXPLAIN:                                     # who is meant, said in passing
                rest = toks[i + 1:]
                if rest[0] in ("ابن", "بن") or (rest[0].startswith("ال") and len(rest) <= 2 and not any(t in CUT_WIDE for t in rest)):
                    stripped.append(toks.pop(i))                       # «حماد هو ابن زيد», «يحيى يعني القطان»: part of the name
                    reasons.append("connective")
                elif len(rest) >= 3 and "بن" in rest[1:4] and len(toks[:i]) <= 3 and rest[0] not in EXPLAIN_KIN:
                    stripped += toks[:i + 1]                           # «أبو عباد هو ذو النون بن محمد …»: the name itself comes after
                    reasons.append("connective")
                    toks = rest
                break
    for i in range(1, len(toks)):                                      # words that end the name: «محمد بن علی انه …»
        if toks[i] in (CUT_WIDE if wide else CUT_AFTER):
            stripped += toks[i:]
            reasons.append("connective")
            toks = toks[:i]
            break
    for i in range(len(toks)):
        rest = toks[i:]
        lead = 1 if rest[0] in ("ان", "انه", "قال", "عن") and len(rest) > 1 else 0
        if i and not lead and toks[i - 1] in ("مولی", "مولا", "غلام"):
            continue                                     # «ثوبان مولى رسول الله»: whose freedman he was is part of his name
        if i and (_starts_with(rest[lead:], PROPHET) or (rest[lead] in ("النبی", "رسول") and "الله" in rest[lead:lead + 3])):
            stripped += rest
            reasons.append("prophet")
            toks = toks[:i]
            break
        if i and _starts_with(rest, GAPS_STRIP):
            stripped += rest
            reasons.append("gap")
            toks = toks[:i]
            break
    for i in range(2, len(toks)):                                      # «… بن محمد بقراءتي», «… التنوخي إملاء», «… سنة سبع»: how it was heard, when
        if toks[i] in TAIL_WORDS:
            stripped += toks[i:]
            reasons.append("connective")
            toks = toks[:i]
            break
    while toks and (toks[-1] in NON_NAME or toks[-1] in TRANSMIT or toks[-1] in ("و", "ف", "ثم") or (len(toks) > 1 and toks[-1] in ("بن", "ابن"))):
        stripped.insert(0, toks.pop())
        reasons.append("connective")
    return dict(core=" ".join(toks), stripped=stripped, reasons=sorted(set(reasons)))


def not_a_name(name: str) -> bool:
    """True when a parsed "name" is isnad wording, not a person: «لما ثقل», «وقال رسول الله», «اقول», «فقد»."""
    toks = norm(name).split()
    if not toks:
        return True
    if toks[0] in ("لما", "اذا", "حین", "قال", "وقال", "فقال") or toks[0] in _PROCLITIC and len(toks) == 1:
        return True
    if _starts_with(toks, PROPHET) or (toks[0] in ("النبی", "رسول") and "الله" in toks[:3]):
        return False                                       # the speaker, handled by parse()
    if len(toks) == 2 and toks[0] in ("ابن", "بن") and toks[1] in ("علیه", "علیها"):
        return False                                       # «ابن علية», a name, not «ابن» + «عليه [السلام]»
    words = NON_NAME | TRANSMIT | _PROCLITIC | HONORIFIC | LEAD | {"و", "ف", "ثم"}
    if " ".join(toks) in JUNK_ALONE or all(t in words or t in JUNK_ALONE for t in toks):
        return True
    return not strip_nonname(name, False)["core"]          # (without the wide cut: which places a chain has stays as it was)


# ---------------------------------------------------------------------------
# the person the text opens with («… عن سماعة قال» | «سألت أبا عبد الله عليه السلام عن …»)
# ---------------------------------------------------------------------------
_OPEN_LEAD = {norm(x) for x in _DATA["opening_lead"]}
_OPEN_ANY = {norm(x) for x in _DATA["opening_verbs"]}
_OPEN_IMAM = {tuple(norm(x).split()) for x in _DATA["opening_imam"]}
_OPEN_STOP = {norm(x) for x in _DATA["opening_stop"]}
_OPEN_NOT = {norm(x) for x in _DATA["opening_not"]}


_OPEN_TAGS = re.compile(r"<footnote>.*?</footnote>|<[^>]*>", re.S)


def _first_words(matn: str, n: int) -> List[str]:
    return norm(_OPEN_TAGS.sub(" ", (matn or "")[:n + 300])[:n]).split()


def opening(matn: str, known=None) -> Optional[dict]:
    """The person the last narrator asked, heard or told in the first words of the text: {name, term, imam}, or None.

    Many sources end the isnad column at «قال», so the Imam (or the companion) stands only here. «سألت / سمعت / قلت لـ» are read before
    anyone; «دخلت على / كنت عند / كتبت إلى» only before an Imam (honoured «عليه السلام»), else they tell a story. The Prophet is no place of a
    chain here either. A name without an honorific ends where ``known`` (is this written name one of the databases'?) says, longest first."""
    t = _first_words(matn, 300)
    i = 0
    while i < min(4, len(t)) and t[i] in _OPEN_LEAD:
        i += 1
    if i + 1 >= len(t):
        return None
    v, rest, only_imam = t[i], t[i + 1:], False
    if v not in _OPEN_ANY and v[:1] in ("و", "ف") and len(v) > 3:
        v = v[1:]
    if v == "قلت":
        if rest[0][:1] != "ل" or len(rest[0]) < 4:
            return None
        rest = [("ال" + rest[0][2:]) if rest[0][1] == "ل" else rest[0][1:]] + rest[1:]
        term = "قلت ل"
    elif v in _OPEN_ANY:
        term = v
    elif (v, rest[0]) in _OPEN_IMAM:
        term, rest, only_imam = f"{v} {rest[0]}", rest[1:], True
    else:
        return None
    name, hon = [], None
    for k, x in enumerate(rest[:11]):
        if k and x in HONORIFIC and not (x == "سلام" and rest[k + 1:k + 2] != ["الله"]):
            hon = "prophet" if x in PROPHET_HON else "imam" if x in IMAM_HON else "blessing"
            break
        if k and x in _OPEN_STOP and not (x == "علی" and name[-1] in ("بن", "ابی", "ابا", "ابو", "الحسن", "الحسین", "محمد")):
            break
        name.append(x)
    if not name or name[0] in _OPEN_NOT or hon == "prophet" or _starts_with(name, PROPHET) or is_anon(" ".join(name)) \
            or " ".join(name) in RELATIVES or (only_imam and hon != "imam"):
        return None
    if hon != "imam":
        if v == "قلت":                                  # («قلت لزرارة»: as often a talk with a fellow narrator)
            return None
        while name and not (known and known(" ".join(name)) and not not_a_name(" ".join(name))):
            name.pop()
        if not name:
            return None
    elif len(name) > 9 or not_a_name(" ".join(name)):
        return None
    return dict(name=" ".join(name), term=term, imam=hon == "imam")


_MORE_VERBS = {norm(x) for x in _DATA["isnad_in_text_verbs"]}
_MORE_SKIP = {"قال", "قالت", "قالا", "قالوا", "انه", "انها", "یقول"}


def isnad_in_text(matn: str, known) -> List[dict]:
    """The isnad that goes on in the text («قال حدثنا سفيان عن عمرو عن جابر قال …»): [{name, term, imam}], as far as every step is a
    transmission word with a name the databases know (``known``). It must begin with a word of hearing, never with «عن» alone («عن» also
    begins a subject), nor with «وأخبرنا» (another isnad of the book begins there), and stops at the first thing it does not know, at the Prophet, and at an unnamed man."""
    t = _first_words(matn, 900)
    i, out = 0, []
    while len(out) < 12:
        j = i
        while j < len(t) and j - i < 3 and t[j] in _MORE_SKIP:
            j += 1
        v = t[j] if j < len(t) else ""
        if v not in _MORE_VERBS and not (out and v == "عن"):
            break
        rest, name, hon, k = t[j + 1:j + 12], [], None, 0
        while k < len(rest):
            x = rest[k]
            if k and x in HONORIFIC and not (x == "سلام" and rest[k + 1:k + 2] != ["الله"]):
                hon = "prophet" if x in PROPHET_HON else "imam" if x in IMAM_HON else "blessing"
                break
            if k and (x in TRANSMIT or x in _MORE_VERBS or x in ("قال", "قالت", "انه", "انها", "یقول", "ان")):
                break
            name.append(x)
            k += 1
        else:
            break                                       # no end in sight: a sentence, not an isnad
        s = " ".join(name)
        if not name or hon == "prophet" or _starts_with(name, PROPHET) or s in RELATIVES or is_anon(s) or not_a_name(s) or not known(s):
            break
        out.append(dict(name=s, term=v, imam=hon == "imam"))
        i = j + 1 + k
        while i < len(t) and t[i] in HONORIFIC:
            i += 1
    return out
