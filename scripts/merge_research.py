#!/usr/bin/env python3
"""The R134 master of the «Hadi» research + the later results of external/icm/gpt_steps/*.jsonl -> one master table
for ``python -m icm build gpt-research --tsv <out>``.

  python scripts/merge_research.py --master <HADI_FULL_….tsv> --out <combined.tsv>

The master wins: a place it already has is not touched. A later result is tied to its place by ``export_row`` (the line
of undecided_narrators.tsv) and only when its chain and place, or its written name, agree with that line.

Trust. STRONG sources matched ChatGPT Pro in the tests: ChatGPT Pro (batch_), the Claude high-effort agents (tail_),
GPT-6.2 Astra (astra_). Only they give a person at the middle level (identified, confidence >= 80, not flagged for a
deeper look, the researcher's own database id) or drop a place as wording. Every other source gives at most a
suggestion. A «non_narrator» whose role is a quoted author or a citation is a person, not wording: never dropped, a
suggestion when it has an id. A database id is used only when the record exists and its name agrees with the name the researcher wrote;
without an id, the one candidate of the row whose name is exactly that name (three words or more) is a suggestion.
Two results of the same trust naming different persons give no person.
"""
import argparse
import csv
import glob
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icm import config  # noqa: E402

csv.field_size_limit(10 ** 9)
EXT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "external", "icm")
ID = re.compile(r"(?:noor|kg):\d+|wiki:[0-9a-f]{12}")
FILE = re.compile(r"^(batch|tail|astra|chatmed|pplx|gemini|instant|cursor|infinall|deepseek)_\d+\.jsonl$")
STRONG = {"batch", "tail", "astra"}
NO_LINK = {"deepseek"}                      # measured as no usable filter: the reading is kept, no person from it
COLS = ["chain", "place", "written_name", "decision", "proposed_database_id", "identity_settled", "application_status",
        "occurrence_role", "archive_record_number", "research_record_number", "person_name_ar", "identity_confidence_0_100",
        "finding_id", "finding_scope", "evidence_and_reasoning", "source_urls", "sources_json", "search_queries_json",
        "alternatives_rejected", "remaining_uncertainty", "required_corrections_json",
        "affected_neighbour_corrections_json", "independent_audit", "review_date", "research_batch"]
LINKABLE = {"identified", "provisional", "merge_required"}
PERSON_ROLE = re.compile(r"author|compiler|citation|cited|quoted_source", re.I)     # a «non_narrator» who is still a person


def norm(s) -> str:
    s = re.sub(r"[ً-ٰٟـ]", "", str(s or ""))
    s = s.translate(str.maketrans("أإآٱيىئكةؤ", "اااایییکهو"))
    return " ".join(re.sub(r"[^ء-ۿ ]", " ", s).split())


def words(s) -> set:
    return {w for w in norm(s).split() if w not in ("بن", "ابن", "بنت")}


def text(v) -> str:
    return v if isinstance(v, str) else ("" if v in (None, [], {}) else json.dumps(v, ensure_ascii=False))


def num(v):
    try:
        return int(float(str(v)))
    except ValueError:
        return None


class Persons:
    """id -> the names its database holds."""

    def __init__(self):
        self.kg = sqlite3.connect(f"file:{config.KG_DB}?mode=ro", uri=True)
        self.noor = sqlite3.connect(f"file:{config.NARRATORS_DB}?mode=ro", uri=True)
        self.cache = {}

    def names(self, pid: str):
        if pid not in self.cache:
            db, n = pid.split(":")
            row = None
            if db == "kg":
                row = self.kg.execute("select name, nickname from rawis where id=?", (int(n),)).fetchone()
            elif db == "noor":
                row = self.noor.execute("select name, name_key from ravi where ravi_id=?", (int(n),)).fetchone()
            self.cache[pid] = [x for x in row if x] if row else []
        return self.cache[pid]


def candidates(cell: str) -> dict:
    """The open list's candidates cell -> {id: [name, known-as]}."""
    out = {}
    for part in (cell or "").split(" ¦ "):
        m = ID.match(part.strip())
        if not m:
            continue
        rest = part.strip()[m.end():].strip()
        bits = rest.split(", ")
        names = [bits[0]] + [b[len("known as "):] for b in bits[1:] if b.startswith("known as ")]
        out[m.group(0)] = [re.sub(r"\s*\(fits.*$", "", x) for x in names]
    return out


def agrees(person: str, names: list) -> bool:
    p = words(person)
    return any(p and len(p & words(n)) >= min(2, len(p), len(words(n))) > 0 for n in names)


def link(r: dict, cands: dict, persons: Persons):
    """(person id, "id" | "name") or (None, why)."""
    person = r.get("person_name_ar") or ""
    ids = set(ID.findall(text(r.get("proposed_database_id"))))
    if len(ids) > 1:
        return None, "several ids"
    if ids:
        pid = ids.pop()
        known = cands.get(pid, []) + ([] if pid.startswith("wiki:") else persons.names(pid))
        if pid.startswith("wiki:"):
            return (pid, "id") if pid in cands and agrees(person, known) else (None, "id not confirmed")
        if not persons.names(pid):
            return None, "id not in the database"
        return (pid, "id") if agrees(person, known) else (None, "id's name differs")
    p = norm(person)
    if len(p.split()) >= 3:
        hit = [pid for pid, ns in cands.items() if any(norm(n) == p for n in ns)]
        if len(hit) == 1:
            return hit[0], "name"
    return None, "no id"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--master", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--steps", default=os.path.join(EXT, "gpt_steps"))
    ap.add_argument("--export", default=os.path.join(EXT, "undecided_narrators.tsv"))
    a = ap.parse_args()

    ours = {}
    with open(a.export, encoding="utf-8-sig") as f:
        for n, o in enumerate(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE), 1):
            ours[n] = (o["chain"], o["place"], o["written_name"], o["candidates"])

    st = Counter()
    found = defaultdict(list)                       # export row -> [(source, file, reading)]
    for path in sorted(glob.glob(os.path.join(a.steps, "*.jsonl"))):
        name = os.path.basename(path)
        m = FILE.match(name)
        if not m:
            continue
        for line in open(path, encoding="utf-8"):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                st["unreadable line"] += 1             # a loop may be writing the file right now
                continue
            n = num(r.get("export_row"))
            o = ours.get(n)
            if not o:
                st["no such export row"] += 1
                continue
            same_place = r.get("chain") == o[0] and str(r.get("place")) == o[1]
            x, y = norm(r.get("written_name")), norm(o[2])
            same_name = bool(x) and (x == y or (len(x) >= 8 and y.startswith(x)))
            if not (same_place or same_name):
                st["reading does not fit its row"] += 1
                continue
            found[n].append((m.group(1), name, r))

    persons = Persons()
    rows = []
    have = set()
    with open(a.master, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            have.add((r["chain"], r["place"]))
            rows.append({c: r.get(c, "") for c in COLS})
    st["master rows"] = len(rows)

    for n in sorted(found):
        chain, place, written, cell = ours[n]
        if (chain, place) in have:
            st["already in the master"] += 1
            continue
        cands = candidates(cell)
        got = []
        for src, name, r in found[n]:
            cited = r.get("decision") == "non_narrator" and PERSON_ROLE.search(text(r.get("occurrence_role")))
            pid, how = (None, "source not used for links") if src in NO_LINK else \
                       (link(r, cands, persons) if r.get("decision") in LINKABLE or cited else (None, None))
            got.append((src, name, r, pid, how))
        # the strongest reading speaks for the place: strong source, then one with a person, then the higher confidence
        rank = lambda g: (g[0] in STRONG, g[3] is not None, num(g[2].get("identity_confidence_0_100")) or 0)
        src, name, r, pid, how = max(got, key=rank)
        strong = src in STRONG
        rivals = {g[3] for g in got if g[3] and (g[0] in STRONG) == strong}
        if len(rivals) > 1:
            pid, how = None, "readings disagree"
            st["readings disagree"] += 1
        d = str(r.get("decision") or "").strip()
        conf = num(r.get("identity_confidence_0_100"))
        sure = strong and (conf or 0) >= 80 and not r.get("needs_deeper_review")
        settled, status = "no", ""
        if d == "non_narrator" and PERSON_ROLE.search(text(r.get("occurrence_role"))):
            d, status = ("provisional" if pid else "cited_person"), "a quoted author or citation, not wording"
            st["cited person, suggestion" if pid else "cited person, kept"] += 1
        elif d == "non_narrator":
            if not sure:
                d, status = "non_narrator_unconfirmed", "non_narrator from a source not trusted to drop a place"
            st["wording" if d == "non_narrator" else "wording, not applied"] += 1
        elif pid and d in LINKABLE:
            if d == "identified" and sure and how == "id":
                settled = "yes"
                st["person, middle level"] += 1
            else:
                st["person, suggestion"] += 1
                st[f"suggestion by {how}"] += 1
        else:
            st["kept, no person"] += 1
            if how:
                st[f"  no link: {how}"] += 1
        rows.append(dict(
            chain=chain, place=place, written_name=written, decision=d, proposed_database_id=pid or "",
            identity_settled=settled, application_status=status, occurrence_role=text(r.get("occurrence_role")),
            archive_record_number="", research_record_number=str(n), person_name_ar=text(r.get("person_name_ar")),
            identity_confidence_0_100="" if conf is None else str(conf), finding_id="", finding_scope="",
            evidence_and_reasoning=text(r.get("evidence_and_reasoning") or r.get("evidence")),
            source_urls=text(r.get("source_urls")), sources_json=text(r.get("sources_checked")),
            search_queries_json=text(r.get("search_queries")), alternatives_rejected=text(r.get("alternatives_rejected")),
            remaining_uncertainty=text(r.get("remaining_uncertainty")),
            required_corrections_json=text(r.get("required_corrections")), affected_neighbour_corrections_json="",
            independent_audit=text(r.get("independent_check") or r.get("cross_check")), review_date="",
            research_batch=f"{name}: {r.get('researcher') or src}"))

    with open(a.out, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS, delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    print(json.dumps(dict(st, **{"rows written": len(rows)}), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
