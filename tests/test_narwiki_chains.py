"""The narrator wiki over the linked chains of the hadith database (narwiki/chains.py); skipped without fastapi."""
import os
import sqlite3

import pytest

from test_narwiki_api import env  # noqa: F401  (the small wiki)
from narwiki import chains, config, store

SCHEMA = """
create table place(hid integer, a text, i integer, g integer, role text, name text, term text, person integer, tier text, primary key (hid, a, i));
create table person(id integer primary key, name text, label text, grade text, rank text, tabaqa text, death integer,
  n_hadith integer, n_books integer, n_teachers integer, n_students integer, n_sunni integer, n_shia integer);
create table person_alias(wiki_id integer primary key, id integer);
create table pair(teacher integer, student integer, n integer);
create table book_person(b integer, person integer, n integer);
create table book(b integer primary key, code text, title text, author text, death integer, tradition text);
create table pos(hid integer primary key, b integer, ord integer, ch integer, vol integer, page text);
insert into book values(1,'x1','المتأخر','',400,'shia'),(2,'x2','المتقدم','',200,'sunni');
insert into pos values(10,1,1,null,2,'33'),(20,2,1,null,null,'4'),(30,2,2,null,null,'5');
"""


@pytest.fixture
def linked(env, monkeypatch):  # noqa: F811
    t, d, p = env
    with store.connect(config.DB, readonly=True) as w:
        a, b, c = [r[0] for r in w.execute("select id from person where status='active' order by id limit 3")]
    path = os.path.join(d, "chains.sqlite")
    k = sqlite3.connect(path)
    k.executescript(SCHEMA)
    k.executemany("insert into place values(?,'t',?,?,'narrator',?,?,?,?)", [
        (10, 1, 1, "ب", "عن", b, "exact"), (10, 2, 2, "ا", "عن", a, "exact"), (10, 3, 3, "ج", "عن", c, "exact"),
        (20, 1, 1, "ا", "عن", a, "auto"), (20, 2, 1, "ب", "و", b, "auto"), (20, 3, 2, "ج", "عن", c, "auto"),
        (30, 1, 1, "ا", "عن", a, "suggested")])
    k.executemany("insert into person values(?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (a, "ا", "ا", "ثقة", None, "الطبقة 3", 120, 2, 2, 1, 1, 1, 1), (b, "ب", "ب", None, "ضعيف", "الطبقة 4", 150, 2, 2, 2, 0, 2, 0), (c, "ج", "ج", None, None, None, None, 9, 1, 0, 2, 0, 9)])
    k.executemany("insert into person_alias values(?,?)", [(a, a), (b, b), (c, c)])
    k.executemany("insert into pair values(?,?,?)", [(c, a, 2), (a, b, 1), (c, b, 1)])
    k.executemany("insert into book_person values(?,?,?)", [(1, a, 1), (2, a, 1)])
    k.commit()
    k.close()
    monkeypatch.setattr(config, "chains_db", lambda: path)
    monkeypatch.setattr(config, "v02_db", lambda: os.path.join(d, "none.sqlite"))
    return t, a, b, c


def test_overview_and_hadiths(linked):
    t, a, b, c = linked
    ch = t.get(f"/narrator/api/person/{a}").json()["chains"]
    assert (ch["n_hadith"], ch["n_sure"], ch["n_suggested"]) == (2, 2, 1)
    assert [x["person_id"] for x in ch["teachers"]] == [c] and [x["person_id"] for x in ch["students"]] == [b]
    url = f"/narrator/api/person/{a}/hadiths?src=v02"
    ids = lambda q="": [x["hadith_id"] for x in t.get(url + q).json()["items"]]
    assert ids() == [20, 30, 10]                                    # the oldest book first
    assert ids("&sure=1") == [20, 10] and ids("&sure=0") == [30] and ids("&book=x1") == [10]
    assert ids(f"&teacher={c}") == [20, 10]                         # over a parallel «و» narrator too
    assert ids(f"&teacher={c}&student={b}") == [10] and ids(f"&teacher={b}") == []
    assert t.get(url).json()["items"][2]["cite"] == "ج 2، ص 33"


def test_list_filters_and_order(linked):
    t, a, b, c = linked
    ids = lambda q: [x["id"] for x in t.get("/narrator/api/search?" + q).json()["items"]]
    assert ids("sort=hadith")[0] == c
    assert ids("grade=thiqa") == [a] and ids("grade=weak") == [b] and ids("tradition=shia") == [c] and ids("tradition=both") == [a]
    assert ids("death_from=130&death_to=160") == [b] and ids("tabaqa=الطبقة 3") == [a]
    assert ids("sort=nonsense") == ids("")


def test_without_the_file_the_wiki_is_as_before(env, monkeypatch):  # noqa: F811
    t, d, p = env
    monkeypatch.setattr(config, "chains_db", lambda: os.path.join(d, "none.sqlite"))
    assert t.get("/narrator/api/filters").json() == dict(tabaqa=[], grades=[])
    r = t.get("/narrator/api/search?grade=thiqa&sort=hadith").json()
    assert r["total"] and "chains" not in r["items"][0]
    assert not os.path.exists(os.path.join(d, "none.sqlite"))
    assert t.get(f"/narrator/api/person/{r['items'][0]['id']}").json()["chains"] is None
    assert chains.hadiths(1) == dict(total=0, items=[])


def test_persons_shown_as_one_are_one_row_and_one_page(linked):
    t, a, b, c = linked
    k = sqlite3.connect(config.chains_db())
    k.execute("update person_alias set id=? where wiki_id=?", (a, b))
    k.commit()
    k.close()
    get = lambda u: t.get("/narrator/api" + u).json()
    classic, one = get("/search?limit=200"), get("/search?limit=200&version=v1m")
    assert one["total"] == classic["total"] - 1 == len(one["items"])
    old = {x["id"]: x for x in classic["items"]}
    row = {x["id"]: x for x in one["items"]}
    assert b in old and b not in row and set(row[a]["ext"]) == set(old[a]["ext"]) | set(old[b]["ext"])
    for q in (old[b]["ext"][0], str(b), old[b]["display_name"]):        # found by the other record's id, number and name
        assert a in [x["id"] for x in get(f"/search?version=v1m&q={q}")["items"]]
    assert get("/search?version=v1m&limit=1&offset=1")["items"][0]["id"] == one["items"][1]["id"]
    p = get(f"/person/{b}?version=v1m")
    assert p["person"]["id"] == a and p["person"]["requested"] == b and [x["id"] for x in p["also"]] == [b]
    assert set(p["person"]["ext"]) == set(row[a]["ext"])
    assert not [s for s in p["suggestions"] if {s["a_now"], s["b_now"]} <= {a, b}]
    p = get(f"/person/{b}")                                             # editing works on the record itself
    assert p["person"]["id"] == b and p["also"] == [] and set(p["person"]["ext"]) == set(old[b]["ext"])
