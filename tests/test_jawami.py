"""The men «جوامع الكلم» numbers in the same text (icm/build/jawami.py)."""
import json
import sqlite3

import pytest

from icm.build import chain_narrators as C, ifta, jawami, picked

DATA = dict(men=["kg:1", "kg:2", "kg:3", "kg:9"], places={
    "v02:70#t": [[1, "الف", "other", 0, 3, 1], [2, "عاصم", "fill", 0, None, 2], [3, "سفیان", "other", 2, 1, 1], [4, "حماد", "other", 0, 3, 1]],
    "v02:71#t": [[1, "ا", "fill", 1, None, 1], [2, "ب", "other", 0, 2, 1]], "v02:99#t": [[1, "x", "fill", 0, None, 1]]},
    added={"v02:71#t": [[2, "ب", 1, "نافع", "نافع", 3, 1, 0]]})
ROWS = [(1, "v02:70#t", 1, 1, "الف", "kg:9", "auto", "r", .9, "h1"), (1, "v02:70#t", 2, 2, "عاصم", None, "none", "open:ambiguous", None, None), (1, "v02:70#t", 3, 3, "سفیان", "kg:2", "suggested", "s", .5, None),
        (1, "v02:70#t", 4, 4, "حماد", "kg:9", "suggested", "ifta", None, '{"src":"ifta","was":[null,"none","open:x",null,null]}'), (2, "v02:71#t", 1, 1, "ا", None, "none", "open:x", None, None),
        (2, "v02:71#t", 2, 2, "ب", "kg:2", "suggested", "s", None, None), (2, "v02:71#t", 3, 3, "ج", "kg:7", "auto", "r", None, None)]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    monkeypatch.setattr(picked, "DATA", str(tmp_path / "no.json"))
    monkeypatch.setattr(ifta, "DATA", str(tmp_path / "no.json"))
    monkeypatch.setattr(jawami, "DATA", str(tmp_path / "no.json"))
    c = sqlite3.connect(tmp_path / "db.sqlite")
    c.executescript(C.TABLE + "create table if not exists chain_narrator_meta(k text primary key, v text); create table hadith(id text); insert into hadith(rowid, id) values (1,'70'),(2,'71');")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, score, how, role) values (?,?,?,?,?,?,?,?,?,?,'narrator')", ROWS)
    c.commit(); c.close()
    return str(tmp_path / "db.sqlite")


def _rows(db, cols="pid, tier, rule"):
    return {r[:2]: r[2:] for r in sqlite3.connect(db).execute(f"select hrow, i, {cols} from chain_narrator order by 1, 2")}


def test_only_open_and_suggested_names_take_an_answer(db):
    n = jawami.run(db, DATA, log=lambda *a: None)
    assert n == dict(fill=1, other=1, added=1, gone=1, changed=3, beside=1)
    got = _rows(db)
    assert got[1, 1] == ("kg:9", "auto", "r")                                                              # sure: never touched
    assert got[1, 2] == ("kg:1", "suggested", "jawami") and got[1, 3] == ("kg:3", "suggested", "jawami")
    assert got[1, 4] == ("kg:9", "suggested", "ifta")                                                      # the Ifta has spoken there
    assert got[2, 1] == (None, "none", "open:x")                                                           # he is the neighbour: no man twice in a row
    assert got[2, 2] == ("kg:2", "suggested", "s")                                                         # judged against another man than the one we have now
    assert got[2, 1600] == ("kg:9", "suggested", "jawami_added")
    assert [r[0] for r in sqlite3.connect(db).execute("select k from chain_narrator where hrow=2 order by seq")] == ["ا", "ب", "نافع", "ج"]


def test_it_can_be_taken_out_again(db):
    before = _rows(db, "pid, tier, rule, score, how, seq")
    jawami.run(db, DATA, log=lambda *a: None)
    once = _rows(db, "pid, tier, rule, score, how, seq")
    jawami.run(db, DATA, log=lambda *a: None)
    assert _rows(db, "pid, tier, rule, score, how, seq") == once                                           # a second run adds nobody twice
    jawami.run(db, {}, log=lambda *a: None)
    assert _rows(db, "pid, tier, rule, score, how, seq") == before


def test_the_ifta_and_a_later_part_leave_it_in_place(db, tmp_path, monkeypatch):
    path = tmp_path / "jawami.json"; path.write_text(json.dumps(DATA)); monkeypatch.setattr(jawami, "DATA", str(path))
    jawami.run(db, None, log=lambda *a: None)
    mine = lambda: {k: v for k, v in _rows(db).items() if v[2].startswith("jawami")}
    first = mine()
    ifta.run(db, dict(men=[], places={}), log=lambda *a: None)
    assert mine() == first
    part = tmp_path / "part"; part.mkdir()
    c = sqlite3.connect(part / "shard0.sqlite"); c.executescript(C.TABLE)
    c.execute("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, role) values (1,'v02:70#t',2,2,'عاصم','kg:5','auto','r','narrator')"); c.commit(); c.close()
    C.merge_part(str(part), db, log=lambda *a: None)
    got = _rows(db)
    assert got[1, 2] == ("kg:5", "auto", "r") and got[1, 3] == ("kg:3", "suggested", "jawami")             # a rule is sure since: the answer lapses
