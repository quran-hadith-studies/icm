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


_ROUND = re.compile(r"\(([^()\[\]]{0,400})\)|\[([^()\[\]]{0,400})\]")
_TOLD_IN = {norm(x) for x in ("عن", "حدثنا", "حدثني", "أخبرنا", "أخبرني", "أنبأنا", "أنبأني", "ثنا", "سمعت")}
_OTHER_COPY = {norm(x) for x in ("خ", "خ ل", "ل", "نسخة", "ظ", "صح")}      # (a bracket that gives another manuscript's reading)


_BOOKS_AT_END = re.compile(r"(?:\s*-\s*(?:كا|يب|صا|يه|فقيه|ئل|ك|مع|ن|ل|ثو|سن|ير|كش|جش))+\s*$")      # («( عن عمار - يب )»: only the Tahdhib has him; Jami' ahadith al-Shi'a)


def _brackets(raw: str) -> str:
    """The isnad without its brackets («[بجاد]», «(خ ل)»), but not without the men who stand in them. «عن محمد ، [عن مخول] بن ذكوان»: a bracket that begins with a word of telling is part of
    the isnad. In a commentary the isnad itself stands in brackets and the words between them explain it («أبو حنيفة، ( عن عاصم، عن أبي بردة ) أو بريدة، وهو عامر بن عبد الله …»): when more
    words of telling stand inside than outside, the brackets are the isnad."""
    if raw.count("(") == raw.count(")") + 1 and raw.rfind("(") > raw.rfind(")") and (norm(raw[raw.rfind("(") + 1:]).split() or [""])[0] in _TOLD_IN:
        raw += ")"                                                     # (the hadith's text begins inside the last bracket; «( حم د ك عن أبي ذر» begins with books and stays as it is)
    told, out, at, first = [], [], 0, None
    for m in _ROUND.finditer(raw):
        w = norm(m.group(1) or m.group(2) or "").split()
        while w and w[0] in ("و", "ف", "قال", "ثم"):
            w = w[1:]
        square = m.group(1) is None                                    # («[حدثنا] أحمد», «أحمد بن [محمد عن] الحسين», «عباس بن [سهل بن] سعد»: the editor fills a hole of the manuscript)
        if w and not _OTHER_COPY & set(w) and (w[0].lstrip("و") in _TOLD_IN and (square or len(w) > 1) or square and w[-1] in _TOLD_IN | {"بن"}):
            out.append(raw[at:m.start()]); at = m.end(); told.append(m)
            first = m.start() if first is None else first
    if not told:
        return _PAREN.sub(" ", raw)
    outside = norm(" ".join(out + [raw[at:]])).split()
    text = lambda m: _BOOKS_AT_END.sub("", m.group(1) or m.group(2))
    inside = " ".join(map(text, told))
    n_in, n_out = (sum(t.lstrip("و") in _TOLD_IN or t in _TOLD_IN for t in x) for x in (norm(inside).split(), outside))
    if n_in > n_out and all(m.group(1) is not None for m in told) and (len(told) > 1 or n_in > 1 or len(outside) > 6):
        head = raw[:first]                                             # («أبو حنيفة، ( عن عاصم …»: who tells it; a long text before the bracket is commentary)
        return f"{_PAREN.sub(' ', head) if len(norm(head).split()) <= 5 else ' '} {inside}"
    for m in reversed(told):
        raw = f"{raw[:m.start()]} {text(m)} {raw[m.end():]}"
    return _PAREN.sub(" ", raw)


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
    if m and not (_TOLD_IN | {"و" + x for x in _TOLD_IN}) & set(norm(raw[:m.end()]).split()):      # («عن ابن عباس [رضي الله عنهما]», «[حدثنا] أحمد»: the isnad, no title)
        quoted = m.group(2).strip()
        raw = raw[m.end():]
    raw = _brackets(raw)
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


_t = lambda x: tuple(norm(x).split())
# an Imam's name as a text writes it before «عليه السلام» -> the Imams it may mean
_HEAD_IMAMS = {_t(k): v.split() for k, v in {
    "أبي عبد الله": "sadiq husayn", "أبي جعفر": "baqir jawad", "أبي الحسن": "kazim rida hadi", "أبي إبراهيم": "kazim", "أبي محمد": "askari", "علي بن الحسين": "sajjad",
    "الحسين بن علي": "husayn", "الحسن بن علي": "hasan askari", "جعفر بن محمد": "sadiq", "محمد بن علي": "baqir jawad", "موسى بن جعفر": "kazim", "علي بن موسى": "rida",
    "علي بن محمد": "hadi", "علي بن أبي طالب": "ali", "علي": "ali", "عليا": "ali", "الحسين": "husayn", "الحسن": "hasan", "العبد الصالح": "kazim", "الصادق": "sadiq", "الباقر": "baqir",
    "الرضا": "rida", "الكاظم": "kazim", "العسكري": "askari", "زين العابدين": "sajjad", "السجاد": "sajjad", "أمير المؤمنين": "ali", "الجواد": "jawad", "الهادي": "hadi"}.items()}
_HEAD_MORE = set(norm("الأول الثاني الثالث الأخير الماضي موسى علي بن محمد جعفر الحسن الحسين أبي طالب عبد الله الرضا الصادق الباقر الكاظم الإمام العسكري الهادي الجواد زين العابدين").split())
_HEAD_NOT_BEFORE = set(norm("يا ابن بن بنت مولى ام اخت اخي اخو اخ ولد اصحاب شيعة زمن زمان عهد ايام قبر زيارة خادم غلام حاجب وكيل ال اولاد عم عمة جارية مثل عن من بعد قبل حق فضل فضائل ولاية حب بغض "
                            "غير الا او و").split())
HEAD_WORDS: dict = {}                                      # {words before the Imam: [Noor isnads, … with him in them]} (data/head_imam.json, build/head_imams.py)
IMAMS_OF: dict = {}                                        # {narrator: {Imam: n}}: whom he reports from
if os.path.exists(os.path.join(os.path.dirname(__file__), "data", "head_imam.json")):
    _H = json.load(open(os.path.join(os.path.dirname(__file__), "data", "head_imam.json"), encoding="utf-8"))
    HEAD_WORDS, IMAMS_OF = _H["before"], _H["imams_of"]


_PROPHET_WORDS = {norm(x) for x in ("النبي", "للنبي", "بالنبي", "نبي", "رسول", "لرسول", "برسول")}


def prophet_ends(sanad: str, n: int = 9) -> bool:
    """The isnad ends with the Prophet («عن سعد عن النبي صلى الله عليه وآله»): an Imam in the text's first words is then spoken to or about."""
    t = norm(sanad or "").split()[-n:]
    return any(x in _PROPHET_WORDS and (x[-4:] != norm("رسول") or t[k + 1:k + 2] == [norm("الله")]) and (not k or t[k - 1] not in ("بن", "ابن", "بنت", "مولی", "یا")) for k, x in enumerate(t))


def head_imam(matn: str, n: int = 14, every: bool = False) -> Optional[dict]:
    """The Imam a Shia text names in its first words though nobody asks or hears him in so many words («كنت مع أبي عبد الله عليه السلام فأتي برطب», «قال لي الصادق»,
    «إن رجلا سأل أبا جعفر»): {name, term, imams, before, share}, or None. Noor's readers count him as the isnad's last man (24,303 of 26,107); which words before him do not
    («من زار», «لما قتل», «النبي لـ») is measured there (``HEAD_WORDS``): ``share`` is that measure, and below 0.7 he is not given (``every``: all, for the measuring)."""
    t = [{"واله": "اله", "وسلم": "اله", "وآله": "اله"}.get(x, x) for x in _first_words(matn, 300)]
    for j in range(min(n, len(t))):
        w = t[j]
        opts = [(w, "")]
        if w[:2] == "لل" and len(w) > 4:
            opts.append(("ال" + w[2:], "ل"))
        elif w[:1] in ("ل", "ب") and len(w) > 3:
            opts.append((w[1:], w[0]))
        for x, pre in opts:
            u = [x] + t[j + 1:j + 10]
            v = [{"ابا": "ابی", "ابو": "ابی"}.get(y, y) for y in u]
            k = max((len(p) for p in _HEAD_IMAMS if tuple(v[:len(p)]) == p), default=0)
            if not k or (x == "علی" and k == 1 and u[1:2] and u[1] not in IMAM_HON):         # («دخلت علی أبي جعفر»: the preposition)
                continue
            who = _HEAD_IMAMS[tuple(v[:k])]
            while k < len(u) and u[k] in _HEAD_MORE:
                k += 1
            if not (k < len(u) and u[k] in IMAM_HON):
                continue
            for p, i in _HEAD_IMAMS.items():                                    # «أبي الحسن موسى بن جعفر»: the fuller name says who
                if len(i) < len(who) and p not in (("الحسن",), ("الحسین",), ("علی",)) and any(tuple(v[a:a + len(p)]) == p for a in range(1, k)):
                    who = i
            if not pre and j and t[j - 1] in _HEAD_NOT_BEFORE:
                return None
            if not every and prophet_ends(" ".join(t[:j]), n):                  # («قال رسول الله لعلي», «كنا عند النبي إذ أقبل علي»)
                return None
            b = t[max(0, j - 2):j] + ([pre + "-"] if pre else [])
            keys = [" ".join(b[-m:]) for m in (3, 2, 1) if m <= len(b)] or ["^"]
            seen = next((HEAD_WORDS[q] for q in keys if q in HEAD_WORDS), None)
            share = seen[1] / seen[0] if seen else 0.8                          # (words Noor's isnads do not have, or fewer than four times)
            if not every and share < 0.7:
                return None
            return dict(name=" ".join(u[:k]), term=(t[j - 1] if j and not pre else pre) or None, imams=who, before=keys, share=round(share, 3), measured=bool(seen))
    return None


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


# ---------------------------------------------------------------------------
# a record without an isnad column that names its source itself («وفي المناقب: وقال الحسين عليه السلام …», «عن نافع قلت لابن عمر …»)
# ---------------------------------------------------------------------------
_HEAD_LEAD = {norm(x) for x in _DATA["head_lead"]}
_HEAD_NOT = {norm(x) for x in _DATA["head_not"]}        # alone no name
_HEAD_NOT1 = {norm(x) for x in _DATA["head_not_first"]}
_HEAD_PROPHETS = {norm(x) for x in _DATA["head_prophets"]}
_COLON = "ززز"                                          # stands for «:» in the words
_HEAD_FROM = {"عن", "روی", "رواه", "رواها", "رواهما", "حدیث"}
_HEAD_ASK = {"سال", "ساله", "سالت", "وساله"}


def head_source(sanad: str, matn: str, known, written=None) -> List[dict]:
    """The narrators a record without any names in its first words: [{name, term, imam}].

    Read are, after a number, a siglum or words like «وفيه أيضا»: «عن A (عن B …)», «حديث A», «روى A»; «قال / قالت A:» (the colon is needed: else a
    talk may begin); «سأل(ه) A»; an Imam with his honorific after «قال / كان / سئل», or as the very first word. ``known(name)`` must hold for every name,
    ``written(name)`` for one honoured «عليه السلام». «عن أبيه» inside a chain is kept (rel=True).
    Never the Prophet, an earlier prophet, or somebody met later in the text."""
    raw = _OPEN_TAGS.sub(" ", f"{sanad or ''} {(matn or '')[:600]}")[:600]
    raw = re.sub(r"\[[^\]]{0,40}\]", " ", raw)
    raw = re.sub(r"[()\[\]\-–«»\"]", " ", raw).replace(":", f" {_COLON} ")
    t = [x for x in norm(raw).split() if not x.isdigit()][:60]
    i = 0
    while i < min(6, len(t)) and (t[i] in _HEAD_LEAD or t[i] == _COLON or len(t[i]) == 1):
        i += 1

    def name_at(j):
        """(name, its honorific, the place after it): the longest known name that begins at ``j``."""
        for e in range(min(len(t), j + 9), j, -1):
            n = t[j:e]
            s = " ".join(n)
            if any(x == _COLON or x in HONORIFIC for x in n) or s in _HEAD_NOT or n[0] in _HEAD_NOT1 or _starts_with(n, PROPHET):
                continue
            h, k = None, e
            if e < len(t) and t[e] in HONORIFIC and not (t[e] == "سلام" and t[e + 1:e + 2] != ["الله"]):
                h = "prophet" if t[e] in PROPHET_HON else "imam" if t[e] in IMAM_HON else "blessing"
            if s in RELATIVES or is_anon(s) or not_a_name(s) or not (known(s) or h == "imam" and written and written(s)):
                continue
            while k < len(t) and t[k] in HONORIFIC:
                k += 1
            if h == "prophet" or (h == "imam" and s in _HEAD_PROPHETS):
                return None
            return s, h, k
        return None

    def told(j, last):
        """The Imam the last man asked or heard, in the words after him."""
        o = opening(" ".join(x for x in t[j:] if x != _COLON), known) if not last["imam"] else None
        return [o] if o and o["imam"] else []

    if i >= len(t):
        return []
    if t[i] in ("عنه", "وعنه") and t[i + 1:i + 2] == ["عن"]:     # the first man is the last record's; the others stand here
        i += 1
    w = t[i]
    v = w[1:] if w[:1] in ("و", "ف") and w[1:] in _HEAD_FROM | _HEAD_ASK | {"قال", "قالت", "کان", "سیل"} else w
    if v in _HEAD_FROM:
        j = i + 1
        if v != "عن" and t[j:j + 1] == ["عن"]:
            j += 1
        out = []
        while len(out) < 12:
            g = name_at(j)
            if not g:
                if t[j:j + 1] and t[j] in RELATIVES and t[j] != "عنه" and t[j + 1:j + 2] and (t[j + 1] in ("عن", "قال", "علیه") or t[j + 1] in _MORE_VERBS):
                    out.append(dict(name=t[j], term="عن", imam=False, rel=True))
                    j += 1
                    if t[j] == "عن" or t[j] in _MORE_VERBS:
                        j += 1
                        continue
                break
            out.append(dict(name=g[0], term="عن" if v != "حدیث" else "حدیث", imam=g[1] == "imam"))
            j = g[2]
            while j < len(t) and t[j] in ("قال", "قالت", "انه", "انها", _COLON):
                j += 1
            if j < len(t) and (t[j] == "عن" and t[j - 1] not in ("قال", "قالت", _COLON) or t[j] in _MORE_VERBS):
                j += 1
                continue
            out += told(j, out[-1])
            break
        while out and out[0].get("rel"):                # «وعنه عن أبيه»: whose father, only the record before says
            out.pop(0)
        return out
    if v in ("قال", "قالت", "کان", "سیل") or v in _HEAD_ASK:
        g = name_at(i + 1)
        if not g:
            return []
        if v in ("کان", "سیل") and g[1] != "imam":
            return []
        if v in ("قال", "قالت") and g[1] != "imam" and t[g[2]:g[2] + 1] != [_COLON]:
            return []
        if v in _HEAD_ASK and g[1] == "imam":           # «سألت أبا عبد الله عليه السلام»: opening() reads it
            return []
        out = [dict(name=g[0], term=v, imam=g[1] == "imam")]
        if v in _HEAD_ASK:                              # «سأل محمد بن مسلم أبا جعفر عليه السلام»
            h = name_at(g[2])
            return out + ([dict(name=h[0], term="سال", imam=True)] if h and h[1] == "imam" else [])
        j = g[2]
        while j < len(t) and t[j] in ("قال", "قالت", _COLON):
            j += 1
        return out + told(j, out[-1])
    g = name_at(i)
    if g and g[1] == "imam" and t[g[2]:g[2] + 1] == [_COLON]:
        return [dict(name=g[0], term="", imam=True)]
    return []


_JOIN = {norm(x) for x in ("عن", "حدثنا", "حدثني", "حدثه", "حدثهم", "أخبرنا", "أخبرني", "أخبره", "أنبأنا", "سمعت", "سمع", "سألت", "سأل", "سألته", "يروي", "يحدث", "روى", "نا", "أنا", "ثنا")}
_FOUND_NOT = {norm(x) for x in ("الأنصار", "المهاجرون", "أصحابنا", "أصحابه", "الناس", "القوم", "اليهود", "النصارى", "قريش", "أباه", "أبوه", "أخاه", "جده", "الأصحاب", "العلماء",
                                    "المفسرون", "الملائكة", "إبليس", "جبريل", "جبرئيل", "جبرائيل", "غلام", "أعرابي",
                                    "الترمذي", "البخاري", "الطبراني", "النسائي", "أبو داود", "أبي داود", "ابن ماجه", "ابن ماجة", "البيهقي", "الحاكم", "الدارقطني", "البزار", "الديلمي",
                                    "عيسى ابن مريم", "موسى ابن عمران", "ابن آدم")}
_TOLD = {norm(x) for x in ("قال", "قالت", "يقول", "تقول")}
_LED = _JOIN | _TOLD | {norm(x) for x in ("حديث", "رواية", "روت", "رواه", "رواها", "ذكر", "ذكره", "قول", "كلام", "سئل", "سئلت", "سأله", "سألته", "يسأل", "نا", "ثنا", "أنبأني", "حدثتني",
                                         "حدثتنا", "أخبرتني", "أخبرتنا", "أسند", "بإسناده", "حكى", "نقل", "كتب", "سألنا", "سمعنا")}
_TO_WORDS = {norm(x) for x in ("لا", "لو", "لما", "لم", "لن", "ليس", "ليست", "لأن", "لقد", "لكل", "لكن", "لعن", "لعل", "ليلة", "له", "لي", "لنا", "لولا", "ليت", "لئن")}


_ABOUT = {norm(x) for x in ("مني", "منى", "مع", "خير", "بضعة", "مضغة", "سيدة", "سيد", "سيدا", "ولي", "وصيي", "أخي", "باب", "قسيم", "أفضل", "أحب", "أول", "أقضاكم", "أقضانا", "إمام", "مولى", "مولاكم",
                            "حجة", "وشيعته", "وذريته", "وفاطمة", "والحسن", "والحسين", "وليكم", "خليفتي", "وصي", "وارثي", "عيبة", "راية", "يعسوب", "حبيبي", "ابني", "ابنتي", "سيدي")}


def _led(t: List[str], j: int, e: int, imam: bool, colon: bool = False, index: bool = True, quoted: bool = False) -> bool:
    """Whether the words around ``t[j:e]`` make him the one who reports, not a man of the story («جاء عمر إلى النبي», «قالت فاطمة لأسماء»)."""
    lead = t[:j]
    if not any(len(x) > 1 and x not in _HEAD_LEAD for x in lead):   # the record begins with him («جابر إذا وضع الطعام …»)
        if imam or " ".join(t[j:e]) in IMAM_LAQAB | {"المهدی", "القایم", "الحجه"}:                  # «الصادق عليه السلام: الحزم …», not «المهدي طاووس أهل الجنة»
            return colon or any(x in _TOLD for x in t[e:e + 4])
        rest = [x for x in t[e:e + 6] if x not in HONORIFIC and x not in ("الله", "عنه", "عنها", "عنهما")]
        if colon or rest[:1] and rest[0] in _TOLD:
            return True
        return index and rest[:1] not in (["هو"], ["کان"], ["کانت"], []) and not (rest[0][:1] == "و" and len(rest[0]) > 3)
    w = lead[-1]
    v = w[1:] if w[:1] in ("و", "ف") and w[1:] in _LED | {"ان"} else w
    k = e
    while k < len(t) and (t[k] in HONORIFIC or t[k] in ("السلام", "الله", "عنه", "عنها", "عنهما")):
        k += 1
    after = t[k] if k < len(t) else ""
    before = [x for x in lead[:-1] if len(x) > 1 and x not in _HEAD_LEAD and x not in HONORIFIC]
    if v in ("الی", "ل") and any(x.endswith(("کتب", "کتبت", "باسناده", "باسناد", "بالاسناد")) for x in lead[-5:]):   # who is written to answers; «بإسناده إلى الرضا»
        return imam or v == "الی" and "اسناد" in " ".join(lead[-5:])
    if v == "ان":                                               # «أن عمر قال: وافقت ربي»
        z = t[k + 1] if k + 1 < len(t) else ""
        return len(before) <= 1 and after in _TOLD | {"اخبره", "حدثه", "اخبرهم", "حدثهم"} and not (z == "الی" or z[:1] == "ل" and len(z) > 2 and z not in _TO_WORDS)
    if v == "کلام" and not imam:
        return False
    if after in _ABOUT or quoted and v in _TOLD and not imam:   # «قال: علي مني وأنا من علي»: who is spoken about
        return False
    if v == "عن" and any(x.lstrip("وف").startswith(("سیل", "سال", "یسال", "تسال", "سوال")) for x in lead[-7:-1]) and not any(
            x in _TOLD or x == "عن" for x in lead[-6:-1]):       # «سئل عليه السلام عن محمد بن عبد الله»: who is asked about
        return False
    if t[j:e] == ["علی"] and not imam and v in ("کتب", "یقول", "تقول", "قلت"):    # «من تقول عليَّ ما لم أقل»
        return False
    if v not in _LED or v == "انا":                             # «أنا عبد الله وأخو رسول الله»
        return False
    if v in ("سال", "ساله", "کتب") and _starts_with(t[k:k + 4], PROPHET):    # «سأل عمر رسول الله»: in the story
        return False
    if not imam and len(before) > 3 and v in _TOLD | {"رواه", "رواها", "ذکر", "ذکره", "نقل", "حکی"}:    # late in the text: a commentator, or a man of the story
        return False
    return imam or v not in _TOLD or not (after == "الی" or after[:1] == "ل" and len(after) > 2 and after not in _TO_WORDS)


def found_chain(text: str, found: List[str], written=None, index: bool = True) -> List[dict]:
    """The names a reader found in ``text`` (any order) as places [{name, term, imam}]: the first of them, and those after it as long as a word of
    transmission («عن», «حدثنا», «سمعت» …) joins each to the one before. Two people of one text are no isnad by themselves («قال ابن عباس … وقال قتادة»),
    so the row ends at the first gap. The first must be led in as one who reports (``_led``); ``written(name)`` must hold for each. ``index``: the book is ordered by companion,
    so a record may open with his name and go on with the report («جابر إذا وضع الطعام فخذوا من حافته»). A name that does not stand in the text word for word, the Prophet and unnamed people are left out."""
    t = [x for x in norm(text).split() if not x.isdigit()]
    c = [x for x in norm(text.split(":")[0]).split() if not x.isdigit()] if ":" in text else []
    colons, n0 = set(), 0                                       # how many words stand before each colon
    for part in text.split(":")[:-1]:
        n0 += sum(not x.isdigit() for x in norm(part).split())
        colons.add(n0)
    spots = []
    for name in found:
        n, h = _strip_honorific(norm(name).split())
        if h == "prophet":
            continue
        s = " ".join(n)
        if not n or s in _HEAD_NOT or s in _HEAD_PROPHETS or s in _FOUND_NOT or n[0] in _HEAD_NOT1 or _starts_with(n, PROPHET) or s in RELATIVES or is_anon(s) or not_a_name(s):
            continue
        j = next((j for j in range(len(t) - len(n) + 1) if t[j:j + len(n)] == n), None)
        if j is not None:
            spots.append((j, j + len(n), s))
    out, end = [], 0
    for j, e, s in sorted(spots, key=lambda x: (x[0], -x[1])):
        if out and j < end:                                     # inside the name before it
            continue
        gap, mid = [x for x in t[end:j] if x not in HONORIFIC], []
        if out:
            if not (len(gap) <= 7 and any(x in _JOIN for x in gap)) or any(x in ("وقال", "وعن", "وروي", "وفي") for x in gap):
                break
            left = []                                           # «عن A عن أبيه عن B»: the unnamed one between them is a place too
            for x in gap + ["عن"]:
                if x in _JOIN or x in _TOLD:
                    if left:
                        mid.append(" ".join(left))
                    left = []
                elif x not in ("انه", "انها", "السلام", "الله", "عنه", "عنها", "عنهما", "تعالی"):
                    left.append(x)
            if any(not (m in RELATIVES or is_anon(m)) for m in mid):
                break
        h = t[e:e + 1]
        if h and h[0] in PROPHET_HON:
            break
        if not out and not _led(t, j, e, bool(h) and h[0] in IMAM_HON, e <= len(c) <= e + 4, index, j in colons) or written and not written(s):
            if out:
                break
            continue
        out += [dict(name=m, term="عن", imam=False, kind="relative" if m in RELATIVES else "anon") for m in mid]
        out.append(dict(name=s, term="عن" if out else (t[j - 1] if j and t[j - 1] in _JOIN else "قال"), imam=bool(h) and h[0] in IMAM_HON))
        end = e
    return out


_BN = {"بن", "ابن", "بنت", "ابنه"}
_LED_WORDS = {norm(x) for x in ("حسن", "صدقة", "عبادة", "غيره", "سعد", "أسد", "بشر", "رجاء", "سلام", "نعيم", "ربيع", "نصر", "فضل", "عطاء", "كثير", "شجاع", "طاهر", "صالح", "ثابت", "واصل", "غالب", "عامر",
                                "حرب", "قيس", "زائدة", "جميل", "سهل", "سهيل", "ليث", "نافعا", "معروف", "مسلم", "مؤمن", "سعيد", "خالد", "أبي", "أمية", "حق", "نور", "رحمة", "هدى", "وفاء", "خير", "أهل", "رجل", "عمرة", "الثقة", "الحكم", "مرة",
                                "بقية", "شيخ", "والدي", "عباد", "بيان", "مطر", "زر", "ذر", "سمي", "محمد", "أحمد", "حبيب", "روح", "سيف", "هدبة", "عبيد", "صاحب", "نوح", "سنان", "الفضل", "العباس",
                                "الحجاج", "وهب", "معن", "ثور", "فهد", "عون", "بحر", "شريك", "عبدة", "قاسم", "منصور", "البراء", "الأسود", "عمارة", "شبابة")}
_ALA = re.compile(r"(?<![\w])([وف]?)على(?![\w])")


def led_names(text: str, known) -> List[str]:
    """The known names in the first words of ``text`` that stand where one who reports stands: at its very beginning, or after a word of transmission.
    What ``found_chain`` is given when no reader has read the text (identify 56: our own finder, without a model)."""
    t = [x for x in norm(text).split() if not x.isdigit()][:70]
    out, j = [], 0
    while j < len(t):
        w = t[j - 1] if j else ""
        v = w[1:] if w[:1] in ("و", "ف") and w[1:] in _LED | {"ان"} else w
        if not (v in _LED or v in ("ان", "الی") or not any(len(x) > 1 and x not in _HEAD_LEAD for x in t[:j])) or t[j] in HONORIFIC:
            j += 1
            continue
        for e in range(min(len(t), j + 9), j, -1):
            n = " ".join(t[j:e])
            if any(x in HONORIFIC or x in _JOIN or x in _TOLD for x in t[j:e]) or e == j + 1 and n in _LED_WORDS and t[e:e + 1] not in (["بن"], ["ابن"]) or not known(n):
                continue
            if t[j][:1] == "ل" and known(" ".join([t[j][1:]] + t[j + 1:e])):       # «قال لعلي بن أبي طالب»: who is spoken to
                break
            while e < len(t) and (t[e] in _BN or t[e - 1] in _BN):                 # the databases know only the beginning of his name
                e += 1
                if t[e - 1] in ("عبد", "ابی", "ابو", "ام") and e < len(t):
                    e += 1
            if t[e - 1] not in _BN:                             # (the text is cut after «أنس بن»)
                out.append(" ".join(t[j:e]))
            j = e - 1
            break
        j += 1
    return out


def plain_ala(text: str) -> str:
    """``text`` without the preposition «على», which reads as the name «علي» once the letters are normalised."""
    return _ALA.sub(r"\1فوق", re.sub("[\u064b-\u0652\u0670]", "", text))
