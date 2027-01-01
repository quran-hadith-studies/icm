"""Open names another hadith settles that Rezwan links with this one: ``python -m icm build rezwan`` (a minute; after ``rijal``, before ``picked``).

Rezwan 1.0, one of the sources of v02, has no narrators, but it says of 11 million pairs of hadiths that their wording is alike and of 4.8 million that one is a part of the other. Our own copies (``sister_tags``) do
not know most of these. A second run added its 25.8 million pairs alike in meaning and its links to the same hadith on Noor. external/icm/rezwan takes the pairs with an open name on one side: the same written name beside the same man, or another form of it between the same two men, at a place whose man is sure; «ابيه»
only after the same son; where the linked hadiths name different men, none. Asked about places we are sure of (copies of the same family left out) it names our man in 94-99.5%; of 56 read by eye about 53 were right.

Always a suggestion (rule ``rezwan``), only at open names, no new person; ``how`` keeps the linked hadith (``entry``) and what the place was. Without the data file nothing happens."""
from __future__ import annotations

import os
import sqlite3
from typing import Dict, Optional

from . import rijal

RULE = "rezwan"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "external", "icm", "rezwan", "rezwan_names.json")


def take_out(c: sqlite3.Connection) -> int:
    return rijal.take_out(c, RULE)


def put_in(c: sqlite3.Connection, data: Optional[dict] = None) -> Dict[str, int]:
    return rijal.put_in(c, rijal.load(DATA) if data is None else data, RULE)


def run(db: Optional[str] = None, data: Optional[dict] = None, log=print) -> dict:
    from . import rezwan, steps
    return steps.run(rezwan, db, data, log)
