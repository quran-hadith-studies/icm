"""The man with whom the text opens, whom the isnad stops short of: «… عن مسلم بن يسار الجهني» | «أن عمر سئل عن هذه الآية … فقال سمعت رسول الله» (161900064100): ``python -m icm build opener`` (after ``paths``).
Such openings were left out as stories about him. The Ifta's «جامع السنة» counts him as a narrator in 73% of 6,813 of them, and the verb tells which: «أن X سئل / قضى / أخبره / كتب» nearly always, «سألت / جاءت / استفتى»
nearly never. He is put in, always as a suggestion, where the verb does so in 80% and more, and the isnad's last man narrates from him elsewhere (70% when he does ten times and more; 90% when the last man is himself one
with whom isnads end). Measured on the half of these hadiths the verbs were not learned from: 96% are in the Ifta's path. Not behind an Imam. external/icm/opener: an.py, cand.py, rule2.py, make.py -> data/opener_names.json."""
from __future__ import annotations

import os
import sqlite3
from typing import Dict, Optional

from . import paths, rijal

RULE, BASE = "opener", 1750
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "opener_names.json")


def take_out(c: sqlite3.Connection) -> int:
    return paths.take_out(c, RULE)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    return paths.put_in(c, rijal.load(DATA) if data is None else data, RULE, BASE)


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import opener, steps
    return steps.run(opener, db, data, log)
