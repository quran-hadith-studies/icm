"""One man, two records (icm/build/same_man.py)."""
from icm.build import same_man as M

TWO = lambda p, q: 2


def _opp(d):
    return {k: set(range(n)) for k, n in d.items()}


def test_the_evidence_a_pair_needs():
    assert M.enough(5, 0.88, 0) and not M.enough(5, 0.85, 0) and M.enough(5, 0.8, 1)         # often seen: any names
    assert M.enough(3, 0.75, 1) and not M.enough(3, 1, 0)
    assert M.enough(2, 1, 2) and not M.enough(2, 1, 1) and not M.enough(2, 0.9, 2)
    assert M.enough(1, 1, 2, True) and not M.enough(1, 1, 2)


def test_a_record_that_stands_against_two_men_is_joined_with_neither():
    assert M.pick(_opp({("kg:1", "noor:1"): 5, ("kg:1", "noor:2"): 5}), {}, fits=TWO) == {}
    assert M.pick(_opp({("kg:1", "noor:1"): 9, ("kg:1", "noor:2"): 1}), {}, fits=TWO) == {("kg:1", "noor:1"): 9}


def test_joined_men_far_years_and_refused_pairs_stay_apart():
    opp = _opp({("kg:1", "noor:1"): 9})
    assert M.pick(opp, {"noor:1": "noor:1", "kg:7": "noor:1"}, fits=TWO) == {}                       # he has his KG record
    assert M.pick(opp, {}, {"kg:1": 100, "noor:1": 180}.get, fits=TWO) == {}
    assert M.pick(opp, {}, no={frozenset(("kg:1", "noor:1"))}, fits=TWO) == {}
    assert M.pick(opp, {}, {"kg:1": 100, "noor:1": 105}.get, fits=TWO)


def test_copies_set_two_records_against_each_other_only_in_the_same_company():
    nb = lambda a, b: ((a, "نافع"), (b, "سالم"))
    row = lambda h, p, x: (h, p, "exact", None, x)
    pl = {(1, "محمد بن علي"): [row(1, "kg:1", nb("kg:5", None)), row(2, "noor:1", nb("noor:5", None))],            # the neighbours are written alike
          (2, "محمد بن علي"): [row(3, "kg:1", ((None, "سعد"), (None, "زيد"))), row(4, "noor:2", ((None, "عمر"), (None, "بكر")))],
          (3, "ابيه"): [row(5, "kg:1", nb("kg:5", None)), row(6, "noor:3", nb("kg:5", None))]}
    assert M.opposite(pl, {}) == {("kg:1", "noor:1"): {1}}


def test_the_file_joins_one_to_one():
    import json
    got = json.load(open(M.out_path(), encoding="utf-8"))["same"]
    assert len({q for q, _ in got.values()}) == len(got) > 400 and got["kg:720"][0] == "noor:929"
