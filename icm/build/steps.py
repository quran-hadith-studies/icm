"""The steps that come after the rules, in their order: each fills what the ones before it left open. Before one of them (or the rules) works on the table, the later ones are taken out; afterwards they come back."""
from __future__ import annotations

import sqlite3
import time
from typing import List, Optional

from .. import config


def order() -> list:
    from . import conventions, glued, ifta, jawami, lead, mended, merged, missed, opener, paths, picked, regained, rezwan, rijal, sourced, wording, written
    return [glued, ifta, jawami, rijal, rezwan, lead, missed, picked, mended, paths, opener, wording, regained, conventions, merged, sourced, written]


def out(c: sqlite3.Connection, after=None) -> list:
    """The steps after ``after`` (None: all of them) taken out, the last one first; returns those that were in."""
    o = order()
    for made in ("chain_road", "chain_speaker"):                                 # (made of the places as they were: ``build roads`` and ``build speaker`` again, after the last step)
        c.execute(f"drop table if exists {made}")
    return [m for m in reversed(o[o.index(after) + 1 if after else 0:]) if m.take_out(c)][::-1]


def back(c: sqlite3.Connection, were: List) -> None:
    for m in were:
        m.put_in(c)


def run(step, db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from .chain_narrators import _rule_table
    t0 = time.time()
    c = sqlite3.connect(db or config.V02_DB, timeout=600, isolation_level=None)
    c.execute("begin")
    were = out(c, step)
    n_out = step.take_out(c)
    n = step.put_in(c, data)
    back(c, were)
    _rule_table(c)
    c.execute("commit")
    c.close()
    log(f"[{time.time() - t0:4.0f}s] {n_out} taken out, {n}")
    return n
