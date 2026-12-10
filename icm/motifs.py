"""Motifs: runs of words that several of the tree's texts share, found over the whole matn, whatever the
segmentation into parts. The tree colours them: the same word of the same motif has one colour in every text.

    out = build({wid: matn}, refs={wids that only refer to another text}, cut={wids whose text is truncated})
    out["motifs"]   [{id, hue, texts, words, text}]   id = order of first appearance; hue 0..11, or -1 (a small one)
    out["marks"]    {wid: [[start, end, motif id, hue]]}   character ranges of strip_tags(matn), as ``text.marks`` gives

Words are compared as the search compares them (``similarity.match_key``: و/ف and ال do not count, a conjunction
written apart belongs to the word after it).

1. Every two texts are compared: their runs of equal words, wherever they stand, say which word of one is which
   word of the other. The longest runs are believed first, and a class takes at most one word of each text. So a
   class is one word in one context («الله» of «کتاب الله» and «الله» of «بقدر الله» are two classes), and a passage
   that stands elsewhere in another text is still matched. Runs of formula words («قال رسول الله») or particles
   alone match nothing.
2. Two classes belong to one motif when each is the other's usual neighbour: in two or more texts, in at least
   ``SHARE`` of the texts that have either, and in at least ``KEEP`` of the texts that have both (texts that put them
   apart or in another order say they are two motifs). Up to ``GAP`` other words may stand between them, so one
   witness's variant does not cut a motif in two (its own word stays uncoloured), while a reading several witnesses
   share is a motif of its own with its own colour.
3. In a text, fewer than ``MIN_WORDS`` words of a motif standing together, or formula words only, are left
   uncoloured.

A text that only refers to another («مثله») is coloured but adds no support: its words are the other text's.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from .align import FORMULA
from .similarity import _PARTICLES, conj_groups, group_keys, match_key
from .text import marks, strip_tags, token_offsets, tokens

MIN_TEXTS = 2           # texts that must have a word of a class, and a step from one class to the next
MIN_RUN = 2             # equal words in a row that match one text with another
SHARE = 0.5             # a step inside a motif is taken by at least this share of the texts that have either class
KEEP = 0.8              # ... and by this share of the texts that have both
GAP = 2                 # other words that may stand inside a motif in one text
MIN_WORDS = 2           # fewer coloured words together are not a motif in that text
HUES = 12               # motifs with a colour of their own (the largest); the others share a neutral one

_HONORIFIC = tokens("عز وجل جل جلاله تعالی سبحانه تبارک")       # «الله عز وجل»: a copyist's addition, not a motif
_STOP = frozenset({match_key(t) for t in [*FORMULA, *_HONORIFIC]} | set(_PARTICLES))


def _stop(key: str) -> bool:
    return len(key) <= 2 or key in _STOP


def _words(wid: str, matn: str, cut: bool) -> Tuple[List[str], List[Tuple[int, int]], int]:
    """(keys, token ranges, number of tokens) of a text's words. A truncated text's last word is left out: it may
    be half a word."""
    toks = tokens(matn)
    toks = toks[:len(token_offsets(matn))]
    groups = conj_groups(toks)
    if cut and groups:
        groups = groups[:-1]
    return group_keys(toks, groups, f"{wid} "), groups, len(toks)


def _runs(a: List[str], b: List[str]):
    """The maximal runs of equal words of two texts: (length, start in a, start in b)."""
    at: Dict[str, List[int]] = {}
    for j, k in enumerate(b):
        at.setdefault(k, []).append(j)
    for i, k in enumerate(a):
        for j in at.get(k, ()):
            if i and j and a[i - 1] == b[j - 1]:
                continue                                  # inside a run counted from its start
            n = 1
            while i + n < len(a) and j + n < len(b) and a[i + n] == b[j + n]:
                n += 1
            if n >= MIN_RUN:
                yield n, i, j


class _Sets:
    def __init__(self):
        self.up: dict = {}

    def find(self, x):
        up = self.up
        up.setdefault(x, x)
        while up[x] != x:
            up[x] = up[up[x]]
            x = up[x]
        return x

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.up[max(a, b)] = min(a, b)


def build(texts: Dict[str, str], refs: Iterable[str] = (), cut: Iterable[str] = ()) -> dict:
    refs, cut = set(refs), set(cut)
    texts = {w: strip_tags(t) for w, t in sorted(texts.items()) if t}
    words = {w: _words(w, t, w in cut) for w, t in texts.items()}
    keys = {w: v[0] for w, v in words.items()}

    # 1. classes: "this word in this context"
    names = list(keys)
    found = []
    for x, u in enumerate(names):
        for v in names[x + 1:]:
            a, b = keys[u], keys[v]
            for n, i, j in _runs(a, b):
                if not all(_stop(k) for k in a[i:i + n]):
                    found.append((u in refs or v in refs, -n, abs(i / len(a) - j / len(b)), u, v, i, j))
    slots = _Sets()
    holds: Dict[tuple, set] = {}                          # class -> the texts it has a word of
    for _, n, _, u, v, i, j in sorted(found):             # references last, longer runs first, then the nearer places
        for d in range(-n):
            a, b = slots.find((u, i + d)), slots.find((v, j + d))
            ta, tb = holds.get(a) or {a[0]}, holds.get(b) or {b[0]}
            if a != b and not (ta & tb):                  # never two words of one text in a class
                slots.join(a, b)
                holds[slots.find(a)] = ta | tb
    cls = {}
    for s in list(slots.up):
        c = slots.find(s)
        if len((holds.get(c) or set()) - refs) >= MIN_TEXTS:
            cls[s] = c

    # 2. motifs: classes that are each other's usual neighbour
    have: Dict[tuple, set] = {}
    steps: Dict[tuple, set] = {}
    for w, ks in keys.items():
        if w in refs:
            continue
        row = [(i, cls[(w, i)]) for i in range(len(ks)) if (w, i) in cls]
        for i, c in row:
            have.setdefault(c, set()).add(w)
        for (i, a), (j, b) in zip(row, row[1:]):
            if j - i - 1 <= GAP and a != b:
                steps.setdefault((a, b), set()).add(w)
    after: Dict[tuple, tuple] = {}
    before: Dict[tuple, tuple] = {}
    for (a, b), ws in sorted(steps.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        after.setdefault(a, b)
        before.setdefault(b, a)
    motif = _Sets()
    for a, b in after.items():
        n = len(steps[(a, b)])
        if (before.get(b) == a and n >= MIN_TEXTS and n >= SHARE * len(have[a]) and n >= SHARE * len(have[b])
                and n >= KEEP * len(have[a] & have[b])):
            motif.join(a, b)
    of = {s: motif.find(c) for s, c in cls.items()}

    # 3. keep what stands together in a text
    kept: Dict[tuple, tuple] = {}
    for w, ks in keys.items():
        at: Dict[tuple, List[int]] = {}
        for i in range(len(ks)):
            if (w, i) in of:
                at.setdefault(of[(w, i)], []).append(i)
        for m, idx in at.items():
            run = [idx[0]]
            for i in idx[1:] + [None]:
                if i is not None and i - run[-1] - 1 <= GAP:
                    run.append(i)
                    continue
                if len(run) >= MIN_WORDS and not all(_stop(ks[j]) for j in run):
                    kept.update({(w, j): m for j in run})
                run = [i]
    # a motif must still stand in two texts
    support: Dict[tuple, set] = {}
    for (w, i), m in kept.items():
        if w not in refs:
            support.setdefault(m, set()).add(w)
    kept = {s: m for s, m in kept.items() if len(support.get(m, ())) >= MIN_TEXTS}

    # numbering by place in the texts, colours for the largest
    place: Dict[tuple, list] = {}
    for (w, i), m in kept.items():
        place.setdefault(m, []).append((i / max(1, len(keys[w])), w, i))
    order = sorted(place, key=lambda m: (sum(p[0] for p in place[m]) / len(place[m]), min((p[1], p[2]) for p in place[m])))
    number = {m: n for n, m in enumerate(order)}
    big = set(sorted(order, key=lambda m: (-len(place[m]), number[m]))[:HUES])
    hue = {m: h for h, m in enumerate(m for m in order if m in big)}

    out_marks: Dict[str, list] = {}
    sample: Dict[tuple, Dict[str, list]] = {}
    for w, (ks, groups, n) in words.items():
        lab = [-1] * n
        for i, (a, b) in enumerate(groups):
            m = kept.get((w, i))
            if m is not None:
                lab[a:b] = [number[m]] * (b - a)
                sample.setdefault(m, {}).setdefault(w, []).append((a, b))
        got = marks(texts[w], lab)
        if got:
            out_marks[w] = [[a, b, m, hue.get(order[m], -1)] for a, b, m in got]

    motifs = []
    for m in order:
        per = sample[m]
        w = max(sorted(per), key=lambda x: len(per[x]))          # the fullest wording, to name the motif by
        offs = token_offsets(texts[w])
        a, b = offs[per[w][0][0]][0], offs[per[w][-1][1] - 1][1]
        motifs.append(dict(id=number[m], hue=hue.get(m, -1), texts=len(per), words=len(per[w]), text=" ".join(texts[w][a:b].split())[:200]))
    return dict(motifs=motifs, marks=out_marks)
