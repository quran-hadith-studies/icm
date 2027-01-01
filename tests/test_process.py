"""What was done for each hadith and what comes next (icm/build/process.py)."""
import json
import sqlite3

import pytest

from icm.build import process as P

BASE = dict(names=4, open=0, todo=0, unsettled=0, found=[], asked=True, suspicious=False)


@pytest.mark.parametrize("change,want", [
    ({}, ("ready", None)), (dict(asked=False), ("read", "not yet")), (dict(asked=False, suspicious=True), ("read", "suspicious")), (dict(asked=False, names=0), ("read", "no narrator")),
    (dict(asked=False, open=1), ("read", "open name")), (dict(open=1), ("hand", None)), (dict(open=1, fill=1), ("fill", None)), (dict(open=1, fill=1, asked=False), ("read", "open name")), (dict(open=1, unsettled=1), ("web", None)), (dict(open=1, todo=1, unsettled=1), ("open", None)),
    (dict(found=["x"], open=1, todo=1), ("add", None))])
def test_what_comes_next(change, want):
    assert P.next_step(BASE | change) == want


@pytest.fixture
def world(tmp_path, monkeypatch):
    s = sqlite3.connect(tmp_path / "hadith.sqlite")
    s.executescript("create table hadith(id text, book text, sanad text, matn text);"
                    "create table chain_narrator(hrow integer, aid text, i integer, role text, name text, pid text, tier text, rule text, src text, term text, flag text);"
                    "create table chain_narrator_research(aid text, i integer, pid text, date text); create table chain_narrator_meta(k text, v text); insert into chain_narrator_meta values('identify','64');"
                    "insert into chain_narrator_research values('v02:3#t',1,null,'2026-12-01');")
    s.executemany("insert into hadith values(?,?,?,?)", [("1", "a", "حدثنا مالك عن نافع", "قال"), ("2", "b", "حَدثنا مالك عن نافع", "قال"), ("3", "a", "عن زيد", "رأيت ابن عمر"), ("4", "a", "", "الصلاة")])
    s.executemany("insert into chain_narrator values(?,?,?,'narrator',?,?,?,'r','text',null,null)", [(r, f"v02:{r}#t", i, n, p, t) for r, i, n, p, t in
                                                                                             [(1, 1, "مالك", "kg:1", "auto"), (1, 2, "نافع", "kg:2", "exact"), (2, 1, "مالك", "kg:1", "auto"), (2, 2, "نافع", "kg:2", "exact"), (3, 1, "زيد", None, "none")]])
    s.commit()
    monkeypatch.setattr(P.config, "V02_DB", str(tmp_path / "hadith.sqlite"))
    monkeypatch.setattr(P, "HERE", str(tmp_path))
    return str(tmp_path / "process.sqlite")


def test_a_reading_counts_for_the_same_text_and_the_history_stays(world, tmp_path):
    q = lambda s: sqlite3.connect(world).execute(s).fetchall()
    assert P.run(world, log=lambda *a: None) == {("read", "not yet"): 2, ("read", "open name"): 1, ("read", "no narrator"): 1}
    assert q("select id, result from done where step='research'") == [(3, '{"places": 1, "persons": 0}')]
    c = sqlite3.connect(world)
    c.executemany("insert into done values(?,'missing','perplexity','2026-12-30',?)", [(1, "[]"), (3, json.dumps(["ابن عمر"], ensure_ascii=False))]); c.commit(); c.close()
    P.run(world, log=lambda *a: None)
    assert q("select id, next from hadith order by id") == [(1, "ready"), (2, "ready"), (3, "add"), (4, "read")]   # 2 has the text and the names of 1
    s = sqlite3.connect(tmp_path / "hadith.sqlite"); s.execute("insert into chain_narrator values(3,'v02:3#t',2,'narrator','ابن عمر','kg:5','suggested','opening','text','قلت','opening')"); s.commit(); s.close()
    P.run(world, log=lambda *a: None)
    assert q("select next from hadith where id=3") == [("hand",)]                                                   # he is on the list now; زيد is still open
    assert "same text and names as 1" in P.show(2, world) and "ابن عمر" in P.show(3, world)
