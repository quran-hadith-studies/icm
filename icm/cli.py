"""python3 -m icm <command>

  worker                         run the job worker
  run --seed v02:ID [--auto]     create a project and advance it; --auto answers every decision with the
                                 suggested defaults (selection = pre-selected candidates, identities =
                                 defaults, phylogeny confirmed) - for tests and replays only
  replay PID                     advance an existing project once
  status [PID]                   list projects or show one
  sync [--server U@H:PATH]       commit and push the cache; with --server, first copy the server's cache here
  app [install|uninstall|open LINK|FILE]   desktop app: runs a project the website hands over (see icm/app.py)
  helper [--server URL] [--token-file F]   compute waiting projects on this machine (see icm/helper.py)
  eval                           recall of the search against the diagram witnesses and the consensus sets
  build kg|noor|termdf|books|hadithai   (re)build the laptop-side data files
  build names                    names.sqlite: which person a written name is, in which company (Noor slots + the KG's tagged isnads; needs KG_SRC)
  build corpus-ctx               corpus_ctx.sqlite: which person a written name is beside the same settled neighbours over v02's table (a minute; run after chain-narrators)
  build chain-narrators          the table chain_narrator in v02's hadith.sqlite: who every place of every isnad is (exact / auto / suggested), hours
  build same-man                 data/same_man.json: which KG record and which Noor record are one man, by the copies of hadiths (before sister-tags)
  build refused-names            data/refused_names.json: persons a written name does not name, by the sources' own links (after chain-narrators)
  build fathers                  data/fathers.json: whose son is whose father, by the sources' own links of «أبيه» (after chain-narrators)
  build copies                   narrators for the hadiths that name none, from their copies in other books or from what stands around them (last of all)
  build glued                    names glued to the end of the hadith before them, and the «أبيه» after such a name (data/glued_names.json); the first after the rules
  build ifta                     the men the Saudi Ifta's «جامع السنة» tags in the same hadith (external/icm/ifta); before ``picked``
  build jawami                   the men «جوامع الكلم» numbers in the same text, from the books our KG lacks (external/icm/jawami); after ``ifta``, before ``picked``
  build rijal                    open names Namazi's biographies settle by the man's student, teacher and page of Bihar (external/icm/rijal); after ``jawami``, before ``picked``
  build rezwan                   open names another hadith settles that Rezwan's own relations link with this one (external/icm/rezwan); after ``rijal``, before ``picked``
  build lead                     open names that are a known man behind other words or another man in one place (data/lead_names.json); after ``rezwan``, before ``missed``
  build missed                   men the readers saw in the text and no list of ours has (data/missed_names.json); after ``rezwan``, before ``picked``
  build picked                   the names several men fit: whom the chooser and a language model both name (data/picked_names.json)
  build mended                   men who cannot be meant, by the book named with them or by the years of their neighbours (data/mended_names.json); after ``picked``
  build paths                    the other men on the Ifta's paths whose names stand in our text (external/icm/ifta/ifta_more.json); the last step
  build regained                 narrators the rules had dropped as wording: the Ifta names them there, or a bare name both neighbours know (data/regained_places.json); after ``wording``
  build opener                   the man with whom the text opens and whom the isnad stops short of, «أن عمر سئل …» (data/opener_names.json); after ``paths``
  build conventions              what holds in one book only (data/book_conventions.json): the author of the book a commentary repeats stands before its isnads; after ``regained``
  build merged                   the narrators of all copies of a hadith side by side: a hand-tagged man at the same place of the same isnad counts here too (data/merged_names.json); after ``regained``
  build wording                  open "narrators" that are words of the text become no narrator (data/wording_places.json, made by python -m icm.build.wording); before ``roads``
  build sourced                  the isnad of the book a hadith names, where the hadith leaves it out (data/sourced.json)
  build written                  men who stand in our own isnad and whom no list has (data/written_names.json)
  build roads                    the roads of the isnads that are more than one chain (table chain_road); after every step
  build speaker                  where the isnad ends with the Prophet's words (table chain_speaker); after every step
  build process [--show ID]      v02/hadith_process.sqlite: what was done for each hadith, and what it needs next
  build sister-tags              data/sister_tags.json: what a hadith's other copies say about its open and suggested names (a minute; after chain-narrators, before the next one)
  build open-names               the names the table left open, as CSV lists for a rijal expert (candidates, books, the whole hadith; run after chain-narrators)
  build gpt-research --tsv F     data/gpt_research.json + table chain_narrator_research: the open places a researcher read in ChatGPT (run before chain-narrators)
  build twins                    twins.sqlite: for every hadith the other hadiths with the same opening that carry narrator ids (preprocess for twin_fuzzy)
  build authors                  authors.json: which book authors are certainly which narrator-database person (name + death year; needs books)
  build roots                    the root of every Arabic word form (needs camel-tools: conda env dev3)  -> external/icm/term_root.tsv
  build lex                      lex.sqlite: word / root / sanad / book index of both corpora (needs the roots file)
  build parts --model NAME       the semantic index of text parts (needs torch + transformers: conda env dev3; hours; `vec` is the same)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import cache, config, pipeline, project, search


def _auto(pid: str, user: str) -> dict:
    """Run a project through every gate with the default decisions (no one presses the buttons here: ``advance`` with no
    ``want`` computes everything the decisions allow)."""
    p = pipeline.advance(pid)
    for _ in range(12):
        pl = pipeline.plan(pid)
        gate = pl["gate"]
        if gate == "selection":
            S = project.run_stage(pid, "current", "search")
            sel = [S["seed"]["wid"]] + [c["wid"] for c in S["candidates"] if search.preselected(c)]
            project.add_decision(pid, "selection", dict(selected=sel), user, "auto")
        elif gate == "identities":
            project.add_decision(pid, "identities", dict(choices={}), user, "auto")
        elif gate in ("build", "confirm"):
            prev = {k: v for k, v in (project.decision(pid, "phylogeny") or {}).items() if k not in ("version", "user", "created", "note", "prev")}
            project.add_decision(pid, "phylogeny", dict(prev, build=pl["k_graph"], confirmed=pl["k_graph"]), user, "auto")
        else:
            return p
        p = pipeline.advance(pid)
    return p


def _reexec_with_hashseed(argv: list) -> None:
    """Restart as ``python -m icm ARGV`` with PYTHONHASHSEED=0 (the SMC output depends on set order)."""
    os.environ["PYTHONHASHSEED"] = "0"
    if os.name == "nt":                          # execv does not replace the process on Windows: run it and pass the code on
        import subprocess
        raise SystemExit(subprocess.call([sys.executable, "-m", "icm", *argv]))
    os.execv(sys.executable, [sys.executable, "-m", "icm", *argv])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="icm")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("worker")
    r = sub.add_parser("run"); r.add_argument("--seed", required=True); r.add_argument("--auto", action="store_true")
    r.add_argument("--user", default="cli")
    rp = sub.add_parser("replay"); rp.add_argument("pid")
    st = sub.add_parser("status"); st.add_argument("pid", nargs="?")
    sy = sub.add_parser("sync"); sy.add_argument("--server", help="user@host:path of the server's cache directory; copied here first")
    sub.add_parser("eval")
    sub.add_parser("app", add_help=False)           # own parser in icm.app
    hp = sub.add_parser("helper", add_help=False)   # own parser in icm.helper
    b = sub.add_parser("build"); b.add_argument("what", choices=["kg", "noor", "termdf", "books", "hadithai", "names", "authors", "twins", "chain-narrators", "corpus-ctx", "sister-tags", "same-man", "fathers", "refused-names", "copies", "glued", "ifta", "jawami", "rijal", "rezwan", "lead", "missed", "picked", "mended", "paths", "opener", "wording", "regained", "conventions", "merged", "sourced", "written", "roads", "speaker", "process", "open-names", "gpt-research", "model", "roots", "lex", "vec", "parts", "all"])
    b.add_argument("--show", type=int, help="process: one hadith")
    b.add_argument("--model", default="BAAI/bge-m3", help="build vec: the embedding model (Hugging Face name)")
    b.add_argument("--limit", type=int, help="build lex / vec: only the first N rows of each corpus (a trial)")
    b.add_argument("--out", help="build lex / vec / parts: another output path")
    b.add_argument("--tsv", help="build gpt-research: the researcher's master table (one row per place of the open list)")
    b.add_argument("--lists", type=int, help="build parts: number of IVF lists (default: 2*sqrt(n), at most 8192)")
    b.add_argument("--pca", type=int, default=256, help="build parts: stored vector size (0: the model's own 1024)")
    b.add_argument("--pilot-only", action="store_true", help="build parts: only cut, fit the PCA and check it")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "app":
        if argv[1:2] not in (["install"], ["uninstall"]) and os.environ.get("PYTHONHASHSEED") != "0":
            _reexec_with_hashseed(argv)
        from .app import main as amain
        return amain(argv[1:])
    if argv and argv[0] == "helper":                 # the helper has its own options; fix the hash seed first
        if os.environ.get("PYTHONHASHSEED") != "0":
            _reexec_with_hashseed(argv)
        from .helper import main as hmain
        return hmain(argv[1:])
    a = ap.parse_args(argv)
    if a.cmd == "worker":
        from .worker import main as wmain
        wmain()
    elif a.cmd == "run":
        p = project.create(a.seed, a.user)
        p = _auto(p["pid"], a.user) if a.auto else pipeline.advance(p["pid"])
        print(json.dumps(dict(pid=p["pid"], status=p["status"], step=p["step"], run=p["current_run"])))
    elif a.cmd == "replay":
        p = pipeline.advance(a.pid)
        print(json.dumps(dict(pid=p["pid"], status=p["status"], step=p["step"], run=p["current_run"])))
    elif a.cmd == "status":
        for p in ([project.load(a.pid)] if a.pid else project.list_projects()):
            print(p["pid"], p["status"], p["step"], p["seed"], p["title"])
    elif a.cmd == "sync":
        if a.server:
            print(*cache.pull_from_server(a.server))
            from . import project as _p
            _p.refresh_indexes()
        else:
            print(cache.pull())
        print(*cache.commit_push("icm: sync from server" if a.server else "icm: sync"))
    elif a.cmd == "eval":
        from . import evaluate
        print(json.dumps(evaluate.sitta(), ensure_ascii=False, indent=1))
        print(json.dumps(evaluate.consensus_oracle(), indent=1))
    elif a.cmd == "build":
        from .build import books_meta, hadithai, kg_extract, model_zip, noor_relations, termdf
        if a.what == "model":
            print(model_zip.build())
            return 0
        if a.what == "names":
            from .build import names as build_names
            build_names.run(a.out)
            return 0
        if a.what == "twins":
            from .build import twins as build_twins
            build_twins.run()
            return 0
        if a.what == "corpus-ctx":
            from .build import corpus_ctx
            print(corpus_ctx.build())
        if a.what == "chain-narrators":
            from .build import chain_narrators
            print(chain_narrators.run())
            return 0
        if a.what == "same-man":
            from .build import same_man
            same_man.run()
        if a.what == "refused-names":
            from .build import refused_names
            refused_names.run()
        if a.what == "fathers":
            from .build import fathers
            fathers.run()
        if a.what == "copies":
            from .build import copies
            copies.run()
        if a.what == "process":
            from .build import process
            print(process.show(a.show)) if a.show else process.run()
            return 0
        if a.what == "jawami":
            from .build import jawami
            jawami.run()
        if a.what == "missed":
            from .build import missed
            missed.run()
        if a.what == "rezwan":
            from .build import rezwan
            rezwan.run()
        if a.what == "rijal":
            from .build import rijal
            rijal.run()
        if a.what == "lead":
            from .build import lead
            lead.run()
        if a.what == "glued":
            from .build import glued
            glued.run()
        if a.what == "ifta":
            from .build import ifta
            ifta.run()
        if a.what in ("mended", "paths", "opener", "wording", "regained", "conventions", "merged", "sourced", "written", "roads", "speaker"):
            from .build import conventions, mended, merged, opener, paths, regained, roads, sourced, speaker, wording, written
            dict(mended=mended, paths=paths, opener=opener, wording=wording, regained=regained, conventions=conventions, merged=merged, sourced=sourced, written=written, roads=roads, speaker=speaker)[a.what].run()
        if a.what == "picked":
            from .build import picked
            picked.run()
            return 0
        if a.what == "sister-tags":
            from .build import sister_tags
            sister_tags.run()
            return 0
        if a.what == "gpt-research":
            from .build import gpt_research
            gpt_research.run(a.tsv)
            return 0
        if a.what == "open-names":
            from .build import open_names
            for fn, groups in open_names.build().items():
                print(fn)
                for g, n in groups.items():
                    print(f"  {g}: {n['names']} names, {n['places']} places")
            return 0
        if a.what == "authors":
            from .build import authors as build_authors
            build_authors.run()
            return 0
        if a.what == "roots":
            from .build import roots
            roots.run(a.out, a.limit)
            return 0
        if a.what == "lex":
            from .build import lex as build_lex
            build_lex.run(a.out, a.limit)
            return 0
        if a.what in ("vec", "parts"):
            from .build import parts as build_parts
            build_parts.run(a.model, a.out, a.limit, lists=a.lists, pca=a.pca, pilot_only=a.pilot_only)
            return 0
        for name, mod in (("books", books_meta), ("noor", noor_relations), ("kg", kg_extract), ("termdf", termdf), ("hadithai", hadithai)):
            if a.what in (name, "all"):
                mod.run()
    return 0
