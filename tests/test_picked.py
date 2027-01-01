"""The names several men fit, chosen by two readers (icm/build/picked.py)."""
import json
import sqlite3

import pytest

from icm.build import chain_narrators as C, picked

DATA = dict(models=["m", "w"], men=["kg:1", "kg:2", "kg:3"], places={
    "v02:70#t": [[2, "عاصم", [0, 0.9, 0], None], [3, "سفیان", None, [[1, 0.4], [2, 0.2]]], [4, "حماد", [1, 0.8, 0], None]],
    "v02:71#t": [[1, "عاصم", [0, 0.7, 0], None], [9, "یحیی", [2, 0.6, 1], None]], "v02:99#t": [[1, "x", [0, 0.5, 0], None]]})
ROWS = [(1, "v02:70#t", 1, 1, "الف", "kg:9", "auto", "r", None), (1, "v02:70#t", 2, 2, "عاصم", None, "none", "open:ambiguous", "old"), (1, "v02:70#t", 3, 3, "سفیان", None, "none", "open:similar", None),
        (1, "v02:70#t", 4, 4, "حماد", "kg:7", "auto", "r", None), (2, "v02:71#t", 1, 1, "عاصم", None, "none", "open:ambiguous", None), (2, "v02:71#t", 2, 2, "ب", "kg:1", "auto", "r", None),
        (2, "v02:71#t", 5, 5, "یحیی", None, "none", "open:unlisted", None)]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    c = sqlite3.connect(tmp_path / "db.sqlite")
    c.executescript(C.TABLE + "create table if not exists chain_narrator_meta(k text primary key, v text); create table hadith(id text); insert into hadith(rowid, id) values (1,'70'),(2,'71');")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, how, role) values (?,?,?,?,?,?,?,?,?,'narrator')", ROWS)
    c.commit(); c.close()
    return str(tmp_path / "db.sqlite")


def _rows(db):
    return sqlite3.connect(db).execute("select hrow, i, pid, tier, rule from chain_narrator order by 1, 2").fetchall()


def test_only_open_places_take_an_answer(db):
    n = picked.run(db, DATA, log=lambda *a: None)
    assert n == dict(picked=2, maybe=1, answered=1, gone=1, beside=1)                                      # حماد has his man already; hadith 99 is not there; kg:1 stands beside the second عاصم
    got = {r[:2]: r[2:] for r in _rows(db)}
    assert got[1, 2] == ("kg:1", "suggested", "picked") and got[1, 4] == ("kg:7", "auto", "r")
    assert got[2, 5] == ("kg:3", "suggested", "picked")                                                    # his place had number 9: the same name stands there once
    assert [json.loads(x)["model"] for x, in sqlite3.connect(db).execute("select how from chain_narrator where rule='picked' order by hrow")] == ["m", "w"]
    assert got[2, 1] == (None, "none", "open:ambiguous") and got[1, 3] == (None, "none", "open:similar")
    assert sqlite3.connect(db).execute("select hrow, i, n, pid, score from chain_narrator_maybe").fetchall() == [(1, 3, 0, "kg:2", 0.4), (1, 3, 1, "kg:3", 0.2)]


def test_it_can_be_taken_out_again(db):
    before = _rows(db)
    picked.run(db, DATA, log=lambda *a: None)
    assert picked.run(db, DATA, log=lambda *a: None)["picked"] == 2                                       # a second run gives the same
    assert picked.run(db, {}, log=lambda *a: None)["picked"] == 0
    assert _rows(db) == before and sqlite3.connect(db).execute("select how from chain_narrator where i=2 and hrow=1").fetchone() == ("old",)


def test_a_rule_wins_over_a_pick(db, tmp_path, monkeypatch):
    path = tmp_path / "picked.json"; path.write_text(json.dumps(DATA)); monkeypatch.setattr(picked, "DATA", str(path))
    picked.run(db, None, log=lambda *a: None)
    part = tmp_path / "part"; part.mkdir()
    c = sqlite3.connect(part / "shard0.sqlite"); c.executescript(C.TABLE)
    c.execute("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, role) values (1,'v02:70#t',2,2,'عاصم','kg:5','suggested','r','narrator')"); c.commit(); c.close()
    C.merge_part(str(part), db, log=lambda *a: None)
    got = {r[:2]: r[2:] for r in _rows(db)}
    assert got[1, 2] == ("kg:5", "suggested", "r") and got[2, 5] == ("kg:3", "suggested", "picked")


def test_the_data_file():
    d = picked.load()
    if d:
        assert len(set(d["men"])) == len(d["men"]) and all(who or maybe for ps in d["places"].values() for _, _, who, maybe in ps)
        assert all(0 <= x[0] < len(d["men"]) and 0 < x[1] <= 1 for ps in d["places"].values() for _, _, who, maybe in ps for x in ([who] if who else []) + (maybe or []))
