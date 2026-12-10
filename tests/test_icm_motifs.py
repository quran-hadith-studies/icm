"""The motifs of the tree's texts (icm.motifs): shared runs of words, whatever the parts."""
from icm import motifs

A = "انما الاعمال بالنیات وانما لکل امرئ ما نوی"
B = "إنما الأعمال بالنيات وإنما لكل امرئ ما نوى"          # the same words, spelled differently


def coloured(out, texts, wid):
    """{word of the text: motif id} for the coloured words."""
    got = {}
    for a, b, m, _ in out["marks"].get(wid, []):
        for w in texts[wid][a:b].split():
            got[w] = m
    return got


def run(texts, **kw):
    return motifs.build(texts, **kw)


def test_same_wording_has_one_motif_whatever_the_spelling():
    t = {"a": A, "b": B}
    out = run(t)
    assert len(out["motifs"]) == 1
    assert out["motifs"][0]["hue"] == 0 and out["motifs"][0]["texts"] == 2
    assert set(coloured(out, t, "a").values()) == {0} == set(coloured(out, t, "b").values())
    assert len(coloured(out, t, "b")) == len(B.split())


def test_a_variant_of_one_witness_stays_uncoloured_and_does_not_cut_the_motif():
    t = {"a": A, "b": A, "c": A.replace("بالنیات", "بالقصود")}
    out = run(t)
    got = coloured(out, t, "c")
    assert "بالقصود" not in got
    assert got["الاعمال"] == got["امرئ"] == coloured(out, t, "a")["بالنیات"]
    assert len(out["motifs"]) == 1


def test_a_reading_two_witnesses_share_has_its_own_colour():
    main = "اذا مات ابن ادم انقطع عنه عمله الا من ثلاث صدقه جاریه"
    other = "اذا مات ابن ادم لم یبق له شیء بعده الا من ثلاث صدقه جاریه"
    t = {"a": main, "b": main, "c": main, "d": other, "e": other}
    out = run(t)
    a, d = coloured(out, t, "a"), coloured(out, t, "d")
    assert d["یبق"] == d["شیء"] == coloured(out, t, "e")["یبق"]
    assert d["یبق"] != a["انقطع"]
    assert d["مات"] == a["مات"] and d["صدقه"] == a["صدقه"]


def test_a_moved_passage_keeps_its_motif():
    x, y = "طلب العلم فریضه علی کل مسلم", "اطلبوا الحوائج عند حسان الوجوه"
    t = {"a": f"{x} {y}", "b": f"{y} {x}"}
    out = run(t)
    a, b = coloured(out, t, "a"), coloured(out, t, "b")
    assert a["العلم"] == b["العلم"] and a["الحوائج"] == b["الحوائج"] and a["العلم"] != a["الحوائج"]


def test_formula_words_alone_make_no_motif():
    t = {"a": "قال رسول الله صلی الله علیه وآله النظافه نصف", "b": "قال رسول الله صلی الله علیه وآله الحیاء خیر"}
    assert run(t) == dict(motifs=[], marks={})


def test_a_frequent_word_does_not_tie_its_phrases_together():
    """«الله» ends several phrases; each phrase is still matched as its own, also where the order differs."""
    x, y, z = "الزائد فی کتاب الله", "المکذب بقدر الله", "التارک لسنتی"
    t = {"a": f"{x} {y} {z}", "b": f"{x} {y} {z}", "c": f"{y} {x} {z}", "d": f"{z} {y} {x}"}
    out = run(t)
    for w in t:
        got = coloured(out, t, w)
        assert {"الزائد", "کتاب", "المکذب", "بقدر", "التارک", "لسنتی"} <= set(got), (w, got)
        assert len({got["کتاب"], got["بقدر"], got["لسنتی"]}) == 3
    assert coloured(out, t, "a")["بقدر"] == coloured(out, t, "d")["بقدر"]


def test_an_honorific_alone_is_no_motif():
    assert run({"a": "ان الله عز وجل یحب الرفق", "b": "فقال الله عز وجل للملائکه"}) == dict(motifs=[], marks={})


def test_a_text_of_its_own_and_a_single_text_have_no_colour():
    assert run({"a": A}) == dict(motifs=[], marks={})
    out = run({"a": A, "b": A, "c": "الصبر مفتاح الفرج والعجله مفتاح الندامه"})
    assert "c" not in out["marks"]


def test_a_reference_is_coloured_but_adds_no_support():
    assert run({"a": A, "r": A}, refs={"r"}) == dict(motifs=[], marks={})
    out = run({"a": A, "b": A, "r": A}, refs={"r"})
    assert "r" in out["marks"]


def test_the_ranges_are_those_of_the_shown_text_and_tags_are_dropped():
    t = {"a": f"<b>{A}</b>", "b": A}
    out = run(t)
    for a, b, *_ in out["marks"]["a"]:
        assert 0 <= a < b <= len(A)
    assert out["marks"]["a"] == out["marks"]["b"]


def test_a_bare_conjunction_counts_with_its_word():
    t = {"a": A, "b": A.replace("وانما", "و انما")}
    out = run(t)
    assert len(out["motifs"]) == 1
    assert "و" in coloured(out, t, "b")


def test_only_the_largest_motifs_get_a_colour_of_their_own():
    texts = [" ".join(f"کلمه{n}ا کلمه{n}ب کلمه{n}ج کلمه{n}د" for n in range(15))]
    parts = texts[0].split()
    a = " فاصله۱ فاصله۲ فاصله۳ ".join(" ".join(parts[i:i + 4]) for i in range(0, 60, 4))
    b = " دیگر۱ دیگر۲ دیگر۳ ".join(" ".join(parts[i:i + 4]) for i in range(0, 60, 4))
    out = run({"a": a, "b": b})
    hues = [m["hue"] for m in out["motifs"]]
    assert len(hues) == 15 and sorted(h for h in hues if h >= 0) == list(range(12)) and hues.count(-1) == 3
