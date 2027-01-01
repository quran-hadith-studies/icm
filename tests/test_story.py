"""Whom the first words of a text tell of (icm/story.py)."""
import pytest

from icm import story

SEEN = [("رأيت أبا أمامة يمسح على العمامة", "ابا امامه"), ("أن رجلا أتى ابن عمر فقال إن فلانا يقرأ عليك السلام", "ابن عمر"), ("دخلت على عائشة وعليها درع قطري", "عایشه"),
        ("قلت لابن عباس إن نوفا البكالي يزعم", "ابن عباس"), ("كنت جالسا عند علي عليه السلام إذ جاء أبو مسعود", "علی"), ("أَنَّهُ سَأَلَ زَيْدَ بْنَ ثَابِتٍ عَنِ النَّجْمِ", "زید بن ثابت")]
NOT = ["رَأَيْتُ عَلَى أَبِي قَتَادَةَ مِطْرَفَ خَزٍّ", "أتيت النبي صلى الله عليه وسلم فقلت", "أن رجلا سأل رسول الله صلى الله عليه وسلم", "إن عليا راية الهدى", "كان عمر أول شيء يقع منه ركبتاه", "دخلت على رجل من أصحابنا", ""]


@pytest.mark.parametrize("text,name", SEEN)
def test_the_one_he_met(text, name):
    assert story.met(text, "نافع")["name"] == name


@pytest.mark.parametrize("text", NOT)
def test_a_story_is_no_link(text):
    assert story.met(text, "نافع") is None


def test_behind_a_companion_only_what_he_did_himself():
    assert story.met("رأيت عمر وهو يومئذ أمير المؤمنين", "انس") and not story.met("جاء العباس إلى رسول الله", "جابر") and not story.met("أن امرأة دخلت على عائشة", "انس بن مالك")


def test_taken_back_when_he_adds_nobody():
    from icm import identity
    a, b = dict(name="ابو عبد الرحمن", auto=dict(id="kg:1")), dict(name="ابن مسعود", story=True, sugg=dict(id="kg:1"))
    ch = dict(elems=[a, b])
    assert identity._story_once([(ch, None, [a, b], None)]) == 1 and ch["elems"] == [a]
    c = dict(name="ابن عمر", story=True, sugg=dict(id="kg:2")); ch = dict(elems=[a, c])
    assert identity._story_once([(ch, None, [a, c], None)]) == 0 and len(ch["elems"]) == 2


@pytest.mark.parametrize("text,name", [("قَالَ عُمَرُ: «أَنَا فِئَةُ كُلِّ مُسْلِمٍ»", "عمر"), ("قال: قال لي أبو هريرة إن استطعت أن تموت فمت", "ابو هریره"), ("كان معاذ بن جبل، يقول في النخل", "معاذ بن جبل"),
                                       ("كان ابن عباس رضي الله عنهما يقول إن النبي", "ابن عباس"), ("قالت عائشة رضي الله عنها: لما نزلت", "عایشه"), ("قَالَ عَلِيٌّ: «الْعُمْرَى وَالرُّقْبَى سَوَاءٌ»", "علی"),
                                       ("قال قال ابن عباس المني يغتسل منه", "ابن عباس")])
def test_the_speaker_of_the_text(text, name):
    assert story.said(text)["name"] == name


@pytest.mark.parametrize("text", ["قال معاوية لأبي الطفيل كيف وجدك على علي", "قال المقداد يوم بدر", "قال معاذ بن جبل يا رسول الله ما التوبة النصوح", "كان عمر إذا بعث عماله", "قال رسول الله صلى الله عليه وسلم",
                                  "قال رجل من القوم", "قال عمر بن الخطاب لعبد الرحمن بن عوف", "قال أبو القاسم صلى الله عليه وسلم سموا باسمي", "قال أبو القاسم من لا يرحم لا يرحم", "قال قيس بن عباد لعلي: أمرك هذا", "قال الحسن لأخيه الحسين عليهما السلام"])
def test_talk_inside_a_story_is_no_link(text):
    assert story.said(text) is None


def test_the_speaker_only_behind_a_man_who_is_no_imam():
    from icm import identity
    ch = lambda last: dict(elems=[dict(i=1, name="حماد", kind="name"), dict(i=2, name=last, kind="name", imam_hint=("6" if last == "ابی عبد الله" else None))], flags=[])
    rec = dict(sanad="", matn="قال عمر أنا فئة كل مسلم")
    assert identity._with_story(ch("مجاهد"), rec)["elems"][-1]["name"] == "عمر" and len(identity._with_story(ch("ابی عبد الله"), rec)["elems"]) == 2


def test_the_speaker_behind_an_imam_found_by_his_id_goes():
    from icm import identity
    a, b = dict(name="ابی عبد الله", exact="noor:2107"), dict(name="عمر", story=True, said=True, sugg=dict(id="kg:5913")); ch = dict(elems=[a, b])
    assert identity._story_once([(ch, None, [a, b], None)]) == 1 and ch["elems"] == [a]
    a = dict(name="مجاهد", exact="kg:7000"); ch = dict(elems=[a, b])
    assert identity._story_once([(ch, None, [a, b], None)]) == 0


def test_a_name_that_goes_on_is_another_man(monkeypatch):
    text = "قال أبو بكر الحميدي في حديث عروة"                       # (the tests run without the names file)
    assert story.said(text)
    monkeypatch.setattr(story.names, "is_written", lambda k: k == story.names.written_key("أبو بكر الحميدي"))
    assert story.said(text) is None
