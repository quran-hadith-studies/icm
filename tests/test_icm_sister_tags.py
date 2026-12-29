"""The other copies of a hadith as witnesses for a name its own chain leaves open (icm/build/sister_tags.py, rules sister / sister_name)."""
import json
import sqlite3

from icm import identity
from icm.build import sister_tags as st

FATHER, SON = "noor:1", "noor:2"


def _table(tmp_path, chains, fam):
    src, fdb = str(tmp_path / "v02.sqlite"), str(tmp_path / "families.sqlite")
    db = sqlite3.connect(src)
    db.executescript("create table hadith(id text); create table chain_narrator(hrow int, aid text, i int, k text, pid text, role text, tier text, rule text);")
    for h, pl in chains.items():
        r = db.execute("insert into hadith values (?)", (str(h),)).lastrowid
        db.executemany("insert into chain_narrator values (?,?,?,?,?,?,?,?)",
                       [(r, f"v02:{h}#t", i, k, pid, "narrator", tier, rule) for i, (k, pid, tier, rule) in enumerate(pl)])
    db.commit()
    f = sqlite3.connect(fdb)
    f.execute("create table family(hid integer primary key, f integer)")
    f.executemany("insert into family values (?,?)", fam.items())
    f.commit()
    return src, fdb


def _run(tmp_path, chains, fam):
    src, fdb = _table(tmp_path, chains, fam)
    dst = str(tmp_path / "out.json")
    n = st.run(src=src, families=fdb, dst=dst, log=lambda *a: None)
    return n, json.load(open(dst, encoding="utf-8"))


def test_a_copy_confirms_fills_and_disagrees(tmp_path):
    good = [("علي", FATHER, "exact", None), ("محمد", "kg:7", "exact", None)]
    n, d = _run(tmp_path, {
        10: good,
        11: [("علي", FATHER, "auto", "name"), ("محمد", "kg:7", "suggested", "adj")],      # its own suggestion: confirmed
        12: [("علي", FATHER, "exact", None), ("محمد", None, "none", "open:ambiguous")],   # nobody: filled
        13: [("علي", FATHER, "exact", None), ("محمد", "kg:8", "suggested", "adj")],       # another man: only listed
        14: [("علي", SON, "exact", None), ("محمد", None, "none", "open:ambiguous")],      # other company: nothing
        20: [("علي", FATHER, "exact", None), ("محمد", None, "none", "open:ambiguous")],   # another family: nothing
    }, {10: 10, 11: 10, 12: 10, 13: 10, 14: 10, 20: 20})
    assert n == dict(sure=1, fill=1, other=0, over=0, listed=1)                                   # (the name is his in no other family)
    assert d["sure"] == {"11": {"محمد": "kg:7"}} and d["fill"] == {"12": {"محمد": "kg:7"}} and d["refs"]["12"] == {"محمد": "v02:10"}


def test_copies_that_disagree_or_were_settled_by_the_rule_itself_say_nothing(tmp_path):
    a = ("علي", FATHER, "exact", None)
    n, _ = _run(tmp_path, {10: [a, ("محمد", "kg:7", "exact", None)], 11: [a, ("محمد", "kg:8", "exact", None)], 12: [a, ("محمد", None, "none", "x")]},
                {10: 10, 11: 10, 12: 10})
    assert n == dict(sure=0, fill=0, other=0, over=0, listed=0)
    own = {10: [a, ("محمد", "kg:7", "auto", "sister")], 12: [a, ("محمد", None, "none", "x")]}
    (tmp_path / "b").mkdir()
    n, _ = _run(tmp_path / "b", own, {10: 10, 12: 10})
    assert n == dict(sure=0, fill=0, other=0, over=0, listed=0)


def test_a_filled_place_does_not_confirm_itself_and_a_sure_one_stays(tmp_path):
    a = ("علي", FATHER, "exact", None)
    n, d = _run(tmp_path, {10: [a, ("محمد", "kg:7", "exact", None)], 11: [a, ("محمد", "kg:7", "suggested", "sister_name")],
                           12: [a, ("محمد", "kg:7", "auto", "sister")]}, {10: 10, 11: 10, 12: 10})
    assert n == dict(sure=1, fill=1, other=0, over=0, listed=0) and "12" in d["sure"] and "11" in d["fill"]


def test_a_name_twice_in_a_hadith_as_two_men_is_left_out(tmp_path):
    a = ("علي", FATHER, "exact", None)
    n, _ = _run(tmp_path, {10: [a, ("محمد", "kg:7", "exact", None)],
                           11: [a, ("محمد", "kg:7", "suggested", "adj"), ("محمد", "kg:9", "exact", None)]}, {10: 10, 11: 10})
    assert n["sure"] == n["fill"] == 0


def test_the_rules_give_the_middle_level_and_a_suggestion(monkeypatch):
    monkeypatch.setattr(identity, "SISTERS", {"sure": {"77": {"محمد": "kg:7"}}, "fill": {"77": {"علي": "noor:1", "حسن": "kg:3"}}, "refs": {"77": {"محمد": "v02:10"}}})
    el = lambda k, **kw: dict(kind="name", name=k, clean=k, cands=[], **kw)
    pl = [el("محمد", sugg=dict(id="kg:7", rule="adj")), el("علي"), el("حسن", sugg=dict(id="kg:4", rule="adj"))]
    rows = [(dict(wid="w", elems=pl), dict(corpus="v02", hid=77), pl, ["محمد", "علي", "حسن"])]
    wk = dict(approved={}, rejected=set())
    assert identity._sister_links(rows, wk) == 1 and identity._sister_names(rows, wk) == 1
    assert pl[0]["auto"] == dict(id="kg:7", rule="sister", n=1, tot=1, src="sister", prec=identity.SISTER_PREC, ev=dict(copy="v02:10")) and "sugg" not in pl[0]
    assert pl[1]["sugg"]["rule"] == "sister_name" and pl[2]["sugg"]["id"] == "kg:4"          # what the place has stays
    assert identity._sister_links([(rows[0][0], dict(corpus="v02", hid=77), [el("محمد")], ["محمد"])], dict(rejected={("محمد", "kg:7")})) == 0
    assert "sister" in identity.AUTO_SRC_FA and "sister_name" in identity.SUGG_FA


def test_an_imam_alone_is_no_company_for_a_name_of_one_word():
    imam, other = ("kg:x", "ا"), ("kg:y", "ب")
    j = ("noor:1341", "ابو عبد الله")
    assert not st.beside(((None, None), j), ((None, "ج"), j), short=True)
    assert st.beside(((None, None), j), ((None, "ج"), j)) and st.beside((imam, j), (imam, j), short=True) and st.beside((other, j), (other, imam), short=True)


def _elsewhere(first, n=2):
    a = ("علي", FATHER, "exact", None)
    return {first + i: [a, ("محمد", "kg:7", "exact", None)] for i in range(n)}, {first + i: first + i for i in range(n)}


def test_the_copies_replace_a_mere_suggestion_when_the_name_is_his_elsewhere_too(tmp_path):
    more, fam = _elsewhere(100)
    a = ("علي", FATHER, "exact", None)
    n, d = _run(tmp_path, {10: [a, ("محمد", "kg:7", "exact", None)], 11: [a, ("محمد", "kg:8", "suggested", "adj")],
                           12: [a, ("محمد", "kg:7", "suggested", "sister_other")], **more}, {10: 10, 11: 10, 12: 10, **fam})
    assert n["other"] == 2 and d["other"] == {"11": {"محمد": "kg:7"}, "12": {"محمد": "kg:7"}}       # (and what they replaced before stays)
    (tmp_path / "b").mkdir()                                     # one copy, itself only likely, on one side only: too weak
    n, d = _run(tmp_path / "b", {10: [a, ("محمد", "kg:7", "auto", "name")], 11: [a, ("محمد", "kg:8", "suggested", "adj")], **more}, {10: 10, 11: 10, **fam})
    assert n["other"] == 0 and n["listed"] == 1


def test_a_father_has_company_only_beside_the_same_son(tmp_path):
    t = ("سعد", "noor:9", "exact", None)
    rows = {10: [("علي", FATHER, "exact", None), ("ابيه", "noor:5", "exact", None), t], 11: [("احمد", SON, "exact", None), ("ابيه", None, "none", "x"), t],
            12: [("علي", FATHER, "exact", None), ("ابيه", None, "none", "x"), t]}
    n, d = _run(tmp_path, rows, {10: 10, 11: 10, 12: 10})
    assert d["fill"] == {"12": {"ابيه": "noor:5"}}


def _place(name, pid=None, tier=None, rule="father_of_prev", kind="name"):
    e = dict(name=name, kind=kind, cands=[])
    if pid:
        e[tier] = pid if tier == "exact" else dict(id=pid, rule=rule)
    return e


def test_a_known_father_is_put_only_right_after_his_son(monkeypatch):
    monkeypatch.setattr(identity, "FATHERS", {"noor:660": ["noor:5576", 304]})
    son = lambda: _place("أحمد بن محمد بن عيسى", "noor:660", "exact")
    rel = lambda pid="noor:4935": _place("أبيه", pid, "sugg", kind="relative")
    nxt = lambda: _place("ابن أبي عمير", "noor:4935", "exact")
    a = [son(), rel(), nxt()]
    identity._father_known([(None, dict(sanad="سعد عن أحمد بن محمد بن عيسى عن أبيه عن ابن أبي عمير"), a, [])])
    assert a[1]["auto"]["id"] == "noor:5576" and a[1]["auto"]["rule"] == "father_known" and "sugg" not in a[1]
    b = [son(), rel("noor:203"), nxt()]                              # the second man's father
    identity._father_known([(None, dict(sanad="عن أحمد بن محمد بن عيسى وعلي بن إبراهيم عن أبيه جميعا عن ابن أبي عمير"), b, [])])
    assert b[1]["sugg"]["id"] == "noor:203"
    c = [son(), rel("kg:7"), nxt()]                                  # the other database: mostly the same man
    identity._father_known([(None, dict(sanad="عن أحمد بن محمد بن عيسى عن أبيه عن ابن أبي عمير"), c, [])])
    assert c[1]["sugg"]["id"] == "kg:7"


def test_the_sources_links_make_the_table_of_fathers():
    from icm.build import fathers
    pairs = [("noor:1", "noor:5")] * 10 + [("noor:1", "noor:6")] + [("noor:2", "noor:5")] + [("noor:3", "noor:5"), ("noor:3", "noor:6")]
    assert fathers.table(pairs, {}) == {"noor:1": ["noor:5", 10]}


def test_the_copies_man_stands_in_place_of_a_suggestion_but_not_of_a_reading(monkeypatch):
    monkeypatch.setattr(identity, "SISTERS", dict(other={"11": {"محمد": "kg:7"}}, refs={"11": {"محمد": "v02:10"}}))
    wk = dict(rejected=set())
    for rule, want in (("adj", "kg:7"), ("gpt_research_unsure", "kg:8")):
        e = _place("محمد", "kg:8", "sugg", rule)
        identity._sister_other([(None, dict(corpus="v02", hid=11), [e], ["محمد"])], wk)
        assert e["sugg"]["id"] == want


def test_a_suggestion_of_another_century_between_two_settled_neighbours_is_dropped(monkeypatch):
    years = {"kg:1": 516, "kg:2": 251, "kg:3": 204, "kg:4": 142, "kg:5": 245}
    monkeypatch.setattr(identity, "_death", years.get)
    known = {}
    monkeypatch.setattr(identity.neighbours, "pairs", lambda c, a, b: known.get(c, 0))
    row = lambda mid, rule="book_name": [_place("المؤلف", "kg:1", "exact"), _place("محمد", "kg:5", "exact"), _place("حميد", mid, "sugg", rule), _place("النضر", "kg:3", "exact")]
    for mid, rule, pairs, gone in (("kg:4", "book_name", 0, True), ("kg:2", "book_name", 0, False), ("kg:4", "book_name", 9, False), ("kg:4", "gpt_research_unsure", 0, False)):
        known["kg:4"] = pairs
        pl = row(mid, rule)
        identity._clashing([(None, None, pl, [])])
        assert ("sugg" not in pl[2]) == gone, (mid, rule, pairs)


def test_the_death_years_read_by_hand_go_first():
    import json, os
    d = json.load(open(os.path.join(os.path.dirname(identity.__file__), "data", "death_years.json"), encoding="utf-8"))["persons"]
    k, x = next((k, x) for k, x in d.items() if x["year"])
    assert identity._death(k) == x["year"] and identity._death("wiki:x") is None


def test_the_sources_links_against_our_counting():
    from icm import identity
    from icm.build import sister_tags as S
    nb = (("noor:9", "a"), ("noor:8", "b"))
    copies = [(2, "noor:2", "exact", None, nb), (3, "noor:2", "exact", None, nb)]
    ours = lambda rule, pid="noor:1": (1, pid, "auto", rule, nb)
    assert S.decide([ours("twin_fuzzy")] + copies, {}) == {1: ("over", "noor:2", 2, "noor:1", True)}
    assert S.decide([ours("manual")] + copies, {}) == {}                                        # a reader's word stands
    assert S.decide([ours("ctx3", "kg:1")] + copies, {}) == {}                                  # perhaps the same man in the other database
    assert S.decide([ours("ctx3"), (4, "noor:1", "exact", None, nb)] + copies, {}) == {}          # the sources disagree
    assert S.decide([(1, "noor:2", "suggested", "sister_other", nb), (5, "noor:1", "auto", "ctx3", nb)] + copies, {})[1][:2] == ("other", "noor:2")   # and it lasts
    assert identity._BY_COUNT == S.COUNTED


def test_sister_over_in_the_rules(monkeypatch):
    from icm import identity
    monkeypatch.setattr(identity, "SISTERS", dict(over={"7": {"n": "noor:2"}}, refs={"7": {"n": "v02:5"}}))
    a, b = dict(name="n", kind="name", auto=dict(id="noor:1", rule="ctx3")), dict(name="n", kind="name", auto=dict(id="noor:1", rule="manual"))
    rec = dict(hid=7, corpus="v02")
    assert identity._sister_over([(None, rec, [a, b], ["n", "n"])]) == 1
    assert "auto" not in a and a["sugg"]["id"] == "noor:2" and a["sugg"]["ev"] == dict(copy="v02:5", instead="noor:1") and b["auto"]["id"] == "noor:1"


def test_an_imam_stands_by_his_kunya_and_his_line():
    from icm import identity as I
    P = lambda *ids: [dict(auto=dict(id=f"noor:{i}")) for i in ids]
    assert I._imam_stands("محمد بن علي", P(2107, 5485, 4013), 1, "noor:5485", "noor:5555")            # الصادق عن محمد بن علي عن السجاد
    assert I._imam_stands("ابو جعفر", P(77, 5485), 1, "noor:5485", "noor:2107")                       # «أبو جعفر» is never al-Sadiq
    assert not I._imam_stands("ابو جعفر", P(77, 5485), 1, "noor:5485", "noor:5486")                   # but he may be al-Jawad
    assert not I._imam_stands("ابو الحسن", P(77, 4231), 1, "noor:4231", "noor:5936")
    assert not I._imam_stands("حماد", P(77, 2294), 1, "noor:2294", "noor:2297")


def test_the_opening_man_a_copy_has_in_its_isnad(monkeypatch):
    from icm import identity as I
    monkeypatch.setattr(I, "SISTERS", dict(sure={"7": {"n": "kg:1"}}, refs={"7": {"n": "v02:5"}}))
    a, b = dict(name="n", kind="name", sugg=dict(id="kg:1", rule="opening")), dict(name="n", kind="name", sugg=dict(id="kg:2", rule="opening"))
    rec = dict(hid=7, corpus="v02")
    assert I._sister_opening([(None, rec, [a, b], ["n", "n"])], dict(rejected=set())) == 1
    assert a["auto"]["rule"] == "sister" and "sugg" not in a and "auto" not in b
