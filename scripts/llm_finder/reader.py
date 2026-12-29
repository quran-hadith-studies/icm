"""An independent second reading of every hadith: language models list the names they see, word for word; who a name is stays with the rules.

    python scripts/llm_finder/reader.py store                      every different text once -> external/icm/reader/reader.sqlite
    python scripts/llm_finder/reader.py sets --gold FILE           the pilot's texts (gold, isnads Noor linked, random) are marked in the table ``pilot``
    python scripts/llm_finder/reader.py ask --model M [--pilot]    resumable; NVIDIA's free API, key in ~/.nvidia_key; only published hadith texts are sent

Tables: ``text(key, text)``, ``map(hid, key)``, ``read(key, model, names)`` (names: JSON list), ``pilot(key, hid, part)``. The answers stay: every later
build is compared with them (``icm/build/reader_diff.py``) without asking again.
"""
import argparse, concurrent.futures, hashlib, json, os, random, re, sqlite3, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icm import config, sanad_parse
from icm.text import _HARAKAT, norm
import run

DB = os.path.join(os.path.dirname(config.NAMES_DB), "reader", "reader.sqlite")
MATN = 420                                          # letters of the text itself that are read (who is asked, an isnad that goes on)
PLAIN = {c: None for c in _HARAKAT}


def shown(sanad, matn):
    """What a model sees: the isnad and the first words of the text, without vowel signs and tags (a third of the tokens; names are compared without them anyway)."""
    m = sanad_parse._OPEN_TAGS.sub(" ", (matn or "")[:1500]).translate(PLAIN)
    s = sanad_parse._OPEN_TAGS.sub(" ", sanad or "").translate(PLAIN)
    return re.sub(r"\s+", " ", s + " | " + m[:MATN]).strip()


def db():
    c = sqlite3.connect(DB, timeout=120)
    c.executescript("pragma journal_mode=wal; create table if not exists text(key text primary key, text text) without rowid;"
                    "create table if not exists map(hid integer primary key, key text); create index if not exists map_key on map(key);"
                    "create table if not exists read(key text, model text, names text, primary key (key, model)) without rowid;"
                    "create table if not exists pilot(key text, hid integer, part text, primary key (hid, part)) without rowid;")
    return c


def store():
    c, src, t0 = db(), sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True), time.time()
    seen, texts, maps = set(), [], []
    for hid, s, m in src.execute("select id, sanad, substr(matn, 1, 1500) from hadith"):
        if not str(hid).isdigit():
            continue
        t = shown(s, m)
        k = hashlib.md5(norm(t).encode()).hexdigest()[:16]
        maps.append((int(hid), k))
        if k not in seen:
            seen.add(k); texts.append((k, t))
    c.executemany("insert or ignore into text values (?,?)", texts)
    c.executemany("insert or replace into map values (?,?)", maps)
    c.commit()
    print(f"{len(maps)} hadiths, {len(texts)} different texts, {sum(len(t) for _, t in texts) / 1e6:.0f} M letters ({time.time() - t0:.0f}s)")


def sets(gold, n_known=500, n_random=2000):
    c, src = db(), sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True)
    key = dict(c.execute("select hid, key from map"))
    put = [(key[int(g["id"])], int(g["id"]), "gold") for g in json.load(open(gold))]
    random.seed(61)
    noor = [int(r[0]) for r in src.execute("select id from hadith where rowid in (select hrow from chain_narrator where src='noor_slots' and role='narrator' group by hrow having min(tier)='exact' and max(tier)='exact')")]
    put += [(key[h], h, "known") for h in random.sample(noor, n_known)]
    put += [(key[h], h, "random") for h in random.sample(sorted(key), n_random)]
    c.executemany("insert or ignore into pilot values (?,?,?)", put)
    c.commit()
    print(c.execute("select part, count(*) from pilot group by 1").fetchall())


def ask(model, workers, size, pilot, minutes, part, first=None, rest=False):
    c = db()
    q = ("select key, text from text where key in (select key from pilot%s)" % (f" where part in ({','.join(repr(p) for p in part.split(','))})" if part else "") if pilot else "select key, text from text")
    todo = c.execute(q + " and " * pilot + " where " * (not pilot) + "key not in (select key from read where model=?)", (model,)).fetchall()
    if first:                                                             # these hadiths only (a file of ids): what a new rule found is read before the rest
        want = {r[0] for h in open(first).read().split() for r in c.execute("select key from map where hid=?", (int(h),))}
    else:
        want = None
    if want is not None and not rest:
        todo = [x for x in todo if x[0] in want]
    todo.sort(key=lambda x: (want is not None and x[0] not in want, len(x[1])))                                    # texts of one length together: no long one holds up a request of short ones
    groups, g, w = [], [], 0
    for x in todo:
        if g and (len(g) >= size or w + len(x[1]) > 14000):
            groups.append(g); g, w = [], 0
        g.append(x); w += len(x[1])
    groups += [g] if g else []
    random.Random(1).shuffle(groups)
    if rest:                                                              # (… and then all others)
        groups.sort(key=lambda g: g[0][0] not in want)
    end, n, bad, t0 = time.time() + minutes * 60, 0, 0, time.time()

    def one(g):
        if time.time() > end:
            return g, None
        try:
            return g, run.nvidia(model, run.ASK + "\n\n".join(f"[{n}] {t}" for n, (_, t) in enumerate(g, 1)))
        except Exception as x:                                            # (one bad answer must not stop a night's run)
            return g, None
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        for f in concurrent.futures.as_completed([ex.submit(one, g) for g in groups]):
            g, a = f.result()
            rows = [(k, model, json.dumps([str(y) for y in a[str(n_)]], ensure_ascii=False)) for n_, (k, _) in enumerate(g, 1) if isinstance(a, dict) and isinstance(a.get(str(n_)), list)]
            c.executemany("insert or replace into read values (?,?,?)", rows)
            c.commit()
            n += len(rows); bad += len(g) - len(rows)
            if (n + bad) // 1000 != (n + bad - len(g)) // 1000:
                print(f"{time.strftime('%H:%M')} {model}: {n} read, {bad} not, of {len(todo)} ({n / (time.time() - t0) * 60:.0f} a minute) {dict(run.errors)}", flush=True)
    print(f"{model}: {n} read, {bad} not, of {len(todo)} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("step", choices=("store", "sets", "ask")); p.add_argument("--gold"); p.add_argument("--model")
    p.add_argument("--workers", type=int, default=8); p.add_argument("--size", type=int, default=20)
    p.add_argument("--pilot", action="store_true"); p.add_argument("--part"); p.add_argument("--first"); p.add_argument("--rest", action="store_true"); p.add_argument("--minutes", type=float, default=1e6)
    a = p.parse_args()
    store() if a.step == "store" else sets(a.gold) if a.step == "sets" else ask(a.model, a.workers, a.size, a.pilot, a.minutes, a.part, a.first, a.rest)
