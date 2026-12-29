"""The rules below the written-name model: cleaning of isnad wording, «عن أبيه» as the father of the known narrator, a dominant name
vouched for by a neighbour, the suggestion tier (icm/neighbours.py, identity._neighbour_links) and the consistency of name_major."""
import os, shutil, sqlite3, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icm import config, identity, names, neighbours, sanad_parse
from icm.build import names as build_names
from test_icm_names import _el, _fake_sources, _get


def test_isnad_words_glued_to_a_name_are_cut_off_and_wording_alone_is_not_a_name():
    core = lambda n: sanad_parse.strip_nonname(n)["core"]
    assert core("قلت لابی عبد الله") == "ابی عبد الله"                       # a verb, and the preposition glued to the kunya
    assert core("نبا عمرو بن خالد الخزاعی") == "عمرو بن خالد الخزاعی"
    assert core("خ ونا موسی بن اسماعیل") == "موسی بن اسماعیل"                 # a siglum, a short «حدثنا»
    assert core("محمد بن علی انه") == "محمد بن علی"                          # the name ends before «انه»
    assert core("وبالاسناد الی ابی عبد الله") == "ابی عبد الله"
    assert core("عبد الله بن مسعود") == "عبد الله بن مسعود"                   # «الله» inside a name stays
    for junk in ("الله", "ما", "الفقیه والتهذیب", "الکافی عنه", "وعنه", "سالت"):
        assert sanad_parse.not_a_name(junk), junk
    assert not sanad_parse.not_a_name("عبد الله بن مسعود") and not sanad_parse.not_a_name("الزهری")


def test_a_place_with_two_names_is_split_at_the_conjunction_and_the_first_is_looked_up():
    assert identity.clean_parts("محمد بن عبد الله الحضرمی و زکریا بن یحیی الساجی") == ["محمد بن عبد الله الحضرمی", "زکریا بن یحیی الساجی"]
    assert identity.clean_parts("قلت لابی عبد الله") == ["ابی عبد الله"]
    assert identity.clean_parts("وعنه") == [""] or identity.clean_parts("وعنه") == []


def test_name_major_is_only_asked_for_on_request():
    t = {("namem", ("زهري",)): (11, 100, 101, 2)}
    assert names.decide(_get(t), "زهري", "a", "b")[0] is None
    r, _ = names.decide(_get(t), "زهري", "a", "b", major=True)
    assert r["rule"] == "name_major" and r["id"] == 11 and r["tot"] == 101


def test_a_dominant_name_counts_only_when_it_dominates_in_every_group_of_books():
    old = names.MAJOR, names.GROUP_MIN, names.GROUP_SHARE, build_names.FOLDS
    try:
        names.MAJOR, names.GROUP_MIN, names.GROUP_SHARE, build_names.FOLDS = (0.8, 4), 2, 0.8, 2
        nm = build_names.Names()
        zuhri, shaykh = nm.of("زهري"), nm.of("شيخ")
        data = []
        for g in (0, 1):                                    # two groups of books; «الزهري» is 7 in both, «الشيخ» is 5 in one and 6 in the other
            for _ in range(5):
                data.append((g, [((zuhri,), (7,))]))
                data.append((g, [((shaykh,), (5 if g == 0 else 6,))]))
        data.append((0, [((zuhri,), (8,))]))               # noise: another person once
        D = build_names.count(data)
        assert ("namem", zuhri, 0, 0) in D and ("namem", shaykh, 0, 0) not in D
        assert build_names.summary(D[("namem", zuhri, 0, 0)])[0] == 7
    finally:
        names.MAJOR, names.GROUP_MIN, names.GROUP_SHARE, build_names.FOLDS = old


def _narrators(d):
    """persons 1 (محمد بن يعقوب بن اسحاق), 2 (يعقوب بن اسحاق: his father), 3 (يعقوب بن داود) and who is next to whom"""
    p = os.path.join(d, "narrators.sqlite")
    c = sqlite3.connect(p)
    c.execute("create table ravi(ravi_id integer primary key, name text)")
    c.execute("create table adjacency(teacher integer, student integer, n_exact integer, w_amb real, n_hadith integer)")
    c.executemany("insert into ravi values (?,?)", [(1, "محمد بن يعقوب بن اسحاق"), (2, "يعقوب بن اسحاق"), (3, "يعقوب بن داود"), (4, "سالم")])
    c.commit()
    c.close()
    return p


def _with_narrators(rows):
    d = tempfile.mkdtemp(prefix="icmneigh_")
    p = _narrators(d)
    c = sqlite3.connect(p)
    c.executemany("insert into adjacency values (?,?,?,?,?)", [(t, s, n, 0.0, n) for t, s, n in rows])
    c.commit()
    c.close()
    old = config.NARRATORS_DB
    config.NARRATORS_DB = p
    neighbours._around.cache_clear()
    neighbours._tokens.cache_clear()
    neighbours._local.n = None
    return d, old


def _restore(d, old):
    config.NARRATORS_DB = old
    neighbours._around.cache_clear()
    neighbours._tokens.cache_clear()
    neighbours._local.n = None
    shutil.rmtree(d, ignore_errors=True)


def test_the_father_is_the_person_with_the_fathers_name_who_is_most_often_next_to_the_narrator(monkeypatch):
    d, old = _with_narrators([(2, 1, 10), (3, 1, 2), (4, 1, 50)])           # (4 is next to him too, but his name is not the father's)
    try:
        assert neighbours.father_token("noor:1") == "يعقوب"
        link, hint = neighbours.father_rule("noor:1")
        assert link["id"] == "noor:2" and link["rule"] == "father_of_prev" and link["n"] == 10 and hint is None       # 10 >= 3 × 2
    finally:
        _restore(d, old)
    d, old = _with_narrators([(2, 1, 10), (3, 1, 6)])                         # a lead, but not a clear one: only a suggestion
    try:
        assert neighbours.father_rule("noor:1")[0]["id"] == "noor:2"          # (his own father is the son's grandfather: that settles it)
        monkeypatch.setattr(neighbours, "_same_line", lambda a, b: False)
        link, hint = neighbours.father_rule("noor:1")
        assert link is None and hint["id"] == "noor:2" and hint["prec"] < neighbours.REL_PREC
    finally:
        _restore(d, old)
    d, old = _with_narrators([(2, 1, 1)])                                     # one pair is no evidence
    try:
        assert neighbours.father_rule("noor:1") == (None, None)
    finally:
        _restore(d, old)


def test_the_ranking_of_an_ambiguous_name_needs_a_big_lead_or_both_neighbours():
    old = neighbours.around, names.persons_written
    try:
        names.persons_written = lambda db, k, limit=6: [(1, 10), (2, 10)]
        neighbours.around = lambda pid: ({"noor:1": 60}, {"noor:1": 0})      # the person before has taught noor:1 in 60 hadiths
        h = neighbours.hint("noor", "k", ["noor:1", "noor:2"], "noor:9", None)
        assert h["id"] == "noor:1" and h["rule"] == "adj" and h["prec"] == neighbours.ADJ_PREC["noor"]
        neighbours.around = lambda pid: ({"noor:1": 4}, {"noor:1": 4})       # a smaller lead, but both neighbours say the same and nobody else does
        h = neighbours.hint("noor", "k", ["noor:1", "noor:2"], "noor:9", "noor:8")
        assert h["rule"] == "adj_one" and h["id"] == "noor:1"
        assert neighbours.hint("noor", "k", ["noor:1", "noor:2"], None, None) is None            # no neighbour, no ranking
        neighbours.around = lambda pid: ({"noor:1": 4, "noor:2": 3}, {})
        assert neighbours.hint("noor", "k", ["noor:1", "noor:2"], "noor:9", None) is None
    finally:
        neighbours.around, names.persons_written = old


def _chain_with_father():
    return dict(aid="w:1#t", wid="w:1", source="text", speaker=None, quoted_work=None, flags=[],
                elems=[_el(0, "الكليني", None, "collector", "collector"), _el(1, "محمد بن يعقوب", "noor:1"),
                       dict(_el(2, "ابیه", None, kind="relative"), name="ابیه")])


def test_the_father_of_a_known_narrator_is_an_automatic_link_and_a_weak_lead_a_suggestion(monkeypatch):
    d, old = _with_narrators([(2, 1, 10), (3, 1, 2)])
    label, ni = identity._label, identity.noor_index
    identity._label = lambda i: i
    identity.noor_index = lambda: dict(ravis={}, post={}, titles={})
    try:
        ch = [_chain_with_father()]
        identity.auto_links(ch, {"w:1": "shia"}, [dict(wid="w:1", corpus="x")], twins=False)
        e = ch[0]["elems"][2]
        assert e["auto"]["id"] == "noor:2" and e["auto"]["rule"] == "father_of_prev" and e["auto"]["src"] == "father"
        assert e["cands"][0]["id"] == "noor:2" and e["cands"][0]["tier"] == "auto" and "sugg" not in e
        _restore(d, old)
        d, old = _with_narrators([(2, 1, 10), (3, 1, 6)])
        monkeypatch.setattr(neighbours, "_same_line", lambda a, b: False)
        ch = [_chain_with_father()]
        identity.auto_links(ch, {"w:1": "shia"}, [dict(wid="w:1", corpus="x")], twins=False)
        e = ch[0]["elems"][2]
        assert "auto" not in e and e["sugg"]["id"] == "noor:2" and e["cands"][0]["tier"] == "sugg"
    finally:
        identity._label, identity.noor_index = label, ni
        _restore(d, old)


def test_a_suggestion_is_used_nowhere_until_the_user_approves_it():
    ch = [_chain_with_father()]
    e = ch[0]["elems"][2]
    e["sugg"] = dict(id="noor:2", rule="father_of_prev", n=10, tot=16, src="father", prec=0.96)
    e["cands"] = [dict(id="noor:2", label="يعقوب", score=1.0, cov=0.0, tier="sugg")]
    trad = {"w:1": "shia"}
    cards = identity.make_cards(ch, trad)
    assert cards[e["card"]]["suggs"] == {"noor:2": [["w:1#t", 2]]} and cards[e["card"]]["default"] is None
    ident = dict(chains=ch, cards=cards)
    place = "w:1#t|2"
    def tier(r):
        x = next(x for c in r["chains"] for x in c["elems"] if x["i"] == 2)
        return x["tier"], x["nid"]
    assert tier(identity.resolve(ident, {})) == ("name", "rel:w:1#t:2")                          # not used
    assert tier(identity.resolve(ident, dict(approved={place: "noor:2"}))) == ("chosen", "noor:2")
    assert identity.approved_pins(ident, {place: "noor:2"}) == {place: "noor:2"}               # the tree changes: it is part of the graph's key
    assert identity.approved_pins(ident, {}) == {}


def test_a_sentence_no_name_resembles_is_a_fragment():
    old = names.vocab
    names.vocab = lambda: {"معمر": 50, "الغريب": 9, "بن": 900, "سالم": 40}
    try:
        assert not names.fragment("معمر")
        assert not names.fragment("معمر الغريب")
        assert not names.fragment("معمر بن سالم الجديدي")                                         # one word we have not seen is a name we have not seen
        assert names.fragment("وكان المسلمون تضيق صدورهم مما يوسوس")
        names.vocab = lambda: {}
        assert not names.fragment("وكان المسلمون تضيق صدورهم")                                    # without the names file nothing is decided
    finally:
        names.vocab = old


def test_the_father_of_an_imam_comes_from_the_table_of_imams_not_from_the_pairs():
    d, old = _with_narrators([(4, 2107, 50)])                                # (a «محمد» who sits next to the Sadiq in many isnads is not his father)
    label, ni = identity._label, identity.noor_index
    identity._label = lambda i: i
    identity.noor_index = lambda: dict(ravis={}, post={}, titles={})
    try:
        ch = [_chain_with_father()]
        ch[0]["elems"][1]["exact"] = "noor:2107"                             # جعفر بن محمد الصادق
        identity.auto_links(ch, {"w:1": "shia"}, [dict(wid="w:1", corpus="x")], twins=False)
        e = ch[0]["elems"][2]
        assert e["auto"]["id"] == "noor:5485" and e["auto"]["src"] == "imams"      # the Baqir
    finally:
        identity._label, identity.noor_index = label, ni
        _restore(d, old)


def test_words_noor_kept_between_two_narrators_are_not_read_again_as_a_hidden_narrator():
    ch = dict(aid="w:1#0", wid="w:1", source="noor_slots", speaker=None, quoted_work=None, flags=[],
              elems=[dict(_el(0, "الكليني", None, "collector", "collector")),
                     dict(_el(1, "ابی الربیع الشامی", "noor:7")),
                     dict(_el(2, "سیل", None), hidden=True),                       # «قال سئل» between him and the Imam
                     dict(_el(3, "ابو عبد الله", "noor:2107"), term="قال سئل"),
                     dict(_el(4, "الخمر فقال", None), hidden=True),        # what he was asked about, not a narrator
                     dict(_el(5, "ابن فلان بن علان", None), hidden=True)])     # a name after the question stays
    old = identity.chains_for
    identity.chains_for = lambda w: [ch]
    try:
        out = identity.build([dict(wid="w:1", corpus="v02", hid=1)])
    finally:
        identity.chains_for = old
    assert [e["i"] for e in out["chains"][0]["elems"]] == [0, 1, 3, 5]               # places 2 and 4 left, the others keep their numbers


def test_two_names_joined_by_and_are_parallel_narrators_and_make_a_chain_of_every_combination():
    from icm import graph
    old = names.vocab
    names.vocab = lambda: {"ومحمد": 2376, "محمد": 103888, "وعده": 3, "عده": 22, "وهب": 400, "هب": 1, "بن": 99999}
    try:
        ch = identity.text_chain(dict(wid="w:1", author="الكليني", sanad="علي بن إبراهيم عن أبيه ومحمد بن يحيى عن أحمد بن محمد وعدة من أصحابنا عن سهل بن زياد جميعا"))
        assert identity._split_parallel([ch]) == 2
        assert [(e["i"], e["name"], e.get("par")) for e in ch["elems"]] == [
            (0, "الكليني", None), (1, "علی بن ابراهیم", None), (2, "ابیه", 2), (516, "محمد بن یحیی", 2),
            (3, "احمد بن محمد", 3), (524, "عده من اصحابنا", 3), (4, "سهل بن زیاد جمیعا", None)]       # the first keeps its number
        assert ch["elems"][5]["kind"] == "anon" and ch["elems"][3]["term"] == "و"
        els = ch["elems"]
        assert [e["i"] for e in identity._beside(els, 6, -1)] == [3, 524]                         # Sahl follows both
        assert [e["i"] for e in identity._beside(els, 2, +1)] == [3, 524] and [e["i"] for e in identity._beside(els, 1, +1)] == [2, 516]
        assert identity._beside1(els, 4, -1)["i"] == 516 and identity._beside1(els, 0, -1) is None
        res = [dict(i=e["i"], nid=f"n:{e['i']}", par=e.get("par")) for e in els]
        got = graph._combinations(res)
        assert len(got) == 4 and all(len(c) == 5 and c[0] == "n:4" and c[-1] == "n:0" for c in got)   # source -> collector
        assert sorted(c[1:3] for c in got) == [["n:3", "n:2"], ["n:3", "n:516"], ["n:524", "n:2"], ["n:524", "n:516"]]
        assert identity.clean_parts("محمد بن عبد الله وهب بن منبه") == ["محمد بن عبد الله وهب بن منبه"]     # a name that begins with «و» is one name
    finally:
        names.vocab = old


def _reported(sanad):
    w = dict(wid="v02:1", sanad=sanad, matn="", author="X", corpus="v02")
    ch = identity.text_chain(w)
    identity._split_reported([ch], [w])
    return ch["elems"]


def test_a_report_that_a_narrator_told_them_makes_him_the_next_narrator():
    els = _reported("قرأت على أحمد ابن قاسم أن قاسم بن اصبغ حدثهم قال حدثنا الحارث بن أبي أسامة قال حدثنا يزيد بن هارون")
    assert [(e["i"], e["name"], e["term"]) for e in els[1:4]] == [
        (1, "احمد ابن قاسم", "قرات علی"), (identity.REPORT_BASE + 8, "قاسم بن اصبغ", "ان"), (2, "الحارث بن ابی اسامه", "حدثنا")]


def test_a_story_after_an_is_not_an_isnad_report():
    names = lambda els: [e["name"] for e in els]
    assert "ابن عمر ان عمر سال" in " ".join(names(_reported("حدثنا مالك عن ابن عمر أن عمر سأل النبي عن كذا")))
    assert not any(e.get("report_from") for e in _reported("حدثنا مالك عن عائشة أن رسول الله صلى الله عليه وسلم قال"))


def test_the_name_after_an_is_in_the_accusative():
    els = _reported("حدثنا أبو بكر عن سعيد بن المسيب أن أبا هريرة حدثه قال حدثنا فلان")
    assert [e["name"] for e in els if e.get("report_from")] == ["ابو هریره"]


def test_a_pointer_back_to_the_isnad_before_is_no_narrator():
    for lead in ("و بِهِ قَالَ: حَدَّثَنَا", "وبه قال حدثنا", "وبهذا الاسناد قال حدثنا", "وعنه قال حدثنا"):
        w = dict(wid="v02:1", sanad=f"{lead} أبو علي أحمد بن عبد الله الأصفهاني قال حدثنا عبد الرحمن بن أبي حاتم", matn="", author="X", corpus="v02")
        ch = identity.text_chain(w)
        assert ch["elems"][1]["name"] in ("به", "وبه", "وبهذا الاسناد", "وعنه"), lead
        assert identity._without_backref(ch) == 1
        assert [e["i"] for e in ch["elems"]] == [0, 2, 3] and any(f.startswith("gap:") for f in ch["flags"])
    w = dict(wid="v02:1", sanad="حدثنا أحمد بن عبد الله قال حدثنا به", matn="", author="X", corpus="v02")
    ch = identity.text_chain(w)
    assert identity._without_backref(ch) == 0 and len(ch["elems"]) == 3


def test_the_words_of_the_text_after_an_imam_are_no_narrators_whatever_number_of_imams():
    w = dict(wid="v02:1", sanad="علي بن ابراهيم عن ابيه عن حماد عن ابي جعفر عن ابي عبد الله قال ما بعث الله نبيا قط", matn="", author="X", corpus="v02")
    ch = identity.text_chain(w)
    out = identity._without_wording(ch["elems"])
    names_ = [e["name"] for e in out]
    assert "ما بعث الله نبیا قط" not in " ".join(names_) and not any(n.startswith("ما ") for n in names_)
    assert names_[-2:] == ["ابی جعفر", "ابی عبد الله"]              # two Imams in a row stay narrators
    w2 = dict(w, sanad="حدثنا محمد عن ابي عبد الله قال حدثني ابي عن جدي")
    assert any(e["name"] == "ابی" or e["name"].startswith("ابی") for e in identity._without_wording(identity.text_chain(w2)["elems"]))


def test_the_commentators_word_hadith_is_not_part_of_a_name():
    assert sanad_parse.strip_nonname("الحدیث ابو علی الاشعری")["core"] == "ابو علی الاشعری"


def _pl(name, exact=None, cands=(), kind="name"):
    return dict(name=name, kind=kind, exact=exact, cands=[dict(id=c) for c in cands])


def _fz(a, b):
    ka = [names.written_key(e["name"]) for e in a]
    kb = [names.written_key(e["name"]) for e in b]
    ca, cb = dict(wid="a"), dict(wid="b")
    return identity._fuzzy_twins(ca, a, ka, [(ca, None, a, ka), (cb, None, b, kb)])


def test_the_same_hadith_in_a_book_with_linked_isnads_gives_the_persons_of_shortened_names():
    wafi = [_pl("علی", cands=["noor:3915", "noor:9"]), _pl("ابیه"), _pl("محمد", cands=["noor:5698"]), _pl("احمد", cands=["noor:660"]),
            _pl("سراد", cands=["noor:1190"]), _pl("خالد بن جریر"), _pl("ابی الربیع الشامی")]
    kafi = [_pl("علی بن ابراهیم", "noor:3915"), _pl("ابیه", "noor:203"), _pl("محمد بن یحیی", "noor:5698"), _pl("احمد بن محمد", "noor:660"),
            _pl("ابن محبوب", "noor:1190"), _pl("خالد بن جریر", "noor:2369"), _pl("ابی الربیع الشامی", "noor:235")]
    got = _fz(wafi, kafi)
    assert {i: next(iter(s)) for i, s in got.items()} == {0: "noor:3915", 2: "noor:5698", 3: "noor:660", 4: "noor:1190", 5: "noor:2369", 6: "noor:235"}


def test_a_loose_match_with_no_matched_neighbour_gives_nothing():
    a = [_pl("محمد", cands=["noor:5698"]), _pl("فلان"), _pl("خالد بن جریر"), _pl("ابی الربیع الشامی")]
    b = [_pl("محمد بن یحیی", "noor:5698"), _pl("ابن محبوب", "noor:1190"), _pl("خالد بن جریر", "noor:2369"), _pl("ابی الربیع الشامی", "noor:235")]
    got = _fz(a, b)
    assert 0 not in got and got[2] == {"noor:2369"}


def test_the_reference_before_a_name_and_the_group_abbreviation():
    assert sanad_parse.strip_nonname("1 الکافی 1 1 396 6 علی")["core"] == "علی"
    assert sanad_parse.strip_nonname("السیاری وسمعته")["core"] == "السیاری" and sanad_parse.strip_nonname("جعفر بن فروي")["core"] == "جعفر بن فروی"
    assert sanad_parse.is_anon_group("العدة") and not sanad_parse.is_anon_group("العدة من اصحابنا")


def test_a_word_that_begins_many_names_or_a_relative_is_not_taken_from_a_twin():
    a = [_pl("ابو", cands=["noor:2107"]), _pl("ابیه", cands=["noor:203"]), _pl("خالد بن جریر"), _pl("ابی الربیع الشامی"), _pl("سهل", cands=["noor:2921"])]
    b = [_pl("ابو عبد الله", "noor:2107"), _pl("ابیه", "noor:203"), _pl("خالد بن جریر", "noor:2369"), _pl("ابی الربیع الشامی", "noor:235"), _pl("سهل بن زیاد", "noor:2921")]
    got = _fz(a, b)
    assert 0 not in got and 1 not in got and got[2] == {"noor:2369"}


def test_the_lam_of_a_book_citation_is_cut_off_the_name():
    assert identity.clean_parts("للصدوق") == ["الصدوق"]                      # «لي، الأمالي، للصدوق»: the work's author, not a name «للصدوق»
    assert identity.clean_parts("للشيخ المفيد") == ["الشیخ المفید"]
    assert identity.clean_parts("لله") == ["لله"]                              # no ل + ال…


def test_the_author_naming_himself_at_the_head_of_his_isnad_is_the_collector_but_his_son_is_not():
    def run(label, written):
        col = dict(i=0, name="x", kind="collector", role="collector", exact="noor:1")
        e = dict(i=1, name=written, kind="name", exact=None, cands=[])
        old, identity._label = identity._label, lambda pid: label
        try:
            identity._author_again([(dict(elems=[col, e]), None, [e], ["k"])])
        finally:
            identity._label = old
        return e.get("auto")
    got = run("محمد بن علي بن الحسين بن بابويه", "الشیخ الفقیه ابو جعفر محمد بن علی بن الحسین بن موسی بن بابویه القمی")
    assert got and got["id"] == "noor:1" and got["rule"] == "author_again"
    assert run("عبد الله بن جعفر الحميري", "محمد بن عبد الله بن جعفر الحمیری") is None            # the son
    assert run("محمد بن علي", "محمد بن علی") is None                                         # two words: too common


def test_the_head_of_a_school_with_the_title_imam_is_that_person_and_others_are_unnamed():
    e = dict(i=1, name="الامام احمد", kind="name", exact=None, cands=[])
    assert identity._school_imams([(dict(elems=[]), None, [e], ["k"])]) == 1
    assert e["auto"]["id"] == "kg:488" and e["auto"]["rule"] == "school_imam"
    bare = dict(i=1, name="احمد", kind="name", exact=None, cands=[])
    assert identity._school_imams([(dict(elems=[]), None, [bare], ["k"])]) == 0           # «أحمد» alone is anybody
    assert sanad_parse.is_anon_group("غیره")



def test_the_servant_names_written_in_one_word_are_looked_up_as_two_words():
    assert identity.clean_parts("عبدالله بن عباس") == ["عبد الله بن عباس"]
    assert identity.clean_parts("جابر بن عبدالرحمن") == ["جابر بن عبد الرحمن"]
    assert identity.clean_parts("عبد الله") == ["عبد الله"]


def test_words_that_end_a_name_and_the_first_link_written_with_its_alif(monkeypatch):
    cp = identity.clean_parts
    assert cp("حمران بن اعين يسال ابا جعفر") == ["حمران بن اعین"] and cp("ابو الحسن علي بن محمد السبعي النيسابوري بها") == ["ابو الحسن علی بن محمد السبعی النیسابوری"]
    assert cp("علي بن ابراهيم بن نصرويه السمرقندي قدم علينا بغداد حاجا") == ["علی بن ابراهیم بن نصرویه السمرقندی"]
    assert cp("موسي بن يعقوب من بني اسد") == ["موسی بن یعقوب من بنی اسد"]                 # «من بني …» is his tribe
    assert cp("حماد هو ابن زيد") == ["حماد بن زید"]                                          # whose son, said in passing
    monkeypatch.setattr(identity.names, "is_written", lambda k: False)
    assert cp("سعيد ابن المسيب") == ["سعید بن المسیب"] and cp("ابو بكر ابن ابي شيبه") == ["ابو بکر بن ابی شیبه"]
    assert cp("محمد بن علي ابن الحنفيه") == ["محمد بن علی ابن الحنفیه"]                      # after a father: whose son by another line
    assert cp("ابن عباس") == ["ابن عباس"] and cp("الحسن ابن بنت الياس") == ["الحسن ابن بنت الیاس"]
    assert cp("ابن اخي ابن شهاب") == ["ابن اخی ابن شهاب"] and cp("اسلم مولي ابن الحنفيه") == ["اسلم مولی ابن الحنفیه"]      # no name before it
    assert cp("يحيي هو القطان") == ["یحیی القطان"] and cp("سفيان يعني ابن عيينه") == ["سفیان بن عیینه"]              # who is meant, said in passing
    assert cp("ابو عباد هو ذو النون بن محمد بن عامر الصايغ") == ["ذو النون بن محمد بن عامر الصایغ"]                  # the name itself comes after
    assert cp("حمران بن اعين يسال ابا جعفر", wide=False) == ["حمران بن اعین یسال ابا جعفر"]                         # (as before identify 42)
    assert cp("سعيد ابن المسيب", wide=False) == ["سعید ابن المسیب"] and cp("محمد بن علي حدث عن ابيه و جده", wide=False) == ["محمد بن علی حدث عن ابیه", "جده"]
    monkeypatch.setattr(identity.names, "is_written", lambda k: "ابن" in k.split())
    assert cp("عيسي ابن مريم") == ["عیسی ابن مریم"]                                          # the databases' own isnads write him so, and not the other way


def test_the_head_of_a_sentence_is_no_narrator_unless_it_is_a_full_name_and_hand_rules_on_the_uncut_name_hold(monkeypatch):
    monkeypatch.setattr(identity, "match", lambda core, trad, hint=None, death=None: [dict(id="kg:1", label="x", cov=1.0, score=1.0)] if len(core.split()) <= 3 else [])
    monkeypatch.setattr(identity, "_form_cands", lambda e, core, trad: None)
    def run(name):
        e = dict(i=0, name=name, kind="name", exact=None, imam_hint=None, term=None)
        identity.attach_candidates([dict(wid="w", source="text", elems=[e])], {"w": "shia"})
        return e
    e = run("ياقوت لا يدخلها الا نبي")
    assert e["frag"] == "wording" and e["clean"] == "یاقوت لا یدخلها الا نبی" and "k0" not in e           # a sentence, as before the cut, keyed by its words
    assert identity._written(e) == "ياقوت لا يدخلها الا نبي"
    e = run("حميد بن مسلم كنت معهم فسرنا يومنا كله")
    assert not e.get("frag") and e["clean"] == "حمید بن مسلم" and e["cands"]                              # a full name speaking: the narrator
    e = run("ابن عباس عند ابي هريره")
    assert not e.get("frag") and e["clean"] == "ابن عباس"                                                # the uncut words were no sentence either
    monkeypatch.setattr(identity, "MANUAL_WORDING", {"عايشه حدثته": True})
    monkeypatch.setattr(identity, "MANUAL_NAMES", {"ابو محمد يحيي بن محمد بن صاعد لفظا": "kg:33846"})
    monkeypatch.setattr(identity, "MANUAL_PLACES", {})
    a = dict(name="عايشه حدثته", kind="name", k0="عايشه حدثته", cands=[])
    b = dict(name="x", kind="name", k0="ابو محمد يحيي بن محمد بن صاعد لفظا", cands=[])
    assert identity._manual_names([(dict(wid="w"), None, [a, b], ["عايشه", "ابو محمد يحيي بن محمد بن صاعد"])]) == 1
    assert a["frag"] == "wording" and b["auto"]["id"] == "kg:33846"
    assert identity.clean_parts("ابو سهيل هو عم مالك بن انس") == ["ابو سهیل"]                               # who he is to another man: no name of his


def test_a_conjunction_or_a_transmission_word_glued_before_a_places_name_is_cut(monkeypatch):
    monkeypatch.setattr(identity.names, "vocab", lambda: {"عمار": 500, "وعمار": 3, "وهب": 900, "هب": 0, "وكيع": 800})
    monkeypatch.setattr(identity.names, "is_written", lambda k: False)
    cp = identity.clean_parts
    assert cp("وعمار بن سعد التجيبي حدث") == ["عمار بن سعد التجیبی"]                        # the «و» of a list; «حدث» goes on to his teachers
    assert cp("وهب بن منبه") == ["وهب بن منبه"]
    assert cp("نبانا محمد بن علي بن منصور") == ["محمد بن علی بن منصور"] and cp("اناه ابو بكر البرقاني") == ["ابو بکر البرقانی"]



def test_whose_freedman_he_was_is_part_of_the_name_not_cut_at_the_prophet():
    assert sanad_parse.strip_nonname("ثوبان مولى رسول الله")["core"] == "ثوبان مولی رسول الله"
    assert sanad_parse.strip_nonname("عایشه ان رسول الله")["core"] == "عایشه"               # still cut


def test_the_imam_with_his_laqab_and_a_title_is_that_imam():
    for written, pid in (("الامام الصادق", "noor:2107"), ("امام باقر", "noor:5485"), ("الإمام الرضا", "noor:4231")):
        e = dict(i=1, name=written, kind="name", exact=None, cands=[])
        assert identity._school_imams([(dict(elems=[]), None, [e], ["k"])]) == 1
        assert e["auto"]["id"] == pid and e["auto"]["rule"] == "imam_title"
    bare = dict(i=1, name="الصادق", kind="name", exact=None, cands=[])
    assert identity._school_imams([(dict(elems=[]), None, [bare], ["k"])]) == 0


def test_a_sentence_or_a_quoted_work_in_the_place_of_a_narrator_is_no_narrator():
    for core in ("دخلت علی ابی عبد الله", "کنت عند", "یدل علی", "اخرج البخاری", "تفسیر القمی"):
        assert identity.not_a_narrator(core) == "wording", core
    for core in ("المحاسن", "فقه الرضا"):
        assert identity.not_a_narrator(core) == "work", core
    for core in ("محمد بن مسلم", "جابر بن عبد الله", "سفیان"):
        assert identity.not_a_narrator(core) is None, core


def _place(name, kind="name", **kw):
    return dict(i=1, name=name, kind=kind, exact=None, cands=[], **kw)


def _run_patterns(places, ks, shia=True, collector=None):
    elems = ([dict(i=0, name="c", kind="collector", role="collector", exact=collector)] if collector else []) + places
    ch = dict(wid="w", elems=elems, tradition="shia" if shia else "sunni")
    return identity._pattern_rules([(ch, None, places, ks)], {"w": "shia" if shia else "sunni"})


def test_an_imam_with_his_fathers_name_before_a_relative_or_at_the_chain_end_is_that_imam():
    a, rel = _place("جعفر بن محمد"), _place("ابیه", "relative")
    _run_patterns([a, rel], ["جعفر بن محمد", "ابیه"])
    assert a["auto"]["id"] == "noor:2107" and a["auto"]["rule"] == "imam_lineage"
    mid, other = _place("جعفر بن محمد"), _place("زراره")
    _run_patterns([mid, other], ["جعفر بن محمد", "زراره"])
    assert not mid.get("auto")                                                 # in the middle, before a name: anybody
    end = _place("علی بن الحسین")
    _run_patterns([other, end], ["زراره", "علي بن الحسين"])
    assert end["auto"]["id"] == "noor:4013"
    s = _place("جعفر بن محمد")
    _run_patterns([s], ["جعفر بن محمد"], shia=False)
    assert not s.get("auto")


def test_the_imams_kunya_ends_a_shia_chain_and_abu_jafar_is_only_a_suggestion():
    x, y = _place("ابو عبد الله"), _place("ابو جعفر")
    _run_patterns([_place("زراره"), x], ["زراره", "ابو عبد الله"])
    assert x["auto"]["id"] == "noor:2107" and x["auto"]["rule"] == "imam_kunya_end"
    _run_patterns([_place("زراره"), y], ["زراره", "ابو جعفر"])
    assert not y.get("auto") and y["sugg"]["id"] == "noor:5485"
    z = _place("ابو عبد الله")
    _run_patterns([z, _place("زراره")], ["ابو عبد الله", "زراره"])
    assert not z.get("auto")                                                   # not the last narrator


def test_one_of_the_two_is_the_unspecified_imam_as_a_suggestion():
    a = _place("احدهما")
    _run_patterns([a], ["احدهما"])
    assert a["sugg"]["rule"] == "one_of_two" and not a.get("auto")


def test_sigla_references_and_particles_are_no_narrators_and_the_others_are_unnamed():
    for core, why in (("ك", "siglum"), ("اشی", "siglum"), ("4231/350/3", "reference"), ("وروی", "wording"), ("منه", "wording")):
        assert identity.not_a_narrator(core) == why, core
    assert identity.not_a_narrator("علی") is None and identity.not_a_narrator("الله") is None
    assert sanad_parse.is_anon_group("غیرهم کلهم") and sanad_parse.is_anon_group("القمیان") and not sanad_parse.is_anon_group("غیلان")


def test_the_forefathers_of_an_imam_are_the_unspecified_imam_in_a_shia_chain():
    a = _place("ابایه", "relative")
    _run_patterns([_place("زراره"), a], ["زراره", "ابایه"])
    assert a["auto"]["id"] == "noor:1651" and a["auto"]["rule"] == "forefathers"
    b = _place("ابایه", "relative")
    _run_patterns([b], ["ابایه"], shia=False)
    assert not b.get("auto")


def test_a_name_that_is_one_person_in_a_book_is_suggested_for_the_open_places_of_that_book():
    def row(book, name, exact=None):
        e = dict(i=1, name=name, kind="name", exact=exact, cands=[])
        return (dict(wid=book, elems=[e]), dict(book=book), [e], [name]), e
    rows, opens = [], []
    for j in range(10):
        r, e = row("b1", "سعيد", exact="kg:1")
        rows.append(r)
    r, e = row("b1", "سعيد")
    rows.append(r)
    other, o2 = row("b2", "سعيد")
    rows.append(other)
    assert identity._book_names(rows) == 1
    assert e["sugg"]["id"] == "kg:1" and e["sugg"]["rule"] == "book_name" and not e.get("auto")
    assert not o2.get("sugg")                                                 # another book: no evidence
    r, mixed = row("b3", "محمد")
    rows3 = [row("b3", "محمد", exact="kg:%d" % (j % 2))[0] for j in range(12)] + [r]
    identity._book_names(rows3)
    assert not mixed.get("sugg")                                              # two persons: not one name


def test_the_father_is_the_person_the_name_says():
    old = identity._label
    identity._label = lambda pid: "احمد بن محمد بن عيسى الاشعري"
    try:
        got = identity._father_by_name("noor:660")
    finally:
        identity._label = old
    assert got is None or got.startswith("noor:")
    assert identity._father_by_name("wiki:1") is None


def test_nominative_relatives_the_whole_name_of_ibn_ulayya_and_unnamed_words():
    assert identity.relative_word("ابوه") == "ابیه" and identity.relative_word("أباه عليه السلام") == "ابیه"
    assert sanad_parse.strip_nonname("ابن علیه")["core"] == "ابن علیه" and not sanad_parse.not_a_name("ابن علية")
    assert sanad_parse.parse("حدثنا ابن علية عن أيوب عن نافع")["elems"][0]["name"] in ("ابن علیه", "ابن علية")
    assert sanad_parse.is_anon("من أخبره") and sanad_parse.is_anon_group("الثلاثة")
    assert sanad_parse.strip_nonname("الرابع ابو نعيم الحافظ")["core"] == "ابو نعیم"


def test_books_places_dates_and_wording_are_no_narrators():
    for core, why in (("والتهذيب", "work"), ("في الكافي", "work"), ("الكافي عنه", "work"), ("مايتين", "date"), ("الرابع", "date"),
                      ("بنیسابور", "place"), ("اجازه", "wording"), ("وحدثنی", "wording")):
        assert identity.not_a_narrator(core) == why, core
    for core in ("بكر بن وائل", "بغداد", "محمد بن مسلم"):
        assert identity.not_a_narrator(core) is None, core


def test_the_prophet_and_amir_al_muminin_in_a_place_and_cited_names():
    p = _place("رسول الله")
    _run_patterns([p], ["رسول الله"])
    assert p["auto"]["id"] == "noor:2512" and p["auto"]["rule"] == "prophet"
    a = _place("امير المومنين")
    _run_patterns([_place("زراره"), a], ["زراره", "امير المومنين"])
    assert a["auto"]["id"] == "noor:3902"
    m = _place("الترمذی")
    _run_patterns([m], ["الترمذي"], shia=False)
    assert m["sugg"]["id"] == "kg:30371" and m["sugg"]["rule"] == "cited_name"
    long = [_place(x) for x in ("زراره", "محمد بن مسلم", "حماد", "ابان", "الترمذي")]
    _run_patterns(long, ["زراره", "محمد بن مسلم", "حماد", "ابان", "الترمذي"], shia=False)
    assert not long[-1].get("sugg")                                           # in the middle of a long chain: a narrator named Muslim


def test_tail_words_places_and_ordinals_are_cut_from_a_name():
    assert sanad_parse.strip_nonname("القاضي ابو القاسم علي بن المحسن التنوخي املاء")["core"].endswith("التنوخی")
    assert sanad_parse.strip_nonname("یحیی بن عثمان الحربی سنه سبع")["core"] == "یحیی بن عثمان الحربی"
    assert sanad_parse.strip_nonname("الثامن عشر ابن بابویه")["core"] == "ابن بابویه"
    assert identity.clean_parts("احمد بن یحیی بن زهیر بتستر")[0].endswith("زهیر")
    assert identity.not_a_narrator("بطوس سنه ثمان") == "date" and identity.not_a_narrator("فیما ذکره زکریا") == "wording"


def test_the_chain_is_read_as_a_whole_and_a_clear_winner_is_suggested():
    import math
    old_pw, old_pairs = identity.names.persons_written, identity.neighbours.around
    cands = {"سعيد": [(1, 50), (2, 50)], "هشام": [(10, 90), (11, 10)]}
    identity.names.persons_written = lambda db, k, limit=6: cands.get(k, [])
    teachers = {"noor:1": {"noor:10": 100}}                # 1 narrated from 10 in 100 hadiths, 2 never from anyone here
    identity.neighbours.around = lambda pid: (teachers.get(pid, {}), {})
    try:
        a = dict(i=1, name="سعید", kind="name", exact=None, cands=[])
        b = dict(i=2, name="هشام", kind="name", exact="noor:10", cands=[])
        n = identity._joint([(dict(wid="w", elems=[a, b], tradition="shia"), None, [a, b], ["سعيد", "هشام"])], {"w": "shia"})
    finally:
        identity.names.persons_written, identity.neighbours.around = old_pw, old_pairs
    assert n == 1 and a["sugg"]["id"] == "noor:1" and a["sugg"]["rule"] == "chain_joint" and a["sugg"]["margin"] >= 4


def test_a_relative_counted_from_a_suggestion_is_a_suggestion_and_the_grandfather_comes_from_the_name():
    old = identity._father_by_name
    identity._father_by_name = lambda pid: {"noor:1": "noor:2", "noor:2": "noor:3"}.get(pid)
    try:
        base = dict(i=1, name="سعید", kind="name", exact=None, cands=[], sugg=dict(id="noor:1", rule="book_name", prec=0.99))
        rel = dict(i=2, name="جده", kind="relative", exact=None, cands=[])
        identity._neighbour_links([(dict(wid="w", elems=[base, rel], tradition="shia"), None, [base, rel], ["سعيد", "جده"])], {"w": "shia"}, dict(approved={}, rejected=set()))
    finally:
        identity._father_by_name = old
    assert rel["sugg"]["id"] == "noor:3" and rel["sugg"]["rule"] == "grandfather_by_name" and not rel.get("auto")


def test_a_named_relative_a_hearing_phrase_and_a_second_narrator_are_cleaned_out_of_a_name():
    core = lambda n: sanad_parse.strip_nonname(n)["core"]
    assert core("ابیه حذیفه بن الیمان") == "حذیفه بن الیمان"                      # the relative is named: the name is the person
    assert core("ابیه الرضا") == "الرضا" and core("ابیه") == "ابیه"
    assert core("ابی عبد الله") == "ابی عبد الله"                                 # «ابی» is also the first word of a kunya
    assert core("قرانا علی الحسین بن هارون الضبی") == "الحسین بن هارون الضبی"
    assert core("عنه سفیان الثوری") == "سفیان الثوری" and core("عنه") == ""
    assert core("اخیه زید بن") == "زید"                                         # (a «بن» left hanging is cut)
    assert identity.clean_parts("عروه بن الزبیر ان عایشه") == ["عروه بن الزبیر", "عایشه"]
    assert identity.clean_parts("هشام بن عروه ان اباه") == ["هشام بن عروه"]
    assert identity.clean_parts("مالک واخبرنا احمد بن محمد") == ["مالک", "احمد بن محمد"]
    assert identity.clean_parts("حدثناه سلیمان بن احمد") == ["سلیمان بن احمد"]


def test_a_sentence_that_starts_with_a_verb_is_wording_but_a_name_is_not():
    for t in ("کان علی بن الحسین", "دخل الحکم بن عتیبه", "وفی روایه حماد", "مات رجل من اصحابنا", "مسند احمد بن حنبل", "ن ه"):
        assert identity.not_a_narrator(t) == "wording", t
    for t in ("ذا النون المصری", "النظر بن سویند", "لقمان بن عامر", "شیخ القضاه اسماعیل بن احمد"):
        assert identity.not_a_narrator(t) is None, t
    e = dict(i=1, name="وانا اسمع", raw="وانا اسمع", kind="name", exact=None, imam_hint=False, cands=[], term=None)
    identity.attach_candidates([dict(wid="w", source="text", elems=[e])], {"w": "shia"})
    assert e["frag"] == "wording"                                               # (nothing but isnad words is left of it)


def test_a_name_put_on_a_person_by_hand_is_an_automatic_link_that_waits_for_approval():
    a, b, c = _place("ثقه الاسلام"), _place("ثقه الاسلام"), _place("ثقه الاسلام", "relative")
    b["exact"] = "noor:1"
    n = identity._manual_names([(dict(wid="w", elems=[a, b, c]), None, [a, b, c], ["ثقه الاسلام"] * 3)])
    assert n == 1 and a["auto"]["id"] == "noor:5717" and a["auto"]["rule"] == "manual" and a["auto"]["src"] == "manual"
    assert not b.get("auto") and not c.get("auto")


def test_a_name_beside_settled_neighbours_that_the_corpus_reads_as_one_person_is_suggested():
    old = (identity.corpus_ctx.available, identity.corpus_ctx.lookup)
    seen = []
    identity.corpus_ctx.available = lambda: True

    def look(k, p, n, book=None, author=None, pk=None, nk=None):
        seen.append((k, p, n))
        return dict(id="noor:7", rule="corpus_pn", n=5, tot=5, prec=0.997) if (k, p, n) == ("سفيان", "noor:1", "noor:2") else None
    identity.corpus_ctx.lookup = look
    try:
        a, mid, b = _place("محمد"), _place("سفیان"), _place("زراره")
        a["exact"], b["auto"] = "noor:1", dict(id="noor:2", rule="ctx3")
        c = _place("وقال")
        c["frag"] = "wording"
        n = identity._corpus_ctx([(dict(wid="w", elems=[a, c, mid, b]), None, [a, c, mid, b], ["محمد", "وقال", "سفيان", "زراره"])])
    finally:
        identity.corpus_ctx.available, identity.corpus_ctx.lookup = old
    assert n == 1 and mid["sugg"]["id"] == "noor:7" and mid["sugg"]["rule"] == "corpus_pn" and not mid.get("auto")
    assert ("سفيان", "noor:1", "noor:2") in seen                                # (the frag between them is skipped)


def test_a_name_is_read_by_its_own_book_and_then_by_the_authors_books(tmp_path):
    import sqlite3
    from icm import config, corpus
    from icm.build import corpus_ctx as cc
    src = str(tmp_path / "v02.sqlite")
    db = sqlite3.connect(src)
    db.executescript("create table hadith(book text); create table chain_narrator(hrow int, aid text, seq int, role text, k text, pid text, tier text, kind text);")
    books = {1: "b1", 2: "b1", 3: "b3", 4: "b3"}                          # b1 and b3 are one author's
    for h, b in books.items():
        db.execute("insert into hadith values (?)", (b,))
        for seq, (k, pid, tier) in enumerate([("علي بن ابراهيم", "noor:1", "exact"), ("محمد", f"noor:{9 if b == 'b1' else 8}", "auto"), ("ابو بصير", "noor:2", "exact")]):
            db.execute("insert into chain_narrator values (?,?,?,?,?,?,?,?)", (h, "a", seq, "narrator", k, pid, tier, "name"))
    db.commit()
    old = (config.NAMES_DB, corpus._books_meta)
    config.NAMES_DB = str(tmp_path / "names.sqlite")
    corpus._books_meta = {"b1": dict(author="س"), "b3": dict(author="س"), "b9": dict(author="س"), "b7": dict(author="ص")}
    try:
        cc.build(src=src, log=lambda *a: None)
        got = cc.lookup("محمد", "noor:1", "noor:2", "b1", "A:س")
        assert got["id"] == "noor:9" and got["rule"] == "book_pn"
        assert cc.lookup("محمد", "noor:1", "noor:2", "b7", "A:ص") is None                        # another book of another author says nothing
        assert cc.lookup("محمد", "noor:1", "noor:2", "b9", "A:س") is None                         # the author's books disagree (b1: 9, b3: 8)
        assert cc.lookup("علي بن ابراهيم", "^", "noor:2", "b1", "A:س")["rule"] == "book_p"            # (the start of a chain is a neighbour too)
    finally:
        config.NAMES_DB, corpus._books_meta = old
        cc._META.clear()


def test_a_sentence_with_a_function_word_and_no_candidate_is_wording_but_a_name_is_not():
    assert identity._sentence_like(identity.norm("يري رجلا من اهل الجنه فلينظر"))
    assert identity._sentence_like(identity.norm("الامه قد اتفقت"))
    assert not identity._sentence_like(identity.norm("سعد بن عبد الله"))               # (a nasab)
    assert not identity._sentence_like(identity.norm("ابو هريره مثل ذلك ولم"))          # (a kunya leads: left for the cut)
    assert not identity._sentence_like(identity.norm("محمد بن يحيى"))


def test_the_corpus_reads_a_name_alone_and_by_its_open_neighbours_and_a_suggestion_vouches_once(tmp_path):
    import sqlite3
    from icm import config, corpus
    from icm.build import corpus_ctx as cc
    src = str(tmp_path / "v02.sqlite")
    db = sqlite3.connect(src)
    db.executescript("create table hadith(book text); create table chain_narrator(hrow int, aid text, seq int, role text, k text, pid text, tier text, kind text);")
    for h in range(1, 9):                                                  # 8 chains in 4 books: فضيل · محمد · زراره, the middle one settled as noor:9
        db.execute("insert into hadith values (?)", (f"b{h % 4}",))
        for seq, (k, pid, tier) in enumerate([("فضيل", None, "none"), ("محمد", "noor:9", "auto"), ("زراره", None, "none")]):
            db.execute("insert into chain_narrator values (?,?,?,?,?,?,?,?)", (h, "a", seq, "narrator", k, pid, tier, "name"))
    db.commit()
    old = (config.NAMES_DB, corpus._books_meta)
    config.NAMES_DB = str(tmp_path / "names.sqlite")
    corpus._books_meta = {}
    try:
        cc.build(src=src, log=lambda *a: None)
        assert cc.lookup("محمد", None, None)["rule"] == "corpus_name"
        got = cc.lookup("محمد", None, None, pk="فضيل", nk="زراره")
        assert got["id"] == "noor:9" and got["rule"] == "corpus_wpn"
        assert cc.lookup("محمد", None, None, pk="سفيان", nk="زراره")["rule"] == "corpus_name"     # (the pair is unknown: the name alone says it)
        assert cc.lookup("سليمان", None, None) is None
        # the second hop: a neighbour's suggestion stands in for its id, once, and does not vouch further
        a, b = _place("فضيل"), _place("محمد")
        a["sugg"] = dict(id="noor:1", rule="x", prec=0.98)
        old_look = identity.corpus_ctx.lookup
        identity.corpus_ctx.lookup = lambda k, p, n, bk=None, au=None, pk=None, nk=None: (
            dict(id="noor:9", rule="corpus_p", n=3, tot=3, prec=0.99) if (k, p) == ("محمد", "noor:1") else None)
        try:
            identity._corpus_ctx([(dict(wid="w", elems=[a, b]), None, [a, b], ["فضيل", "محمد"])])
        finally:
            identity.corpus_ctx.lookup = old_look
        assert b["sugg"]["id"] == "noor:9" and b["sugg"]["hop"] and b["sugg"]["prec"] < 0.99
    finally:
        config.NAMES_DB, corpus._books_meta = old
        cc._META.clear()


def test_every_open_place_of_the_table_says_why_it_is_open():
    from icm.build import chain_narrators as cn
    def el(i, kind, cands):
        return dict(i=i, name="محمد", kind=kind, term=None, cands=cands, clean="محمد")
    ch = dict(wid="w", aid="a", source="text", elems=[el(0, "name", []), el(1, "name", [dict(id="noor:1")]), el(2, "name", [dict(id="noor:1"), dict(id="noor:2")]),
                                                      el(3, "relative", [])])
    rows = cn.rows_of(dict(cards={}, chains=[ch]), {"w": 1})
    assert [(r[12], r[13]) for r in rows] == [("none", "open:no_candidate"), ("none", "open:one_candidate"), ("none", "open:ambiguous"), ("none", "open:relative")]
    full = lambda cands: cn.OPEN_WHY(dict(kind="name", name="منصور بن جعفر بن ملاعب", clean="منصور بن جعفر بن ملاعب"), cands)
    assert full([]) == "open:unlisted" and full([dict(id="kg:1", cov=0.6)]) == "open:unlisted"          # a full name nobody fits: a person to add
    assert full([dict(id="kg:1", cov=1.0), dict(id="kg:2", cov=1.0)]) == "open:ambiguous"                # two men fit it: a choice to make


def test_a_name_left_after_the_isnads_words_is_a_place_and_a_word_no_rule_reads_is_no_name_in_the_table():
    from icm.build import chain_narrators as cn
    pl = lambda x, book=None: identity.is_place(dict(name=x, kind="name"), book)
    assert pl("وقال رسول الله") and pl("وقال ابو عبد الله") and pl("محمد بن مسلم")
    assert not pl("الله") and not pl("ابو") and not pl("قال") and not pl("وقال الليث")       # (one word after «وقال» proves nothing)
    assert pl("العالم", "angel01406") and not pl("العالم", "another-book")                    # a hand name that holds in that book
    el = lambda i, name: dict(i=i, name=name, kind="name", term=None, cands=[])
    ch = dict(wid="w", aid="a", source="text", elems=[el(0, "الله"), el(1, "وقال رسول الله"), el(2, "العالم")])
    rows = cn.rows_of(dict(cards={}, chains=[ch]), {"w": 1}, {"w": "angel01406"})
    assert [(r[12], r[13]) for r in rows] == [("frag", "not_a_name"), ("none", "open:no_candidate"), ("none", "open:no_candidate")]
    rows = cn.rows_of(dict(cards={}, chains=[ch]), {"w": 1}, {"w": "another-book"})
    assert [(r[12], r[13]) for r in rows][2] == ("frag", "not_a_name")


def test_a_suggestion_of_the_same_person_does_not_keep_clear_lead_from_a_place():
    def run(sugg):
        e = _place("مالک بن انس الاصبحی")
        e["cands"] = [dict(id="noor:1", label="مالك بن أنس الأصبحي", cov=1.0)]
        if sugg:
            e["sugg"] = dict(id=sugg, rule="corpus_name", src="ctx", prec=0.98)
        return identity._clear_lead_links([(dict(wid="w", elems=[e]), None, [e], ["مالك بن انس الاصبحي"])]), e
    n, e = run(None)
    assert n == 1 and e["auto"]["rule"] == "clear_lead"
    n, e = run("noor:1")                                  # the corpus's usage says the same man: still the middle level
    assert n == 1 and e["auto"]["id"] == "noor:1"
    n, e = run("noor:2")                                  # it says another: the suggestion stays, nothing is linked
    assert n == 0 and not e.get("auto") and e["sugg"]["id"] == "noor:2"


def test_clear_lead_reads_the_name_the_kg_says_a_person_is_known_by():
    c = lambda lab, known=None, cov=1.0, i=1: dict(id=f"kg:{i}", label=lab, cov=cov, **({"known": known} if known else {}))
    lead = lambda w, *cs: (identity._clear_lead(w, list(cs)) or {}).get("id")
    assert lead("محمد بن الحسن الازدی", c("محمد بن الحسن بن تسنيم")) is None                                        # the name alone does not hold the nisba
    assert lead("محمد بن الحسن الازدی", c("محمد بن الحسن بن تسنيم", "محمد بن الحسن الأزدي")) == "kg:1"
    assert lead("محمد بن الحسن بن تسنیم الازدی", c("محمد بن الحسن بن تسنيم", "محمد بن الحسن الأزدي")) == "kg:1"       # his name closed by that nisba
    assert lead("محمد بن الحسن الازدی", c("محمد بن الحسن بن تسنيم", "محمد بن الحسن الأزدي"), c("محمد بن الحسن", "محمد بن الحسن الأزدي", i=2)) == "kg:1"   # the same known-by name, one line of fathers inside the other: one person held twice
    assert lead("محمد بن الحسن الازدی", c("محمد بن الحسن بن تسنيم", "محمد bن الحسن الأزدي".replace("b", "ب")), c("محمد بن الحسن بن علي", "محمد بن الحسن الأزدي", i=2)) is None   # another grandfather: two men known by one name
    assert lead("محمد بن الحسن الازدی", c("محمد بن الحسن بن تسنيم", "محمد بن الحسن الأزدي"), c("محمد بن الحسن الأزدي المهلبي", i=2)) is None   # two persons fit
    assert lead("اسحاق ابن راهویه", c("إسحاق بن إبراهيم بن مخلد", "إسحاق بن راهويه المروزي")) == "kg:1"
    assert lead("الازدی", c("محمد بن الحسن بن تسنيم", "محمد بن الحسن الأزدي")) is None                                 # one word fits too many


def test_kulaynis_group_is_named_by_the_person_it_is_said_from():
    def chain(prev_id, nxt_id, key="عده من اصحابنا"):
        els = ([_place("x", exact=None)] if False else [])
        grp = dict(i=1, name="عدة من أصحابنا", kind="anon", exact=None, cands=[])
        nxt = dict(i=2, name="احمد بن محمد بن عیسی", kind="name", exact=nxt_id, cands=[])
        pv = dict(i=0, name="محمد بن یعقوب", kind="name", exact=prev_id, cands=[])
        places = ([pv] if prev_id else []) + [grp, nxt]
        ks = (["محمد بن يعقوب"] if prev_id else []) + [key, "احمد بن محمد بن عيسي"]
        identity._book_rules([(dict(wid="w", elems=places), None, places, ks)])
        return grp
    g = chain(None, "noor:660")                                                  # the first place of the chain: the Kafi itself
    assert g["group"]["rule"] == "kafi_adda" and g["group"]["members"][0] == ["محمد بن يحيى العطار", "noor:5698"]
    assert chain("noor:5717", "noor:660")["group"]["of"] == "noor:660"           # after al-Kulayni (the Tahdhib)
    assert chain("noor:632", "noor:660").get("group") is None                    # said by somebody else: no rule
    assert chain(None, "noor:1").get("group") is None                            # not one of the three
    assert chain(None, "noor:2921")["group"]["members"][1][1] == "noor:35848"


def test_a_name_put_on_a_person_for_some_books_only_holds_in_those_books():
    old = identity.MANUAL_NAMES
    identity.MANUAL_NAMES = {"القمي": dict(id="noor:3915", books=["b1"])}
    try:
        a, b = _place("القمی"), _place("القمی")
        identity._manual_names([(dict(wid="w", elems=[a]), dict(book="b1"), [a], ["القمي"]), (dict(wid="x", elems=[b]), dict(book="b2"), [b], ["القمي"])])
    finally:
        identity.MANUAL_NAMES = old
    assert a["auto"]["id"] == "noor:3915" and not b.get("auto")


def test_a_name_marked_wording_by_hand_is_no_narrator_everywhere_or_in_its_books():
    old = identity.MANUAL_WORDING
    identity.MANUAL_WORDING = {"قط": True, "حسن": dict(books=["b1"])}
    try:
        def run(k, book):
            e = _place(k)
            e["cands"] = [dict(id="kg:1", label="x", score=1.0)]
            identity._manual_names([(dict(wid="w", elems=[e]), dict(book=book), [e], [k])])
            return e
        assert run("قط", "any")["frag"] == "wording" and run("قط", "any")["cands"] == []
        assert run("حسن", "b1")["frag"] == "wording"
        assert not run("حسن", "b2").get("frag")                                   # (in Ibn Abi Shayba it may be a real person)
    finally:
        identity.MANUAL_WORDING = old


def test_clear_lead_takes_only_the_one_person_a_name_fits_word_for_word():
    c = lambda label, cov=1.0, nxt=0.5: [dict(id="noor:1", label=label, cov=cov), dict(id="noor:2", label="شخص آخر", cov=nxt)]
    ok = lambda w, lab, **k: identity._clear_lead(w, c(lab, **k)) is not None
    assert ok("ابراهيم بن بسطام", "إبراهيم بن بسطام")
    assert ok("عبد الكريم الجزري", "عبد الكريم بن مالك الجزري")           # a skipped father before the closing nisba
    assert ok("احمد بن عامر", "أحمد بن عامر بن سليمان الطائي")             # more words only at the end
    assert not ok("نصر بن منصور", "نصر بن الأصبغ بن منصور البغدادي")       # an ancestor skipped without a nisba
    assert not ok("محمد بن أحمد بن عثمان", "محمد بن شاذان بن أحمد بن عثمان")
    assert not ok("ابی سعید الازدی", "أبو سعيد")                           # a bare kunya
    assert not ok("حارثه", "حارثة بن مضرب العبدي")                         # one word fits too many people
    assert not ok("ابن سماعه بن مهران", "غير سماعة بن مهران")
    two = lambda a, b: [dict(id="noor:1", label=a, cov=1.0), dict(id="noor:2", label=b, cov=0.98)]
    assert identity._clear_lead("مالک بن انس الاصبحی", two("مالك بن أنس الأصبحي", "مالك بن أبي عامر أبو أنس الأصبحي"))["id"] == "noor:1"   # the other one has words in between
    assert identity._clear_lead("مالک بن انس", two("مالك بن أنس", "مالك بن أنس")) is not None       # the same name twice is one person held twice
    assert identity._clear_lead("محمد بن علی", two("محمد بن علي الطوسي", "محمد بن علي الباقر")) is None     # two persons fit
    assert identity._clear_lead("ابراهيم بن بسطام", []) is None


def test_a_hand_rule_for_a_place_of_a_books_chains_holds_only_there():
    """«places» of manual_names.json: the book, the chain's first name, the written name before / after; relatives too; ``late`` rules wait."""
    old = identity.MANUAL_PLACES
    identity.MANUAL_PLACES = {"محمد": [dict(name="محمد", id="noor:9114", books=["amali"], first=True),
                                       dict(name="محمد", id="noor:5600", books=["jaf"], prev=["^", "عبد الله"], next=["موسي"]),
                                       dict(name="محمد", id="noor:5698", books=["wafi"], first=True, late=True)],
                              "ابو": [dict(name="ابو", id="noor:879", books=["jaf"], prev=["موسي"])]}
    try:
        def run(book, ks, late=False, kinds=None):
            pl = [_place(k, (kinds or {}).get(k, "name")) for k in ks]
            n = identity._manual_names([(dict(wid="w", elems=pl), dict(book=book), pl, list(ks))], late=late)
            return n, [(e.get("auto") or {}).get("id") for e in pl], [(e.get("auto") or {}).get("rule") for e in pl]
        assert run("amali", ["محمد", "احمد بن عيسي"])[1] == ["noor:9114", None]
        assert run("amali", ["محمد", "احمد بن عيسي"])[2][0] == "manual_place"
        assert run("amali", ["جعفر", "محمد"])[1] == [None, None]                 # not the chain's first name
        assert run("other", ["محمد", "احمد بن عيسي"])[1] == [None, None]         # another book
        assert run("jaf", ["عبد الله", "محمد", "موسي", "ابو"], kinds={"ابو": "relative"})[1] == [None, "noor:5600", None, "noor:879"]
        assert run("jaf", ["عبد الله", "محمد", "جعفر"])[1] == [None, None, None]  # not before «موسى»
        assert run("wafi", ["محمد", "احمد"])[0] == 0                             # a late rule says nothing in the first pass
        assert run("wafi", ["محمد", "احمد"], late=True)[1] == ["noor:5698", None]
        e = _place("محمد")
        e["auto"] = dict(id="noor:1", rule="twin", src="twin")
        assert identity._manual_names([(dict(wid="w", elems=[e]), dict(book="wafi"), [e], ["محمد"])], late=True) == 0 and e["auto"]["id"] == "noor:1"
    finally:
        identity.MANUAL_PLACES = old


def test_a_word_the_lists_drop_stays_a_place_in_a_book_whose_hand_rules_read_it():
    old = identity.MANUAL_PLACES
    identity.MANUAL_PLACES = {"القمي": [dict(name="القمي", id="noor:3915", books=["safi"], first=True)]}
    try:
        mk = lambda: dict(wid="w", elems=[_place("القمی"), _place("الجواد")])
        assert [e["name"] for e in identity._auto_places(mk(), None, "safi")[0]] == ["القمی", "الجواد"]
        assert [e["name"] for e in identity._auto_places(mk(), None, "other")[0]] == ["الجواد"]      # «القمي» alone: a cited book
        assert [e["name"] for e in identity._auto_places(mk())[0]] == ["الجواد"]
    finally:
        identity.MANUAL_PLACES = old


def test_the_shipped_hand_rules_for_places_are_well_formed():
    rs = [r for v in identity.MANUAL_PLACES.values() for r in v]
    assert len(rs) > 90
    for r in rs:
        assert set(r) <= {"name", "id", "books", "first", "prev", "next", "late", "unsure", "why"} and r["id"].split(":")[0] in ("noor", "kg", "wiki")
        assert r["name"] == identity.names.written_key(r["name"]) and r.get("books"), r     # the key as the table writes it; every rule names its books
        assert all(isinstance(x, str) and x for f in ("prev", "next", "books") for x in r.get(f, []))
    assert identity._manual_place("محمد", "angel24421", 0, ["محمد", "احمد بن عيسي"]) == "noor:9114"     # the Amali of Ahmad b. Isa: al-Muradi
    assert identity._manual_place("محمد", "angel24421", 1, ["جعفر", "محمد"]) is None
    assert identity._manual_place("موسي", "hadithai-072", 1, ["محمد", "موسي", "ابو"]) == "noor:5920"      # the Ja'fariyyat
    assert identity._manual_place("محمد", "angel01361", 0, ["محمد", "احمد"]) is None                    # al-Wafi's «محمد» is a late rule
    assert identity._manual_place("محمد", "angel01361", 0, ["محمد", "احمد"], late=True) == "noor:5698"


def test_a_hand_rule_whose_reader_was_not_sure_is_only_a_suggestion_for_a_place_nothing_else_decided():
    oldn, oldp = identity.MANUAL_NAMES, identity.MANUAL_PLACES
    identity.MANUAL_NAMES = {"المجلسي": dict(id="wiki:aa", unsure=True), "ابن نما": dict(id="wiki:bb", unsure=True, books=["b1"]), "البرسي": "wiki:cc"}
    identity.MANUAL_PLACES = {"محمد": [dict(name="محمد", id="noor:7", books=["b1"], first=True, unsure=True)]}
    try:
        def run(ks, book="b1", **first):
            pl = [_place(k) for k in ks]
            pl[0].update(first)
            row = [(dict(wid="w", elems=pl), dict(book=book), pl, list(ks))]
            assert identity._manual_names(row) + identity._manual_names(row, late=True) == sum(1 for k in ks if k == "البرسي")
            return pl, identity._manual_unsure(row)
        pl, n = run(["محمد", "المجلسي", "ابن نما", "البرسي"])
        assert n == 3 and [e.get("sugg", {}).get("id") for e in pl] == ["noor:7", "wiki:aa", "wiki:bb", None]
        assert all(e["sugg"]["rule"] == "manual_unsure" and not e.get("auto") for e in pl[:3]) and pl[3]["auto"]["id"] == "wiki:cc"
        pl, n = run(["محمد", "ابن نما"], book="b2")                    # other books: the rules say nothing
        assert n == 0 and not any(e.get("sugg") for e in pl)
        pl, n = run(["محمد", "المجلسي"], sugg=dict(id="noor:9", rule="book_p", src="ctx", prec=0.9))
        assert n == 1 and pl[0]["sugg"]["id"] == "noor:9" and pl[1]["sugg"]["id"] == "wiki:aa"      # another rule's suggestion stays
        pl, n = run(["محمد"], auto=dict(id="noor:1", rule="twin", n=1, tot=1, src="twin", prec=0.99))
        assert n == 0 and not pl[0].get("sugg")
    finally:
        identity.MANUAL_NAMES, identity.MANUAL_PLACES = oldn, oldp
    for k, v in identity.MANUAL_NAMES.items():                         # the shipped names: an id, or {id, books?, unsure?}
        i = v["id"] if isinstance(v, dict) else v
        assert i.split(":")[0] in ("noor", "kg", "wiki") and (not isinstance(v, dict) or (set(v) <= {"id", "books", "unsure"} and ("books" in v or v.get("unsure")))), k
    assert all(identity.names.written_key(k) == k for k in identity.MANUAL_NAMES)      # no key in a spelling the table never writes
    assert identity.MANUAL_NAMES["ابن نما"].get("unsure") and identity.MANUAL_NAMES["ابن ابو الحديد"].startswith("wiki:")


def test_family_a_key_that_leans_only_on_the_chains_end_holds_inside_its_book():
    """«علي» as the first name of a chain of al-Kafi says nothing about «علي» opening a chain of another book of the slice."""
    a, n1, b, n2, c, n3 = _place("علی"), _place("ابیه"), _place("علی"), _place("شعبه"), _place("علی"), _place("شعبه")
    a["exact"] = "noor:3915"
    idx = identity._family_index([([a, n1], ["علي", "ابيه"], "kafi")])
    assert identity._family(idx, "علي", "^", "شعبه", "jad") is None             # another book: the end is no neighbour
    assert identity._family(idx, "علي", "^", "شعبه", "kafi")["id"] == "noor:3915"
    assert identity._family(idx, "علي", "^", "ابيه", "jad")["id"] == "noor:3915"   # both neighbours agree: the book does not matter
    m, x, y = _place("زراره"), _place("ابن بکیر"), _place("ابی عبد الله")
    m["exact"] = "noor:2531"
    idx = identity._family_index([([x, m, y], ["ابن بكير", "زراره", "ابو عبد الله"], "kafi")])
    assert identity._family(idx, "زراره", "ابن بكير", "ابو جعفر", "tahdhib")["id"] == "noor:2531"   # a real neighbour carries across books
    one = _place("علی")
    one["exact"] = "noor:3902"
    idx = identity._family_index([([one], ["علي"], "nahj")])
    assert identity._family(idx, "علي", "^", "$", "other") is None and identity._family(idx, "علي", "^", "$", "nahj")["id"] == "noor:3902"


def test_a_full_name_settled_once_elsewhere_in_its_book_or_twice_in_the_corpus_is_that_person(tmp_path):
    import sqlite3
    from icm import config, corpus
    from icm.build import corpus_ctx as cc
    src = str(tmp_path / "v02.sqlite")
    db = sqlite3.connect(src)
    db.executescript("create table hadith(book text); create table chain_narrator(hrow int, aid text, seq int, role text, k text, pid text, tier text, kind text);")
    rows = {1: ("b1", "حماد بن اعين الصايغ", "kg:5"), 2: ("b2", "عمر بن محمد بن معمر", "kg:6"), 3: ("b2", "عمر بن محمد بن معمر", "kg:6"),
            4: ("b3", "ابو بصير", "kg:7"), 5: ("b4", "سعد بن طريف الاسكاف", "kg:8"), 6: ("b4", "سعد بن طريف الاسكاف", "kg:9")}
    for h, (b, k, pid) in rows.items():
        db.execute("insert into hadith values (?)", (b,))
        db.execute("insert into chain_narrator values (?,?,?,?,?,?,?,?)", (h, "a", 0, "narrator", k, pid, "auto", "name"))
    db.commit()
    old = (config.NAMES_DB, corpus._books_meta)
    config.NAMES_DB = str(tmp_path / "names.sqlite")
    corpus._books_meta = {}
    try:
        cc.build(src=src, log=lambda *a: None)
        got = cc.lookup("حماد بن اعين الصايغ", None, None, "b1")
        assert got["id"] == "kg:5" and got["rule"] == "book_full"                   # once in its own book
        assert cc.lookup("حماد بن اعين الصايغ", None, None, "b9") is None             # once is not enough for another book
        assert cc.lookup("عمر بن محمد بن معمر", None, None, "b9")["rule"] == "corpus_full"   # twice, always the same man
        assert cc.lookup("ابو بصير", None, None, "b3") is None                        # two words are no full name
        assert cc.lookup("سعد بن طريف الاسكاف", None, None, "b4") is None             # the book reads it as two men
    finally:
        config.NAMES_DB, corpus._books_meta = old
        cc._META.clear()


def test_an_imam_named_between_two_places_is_the_one_the_relative_after_him_counts_from():
    sadiq, baqir, kazim = (identity._NOOR_OF_KEY[k] for k in ("sadiq", "baqir", "kazim"))
    assert identity._term_imam("عن جعفر عن") == sadiq and identity._term_imam("و بإسناده عن جعفر بن محمد عن") == sadiq
    assert identity._term_imam("عن أبي عبد الله عليه السلام عن") == sadiq and identity._term_imam("عن موسى بن جعفر عن") == kazim
    assert identity._term_imam("عن") is None and identity._term_imam("عن سعد عن") is None and identity._term_imam("المحاسن عن") is None
    assert identity._term_imam("عن أبي جعفر عن") is None                        # (al-Baqir or al-Jawad: not said)
    a = _place("ابو البختری")
    a["exact"] = "noor:6156"
    r = dict(_place("ابیه"), kind="relative", term="عن جعفر عن")
    g = dict(_place("جده"), kind="relative", term="عن جعفر بن محمد عن")
    n = identity._pattern_rules([(dict(wid="w", elems=[a, r, g]), None, [a, r, g], ["ابو البختري", "ابيه", "جده"])], {"w": "shia"})
    assert n == 2 and r["auto"] == dict(id=baqir, rule="term_imam", n=1, tot=1, src="term_imam", prec=0.99)
    assert g["auto"]["id"] == identity._NOOR_OF_KEY["sajjad"]                  # «عن جعفر بن محمد عن جده»: the father of his father
    r2 = dict(_place("ابیه"), kind="relative", term="عن جعفر عن")
    assert identity._pattern_rules([(dict(wid="w", elems=[a, r2]), None, [a, r2], ["ابو البختري", "ابيه"])], {"w": "sunni"}) == 0 and not r2.get("auto")


def test_the_father_after_a_cited_source_is_the_sources_authors_even_when_the_compilation_has_its_own_author(monkeypatch):
    monkeypatch.setattr(identity, "_source_author", lambda rec: "noor:5507")
    monkeypatch.setattr(identity.neighbours, "father_rule", lambda pid: (dict(id="noor:25744", rule="father_of_prev", n=9, tot=9, prec=0.98), None) if pid == "noor:5507" else (None, None))
    def run(sanad):
        col = dict(i=0, name="المجلسي", kind="collector", role="collector", exact="wiki:1", cands=[])
        r = dict(_place("ابی"), kind="relative")
        identity._pattern_rules([(dict(wid="w", elems=[col, r]), dict(sanad=sanad), [r], ["ابو"])], {"w": "shia"})
        return r
    r = run("22 - ع، [علل الشرائع] ، أبي عن سعد")
    assert r["auto"]["id"] == "noor:25744" and r["auto"]["rule"] == "author_father"          # a bracketed citation: the middle level
    r = run("علل الشرائع، أبي عن سعد")
    assert not r.get("auto") and r["sugg"]["id"] == "noor:25744"                              # the title alone: a suggestion


def test_an_uncle_or_a_mother_read_by_hand_is_the_relative_after_the_settled_narrator():
    assert all(r["rel"] in set(identity.RELATION.values()) and r["of"].split(":")[0] in ("noor", "kg") and r["id"] and r["why"]
               for r in __import__("json").load(open(identity.os.path.join(identity.os.path.dirname(identity.__file__), "data", "relatives.json"), encoding="utf-8"))["relatives"])
    base = _place("عبيد الله بن سعد")
    base["exact"] = "kg:5387"
    rel = dict(_place("عمی"), kind="relative")
    n = identity._neighbour_links([(dict(wid="w", elems=[base, rel], tradition="sunni"), None, [base, rel], ["عبيد الله بن سعد", "عمه"])], {"w": "sunni"}, dict(approved={}, rejected=set()))
    assert n == 1 and rel["auto"]["id"] == "kg:8513" and rel["auto"]["rule"] == "relative_by_hand"


def test_a_book_a_siglum_or_a_verb_of_meeting_before_a_name_and_a_broken_first_word_when_a_place_is_read():
    from icm import identity, sanad_parse
    from icm.text import norm
    for written, name in (("المناقب لابن شهراشوب حفص بن غياث", "حفص بن غياث"), ("قرب الاسناد هارون بن مسلم", "هارون بن مسلم"),
                          ("كا علي بن ابراهيم", "علي بن ابراهيم"), ("جلست الى سعيد بن المسيب", "سعيد بن المسيب"),
                          ("بو بكر بن نمير", "ابو بكر بن نمير"), ("الرحمن بن ابي ليلى", "عبد الرحمن بن ابي ليلى"),
                          ("ني سعيد بن معن القرشي", "سعيد بن معن القرشي"), ("ابونصر التمار", "ابو نصر التمار")):
        assert identity.clean_parts(written) == [" ".join(norm(name).split())], written
        assert sanad_parse.strip_nonname(written, False)["core"] == " ".join(norm(written).split())     # which places a chain has: as it was
    assert identity.clean_parts("كا") == [norm("كا")] and identity.not_a_narrator("كا") == "siglum"     # alone it is still a siglum
    assert identity.clean_parts("كنز الكراجكي") == [norm("الكراجكي")] and identity.clean_parts("كنز العمال") == [norm("كنز العمال")]
    assert identity.clean_parts("الرحمن الخثعمي") == [norm("الرحمن الخثعمي")]                         # mended only before «بن»
    assert identity.not_a_narrator("صلاة المكروب") == "wording" and identity.not_a_narrator("اجتمع بنو عبد المطلب") == "wording"


def test_every_settled_place_of_the_table_keeps_the_process_that_settled_it(monkeypatch):
    import json as _j, sqlite3
    from icm.build import chain_narrators as cn
    monkeypatch.setitem(identity._MANUAL, "notes", {"ابو سعيد المكاري": "the reader's note"})
    el = lambda i, name, **more: dict(dict(i=i, name=name, clean=name, kind="name", term=None, cands=[]), **more)
    a = el(0, "سهل", exact="noor:2921")
    b = el(1, "محمد بن علي", auto=dict(id="noor:5486", rule="twin_like", n=1, tot=1, src="twin_like", prec=0.97, ev=dict(copy="kg:5 X #3")))
    c = el(2, "ابو سعيد المكاري", auto=dict(id="noor:7", rule="manual", n=1, tot=1, src="manual", prec=0.97))
    d = el(3, "الحسن بن علي", sugg=dict(id="noor:1169", rule="book_alike_side", n=2, tot=2, src="book_alike", prec=0.8))
    f = el(4, "قال", frag="wording")
    g = el(5, "زراره", exact="noor:2618")
    ch = dict(wid="w", aid="a", source="noor_slots", elems=[a, b, c, d, f, g])
    rows = cn.rows_of(dict(cards={}, chains=[ch]), {"w": 1})
    how = [_j.loads(r[18]) if r[18] else None for r in rows]
    assert len(rows[0]) == 19 and how[0] == {"by": cn._EXACT_BY["noor_slots"]}
    assert how[1] == dict(src="twin_like", n=1, tot=1, prec=0.97, ev=dict(copy="kg:5 X #3"))          # a data file's rule: no neighbours
    assert how[2]["ev"] == dict(read="by hand (data/manual_names.json)", note="the reader's note")
    assert how[3]["before"] == "noor:7" and how[3]["after"] == "noor:2618" and how[3]["n"] == 2    # the frag skipped
    assert how[4] is None
    db = sqlite3.connect(":memory:")
    db.execute(cn.TABLE.replace("create table chain_narrator", "create table main.chain_narrator"))
    db.executemany("insert into chain_narrator values (" + ",".join("?" * 19) + ")", rows)
    cn._rule_table(db)
    cn._added_table(db)
    got = {r[0]: r[1:] for r in db.execute("select rule, tier, rows, process from chain_narrator_rule")}
    assert got["twin_like"][:2] == ("auto", 1) and got["twin_like"][2] and got["book_alike_side"][0] == "suggested" and got[""][0] == "exact"
    kinds = dict(db.execute("select kind, count(*) from chain_narrator_added group by 1"))
    assert kinds["person_made_by_rule"] > 1000 and kinds["name_read_by_hand"] > 1000 and kinds["author_read_by_hand"] and kinds["person_added_by_hand"]
    assert db.execute("select count(*) from chain_narrator_added where kind='name_read_by_hand' and detail like '%note%'").fetchone()[0] > 1000


def test_the_father_who_fits_the_line_goes_before_the_teacher_with_his_first_name(monkeypatch):
    from icm import neighbours as N
    names = {"kg:1": "عبد الله بن عبد الرحمن بن عوف بن عبد عوف", "kg:2": "عبد الرحمن بن صخر", "kg:3": "عبد الرحمن بن عوف بن عبد عوف", "kg:4": "سعد بن مالك"}
    monkeypatch.setattr(N, "tokens", lambda p: tuple(names.get(p, "").split()))
    monkeypatch.setattr(N, "father_token", lambda p: "عبد")
    monkeypatch.setattr(N, "around", lambda p: ({"kg:2": 900, "kg:3": 12, "kg:4": 50}, {}))
    link, hint = N.father_rule("kg:1")
    assert link["id"] == "kg:3" and hint is None                 # not Abu Hurayra
    monkeypatch.setattr(N, "around", lambda p: ({"kg:2": 900, "kg:4": 50}, {}))
    assert N.father_rule("kg:1")[0]["id"] == "kg:2"              # nobody fits: as before
