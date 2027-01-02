"""Names glued to the end of the hadith before them (icm/build/glued.py), and the order of the steps (icm/build/steps.py)."""
import json
import sqlite3

import pytest

from icm.build import chain_narrators as C, conventions, glued, ifta, jawami, lead, mended, merged, missed, opener, paths, picked, regained, rezwan, rijal, sourced, steps, wording, written

ROWS = [(1, "v02:70#t", 1, 1, "عياله الحديث علي بن ابراهيم", None, "none", "open:x", .1, None), (1, "v02:70#t", 2, 2, "ابیه", None, "none", "open:y", None, "h"), (1, "v02:70#t", 3, 3, "النوفلي", "noor:1379", "auto", "r", None, None),
        (2, "v02:71#t", 1, 1, "ابو عبد الله", "noor:2107", "auto", "r", None, None), (2, "v02:71#t", 2, 2, "ابیه", "noor:5485", "auto", "father_of_prev", .9, "w"), (2, "v02:71#t", 3, 3, "الاصل احمد", None, "none", "open:z", None, None)]
DATA = dict(men=["noor:3915", "noor:203", "noor:412"], places={"v02:70#t": [[1, "عياله الحديث علي بن ابراهيم", 0, "son", None], [2, "ابیه", 1, "father", None], [3, "النوفلي", 2, "name", None]],
                                                               "v02:71#t": [[2, "ابیه", 1, "wrong", "noor:5485"], [3, "الاصل احمد", 2, "name", None], [9, "x", 0, "name", None]]})
COLS = "pid, tier, rule, score, how"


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


def test_the_son_his_father_and_a_wrong_father(db):
    before = _rows(db, COLS)
    assert glued.run(db, DATA, log=lambda *a: None) == dict(father=1, wrong=1, son=1, name=1, gone=1, changed=1, beside=0)
    got = _rows(db)
    assert got[1, 1] == ("noor:3915", "auto", "glued_father") and got[1, 2] == ("noor:203", "auto", "glued_father") and got[1, 3] == ("noor:1379", "auto", "r")
    assert got[2, 2] == ("noor:203", "auto", "glued_father") and got[2, 3] == ("noor:412", "suggested", "glued")
    glued.run(db, DATA, log=lambda *a: None)
    assert _rows(db) == got
    glued.run(db, {}, log=lambda *a: None)
    assert _rows(db, COLS) == before


def test_a_place_read_otherwise_since_is_left_alone(db):
    c = sqlite3.connect(db); c.execute("update chain_narrator set pid='noor:9' where hrow=2 and i=2"); c.commit(); c.close()
    assert glued.run(db, DATA, log=lambda *a: None)["changed"] == 2
    assert _rows(db)[2, 2] == ("noor:9", "auto", "father_of_prev")


def test_every_later_step_comes_back(db, tmp_path, monkeypatch):
    f = lambda name, d: (tmp_path / name).write_text(json.dumps(d)) and str(tmp_path / name)
    monkeypatch.setattr(glued, "DATA", f("g.json", DATA))
    monkeypatch.setattr(rijal, "DATA", f("r.json", dict(men=["kg:8"], places={"v02:71#t": [[3, "الاصل احمد", 0, 5, "page"]]})))
    assert steps.order() == [glued, ifta, jawami, rijal, rezwan, lead, missed, picked, mended, paths, opener, wording, regained, conventions, merged, sourced, written]
    rijal.run(db, None, log=lambda *a: None)
    assert _rows(db)[2, 3] == ("kg:8", "suggested", "rijal")
    glued.run(db, None, log=lambda *a: None)
    got = _rows(db)
    assert got[2, 3] == ("noor:412", "suggested", "glued")                                                  # the first step goes first
    rijal.run(db, None, log=lambda *a: None)
    assert _rows(db) == got
    part = tmp_path / "part"; part.mkdir()
    c = sqlite3.connect(part / "shard0.sqlite"); c.executescript(C.TABLE)
    c.execute("insert into chain_narrator(hrow, aid, i, seq, k, pid, tier, rule, role) values (2,'v02:71#t',3,3,'الاصل احمد','kg:5','auto','s','narrator')"); c.commit(); c.close()
    C.merge_part(str(part), db, log=lambda *a: None)
    assert _rows(db)[2, 3] == ("kg:5", "auto", "s") and _rows(db)[2, 2] == ("noor:203", "auto", "glued_father")


def test_a_man_no_list_had_gets_a_place_of_his_own(db):
    before = _rows(db, COLS + ", seq")
    d = dict(men=["kg:77"], places={"v02:70#t": [[2, "ابیه", "سمعان", "سمعان", 0, 0, 2], [2, "ابیه", "فلان", "فلان", None, 1, 1], [3, "النوفلي", "س", "النوفلي", None, 0, 1]], "v02:71#t": [[8, "x", "ن", "ن", None, 0, 1]]})
    assert missed.run(db, d, log=lambda *a: None) == dict(known=1, open=1, gone=1, there=1)
    line = [r for r in sqlite3.connect(db).execute("select i, pid, tier, term from chain_narrator where hrow=1 order by seq")]
    assert [r[0] for r in line] == [1, 2, 1700, 1701, 3] and line[2][1:] == ("kg:77", "suggested", None) and line[3][1:] == (None, "none", "و")
    missed.run(db, d, log=lambda *a: None)
    assert len(_rows(db)) == len(before) + 2
    missed.run(db, {}, log=lambda *a: None)
    assert _rows(db, COLS + ", seq") == before


def test_the_data_file():
    d = glued.load()
    if d:
        kinds = {"father", "wrong", "son", "name"}
        assert len(set(d["men"])) == len(d["men"])
        assert all(0 <= who < len(d["men"]) and what in kinds and (had is None) == (what != "wrong") for ps in d["places"].values() for _, _, who, what, had in ps)
