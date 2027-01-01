"""Known men behind other words in one place (icm/build/lead.py)."""
from icm.build import lead
from test_glued import _rows, db  # noqa: F401  (the table of the steps)

DATA = dict(men=["noor:412", "noor:5"], places={"v02:70#t": [[1, "عياله الحديث علي بن ابراهيم", 0]], "v02:71#t": [[3, "الاصل احمد", 0], [1, "ابو عبد الله", 1]]}, first={"v02:71#t": [[3, "الاصل احمد", "الاصل", 1], [1, "ابو عبد الله", "ابو", 1]]})


def test_he_gets_the_place_and_the_man_before_him_one_of_his_own(db):  # noqa: F811
    before = _rows(db, "seq, pid, tier, rule, how")
    n = lead.run(db, DATA, log=lambda *a: None)
    assert (n["filled"], n["answered"], n["first"]) == (2, 1, 1)
    got = _rows(db, "seq, pid, tier, rule")
    assert got[1, 1] == (1, "noor:412", "suggested", "lead") and got[2, 1] == (1, "noor:2107", "auto", "r")
    assert got[2, 1650] == (3, "noor:5", "suggested", "lead_added") and got[2, 3] == (4, "noor:412", "suggested", "lead")
    lead.run(db, DATA, log=lambda *a: None)
    assert _rows(db, "seq, pid, tier, rule") == got
    lead.run(db, {}, log=lambda *a: None)
    assert _rows(db, "seq, pid, tier, rule, how") == before
