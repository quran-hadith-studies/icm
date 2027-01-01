"""Narrators that stand in the text and not in the isnad column (sanad_parse.opening / isnad_in_text), and the partial build's merge."""
import sqlite3

import pytest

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


def test_a_record_without_an_isnad_names_its_source():
    KN = {sp.norm(x) for x in ("نافع", "سماعة", "محمد بن مسلم", "الصادق", "أبي عبد الله", "أبا جعفر", "معاوية بن عمار", "الحسين بن سعيد", "مجاهد", "عيسى")}
    kn = lambda n: sp.norm(n) in KN
    f = lambda t: [(g["name"], g["imam"]) for g in sp.head_source("", t, kn, kn)]
    n = sp.norm
    assert f("عن نافع قلت كيف السنة") == [(n("نافع"), False)]
    assert f("5020 - وسئل الصادق عليه السلام: عن المرجوم") == [(n("الصادق"), True)]
    assert f("وسأل محمد بن مسلم أبا جعفر عليه السلام عن الخضاب") == [(n("محمد بن مسلم"), False), (n("أبا جعفر"), True)]
    assert f("4595 - وبإسناده عن الحسين بن سعيد عن معاوية بن عمار عن أبي عبد الله عليه السلام قال") == \
        [(n("الحسين بن سعيد"), False), (n("معاوية بن عمار"), False), (n("أبي عبد الله"), True)]
    assert f("وقال مجاهد: لا تقدموا") == [(n("مجاهد"), False)]
    assert f("قال مجاهد لا تقدموا") == []                      # no colon: perhaps a talk
    assert f("قال عيسى عليه السلام: يا بني إسرائيل") == []     # an earlier prophet
    assert f("قال رسول الله صلى الله عليه وآله: من صلى") == []


def test_found_chain_joins_only_what_transmission_joins():
    f = lambda t, n: [(g["name"], g["imam"]) for g in sp.found_chain(t, n)]
    assert f("قال نافع عن ابن عمر انه كان يصلي", ["ابن عمر", "نافع"]) == [("نافع", False), ("ابن عمر", False)]
    assert f("قال ابن عباس هو الماء وقال قتادة هو النار", ["ابن عباس", "قتادة"]) == [("ابن عباس", False)]
    assert f("قال الصادق عليه السلام من صام", ["الصادق عليه السلام"]) == [("الصادق", True)]
    assert f("عن النبي صلى الله عليه وآله قال", ["النبي"]) == []
    assert f("قال قتادة هو النار", ["مجاهد"]) == []
    assert f("جاء عمر بن الخطاب الى النبي فقال", ["عمر بن الخطاب"]) == []
    assert f("وقيل قالت فاطمة عليها السلام لاسماء هاتي", ["فاطمة"]) in ([], [("فاطمه", True)])
    assert f("قال مروان لبوابه اذهب", ["مروان"]) == []
    assert f("سئل ابو جعفر عليه السلام عن رجل", ["ابو جعفر"]) == [("ابو جعفر", True)]
    assert [g["name"] for g in sp.found_chain("عن النوفلي عن ابيه عن السكوني قال", ["النوفلي", "السكوني"])] == ["النوفلی", "ابیه", "السکونی"]
    assert f("عن نافع قال دخلت المسجد فرأيت رجلا عن يمين ابن عمر", ["نافع", "ابن عمر"]) == [("نافع", False)]
    assert f("ان عمر قال وافقت ربي في ثلاث", ["عمر"]) == [("عمر", False)]
    assert f("سال عمر رسول الله صلى الله عليه وسلم عن ذلك", ["عمر"]) == []
    assert f("تهادوا تحابوا اصله تهاديوا وهو امر من التهادي قال الحاكم ان كان بالتشديد", ["الحاكم"]) == []
    assert f("المهدي طاووس اهل الجنة", ["المهدي"]) == [] and f("الصادق (عليه السلام): الحزم مساءة الظن", ["الصادق"]) == [("الصادق", True)]
    assert f("انا عبد الله واخو رسول الله", ["عبد الله"]) == [] and f("وقد روى اصحابنا ان", ["اصحابنا"]) == []


def test_led_names():
    known = {"حسن", "علی بن ابی طالب", "لعلی بن ابی طالب", "محمد", "نافع", "انس"}.__contains__
    assert sp.led_names("حسن التدبير ينمي المال", known) == []
    assert sp.led_names("انه قال لعلي بن ابي طالب انت اول من آمن", known) == []
    assert sp.led_names("عن محمد بن عبد الله بن جحش انه قال", known) == ["محمد بن عبد الله بن جحش"]
    assert sp.led_names("جاء نافع وقال انس كان", known) == ["انس"]


def test_who_is_spoken_about_is_no_narrator():
    f = lambda t, n: [g["name"] for g in sp.found_chain(t, n)]
    assert f("وآله قال: علي مني وانا من علي", ["علي"]) == []
    assert f("وسئل عن محمد بن عبد الله فقال ما من نبي", ["محمد بن عبد الله"]) == []
    assert f("من تقول علي ما لم اقل", ["علي"]) == []
    assert f("سئل ابن عباس عن ذلك", ["ابن عباس"]) == ["ابن عباس"] and f("وقال علي عليه السلام: الناس نيام", ["علي"]) == ["علی"]


# --- identify 57: the names hadith.ai's tags left out -------------------------------------------------------------------------------------------------

def _hai(names, sanad):
    from icm import identity
    els = [identity._elem(0, "مؤلف", None, kind="collector", role="collector")]
    els += [identity._elem(k + 1, n, "عن", "relative" if n == "ابیه" else "name") for k, n in enumerate(names)]
    ch = identity._with_skipped(dict(elems=els, speaker=None, flags=[]), dict(sanad=sanad))
    return [(e["i"] >= identity.SKIP_BASE, e["name"]) for e in ch["elems"][1:]]


@pytest.fixture
def all_known(monkeypatch):
    from icm import identity
    monkeypatch.setattr(identity.names, "is_written", lambda k: True)
    monkeypatch.setattr(identity.names, "is_usual", lambda k, *a: True)


def test_skipped_imams_at_the_end(all_known):
    got = _hai(["فضاله", "معاویه بن عمار"], "27 - كا، [الكافي] ، بالإسناد المتقدم عن فضالة عن معاوية بن عمار عن أبي عبد الله عليه السلام قال كان علي بن الحسين صلوات الله عليهما يقول:")
    assert [x for x, _ in got] == [False, False, True, True]
    assert "علی بن الحسین" in got[3][1] and not got[3][1].startswith("کان")


def test_skipped_imam_inside(all_known):
    got = _hai(["السکونی", "ابیه"], "السكوني عن جعفر عن أبيه عليهما السلام قال:")
    assert [n for _, n in got] == ["السکونی", "جعفر", "ابیه"] and got[1][0]


def test_skipped_name_before_a_father(all_known):
    assert [n for _, n in _hai(["ابیه"], "الجعفريات ، بإسناده عن جعفر بن محمد عن أبيه عليهما السلام قال:")] == ["جعفر بن محمد", "ابیه"]


def test_nothing_doubled_where_the_tag_names_the_father(all_known):
    assert _hai(["علقمه بن وایل", "وایل بن حجر"], "عن علقمة بن وائل عن أبيه قال") == [(False, "علقمه بن وایل"), (False, "وایل بن حجر")]


def test_better_takes_only_what_the_new_neighbour_explains():
    from icm import identity
    from icm.build.chain_narrators import better
    sadiq, baqir = identity._NOOR_OF_KEY["sadiq"], identity._NOOR_OF_KEY["baqir"]
    imam = (302, "name", sadiq, "auto")
    assert better(("ابیه", "relative", "noor:1", "auto", "father_of_prev"), ("ابیه", "relative", baqir, "auto", "father_of_prev"), imam, None)
    assert not better(("ابیه", "relative", baqir, "exact", None), ("ابیه", "relative", "noor:1", "auto", "father_of_prev"), imam, None)
    assert not better(("محمد", "name", "noor:1", "auto", "ctx3"), ("محمد", "name", "noor:2", "auto", "twin_fuzzy"), (1, "name", "noor:3", "auto"), None)
    # «إبراهيم بن مهزيار عن أخيه علي»: no Imam beside him, he stays; «عن أبيه عن جده عن علي»: he is the Imam
    ali, sajjad = identity._NOOR_OF_KEY["ali"], identity._NOOR_OF_KEY["sajjad"]
    was, now = ("علی", "name", "noor:1", "auto", "twin_fuzzy"), ("علی", "name", ali, "auto", "family")
    assert not better(was, now, (4, "name", "noor:3", "auto"), None)
    assert better(was, now, (4, "relative", sajjad, "auto"), None)
    # one Imam for another only by the name after him: no
    assert not better(("محمد بن علی", "name", baqir, "auto", "ctx3"), ("محمد بن علی", "name", sadiq, "auto", "ctx3"), (1, "relative", "noor:3", "auto"), (300, "name", ali, "auto"))


def _hadithai(names_, src="hadithai"):
    from icm import identity
    return dict(wid="v02:1", source=src, elems=[identity._elem(i, n, None, "relative" if n in ("ابیه", "جده") else "name") for i, n in enumerate(names_, 1)])


def test_skipped_after_a_name_our_reading_does_not_have(all_known):
    """«بإسناده إلى جابر عن أبي جعفر عن أبيه عن جده» (800416798): our reading has no place for جابر, his words in the text do."""
    from icm import identity
    s = "و في أمالي شيخ الطّائفة - قدّس سرّه -، بإسناده إلى جابر : عن أبي جعفر ، عن أبيه ، عن جدّه - عليهم السّلام - :"
    ch = identity._with_skipped(_hadithai(["شیخ الطایفه", "جابر"]), dict(sanad=s))
    assert [e["name"] for e in ch["elems"]] == ["شیخ الطایفه", "جابر", "ابی جعفر", "ابیه", "جده"]
    s = "في أمالي شيخ الطائفة بإسناده إلى جابر عن أبي جعفر عليه السلام عن أبيه عن جده عليهم السلام"
    ch = identity._with_skipped(_hadithai(["شیخ الطایفه", "جابر", "ابیه", "جده"]), dict(sanad=s))
    assert [e["name"] for e in ch["elems"]] == ["شیخ الطایفه", "جابر", "ابی جعفر", "ابیه", "جده"]


def test_an_unknown_man_does_not_end_the_isnad(monkeypatch):
    from icm import identity
    monkeypatch.setattr(identity.names, "is_written", lambda k: "زقزوق" not in k and "واخبرنا" not in k)
    monkeypatch.setattr(identity.names, "is_usual", lambda k, *a: True)
    s = "عن المفيد قال أخبرنا المظفر بن محمد قال حدثنا زقزوق بن بقبوق الفلاني قال حدثنا الحسن بن محبوب عن أبي بصير"
    ch = identity._with_skipped(_hadithai(["المفید"]), dict(sanad=s))
    assert [e["name"] for e in ch["elems"]] == ["المفید", "المظفر بن محمد", "زقزوق بن بقبوق الفلانی", "الحسن بن محبوب", "ابی بصیر"]
    ch = identity._with_skipped(_hadithai(["المفید"]), dict(sanad="عن المفيد قال حدثنا زقزوق بن بقبوق الفلاني"))
    assert [e["name"] for e in ch["elems"]] == ["المفید"]                   # nobody known after him
    ch = identity._with_skipped(_hadithai(["محمد بن رافع", "الشیبانی"]), dict(sanad="أخبرنا محمد بن رافع قال ثنا سفيان وأخبرنا محمد بن المثنى عن الشيباني"))
    assert not any("واخبرنا" in e["name"] for e in ch["elems"])              # two men in one


def test_kunya_before_his_father_is_the_imam():
    from icm import identity
    from icm.build.chain_narrators import better
    noor = identity._NOOR_OF_KEY
    def read(names_, **auto):
        pl = _hadithai(names_)["elems"]
        for e in pl:
            if e["name"] in auto:
                e["auto"] = dict(id=auto[e["name"]], src="twin_fuzzy", rule="twin_fuzzy")
        from icm import names
        ch = dict(wid="v02:1", elems=pl)
        identity._kunya_father([(ch, {}, pl, [names.written_key(e["name"]) for e in pl])], {"v02:1": "shia"})
        return [(e.get("auto") or {}).get("id") for e in pl]
    assert read(["جابر", "ابی جعفر", "ابیه", "جده"])[1] == noor["baqir"]
    assert read(["جعفر بن محمد", "ابیه"], **{"جعفر بن محمد": "noor:2137"})[0] == noor["sadiq"]
    assert read(["جعفر بن محمد", "ابیه", "محمد بن نصیر"], **{"جعفر بن محمد": "noor:2137"})[0] == "noor:2137"
    # the father of a man who does not stay before him is not taken; the father of the Imam who stands there is
    old, new = ("ابیه", "relative", "noor:7", "auto", "father_of_prev"), ("ابیه", "relative", noor["kazim"], "auto", "father_of_prev")
    assert not better(old, new, (4, "name", noor["ali"], "auto"), None, noor["rida"])
    assert better(old, new, (4, "name", noor["rida"], "auto"), None, noor["rida"])
    # «علي عن أبيه عن السراد» is علي بن إبراهيم
    assert not better(("علی", "name", "noor:3915", "auto", "twin_fuzzy"), ("علی", "name", noor["ali"], "auto", "prev"), (303, "name", noor["sadiq"], "auto"), (5, "relative", "noor:9", "auto"))


# --- identify 59: cut-short isnads, names in dropped wording, what the text itself says ---------------------------------------------------------------

def _rows(names_, rec=None, **have):
    """One chain as the late rules see it; ``have``: name -> (tier key, id)."""
    from icm import identity, names
    pl = _hadithai(names_)["elems"]
    for e in pl:
        if e["name"] in have:
            tier, pid = have[e["name"]]
            e[tier] = pid if tier == "exact" else dict(id=pid, src="x", rule="x")
    ch = dict(wid="v02:1", elems=pl, source="hadithai")
    return [(ch, rec or {}, pl, [names.written_key(e["name"]) for e in pl])], pl


def test_head_imam_is_not_whom_the_prophet_speaks_to():
    assert sp.head_imam("كنت مع أبي عبد الله عليه السلام فأتي برطب")["name"]
    assert sp.head_imam("قال رسول الله صلى الله عليه وآله لعلي عليه السلام: يا علي") is None
    assert sp.prophet_ends("عن سعد عن النبي صلى الله عليه وآله أنه قال:")
    assert not sp.prophet_ends("عن سعد عن عمر بن يزيد مولى رسول قال:")


def test_a_cut_short_isnad_is_read_anew(all_known):
    from icm import identity
    s = "محمد بن يحيى عن أحمد بن محمد عن علي بن الحكم عن أبان بن عثمان عن زرارة عن أبي جعفر عليه السلام قال"
    rec = dict(hid=1, wid="v02:1", sanad=s, matn="", book="x", tradition="shia")
    ch = dict(_hadithai(["محمد بن یحیی", "احمد بن محمد"]), flags=[], speaker=None)
    got = identity._reread(ch, rec)
    assert "reread" in got["flags"]
    assert [e["name"] for e in got["elems"] if e.get("role") != "collector"][:5] == [sp.norm(x) for x in ("محمد بن يحيى", "أحمد بن محمد", "علي بن الحكم", "أبان بن عثمان", "زرارة")]
    ids = [e["i"] for e in got["elems"]]
    assert len(ids) == len(set(ids)) and {1, 2} <= set(ids)                 # the men both have keep their numbers
    whole = dict(_hadithai(["محمد بن یحیی", "احمد بن محمد", "علی بن الحکم", "ابان بن عثمان", "زراره", "ابی جعفر"]), flags=[], speaker=None)
    assert "reread" not in identity._reread(whole, rec)["flags"]


def test_the_name_comes_out_of_the_dropped_words(monkeypatch):
    from icm import identity, names
    known = {names.written_key(sp.norm(x)) for x in ("علي بن إبراهيم", "أبي عبد الله", "عائشة", "محمد بن مسلم")}
    monkeypatch.setattr(identity.names, "is_written", lambda k: k in known)
    monkeypatch.setattr(identity.names, "is_usual", lambda k, *a: k in known)
    def out(*n):
        ch = _hadithai(["زرارة", *n])
        identity._name_in_wording([ch])
        return [(e["name"], e["kind"]) for e in ch["elems"][1:]]
    n = sp.norm
    assert out(n("في تفسير علي بن إبراهيم")) == [(n("علي بن إبراهيم"), "name")]
    assert out(n("أبيه أن رسول الله")) == [(n("أبيه"), "relative")]
    assert out(n("سأل محمد بن مسلم")) == [(n("محمد بن مسلم"), "name")]
    assert out(n("عنه أنه")) == [(n("عنه أنه"), "name")]                     # points back
    assert out(n("وأخرج الحاكم وصححه")) == [(n("الحاكم"), "name")]
    assert out(n("أخرج بن السني")) == [(n("ابن السني"), "name")]
    assert out(n("روينا في سنن أبي داود والترمذي")) == [(n("أبي داود"), "name"), (n("الترمذي"), "name")]
    assert out(n("وروى بسند معتبر")) == [(n("وروى بسند معتبر"), "name")]


def test_whom_the_text_itself_names():
    from icm import identity
    def said(name, sanad, **rec):
        rows, pl = _rows([name], dict(sanad=sanad, **rec))
        identity._said_here(rows)
        return (pl[0].get("auto") or {}).get("id")
    n = sp.norm
    assert said(n("الطبرسي"), "الطبرسي في الاحتجاج عن") == "noor:562"
    assert said(n("علي بن إبراهيم"), "و في تفسير علي بن إبراهيم") == "noor:3915"
    assert said(n("علي بن إبراهيم"), "محمد بن يعقوب عن علي بن إبراهيم") is None
    assert said(n("مسلم"), "وأخرج مسلم عن أبي هريرة") == "kg:7457"
    assert said(n("ابن السني"), "روينا في كتاب ابن السني عن أنس") == "kg:10233"
    assert said(n("مسلم"), "حدثنا مسلم عن شعبة") is None
    assert said(n("أحمد"), "وروى أحمد عن أبيه") is None                      # a narrator of the isnad
    assert said(n("السيد"), "وبه قال السيد أخبرنا", book="angel10181", tradition="shia") == "kg:63872"


def test_the_bare_sayyid_is_not_the_twelfth_imam():
    from icm import identity
    mahdi, n = identity._NOOR_OF_KEY["mahdi"], sp.norm("السيد")
    rows, pl = _rows([n], dict(sanad="قال السيد", tradition="shia"), **{n: ("auto", mahdi)})
    identity._bare_sayyid(rows)
    assert "auto" not in pl[0] and pl[0]["sugg"]["id"] == "noor:4234"
    rows, pl = _rows([n], dict(sanad="قال السيد", tradition="shia"), **{n: ("exact", mahdi)})
    identity._bare_sayyid(rows)
    assert pl[0]["exact"] == mahdi


def test_better_for_what_the_book_says_and_for_names_out_of_wording():
    from icm.build.chain_narrators import better
    frag = ("فی تفسیر علی بن ابراهیم", "name", None, "frag", "wording")
    assert better(frag, ("علی بن ابراهیم", "name", "noor:3915", "auto", "cited_book"), None, None)
    assert better(frag, ("علی بن ابراهیم", "name", None, "none", "open:ambiguous"), None, None)
    assert not better(frag, ("فی تفسیر علی بن ابراهیم", "name", "noor:1", "suggested", "default"), None, None)
    assert better(("ا", "name", "kg:1", "suggested", "wide_like_name"), ("ا", "name", "noor:2098", "auto", "manual"), None, None)
    assert not better(("ا", "name", "noor:9", "exact", None), ("ا", "name", "noor:2098", "auto", "cited_book"), None, None)


def test_a_chain_read_anew_is_put_in_whole(tmp_path):
    cols = "hrow,aid,i,seq,src,role,kind,name,clean,k,term,pid,tier,rule,score,cand,cand_tier,flag,how"
    row = lambda i, name, tier="exact", flag=None, rule=None: (7, "a", i, i, "hadithai", None, "name", name, name, name, "عن", "noor:1" if tier in ("exact", "auto") else None, tier, rule, None, None, None, flag, None)
    dst, out = tmp_path / "h.sqlite", tmp_path / "part"
    out.mkdir()
    for f, rows in ((dst, [row(1, "زید"), row(2, "بمشهد", "frag", rule="wording")]), (out / "shard0.sqlite", [row(1, "زید", flag="reread"), row(3, "عمرو", "auto", "skipped,reread"), row(4, "بکر", "none", "skipped,reread")])):
        c = sqlite3.connect(f)
        c.execute(f"create table chain_narrator ({cols})")
        c.execute("create table chain_narrator_meta (k primary key, v)")
        c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", rows)
        c.commit()
    n = cn.merge_skipped(str(out), str(dst), log=lambda *a: None)
    c = sqlite3.connect(dst)
    assert n["read anew"] == 1
    assert [r[0] for r in c.execute("select i from chain_narrator order by seq")] == [1, 3, 4]
    assert c.execute("select count(*) from chain_narrator_before57").fetchone()[0] == 2      # the old ones are kept


# --- identify 60: whom the isnad column itself names and the chain lacked ------------------------------------------------------------------------------

def _chain(names, source="hadithai"):
    from icm import identity
    els = [identity._elem(0, "مؤلف", None, kind="collector", role="collector")]
    return dict(source=source, speaker=None, flags=[], elems=els + [identity._elem(k + 1, sp.norm(n), "عن", "relative" if n == "أبيه" else "name") for k, n in enumerate(names)])


def _names(ch):
    return [e["name"] for e in ch["elems"][1:]]


def test_the_books_an_isnad_opens_with():
    from icm.identity import cited_books as f
    assert f("4 - كا، [الكافي] ، عَنْ مُحَمَّدِ بْنِ يَحْيَى") == [(sp.norm("الكافي"), "noor:5717")]
    assert f("79 - ما، [الأمالي للشيخ الطوسي ] ، الحسين بن إبراهيم عن محمد بن وهبان")[0][1] == "noor:5102"
    assert f("3 - لي، [الأمالي] ، أبي عن سعد")[0][1] == "noor:5507"            # the siglum says which Amali
    assert f("3 - [الأمالي] ، أبي عن سعد") == []                                # without it nobody knows
    assert f("5 - جا، [المجالس] للمفيد ، أحمد بن الوليد عن أبيه")[0][1] == "noor:5604"
    assert [p for _, p in f("كا، [الكافي] ، فس، [تفسير القمي] ، الحسين بن محمد")] == ["noor:5717", "noor:3915"]
    assert f("و في أصول الكافي محمد بن يحيى عن أحمد")[0][1] == "noor:5717"
    assert f("الكافي العدة عن أحمد")[0][1] == "noor:5717"
    assert f("محمد بن يحيى عن أحمد، و رواه في الكافي") == []                    # a reference, not the source
    assert f("محمد بن علي في كتاب التوحيد عن أبيه") == []                       # his name stands there


def test_the_author_of_the_cited_book_is_a_place():
    from icm import identity
    rec = dict(tradition="shia", author="مجلسی", death=1110, wid="v02:1", sanad="4 - كا، [الكافي] ، عن محمد بن يحيى عن ابن عيسى")
    got = identity._with_cited(_chain(["محمد بن يحيى", "ابن عيسى"]), rec)["elems"]
    assert [(e["i"], e["exact"]) for e in got] == [(0, None), (identity.CITED_BASE, "noor:5717"), (1, None), (2, None)]
    ch = identity._with_cited(_chain(["اشی", "أبي بصير"]), dict(rec, sanad="42 - شي، [تفسير العياشي ] ، عن أبي بصير"))      # a piece of the title was read as a man
    assert [(e["i"], e["exact"]) for e in ch["elems"][1:]] == [(1, "noor:5629"), (2, None)]
    assert len(identity._with_cited(_chain(["محمد بن يحيى"]), dict(rec, death=329))["elems"]) == 2      # an early book does not cite
    assert len(identity._with_cited(_chain(["محمد بن يحيى"], "noor_slots"), rec)["elems"]) == 2         # Noor counts him already


def test_the_one_asked_at_the_end_of_the_isnad(all_known):
    from icm import identity
    f = lambda ns, s, t="shia": _names(identity._with_asked(_chain(ns), dict(sanad=s, tradition=t)))
    assert f(["معمر بن خلاد"], "عن معمر بن خلاد قال: سألت أبا الحسن الرضا عليه السلام يقول")[-1] == sp.norm("أبا الحسن الرضا")
    assert f(["نافع"], "عن نافع أن ابن عمر قال", "sunni") == [sp.norm("نافع"), sp.norm("ابن عمر")]
    assert f(["نافع"], "عن نافع أن رسول الله قال", "sunni") == [sp.norm("نافع")]
    assert f(["مجاهد"], "عن مجاهد قال: سمعت مجاهدا يقول", "sunni") == [sp.norm("مجاهد")]
    assert f(["عامر بن سعد"], "أن عامرا أخبره أن أباه قال", "sunni") == [sp.norm("عامر بن سعد")]        # he is written otherwise: nobody knows where he stands


def test_the_second_man_of_a_pair(all_known):
    from icm import identity
    f = lambda ns, s: [(e["i"], e["name"], e.get("par")) for e in identity._with_partners(_chain(ns), dict(sanad=s))["elems"][1:]]
    n = sp.norm
    assert f(["صفوان بن يحيى", "العلاء"], "عن صفوان بن يحيى و فضالة بن أيوب عن العلاء") == [(1, n("صفوان بن يحيى"), 1), (identity.PAR_BASE + 8, n("فضالة بن أيوب"), 1), (2, n("العلاء"), None)]
    assert len(f(["زرارة", "أبي جعفر"], "عن زرارة و محمد بن مسلم و بكير بن أعين عن أبي جعفر")) == 4
    assert len(f(["صفوان", "العلاء"], "عن صفوان و عن فضالة عن العلاء")) == 2                      # another way of the isnad
    assert len(f(["أحمد", "أبيه"], "عن أحمد و علي بن إبراهيم عن أبيه")) == 2                       # whose father?


def test_the_first_man_a_tagger_left_out(all_known):
    from icm import identity
    got = identity._with_skipped(_chain(["قتادة"]), dict(sanad="17294 عن معمر، عن قتادة، قال"))
    assert _names(got) == [sp.norm("معمر"), sp.norm("قتادة")]


def test_a_chain_that_keeps_its_places_takes_the_cited_author(tmp_path):
    cols = "hrow,aid,i,seq,src,role,kind,name,clean,k,term,pid,tier,rule,score,cand,cand_tier,flag,how"
    row = lambda i, seq, name, pid, rule=None, term="عن": (7, "a", i, seq, "hadithai", "narrator", "name", name, name, name, term, pid, "exact", rule, None, None, None, None, None)
    dst, out = tmp_path / "h.sqlite", tmp_path / "part"
    out.mkdir()
    for f, rows in ((dst, [row(0, 0, "مؤلف", "noor:9"), row(1, 1, "زید", "noor:1"), row(2, 2, "عمرو", "noor:2")]),
                    (out / "shard0.sqlite", [row(0, 0, "مؤلف", "noor:9"), row(490, 1, "الکافی", "noor:5717", "book_cited"), row(1, 2, "زید", "noor:1")])):
        c = sqlite3.connect(f)
        c.execute(f"create table chain_narrator ({cols})")
        c.execute("create table chain_narrator_meta (k primary key, v)")
        c.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", rows)
        c.commit()
    cn.merge_skipped(str(out), str(dst), log=lambda *a: None)
    assert [r[0] for r in sqlite3.connect(dst).execute("select i from chain_narrator order by seq")] == [0, 490, 1, 2]


def test_better_for_the_first_man_after_the_cited_author(monkeypatch):
    from icm import identity
    cite = (490, "name", "noor:2137", "exact", "book_cited")
    assert cn.better(("ابی", "relative", "noor:1", "auto", "father_by_teacher"), ("ابی", "relative", "noor:2", "auto", "derived"), cite, None)
    assert not cn.better(("ابی", "relative", "noor:1", "auto", "gpt_research"), ("ابی", "relative", "noor:2", "auto", "derived"), cite, None)
    monkeypatch.setattr(identity, "_label", lambda p: {"noor:1": "عبد الله بن شريك العامري", "noor:2": "المفضل بن عمر الجعفي"}[p])
    assert cn.better(("المفضل بن عمر", "name", "noor:1", "auto", "name"), ("المفضل بن عمر", "name", "noor:2", "auto", "clear_lead"), None, None)
    assert not cn.better(("المفضل بن عمر", "name", "noor:2", "auto", "name"), ("المفضل بن عمر", "name", "noor:1", "auto", "clear_lead"), None, None)


def test_a_man_named_at_the_end_though_an_imam_is_in_the_chain(all_known):
    from icm import identity
    f = lambda ns, s: _names(identity._with_asked(_chain(ns), dict(sanad=s, tradition="shia")))
    n = sp.norm
    assert f(["جعفر بن محمد", "أبيه"], "عن جعفر بن محمد عن أبيه - عليهما السلام - أن عليا - عليه السلام - قال")[-1] in (n("علي"), n("عليا"))
    assert f(["عطاء بن يسار"], "عن عطاء بن يسار، أن أبا سعيد الخدري")[-1] in (n("أبو سعيد الخدري"), n("أبي سعيد الخدري"), n("أبا سعيد الخدري"))


def test_a_man_left_out_inside_the_chain(all_known):
    from icm import identity
    f = lambda ns, s: _names(identity._with_partners(identity._with_skipped(_chain(ns), dict(sanad=s)), dict(sanad=s)))
    n = sp.norm
    assert identity.not_a_narrator("سليم بن قيس") is None                      # (his book goes by his name)
    assert f(["أبان", "أمير المؤمنين"], "عن أبان، عن سليم بن قيس، عن أمير المؤمنين") == [n("أبان"), n("سليم بن قيس"), n("أمير المؤمنين")]
    assert f(["الحسين بن سعيد", "معاوية بن عمار"], "عن الحسين بن سعيد عن ابن أبي عمير و حماد و صفوان بن يحيى عن معاوية بن عمار")[:3] == [
        n("الحسين بن سعيد"), n("ابن أبي عمير"), n("حماد")]


def test_the_man_glued_to_the_reference_stays():
    from icm import identity
    rec = dict(tradition="shia", author="فیض کاشانی", death=1091, wid="v02:1", sanad="11 التهذيب ، 1/29/247/5 الحسين عن صفوان")
    got = identity._with_cited(_chain(["11 التهذيب 1/29/247/5 الحسين", "صفوان"]), rec)["elems"]
    assert [e["name"] for e in got[2:]] == [sp.norm("الحسين"), sp.norm("صفوان")]


def test_the_second_book_of_al_wafi(all_known):
    from icm import identity
    s = "24643-15 ( الكافي 204:3) الحسين بن محمد ، عن أحمد بن إسحاق ، عن ( الفقيه 174:1 رقم 509) أبي بصير ، عن أبي عبد الله"
    assert [p for _, p in identity.cited_books(s)] == ["noor:5717", "noor:" + identity._CITED_TITLES[(sp.norm("الفقيه"),)][""].partition(":")[2]]
    read = lambda s: " ".join(sp.norm(identity._without_refs(dict(book="angel01361", sanad=s))["sanad"]).split())
    assert read(s).endswith(sp.norm("عن أحمد بن إسحاق عن أبي بصير عن أبي عبد الله"))
    assert read("3 الكافي ، 1/4/179/5 الخمسة التهذيب ، 1/36/36/7 الحسين عن صفوان").endswith(sp.norm("الخمسة و عن الحسين عن صفوان"))
    assert identity._without_refs(dict(book="angel01407", sanad=s))["sanad"] == s


def test_an_ordinal_before_a_name(all_known):
    from icm import identity
    assert identity._skipped_name(dict(kind="name", name="السادس و الستون ابن أبي الحديد", raw=""))[0] == sp.norm("ابن أبي الحديد")


def test_more_ways_to_name_the_book():
    from icm import identity
    f = lambda s: [p for _, p in identity.cited_books(s)]
    assert f("[154] كمال الدين: بإسناده إلى عبد الله بن الفضل الهاشمي") == ["noor:5507"]
    assert f("3 - الاحتجاج - عن الزكي عليه السلام") == f("6 - المحاسن ، عن أبيه")[:0] + ["noor:562"]
    assert f("16 - يج، [الخرائج و الجرائح] ، روت عائشة") == f("1 - الخرائج والجرائح ، روي")
    assert f("و في من لا يحضره الفقيه : و قال الصادق") == ["noor:5507"]
    assert f("3 - عن أبي بصير عن أبي عبد الله") == []


def test_a_cited_author_was_dead_before_the_citing_one_could_hear_him(monkeypatch):
    from icm import identity
    idx = {}
    for pid, name, died in (("kg:1", "ابو بكر محمد بن ابراهيم بن المنذر النيسابوري", 318), ("kg:2", "محمد بن اسماعيل البخاري", 256), ("noor:3", "الحسن بن محمد الديلمي", 750), ("kg:4", "عبد الله بن علي الفارسي", 200)):
        ts = identity.authors.toks(name)
        for t in set(ts):
            idx.setdefault(t, []).append((pid, ts, died))
    for ts, (pid, year) in identity.CITED_MORE.items():
        idx.setdefault(ts[0], []).append((pid, ts, year))
    monkeypatch.setattr(identity, "_cited_index", lambda: idx)
    who = lambda name, sunni, year: identity._cited_man(identity.authors.toks(name), sunni, year)
    assert who("ابو بكر النيسابوري", True, 385) is None and who("ابو بكر النيسابوري", True, 975) == "kg:1"      # al-Daraqutni heard his own Abu Bakr
    assert who("البخاري", True, 782) == "kg:2" and who("البخاري", True, None) is None
    assert who("الديلمي", True, 975) == "kg:75570" and who("الديلمي", False, 1111) is None                       # in a Shia book of that age there are two
    assert who("علي بن عبد الله الفارسي", True, 900) is None and who("عبد الله بن علي الفارسي", True, 900) == "kg:4" and who("عبد الله بن علي", True, 900) is None


def test_a_man_who_died_a_century_after_the_book_is_nobody(monkeypatch):
    from icm import identity
    monkeypatch.setattr(identity, "_death", lambda p: {"kg:1": 786, "kg:2": 300, "kg:3": 700}.get(p))
    e = lambda pid, rule, how="auto": {"kind": "name", "name": "x", how: dict(id=pid, rule=rule)}
    rows = [(None, dict(death=458), [e("kg:1", "clear_lead"), e("kg:2", "clear_lead")], None), (None, dict(death=458), [e("kg:1", "clear_lead", "sugg"), e("kg:3", "ctx3")], None),
            (None, dict(death=458), [e("kg:1", "manual")], None), (None, {}, [e("kg:1", "clear_lead")], None),
            (None, dict(death=650), [dict(e("kg:1", "wide_lead"), name="الشيخ الامام ابو طاهر السلفي")], None), (None, dict(death=458), [dict(e("kg:1", "wide_lead"), name="محمد بن احمد القاضي المالكي")], None)]
    assert identity._too_late(rows) == 2
    assert [("auto" in r[2][0] or "sugg" in r[2][0]) for r in rows] == [False, True, True, True, True, False]                 # two late men stand together: they hand the book down
