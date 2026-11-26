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
