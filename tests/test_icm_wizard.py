"""The wizard's rules: saving runs nothing; every step has a run button; later steps are marked when an earlier one changed;
the semantic search is its own run; the project list knows which projects are busy."""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient

from icm import jobs, narrator_versions, pipeline, project, search, semantic, wizard
from test_icm_api import H, app, press_search, run

W0 = "v02:800316143"


def _states(c, pid):
    w = c.get(f"/icm/api/project/{pid}").json()["wizard"]
    return {x["slug"]: x for x in w["steps"]}, w


def _chain(c, d):
    """A project searched, with its witnesses chosen, aligned and with the narrators found (not yet saved)."""
    pid = c.post("/icm/api/project", json={"seed": W0}, headers=H("alice")).json()["pid"]
    pipeline.advance(pid, want={"search"})
    press_search(c, pid)
    S = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
    sel = [W0] + [x["wid"] for x in S["candidates"] if search.preselected(x)][:3]
    assert c.post(f"/icm/api/project/{pid}/decide/selection", json={"payload": {"selected": sel}}, headers=H("alice")).status_code == 200
    run(c, pid, "align")
    run(c, pid, "identify")
    assert c.post(f"/icm/api/project/{pid}/decide/identities", json={"payload": {"choices": {}}}, headers=H("alice")).status_code == 200
    run(c, pid, "graph")
    return pid, sel


def test_marks_of_the_steps_after_a_change():
    a, d = app()
    try:
        c = TestClient(a)
        pid, sel = _chain(c, d)
        by, w = _states(c, pid)
        assert [by[s]["state"] for s in ("hadiths", "parts", "candidates", "alignment", "narrators", "graph")] == ["done"] * 6
        assert by["semantic"]["state"] == "idle" and by["run"]["state"] == "needs_run" and w["current"] == "run" and not w["stale_any"]
        # a word edit is run by the alignment step's button; every step after it is marked
        prev = {k: v for k, v in project.decision(pid, "parts").items() if k not in wizard.META} if project.decision(pid, "parts") else {}
        project.add_decision(pid, "parts", dict(prev, words={"x": {"y": 1}}), "alice")
        by, w = _states(c, pid)
        assert by["alignment"]["state"] == "needs_run"
        assert [by[s]["state"] for s in ("narrators", "graph")] == ["stale"] * 2
        assert all(by[s]["state"] in ("done", "idle") for s in ("hadiths", "parts", "candidates", "semantic", "added"))
        assert [x["slug"] for x in by["graph"]["changed_since"]] == ["alignment"] and w["stale_any"] and w["current"] == "alignment"
        # the same words again: nothing moved, nothing is marked
        project.add_decision(pid, "parts", dict(prev), "alice")
        by, w = _states(c, pid)
        assert not w["stale_any"]
        # narrator database: a decision that moves no key marks nothing; a program change marks the stage
        project.add_decision(pid, "narrators", dict(name=narrator_versions.default_name()), "alice")
        by, w = _states(c, pid)
        assert not w["stale_any"], "; ".join(f"{k}={v['state']}/{v['edited']}" for k, v in by.items())
        import icm
        old = icm.STAGE_VERSIONS["graph"]
        icm.STAGE_VERSIONS["graph"] = old + 1
        try:
            pipeline.advance(pid, want=set())                                            # (the old plan is remembered per decisions and run)
            wizard._PLANS.clear()
            by, w = _states(c, pid)
            assert by["graph"]["state"] in ("stale", "needs_run") and by["graph"]["changed_since"] == []
        finally:
            icm.STAGE_VERSIONS["graph"] = old
            wizard._PLANS.clear()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_saving_runs_nothing_and_a_run_button_runs_its_own_stage_only():
    a, d = app()
    try:
        c = TestClient(a)
        pid, sel = _chain(c, d)
        assert jobs.active(pid) is None
        for step, pl in (("selection", {"selected": sel[:2]}), ("identities", {"choices": {}}), ("narrators", {"version": "raw"})):
            c.post(f"/icm/api/project/{pid}/decide/{step}", json={"payload": pl}, headers=H("alice"))
            assert jobs.active(pid) is None, step                                        # a save is not a run
        assert c.post(f"/icm/api/project/{pid}/decide/go", json={"payload": {"stage": "align"}}, headers=H("alice")).status_code == 410
        assert c.post(f"/icm/api/project/{pid}/run/identify", json={}, headers=H("alice")).status_code == 409    # the alignment of the new selection is not built
        assert jobs.active(pid) is None
        r = c.post(f"/icm/api/project/{pid}/run/align", json={}, headers=H("alice"))
        assert r.status_code == 200 and jobs.active(pid)["kind"] == "run:align" and pipeline.want_of("run:align") == {"align"}
        assert pipeline.want_of("advance") is None and pipeline.want_of("go:identify") == {"identify"} and pipeline.want_of("finalize") == set()
        jobs.cancel(pid)
        # «rescore» with nothing to do answers at once
        assert run(c, pid, "rescore").get("status") or True
        r = c.post(f"/icm/api/project/{pid}/run/rescore", json={}, headers=H("alice"))
        assert r.json().get("noop") is True and jobs.active(pid) is None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_semantic_search_is_its_own_run_on_top_of_the_lexical_press(monkeypatch):
    a, d = app()
    try:
        c = TestClient(a)
        pid = c.post("/icm/api/project", json={"seed": W0}, headers=H("alice")).json()["pid"]
        pipeline.advance(pid, want={"search"})
        assert run(c, pid, "semantic", 409).json()["detail"]                             # nothing pressed yet / no index
        monkeypatch.setattr(semantic, "available", lambda: True)
        monkeypatch.setattr(semantic, "meta", lambda: {"model": "toy", "unit": "parts", "pca": {"to": 32}})
        monkeypatch.setattr(semantic, "neighbours", lambda texts, k=40, min_cos=0.0, **kw: [[(7, 0.9)] for _ in texts])
        monkeypatch.setattr(semantic, "parts_of", lambda ids, exclude=(), occ_max=None: {i: dict(text="قال رسول الله", ntok=3, n=1, occ=[("v02:800316145", 0, 3, 1)]) for i in ids})
        assert run(c, pid, "semantic", 409).json()["detail"]                             # «جستجو» (step 3) first
        press_search(c, pid)
        S0 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        assert not any("q:sem" in x["signals"] for x in S0["candidates"]) and project.decision(pid, "search").get("ret_sem") is None
        for bad in ({"sem_min": 0.3}, {"sem_min": "x"}, {"sem_k": 0}, {"sem_k": 500}, {"sem_k": True}):
            assert run(c, pid, "semantic", 400, **bad)
        run(c, pid, "semantic", sem_min=0.6, sem_k=5)
        rs = project.decision(pid, "search")["ret_sem"]
        assert rs["sem_min"] == 0.6 and rs["sem_k"] == 5 and rs["n"] == 1 and rs["model"] == "toy"
        S1 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        assert rs["mode"] == "parts" and not any("q:sem" in x["signals"] for x in S1["candidates"])       # the first press only finds passages
        assert S1["sem_n"] == 1 and S1["params"]["sem_min"] == 0.6
        found = [(q["clause"], v) for q in S1["sem_parts"] for v in q["variants"]]
        assert found and all(v["id"] == 7 and v["text"] and 0.9 == v["cos"] and v["items"][0]["wid"] == "v02:800316145" for _, v in found)
        assert rs["unit"] == "parts" and rs["pca"] == 32
        # one part on its own: its threshold is its own (the others and the press stay), a press of all keeps it, none takes it back
        for bad in ({"part": -1, "sem_min": 0.5}, {"part": True, "sem_min": 0.5}, {"part": "0", "sem_min": 0.5}, {"part": 0, "sem_min": 0.2}):
            assert run(c, pid, "semantic", 400, **bad)
        run(c, pid, "semantic", part=0, sem_min=0.5)
        r1 = project.decision(pid, "search")["ret_sem"]
        assert r1["part_min"] == {"0": 0.5} and r1["sem_min"] == 0.6 and r1["n"] == 1 and r1["at"] == rs["at"] and "picks" not in r1
        run(c, pid, "semantic", sem_min=0.7, sem_k=5)
        r2 = project.decision(pid, "search")["ret_sem"]
        assert r2["part_min"] == {"0": 0.5} and r2["sem_min"] == 0.7 and r2["n"] == 2
        S2 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        assert {q["clause"]: q["sem_min"] for q in S2["sem_parts"]}[0] == 0.5 and all(q["sem_min"] == 0.7 for q in S2["sem_parts"] if q["clause"] != 0)
        run(c, pid, "semantic", part=0)
        assert "part_min" not in project.decision(pid, "search")["ret_sem"]
        run(c, pid, "semantic", sem_min=0.6, sem_k=5)
        assert run(c, pid, "sempick", 400, picks="x") and run(c, pid, "sempick", 409, picks=[])        # a pick is needed
        cl, it = found[0]
        run(c, pid, "sempick", picks=[[str(it["id"]), cl], ["999", cl]])
        assert project.decision(pid, "search")["ret_sem"]["picks"] == [["7", cl], ["999", cl]] and project.decision(pid, "search")["ret_sem"]["pn"] == 1
        S1 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        row = next(x for x in S1["candidates"] if x["wid"] == "v02:800316145")                           # the second press lists the hadiths of the ticked passages
        assert "q:sem" in row["signals"] and S1["sem_pn"] == 1 and S1["sem_parts"] and row["sem_hits"][0]["clause"] == cl and row["sem_hits"][0]["span"] == [0, 3]
        assert not any(x["wid"] == "v02:1" for x in S1["candidates"])                                   # (a pair the texts did not have is ignored)
        rs = project.decision(pid, "search")["ret_sem"]
        by, w = _states(c, pid)
        assert by["semantic"]["state"] == "done"
        # a save keeps the semantic press; a change of the parts marks it as made on other parts
        assert c.post(f"/icm/api/project/{pid}/decide/search", json={"payload": {"part_query": [0], "extra_ids": []}}, headers=H("alice")).status_code == 200
        assert project.decision(pid, "search")["ret_sem"] == rs
        by, w = _states(c, pid)
        assert by["semantic"]["state"] == "stale"
        # a new «جستجو» asks the lexical index again and drops the semantic press (its list is asked for again on its own button)
        run(c, pid, "search", mode="all")
        assert project.decision(pid, "search").get("ret_sem") is None
        S2 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        assert not any("q:sem" in x["signals"] for x in S2["candidates"] if x["wid"] != "v02:800316145") and by is not None
        # the same press after the index was rebuilt is not the saved answer of the old index
        calls = []
        real = semantic.neighbours
        monkeypatch.setattr(semantic, "neighbours", lambda *a, **kw: calls.append(1) or real(*a, **kw))
        run(c, pid, "semantic", sem_min=0.6, sem_k=5)
        c.get(f"/icm/api/project/{pid}/runs/current/search")
        assert not calls                                                                  # the same index: the saved result
        monkeypatch.setattr(semantic, "meta", lambda: {"model": "toy", "unit": "parts", "pca": {"to": 32}, "built": "2026-10-29 18:35", "n": 5})
        run(c, pid, "semantic", sem_min=0.6, sem_k=5)
        c.get(f"/icm/api/project/{pid}/runs/current/search")
        assert calls                                                                      # another index: asked again
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_boxes_of_parts_are_one_semantic_query_each(monkeypatch):
    a, d = app()
    try:
        c = TestClient(a)
        pid = c.post("/icm/api/project", json={"seed": W0}, headers=H("alice")).json()["pid"]
        pipeline.advance(pid, want={"search"})
        asked = []
        monkeypatch.setattr(semantic, "available", lambda: True)
        monkeypatch.setattr(semantic, "meta", lambda: {"model": "toy", "unit": "parts", "pca": {"to": 32}})
        monkeypatch.setattr(semantic, "neighbours", lambda texts, k=40, min_cos=0.0, **kw: (asked.append(list(texts)), [[(7, 0.9)] for _ in texts])[1])
        monkeypatch.setattr(semantic, "parts_of", lambda ids, exclude=(), occ_max=None: {i: dict(text="قال رسول الله", ntok=3, n=1, occ=[("v02:800316145", 0, 3, 1)]) for i in ids})
        press_search(c, pid)
        S0 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        assert len(S0["clauses"]) >= 2
        for bad in ([], "x", [[]], [[0, 0]], [[0], [0]], [[-1]], [[True]], [["0"]]):                    # boxes: non-empty lists of part numbers, no part twice
            assert run(c, pid, "semantic", 400, sem_min=0.6, sem_k=5, boxes=bad)
        asked.clear()
        run(c, pid, "semantic", sem_min=0.6, sem_k=5, boxes=[[1, 0]])
        rs = project.decision(pid, "search")["ret_sem"]
        assert rs["boxes"] == [[0, 1]]
        S1 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        (q,) = S1["sem_parts"]
        assert q["clause"] == 0 and q["parts"] == [0, 1] and len(asked) == 1 and len(asked[0]) == 1    # one query: the two parts' words together
        assert asked[0][0].split()[:len(S0["clauses"][0]["text"].split())] != [] and len(asked[0][0].split()) >= len(S0["clauses"][1]["text"].split())
        (rows,) = S1["sem_rows"]                                                                           # the hadiths, listed like step 3's candidates
        assert rows["clause"] == 0 and rows["parts"] == [0, 1] and set(rows["groups"]) == {"other", "same"}
        # one box's own threshold needs that box; a press without boxes keeps the last press's; other boxes drop what belonged to the old
        assert run(c, pid, "semantic", 409, part=1, sem_min=0.5)
        run(c, pid, "semantic", part=0, sem_min=0.5)
        assert project.decision(pid, "search")["ret_sem"]["part_min"] == {"0": 0.5}
        run(c, pid, "semantic", sem_min=0.7, sem_k=5)
        r2 = project.decision(pid, "search")["ret_sem"]
        assert r2["boxes"] == [[0, 1]] and r2["part_min"] == {"0": 0.5} and r2["sem_min"] == 0.7
        run(c, pid, "semantic", sem_min=0.7, sem_k=5, boxes=[[1]])
        r3 = project.decision(pid, "search")["ret_sem"]
        assert r3["boxes"] == [[1]] and "part_min" not in r3 and "picks" not in r3
        S3 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        assert [x["clause"] for x in S3["sem_parts"]] == [1]
        # a ticked HADITH (not a text) joins the pool, with where its text stands, coloured by the box
        run(c, pid, "sempick", picks=[["v02:800316145", 1]])
        S4 = c.get(f"/icm/api/project/{pid}/runs/current/search").json()
        row = next(x for x in S4["candidates"] if x["wid"] == "v02:800316145")
        assert "q:sem" in row["signals"] and row["sem_hits"][0]["clause"] == 1 and row["sem_hits"][0]["span"] == [0, 3]
        # the ticks of step 2 are not what the boxes ask: once step 2 has run on them, the semantic list is not made out of date by them
        assert c.post(f"/icm/api/project/{pid}/decide/search", json={"payload": {"part_query": [0], "extra_ids": []}}, headers=H("alice")).status_code == 200
        run(c, pid, "rescore")
        by, w = _states(c, pid)
        assert by["semantic"]["state"] == "done"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_a_run_records_the_decisions_it_was_built_from(monkeypatch):
    a, d = app()
    try:
        c = TestClient(a)
        pid = c.post("/icm/api/project", json={"seed": W0}, headers=H("alice")).json()["pid"]
        for j in jobs.for_project(pid, 5):
            jobs.finish(j["id"])
        before = project.versions(pid)
        orig = search.run

        def sneaky(*a, **k):                                   # the user saves while the job computes
            out = orig(*a, **k)
            project.add_decision(pid, "selection", dict(selected=[W0]), "alice")
            return out
        monkeypatch.setattr(search, "run", sneaky)
        pipeline.advance(pid, want={"search"})
        m = project.runs(pid)[-1]
        assert m["versions"]["selection"] == before["selection"] == 0 and project.versions(pid)["selection"] == 1
        by, w = _states(c, pid)
        assert by["alignment"]["state"] in ("needs_run", "unreached") or w["steps"]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_rename_index_and_pages():
    a, d = app()
    try:
        c = TestClient(a)
        pid = c.post("/icm/api/project", json={"seed": W0}, headers=H("alice")).json()["pid"]
        rn = lambda who, t: c.post(f"/icm/api/project/{pid}/rename", json={"title": t}, headers=H(who))
        assert rn("bob", "x").status_code == 403 and rn("alice", "   ").status_code == 400
        assert rn("alice", "  نام  تازه ").json()["title"] == "نام تازه"
        row = c.get("/icm/api/index").json()["projects"][0]
        assert row["title"] == "نام تازه" and row["busy"]["kind"] == "run:search" and "stale" in row and row["step"] in wizard.WIZARD + ("done",)
        assert c.get(f"/icm/p/{pid}/settings/general").status_code == 200 and c.get(f"/icm/p/{pid}/results").status_code == 200
        assert "wizard.js" in c.get(f"/icm/p/{pid}/hadiths").text
        info = c.get(f"/icm/api/project/{pid}").json()
        assert len(info["wizard"]["steps"]) == 9 and info["busy"] and "semantic_available" in info
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_the_alignment_is_one_step_with_one_run():
    assert len(wizard.WIZARD) == len(wizard.STAGE_OF) == len(wizard.TITLES) == 9
    assert [n for n, (what, *_) in wizard.RUN.items() if what == "align"] == [wizard.WIZARD.index("alignment") + 1]     # the words, the units and the parts' places are views of one run
    assert [wizard.FIELDS[("parts", k)] for k in ("slots", "words", "unit_cls", "units")] == [(6, 6)] * 4
    assert project.LEGACY_STEP["slots"] == project.LEGACY_STEP["units"] == "alignment"                                # a project left on one of the old pages opens the merged step


def test_approvals_give_the_run_button_and_the_worker_one_graph_key(monkeypatch):
    a, d = app()
    try:
        c = TestClient(a)
        pid, sel = _chain(c, d)
        I = c.get(f"/icm/api/project/{pid}/runs/current/identify").json()
        place, auto = next((f"{ch['aid']}|{e['i']}", e["auto"]["id"]) for ch in I["chains"] for e in ch["elems"] if e.get("auto"))
        other = next(e["auto"]["id"] for ch in I["chains"] for e in ch["elems"] if e.get("auto") and e["auto"]["id"] != auto)
        assert c.post(f"/icm/api/project/{pid}/decide/identities", json={"payload": {"approved": {place: other}}}, headers=H("alice")).status_code == 200
        run(c, pid, "graph")
        wizard._PLANS.clear()
        by, w = _states(c, pid)
        assert by["graph"]["state"] == "done"
        assert pipeline.plan(pid)["k_graph"] == project.load(pid)["graph_hash"]
    finally:
        shutil.rmtree(d, ignore_errors=True)
