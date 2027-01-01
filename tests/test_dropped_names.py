"""Identify 64: names that stood in the isnad and got no place."""
import pytest
from icm import identity, names
from icm.sanad_parse import parse


def got(t):
    return [e["name"] for e in parse(t)["elems"]]


def test_a_bracket_that_tells_is_part_of_the_isnad():
    assert got("محمد بن يعقوب عن عمرو بن شمر ، [عن جابر ] ، عن أبي جعفر") == ["محمد بن یعقوب", "عمرو بن شمر", "جابر", "ابی جعفر"]
    assert got("علي بن إبراهيم ( عن أبيه ) عن هارون بن مسلم") == ["علی بن ابراهیم", "ابیه", "هارون بن مسلم"]


def test_other_brackets_stay_out():
    assert got("حدثنا محمد [بجاد] عن علي") == ["محمد", "علی"]
    assert got("أحمد بن محمد ( عن أبيه خ ل ) عن علي") == ["احمد بن محمد", "علی"]      # another manuscript's reading


def test_the_isnad_of_a_commentary_stands_in_brackets():
    t = "قوله ( حدثنا يوسف بن سليمان ) أبو عمرو البصري صدوق من العاشرة ( عن القعقاع ) هو ابن حكيم ( عن أبي صالح ) هو السمان"
    assert got(t)[-3:] == ["یوسف بن سلیمان", "القعقاع", "ابی صالح"]


@pytest.mark.parametrize("t,last", [("عنقه ( حم د ك عن أبي ذر", "ابی ذر"), ("مسكرا ( م - عن بريدة", "بریده"), ("إبراهيم ( بن محمد عن محمد بن المنكدر", "محمد بن المنکدر"), ("وله عن جابر ( بن سمرة", "جابر بن سمره")])
def test_an_open_bracket_that_does_not_tell_changes_nothing(t, last):
    assert got(t)[-1] == last


@pytest.fixture
def words(monkeypatch):
    """A small vocabulary in place of the names file (tests do not depend on what is built on the machine)."""
    v = {names.written_key(w): n for w, n in dict(ثابت=900, أبي=9000, صخرة=20, علي=9000, طالب=900, محمد=9000, مسلم=900, سليمان=900, حرب=300, عارم=155, وعارم=29, الفضل=900, سعد=900, وقاص=382, بزرج=12).items()}
    monkeypatch.setattr(names, "vocab", lambda: v)
    monkeypatch.setattr(names, "is_usual", lambda k, *a: False)


def test_a_man_nobody_knows_between_two_men(words, monkeypatch):
    monkeypatch.setattr(identity, "_skipped_name", lambda e: e["name"] if {"بن", "ابی"} & set(e["name"].split()) else None)
    p = lambda t: parse(t)["elems"]
    told = lambda t: identity._told_between(p(t), 1)
    assert told("عن ثابت بن أبي صخرة عن الرعلي عن علي بن أبي طالب") == "الرعلی"
    assert told("عن محمد بن مسلم عن بزرج عن علي بن أبي طالب") == "بزرج"
    assert told("عن محمد بن مسلم عن الثقات عن علي بن أبي طالب") is None
    assert told("عن محمد بن مسلم عن الرعلي") is None                   # nobody tells it from him


def test_the_second_man_after_a_glued_and(words):
    assert identity.clean_parts("سلیمان بن حرب وعارم بن الفضل") == ["سلیمان بن حرب", "عارم بن الفضل"]
    assert identity.clean_parts("سعد بن ابی وقاص") == ["سعد بن ابی وقاص"]


def test_a_bracket_with_words_of_telling_is_no_title():
    assert got("عن ابن عباس [رضي الله عنهما] قال") == ["ابن عباس"]
    assert got("[حدثنا] أحمد قال: حدثنا الحسن") == ["احمد", "الحسن"]
    assert got("عن أحمد بن [محمد عن] الحسين بن برة") == ["احمد بن محمد", "الحسین بن بره"]
    assert got("عن عباس بن [سهل بن] سعد الأنصاري") == ["عباس بن سهل بن سعد الانصاری"]
    assert parse("كا، [الكافي] ، محمد بن يحيى عن أحمد")["quoted_work"] == "الكافي"


@pytest.fixture
def men(monkeypatch):
    from icm import fill
    v = {names.written_key(w): n for w, n in dict(زرارة=900, بكير=300, أعين=300, الفضيل=300, يسار=300, بن=9000, محمد=9000, مسلم=900, غالب=90, هذيل=60, سالم=900, علي=9000).items()}
    monkeypatch.setattr(names, "vocab", lambda: v)
    monkeypatch.setattr(names, "is_usual", lambda k, *a: False)
    monkeypatch.setattr(fill, "_known", lambda w, usual=False: " ".join(w) in {"بکیر", "محمد بن مسلم", "زراره", "سالم"})
    return lambda t, conj=True: [" ".join([h] + t.split()[a + 1:b]) for a, b, h in fill.listed(t.split(), 0, len(t.split()), conj)]


def test_every_man_of_a_list_is_a_man(men):
    assert men("و بکیر ابنی اعین و الفضیل بن یسار و محمد بن مسلم") == ["بکیر", "الفضیل بن یسار", "محمد بن مسلم"]
    assert men("وبکیر ومحمد بن مسلم وغیرهم") == ["بکیر", "محمد بن مسلم"]
    assert men("سالم و غالب بن هذیل", False) == ["سالم", "غالب بن هذیل"]          # built like a name, though nobody has written it so


def test_one_word_that_is_no_name_and_it_is_no_list(men):
    assert men("و بکیر و لفظه للاول") == []
    assert men("بکیر و محمد بن مسلم") == []                          # after a man of the chain a list goes on with «و»
