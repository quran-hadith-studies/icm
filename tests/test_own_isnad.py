"""Isnads that hold the page before the hadith (icm/build/own_isnad.py)."""
import sqlite3

import pytest

from icm.build import chain_narrators as C, own_isnad as O, steps

PAGE = "علي بن إبراهيم عن أبيه عن النوفلي عن أبي عبد الله ع قال لا بأس به الحديث  محمد بن يحيى عن أحمد بن محمد عن ابن فضال"
MUSNAD = "حدثنا عفان، حدثنا همام، عن قتادة، عن أنس أن النبي صلى الله عليه وسلم قال: لا تباغضوا ولا تدابروا ولا تنافسوا وكونوا عباد الله إخوانا. - حدثنا بهز، حدثنا همام، عن قتادة"


def test_mirat():
    assert O.own(O.MIRAT, PAGE) == "محمد بن يحيى عن أحمد بن محمد عن ابن فضال"
    assert O.own(O.MIRAT, "علي بن إبراهيم عن أبيه") is None and O.own("rezwan99999", PAGE) is None
    assert O.own(O.MIRAT, "محمد عن أبي الحديث عبد الله عن أبيه") is None              # a name, not a border
    assert O.own(O.MIRAT, "علي عن أبيه الحديث  محمد عن أحمد الحديث  وبهذا الإسناد") == "محمد عن أحمد وبهذا الإسناد"


def test_a_dash_is_a_border_only_after_a_text_and_before_the_authors_teacher():
    op = {"بهز حدثنا همام": 3}
    assert O.own("rezwan13070", MUSNAD, op) == "حدثنا بهز، حدثنا همام، عن قتادة"
    assert O.own("rezwan13070", MUSNAD, {}) is None
    assert O.own("rezwan13070", "حدثنا يحيى، عن محمد بن يحيى الجمحي - وكان من أهل الشام - عن المخدجي قال", op) is None
    assert O.own("rezwan13070", "حدثنا عفان، حدثنا وهيب ح - حدثنا بهز، حدثنا همام", op) is None


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    monkeypatch.setattr(steps, "out", lambda c, after=None: [])
    c = sqlite3.connect(tmp_path / "db.sqlite")
    c.executescript(C.TABLE + "create table hadith(id text, book text, sanad text);")
    c.executemany("insert into hadith values (?,?,?)", [("1", O.MIRAT, PAGE), ("2", O.MIRAT, "علي عن أبيه"), ("3", "rezwan13070", MUSNAD)] + [("9", "rezwan13070", "حدثنا بهز، حدثنا همام، عن ثابت")] * 3)
    c.executemany("insert into chain_narrator(hrow, aid, i, k, pid) values (?,?,?,?,?)", [(1, "v02:1#t", 1, "علی بن ابراهیم", "noor:3915"), (1, "v02:1#t", 5, "محمد بن یحیی", "noor:0"), (2, "v02:2#t", 1, "علی", "noor:3915"), (3, "v02:3#t", 1, "عفان", "a")])
    c.commit(); c.close()
    out = tmp_path / "out"; out.mkdir()
    s = sqlite3.connect(out / "shard0.sqlite"); s.executescript(C.TABLE)
    s.executemany("insert into chain_narrator(hrow, aid, i, k, pid) values (?,?,?,?,?)", [(1, "v02:1#t", 1, "محمد بن یحیی", "noor:5698"), (3, "v02:3#t", 1, "بهز", "b")])
    s.commit(); s.close()
    return str(tmp_path / "db.sqlite"), str(out)


def test_the_chains_are_replaced_and_only_the_text_of_mirat_is_cut(db):
    path, out = db
    n = O.cut(out, path, log=lambda *a: None)
    assert (n["cut"], n["text"], n["old"], n["new"], n["left"]) == (2, 1, 3, 2, 0)
    c = sqlite3.connect(path)
    assert c.execute("select hrow, i, pid from chain_narrator order by 1, 2").fetchall() == [(1, 5, "noor:5698"), (2, 1, "noor:3915"), (3, 1, "b")]
    assert [x for x, in c.execute("select sanad from hadith where rowid in (1,3) order by rowid")] == ["محمد بن يحيى عن أحمد بن محمد عن ابن فضال", MUSNAD]
    assert c.execute("select hrow, sanad from hadith_sanad_before").fetchall() == [(1, PAGE)]


def test_a_name_keeps_its_number():
    row = lambda i, seq, k: (1, "v02:1#t", i, seq, None, "narrator", None, None, None, k) + (None,) * 9
    old = [row(1, 1, "علی"), row(2, 2, "ابیه"), row(3, 3, "الحدیث محمد"), row(4, 4, "احمد"), row(5, 5, "ابیه"), row(60, 6, "ابان")]
    new = [row(1, 1, "محمد"), row(2, 2, "احمد"), row(3, 3, "ابیه"), row(4, 4, "ابان"), row(5, 5, "حریز")]
    got = [(r[2], r[9]) for r in O.numbered(old, new)]
    assert got == [(1, "محمد"), (4, "احمد"), (5, "ابیه"), (60, "ابان"), (6, "حریز")]


def test_a_directory_of_another_run_is_refused(db):
    path, out = db
    s = sqlite3.connect(out + "/shard0.sqlite"); s.execute("insert into chain_narrator(hrow, aid, i) values (2,'v02:2#t',1)"); s.commit(); s.close()
    with pytest.raises(ValueError):
        O.cut(out, path, log=lambda *a: None)
