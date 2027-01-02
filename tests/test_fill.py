"""icm/fill.py: names of an isnad that no place of its chain covers (identify 61). The cases are real isnads of v02."""
import pytest

from icm import fill, identity, names
from icm.text import norm


WRITTEN = {names.written_key(x) for x in (
    "جابر الجعفي", "أبو جعفر محمد بن علي", "محمد بن علي", "أبو جعفر", "أبو عبد الله", "أبو الحسن", "عبيد الله بن علي الحلبي", "يزيد بن عبد الملك", "المفضل بن صالح", "كثير بن زيد", "محمد بن عيسى",
    "أبو بكر بن إسحاق", "عمران بن حصين", "زيد بن علي", "محمد بن مسلم", "أبو حنيفة", "أبو هريرة", "علي بن محمد", "سعيد بن جبير", "ابن عباس", "سعيد بن المسيب")}
USUAL = WRITTEN | {names.written_key(x) for x in ("سفيان", "السكوني", "الحسن", "عائشة", "محمد", "علي", "أحمد", "مثنى بن عبد السلام")}


@pytest.fixture(autouse=True)
def _names(monkeypatch):
    """A small list of written names (the real one is built on the machine)."""
    monkeypatch.setattr(names, "is_written", lambda k: k in USUAL)
    monkeypatch.setattr(names, "is_usual", lambda k, one=200, more=2: k in USUAL)


def free(sanad, places, **kw):
    toks = [y for t in norm(sanad).split() for y in fill.parts(t)]
    spans = fill.lay([fill.spelled(t)[0] for t in toks], [fill.words(p) for p in places])
    return [(g["name"], g["after"], g["how"]) for g in fill.uncovered(toks, spans, [names.written_key(p) for p in places], **kw)]


def test_abd_al_salam_is_a_name_not_a_greeting():
    """«عبد السلام»: the second word is no honorific, so the man between two others is seen."""
    got = free("عن منصور بن حازم عن مثنى بن عبد السلام عن كرب الصيرفي", ["منصور بن حازم", "كرب الصيرفي"])
    assert [g[0] for g in got] == [norm("مثنى بن عبد السلام")]


def test_an_imam_hidden_in_praise():
    got = free("عن جابر الجعفي قال حدثني وصي الوصيين و وارث علم النبيين و ابن سيد المرسلين أبو جعفر محمد بن علي باقر علم النبيين عن أبيه عن جده",
               ["جابر الجعفي", "أبيه", "جده"])
    assert got == [(norm("أبو جعفر محمد بن علي"), 0, "praise")]


def test_the_second_imam_of_a_pair():
    s = "عن عبيد الله بن علي الحلبي عن أبي جعفر و أبي عبد الله عليهما السلام قالا"
    assert [g[0] for g in free(s, ["عبيد الله بن علي الحلبي", "أبي جعفر"])] == [norm("أبي عبد الله")]


def test_a_man_beside_another_though_his_name_stands_elsewhere():
    s = "عن يزيد بن عبد الملك عن أبي جعفر و أبي عبد الله عليهم السلام و عن المفضل بن صالح عن أبي عبد الله عليه السلام قال"
    P = ["يزيد بن عبد الملك", "أبي جعفر", "المفضل بن صالح", "أبي عبد الله"]
    assert free(s.replace("أبي عبد الله عليهم", "أبي الحسن عليهم"), P)[0][0] == norm("أبي الحسن")


@pytest.mark.parametrize("sanad,places", [
    ("سألت أبا داود عن كثير بن زيد فقال ثقة", []),                                  # one asked about
    ("قال أحمد و عبد الله ابنا محمد بن عيسى عن أبيهما", ["أحمد", "عبد الله"]),     # «ابنا»: the two sons of
    ("محمد بن إبراهيم بن هاشم سنة سبع و ثلاث مائة قال حدثني أبي", ["محمد بن إبراهيم بن هاشم", "أبي"]),
])
def test_no_narrators(sanad, places):
    assert free(sanad, places) == []


def test_two_isnads_read_as_one_man():
    keys = [fill.spelled(t)[0] for t in norm("ثنا أبو حذيفة ثنا سفيان وحدثنا أبو بكر بن إسحاق أنبأ أبو المثنى").split()]
    a, b = fill.two_men(keys, fill.words("سفيان أبو بكر بن إسحاق"))
    assert keys[a:b] == [norm("سفيان")]
    assert fill.two_men(keys, fill.words("أبو بكر بن إسحاق")) is None


@pytest.mark.parametrize("words,name", [
    ("حديث عمران بن حصين", "عمران بن حصين"), ("زيد بن علي و هو آخذ بشعره", "زيد بن علي"), ("في رواية السكوني", "السكوني"), ("محمد بن مسلم", None), ("ذكر أبو حنيفة", "أبو حنيفة")])
def test_a_name_inside_wording(words, name):
    w = norm(words).split()
    cut = fill.trimmed(w)
    assert (cut and " ".join(w[cut[0]:cut[1]])) == (name and norm(name))
    if words.startswith("ذكر"):
        assert fill.trimmed(w, first=False) is None


@pytest.mark.parametrize("matn,want", [
    ("أنه سمع أبا هريرة يقول قال رسول الله", ["أبا هريرة"]),
    ("سئل الحسن عن ذلك فقال لا بأس", ["الحسن"]),
    ("دخلت على عائشة فقالت", ["عائشة"]),
    ("حدثنا علي بن محمد عن سعيد بن جبير عن ابن عباس قال", ["علي بن محمد", "سعيد بن جبير", "ابن عباس"]),
    ("سألت أبا عبد الله عليه السلام عن رجل طاف بين الصفا و المروة", ["أبا عبد الله"]),      # (the man asked about is no narrator)
    ("عن رجل طاف بين الصفا و المروة ستة أشواط", []),
    ("سأل رجل سعيد بن المسيب عن رجل نذر نذرا", []),
])
def test_the_isnad_goes_on_in_the_text(matn, want):
    assert [m["name"] for m in fill.goes_on(norm(matn).split())] == [norm(x) for x in want]


def test_ali_is_not_the_preposition():
    w = norm("أبو محمد الحسن بن علي بن محمد بن علي بن موسى").split()
    assert fill._long(w)


def test_a_book_that_goes_by_its_author():
    assert identity.not_a_narrator("زيد بن علي") is None
    assert identity.not_a_narrator("التهذيب") == "work"


def chain(*men):
    return {"elems": [identity._elem(i, n, "عن", "name", raw=n) for i, n in enumerate(men, 1)], "flags": []}


def test_a_man_who_has_his_place_is_not_put_in_again():
    # his place is laid on the first words of «محمد بن الحسن بن شمون», so the words that are really his looked free
    ch = chain("علي بن محمد", "سهل بن زياد", "محمد بن الحسن", "سهل بن زياد", "محمد بن الحسن بن شمون")
    s = "وَ عَنْهُ : عَنْ علي بن محمد ، و محمد بن الحسن ، عن سهل بن زياد ، عن محمد بن الحسن بن شمون"
    assert not [e for e in identity._filled([ch], {"sanad": s})[0]["elems"] if e.get("filled")]


@pytest.mark.parametrize("word,death,rule", [("رواه", 327, None), ("رواه", 911, "cited_collector"), ("أخرجه", 327, "cited_collector")])
def test_nobody_cites_an_author_who_was_not_born(word, death, rule):
    e = identity._elem(1, "أبو نعيم", None, "name", raw="أبو نعيم")
    identity._said_here([({"elems": [e]}, {"sanad": f"حديث {word} أبو نعيم عن سفيان", "death": death}, [e], ["", ""])])
    assert (e.get("auto") or {}).get("rule") == rule


def test_the_books_author_named_in_his_own_isnad():
    ch = chain("ابن عباس من طريق سعيد بن جبير")
    ch["elems"].insert(0, identity._elem(0, "أحمد بن موسى ابن عباس الأصفهاني", None, "collector", role="collector"))
    got = [e["name"] for e in identity._filled([ch], {"sanad": "ابن عباس، من طريق سعيد بن جبير، قال"})[0]["elems"]]
    assert got[1:] == [norm("ابن عباس"), norm("سعيد بن جبير")]
