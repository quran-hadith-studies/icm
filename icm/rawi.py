"""The narrator a source states beside its hadith, not in it: Dorar's «الراوي» (hadith.ai ``narrators``, the hub's ``rawi``), for hadiths printed without an isnad (identify 62).

``men(text)`` reads the field: [{name, kind}], one for each man it names. Who he is comes from ``data/stated_names.json`` (``icm.build.stated``): whom the written name
means at the end of the isnads of the non-Shia books. The field is the site's editors' word: the page says so."""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import List, Optional

from . import names, sanad_parse
from .text import norm

HERE = os.path.join(os.path.dirname(__file__), "data", "stated_names.json")
_MARKS = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u0640\u06D6-\u06ED\u200b-\u200f]")
_GLUED = re.compile(r"(?<!\w)([وف]?عبد)(ال(?=[ء-ي]{2})|الل(?=ه))")        # «عبدالله», «عبدالرحمن»
_TAIL = re.compile(r"\s+(?:مولى رسول الله.*|مولى النبي.*|رضي الله عن\w+|رضى الله عن\w+|صلى الله.*)$")
_NOBODY = {norm(x) for x in ("", "غير معروف", "مجهول", "لا يوجد", "بدون راو", "غير محدد", "-")}


def clean(text: Optional[str]) -> str:
    t = _MARKS.sub("", text or "")
    t = re.sub(r"[\[\](){}«»\"*:]", " ", t)
    t = re.sub(r"^[\s\-–.،,]+|[\s\-–.،,]+$", "", re.sub(r"\s+", " ", t))
    t = _GLUED.sub(lambda m: m[1] + " " + m[2], t)
    t = re.sub(r"^عن\s+", "", t)
    return re.sub(r"\s+", " ", _TAIL.sub("", t)).strip()


@lru_cache(1)
def table() -> dict:
    return json.load(open(HERE, encoding="utf-8"))["names"] if os.path.exists(HERE) else {}


def split(t: str) -> List[str]:
    """«أبو هريرة وابن عباس», «عائشة، أم سلمة»: one man each, where every part is a name by itself."""
    whole = names.written_key(t)
    for sep in (r"\s*[،,]\s*و?", r"\s+و\s*(?=[ء-ي]{2})"):
        p = [x.strip() for x in re.split(sep, t) if x.strip()]
        if len(p) > 1 and norm(p[1]) not in {norm("أم المؤمنين"), norm("أم المومنين")} and not names.is_written(whole) and all(names.is_usual(names.written_key(x)) and not sanad_parse.is_anon(x) for x in p):
            return p
    return [re.sub(r"\s*[،,]\s*", " ", t)]


def men(text: Optional[str]) -> List[dict]:
    t = clean(text)
    if norm(t) in _NOBODY or not re.search(r"[ء-ي]{2}", t):
        return []
    if re.search(r"(?<!\w)أو(?!\w)", t):                           # «عائشة أو أبو هريرة»: the source does not know
        return [dict(name=t, kind="anon", id=None)]
    out = []
    for n in split(t):
        out.append(dict(name=n, kind="anon" if sanad_parse.is_anon(n) else "name", id=(table().get(names.written_key(n)) or {}).get("id")))
    return out
