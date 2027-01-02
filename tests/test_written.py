"""The men who stand in our isnad and whom no list has (icm/build/written.py)."""
import sqlite3

import pytest

from icm.build import chain_narrators as C, written

Q = lambda *a: None


@pytest.fixture
def db(tmp_path):
    p = str(tmp_path / "w.sqlite")
    c = sqlite3.connect(p)
    c.executescript(C.TABLE + "create table hadith(id text, sanad text, matn text)")
    c.execute("insert into hadith(rowid, id, sanad, matn) values (1, '70', 'عن حريز عن زرارة و محمد بن مسلم و أبي بصير عن أبي جعفر عن أبيه', 'نعم')")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, src, name, clean, k, pid, tier, rule, role, kind) values (1,'v02:70#0',?,?,'noor_slots',?,?,?,?,?,?,?,'name')", [
        (0, 0, "مؤلف", "مؤلف", "مولف", "noor:9", "exact", None, "collector"), (1, 1, "حريز", "حريز", "حريز", "noor:1", "exact", None, "narrator"), (2, 2, "زرارة", "زرارة", "زراره", "noor:2", "exact", None, "narrator"),
        (3, 3, "أبي جعفر", "أبي جعفر", "ابي جعفر", "noor:3", "exact", None, "narrator"), (4, 4, "أبيه", "أبيه", "ابيه", "noor:8", "auto", "text_twin", "narrator")])
    c.commit()
    return p


SAY = dict(men=["noor:5", "noor:6", "noor:7"],
           added={"v02:70#0": [[2, "زراره", 1, "محمد بن مسلم", "محمد بن مسلم", 0, 0], [2, "زراره", 1, "أبي بصير", "ابي بصير", -1, 0], [1, "حريز", -1, "حماد", "حماد", 1, 3]]},
           places={"v02:70#0": [[4, "ابيه", "noor:8", 2, 0]]},
           chains={"v02:70#w": [[0, "collector", "name", "مؤلف", "مؤلف", "مولف", None, 1], [1, "narrator", "name", "حريز", "حريز", "حريز", "عن", 2], [2, "narrator", "name", "فلان", "فلان", "فلان", "عن", -1]]})
rows = lambda p: sqlite3.connect(p).execute("select i, pid, term, tier, rule from chain_narrator where aid like '%#0' order by seq").fetchall()


def test_each_man_stands_where_his_name_does(db):
    before = rows(db)
    got = written.run(db, SAY, Q)
    assert (got["added"], got["open"], got["changed"]) == (2, 1, 1)
    want = before[:1] + [(1772, "noor:6", None, "suggested", "written_one")] + before[1:3] + [(1770, "noor:5", "و", "suggested", "written_and"), (1771, None, "و", "none", "written_and"), before[3],
                                                                                            (4, "noor:7", None, "suggested", "written_row")]
    assert rows(db) == want
    written.run(db, SAY, Q)
    assert rows(db) == want                                                 # twice is once
    assert sqlite3.connect(db).execute("select i, pid, tier, rule from chain_narrator where aid='v02:70#w' order by seq").fetchall() == [(0, "noor:6", "exact", "written_chain"), (1, "noor:7", "suggested", "written_chain"), (2, None, "none", "written_chain")]
    assert written.run(db, dict(added={}), Q)["added"] == 0 and rows(db) == before      # and it goes out without a trace
    assert [r[0] for r in sqlite3.connect(db).execute("select seq from chain_narrator order by aid, seq")] == [0, 1, 2, 3, 4]


def test_nothing_where_the_place_is_another_one_since(db):
    say = dict(men=["noor:5", "noor:3"], added={"v02:70#0": [[2, "بكير", 1, "محمد بن مسلم", "محمد بن مسلم", 0, 0], [1, "حريز", 1, "أبي جعفر", "ابي جعفر", 1, 3]]}, places={"v02:70#0": [[4, "ابيه", "noor:4", 0, 0], [3, "ابي جعفر", "noor:3", 0, 0]]})
    before = rows(db)
    got = written.run(db, say, Q)
    assert (got["gone"], got["there"]) == (3, 1) and rows(db) == before      # (another name there; he stands in the chain; another man; a hand tag)
