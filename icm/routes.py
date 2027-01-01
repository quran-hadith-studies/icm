"""An isnad that holds several roads («حدثنا أ حدثنا ب ح وحدثنا ج حدثنا ب عن د») is stored as one list of names, in the order of the text: read as one chain it makes ب narrate from ج.
``split`` gives the roads: where a new one begins is read from the words between two names («ح», «وحدثنا»), where it meets the older one from the man both share, from «قالا حدثنا» or from who is known to
narrate from whom. The list itself is not changed (hand data hangs on its numbers); the site's tables (quran: build_hadith_chains) and the checks use the roads."""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import fill
from .text import norm

_N = lambda *x: {fill.akey(norm(y)) for y in x}
_TELL = _N("حدثنا", "حدثني", "أخبرنا", "أخبرني", "أنبأنا", "أنبأني", "ثنا", "نا", "أنا", "أنبأ", "ثناه", "حدثناه", "أخبرناه")
_AND_TELL = {"و" + t for t in _TELL} - _N("ونا", "وأنا")
_BOTH = _N("قالا", "قالوا", "كلاهما", "كلهم", "جميعا", "كليهما", "قالتا", "ثلاثتهم", "أربعتهم", "هؤلاء", "خمستهم")
_SAID = _N("قال")
MARK = fill.akey(norm("ح"))


def _marked(gap: Sequence[str]) -> bool:
    return MARK in gap or any(t[:1] == MARK and t[1:] in _AND_TELL for t in gap)      # («ح», and «حوحدثنا» as some editions print it)


def _begins(gap: Sequence[str]) -> bool:
    """Do the words between two names open a new road?"""
    return _marked(gap) or any(t in _AND_TELL or t == "و" and q + 1 < len(gap) and gap[q + 1] in _TELL for q, t in enumerate(gap))


def places(keys: Sequence[str], names: Sequence[str]) -> List[Optional[Tuple[int, int]]]:
    """Where each name stands in the text, in order; None: not found behind the one before it."""
    at: List[Optional[Tuple[int, int]]] = []
    last = 0
    for s in fill.lay(keys, [fill.words(x) for x in names]):
        ok = s is not None and s[0] >= last
        at.append(s if ok else None)
        last = s[1] if ok else last
    return at


def at_of(keys: Sequence[str], names: Sequence[str], j: int) -> int:
    """The word at which the ``j``-th name stands (0: not found)"""
    p = places(keys, names)[j]
    return p[0] if p else 0


def _glued(keys: Sequence[str], a: int, name: str) -> bool:
    """Is a «و» glued to the name that stands at ``a`` («ومحمد بن رمح»)?"""
    w = fill.words(name)
    return bool(w) and keys[a][:1] == "و" and keys[a] != w[0]


def joined(keys: Sequence[str], names: Sequence[str]) -> List[bool]:
    """Which names stand beside the one before them («يحيى بن يحيى ومحمد بن رمح»): nothing but «و» between the two."""
    at = places(keys, names)
    return [False] + [bool(at[j - 1] and at[j] and (at[j - 1][1] == at[j][0] and _glued(keys, at[j][0], names[j]) or keys[at[j - 1][1]:at[j][0]] == ["و"])) for j in range(1, len(names))]


_TOLD = {fill.akey(norm(y)): norm(y) for y in (
    "حدثنا", "حدثني", "أخبرنا", "أخبرني", "أنبأنا", "أنبأني", "ثنا", "نا", "أنا", "أنبأ", "أرنا", "ثني", "قثنا", "ثناه", "حدثناه", "أخبرناه", "حدثتنا", "حدثتني", "أخبرتنا", "أخبرتني", "حدثه", "أخبره",
    "حدثهم", "أخبرهم", "حدثته", "أخبرته", "حدثاه", "حدثوه", "فحدثني", "فحدثنا", "فأخبرني", "فأخبرنا", "سمع", "سمعت", "سمعنا", "عن", "عمن", "أن")}
_NOT_TOLD = _N("ح", "و", "من")


def told(gap: Sequence[str]) -> Optional[str]:
    """The word that makes the second of two names the first one's source («مسلم بن يسار أن عمر بن الخطاب»), when no «و» and no new road stands between them; None: they may well stand side by side."""
    if not 0 < len(gap) <= 4 or any(t in _NOT_TOLD or t[:1] == "و" for t in gap):
        return None
    return next((_TOLD[t] for t in reversed(gap) if t in _TOLD), None)


def arranged(keys: Sequence[str], names: Sequence[str], who: Sequence[Optional[object]], head: int) -> Optional[List[int]]:
    """The places in the text's order, when the stored list is out of it («… وكيع عن عمر بن ذر ح يحيى بن جعفر وكيع …» with a place put in too early) or holds one man twice where the text
    names him once; None: the list is in order, or the text does not say."""
    n = len(names)
    used: List[Tuple[int, int]] = []
    pos: List[Optional[Tuple[int, int]]] = []
    last, off = 0, False
    for x in names[head:]:
        w = fill.words(x)
        got = None
        for v in (w, w[:2], w[:1] if w and len(w[0]) > 3 else []):       # («حماد بن زيد», written «حماد يعني ابن زيد»: his first words)
            if got or not v or len(v) == len(w) and v is not w:
                continue
            for start in (last, 0):
                p = fill.find(keys, v, start)
                while p is not None and (any(a < p + len(v) and p < b for a, b in used) or v is not w and w[-1] not in keys[p + len(v):p + len(w) + 4]):
                    p = fill.find(keys, v, p + 1)
                if p is not None:
                    got = (p, p + len(v))
                    off |= p < last
                    break
                if v is not w:
                    break                                                 # (a part of a name is looked for where it should stand only)
        pos.append(got)
        if got:
            used.append(got)
            last = max(last, got[1])
    twice = {j for j in range(head, n) if pos[j - head] is None
             and any(names[q] == names[j] or who[j] is not None and who[q] == who[j] for q in range(head, n) if q != j and pos[q - head] is not None)}       # (his words are another place's)
    if not off and not twice:
        return None
    if any(pos[j - head] is None and j not in twice for j in range(head, n)):
        return None                                                     # a name the text writes otherwise: no order to trust
    return list(range(head)) + sorted((j for j in range(head, n) if j not in twice), key=lambda j: pos[j - head])


_PROPHET = _N("النبي", "رسول", "نبي")
_TELLS = (_TELL | _N("قثنا", "أبنا", "ثناه", "نبأنا")) - _N("أنا")              # («أنا»: also "I")
_TOLD_ME = _N("حدثني", "أخبرني", "أنبأني")


def whole(keys: Sequence[str], names: Sequence[str], who: Sequence[Optional[object]], head: int, near: Callable[[object, object], int]) -> List[int]:
    """Where a new hadith with an isnad of its own begins: some records hold several («… عن عمر عن النبي قال إن الميت يعذب … حدثنا أبو خيثمة حدثنا يحيى …», 168200035300). Between two names stand the Prophet,
    his words, and «حدثنا»; and the man behind it is one from whom the compiler (or the first men of the isnads before) is known to narrate, or the words are long."""
    at = places(keys, names)
    out: List[int] = []
    for j in range(head + 1, len(names)):
        a, b = at[j - 1], at[j]
        if a is None or b is None:
            continue
        gap = keys[a[1]:b[0]]
        if len(gap) < 3 or gap[-1] not in _TELLS or _marked(gap[-3:]) or not any(t in _PROPHET for t in gap[:-1]):
            continue
        x, y = who[j - 1], who[j]
        first = y is not None and (y in {who[q] for q in [head] + out} or any(who[h] is not None and near(who[h], y) for h in range(head)))
        said = gap[-2] in _SAID                                         # («صاحب رسول الله قال حدثنا عمار»: the same isnad goes on)
        if first and not (said and len(gap) < 20) and not (gap[-1] in _TOLD_ME and said):
            out.append(j)
        elif y is not None and not said and gap[-1] not in _TOLD_ME and len(gap) >= 15 and not (x is not None and near(x, y) >= 3):
            out.append(j)
    return out


def split(keys: Sequence[str], names: Sequence[str], who: Sequence[Optional[object]], head: int, near: Callable[[object, object], int], beside: Sequence[bool] = ()) -> Optional[List[List[int]]]:
    """``keys``: the text's words (fill.keys_of); ``names`` / ``who``: the chain's places in order, their written names and persons (None: open); the first ``head`` of them are the compiler and the
    authors he quotes; ``near(student, teacher)``: how often the one narrates from the other elsewhere; ``beside``: the place stands beside the one before it («A و B»).
    The roads as lists of place numbers, the text's order, or None: one road, or they cannot be told apart."""
    n = len(names)
    if n - head < 3:
        return None
    new = whole(keys, names, who, head, near)
    if new:                                                             # each isnad read for itself
        out: List[List[int]] = []
        for a, b in zip([head] + new, new + [n]):
            idx = list(range(head)) + list(range(a, b))
            lo = at_of(keys, names, a)
            sub = split(keys[lo:] if lo else keys, [names[q] for q in idx], [who[q] for q in idx], head, near, [q < len(beside) and beside[q] and q != a for q in idx])
            out += [[idx[q] for q in r] for r in sub] if sub else [idx]
        return out
    at = places(keys, names)
    too = _heard_too(keys, at, names, who, head)
    if too is not None:
        return too
    starts = [head]
    for j in range(head + 1, n):
        a = at[j - 1]
        b = at[j]
        if a is None or b is None:
            continue
        gap = keys[a[1]:b[0]]
        if not _begins(gap):
            continue
        x, y = who[j - 1], who[j]
        own = not _marked(gap) and j - 1 > starts[-1] and bool(a[0]) and keys[a[0] - 1] in _SAID       # «قال عبد الله وحدثنا مصعب»: the new road is his
        begins = own and x is not None and who[j - 2] is not None and not near(who[j - 2], x)          # (nobody has him after the man before: he is no link of that road)
        if not begins and x is not None and y is not None and near(x, y) >= 3 and near(x, y) > max((near(who[h], y) for h in range(head) if who[h] is not None), default=0):
            continue                                                    # («سفيان» | «وحدثنا عمرو بن دينار»: the same road goes on; or the new road's first men were not read)
        s = j
        if own:
            s = j - 1
        if s > starts[-1]:
            starts.append(s)
    if len(starts) < 2:
        return None
    segs = [list(range(a, b)) for a, b in zip(starts, starts[1:] + [n])]
    group = list(range(n))                                              # the places beside each other have one number
    for j in range(head + 1, n):
        if j < len(beside) and beside[j] and j not in starts:
            group[j] = group[j - 1]
    roads: List[List[int]] = [[] for _ in segs]
    roads[-1] = segs[-1]
    for q in range(len(segs) - 2, -1, -1):
        seg = segs[q]
        ends = [j for j in seg if group[j] == group[seg[-1]]]
        cont = None
        for r in roads[q + 1:]:                                         # the man both roads share
            t = next((t for t, j in enumerate(r) if any(who[j] is not None and who[j] == who[e] or names[j] == names[e] and names[e] for e in ends)), None)
            if t is not None:
                g = group[r[t]]
                cont = [j for j in r[t:] if group[j] != g]
                break
        if cont is None:
            r = roads[q + 1]
            known = lambda j: max((near(who[e], who[j]) for e in ends if who[e] is not None), default=0) if who[j] is not None else 0
            b = _after_both(keys, at, r, group, known, q == len(segs) - 2)
            if b is None:                                               # (not the new road's first man: he is heard by the compiler)
                b = max((t for t, j in enumerate(r) if group[j] != group[r[0]] and known(j)), key=lambda t: (known(r[t]), -t), default=None)
            if b is None:                                               # roads of one compiler mostly meet at the same distance from him
                far = len({group[j] for j in seg})
                b = next((t for t, j in enumerate(r) if len({group[x] for x in r[:t]}) == far), None)
            if b is None:
                return None
            cont = r[b:]
        roads[q] = seg + cont
    out = []
    for q, r in enumerate(roads):                                       # whom a new road begins from: the compiler, or a man before («حدثني ابن وهب حدثني مالك ح وأخبرني يونس»)
        lead: List[int] = list(range(head))
        if q and who[segs[q][0]] is not None:
            b = who[segs[q][0]]
            again = next((t for t, j in enumerate(out[q - 1]) if t >= head and j < segs[q][0] and who[j] == b), None)
            if again is not None:                                       # («… الشيباني عن عكرمة، قال الشيباني: وحدثني عطاء»: the road forks at him)
                lead = out[q - 1][:again]
            elif not any(who[h] is not None and near(who[h], b) for h in range(head)):
                before = out[q - 1][head:]
                own = [j for j in before if j < segs[q][0]]
                y = next((j for j in reversed(own[:-1]) if who[j] is not None and near(who[j], b) >= 3), None)
                if y is not None:
                    lead = out[q - 1][:out[q - 1].index(y) + 1]
        out.append(lead + r)
    return out


_HEARD_TOO = _N("وسمعته", "سمعته", "وسمعناه")


def _heard_too(keys, at, names, who, head: int) -> Optional[List[List[int]]]:
    """«حدثنا الحكم بن موسى، قال عبد الله: وسمعته أنا من الحكم قال حدثنا ابن عياش»: the son of the author has it from the same man. Two roads, the son's without the author."""
    for j in range(head + 1, len(names) - 1):
        a, b = at[j], at[j + 1]
        if a is None or b is None or b[0] - a[1] > 4 or not any(t in _HEARD_TOO for t in keys[a[1]:b[0]]) or keys[b[0] - 1] != _FROM:
            continue
        x, y = fill.words(names[j - 1]), fill.words(names[j + 1])
        if who[j - 1] is not None and who[j - 1] == who[j + 1] or x[:1] == y[:1] and x:
            rest = list(range(j + 2, len(names)))
            return [list(range(j)) + rest, [j, j + 1] + rest]
    return None


_FROM = fill.akey(norm("من"))


def _after_both(keys, at, r, group, known, inner: bool) -> Optional[int]:
    """Where in the next road the man stands whom «قالا حدثنا», «كلاهما عن» name as the teacher of both roads. ``known(j)``: he is known to have taught this road's last man."""
    found = []
    for t in range(1, len(r)):
        p, j = r[t - 1], r[t]
        if at[j] is None or at[p] is None or at[p][1] > at[j][0]:
            continue
        if any(w in _BOTH for w in keys[max(at[p][0] + 1, at[p][1] - 1):at[j][0]]):          # («سعيد كلاهما عن»: the word was read as the name's last)
            found.append((t, group[p] != p and group[p] == group[r[0]]))     # («وحدثنا أ وب قالا»: said of these two)
    rest = [t for t, own in found if not own]
    best = max(rest, key=lambda t: (known(r[t]), -t), default=None)
    if best is not None and known(r[best]):
        return best
    return (rest[0] if inner else rest[-1]) if rest else None
