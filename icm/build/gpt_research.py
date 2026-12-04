"""The places of v02's open list (``external/icm/undecided_narrators.tsv``) that a researcher in ChatGPT read one by one, with the
hadith, the book's other editions, the rijal works and parallel copies («Hadi» project; its master table, one row per place).

``python -m icm build gpt-research --tsv <master.tsv>`` writes

- ``icm/data/gpt_research.json``: chain -> {place number (the element's position in the chain, from 0): [written key, use, person, record number]}; the identify stage reads it
  (``identity._gpt_places``). ``use``: ``auto`` (identified, settled, nothing held: the middle level), ``cited`` (the same, but the place
  cites a book's author rather than hearing him: «رواه مسلم», «أحمد في مسنده»; no neighbour pair is counted from it), ``sugg`` (provisional,
  held by the researcher or a place to merge: a suggestion), ``wording`` (no narrator at this place). Only ids, and only the places whose
  chain, place and written name are those of the current list.
- the table ``chain_narrator_research`` in v02's ``hadith.sqlite``: every row of the master that is a place of the current list, with the
  researcher's decision, person, evidence, sources and searches (the build of the table does not touch it; run this again after a new
  master).
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import time
from collections import Counter
from typing import Optional, Tuple

from .. import config

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "gpt_research.json")
EXPORT = os.path.join(os.path.dirname(HERE), "external", "icm", "undecided_narrators.tsv")

WORDING = {"non_narrator", "not_a_person", "non_person_editorial_expression", "narrative_speaker_not_isnad_narrator"}
UNSURE = {"identified", "provisional", "merge_required", "probable_identity", "provisional_identity", "probable_identity_requires_confirmation"}
HELD = re.compile(r"held|hold|not_applied|unconfirmed|pending|conditional|withdraw", re.I)
CITED = re.compile(r"compiler|citation|attribution|bibliograph|cited|heading|narrative_subject|source_voice|^quoted_(source_)?author$", re.I)
ID = re.compile(r"(?:noor|kg):\d+|wiki:[0-9a-f]{12}")

TABLE = """create table chain_narrator_research(
  aid text, i integer, k text, rec integer, decision text, use text, pid text, person text, conf integer, role text, settled text,
  status text, finding text, scope text, evidence text, urls text, sources text, queries text, alternatives text, uncertainty text,
  corrections text, neighbour_corrections text, audit text, date text, batch text, primary key (aid, i))"""


def use_of(r: dict) -> Tuple[Optional[str], Optional[str]]:
    """(use, person) of one master row: see the module's doc. A row naming two persons gives nothing."""
    d = r["decision"].strip()
    if d in WORDING:
        return "wording", None
    ids = set(ID.findall(r["proposed_database_id"] or ""))
    if len(ids) != 1:
        return None, None
    pid = ids.pop()
    if d == "identified" and r["identity_settled"] == "yes" and not HELD.search(r["application_status"] or ""):
        return ("cited" if CITED.search(r["occurrence_role"] or "") else "auto"), pid
    if d in UNSURE:
        return "sugg", pid
    return None, None


def _int(s) -> Optional[int]:
    try:
        return int(str(s).strip())
    except ValueError:
        return None


def run(tsv: str, export: str = EXPORT, dst: Optional[str] = None, log=print) -> dict:
    csv.field_size_limit(10 ** 9)
    ours = {}
    with open(export, encoding="utf-8-sig") as f:
        for o in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            ours[(o["chain"], o["place"])] = (o["written_name"], o["written_key"])
    places: dict = {}
    rows, st = [], Counter()
    with open(tsv, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            o = ours.get((r["chain"], r["place"]))
            if not o or o[0] != r["written_name"]:
                st["not a place of the current list"] += 1
                continue
            i = int(r["place"].split(" of ")[0]) - 1
            use, pid = use_of(r)
            st[use or "kept, no person"] += 1
            rec = _int(r.get("archive_record_number")) or _int(r.get("research_record_number"))
            if use:
                places.setdefault(r["chain"], {})[str(i)] = [o[1], use, pid, rec]
            rows.append((r["chain"], i, o[1], rec, r["decision"], use, pid or (ID.findall(r["proposed_database_id"] or "") or [None])[0],
                         r["person_name_ar"], _int(r["identity_confidence_0_100"]), r["occurrence_role"], r["identity_settled"],
                         r["application_status"], r["finding_id"], r["finding_scope"], r["evidence_and_reasoning"], r["source_urls"],
                         r["sources_json"], r["search_queries_json"], r["alternatives_rejected"], r["remaining_uncertainty"],
                         r["required_corrections_json"], r["affected_neighbour_corrections_json"], r["independent_audit"], r["review_date"],
                         r["research_batch"]))
    data = dict(note=__doc__.split("\n\n")[0].replace("\n", " ") + " chain -> {place number (from 0): [written key, use, person, record "
                "number of the master]}; use: auto | cited | sugg | wording.", source=os.path.basename(tsv), made=time.strftime("%Y-%m-%d"),
                places=places)
    with open(OUT, "w", encoding="utf-8") as f:                    # one chain a line
        f.write("{\n" + "".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in data.items() if k != "places")
                + '"places": {\n' + ",\n".join(f"{json.dumps(a)}: {json.dumps(places[a], ensure_ascii=False, separators=(',', ':'))}"
                                                  for a in sorted(places)) + "\n}}\n")
    c = sqlite3.connect(dst or config.V02_DB, timeout=600, isolation_level=None)
    c.execute("begin")
    c.execute("drop table if exists chain_narrator_research")
    c.execute(TABLE)
    c.executemany("insert or replace into chain_narrator_research values (" + ",".join("?" * 25) + ")", rows)
    c.execute("create table if not exists chain_narrator_meta(k text primary key, v text)")
    meta = dict(made=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), source=os.path.basename(tsv), rows=len(rows), uses=dict(st))
    c.execute("insert or replace into chain_narrator_meta values ('research', ?)", (json.dumps(meta, ensure_ascii=False),))
    c.execute("commit")
    c.close()
    log(json.dumps(meta, ensure_ascii=False))
    return meta
