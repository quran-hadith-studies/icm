"""Narrators that stand in the text and not in the isnad column (sanad_parse.opening / isnad_in_text), and the partial build's merge."""
import sqlite3

from icm import sanad_parse as sp
from icm.build import chain_narrators as cn

KNOWN = {sp.norm(x) for x in ("سفيان", "عمرو", "جابر بن عبد الله", "سعيد بن جبير", "ابن عمر", "زرارة")}
known = lambda n: sp.norm(n) in KNOWN


def test_the_imam_the_text_opens_with():
    o = sp.opening("سألت أبا عبد الله عليه السلام عن الوضوء", known)
    assert (o["name"], o["imam"]) == (sp.norm("أبا عبد الله"), True)
    assert sp.opening("قلت لأبي جعفر عليه السلام: ما تقول", known)["imam"]
    assert sp.opening("دخلت على أبي الحسن عليه السلام فقال", known)["imam"]
    assert sp.opening("كنت عند زرارة فقال", known) is None              # a story
    assert sp.opening("قلت لزرارة: ما تقول", known) is None             # a talk among narrators
    assert sp.opening("سمعت رسول الله صلى الله عليه وآله يقول", known) is None
    assert sp.opening("سمعت فاختة تصيح", lambda n: True) is None


def test_a_companion_the_text_opens_with_ends_where_the_databases_say():
    assert sp.opening("سألت سعيد بن جبير عن السلم", known)["name"] == sp.norm("سعيد بن جبير")
    assert sp.opening("سألت ابن عمر الزكاة قال", known)["name"] == sp.norm("ابن عمر")


def test_tags_and_footnotes_are_no_part_of_a_name():
    o = sp.opening("سألت <quranic_text>أبا</quranic_text> <footnote>[عبس۳۱]</footnote> جعفر عليه السلام عن", known)
    assert o["name"] == sp.norm("أبا جعفر")


def test_the_isnad_that_goes_on_in_the_text():
    got = sp.isnad_in_text("حدثنا سفيان، عن عمرو، عن جابر بن عبد الله رضي الله عنه قال: كنا", known)
    assert [g["name"] for g in got] == [sp.norm(x) for x in ("سفيان", "عمرو", "جابر بن عبد الله")]
    assert sp.isnad_in_text("وأخبرنا سفيان عن عمرو قال", known) == []     # another isnad of the book
    assert sp.isnad_in_text("عن سفيان قال", known) == []                  # «عن» alone begins a subject as well
    assert len(sp.isnad_in_text("حدثنا سفيان عن فلان الغريب قال", known)) == 1


def row(hrow, aid, i, role, name, tier, pid=None):
    return (hrow, aid, i, i, "text", role, "name", name, name, name, "", pid, tier, None, None, None, None, None, None)


def test_merge_part_adds_and_fills_and_never_overrules(tmp_path):
    db, part = tmp_path / "h.sqlite", tmp_path / "part"
    part.mkdir()
    c, s = sqlite3.connect(db), sqlite3.connect(part / "shard0.sqlite")
    for x in (c, s):
        x.execute(cn.TABLE.strip().rstrip(";"))
    c.execute("create table chain_narrator_meta(k text primary key, v text)")
    put = "insert into chain_narrator values (" + ",".join("?" * 19) + ")"
    c.executemany(put, [row(1, "v02:1#t", 1, "narrator", "a", "auto", "kg:1"), row(1, "v02:1#t", 2, "narrator", "b", "none")])
    s.executemany(put, [row(1, "v02:1#t", 1, "narrator", "a", "auto", "kg:9"), row(1, "v02:1#t", 2, "narrator", "b", "suggested", "kg:2"),
                        row(1, "v02:1#t", 3, "narrator", "c", "auto", "kg:3"),
                        row(2, "v02:2#t", 0, "collector", "x", "exact", "kg:7"), row(2, "v02:2#t", 1, "narrator", "وروي", "frag"),
                        row(3, "v02:3#t", 0, "collector", "x", "exact", "kg:7"), row(3, "v02:3#t", 1, "narrator", "d", "none")])
    c.commit(); s.commit(); c.close(); s.close()
    n = cn.merge_part(str(part), str(db), log=lambda *_: None)
    assert (n["added"], n["filled"], n["kept"], n["bare"]) == (3, 1, 1, 2)
    got = {(r[0], r[1]): r[2] for r in sqlite3.connect(db).execute("select hrow, i, pid from chain_narrator")}
    assert got == {(1, 1): "kg:1", (1, 2): "kg:2", (1, 3): "kg:3", (3, 0): "kg:7", (3, 1): None}
