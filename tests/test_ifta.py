"""The men the Ifta's «جامع السنة» tags in the same hadith (icm/build/ifta.py)."""
import json
import sqlite3

import pytest

from icm.build import chain_narrators as C, ifta, picked

DATA = dict(men=["kg:1", "kg:2", "kg:3", "kg:9"], places={
    "v02:70#t": [[1, "الف", "doubt", 1, 3, 4], [2, "عاصم", "fill", 0, None, 9], [3, "سفیان", "same", 1, 1, 5], [4, "حماد", "wrong", 2, 3, 7]],
    "v02:71#t": [[1, "عاصم", "other", 0, 1, 2], [2, "ب", "fill", 0, None, 2], [3, "ج", "fill", 1, None, 2]], "v02:99#t": [[1, "x", "fill", 0, None, 2]]})
ROWS = [(1, "v02:70#t", 1, 1, "الف", "kg:9", "auto", "r", .9, "h1"), (1, "v02:70#t", 2, 2, "عاصم", None, "none", "open:ambiguous", None, None), (1, "v02:70#t", 3, 3, "سفیان", "kg:2", "suggested", "s", .5, None),
        (1, "v02:70#t", 4, 4, "حماد", "kg:9", "exact", None, None, None), (2, "v02:71#t", 1, 1, "عاصم", "kg:3", "suggested", "s", None, None), (2, "v02:71#t", 2, 2, "ب", "kg:7", "auto", "r", None, None),
        (2, "v02:71#t", 3, 3, "ج", None, "none", "open:x", None, None), (2, "v02:71#t", 4, 4, "د", "kg:2", "auto", "r", None, None)]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    monkeypatch.setattr(picked, "DATA", str(tmp_path / "no.json"))
    c = sqlite3.connect(tmp_path / "db.sqlite")
    c.executescript(C.TABLE + "create table if not exists chain_narrator_meta(k text primary key, v text); create table hadith(id text); insert into hadith(rowid, id) values (1,'70'),(2,'71');")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, score, how, role) values (?,?,?,?,?,?,?,?,?,?,'narrator')", ROWS)
    c.commit(); c.close()
    return str(tmp_path / "db.sqlite")


def _rows(db, cols="pid, tier, rule"):
    return {r[:2]: r[2:] for r in sqlite3.connect(db).execute(f"select hrow, i, {cols} from chain_narrator order by 1, 2")}


def test_what_each_answer_does(db):
    n = ifta.run(db, DATA, log=lambda *a: None)
    assert n == dict(fill=1, other=1, same=1, wrong=1, doubt=1, added=0, copy_fill=0, copy_other=0, copy_same=0, gone=1, changed=1, beside=1)
    got = _rows(db)
    assert got[1, 1] == ("kg:9", "suggested", "ifta_doubt")                                                # ours stays, no longer sure
    assert got[1, 2] == ("kg:1", "suggested", "ifta") and got[1, 3] == ("kg:2", "auto", "ifta_same") and got[1, 4] == ("kg:3", "suggested", "ifta_other")
    assert got[2, 1] == ("kg:1", "suggested", "ifta")                                                      # we suggest another man now than when the answer was found: it still holds
    assert got[2, 2] == ("kg:7", "auto", "r")                                                              # … but not against one we are sure of since
    assert got[2, 3] == (None, "none", "open:x")                                                           # kg:2 is his neighbour


def test_it_can_be_taken_out_again(db):
    before = _rows(db, "pid, tier, rule, score, how")
    ifta.run(db, DATA, log=lambda *a: None)
    assert ifta.run(db, DATA, log=lambda *a: None)["same"] == 1                                            # a second run gives the same
    ifta.run(db, {}, log=lambda *a: None)
    assert _rows(db, "pid, tier, rule, score, how") == before


def test_a_later_part_finds_the_places_as_the_rules_left_them(db, tmp_path, monkeypatch):
    path = tmp_path / "ifta.json"; path.write_text(json.dumps(DATA)); monkeypatch.setattr(ifta, "DATA", str(path))
    ifta.run(db, None, log=lambda *a: None)
    part = tmp_path / "part"; part.mkdir()
    c = sqlite3.connect(part / "shard0.sqlite"); c.executescript(C.TABLE)
    c.execute("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, role) values (1,'v02:70#t',2,2,'عاصم','kg:5','suggested','r','narrator')"); c.commit(); c.close()
    C.merge_part(str(part), db, log=lambda *a: None)
    got = _rows(db)
    assert got[1, 2] == ("kg:1", "suggested", "ifta") and got[1, 4] == ("kg:3", "suggested", "ifta_other")
    ifta.run(db, {}, log=lambda *a: None)
    assert _rows(db)[1, 2] == ("kg:5", "suggested", "r")                                                   # what the part said is under it


def test_a_man_left_out_gets_a_place_of_his_own(db):
    x = sqlite3.connect(db); x.execute("update chain_narrator set term='و' where hrow=2 and i=2"); x.commit(); x.close()
    before = _rows(db, "pid, tier, rule, score, how, seq")
    D = dict(DATA, men=["kg:1", "kg:2", "kg:3", "kg:9", "kg:20", "kg:21"], added={
        "v02:70#t": [[2, "عاصم", 1, "زید", "زيد", 4, 5, 1], [2, "عاصم", 1, "عمرو", "عمرو", 5, 5, 0], [4, "حماد", -1, "x", "x", 4, 2, 0], [9, "کس", 1, "x", "x", 4, 2, 0], [4, "حماد", 1, "y", "y", 2, 2, 0]],
        "v02:71#t": [[1, "عاصم", 1, "ابی", "ابو", 4, 2, 0]]})
    n = ifta.run(db, D, log=lambda *a: None)
    assert (n["added"], n["beside"]) == (4, 2)                                                             # kg:3 is حماد himself by now
    q = "select i, pid, term from chain_narrator where hrow=1 order by seq"
    assert sqlite3.connect(db).execute(q).fetchall() == [(1, "kg:9", None), (2, "kg:1", None), (1500, "kg:20", "و"), (1501, "kg:21", None), (3, "kg:2", None), (1502, "kg:20", None), (4, "kg:3", None)]
    assert sqlite3.connect(db).execute("select i, kind from chain_narrator where hrow=2 order by seq").fetchall()[:3] == [(1, None), (2, None), (1500, "relative")]      # behind «A و B»
    assert ifta.run(db, D, log=lambda *a: None)["added"] == 4
    ifta.run(db, {}, log=lambda *a: None)
    assert _rows(db, "pid, tier, rule, score, how, seq") == before


def test_the_copies_in_other_books(db):
    before = _rows(db, "pid, tier, rule, score, how")
    D = dict(men=[], places={}, copies=dict(men=["kg:1", "kg:2", "kg:3"], places={
        "v02:70#t": [[2, "عاصم", "copy_fill", 0, None, 1], [3, "سفیان", "copy_same", 1, 1, 2], [4, "حماد", "copy_other", 0, 2, 1]], "v02:71#t": [[1, "عاصم", "copy_other", 0, 2, 1]]}))
    n = ifta.run(db, D, log=lambda *a: None)
    assert (n["copy_fill"], n["copy_same"], n["copy_other"], n["changed"]) == (1, 1, 1, 1)                  # (a sure man is not touched)
    got = _rows(db)
    assert got[1, 2] == ("kg:1", "suggested", "ifta_copy") and got[1, 3] == ("kg:2", "auto", "ifta_copy_same") and got[1, 4][1] == "exact" and got[2, 1] == ("kg:1", "suggested", "ifta_copy")
    ifta.run(db, {}, log=lambda *a: None)
    assert _rows(db, "pid, tier, rule, score, how") == before
