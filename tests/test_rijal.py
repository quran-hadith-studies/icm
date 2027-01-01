"""Open names a biographical work settles (icm/build/rijal.py)."""
import json
import sqlite3

import pytest

from icm.build import chain_narrators as C, glued, ifta, jawami, lead, missed, picked, rezwan, rijal

DATA = dict(men=["kg:1", "wiki:abc", "kg:7"], persons=[], places={
    "v02:70#t": [[1, "الف", 0, 11, "student+teacher"], [2, "عاصم", 1, 12, "page"], [3, "سفیان", 0, 13, "student+page"]],
    "v02:71#t": [[9, "ب", 1, 14, "student+teacher"], [1, "ا", 2, 15, "page"]], "v02:99#t": [[1, "x", 0, 16, "page"]]})
ROWS = [(1, "v02:70#t", 1, 1, "الف", "kg:9", "auto", "r", .9, "h1"), (1, "v02:70#t", 2, 2, "عاصم", None, "none", "open:ambiguous", .2, "h2"), (1, "v02:70#t", 3, 3, "سفیان", "kg:2", "suggested", "s", .5, None),
        (2, "v02:71#t", 1, 1, "ا", None, "none", "open:x", None, None), (2, "v02:71#t", 2, 2, "ج", "kg:7", "auto", "r", None, None), (2, "v02:71#t", 3, 3, "ب", None, "none", "open:x", None, None)]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    for m in (glued, missed, picked, ifta, jawami, rijal, rezwan, lead):
        monkeypatch.setattr(m, "DATA", str(tmp_path / "no.json"))
    c = sqlite3.connect(tmp_path / "db.sqlite")
    c.executescript(C.TABLE + "create table if not exists chain_narrator_meta(k text primary key, v text); create table hadith(id text); insert into hadith(rowid, id) values (1,'70'),(2,'71');")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, score, how, role) values (?,?,?,?,?,?,?,?,?,?,'narrator')", ROWS)
    c.commit(); c.close()
    return str(tmp_path / "db.sqlite")


def _rows(db, cols="pid, tier, rule"):
    return {r[:2]: r[2:] for r in sqlite3.connect(db).execute(f"select hrow, i, {cols} from chain_narrator order by 1, 2")}


def test_only_open_names_are_filled_and_only_as_a_suggestion(db):
    assert rijal.run(db, DATA, log=lambda *a: None) == dict(filled=2, answered=2, gone=1, beside=1)
    got = _rows(db)
    assert got[1, 1] == ("kg:9", "auto", "r") and got[1, 3] == ("kg:2", "suggested", "s")                  # sure or suggested before: not touched
    assert got[1, 2] == ("wiki:abc", "suggested", "rijal")
    assert got[2, 3] == ("wiki:abc", "suggested", "rijal")                                                 # the place has another number now, the name stands there once
    assert got[2, 1] == (None, "none", "open:x")                                                           # he is the neighbour: no man twice in a row


def test_it_can_be_taken_out_again(db):
    cols = "pid, tier, rule, score, how"
    before = _rows(db, cols)
    rijal.run(db, DATA, log=lambda *a: None)
    once = _rows(db, cols)
    rijal.run(db, DATA, log=lambda *a: None)
    assert _rows(db, cols) == once
    rijal.run(db, {}, log=lambda *a: None)
    assert _rows(db, cols) == before


def test_the_steps_before_leave_it_in_place_and_a_sure_rule_wins(db, tmp_path, monkeypatch):
    path = tmp_path / "rijal.json"; path.write_text(json.dumps(DATA)); monkeypatch.setattr(rijal, "DATA", str(path))
    rijal.run(db, None, log=lambda *a: None)
    mine = lambda: {k: v for k, v in _rows(db).items() if v[2] == "rijal"}
    first = mine()
    ifta.run(db, dict(men=[], places={}), log=lambda *a: None)
    assert mine() == first
    jawami.run(db, dict(men=["kg:5"], places={"v02:70#t": [[2, "عاصم", "fill", 0, None, 1]]}), log=lambda *a: None)
    assert _rows(db)[1, 2] == ("kg:5", "suggested", "jawami")                                              # a source that tags the hadith itself goes before a biography
    jawami.run(db, {}, log=lambda *a: None)
    part = tmp_path / "part"; part.mkdir()
    c = sqlite3.connect(part / "shard0.sqlite"); c.executescript(C.TABLE)
    c.execute("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, role) values (1,'v02:70#t',2,2,'عاصم','kg:5','auto','r','narrator')"); c.commit(); c.close()
    C.merge_part(str(part), db, log=lambda *a: None)
    got = _rows(db)
    assert got[1, 2] == ("kg:5", "auto", "r") and got[2, 3] == ("wiki:abc", "suggested", "rijal")


def test_rezwan_takes_what_the_biography_left_and_stays_behind_it(db, tmp_path, monkeypatch):
    path = tmp_path / "rijal.json"; path.write_text(json.dumps(DATA)); monkeypatch.setattr(rijal, "DATA", str(path))
    alike = tmp_path / "rezwan.json"; alike.write_text(json.dumps(dict(men=["kg:4", "kg:8"], places={"v02:70#t": [[2, "عاصم", 0, 555, "same name, both"]], "v02:71#t": [[1, "ا", 1, 556, "kin, one"]]})))
    monkeypatch.setattr(rezwan, "DATA", str(alike))
    before = _rows(db, "pid, tier, rule, score, how")
    rijal.run(db, None, log=lambda *a: None)
    assert rezwan.run(db, None, log=lambda *a: None) == dict(filled=1, answered=1, gone=0, beside=0)
    got = _rows(db)
    assert got[1, 2] == ("wiki:abc", "suggested", "rijal") and got[2, 1] == ("kg:8", "suggested", "rezwan")
    assert json.loads(_rows(db, "how")[2, 1][0])["entry"] == 556
    for step in (rijal, ifta, jawami):
        step.run(db, {} if step is not rijal else None, log=lambda *a: None)
        assert _rows(db) == got                                                                            # every step before puts them back
    rezwan.run(db, {}, log=lambda *a: None); rijal.run(db, {}, log=lambda *a: None)
    assert _rows(db, "pid, tier, rule, score, how") == before
