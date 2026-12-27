"""Paths and switches of the narrator wiki, overridable by environment.

Kept free of imports beyond the standard library: ``narwiki.lookup`` (imported by ICM) depends on it.

  NARWIKI_DB     the writable wiki database. Laptop default ``<hadith-project>/narwiki-data/wiki.sqlite``
                 (outside the repository); server ``~/ebadollah/user/narwiki/wiki.sqlite`` (set by
                 web/narwiki_routes.py; ``user/`` is never rsynced or deployed over).
  NARWIKI_OPEN   "1" (default): every visitor acts as an admin (anonymous ones as "guest"), like ICM today;
                 "0": writes need a login, reviews and reverts need an admin.
  NARWIKI_VERSIONS_DIR  where narrator-database versions live (default: ICM's narrators_versions directory).
  NARWIKI_CHAINS_DB  the linked chains of the v02 hadith database (``chains.sqlite``, optional; see chains.py);
                 default: beside $ICM_CONSENSUS_DB, else the ebadollah-data checkout.
  ICM_CACHE_DIR  where ICM keeps its projects; ``narrator_index.json`` there lists the ICM projects that
                 use each narrator id (read by the wiki's «پروژه‌های ICM»).
"""
from __future__ import annotations

import os

def _project_dir(analysis: str) -> str:
    """The folder that holds the shared data directories (dirayah3-data, narwiki-data, icm-cache, hadith-hub ...).

    $ICM_PROJECT wins. Checked out beside the other ebadollah projects (~/Downloads/ebadollah-project/icm)
    those folders still live in ~/Downloads/hadith-project; everywhere else (the old laptop layout, the
    server) it is simply the parent of this checkout.
    """
    env = os.environ.get("ICM_PROJECT")
    if env:
        return env
    parent = os.path.dirname(analysis)
    if os.path.basename(parent) == "ebadollah-project":
        return os.path.join(os.path.dirname(parent), "hadith-project")
    return parent


HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # the icm checkout
PROJECT = _project_dir(HERE)                                                 # hadith-project/

def _db_default() -> str:
    """The laptop's ``hadith-project/narwiki-data/wiki.sqlite``; on the server, where ICM's worker has no NARWIKI_DB, the live wiki next to ICM's
    data (``<root>/user/narwiki/wiki.sqlite`` for ``ICM_DATA_DIR=<root>/data/icm``)."""
    d = os.environ.get("ICM_DATA_DIR")
    if d:
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(d))), "user", "narwiki", "wiki.sqlite")
        if os.path.isfile(p):
            return p
    return os.path.join(PROJECT, "narwiki-data", "wiki.sqlite")


DB = os.environ.get("NARWIKI_DB") or _db_default()
OPEN = os.environ.get("NARWIKI_OPEN", "1") != "0"
# narrator-database versions (one SQLite per version, rebuilt after every manual decision); same directory ICM reads
# (icm.config.NARRATOR_VERSIONS_DIR, duplicated here so this module stays import-light)
VERSIONS_DIR = os.environ.get("NARWIKI_VERSIONS_DIR") or os.environ.get("ICM_NARRATOR_VERSIONS_DIR") or os.path.join(
    os.environ.get("ICM_DATA_DIR", os.path.join(HERE, "external", "icm")), "narrators_versions")
ICM_CACHE_DIR = os.environ.get("ICM_CACHE_DIR", os.path.join(PROJECT, "icm-cache"))

# external id kinds the UI knows by name; any other kind is shown as is
KINDS = {"noor": "نور (جامع الاحادیث)", "kg": "گراف دانش", "dirayah": "درایة النور", "wiki": "ویکی"}
NOOR_OFFSET = 800_000_000          # Noor hadith ids inside v02 / the public /h/i/<id> pages


def narrators_db() -> str:
    """Noor-side narrator database (ICM's config.NARRATORS_DB)."""
    from icm import config as icm_config
    return icm_config.NARRATORS_DB


def hadithai_db() -> str:
    """hadith.ai v2's segmentation and narrator mentions (ICM's config.HADITHAI_DB)."""
    from icm import config as icm_config
    return icm_config.HADITHAI_DB


def dirayah_db() -> str:
    """Dirayat al-Noor 3 with its links to Noor (``python3 -m narrators dirayah``); ``NARWIKI_DIRAYAH_DB`` overrides."""
    if os.environ.get("NARWIKI_DIRAYAH_DB"):
        return os.environ["NARWIKI_DIRAYAH_DB"]
    from narrators import dirayah
    return dirayah.OUT


def kg_db() -> str:
    """The Hadith Knowledge Graph extract (ICM's config.KG_DB)."""
    from icm import config as icm_config
    return icm_config.KG_DB


def _ebadata(*rest: str) -> str:
    """A file of the ebadollah-data checkout next to this one."""
    return os.path.join(os.path.dirname(HERE), "ebadollah-data", *rest)


def chains_db() -> str:
    env = os.environ.get("NARWIKI_CHAINS_DB")
    if env:
        return env
    cons = os.environ.get("ICM_CONSENSUS_DB")
    return os.path.join(os.path.dirname(cons), "chains.sqlite") if cons else _ebadata("quran-web", "hadith", "v02", "chains.sqlite")


def v02_db() -> str:
    return os.environ.get("ICM_V02_DB") or _ebadata("v02", "hadith.sqlite")
