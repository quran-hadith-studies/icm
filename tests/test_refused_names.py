"""Whom a written name does not name (build/refused_names.py, identity._refused)."""
import pytest

from icm import identity
from icm.build import refused_names as R


def test_verdict(monkeypatch):
    monkeypatch.setattr(R.widefit, "_eq", lambda a, b: 2 if a == b else 0)
    assert R.verdict(["محمد", "قيس"], ["محمد", "مسلم"], []) == "no"
    assert R.verdict(["محمد", "الحسين"], ["محمد", "الحسن"], []) == "slip"
    assert R.verdict(["عبد_الله", "يوسف"], ["يوسف", "عبد_الله"], []) == "slip"
    assert R.verdict(["محمد", "احمد"], ["محمد", "علي", "احمد"], []) is None             # named after a forefather
    assert R.verdict(["يزيد", "حبيب"], ["يزيد", "سويد"], [["يزيد", "حبيب"]]) is None     # another form of his
    assert R.verdict(["محمد"], ["علي", "مسلم"], []) is None


def test_a_second_name_the_sources_link_is_not_refused():
    look = lambda k, p: "no"
    rows = [("n", "kg:1", "exact", None, 40), ("n", "kg:1", "auto", "ctx3", 9), ("n", "kg:2", "auto", "twin", 2), ("n", "noor:3", "auto", "ctx3", 6)]
    assert R.refuse(rows, look) == {"n": {"kg:2": "no"}}                               # noor:3 is all the other database has under the name
    assert R.refuse(rows, look, {"kg:2": "m", "kg:1": "m"}) == {}                      # one man with two records
    assert R.refuse([("n", "kg:1", "exact", None, 2), ("n", "kg:2", "auto", "twin", 1)], look) == {}      # too few places to tell
    assert R.refuse([("n", "kg:1", "exact", None, 40), ("n", "kg:2", "auto", "manual", 1)], look) == {}   # a reader put him there


@pytest.fixture
def refused(monkeypatch):
    monkeypatch.setattr(identity, "REFUSED", {"n": {"kg:2": "no", "kg:3": "slip"}})


def _rows(*places):
    return [(None, None, list(places), ["n"] * len(places))]


def test_refused_places(refused):
    a, b = dict(auto=dict(id="kg:2", rule="ctx3")), dict(auto=dict(id="kg:3", rule="ctx3"))
    c, d = dict(auto=dict(id="kg:2", rule="manual")), dict(sugg=dict(id="kg:2", rule="default"))
    x = dict(exact="kg:2")
    assert identity._refused(_rows(a, b, c, d, x)) == 2
    assert a == {} and d == {} and b["sugg"]["id"] == "kg:3" and "auto" not in b and c["auto"] and x == dict(exact="kg:2")


def test_a_slip_waits_for_a_better_answer(refused):
    e = dict()
    assert identity._not_him(e, "n", dict(id="kg:3", rule="twin")) and not identity._not_him(e, "n", dict(id="kg:1", rule="ctx3"))
    e["auto"] = dict(id="kg:1", rule="ctx3")
    identity._refused(_rows(e))
    assert e == dict(auto=dict(id="kg:1", rule="ctx3"))


def test_bin_for_ibn():
    assert identity._ibn("بن لهيعه") == "ابن لهيعه" and identity._ibn("بن محمد بن علي") == "بن محمد بن علي"
    assert identity._ibn("محمد بن علي") == "محمد بن علي" and identity._ibn("بن") == "بن" and identity._ibn(None) is None
