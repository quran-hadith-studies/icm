"""narwiki.deaths: the corrected death years on a temporary wiki, and the data file itself.

    python3 -m pytest tests/test_narwiki_deaths.py -q
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from narwiki import deaths, seed, store, version  # noqa: E402
from test_narwiki_store import fresh  # noqa: E402

HAND = dict(kind="wiki", ext_id="aaa", display_name="المنذري", n_narr=0,
            fields=[("name", "المنذري", "wiki"), ("death_lo", "1329", "wiki"), ("death_hi", "1329", "wiki")])


def year(c, pid):
    return sorted((f["field"], f["value"]) for f in store.fields_of(c, pid) if f["field"] in deaths.FIELDS)


def test_plan_apply_revert(tmp_path):
    c, path, (a, b, z, h) = fresh(str(tmp_path))
    with c:
        m = seed.insert_record(c, HAND)
    data = {"persons": {
        "kg:10": dict(name="سفيان", year=None, was=198, why="another man's"),                     # taken away
        "kg:20": dict(name="الزهري", year=125, was=124, why="slip", source="x"),                  # corrected
        "noor:2": dict(name="زرارة", year=150, was=None, why="none before"),                      # new
        "noor:1": dict(name="سفيان", year=198, was=199, why="an editor changed it"),              # the wiki has none by now: left alone
        "wiki:other": dict(name="المنذري", year=656, was=1329, why="copied"),                      # another seeding's token: found by name + year
        "noor:77": dict(name="لا أحد", year=1, was=None, why="")}}
    p = deaths.plan(c, data)
    assert [x["key"] for x in p["do"]] == ["kg:10", "kg:20", "noor:2", "wiki:other"]
    assert [x[0] for x in p["changed"]] == ["noor:1"] and [x[0] for x in p["missing"]] == ["noor:77"] and p["done"] == 0
    before = c.execute("select max(id) from revision").fetchone()[0] or 0
    assert deaths.apply(c, p["do"]) == 4
    assert year(c, b) == [] and year(c, h) == [("death_hi", "125"), ("death_lo", "125")]
    assert year(c, z) == [("death_hi", "150"), ("death_lo", "150")] and year(c, m) == [("death_hi", "656"), ("death_lo", "656")]
    again = deaths.plan(c, data)
    assert again["do"] == [] and again["done"] == 4                                                # a second run changes nothing
    r = c.execute("select id from revision where person_id=? and id>?", (h, before)).fetchone()[0]
    store.revert(c, r, "ali")
    assert year(c, h) == [("death_hi", "124"), ("death_lo", "124")]                                # an ordinary revision


def test_the_data_file():
    d = deaths.load()
    for k, e in d["persons"].items():
        assert k.split(":")[0] in ("noor", "kg", "wiki", "dirayah") and e["name"] and e["why"], k
        assert "سال وفات: " in deaths.note_of(e)
        assert e["year"] != e["was"] and (e["year"] is None or 0 < e["year"] < 1450), k
    for k, y in d["books"].items():
        a, _, was = k.rpartition("|")
        assert a and (not was or was.isdigit()) and str(y) != was and (y is None or 0 < y < 1450), k


def test_namesakes_of_one_lineage_are_two_men():
    one = version._same_known
    assert not one(dict(nickname="مسلم بن يسار الطنبذي", tabaka=4), dict(nickname="مسلم بن يسار الجهني", tabaka=3))
    assert not one(dict(nickname="سليمان بن موسى القرشي", tabaka=8), dict(nickname="سليمان بن موسى القرشي", tabaka=5))
    assert one(dict(nickname="محمد بن هبة الله الصوفي", tabaka=25), dict(nickname="محمد بن هبة الله الصوفي", tabaka=25))
    pol = version.load_policy("v1m")
    assert pol["dup"]["same_known_name"] and all(x["a"].startswith("noor:") and x["b"].startswith("kg:") and x["why"] for x in pol["not_one"])


def test_a_pair_read_to_be_two_is_not_joined(tmp_path):
    c, path, (a, b, z, h) = fresh(str(tmp_path))
    with c:
        store.add_suggestion(c, a, b, "link_kg", 2.2, dict(confidence="high", ctx=4, death_gap=None))
    c.close()
    pol = {"name": "t", "wiki_merges": "all", "noor_kg": {"kinds": ["link_kg"], "confidence": ["high"]}}
    for no, together in (([], True), ([dict(a="noor:1", b="kg:10", why="two men")], False)):
        out = str(tmp_path / f"{together}.sqlite")
        p = version.load_policy(_file(tmp_path, dict(pol, not_one=no)))
        version.build(p, path, out, log=lambda m: None)
        import sqlite3
        g = dict(sqlite3.connect(out).execute("select kind, person_id from ext where (kind, ext_id) in (values ('noor','1'),('kg','10'))"))
        assert (g["noor"] == g["kg"]) is together


def _file(tmp_path, pol):
    import json
    f = tmp_path / "p.json"
    f.write_text(json.dumps(pol), encoding="utf-8")
    return str(f)
