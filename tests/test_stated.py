"""The narrator of a hadith printed without an isnad (identify 62): the one its source states beside it (icm/rawi.py), the one its words name (icm/bare.py)."""
import sqlite3

import pytest

from icm import bare, names, rawi
from icm.text import norm

USUAL = {names.written_key(x) for x in (
    "عائشة", "أبو هريرة", "ابن عباس", "أنس بن مالك", "علي", "علي بن أبي طالب", "الباقر", "ابن مسعود", "عقبة بن عامر", "سعد بن أبي وقاص", "أم سلمة", "الرضا", "سلمان الفارسي", "معاوية", "عمر بن الخطاب",
    "طلحة", "الحسن", "أبو عبد الله", "محمد بن علي بن الحسين", "المفيد", "عبد الله بن عباس", "عبد الله بن عمرو")}


@pytest.fixture(autouse=True)
def _names(monkeypatch):
    monkeypatch.setattr(names, "is_written", lambda k: k in USUAL)
    monkeypatch.setattr(names, "is_usual", lambda k, one=200, more=2: k in USUAL)
    monkeypatch.setattr(rawi, "table", lambda: {names.written_key("عبد الله بن عباس"): dict(id="noor:3425")})


def test_the_field_is_read():
    one = lambda t: [(m["name"], m["kind"], m["id"]) for m in rawi.men(t)]
    assert one("[عبدالله بن عباس]") == [("عبد الله بن عباس", "name", "noor:3425")]
    assert one("-") == one("") == one(None) == []
    assert [m[0] for m in one("أبو هريرة، وابن عباس")] == ["أبو هريرة", "ابن عباس"] == [m[0] for m in one("أبو هريرة وابن عباس")]
    assert [m[0] for m in one("سعد بن أبي وقاص")] == ["سعد بن أبي وقاص"]                 # («و» of the name)
    assert [m[0] for m in one("أم سلمة، أم المؤمنين")] == ["أم سلمة أم المؤمنين"]
    assert one("رجل من الصحابة")[0][1] == "anon" and one("عائشة أو أبو هريرة") == [("عائشة أو أبو هريرة", "anon", None)]


def test_who_a_stated_name_is():
    from icm.build import stated
    ids = {"A": {"kg:1": 9}, "B": {"kg:2": 9}, "N": {"noor:7": 9}}
    k = names.written_key
    last = {k("جابر"): {"A": 97, "N": 30}, k("أبو سعيد"): {"A": 100}, k("مالك بن نضلة"): {"A": 8}, k("عبد الله بن زيد"): {"A": 6, "B": 4}, k("أم حبيبة"): {"B": 12}}
    who = lambda n: (stated.who(k(n), last, {}, ids) or [None])[0]
    assert who("جابر") == "A"                                            # the Shia database's namesake is no rival in these books
    assert who("مالك بن نضلة الجشمي") == "A" and who("أم حبيبة أم المؤمنين") == "B"
    assert who("أبو سعيد الأعشم") is None and who("عبد الله بن زيد") is None and who("خالد") is None


def look(matn, sanad="", book=None):
    g = bare.named(sanad, matn, book, lambda n: names.is_usual(names.written_key(n)))
    return g and (g["name"], g["how"])


def test_the_name_behind_the_text():
    assert look("إنه عمك فليلج عليك عائشة", book="rezwan14870") == (norm("عائشة"), "signed")
    assert look("إنه عمك فليلج عليك عائشة") is None                     # only in the books that sign so
    assert look("متى كنتم ساسة للرعية الإمام علي عليه السلام", book="rezwan42020") == (norm("علي"), "signed")
    assert look("الإمام الباقر عليه السلام يا غلام أخرج من ذلك البيت بدرة", book="rezwan42020") == (norm("الباقر"), "signed")


def test_the_teller_of_the_story():
    assert look("صحبنا عقبة بن عامر في سفر فقلنا له قال إني سمعت رسول الله صلى الله عليه وسلم يقول من أم الناس") == (norm("عقبة بن عامر"), "witness")
    assert look("مر عمر بن الخطاب بطلحة فقال ما لك قال سمعت رسول الله يقول كلمة") is None         # it is Talha who heard him
    assert look("محمد بن علي بن الحسين قال: قال رسول الله صلى الله عليه و آله من أراد الدنيا") is None   # al-Saduq, the book's author


def test_the_one_who_is_quoted_and_the_one_who_is_asked():
    assert look("أن ابن مسعود رضي الله عنه قال ما رآه المسلمون حسنا") == (norm("ابن مسعود"), "head")
    assert look("قلت لابن عباس الكبائر سبع قال هي إلى السبعين أقرب") == (norm("ابن عباس"), "asked")
    assert look("وسأل رجل من أصحاب هشام رجلا فقال له أخبرني") is None
    assert look("أن معاوية قال لنفر من أصحاب النبي أتعلمون")[0] == norm("معاوية بن أبي سفيان")


def test_the_stated_narrator_stands_where_he_belongs():
    from icm.build import chain_narrators as C
    c = sqlite3.connect(":memory:", isolation_level=None)
    c.execute(C.TABLE.replace("create table", "create table if not exists", 1)) if C.TABLE.count(";") < 2 else c.executescript(C.TABLE)
    row = lambda h, i, seq, pid, tier="auto", flag=None: c.execute("insert into chain_narrator(hrow, aid, i, seq, src, role, kind, name, pid, tier, flag) values (?,?,?,?,'text',?,'name','x',?,?,?)",
                                                                  (h, f"v02:{h}#t", i, seq, "collector" if not i else "narrator", pid, tier, flag))
    for h in range(1, 6):                                                # follower -> companion, five times
        row(h, 0, 0, "author", "exact"); row(h, 1, 1, "follower"); row(h, 2, 2, "companion")
    row(10, 0, 0, "author", "exact"); row(10, 1, 1, "companion", "suggested"); row(10, 489, 2, "follower", flag="stated")
    row(11, 0, 0, "author", "exact"); row(11, 1, 1, "follower", "suggested"); row(11, 489, 2, "companion", flag="stated")
    C.order_stated(c, log=lambda *a: None)
    order = lambda h: [r[0] for r in c.execute("select pid from chain_narrator where hrow=? order by seq", (h,))]
    assert order(10) == ["author", "follower", "companion"] == order(11)
