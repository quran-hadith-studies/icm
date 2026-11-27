"""Book authors that no narrator database holds become persons of the narrator wiki (source «books»); ICM links the collector to them."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icm import authors
from icm.authors import key_of
from narwiki import authors as nw_authors, lookup, store


def _files(tmp_path):
    rec = lambda a, d, n, ids=(), known=(): dict(author=a, death=d, n_books=n, ids=list(ids), known=list(known), ambiguous={}, by="name+death" if ids else None, by_name=[])
    table = {key_of("الفيض الكاشاني", 1091): rec("الفيض الكاشاني", 1091, 34),
             key_of("فیض کاشانی، محمد بن شاه مرتضی", 1091): rec("فیض کاشانی، محمد بن شاه مرتضی", 1091, 9),
             key_of("ابن عبد البر", 463): rec("ابن عبد البر", 463, 47, ids=["kg:34368"]),
             key_of("خطب الإمام علي (ع)", 40): rec("خطب الإمام علي (ع)", 40, 3)}
    (tmp_path / "authors.json").write_text(json.dumps(dict(authors=table), ensure_ascii=False))
    books = {"b1": dict(title="الوافي (دار)", author="الفيض الكاشاني", death=1091), "b2": dict(title="علم اليقين", author="فیض کاشانی، محمد بن شاه مرتضی", death=1091)}
    (tmp_path / "books.json").write_text(json.dumps(books, ensure_ascii=False))
    return str(tmp_path / "authors.json"), str(tmp_path / "books.json")


def test_the_plan_makes_one_person_of_an_authors_spellings_and_leaves_out_linked_authors_and_imams(tmp_path):
    a, b = _files(tmp_path)
    pl = nw_authors.plan(a, b, with_databases=False)
    assert len(pl["persons"]) == 1 and len(pl["skipped"]) == 1
    p = pl["persons"][0]
    assert p["death"] == 1091 and p["n_books"] == 43 and p["name"] == "الفيض الكاشاني" and p["alias"] == ["محمد بن شاه مرتضی فیض کاشانی"]
    assert "الوافي" in p["note"] and "علم اليقين" in p["note"] and len(p["keys"]) == 2


def test_the_persons_are_written_once_with_the_source_books_and_ICM_links_them(tmp_path, monkeypatch):
    a, b = _files(tmp_path)
    db = str(tmp_path / "wiki.sqlite")
    monkeypatch.setattr("narwiki.config.DB", db)
    c = store.connect(db)
    ps = nw_authors.plan(a, b, with_databases=False)["persons"]
    got = nw_authors.apply(c, ps)
    assert got.pop("_made") == 1 and len(got) == 2
    tok = got[ps[0]["keys"][0]]["ids"][0]
    assert tok == "wiki:" + nw_authors.token_of(ps[0]["keys"]) == "wiki:" + nw_authors.token_of(ps[0]["keys"][::-1])      # the same id on every machine
    pid = store.by_ext(c, "wiki", tok[5:])
    assert {f["field"]: f["source"] for f in store.fields_of(c, pid)}["death_lo"] == "books"
    assert store.by_ext(c, "author", ps[0]["keys"][1]) == pid
    again = nw_authors.apply(c, ps)                                    # idempotent
    assert again.pop("_made") == 0 and again[ps[0]["keys"][0]]["ids"] == [tok]
    assert lookup.wiki_people([tok])[tok]["death"] == [1091, 1091]
    # the table ICM reads: the author the databases do not know is linked to his wiki person
    (tmp_path / "author_wiki.json").write_text(json.dumps(dict(authors=got)))
    monkeypatch.setattr(authors, "AUTHORS_JSON", a)
    monkeypatch.setattr(authors, "AUTHOR_WIKI_JSON", str(tmp_path / "author_wiki.json"))
    monkeypatch.setattr(authors, "_table", None)
    assert authors.lookup("الفيض الكاشاني", 1091)["ids"] == [tok]
    assert authors.lookup("ابن عبد البر", 463)["ids"] == ["kg:34368"] and authors.lookup("خطب الإمام علي (ع)", 40) is None


def test_the_catalogue_adds_its_facts_to_the_person_a_database_holds_for_a_surely_linked_author(tmp_path, monkeypatch):
    db = str(tmp_path / "wiki.sqlite")
    c = store.connect(db)
    pid = store.add_person(c, "أحمد بن عيسى بن زيد", [("name", "أحمد بن عيسى بن زيد")], "t", ext=[("kg", "34794")])
    rec = lambda a, d, n, ids, by: dict(author=a, death=d, n_books=n, ids=ids, known=[], ambiguous={}, by=by, by_name=[])
    table = {key_of("احمد بن عیسی", 247): rec("احمد بن عیسی", 247, 2, ["kg:34794"], "prefix+death"),
             key_of("ابن قتيبة", 276): rec("ابن قتيبة", 276, 5, ["kg:99"], "name+death"),
             key_of("فلان بن فلان", 300): rec("فلان بن فلان", 300, 1, ["kg:34794"], "by_words")}
    (tmp_path / "authors.json").write_text(json.dumps(dict(authors=table), ensure_ascii=False))
    (tmp_path / "books.json").write_text(json.dumps({"b": dict(title="أمالي أحمد بن عيسى", author="احمد بن عیسی", death=247)}, ensure_ascii=False))
    items = nw_authors.enrich_plan(c, str(tmp_path / "authors.json"), str(tmp_path / "books.json"))
    assert len(items) == 1 and items[0]["pid"] == pid
    got = dict((f, v) for f, v in items[0]["add"])
    assert got["death_lo"] == "247" and got["alias"] == "احمد بن عیسی" and "أمالي أحمد بن عيسى" in got["note"]
    assert nw_authors.enrich_apply(c, items) == 1
    assert {f["source"] for f in store.fields_of(c, pid) if f["field"] == "death_lo"} == {"books"}
    assert nw_authors.enrich_plan(c, str(tmp_path / "authors.json"), str(tmp_path / "books.json")) == []        # once is enough


def test_spellings_joined_by_hand_are_one_person_though_the_catalogues_years_differ(tmp_path, monkeypatch):
    rec = lambda a, d, n: dict(author=a, death=d, n_books=n, ids=[], known=[], ambiguous={}, by=None, by_name=[])
    table = {key_of("العلامة المجلسي", 1111): rec("العلامة المجلسي", 1111, 141), key_of("مجلسی، محمدباقر بن محمدتقی", 1110): rec("مجلسی، محمدباقر بن محمدتقی", 1110, 7),
             key_of("الحر العاملي", 1104): rec("الحر العاملي", 1104, 55)}
    (tmp_path / "authors.json").write_text(json.dumps(dict(authors=table), ensure_ascii=False))
    (tmp_path / "books.json").write_text("{}")
    a, b = str(tmp_path / "authors.json"), str(tmp_path / "books.json")
    monkeypatch.setattr(authors, "ALIASES_JSON", str(tmp_path / "none.json"))
    assert len(nw_authors.plan(a, b, with_databases=False)["persons"]) == 3
    (tmp_path / "al.json").write_text(json.dumps(dict(groups=[dict(who="al-Majlisi", spellings=["العلامة المجلسي|1111", "مجلسی، محمدباقر بن محمدتقی|1110"])]), ensure_ascii=False))
    monkeypatch.setattr(authors, "ALIASES_JSON", str(tmp_path / "al.json"))
    ps = nw_authors.plan(a, b, with_databases=False)["persons"]
    assert len(ps) == 2 and ps[0]["name"] == "العلامة المجلسي" and ps[0]["n_books"] == 148 and len(ps[0]["keys"]) == 2


def test_an_author_read_as_absent_is_made_though_a_database_person_carries_his_words_and_a_group_of_authors_is_not_a_person(tmp_path, monkeypatch):
    rec = lambda a, d, n, **kw: dict(dict(author=a, death=d, n_books=n, ids=[], known=[], ambiguous={}, by=None, by_name=[]), **kw)
    table = {key_of("بحرانی، عبد الله بن نور الله", 1148): rec("بحرانی، عبد الله بن نور الله", 1148, 4, absent="read by hand"),
             key_of("ملا علي القاري", 1014): rec("ملا علي القاري", 1014, 7),
             key_of("محمد بن إسماعيل الأمير الصنعاني", 211): rec("محمد بن إسماعيل الأمير الصنعاني", 211, 2),
             key_of("أحمد بن محمد الطبري / علي بن سهل الطبري", 247): rec("أحمد بن محمد الطبري / علي بن سهل الطبري", 247, 1),
             key_of("مجموعة مؤلفين", 250): rec("مجموعة مؤلفين", 250, 3), key_of("مؤلف مجهول", 250): rec("مؤلف مجهول", 250, 1),
             key_of("تحقيق ضياء الدين المحمودي", 1499): rec("تحقيق ضياء الدين المحمودي", 1499, 1)}
    (tmp_path / "authors.json").write_text(json.dumps(dict(authors=table), ensure_ascii=False))
    (tmp_path / "books.json").write_text("{}")
    (tmp_path / "al.json").write_text(json.dumps(dict(groups=[dict(who="al-San'ani", death=1182, spellings=["محمد بن إسماعيل الأمير الصنعاني|211"])]), ensure_ascii=False))
    monkeypatch.setattr(authors, "ALIASES_JSON", str(tmp_path / "al.json"))
    monkeypatch.setattr(nw_authors, "_existing", lambda persons, window=3: {p["keys"][0]: ["kg:1"] for p in persons if "الصنعاني" not in p["name"]})
    pl = nw_authors.plan(str(tmp_path / "authors.json"), str(tmp_path / "books.json"))
    assert sorted(p["name"] for p in pl["persons"]) == ["عبد الله بن نور الله بحرانی", "محمد بن إسماعيل الأمير الصنعاني"]
    assert [p["name"] for p in pl["maybe_existing"]] == ["ملا علي القاري"]                 # nobody has read his candidates yet
    assert len(pl["skipped"]) == 4
    assert next(p for p in pl["persons"] if "الصنعاني" in p["name"])["death"] == 1182      # the catalogue's 211 is wrong; the hand group says when he died


def test_a_spelling_without_a_year_is_an_author_only_through_a_hand_group(tmp_path, monkeypatch):
    rec = lambda a, d, n: dict(author=a, death=d, n_books=n, ids=[], known=[], ambiguous={}, by=None, by_name=[])
    table = {key_of("علي بن الحسن الطبرسي", 650): rec("علي بن الحسن الطبرسي", 650, 1), key_of("طبرسی، علی بن حسن", None): rec("طبرسی، علی بن حسن", None, 2),
             key_of("الخطيب التبريزي", None): rec("الخطيب التبريزي", None, 1), key_of("حائری، محمد بن ابی طالب", None): rec("حائری، محمد بن ابی طالب", None, 1)}
    (tmp_path / "authors.json").write_text(json.dumps(dict(authors=table), ensure_ascii=False))
    (tmp_path / "books.json").write_text(json.dumps({"b": dict(title="مشکاة الأنوار", author="طبرسی، علی بن حسن")}, ensure_ascii=False))
    (tmp_path / "al.json").write_text(json.dumps(dict(groups=[dict(who="al-Tabrisi", spellings=["علي بن الحسن الطبرسي|650", "طبرسی، علی بن حسن|"]),
                                                              dict(who="al-Tabrizi", death=741, spellings=["الخطيب التبريزي|"])]), ensure_ascii=False))
    monkeypatch.setattr(authors, "ALIASES_JSON", str(tmp_path / "al.json"))
    pl = nw_authors.plan(str(tmp_path / "authors.json"), str(tmp_path / "books.json"), with_databases=False)
    got = {p["name"]: p for p in pl["persons"]}
    assert sorted(got) == ["الخطيب التبريزي", "علی بن حسن طبرسی"] and [v["author"] for v in pl["skipped"]] == ["حائری، محمد بن ابی طالب"]
    assert got["علی بن حسن طبرسی"]["death"] == 650 and len(got["علی بن حسن طبرسی"]["keys"]) == 2 and "مشکاة الأنوار" in got["علی بن حسن طبرسی"]["note"]
    assert got["الخطيب التبريزي"]["death"] == 741 and got["الخطيب التبريزي"]["keys"] == [key_of("الخطيب التبريزي", None)]


def test_narrators_read_by_hand_become_wiki_persons_once_with_an_id_that_comes_from_their_key(tmp_path, monkeypatch):
    db = str(tmp_path / "wiki.sqlite")
    monkeypatch.setattr("narwiki.config.DB", db)
    c = store.connect(db)
    f = tmp_path / "n.json"
    f.write_text(json.dumps(dict(persons=[dict(key="muhammad-b-jamil", name="محمد بن جميل", alias=[], note="شیخ المرادي"),
                                          dict(key="x", name="جعفر بن محمد النيروسي", alias=["جعفر النيروسي"])]), ensure_ascii=False))
    got = nw_authors.narrators_apply(c, str(f))
    assert got.pop("_made") == 2 and got["muhammad-b-jamil"] == "wiki:" + nw_authors.narrator_token("muhammad-b-jamil")
    pid = store.by_ext(c, "wiki", got["x"][5:])
    assert store.get_person(c, pid)["display_name"] == "جعفر بن محمد النيروسي" and "جعفر النيروسي" in [x["value"] for x in store.fields_of(c, pid)]
    assert nw_authors.narrators_apply(c, str(f)).pop("_made") == 0                 # once
    f.write_text(json.dumps(dict(persons=[dict(key="x", name="جعفر بن محمد النيروسي", alias=["جعفر النيروسي", "جعفر بن محمد بن شعبة"])]), ensure_ascii=False))
    assert nw_authors.narrators_apply(c, str(f)).pop("_made") == 0                 # a spelling read later reaches the person made before
    assert [x["value"] for x in store.fields_of(c, pid)].count("جعفر النيروسي") == 1 and "جعفر بن محمد بن شعبة" in [x["value"] for x in store.fields_of(c, pid)]
    assert lookup.wiki_people([got["x"]])[got["x"]]["name"] == "جعفر بن محمد النيروسي"
    assert nw_authors.narrators_apply(c, str(tmp_path / "none.json")) == {"_made": 0}
    f.write_text(json.dumps(dict(persons=[dict(key="n-0123456789", id="wiki:" + nw_authors.narrator_token("n-0123456789"), name="رياح بن الفرج الدمشقي",
                                               alias=["رياح بن الفرج الدمشقي"], conf="high", why="", n=2, book="تاريخ دمشق")]), ensure_ascii=False))
    got = nw_authors.narrators_apply(c, str(f), why=nw_authors.BY_RULE)                  # the persons made by rule: the same way, their note says how sure
    assert got.pop("_made") == 1 and "اطمینان به نبودنش در پایگاه‌ها: بالا" in " ".join(x["value"] for x in store.fields_of(c, store.by_ext(c, "wiki", got["n-0123456789"][5:])))
    shipped = json.load(open(nw_authors.NARRATORS_JSON, encoding="utf-8"))["persons"]
    assert len({p["key"] for p in shipped}) == len(shipped) >= 2 and all(p["name"] and p.get("note") for p in shipped)
