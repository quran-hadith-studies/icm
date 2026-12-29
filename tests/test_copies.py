"""The narrator of a hadith that names none, from its copies or its surroundings (icm/build/copies.py), and the merge of a second reading."""
import sqlite3

import pytest

from icm.build import chain_narrators as C, copies


def test_who_counts_as_a_voice():
    last = {1: ("a", "kg:1", 3, "x"), 2: ("a", "kg:1", 2, "x"), 3: ("b", "kg:2", 2, "y"), 4: (None, None, 1, "z"), 5: ("b", "kg:2", 1, "y"), 6: ("c", "kg:3", 1, "w")}
    book = {0: "p", 1: "q", 2: "r", 3: "p", 4: "s", 5: "t", 6: "u"}
    author = {"q": "Q", "r": "Q", "s": "S", "t": "T", "u": "U"}
    trad = dict.fromkeys("pqrsu", "sunni") | {"t": "shia"}
    v = copies.voices(0, [0, 1, 2, 3, 4, 5], last, book, author, trad)
    assert {p: set(x) for p, x in v.items()} == {"a": {"Q"}}                      # one author's two books are one voice; not the own book, nor the other tradition
    assert copies.agree(v)[:2] == ("a", "one voice, 1")
    assert copies.agree(copies.voices(0, [1, 6], last, book, author, trad)) is None
    assert copies.agree({"a": dict.fromkeys("1234", 0), "b": {"5": 0}})[1] == "80%, 4+"
    assert copies.agree({}) is None


@pytest.mark.parametrize("sanad,matn,want", [
    ("", "وقال عليه السلام: الناس أعداء ما جهلوا", True), ("و عنه عليه السلام", "من صدق لسانه", True), ("ومن كلام له", "في صفة الدنيا", True), ("", "وقال (ع): القناعة مال", True),
    ("قال الصادق عليه السلام", "العامل على غير بصيرة", False), ("", "وقال صلى الله عليه وآله: الدنيا سجن المؤمن", False), ("عنه", "عن أبيه", False)])
def test_sayings_without_a_name(sanad, matn, want):
    assert copies.unnamed(sanad, matn) is want


def test_heading():
    assert copies.heading("باب مواعظ الصادق جعفر بن محمد عليهما السلام") == "noor:2107"
    assert copies.heading("باب ما بين الحسين والصادق") is None and copies.heading("باب الصلاة") is None is copies.heading(None)


def _table(path, rows):
    c = sqlite3.connect(path)
    c.executescript(C.TABLE + "create table if not exists chain_narrator_meta(k text primary key, v text);")
    c.executemany("insert into chain_narrator(hrow, aid, i, seq, role, name, pid, tier, rule) values (?,'a',?,?,'narrator','n',?,?,'r')", rows)
    c.commit(); c.close()


def test_a_second_reading_keeps_what_is_settled(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    db, part = tmp_path / "db.sqlite", tmp_path / "part"
    part.mkdir()
    _table(db, [(1, 1, 1, "a", "suggested"), (1, 2, 2, "b", "suggested"), (1, 3, 3, "c", "auto"), (1, 4, 4, None, "none"), (9, 1, 1, "b", "suggested")])
    _table(part / "shard0.sqlite", [(1, 1, 1, "a", "auto"), (1, 2, 2, "x", "auto"), (1, 3, 3, "x", "auto"), (1, 4, 4, "d", "suggested"), (9, 1, 1, "x", "auto")])
    (part / "rows.txt").write_text("1\n9\n")
    n = C.merge_part(str(part), str(db), log=lambda *a: None, second=True, fresh=5)
    assert (n["raised"], n["changed"], n["other"], n["filled"]) == (1, 1, 1, 1)
    got = sqlite3.connect(db).execute("select hrow, i, pid, tier from chain_narrator order by 1, 2").fetchall()
    assert got == [(1, 1, "a", "auto"), (1, 2, "b", "suggested"), (1, 3, "c", "auto"), (1, 4, "d", "suggested"), (9, 1, "x", "auto")]


def test_a_directory_of_an_older_run_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    _table(tmp_path / "db.sqlite", [])
    part = tmp_path / "part"; part.mkdir()
    _table(part / "shard0.sqlite", [(7, 1, 1, "a", "auto")])
    (part / "rows.txt").write_text("1\n")
    with pytest.raises(ValueError):
        C.merge_part(str(part), str(tmp_path / "db.sqlite"), log=lambda *a: None)


def test_a_wrong_person_may_be_taken_back_never_a_sources_word(tmp_path, monkeypatch):
    from icm import identity
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    monkeypatch.setattr(identity, "REFUSED", {"n": {"bad": "no"}})
    monkeypatch.setattr(identity, "SISTERS", dict(over={"77": {"n": "c"}}))
    db, part = tmp_path / "db.sqlite", tmp_path / "part"
    part.mkdir()

    def table(path, rows):
        _table(path, [r[:5] for r in rows])
        c = sqlite3.connect(path)
        c.executemany("update chain_narrator set rule=?, k='n' where hrow=? and i=?", [(r[5], r[0], r[1]) for r in rows])
        c.commit(); c.close()
    table(db, [(1, 1, 1, "a", "auto", "ctx3"), (1, 2, 2, "a", "exact", None), (1, 3, 3, "a", "auto", "manual"), (1, 4, 4, "bad", "auto", "twin"),
               (1, 5, 5, "a", "auto", "ctx3"), (1, 6, 6, "f", "auto", "father_of_prev"), (1, 7, 7, "y", "suggested", "default"), (1, 8, 8, "y", "suggested", "default")])
    table(part / "shard0.sqlite", [(1, 1, 1, "b", "suggested", "sister_other"), (1, 2, 2, "b", "suggested", "sister_other"), (1, 3, 3, "b", "suggested", "sister_other"),
                                   (1, 4, 4, None, "none", None), (1, 5, 5, "b", "auto", "ctx3"), (1, 6, 6, "g", "auto", "father_known"),
                                   (1, 7, 7, None, "none", None), (1, 8, 8, None, "none", None)])
    (part / "rows.txt").write_text("1\n2\n")
    c = sqlite3.connect(db)
    c.execute("create table hadith(id text)"); c.executemany("insert into hadith(rowid, id) values (?,?)", [(1, "5"), (2, "77")])
    c.execute("insert into chain_narrator(hrow, aid, i, seq, role, name, k, pid, tier, rule) values (2,'a',1,1,'narrator','n','n','a','auto','ctx3')"); c.commit(); c.close()
    c = sqlite3.connect(part / "shard0.sqlite")
    c.execute("insert into chain_narrator(hrow, aid, i, seq, role, name, k, pid, tier, rule) values (2,'a',1,1,'narrator','n','n','c','auto','twin')"); c.commit(); c.close()
    n = C.merge_part(str(part), str(db), log=lambda *a: None, second=True, fresh=5, correct=True, drop=[(1, "a", 7)])
    got = [r[0] for r in sqlite3.connect(db).execute("select pid from chain_narrator order by i")]
    assert n["corrected"] == 5 and got == ["b", "c", "a", "a", None, "a", "g", None, "y"]        # (… and «c», whom the copies name, by whatever rule)
    assert len((part / "corrected.tsv").read_text().splitlines()) == 6


def test_a_chain_numbered_otherwise_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    db, part = tmp_path / "db.sqlite", tmp_path / "part"
    part.mkdir()

    def table(path, rows):
        c = sqlite3.connect(path)
        c.executescript(C.TABLE + "create table if not exists chain_narrator_meta(k text primary key, v text);")
        c.executemany("insert into chain_narrator(hrow, aid, i, seq, role, name, k, pid, tier) values (?,'a',?,?,'narrator','n',?,?,?)", [(h, i, i, k, p, t) for h, i, k, p, t in rows])
        c.commit(); c.close()
    table(db, [(1, 1, "x", None, "none"), (1, 2, "y", "p", "auto"), (2, 1, "x", None, "none"), (3, 1, "x", None, "none"), (3, 2, "y", "p", "auto")])
    table(part / "shard0.sqlite", [(1, 1, "z", "q", "auto"), (1, 2, "x", "r", "auto"), (2, 1, "x", "r", "auto"), (2, 490, "b", "s", "exact"), (3, 1, "x", "r", "auto"), (3, 9, "w", "p", "auto")])
    (part / "rows.txt").write_text("1\n2\n3\n")
    C.merge_part(str(part), str(db), log=lambda *a: None, second=True, fresh=0)
    assert sqlite3.connect(db).execute("select hrow, i, pid from chain_narrator order by 1, 2").fetchall() == [(1, 1, None), (1, 2, "p"), (2, 1, "r"), (2, 490, "s"), (3, 1, None), (3, 2, "p")]


def test_a_cited_books_author_is_no_narrator(tmp_path, monkeypatch):
    """A saying whose copies end with an Imam gets him; one whose copy only names the book it is from («نهج البلاغة: …»), or «رجل», gets nobody."""
    monkeypatch.setattr(C, "_rule_table", lambda c: None)
    monkeypatch.setattr(copies, "same_person", lambda p: {})
    monkeypatch.setattr(copies, "LEAST", 0)
    monkeypatch.setattr(copies.random.Random, "sample", lambda self, x, n: list(x) * 40)
    monkeypatch.setattr(copies.config, "DATA_DIR", str(tmp_path))
    (tmp_path / "books_meta.json").write_text('{"p": {"tradition": "shia", "author": "P"}, "q": {"tradition": "shia", "author": "Q"}, "r": {"tradition": "shia", "author": "R"}}')
    db = tmp_path / "db.sqlite"
    c = sqlite3.connect(db)
    c.executescript(C.TABLE + "create table hadith(id text, book text, vol int, sanad text, matn text, entry text);")
    said = {1: "noor:2107", 2: "noor:5113", 3: "kg:1131"}
    for g, man in said.items():
        for n, b in enumerate("pqr"):
            c.execute("insert into hadith values (?,?,1,'',?,'')", (str(10 * g + n), b, "text"))
            r = c.execute("select max(rowid) from hadith").fetchone()[0]
            if b != "p":
                c.execute("insert into chain_narrator(hrow, aid, i, seq, role, name, pid, tier, rule) values (?,?,1,1,'narrator','أن ف',?,'auto','r')", (r, f"v02:{10 * g + n}", man))
    c.execute("insert into chain_narrator(hrow, aid, i, seq, role, name, pid, tier, rule) values (5,'v02:21',490,0,'narrator','نهج البلاغة','noor:5113','auto','book_cited')")
    c.commit(); c.close()
    for f, q in (("consensus.sqlite", "create table membership(hid int, cid int)"), ("families.sqlite", "create table family(hid int, f int)")):
        c = sqlite3.connect(tmp_path / f); c.execute(q)
        c.executemany(f"insert into {q.split()[2].split('(')[0]} values (?,?)", [(10 * g + n, g) for g in said for n in range(3)]); c.commit(); c.close()
    copies.run(str(db), str(tmp_path), log=lambda *a: None)
    got = sqlite3.connect(db).execute("select aid, name, pid, tier, rule from chain_narrator where src='copies' and role='narrator'").fetchall()
    assert got == [("v02:10#t", "ف", "noor:2107", "suggested", "copies")]
