#!/usr/bin/env python3
"""The researchers' readings that name a person but give no database id -> an id by the name they wrote.

  python scripts/link_research_names.py --tsv <combined.tsv> --out <combined_linked.tsv>   [--test]

A researcher writes the person's full name in Arabic («أحمد بن عبد الله بن أحمد بن إسحاق … الأصبهاني أبو نعيم»), and most often
without an id. That name is read as identify reads a full written name: ``widefit.lead`` (the one person of both databases it fits
word for word, the chain's own database first), else ``widefit.like`` (the one person it is like, his name, his father and one more
thing of his). (Whether the place's written name also agrees with him told nothing in the test: the researcher often reads a
misspelt name.) Only the first name of the reading counts («قتادة الرهاوي، والد هشام …»), and nothing
when it names two persons («… أو …», «… و …» joined) or none.

What a link gives (``gpt_research.use_of``): a strong fit of a strong researcher's sure reading (ChatGPT Pro of the master and
``batch_``, Claude ``tail_``, Astra; identified, confidence >= 80, not held) is the middle level, as an id the researcher gave
himself; every other link a suggestion. Measured 2026-12-27 on the 25,000 rows with the researcher's own id: a strong lead fits the
same man 94% of the time (most of the rest is the same man's record in the other database), a weak lead 95%, a strong like 90%, a
weak like 80%. ``--test``: the same reading over the rows that do have the researcher's own id, and how often
both agree (no file written).
"""
import argparse
import csv
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icm import widefit  # noqa: E402

csv.field_size_limit(10 ** 9)
EXT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "external", "icm")
ID = re.compile(r"(?:noor|kg):\d+|wiki:[0-9a-f]{12}")
LINKABLE = {"identified", "provisional", "merge_required", "cited_person", "probable_identity", "provisional_identity"}
WEAK_BATCH = re.compile(r"^(pplx|chatmed|gemini|cursor|instant|infinall|deepseek|opencode)_", re.I)   # the master (Hadi, ChatGPT Pro), batch_, tail_, astra_ are strong
HELD = re.compile(r"held|hold|not_applied|unconfirmed|pending|conditional|withdraw", re.I)
SKIPW = {"بن", "ابن", "بنت", "ابو", "ابي", "ابا", "ام", "عبد", "الله", "محمد", "احمد", "علي", "الحسن", "الحسين"}
TWO = re.compile(r"\s(أو|او|ويقال|وقيل|أي|اي|يعني)\s|[؛،;,(\[/]|\s-\s")


def first_name(person: str) -> str:
    p = re.sub(r"[\u064b-\u065f\u0670ـ]", "", person or "").strip()
    p = TWO.split(p)[0].strip()
    return p if len(p.split()) >= 2 else ""


def norm(s) -> set:
    s = re.sub(r"[\u064b-\u065f\u0670ـ]", "", str(s or ""))
    s = s.translate(str.maketrans("أإآٱيىئكةؤی", "ااااييييهوي"))
    return {w for w in re.sub(r"[^ء-ي ]", " ", s).split() if w not in SKIPW and len(w) > 2}


def label_words(pid: str) -> set:
    p = widefit.index()[0].get(pid) or {}
    out = set()
    for t in list(p.get("L") or []) + list(p.get("A") or []) + list(p.get("KU") or []) + [t for f in p.get("F") or [] for t in f]:
        out |= norm(t.replace("_", " "))
    return out | norm(p.get("label"))


def read(person: str, trad: str):
    """(id, how, strong) for a researcher's name, or (None, why, False)."""
    core = first_name(person)
    if not core:
        return None, "no name", False
    top = widefit.lead(core, trad)
    if top:
        return top["id"], "wide_lead", bool(top["strong"])
    got = widefit.like(core)
    if got and got.get("n") == 1 and got.get("id") and (got.get("strong") or got.get("ev", 0) >= 3):
        return got["id"], "wide_like", bool(got.get("strong"))
    if got and got.get("n", 0) > 1:
        return None, "several alike", False
    return None, "nobody fits", False


def agrees(pid: str, written: str, cands: str) -> bool:
    if pid in (cands or ""):
        return True
    return bool(norm(written) & label_words(pid))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", required=True)
    ap.add_argument("--out")
    ap.add_argument("--export", default=os.path.join(EXT, "undecided_narrators.tsv"))
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()

    ours = {}
    with open(a.export, encoding="utf-8-sig") as f:
        for o in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            ours[(o["chain"], o["place"])] = (o["tradition"], o["candidates"], o["written_name"])
    st = Counter()
    with open(a.tsv, encoding="utf-8-sig") as f:
        rd = csv.DictReader(f, delimiter="\t")
        cols, rows = rd.fieldnames, list(rd)
    for r in rows:
        o = ours.get((r["chain"], r["place"]))
        d = r["decision"].strip()
        if not o or d not in LINKABLE:
            continue
        trad = "sunni" if o[0] == "sunni" else "shia"
        ids = set(ID.findall(r["proposed_database_id"] or ""))
        if a.test:
            if len(ids) != 1:
                continue
            pid, how, strong = read(r["person_name_ar"], trad)
            if not pid:
                st[f"test: {how}"] += 1
                continue
            ok = agrees(pid, o[2], o[1])
            st[f"test {how} {'strong' if strong else 'weak'} {'agree-check ok' if ok else 'agree-check fails'}: "
               f"{'same' if pid in ids else 'OTHER'}"] += 1
            continue
        if ids:
            continue
        pid, how, strong = read(r["person_name_ar"], trad)
        if not pid:
            st[f"no link: {how}"] += 1
            continue
        conf = int(re.sub(r"\D", "", r["identity_confidence_0_100"] or "") or 0)
        sure = (d == "identified" and not WEAK_BATCH.search(r["research_batch"] or "") and conf >= 80 and strong
                and not HELD.search(r["application_status"] or ""))
        if d == "cited_person":
            d = r["decision"] = "provisional"
        r["proposed_database_id"] = pid
        r["identity_settled"] = "yes" if sure else "no"
        r["application_status"] = ((r["application_status"] + "; ") if r["application_status"] else "") + \
            f"linked by the researcher's name ({how}{', strong' if strong else ''})"
        st[f"linked {how} {'strong' if strong else 'weak'} -> {'middle level' if sure else 'suggestion'}"] += 1
    if not a.test and a.out:
        with open(a.out, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, cols, delimiter="\t")
            w.writeheader()
            w.writerows(rows)
    print(json.dumps(dict(sorted(st.items())), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
