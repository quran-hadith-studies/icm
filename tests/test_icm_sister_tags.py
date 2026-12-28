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
    assert n == dict(sure=1, fill=1, other=1)
    assert d["sure"] == {"11": {"محمد": "kg:7"}} and d["fill"] == {"12": {"محمد": "kg:7"}} and d["refs"]["12"] == {"محمد": "v02:10"}


def test_copies_that_disagree_or_were_settled_by_the_rule_itself_say_nothing(tmp_path):
    a = ("علي", FATHER, "exact", None)
    n, _ = _run(tmp_path, {10: [a, ("محمد", "kg:7", "exact", None)], 11: [a, ("محمد", "kg:8", "exact", None)], 12: [a, ("محمد", None, "none", "x")]},
                {10: 10, 11: 10, 12: 10})
    assert n == dict(sure=0, fill=0, other=0)
    own = {10: [a, ("محمد", "kg:7", "auto", "sister")], 12: [a, ("محمد", None, "none", "x")]}
    (tmp_path / "b").mkdir()
    n, _ = _run(tmp_path / "b", own, {10: 10, 12: 10})
    assert n == dict(sure=0, fill=0, other=0)


def test_a_filled_place_does_not_confirm_itself_and_a_sure_one_stays(tmp_path):
    a = ("علي", FATHER, "exact", None)
    n, d = _run(tmp_path, {10: [a, ("محمد", "kg:7", "exact", None)], 11: [a, ("محمد", "kg:7", "suggested", "sister_name")],
                           12: [a, ("محمد", "kg:7", "auto", "sister")]}, {10: 10, 11: 10, 12: 10})
    assert n == dict(sure=1, fill=1, other=0) and "12" in d["sure"] and "11" in d["fill"]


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
