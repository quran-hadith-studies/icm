"""The marks by which al-Suyuti's works, the Kanz and Jami' ahadith al-Shi'a name their sources (data/sigla.json, identity._with_sigla)."""
import pytest

from icm import identity as I


def head(book, sanad, matn=""):
    return [p for _, p in I.sigla_head(dict(book=book, sanad=sanad, matn=matn))[0]]


@pytest.mark.parametrize("sanad,want", [
    ("حم طب عن ابن عباس", ["kg:488", "kg:18570"]),
    ("طب وابن عساكر عن أنس", ["kg:18570", "kg:46607"]),
    ("قط في الافراد عن أم الدرداء", ["kg:24549"]),
    ("حم ق عن قتيلة", ["kg:488"]),                                       # «ق» is not one book in the Kanz
    ("ت حسن غريب عن أبي هريرة", ["kg:30371"]),
    ("ع والحاكم في الكنى عن أنس", ["kg:10025"]),                          # Abu Ahmad al-Hakim, not the author of the Mustadrak
    ("عن طاووس قال", []), ("رسول الله ص عن جبريل", []), ("ابن عساكر عن أنس", [])])
def test_kanz(sanad, want):
    assert head("rezwan36240", sanad) == want


def test_behind_the_text():
    assert head("rezwan36240", "عن الحسن", "أنه كان يصلي ويداه في أكمامه. ( عب") == ["kg:4533"]
    assert head("rezwan36240", "عن الحسن", "وكان ذلك ( يوم الجمعة )") == []


def test_fath_kabir():
    assert head("rezwan35880", "د بما شاء ) ) ( د ت حب ) عن فضالة بن عبيد") == ["kg:3567", "kg:30371", "kg:28916"]
    assert head("rezwan35880", "ق دن ) عن البراء ز )") == ["kg:6817", "kg:7457", "kg:3567", "kg:9880"]


@pytest.mark.parametrize("sanad,want", [
    ("كا ج - حميد بن زياد عن الحسن", ["noor:5717"]), ("يب - صا - الحسين بن سعيد عن فضالة", ["noor:5102"]), ("يب ج فقيه - عامر بن عبد الله", ["noor:5102", "noor:5507"]),
    ("أمالي ابن الشيخ - حدثنا أبو علي", ["noor:1201"]), ("علي - بن إبراهيم عن أبيه", []), ("علي بن إبراهيم عن أبيه", [])])
def test_burujirdi(sanad, want):
    assert head("rezwan41530", sanad) == want


def test_other_books_are_left_alone():
    assert head("rezwan12630", "حم طب عن ابن عباس") == []


def chain(names):
    return dict(elems=[I._elem(0, "x", None, role="collector")] + [I._elem(k + 1, n, "عن") for k, n in enumerate(names)], flags=[], source="text")


def test_places_keep_their_numbers():
    ch = I._with_sigla(chain(["حم طب", "ابن عباس"]), dict(book="rezwan36240", sanad="حم طب عن ابن عباس", matn=""))
    assert [(e["i"], e.get("exact")) for e in ch["elems"]] == [(0, None), (490, "kg:488"), (491, "kg:18570"), (2, None)]
    ch = I._with_sigla(chain(["یب صا الحسین بن سعید", "فضاله"]), dict(book="rezwan41530", sanad="يب صا - الحسين بن سعيد عن فضالة", matn=""))
    assert [(e["i"], e["name"]) for e in ch["elems"]][1:] == [(490, "یب"), (1, "الحسین بن سعید"), (2, "فضاله")]
