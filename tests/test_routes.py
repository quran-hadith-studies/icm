"""The roads of an isnad (icm/routes.py, icm/build/roads.py) and the steps mended and paths."""
import sqlite3

import pytest

from icm import fill, routes
from icm.build import chain_narrators as C, ifta, mended, paths, picked, roads, wording


def roads_of(text, names, who=None, near=None, head=0):
    keys = fill.keys_of(text, "")
    near = near or {}
    r = routes.split(keys, names, who or names, head, lambda a, b: near.get((a, b), 0), routes.joined(keys, names))
    return r and [[names[j] for j in x] for x in r]


def test_a_second_road_meets_the_first_at_the_man_both_name():
    assert roads_of("حدثنا روح حدثنا مالك ح وحدثنا إسحاق أخبرني مالك عن نافع", ["روح", "مالك", "اسحاق", "مالك", "نافع"]) == [["روح", "مالك", "نافع"], ["اسحاق", "مالك", "نافع"]]


def test_he_said_and_told_us_opens_his_road():
    got = roads_of("حدثنا روح حدثنا مالك قال عبد الله وحدثنا مصعب حدثني مالك عن زيد", ["روح", "مالك", "عبد الله", "مصعب", "مالك", "زيد"], near={("عبد الله", "مصعب"): 50})
    assert got == [["روح", "مالك", "زيد"], ["عبد الله", "مصعب", "مالك", "زيد"]]


def test_the_authors_son_heard_it_too():
    got = roads_of("حدثنا الحكم بن موسى قال عبد الله وسمعته أنا من الحكم قال حدثنا ابن عياش عن نافع", ["الحكم بن موسي", "عبد الله", "الحكم", "ابن عياش", "نافع"])
    assert got == [["الحكم بن موسي", "ابن عياش", "نافع"], ["عبد الله", "الحكم", "ابن عياش", "نافع"]]


def test_one_road_is_no_road():
    assert roads_of("حدثنا سفيان عن الزهري عن سالم عن أبيه", ["سفيان", "الزهري", "سالم", "ابيه"]) is None


def test_two_men_of_a_story_stand_beside_each_other():
    keys = fill.keys_of("عن سليمان بن يسار قال اختصم علي والزبير", "")
    rows = [("t", 1, "سليمان بن يسار", "a", "عن", "narrator"), ("t", 1500, "علي", "b", None, "narrator"), ("t", 1501, "الزبير", "c", None, "narrator")]
    got, gone = roads.read(keys, rows)
    assert got == [[(("t", 1), 0), (("t", 1500), 1), (("t", 1501), 1)]] and gone == []


def test_the_paths_of_the_ifta_correct_the_reading():
    keys = fill.keys_of("حدثنا زيد عن عمرو عن بكر عن خالد", "")
    rows = [("t", i, n, n, "عن", "narrator") for i, n in enumerate(["زيد", "عمرو", "بكر", "خالد"], 1)]
    assert roads.read(keys, rows) is None
    got, _ = roads.read(keys, rows, [[("t", 1), ("t", 2), ("t", 4)], [("t", 1), ("t", 3), ("t", 4)]])
    assert [[p[1] for p, _ in r] for r in got] == [[1, 2, 4], [1, 3, 4]]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    for m in (picked, mended, paths, ifta):
        monkeypatch.setattr(m, "DATA", str(tmp_path / "no.json"))
    c = sqlite3.connect(tmp_path / "db.sqlite")
    c.executescript(C.TABLE + "create table hadith(id text, sanad text, matn text); insert into hadith(rowid, id, sanad, matn) values (1, '70', 'حدثنا روح حدثنا مالك ح وحدثنا إسحاق أخبرني مالك عن زيد', 'أن عمر سئل');")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, name, k, pid, tier, rule, role) values (1,'v02:70#t',?,?,?,?,?,'auto','r','narrator')",
                  [(1, 1, "روح", "روح", "kg:1"), (2, 2, "مالك", "مالك", "kg:2"), (3, 3, "اسحاق", "اسحاق", "kg:3"), (4, 4, "زيد", "زيد", "kg:4")])
    c.commit()
    c.close()
    return str(tmp_path / "db.sqlite")


Q = lambda *a: None
MORE = dict(men=["kg:2", "kg:5"], added={"v02:70#t": [[3, "اسحاق", 1, "مالك", "مالك", 0, 1, 0, 1], [4, "زيد", 1, "عمر", "عمر", 1, 9, 0]]}, roads={})


def test_the_men_of_the_paths_come_in_and_the_roads_follow(db):
    assert paths.run(db, MORE, Q) == dict(added=2, gone=0, beside=0)
    roads.run(db, MORE, Q, workers=1)
    c = sqlite3.connect(db)
    got = {}
    for n, i in c.execute("select n, i from chain_road order by n, seq"):
        got.setdefault(n, []).append(i)
    assert got == {0: [1, 2, 4, 1551], 1: [3, 1550, 4, 1551]}
    c.close()
    assert paths.run(db, {}, Q)["added"] == 0
    c = sqlite3.connect(db)
    assert [r for r in c.execute("select i, seq from chain_narrator order by seq")] == [(1, 1), (2, 2), (3, 3), (4, 4)]
    assert not c.execute("select 1 from sqlite_master where name='chain_road'").fetchone()                  # (made of the places as they were)


def test_a_man_who_cannot_be_meant_gives_way_and_comes_back(db):
    data = dict(men=["kg:3", "kg:8", "kg:4"], places={"v02:70#t": [[3, "اسحاق", 0, 1, "suggested", "years"], [4, "زيد", 2, None, "none", "years"], [1, "روح", 1, None, "none", "years"]]})
    assert mended.run(db, data, Q) == dict(other=1, open=1, gone=0, changed=1)
    rows = lambda: dict((i, (p, t, r)) for i, p, t, r in sqlite3.connect(db).execute("select i, pid, tier, rule from chain_narrator"))
    assert rows()[3] == ("kg:8", "suggested", "mended") and rows()[4] == (None, "none", "mended") and rows()[1] == ("kg:1", "auto", "r")
    mended.run(db, {}, Q)
    assert rows()[3] == ("kg:3", "auto", "r") and rows()[4] == ("kg:4", "auto", "r")


def test_a_man_told_of_by_the_one_before_him_does_not_stand_beside_him(tmp_path):
    k = lambda x: fill.keys_of(x, "")
    assert routes.told(k("أن")) == "ان" and routes.told(k("يحدث أن")) == "ان" and routes.told(k("قثنا")) == "قثنا"
    assert not any(routes.told(k(x)) for x in ("و", "وعن", "ح وحدثنا", "وحدثنا", "عليه السلام و", ""))
    f = str(tmp_path / "h.sqlite")
    c = sqlite3.connect(f)
    c.execute("create table hadith(id text, sanad text, matn text)")
    c.execute("create table chain_narrator(hrow, aid, i, seq, k, clean, name, term, role, flag, pid, tier)")
    c.execute("insert into hadith values('1', 'حدثنا مالك عن مسلم بن يسار الجهني، أن عمر بن الخطاب وعثمان', '')")
    c.executemany("insert into chain_narrator values(1, 'v02:1#t', ?, ?, ?, null, ?, ?, 'narrator', ?, ?, 'auto')", [
        (1, 1, "مالك", "مالك", "حدثنا", None, "a"), (2, 2, "مسلم بن يسار الجهني", "مسلم بن يسار الجهني", "عن", "par", "b"),
        (548, 3, "عمر بن الخطاب", "عمر بن الخطاب", "و", "par", "c"), (549, 4, "عثمان", "عثمان", "و", "par", "d")])
    c.commit()
    c.close()
    for _ in range(2):
        roads.run(f, data={}, log=lambda *_: None, workers=1)
        assert [r[0] for r in sqlite3.connect(f).execute("select term from chain_narrator order by seq")] == ["حدثنا", "عن", "ان", "و"]


def _words():
    from collections import Counter
    n = Counter({"یجلس": 900, "رکعتی": 50, "الفجر": 800, "حمزه": 1000, "عطا": 1000, "سلیک": 40, "نادر": 2, "ان": 9000, "صفوان": 500, "بن": 9000, "یحیی": 900, "علی": 9000, "الحایط": 80, "العمر": 90, "کی": 80})
    at = Counter({"حمزه": 800, "عطا": 700, "سلیک": 20, "صفوان": 400, "یحیی": 800, "علی": 5000})
    return wording.Words(n, at, Counter({"العمرکی": 9}), Counter())


def test_words_of_the_text_are_no_narrators_and_people_stay():
    w = _words()
    assert w.no_name("يجلس", "یجلس") and w.no_name("ركعتي الفجر", "رکعتی الفجر") and w.no_name("يجلس علي الحائط", "یجلس علی الحائط")
    for x in ("حمزه", "لعطاء", "سليكا", "نادر", "رجلا", "جبرييل", "الطايي", "العمر كي", "يجلس حمزه", "علي", "ابوموسي"):
        assert not w.no_name(x, x), x
    assert not w.no_name("يجلس", "یجلس ان صفوان بن یحیی")                     # (the key is cut short; the man stands in the written piece)


def test_wording_goes_out_of_the_list_and_comes_back(db):
    c = sqlite3.connect(db)
    c.execute("update chain_narrator set pid = null, tier = 'none', rule = 'open:no_candidate' where i = 4")
    c.commit()
    k = c.execute("select k from chain_narrator where i = 4").fetchone()[0]
    c.close()
    data = {"v02:70#t": [[4, k], [1, "روح"]]}
    assert wording.run(db, data, Q) == dict(no_name=1, gone=1)                 # (a man who was found stays)
    row = lambda: sqlite3.connect(db).execute("select tier, rule from chain_narrator where i = 4").fetchone()
    assert row() == ("frag", wording.RULE)
    wording.run(db, {}, Q)
    assert row() == ("none", "open:no_candidate")


def test_a_record_of_several_hadiths_is_several_isnads():
    text = "حدثنا يزيد حدثنا سعيد عن قتادة عن عمر عن النبي قال إن الميت يعذب في قبره ما نيح عليه حدثنا أبو خيثمة حدثنا يحيى عن نافع عن عمر عن النبي قال الميت يعذب ببكاء أهله حدثنا أبو خيثمة حدثنا شعبة عن قتادة"
    names = ["مؤلف", "يزيد", "سعيد", "قتاده", "عمر", "ابو خيثمه", "يحيي", "نافع", "عمر", "ابو خيثمه", "شعبه", "قتاده"]
    near = {("مؤلف", "ابو خيثمه"): 9}
    assert roads_of(text, names, near=near, head=1) == [["مؤلف", "يزيد", "سعيد", "قتاده", "عمر"], ["مؤلف", "ابو خيثمه", "يحيي", "نافع", "عمر"], ["مؤلف", "ابو خيثمه", "شعبه", "قتاده"]]
    same = "حدثنا يزيد حدثنا القرشي صاحب رسول الله قال حدثنا عمار عن سعد"                        # (one isnad: he only is called the Prophet's companion)
    assert roads_of(same, ["مؤلف", "يزيد", "القرشي", "عمار", "سعد"], near={("مؤلف", "عمار"): 5}, head=1) is None


def test_the_man_with_whom_the_text_opens(db):
    from icm.build import opener
    data = dict(men=["kg:77"], added={"v02:70#t": [[4, "زيد", 1, "عمر", "عمر", 0, 9, 0]]})
    assert opener.run(db, data, Q)["added"] == 1
    last = lambda: sqlite3.connect(db).execute("select i, pid, tier, rule from chain_narrator order by seq desc limit 1").fetchone()
    assert last() == (1750, "kg:77", "suggested", "opener")
    opener.run(db, {}, Q)
    assert last()[0] == 4


def test_a_narrator_dropped_as_wording_comes_back(db):
    from icm.build import regained
    c = sqlite3.connect(db)
    i, was = c.execute("select i, name from chain_narrator order by seq desc limit 1").fetchone()
    c.execute("update chain_narrator set name='صلیت الی جنب بن عمر', tier='frag', rule='wording', pid=null where i=?", (i,)); c.commit()
    row = lambda: c.execute("select name, k, pid, tier, rule from chain_narrator where i=?", (i,)).fetchone()
    before = row()
    data = {"ifta_regained": dict(men=["kg:78"], places={"v02:70#t": [[i, "صلیت الی جنب بن عمر", "بن عمر", "ابن عمر", 0, 5]]})}
    assert regained.run(db, data, Q)["named"] == 1
    assert row() == ("بن عمر", "ابن عمر", "kg:78", "suggested", "ifta_regained")
    assert regained.run(db, data, Q)["named"] == 1                       # (once more: the same)
    regained.run(db, {"ifta_regained": {}}, Q)
    assert row() == before


def test_the_copies_of_a_hadith_say_who_a_name_is(db):
    from icm.build import merged
    c = sqlite3.connect(db)
    i, k = c.execute("select i, k from chain_narrator where role='narrator' order by seq desc limit 1").fetchone()
    row = lambda: c.execute("select pid, tier, rule from chain_narrator where i=?", (i,)).fetchone()
    say = lambda ours, who, kind: {"copies": dict(men=[who], places={"v02:70#t": [[i, k, ours, 0, 800, kind]]})}
    c.execute("update chain_narrator set pid='kg:5', tier='auto', rule='ctx3' where i=?", (i,)); c.commit()
    assert merged.run(db, say("kg:5", "kg:78", 1), Q)["other"] == 1      # another man than ours: a suggestion
    assert row() == ("kg:78", "suggested", "merged")
    assert merged.run(db, say("kg:5", "kg:78", 1), Q)["other"] == 1      # (once more: the same)
    assert merged.run(db, say("kg:6", "kg:78", 1), Q)["gone"] == 1       # our rules name someone else since: left alone
    assert row() == ("kg:5", "auto", "ctx3")
    c.execute("update chain_narrator set tier='suggested' where i=?", (i,)); c.commit()
    assert merged.run(db, say("kg:5", "kg:5", 0), Q)["same"] == 1
    assert row() == ("kg:5", "auto", "merged_same")
    c.execute("update chain_narrator set tier='exact', rule=null where i=?", (i,)); c.commit()
    assert merged.run(db, say("kg:5", "kg:78", 1), Q)["gone"] == 1       # a hand tag is never touched


def test_the_copies_add_a_man_and_a_commentary_its_author(db):
    from icm.build import conventions, merged
    c = sqlite3.connect(db)
    rows = lambda: c.execute("select i, pid, tier, rule from chain_narrator order by seq").fetchall()
    before = rows()
    i, k = c.execute("select i, k from chain_narrator where role='narrator' order by seq desc limit 1").fetchone()
    new = {"new": dict(men=["kg:91"], added={"v02:70#t": [[i, k, 1, "امير المومنين", "امير المومنين", 0, 800, 0]]})}
    assert merged.run(db, new, Q)["added"] == 1
    assert rows() == before + [(1800, "kg:91", "suggested", "merged_added")]
    merged.run(db, {}, Q)
    assert rows() == before
    book = "commentary"
    if "book" not in [r[1] for r in c.execute("pragma table_info(hadith)")]:
        c.execute("alter table hadith add column book text")
    c.execute("update hadith set book=? where id='70'", (book,))
    c.execute("insert into chain_narrator(hrow, aid, i, seq, name, k, pid, tier, role) values (1,'v02:70#t',0,0,'شارح','شارح','wiki:1','exact','collector')"); c.commit()
    before = rows()
    say = dict(books={book: dict(text_of="الكافي", author="noor:5717", name="محمد بن يعقوب الكليني", where="all")})
    assert conventions.run(db, say, Q)["added"] == 1
    assert rows() == [before[0], (490, "noor:5717", "suggested", "book_base")] + before[1:]
    conventions.run(db, dict(books={}), Q)
    assert rows() == before


def test_words_between_two_isnads_do_not_hide_the_border():
    from icm import fill
    from icm.build import roads
    keys = fill.keys_of("", "حدثنا يزيد عن عمر عن النبي قال إن الميت يعذب في قبره ما نيح عليه حدثنا أبو خيثمة حدثنا يحيى عن عمر")
    rows = [("t", 0, "مؤلف", "M", None, "collector")] + [("t", i, n, p, None, "narrator") for i, n, p in ((1, "يزيد", "Y"), (2, "عمر", "U"), (3, "الميت يعذب", None), (4, "ابو خيثمه", "X"), (5, "يحيي", "Q"), (6, "عمر", "U"))]
    roads._near = {("M", "X"): 9}
    assert [r[1] for r in roads.without_words(keys, rows, {("t", 3)})] == [0, 1, 2, 4, 5, 6]
    roads._near = {}
    short = [r for r in rows if r[1] < 4]
    assert roads.without_words(keys, short, {("t", 3)}) == short


def test_the_book_a_hadith_names_gives_its_isnad(db):
    from icm.build import sourced
    c = sqlite3.connect(db)
    rows = lambda: c.execute("select i, pid, tier, rule from chain_narrator order by seq").fetchall()
    before = rows()
    at = c.execute("select i, k from chain_narrator order by seq").fetchall()
    say = dict(men=["kg:91", "kg:92", "kg:93"], added={"v02:70#t": [800, [[*at[0], "علي", "علي", 0, 0], [*at[0], "عدة من أصحابنا", "عده من اصحابنا", -1, 0], [*at[-1], "زيد", "زيد", 1, 1]]]})
    got = sourced.run(db, say, Q)
    assert (got["added"], got["open"], got["chains"]) == (2, 1, 1)
    want = [before[0], (410, "kg:91", "suggested", "sourced"), (411, None, "anon", "sourced")] + before[1:] + [(412, "kg:92", "suggested", "sourced_text")]
    assert rows() == want                                                # behind the place they follow, in their order
    assert [r[0] for r in c.execute("select seq from chain_narrator order by seq")] == sorted({r[0] for r in c.execute("select seq from chain_narrator")})
    sourced.run(db, say, Q)
    assert rows() == want
    say["added"]["v02:70#t"][1][0][1] = "read otherwise since"
    assert sourced.run(db, say, Q)["gone"] == 1 and rows() == before


@pytest.mark.parametrize("sanad, matn, last, want", [
    ("عن أبي البختري عن جعفر بن محمد عن أبيه عن آبائه ع", "قال قال رسول الله ص أنا عند الميزان يوم القيامة", "ابایه", True),
    ("عن أبي هريرة رضي الله عنه", "أن النبي صلى الله عليه وسلم نهى عن بيع الثمار", "ابی هریره", True),
    ("عن جابر عن النبي صلى الله عليه وسلم قال", "لا ضرر", "جابر", True),
    ("عن أبي عبد الله عليه السلام قال", "صلى رسول الله صلى الله عليه وآله بأصحابه", "ابی عبد الله", True),
    ("", "٤ - عن علي بن جعفر عن أبيه عليه السلام قال قال رسول الله صلى الله عليه وآله الصبر", "ابیه", True),
    ("عن مسلم بن يسار أن عمر بن الخطاب سئل عن هذه الآية", "وإذ أخذ ربك فقال عمر سمعت رسول الله صلى الله عليه وسلم سئل عنها", "عمر بن الخطاب", True),
    ("عن مسلم بن يسار عن عمر بن الخطاب", "سألت زيدا فقال زيد سمعت رسول الله", "عمر بن الخطاب", False),
    ("عن أنس قال", "رأيت النبي صلى الله عليه وسلم يصلي", "انس", False),
    ("عن أنس قال", "أتى رجل النبي صلى الله عليه وسلم فقال", "انس", False),
    ("عن أمير المؤمنين عليه السلام", "إلى رسول الله أهدي ناقة", "امیر المومنین", False),
    ("عن أبي جعفر عليه السلام قال", "لا بأس به قال رسول الله مثل ذلك", "ابی جعفر", False)])
def test_whose_words_end_the_isnad(sanad, matn, last, want):
    from icm.build import speaker
    assert bool(speaker.find(sanad, matn, [last])) == want


def test_the_speaker_has_a_table_of_his_own(tmp_path):
    from icm import config
    from icm.build import chain_narrators as C, speaker
    c = sqlite3.connect(tmp_path / "s.sqlite")
    c.executescript(C.TABLE + "create table hadith(id text, sanad text, matn text)")
    off = config.NOOR_OFFSET
    c.executemany("insert into hadith(rowid, id, sanad, matn) values (?,?,?,?)", [(1, "70", "عن زيد عن جابر", "قال رسول الله صلى الله عليه وسلم: نعم"), (2, str(off + 5), "عن زيد", "لا بأس به"), (3, "72", "عن زيد عن رسول الله", "نعم")])
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, name, k, pid, tier, role) values (?,?,?,?,?,?,?,?,?)", [
        (1, "v02:70#t", 0, 0, "مؤلف", "مولف", None, "none", "collector"), (1, "v02:70#t", 1, 1, "زید", "زيد", "kg:1", "auto", "narrator"), (1, "v02:70#t", 2, 2, "جابر", "جابر", "kg:2", "auto", "narrator"),
        (2, f"v02:{off + 5}#0", 1, 1, "زید", "زيد", "kg:1", "exact", "narrator"), (3, "v02:72#t", 1, 1, "زید", "زيد", "kg:1", "auto", "narrator"), (3, "v02:72#t", 2, 2, "رسول الله", "رسول الله", speaker.PROPHET, "auto", "narrator")])
    c.commit()
    assert speaker.run(str(tmp_path / "s.sqlite"), log=lambda *a: None, noor={(5, 0): "رسول الله ص"}) == dict(words=1, noor=1, hadiths=2)
    assert c.execute("select hrow, pid, tier from chain_speaker order by 1").fetchall() == [(1, speaker.PROPHET, "auto"), (2, speaker.PROPHET, "exact")]      # (3: he is a place of the chain already)
