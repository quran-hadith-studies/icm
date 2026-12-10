import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icm import client, infer
from icm.build import model_zip

FX = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "mini_graph.json"), encoding="utf-8"))


def test_committed_zip_matches_sources():
    assert model_zip.zip_digest() == model_zip.digest(), "run: python3 -m icm build model"


def test_split_run_equals_whole_run():
    """Per-source evidence computed independently and assembled = the one-process run (same process, same seed)."""
    whole = infer.run(FX["graph"], FX["texts"], preset="tiny")["results"]
    info = json.loads(client.init(json.dumps(dict(graph=FX["graph"], texts=FX["texts"], preset="tiny", seed=0))))
    light = [json.loads(client.source(i)) for i in range(len(info["sources"]))]
    best = max(range(len(light)), key=lambda i: -1e300 if light[i]["log_Z"] is None else light[i]["log_Z"])
    split = json.loads(client.finish(json.dumps(light), client.graphs(best), 1.0, json.dumps(dict(kind="t"))))["results"]
    assert split["map_source"] == whole["map_source"]
    for k, v in whole["log_Z"].items():
        a, b = v, split["log_Z"][k]
        assert (a is None or a == float("-inf")) and b is None or abs(a - b) < 1e-9, (k, a, b)
    assert abs(sum(split["posterior"].values()) - 1) < 1e-9


def test_max_paths():
    """Every witness gets a path from the best source to its collector: modal over the particles inside a run,
    marginal (no particles) for a bundle alone; both modes give the same keys."""
    b = infer.run(FX["graph"], FX["texts"], preset="tiny")["bundle"]
    mp = b["max_paths"]
    assert mp["method"] == "particles" and mp["n_particles"] and mp["source"] == b["map_source"]
    assert set(mp["paths"]) == {a["id"] for a in b["attestations"]}
    for a in b["attestations"]:
        x = mp["paths"][a["id"]]
        assert x["path"][0] == b["map_source"] and x["path"][-1] == a["anchor"], x
        assert 0 < x["mass"] <= 1 + 1e-9 and len(x["edge_probs"]) == len(x["path"]) - 1
    lazy = infer.max_paths(b)
    assert lazy["method"] == "marginal" and set(lazy["paths"]) == set(mp["paths"])
    for aid, x in lazy["paths"].items():
        assert x["mass"] is None and (x["path"] is None or x["path"][-1] == mp["paths"][aid]["anchor"])


def test_ancestral_marginals_agree_with_sampling():
    """The exact states of one tree = the average of many draws from it."""
    import numpy as np
    from hadith_phylogeny.graph_model import graph_from_sanads
    from hadith_phylogeny.text_model import ancestral_marginals, sample_ancestral_states
    ctx = infer.Ctx(FX["graph"], FX["texts"], "tiny")
    G = graph_from_sanads(ctx.fam, ctx.fam.companions[0], ctx.space.anchors)
    exact = ancestral_marginals(ctx.fam.X, G, ctx.tmodel)
    rng = np.random.default_rng(1)
    n, count = 1500, {v: [np.zeros(len(p)) for p in per] for v, per in exact.items()}
    for _ in range(n):
        for v, vals in sample_ancestral_states(ctx.fam.X, G, ctx.tmodel, rng).items():
            for k, a in enumerate(vals):
                count[v][k][a] += 1
    for v, per in exact.items():
        for k, p in enumerate(per):
            assert abs(p.sum() - 1) < 1e-9
            assert np.abs(p - count[v][k] / n).max() < 0.07, (v, k, p, count[v][k] / n)


def test_suggested_trees():
    """The trees offered to the researcher: distinct, ranked by share, the model's best among them, each with the
    states and the witnesses' paths; the split run offers exactly the same ones."""
    out = infer.run(FX["graph"], FX["texts"], preset="tiny")
    b, T = out["bundle"], out["bundle"]["suggested"]
    assert 1 <= len(T) <= infer.MAX_SUGGESTED
    assert len({t["id"] for t in T}) == len(T)
    assert [t["share"] for t in T] == sorted((t["share"] for t in T), reverse=True)
    best = [t for t in T if t["model_best"]]
    assert len(best) == 1 and best[0]["source"] == b["map_source"] and best[0]["graph"] == b["graph_posterior"]["map_graph"]
    routes = [tuple(sorted((k, tuple(x["path"])) for k, x in t["paths"]["paths"].items())) for t in T]
    assert len(set(routes)) == len(T), "two suggested trees give every witness the same path"
    for t in T:
        assert 0 <= t["share"] <= 1 + 1e-9 and 0 <= t["mass"] <= 1 + 1e-9
        assert set(t["paths"]["paths"]) == {a["id"] for a in b["attestations"]} and t["paths"]["source"] == t["source"]
        for a in b["attestations"]:
            x = t["paths"]["paths"][a["id"]]
            assert x["path"] and x["path"][0] == t["source"] and x["path"][-1] == a["anchor"], x
        assert t["source"] in t["states"] and len(t["states"][t["source"]]) == len(b["variants"])
    info = json.loads(client.init(json.dumps(dict(graph=FX["graph"], texts=FX["texts"], preset="tiny", seed=0))))
    light = [json.loads(client.source(i)) for i in range(len(info["sources"]))]
    top = max(range(len(light)), key=lambda i: -1e300 if light[i]["log_Z"] is None else light[i]["log_Z"])
    split = json.loads(client.finish(json.dumps(light), client.graphs(top), 1.0, json.dumps(dict(kind="t"))))["bundle"]
    assert [t["id"] for t in split["suggested"]] == [t["id"] for t in T]

def test_no_wording_differences():
    """Texts that differ nowhere (or a single witness) leave no variant units: the chains alone are analysed."""
    flat = dict(FX["graph"], variants=[], attestations=[dict(a, row=[]) for a in FX["graph"]["attestations"]])
    first = flat["attestations"][0]
    one = dict(flat, attestations=[first], narrators=[n for n in flat["narrators"] if n["id"] in first["sanad"]]
               if isinstance(flat["narrators"], list) else {k: v for k, v in flat["narrators"].items() if k in first["sanad"]})
    for graph in (flat, one):
        out = infer.run(graph, FX["texts"], preset="tiny")
        assert out["bundle"]["variants"] == [] and out["bundle"]["suggested"]
        assert abs(sum(out["results"]["posterior"].values()) - 1) < 1e-9


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("PASS", name)
            except Exception as e:
                import traceback; traceback.print_exc(); fails += 1; print("FAIL", name, repr(e))
    sys.exit(1 if fails else 0)
