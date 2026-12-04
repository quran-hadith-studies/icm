"""A full written name against every field both databases hold of a person (icm/widefit.py)."""
import pytest

from icm import identity, widefit


@pytest.fixture
def people(monkeypatch):
    def put(*persons):
        monkeypatch.setattr(widefit, "_index", widefit.make_index(persons))
        widefit.lead.cache_clear()
    yield put
    widefit.lead.cache_clear()


def test_compound_names_are_one_word_each():
    assert widefit.words("أبو عبد الله محمد بن عبد الرحمن بن هبة الله") == ["ابو_عبد_الله", "محمد", "بن", "عبد_رحمن", "بن", "هبه_الله"]


def test_titles_a_leading_kunya_and_the_isnads_wording_are_no_part_of_the_name():
    ku, name = widefit.clean("الشيخ الثقة أبو ياسر عبد الوهاب بن هبة الله بن عبد الوهاب البغدادي إجازة")
    assert ku == "ابو_ياسر" and [t for t, _ in name] == ["عبد_وهاب", "هبه_الله", "عبد_وهاب", "بغدادي"] and name[-1][1]
    assert widefit.clean("أبو بكر بن عياش")[0] is None                  # the kunya is his name
    assert [t for t, _ in widefit.clean("محمد بن إبراهيم المعروف بابن زينب")[1]] == ["محمد", "ابراهيم"]
    assert [t for t, _ in widefit.clean("علي بن محمد بن علي")[1]] == ["علي", "محمد", "علي"]            # («على» is written as the name)


def test_a_craft_and_a_nisba_the_kg_keeps_in_other_fields_count(people):
    people(widefit.kg_person(1, "محمد بن سفيان بن موسى", "محمد بن سفيان المصيصي", "المصيصي", "الصفار"),
           widefit.kg_person(2, "محمد بن سفيان بن عيينة", "", "الكوفي", ""))
    got = widefit.lead("محمد بن سفيان الصفار المصيصي", "sunni")
    assert got["id"] == "kg:1" and got["strong"] and not got["other"]
    weak = widefit.lead("محمد بن سفيان الصفار", "sunni")                  # his name, his father and one craft: a suggestion
    assert weak["id"] == "kg:1" and not weak["strong"]
    assert widefit.lead("محمد بن سفيان", "sunni") is None                 # two words say too little


def test_two_men_the_name_fits_are_nobody_but_one_man_held_twice_is_one(people):
    people(widefit.kg_person(1, "أحمد بن علي بن ثابت", "", "البغدادي", "الخطيب"), widefit.kg_person(2, "أحمد بن علي بن ثابت", "", "", ""))
    assert widefit.lead("أحمد بن علي بن ثابت", "sunni")["id"] in ("kg:1", "kg:2")          # the same line of fathers twice
    people(widefit.kg_person(1, "أحمد بن علي بن ثابت", "أحمد بن علي الخطيب", "", ""), widefit.kg_person(2, "أحمد بن علي بن ثابت بن أحمد", "أحمد بن علي الخطيب", "", ""))
    assert widefit.lead("أحمد بن علي بن ثابت", "sunni") is not None                        # one line inside the other, known by the same name
    people(widefit.kg_person(1, "أحمد بن علي بن ثابت", "", "", ""), widefit.kg_person(2, "أحمد بن علي بن ثابت بن زيد", "أحمد بن علي الرازي", "", ""))
    assert widefit.lead("أحمد بن علي بن ثابت", "sunni") is None                            # two men
    people(widefit.kg_person(1, "أحمد بن علي بن ثابت", "", "", ""), widefit.kg_person(3, "أحمد بن علي بن محمد بن ثابت", "", "", ""))
    assert widefit.lead("أحمد بن علي بن ثابت", "sunni")["id"] == "kg:1"                    # (3 skips a forefather: three words are too few for that)


def test_the_father_is_never_skipped_and_a_skipped_forefather_needs_four_words(people):
    people(widefit.kg_person(1, "منصور بن جعفر بن محمد بن ملاعب", "", "البغدادي", ""))
    assert widefit.lead("منصور بن محمد بن ملاعب", "sunni") is None
    assert widefit.lead("منصور بن جعفر بن ملاعب", "sunni") is None
    assert widefit.lead("منصور بن جعفر بن ملاعب البغدادي", "sunni")["id"] == "kg:1"


def test_one_nisba_the_database_did_not_record_is_borne_beside_four_words_that_fit(people):
    people(widefit.noor_person(5604, "محمد بن محمد بن النعمان المفيد"))
    assert widefit.lead("أبو عبد الله محمد بن محمد بن النعمان الحارثي المفيد", "shia")["id"] == "noor:5604"
    assert widefit.lead("محمد بن محمد بن النعمان الحارثي", "shia") is None             # three that fit and one that does not
    assert widefit.lead("محمد بن محمد بن النعمان العطار الحارثي", "shia") is None


def test_a_kunya_the_database_gives_another_way_rules_the_man_out(people):
    people(widefit.noor_person(1, "عبد الله بن سليمان بن الأشعث أبو بكر السجستاني"))
    assert widefit.lead("أبو بكر عبد الله بن سليمان بن الأشعث", "shia")["id"] == "noor:1"
    assert widefit.lead("أبو محمد عبد الله بن سليمان بن الأشعث", "shia") is None


def test_the_other_database_is_read_only_when_this_one_has_nobody(people):
    people(widefit.kg_person(1, "أحمد بن يحيى بن زيد", "", "الشيباني", "النحوي"), widefit.noor_person(2, "أحمد بن يحيى بن عمران"))
    got = widefit.lead("أحمد بن يحيى بن زيد النحوي", "shia")
    assert got["id"] == "kg:1" and got["other"]
    people(widefit.kg_person(1, "أحمد بن يحيى بن زيد", "", "", ""), widefit.noor_person(2, "أحمد بن يحيى بن زيد"))
    assert widefit.lead("أحمد بن يحيى بن زيد", "shia")["id"] == "noor:2"                 # the same man in both: the chain's own database
    assert widefit.lead("أحمد بن يحيى بن زيد", "sunni")["id"] == "kg:1"


def _place(name):
    return dict(name=name, raw=name, kind="name", cands=[])


def test_a_strong_fit_is_the_middle_level_a_weak_one_a_suggestion_and_another_suggestion_stands(monkeypatch):
    wk = dict(rejected=set())
    def run(strong, sugg=None, amb=None, rejected=False):
        monkeypatch.setattr(widefit, "lead", lambda core, trad: dict(id="kg:1", label="x", strong=strong, other=False))
        e = _place("محمد بن سفيان الصفار المصيصي")
        if sugg:
            e["sugg"] = dict(id=sugg, rule="corpus_name", src="corpus")
        if amb:
            e["amb"] = amb
        w = dict(rejected={("k", "kg:1")}) if rejected else wk
        return identity._wide_lead_links([(dict(wid="w", elems=[e]), None, [e], ["k"])], {"w": "sunni"}, w), e
    n, e = run(True)
    assert n == 1 and e["auto"]["rule"] == "wide_lead" and e["auto"]["id"] == "kg:1"
    n, e = run(False)
    assert n == 0 and e["sugg"]["rule"] == "wide_lead_weak"
    n, e = run(True, sugg="kg:1")
    assert n == 1                                                       # the usage tables say the same man
    n, e = run(True, sugg="kg:2")
    assert n == 0 and e["sugg"]["id"] == "kg:2"
    assert run(True, amb=["kg:7"])[0] == 0 and run(True, rejected=True)[0] == 0


def test_a_kg_persons_father_is_the_one_whose_line_of_fathers_his_own_goes_on_with(people):
    people(widefit.kg_person(1, "عبد الله بن بريدة بن الحصيب بن عبد الله بن الحارث"), widefit.kg_person(2, "بريدة بن الحصيب بن عبد الله بن الحارث بن الأعرج"),
           widefit.kg_person(3, "عبد الرحمن بن القاسم بن محمد"), widefit.kg_person(4, "قاسم بن محمد بن أبي بكر"), widefit.kg_person(5, "قاسم بن محمد بن عبد الله"),
           widefit.kg_person(6, "عبد الرحمن بن عبد الله بن ذكوان"), widefit.kg_person(7, "عبد الله بن ذكوان"), widefit.kg_person(8, "عبد الله بن ذكوان بن سفيان"))
    widefit.father.cache_clear()
    assert widefit.father("kg:1") == ("kg:2", True)                  # four names of the line agree
    assert widefit.father("kg:3") is None                            # two men open «القاسم بن محمد»
    assert widefit.father("kg:6") == ("kg:8", False)                 # two names only: a suggestion (the short record may be another man)
    assert widefit.father("kg:2") is None and widefit.father("noor:1") is None
    widefit.father.cache_clear()


def test_a_name_nobody_fits_as_written_is_read_without_its_dots(people, monkeypatch):
    monkeypatch.setattr(widefit, "_index_dots", None)
    people(widefit.kg_person(1, "خبيب بن سليمان بن سمرة بن جندب", "خبيب بن سليمان الفزاري"), widefit.noor_person(2, "ظريف بن ناصح"))
    assert widefit.lead("حبيب بن سليمان بن سمرة", "sunni") is None
    assert widefit.lead("حبيب بن سليمان بن سمرة", "sunni", True)["id"] == "kg:1"
    assert widefit.lead("طريف بن ناصح", "shia", True) is None                      # two words are too few, dots or no dots
    monkeypatch.setattr(widefit, "_index_dots", None)


@pytest.fixture
def alike(monkeypatch):
    def put(*persons):
        monkeypatch.setattr(widefit, "_index", widefit.make_index(persons))
        monkeypatch.setattr(widefit, "_like_idx", None)
        widefit._eq_memo.clear()
        widefit._like_fits.cache_clear()
    yield put
    monkeypatch.setattr(widefit, "_like_idx", None)
    widefit._eq_memo.clear()
    widefit._like_fits.cache_clear()


def test_a_written_name_by_its_parts(alike):
    alike(widefit.kg_person(1, "علي بن محمد بن عبد الله بن بشران"))
    s = widefit.shape("الشيخ أبو الحسين علي بن محمد بن بشران العدل البغدادي")
    assert s == dict(form="name", ku=["ابو_حسين"], line=["علي", "محمد", "بشران"], attrs=["بغدادي"], second=False)       # the epithet is no evidence
    assert widefit.shape("أبو بكر بن عياش")["form"] == "kunya" and widefit.shape("ابن عقيل الأنصاري") == dict(form="ibn", ku=[], line=["عقيل"], attrs=["انصاري"], second=False)
    assert widefit.shape("العلامة نجم الدين عبد الغفار بن عبد الكريم القزويني")["line"] == ["عبد_غفار", "عبد_كريم"]
    s = widefit.shape("إبراهيم بن أحمد أبو العباس بن سابور")
    assert s["ku"] == ["ابو_عباس"] and s["attrs"] == ["سابور"] and s["second"]                    # the forefather he is known by, after the kunya
    assert widefit.shape("نعيم بن عبد الله المجمر مولى عمر بن الخطاب")["attrs"] == ["مجمر"]        # whose freedman he was is another man's name


def test_a_name_like_one_person_his_name_his_father_and_one_more_thing(alike):
    alike(widefit.kg_person(1, "محمد بن المظفر بن موسى بن عيسى بن محمد", "محمد بن المظفر البزاز", "البغدادي", "البزاز"),
          widefit.kg_person(2, "محمد بن المظفر بن علي", "", "الدينوري", ""),
          widefit.kg_person(3, "علي بن محمد بن عبد الله بن بشران", "علي بن محمد الأموي", "الأموي", "المعدل", "بغداد", 17),
          widefit.kg_person(4, "غضيف بن الحارث بن زنيم", "غضيف بن الحارث السكوني", "السكوني،الكندي", ""))
    got = widefit.like("محمد بن مظفر بن موسى بن عيسى الحافظ البغدادي")
    assert got["id"] == "kg:1" and got["strong"] and got["n"] == 1                     # (lead says nothing: «الحافظ» is none of his words)
    assert widefit.lead("محمد بن مظفر بن موسى بن عيسى الحافظ البغدادي", "sunni") is None
    got = widefit.like("أبو الحسين علي بن محمد بن بشران العدل البغدادي")
    assert got["id"] == "kg:3" and not got["strong"] and got["ev"] >= 3                # a forefather skipped; the town he lived in for a nisba
    got = widefit.like("غطيف بن الحارث الكندي")
    assert got["id"] == "kg:4" and not got["strong"]                                   # a letter apart, and «غطيف» is nobody's name
    assert widefit.like("محمد بن المظفر بن زيد") is None                               # both men have another grandfather
    assert widefit.like("محمد بن المظفر الحلبي") == dict(id=None, label=None, strong=False, n=0, near=2, ev=0)      # namesakes, the nisba speaks against


def test_several_alike_is_no_reading_and_one_by_name_and_father_only_is_weak(alike):
    alike(widefit.kg_person(1, "سعيد بن محمد", ""), widefit.kg_person(2, "سعيد بن محمد", "سعيد بن محمد الثقفي", "الثقفي", ""),
          widefit.kg_person(3, "عمر بن محمد بن عراك", "أبو حفص عمر بن محمد الحضرمي", "الحضرمي", ""), widefit.kg_person(4, "عمر بن محمد", ""))
    got = widefit.like("سعيد بن محمد بن عبد الرحمن المخزومي")
    assert got["id"] == "kg:1" and got["ev"] == 2 and not got["strong"] and got["near"] == 1      # the bare record may be he; nothing more to tell
    got = widefit.like("أبو حفص عمر بن محمد")
    assert got["id"] is None and got["n"] == 2                                         # his kunya is no third thing: the other record has none to compare
    alike(widefit.kg_person(3, "عمر بن محمد بن عراك", "أبو حفص عمر بن محمد الحضرمي", "الحضرمي", ""))
    assert widefit.like("أبو علي عمر بن محمد بن عراك") is None                          # another kunya than the database gives him


def test_a_man_of_another_layer_than_the_neighbours_is_another(alike):
    alike(widefit.kg_person(1, "أحمد بن زهير بن حرب", "أحمد بن أبي خيثمة", "النسائي", "", "", 11))
    assert widefit.like("أحمد بن زهير بن حرب النسائي", 9, 0)["id"] == "kg:1"           # the narrator after him is of layer 9
    assert widefit.like("أحمد بن زهير بن حرب النسائي", 2, 0) is None                   # … of layer 2: too far
    assert widefit.like("أحمد بن زهير بن حرب النسائي", 0, 18) is None                  # the one before him is of layer 18


def test_like_is_the_middle_level_when_strong_a_suggestion_when_not_and_open_similar_when_several(monkeypatch):
    from icm.build import chain_narrators as cn
    wk = dict(rejected=set())
    def run(got, sugg=None, rejected=False, name="محمد بن مظفر بن موسى الحافظ"):
        monkeypatch.setattr(widefit, "like", lambda core, lo=0, hi=0: got)
        e = _place(name)
        if sugg:
            e["sugg"] = dict(id=sugg, rule="corpus_name", src="corpus")
        k = "محمد بن مظفر بن موسي"
        return identity._wide_like_links([(dict(wid="w", elems=[e]), None, [e], [k])], dict(rejected={(k, "kg:1")}) if rejected else wk), e
    one = dict(id="kg:1", label="x", n=1, near=0, ev=4, strong=True)
    n, e = run(one)
    assert n == 1 and e["auto"]["rule"] == "wide_like" and e["auto"]["prec"] == widefit.LIKE_PREC
    n, e = run(dict(one, strong=False, ev=3))
    assert n == 0 and e["sugg"]["rule"] == "wide_like_weak"
    n, e = run(dict(one, strong=False, ev=2))
    assert n == 0 and e["sugg"]["rule"] == "wide_like_name" and e["sugg"]["prec"] == widefit.LIKE_NAME_PREC      # the only man of that name and father
    n, e = run(dict(id=None, label=None, n=3, near=0, ev=0, strong=False))
    assert e["alike"] == 3 and cn.OPEN_WHY(e, []) == "open:similar"
    n, e = run(dict(id=None, label=None, n=0, near=2, ev=0, strong=False))
    assert "alike" not in e and cn.OPEN_WHY(e, []) == "open:unlisted"                   # namesakes the nisba speaks against: a man to add
    assert run(one, sugg="kg:2")[0] == 0 and run(one, sugg="kg:2")[1]["sugg"]["id"] == "kg:2"     # another rule's suggestion stands
    assert run(one, sugg="kg:1")[0] == 1                                                # the same man suggested (the usage tables learnt him here) is no bar
    assert run(dict(one, strong=False, ev=3), sugg="kg:1")[1]["sugg"]["rule"] == "corpus_name"
    n, e = run(one, rejected=True)
    assert n == 0 and e["alike"] == 1                                                   # the wiki refused him for this name


def test_the_person_made_for_a_name_no_database_has_anyone_like(monkeypatch):
    monkeypatch.setattr(identity, "NEW_PERSONS", {"رياح بن الفرج الدمشقي": ("wiki:aaa", "high"), "ابو حمزه الاسدي": ("wiki:bbb", "low"),
                                                   "عمر بن رافع": ("wiki:ccc", "medium")})
    def run(k, **more):
        e = dict(_place(k), **more)
        return identity._new_persons([(dict(wid="w", elems=[e]), None, [e], [k])]), e
    n, e = run("رياح بن الفرج الدمشقي")
    assert n == 1 and e["auto"] == dict(id="wiki:aaa", rule="new_person", n=1, tot=1, src="new_person", prec=0.9, conf="high")
    n, e = run("عمر بن رافع")
    assert n == 1 and e["auto"]["prec"] == 0.75 and e["auto"]["conf"] == "medium"
    n, e = run("ابو حمزه الاسدي")
    assert n == 0 and e["sugg"] == dict(id="wiki:bbb", rule="new_person_low", src="new_person", prec=0.5)       # not sure enough to be used unasked
    assert run("رياح بن الفرج الدمشقي", sugg=dict(id="kg:1", rule="corpus_full"))[0] == 0                   # only where nothing else spoke
    assert run("رياح بن الفرج الدمشقي", sugg=dict(id="wiki:aaa", rule="corpus_full"))[0] == 1               # (the usage tables learnt him from these places)
    assert run("ابو حمزه الاسدي", sugg=dict(id="wiki:bbb", rule="book_full"))[1]["sugg"]["rule"] == "book_full"
    assert run("رياح بن الفرج الدمشقي", alike=2)[0] == 0 and run("رياح بن الفرج الدمشقي", exact="kg:9")[0] == 0
    assert "new_person" in identity.AUTO_SRC_FA and "new_person_low" in identity.SUGG_FA and "wide_like" in identity.AUTO_SRC_FA


def test_a_name_that_is_a_read_name_but_for_dots_a_letter_or_an_epithet_is_suggested_its_person(monkeypatch):
    monkeypatch.setattr(identity, "LIKE_WRITTEN", {"غطيف بن الحارث الكندي": dict(id="kg:4", how="typo", like="غضيف بن الحارث الكندي")})
    monkeypatch.setattr(identity, "NEW_PERSONS", {"غطيف بن الحارث الكندي": ("wiki:aaa", "high")})
    e = _place("غطيف بن الحارث الكندي")
    assert identity._new_persons([(dict(wid="w", elems=[e]), None, [e], ["غطيف بن الحارث الكندي"])]) == 0
    assert e["sugg"] == dict(id="kg:4", rule="like_written", src="like_written", prec=0.7) and "auto" not in e      # before a person of his own
    e = dict(_place("غطيف بن الحارث الكندي"), auto=dict(id="kg:9", rule="twin"))
    identity._new_persons([(dict(wid="w", elems=[e]), None, [e], ["غطيف بن الحارث الكندي"])])
    assert "sugg" not in e and "like_written" in identity.SUGG_FA


def test_the_shipped_persons_made_by_rule_and_the_names_like_a_read_one():
    import json, os
    from narwiki.authors import AUTO_WHY, NARRATORS_AUTO_JSON, NARRATORS_JSON, auto_note, narrator_token
    if not os.path.exists(NARRATORS_AUTO_JSON):
        pytest.skip("no persons made by rule yet")
    ps = json.load(open(NARRATORS_AUTO_JSON, encoding="utf-8"))["persons"]
    hand = json.load(open(NARRATORS_JSON, encoding="utf-8"))["persons"]
    assert len({p["key"] for p in ps}) == len(ps) and not {p["key"] for p in ps} & {p["key"] for p in hand}
    assert all(p["id"] == "wiki:" + narrator_token(p["key"]) and p["conf"] in identity.NEW_PERSON_PREC and p["name"] and p["alias"] and p["why"] in AUTO_WHY and "اطمینان" in auto_note(p) for p in ps)
    spell = [a for p in ps for a in p["alias"]]
    assert len(spell) == len(set(spell))                                    # a written name is one person's
    assert not set(spell) & set(identity.MANUAL_NAMES) and not set(spell) & set(identity.MANUAL_WORDING) and not set(spell) & set(identity.LIKE_WRITTEN)
    assert all(v["id"].startswith(("kg:", "noor:", "wiki:")) and v["how"] in identity.LIKE_WRITTEN_PREC for v in identity.LIKE_WRITTEN.values())


def test_the_men_a_name_is_like_one_group_for_a_man_both_databases_hold(alike):
    alike(widefit.kg_person(1, "عبد الله بن نافع بن أبي نافع", "", "المخزومي"), widefit.noor_person(5, "عبد الله بن نافع بن أبي نافع المخزومي"),
          widefit.kg_person(2, "عبد الله بن نافع بن ثابت بن عبد الله بن الزبير"))
    gs = widefit.like_fits("عبد الله بن نافع")
    assert sorted(sorted(p["id"] for p in g) for g in gs) == [["kg:1", "noor:5"], ["kg:2"]]
    assert widefit.like("عبد الله بن نافع")["id"] is None                                 # (like counts the records: 3)
    assert [[p["id"] for p in g] for g in widefit.like_fits("عبد الله بن نافع الصايغ")] == [["kg:2"]]      # his nisba is not the Makhzumi's


def test_of_the_men_a_name_is_like_the_one_next_to_both_neighbours(monkeypatch):
    from icm import neighbours
    from icm.build import corpus_ctx
    wk = dict(rejected=set())
    groups = [[dict(id="kg:1")], [dict(id="kg:2"), dict(id="noor:7")], [dict(id="kg:3")]]
    monkeypatch.setattr(widefit, "like_fits", lambda core, lo=0, hi=0: groups)
    monkeypatch.setattr(widefit, "_index", ({}, {}))

    def run(teachers, students, table=None, sugg=None, k="عبد الله بن نافع الصايغ"):
        monkeypatch.setattr(neighbours, "around", lambda pid: ({"kg:10": (teachers, {}), "kg:20": ({}, students)}.get(pid, ({}, {}))))
        monkeypatch.setattr(corpus_ctx, "pair", lambda a, b: (table or {}).get((a, b), 0))
        s, t = dict(_place("مطرف"), exact="kg:10"), dict(_place("مالك"), exact="kg:20")
        e = dict(_place(k), alike=3)
        if sugg:
            e["sugg"] = dict(id=sugg, rule="corpus_pn", src="corpus")
        places = [s, e, t]
        return identity._alike_links([(dict(wid="w", elems=places), None, places, ["مطرف", k, "مالك"])], wk), e
    n, e = run({"kg:1": 4}, {"kg:1": 2})
    assert n == 1 and e["auto"]["rule"] == "alike_both" and e["auto"]["id"] == "kg:1" and e["auto"]["prec"] == identity.ALIKE_PREC
    n, e = run({}, {"noor:7": 1}, table={("kg:10", "kg:2"): 3})
    assert n == 1 and e["auto"]["id"] == "kg:2"                              # v02's own pairs on one side, the other record of the man on the other
    n, e = run({"kg:1": 4, "kg:3": 3}, {"kg:1": 2})
    assert n == 0 and e["sugg"]["rule"] == "alike_both_top"                  # another man next to the student too
    n, e = run({"kg:1": 40}, {})
    assert n == 0 and e["sugg"]["rule"] == "alike_one_side" and e["sugg"]["prec"] == identity.ALIKE_ONE_PREC
    assert "sugg" not in run({"kg:1": 4, "kg:3": 2}, {})[1]                  # one side, no clear lead
    assert run({"kg:1": 4}, {"kg:1": 2}, sugg="kg:2")[0] == 0                # a usage table reads it as another man
    assert run({"kg:1": 4}, {"kg:1": 2}, sugg="kg:1")[0] == 1                # … or as the same one (learnt from this rule's places)
    assert run({"kg:1": 4}, {"kg:1": 2}, k="عبد الله")[0] == 0               # (a full name only)
    groups.append([dict(id=f"noor:{next(iter(identity.INFALLIBLE_IDS))}")])
    monkeypatch.setattr(widefit, "like_fits", lambda core, lo=0, hi=0: groups)
    imam = groups[-1][0]["id"]
    assert run({"kg:1": 4, imam: 1}, {"kg:1": 2})[0] == 0                   # an Imam beside a neighbour: left to the reader
    assert run({"kg:1": 4}, {"kg:1": 2})[0] == 1                             # … not when he stands nowhere near
    assert "alike_both" in identity.AUTO_SRC_FA and {"alike_both_top", "alike_one_side"} <= set(identity.SUGG_FA)


def test_a_name_an_outside_dictionary_gives_beside_the_neighbour_is_a_suggestion(monkeypatch):
    k = "محمد بن زكريا المروروذي"
    monkeypatch.setattr(identity, "SOURCE_LINKS", {k: {"student|kg:5": ["kg:46753", ["tarikh_baghdad:1"]], "teacher|kg:6": ["kg:46753", ["itqan:9"]]}})

    def run(stu, tea, **more):
        s, t = dict(_place("عمر"), exact=stu), dict(_place("موسى"), exact=tea)
        e = dict(_place(k), **more)
        places = [s, e, t]
        return identity._source_links([(dict(wid="w", elems=places), None, places, ["عمر", k, "موسى"])]), e
    n, e = run("kg:5", "kg:99")
    assert n == 1 and e["sugg"] == dict(id="kg:46753", rule="source_entry", src="source", prec=identity.SOURCE_PREC, refs=["tarikh_baghdad:1"])
    assert run("kg:98", "kg:6")[0] == 1 and run("kg:98", "kg:99")[0] == 0     # the neighbour the entry names, on its side
    assert run("kg:5", "kg:6", sugg=dict(id="kg:1", rule="corpus_n"))[0] == 0 and run("kg:5", "kg:6", amb=["kg:2"])[0] == 0
    assert "source_entry" in identity.SUGG_FA


def test_the_shipped_source_links_are_ids_only():
    import json, os
    p = os.path.join(os.path.dirname(identity.__file__), "data", "source_links.json")
    if not os.path.exists(p):
        pytest.skip("no source links yet")
    links = json.load(open(p, encoding="utf-8"))["links"]
    assert links and all(s.split("|")[0] in ("student", "teacher") and v[0].split(":")[0] in ("kg", "noor") and v[1]
                         for got in links.values() for s, v in got.items())


def test_an_author_the_catalogue_check_leaves_open_is_read_by_hand(monkeypatch):
    monkeypatch.setattr(identity, "AUTHOR_HAND", {"امام هشتم علي بن موسي": {"id": "noor:4231"}, "كروهي از نويسندكان": {"group": True}, "نقله": {"wording": True}})

    def run(name):
        e = dict(name=name, raw=name, kind="collector", role="collector", cands=[])
        identity._collector(e, "shia")
        return e
    assert run("امام هشتم علی بن موسی ‌(ع)")["auto"]["id"] == "noor:4231" and run("امام هشتم علی بن موسی ‌(ع)")["auto"]["rule"] == "author_hand"
    assert run("گروهی از نویسندگان")["nobody"] == "author_group" and run("نقله")["frag"] == "wording"
    assert "author_hand" in identity.AUTO_SRC_FA


def test_the_shipped_author_hand_table_names_persons_groups_or_wording():
    assert identity.AUTHOR_HAND and all(("id" in v) + bool(v.get("group")) + bool(v.get("wording")) == 1 for v in identity.AUTHOR_HAND.values())
    assert all(v["id"].split(":")[0] in ("noor", "kg", "wiki") for v in identity.AUTHOR_HAND.values() if "id" in v)


def test_a_father_at_the_head_of_a_quoted_isnad_is_the_one_whose_teacher_follows(monkeypatch):
    saduq_f, ibrahim, barqi_f = identity.FIRST_FATHERS
    pairs = {saduq_f: {"noor:1": 500, "noor:3": 40}, ibrahim: {"noor:2": 300, "noor:3": 30}, barqi_f: {"noor:2": 4}}
    monkeypatch.setattr(identity.neighbours, "around", lambda pid: (pairs.get(pid, {}), {}))

    def run(nxt, death=1111, first=None):
        col = dict(_place("مجلسی"), kind="collector", role="collector", death=death)
        f = dict(_place("ابیه"), kind="relative")
        places = ([first] if first else []) + [f, dict(_place("سعد"), exact=nxt)]            # the place list leaves the author out
        return identity._first_father_links([(dict(wid="w", elems=[col] + places), None, places, [""] * len(places))]), f
    n, f = run("noor:1")
    assert n == 1 and f["auto"]["id"] == saduq_f and f["auto"]["rule"] == "father_by_teacher"
    assert run("noor:2")[1]["auto"]["id"] == ibrahim                          # 300 against 4
    assert run("noor:3")[0] == 0                                              # a teacher of two of them: left open
    assert run("noor:1", death=381)[0] == 0                                   # the author's own «حدثنا أبي» is his own father's
    assert run("noor:1", first=dict(_place("محمد بن عبد الله")))[0] == 0      # a son stands before it: his father, not a quoted author's
    monkeypatch.setattr(identity, "_father_of", lambda pid: "noor:77" if pid == "noor:660" else None)
    col, quoted, f = dict(_place("حر عاملی"), kind="collector", role="collector", death=1104), dict(_place("أحمد بن محمد بن عيسى"), kind="collector", role="collector", exact="noor:660"), dict(_place("ابیه"), kind="relative")
    places = [f, dict(_place("سعد"), exact="noor:1")]
    assert identity._first_father_links([(dict(wid="w", elems=[col, quoted] + places), None, places, ["", ""])]) == 1
    assert f["auto"]["id"] == "noor:77" and f["auto"]["rule"] == "father_of_prev"     # the quoted author's own father, not the three


def test_a_father_the_sons_line_names_by_his_known_by_name():
    people, post = widefit.make_index([
        widefit.kg_person(1, "عبد الله بن بريدة بن الحصيب بن عبد الله بن الحارث", "عبد الله بن بريدة الأسلمي"),
        widefit.kg_person(2, "عامر بن الحصيب بن عبد الله بن الحارث بن الأعرج", "بريدة بن الحصيب الأسلمي"),
        widefit.kg_person(3, "عامر بن الحصيب بن مالك", "عامر الليثي")])
    line = people["kg:1"]["L"][1:]
    assert widefit._father_known("kg:1", line, people, post) == ("kg:2", True)
    assert widefit._father_known("kg:1", line[:2], people, post) is None      # the father's name and one more: too little


def test_a_name_tagged_by_hand_in_the_same_hadith_elsewhere(monkeypatch):
    monkeypatch.setattr(identity, "SITE_TAGS", {"77": {"سفيان": "kg:3443"}})
    monkeypatch.setattr(identity, "TEXT_TWINS", {"77": {"سفيان": "kg:1", "وكيع": "kg:8280"}, "78": {"وكيع": "kg:8280"}})

    def run(hid, corpus="v02", **more):
        a, b = dict(_place("وكيع")), dict(_place("سفيان"), **more)
        places = [a, b]
        n = identity._site_links([(dict(wid="w", elems=places), dict(corpus=corpus, hid=hid), places, ["وكيع", "سفيان"])])
        return n, a, b
    n, a, b = run(77)
    assert n == 2 and b["auto"]["id"] == "kg:3443" and b["auto"]["rule"] == "site_tag"       # the site's tag before the KG twin's
    assert a["auto"] == dict(id="kg:8280", rule="text_twin", n=1, tot=1, src="text_twin", prec=identity.TEXT_TWIN_PREC)
    assert run(77, exact="kg:5")[2].get("auto") is None and run(79)[0] == 0 and run(77, corpus="kg")[0] == 0
    assert {"site_tag", "text_twin"} <= set(identity.AUTO_SRC_FA)


def test_a_written_name_with_its_father_may_be_a_person(alike):
    alike(widefit.kg_person(1, "محمد بن عمر بن محمد بن سالم", "", "الجعابي"), widefit.kg_person(2, "محمد بن عمر بن واقد", "", "الواقدي"),
          widefit.kg_person(3, "محمد بن علي بن عمر"))
    assert widefit.may_be("محمد بن عمر", "kg:1") == 1 and widefit.may_be("محمد بن عمر", "kg:2") == 1      # his name and his father
    assert widefit.may_be("أبو بكر محمد بن عمر الجعابي", "kg:1") == 2                                   # … and a third thing of his
    assert widefit.may_be("محمد بن عمر الجعابي", "kg:2") == 0                                           # the nisba is another man's
    assert widefit.may_be("محمد بن عمر", "kg:3") == 0                                                   # a father skipped
    assert widefit.may_be("محمد", "kg:1") == 0 and widefit.may_be("محمد بن عمر", "kg:9") == 0           # no father written; no such person


def test_of_the_men_the_book_has_beside_the_neighbours_the_one_the_name_may_be(monkeypatch):
    from icm.build import corpus_ctx
    wk = dict(rejected=set())
    monkeypatch.setattr(widefit, "_index", ({f"kg:{i}": dict(id=f"kg:{i}", L=[str(i)], F=[], KU=set(), A=set()) for i in range(1, 9)}, {}))
    monkeypatch.setattr(widefit, "_same", lambda a, b: {a["id"], b["id"]} == {"kg:1", "kg:4"})
    k = "محمد بن عمر القاضي"

    def run(after, before, how=None, first=False, **more):
        how = how or {"kg:1": 1, "kg:2": 1, "kg:4": 1}
        monkeypatch.setattr(widefit, "may_be", lambda core, pid: how.get(pid, 0))
        monkeypatch.setattr(corpus_ctx, "book_beside", lambda book, pid: ({"kg:10": (after, {}), "kg:20": ({}, before), "kg:30": (after, {})}.get(pid, ({}, {}))) if book == "b" else ({}, {}))
        author = dict(_place("المؤلف"), kind="collector", role="collector", exact="kg:30")
        s, t = dict(_place("ابو احمد"), exact="kg:10"), dict(_place("الفتح بن عمرو"), exact="kg:20")
        e = dict(_place(k), **more)
        places = [e, t] if first else [s, e, t]
        ks = [k, "الفتح بن عمرو"] if first else ["ابو احمد", k, "الفتح بن عمرو"]
        return identity._book_alike_links([(dict(wid="w", elems=[author] + places), dict(corpus="v02", hid=1, book="b"), places, ks)], wk), e
    n, e = run({"kg:1": 2, "kg:8": 9}, {"kg:4": 1})
    assert n == 1 and e["auto"] == dict(id="kg:1", rule="book_alike", n=3, tot=3, src="book_alike", prec=identity.BOOK_ALIKE_PREC)   # both records of the one man
    n, e = run({"kg:1": 2}, {})
    assert n == 0 and e["sugg"]["rule"] == "book_alike_side" and e["sugg"]["id"] == "kg:1"
    assert not run({"kg:1": 2, "kg:2": 1}, {})[1].get("sugg")                    # two men beside the one neighbour
    n, e = run({"kg:1": 4, "kg:2": 1}, {"kg:1": 1})
    assert n == 1 and e["auto"]["id"] == "kg:1"                                  # two men, one of them beside both, five times
    assert run({"kg:1": 2, "kg:2": 1}, {"kg:1": 1})[0] == 0                      # … fewer: left open
    n, e = run({"kg:1": 2}, {}, first=True)
    assert n == 0 and not e.get("sugg")                                          # the author alone before the first narrator: not by name and father only
    assert run({"kg:1": 2}, {}, how={"kg:1": 2}, first=True)[1]["sugg"]["rule"] == "book_alike_author"
    assert run({"kg:1": 2}, {"kg:1": 1}, first=True)[0] == 1                     # the author and the narrator after him
    assert run({"kg:1": 2}, {"kg:1": 1}, sugg=dict(id="kg:2", rule="corpus_n"))[0] == 0 and run({"kg:1": 2}, {"kg:1": 1}, amb=["kg:2"])[0] == 0
    n, e = run({"kg:1": 2}, {"kg:1": 1}, sugg=dict(id="kg:4", rule="book_full"))
    assert n == 1 and e["auto"]["rule"] == "book_alike" and "sugg" not in e      # what a usage table learnt from this rule's own place is no bar
    assert run({"kg:1": 2}, {}, sugg=dict(id="kg:1", rule="book_full"))[1]["sugg"]["rule"] == "book_full"      # beside one only: the suggestion stands
    assert run({"kg:1": 2}, {"kg:1": 1}, sugg=dict(id="kg:1", rule="adj"))[0] == 0
    imam = f"noor:{next(iter(identity.INFALLIBLE_IDS))}"
    assert run({imam: 5}, {imam: 5}, how={imam: 1})[0] == 0 and run({"kg:30": 5}, {"kg:30": 5}, how={"kg:30": 1})[0] == 0   # no Imam, no author of the chain
    assert "book_alike" in identity.AUTO_SRC_FA and {"book_alike_side", "book_alike_author"} <= set(identity.SUGG_FA)


def test_the_pairs_inside_a_book_with_its_author_before_the_first_narrator(tmp_path):
    import sqlite3
    from icm import config, corpus
    from icm.build import corpus_ctx as cc
    src = str(tmp_path / "v02.sqlite")
    db = sqlite3.connect(src)
    db.executescript("create table hadith(book text); create table chain_narrator(hrow int, aid text, seq int, role text, k text, pid text, tier text, kind text, rule text);")
    chains = {1: ("b1", [("collector", "wiki:a", "exact", None), ("narrator", "kg:1", "auto", "name"), ("narrator", None, "frag", "wording"), ("narrator", "kg:2", "exact", None)]),
              2: ("b1", [("collector", "wiki:a", "exact", None), ("narrator", "kg:1", "auto", "book_alike"), ("narrator", "kg:2", "exact", None)]),
              3: ("b2", [("narrator", "kg:1", "auto", "name"), ("narrator", "kg:3", "suggested", "adj"), ("narrator", "kg:2", "exact", None)])}
    for h, (b, pl) in chains.items():
        db.execute("insert into hadith values (?)", (b,))
        for seq, (role, pid, tier, rule) in enumerate(pl):
            db.execute("insert into chain_narrator values (?,?,?,?,?,?,?,?,?)", (h, "a", seq, role, "x", pid, tier, "name", rule))
    db.commit()
    old = (config.NAMES_DB, corpus._books_meta)
    config.NAMES_DB = str(tmp_path / "names.sqlite")
    corpus._books_meta = {}
    try:
        cc.build(src=src, log=lambda *a: None)
        assert cc.book_beside("b1", "kg:1") == ({"kg:2": 1}, {"wiki:a": 1})         # the frag skipped, the rule's own place left out
        assert cc.book_beside("b1", "wiki:a") == ({"kg:1": 1}, {})
        assert cc.book_beside("b2", "kg:1") == ({}, {}) and cc.book_beside("b9", "kg:1") == ({}, {}) and cc.book_beside("b1", None) == ({}, {})
    finally:
        config.NAMES_DB, corpus._books_meta = old
        cc._META.clear()


def test_a_person_the_same_hadith_writes_another_way_is_the_middle_level(monkeypatch):
    monkeypatch.setattr(identity, "SITE_TAGS", {})
    monkeypatch.setattr(identity, "TEXT_TWINS", {"77": {"وكيع": "kg:8280"}})
    monkeypatch.setattr(identity, "TWIN_LIKE", {"77": {"وكيع": "kg:1", "محمد بن علي": "noor:5486"}})
    a, b = _place("وكيع"), dict(_place("محمد بن علي"), sugg=dict(id="kg:9", rule="adj"))
    n = identity._site_links([(dict(wid="w", elems=[a, b]), dict(corpus="v02", hid=77), [a, b], ["وكيع", "محمد بن علي"])])
    assert n == 2 and a["auto"]["rule"] == "text_twin" and a["auto"]["id"] == "kg:8280"       # the same written name first
    assert b["auto"] == dict(id="noor:5486", rule="twin_like", n=1, tot=1, src="twin_like", prec=identity.TWIN_LIKE_PREC) and "sugg" not in b
    assert "twin_like" in identity.AUTO_SRC_FA


def test_the_shipped_twin_like_table_is_ids_only():
    import json, os
    p = os.path.join(os.path.dirname(identity.__file__), "data", "twin_like.json")
    if not os.path.exists(p):
        pytest.skip("no twin-like table yet")
    tags = json.load(open(p, encoding="utf-8"))["tags"]
    assert tags and all(h.isdigit() and v.split(":")[0] in ("kg", "noor", "wiki") for h, got in tags.items() for v in got.values())


def test_the_hand_tag_files_name_the_copy_each_person_was_read_from():
    import json, os
    for f in ("site_tags.json", "text_twins.json", "twin_like.json"):
        p = os.path.join(os.path.dirname(identity.__file__), "data", f)
        if not os.path.exists(p):
            continue
        d = json.load(open(p, encoding="utf-8"))
        assert all(k in d["tags"].get(h, {}) and r.split(":")[0] in ("kg", "site", "v02") for h, got in d["refs"].items() for k, r in got.items())
        assert sum(len(v) for v in d["refs"].values()) >= 0.9 * sum(len(v) for v in d["tags"].values())
    assert identity.TAG_REFS["twin_like"]


def test_a_place_the_researcher_read_is_found_by_its_chain_and_place_and_written_name(monkeypatch):
    monkeypatch.setattr(identity, "GPT_PLACES", {"v02:9#t": {"1": ["ابيه", "auto", "noor:203", 7], "2": ["احمد", "cited", "kg:488", 8],
                                                             "3": ["محمد", "sugg", "kg:5", 9], "4": ["صالح", "wording", None, 10],
                                                             "5": ["علي", "auto", "noor:1", 11]}})
    els = [dict(_place(w), i=i + 40) for i, w in enumerate(["ابيه", "احمد", "محمد", "صالح", "عمر"])]   # ``i`` is no position
    els[0]["kind"] = "relative"
    col = dict(_place("الكليني"), kind="collector", i=0)
    n = identity._gpt_places([(dict(aid="v02:9#t", wid="w", elems=[col] + els), None, els, ["ابوه", "احمد", "محمد", "صالح", "عمر"])])
    assert n == 2
    assert els[0]["auto"] == dict(id="noor:203", rule="gpt_research", n=1, tot=1, src="gpt_research", prec=identity.GPT_PREC, ev=dict(research="hadi:7"))
    assert els[1]["auto"]["rule"] == "gpt_cited" and els[2]["sugg"]["rule"] == "gpt_research_unsure" and "auto" not in els[2]
    assert els[3]["frag"] == "gpt_wording" and els[3]["cands"] == []
    assert "auto" not in els[4]                                     # another written name stands there now: the reading is not his
    # (a relative's key in the list is the table's «ابيه», the rules' key «ابوه»: either holds)


def test_the_researcher_s_rows_give_a_person_only_when_settled_and_not_held():
    from icm.build.gpt_research import use_of
    r = dict(decision="identified", proposed_database_id="kg:7912", identity_settled="yes", application_status="checked_applies", occurrence_role="transmitter")
    assert use_of(r) == ("auto", "kg:7912")
    assert use_of(dict(r, occurrence_role="quoted_source_compiler")) == ("cited", "kg:7912")
    assert use_of(dict(r, application_status="review_completed_single_id_held")) == ("sugg", "kg:7912")
    assert use_of(dict(r, decision="provisional")) == ("sugg", "kg:7912")
    assert use_of(dict(r, proposed_database_id="kg:1; noor:2")) == (None, None)
    assert use_of(dict(r, decision="source_name_only", proposed_database_id="")) == (None, None)
    assert use_of(dict(r, decision="non_narrator")) == ("wording", None)


def test_the_shipped_research_table_is_ids_only():
    import json, os
    p = os.path.join(os.path.dirname(identity.__file__), "data", "gpt_research.json")
    if not os.path.exists(p):
        pytest.skip("no research table yet")
    pl = json.load(open(p, encoding="utf-8"))["places"]
    assert pl and all(i.isdigit() and u in ("auto", "cited", "sugg", "wording") and (pid is None) == (u == "wording")
                      and (pid is None or pid.split(":")[0] in ("kg", "noor", "wiki"))
                      for got in pl.values() for i, (k, u, pid, rec) in got.items())
