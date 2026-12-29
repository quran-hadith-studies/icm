"""A test of free language models as *finders* of narrators our patterns miss (they never decide who a person is).

    python scripts/llm_finder/run.py draw  --out DIR                 500 hadiths -> DIR/items.json
    python scripts/llm_finder/run.py ask   --out DIR --model NAME    ten hadiths a question -> DIR/NAME.json (resumable)
    python scripts/llm_finder/run.py score --out DIR                 the table: recall on the known, exact copies, agreement of two

``known`` (200): Noor linked every place of the isnad, so what must be found is known. ``open`` (300): our patterns found nobody in them; what
the models find there is judged by a reader. A name counts only when it stands in the text word for word. Models: opencode's free ones
(``opencode models``), without a key. Only published hadith texts are sent.
"""
import argparse, collections, concurrent.futures, json, os, random, re, sqlite3, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from icm import config, sanad_parse
from icm.names import written_key

ASK = """You read Arabic hadith records. For each record list every person who TRANSMITS the report: who heard it, told it, asked the Imam and reports the answer, or the Imam / companion / author whose words are reported by somebody.
Do not list: the Prophet; people who only appear inside the story; people only addressed or talked about; books; unnamed people ("رجل", "أبيه").
Copy each name EXACTLY as written in the record (same letters and vowel signs, no honorific such as عليه السلام). If nobody is named, give an empty list. Do not use any tool. Do not explain.
Answer with one JSON object only: {"1": ["name", ...], "2": [], ...}

"""


def draw(out):
    c = sqlite3.connect(f"file:{config.V02_DB}?mode=ro", uri=True)
    random.seed(20261228)
    top, known, opened = c.execute("select max(rowid) from hadith").fetchone()[0], [], []
    while len(known) < 200 or len(opened) < 300:
        r = random.randint(1, top)
        h = c.execute("select id, book, coalesce(sanad,''), coalesce(matn,'') from hadith where rowid=?", (r,)).fetchone()
        if not h or len(h[3]) < 40:
            continue
        text = re.sub(r"<[^>]+>|\s+", " ", h[2] + " " + h[3][:420]).strip()
        pl = c.execute("select name, src, tier from chain_narrator where hrow=? and role='narrator' and tier<>'frag' order by aid, seq", (r,)).fetchall()
        if pl and len(known) < 200 and len(text) < 1100 and all(p[1] == "noor_slots" and p[2] == "exact" for p in pl):
            names = [p[0] for p in pl if p[0] and f" {sanad_parse.norm(p[0])} " in f" {sanad_parse.norm(text)} "]
            if len(names) == len(pl):
                known.append(dict(id=h[0], kind="known", text=text, names=names))
        elif not pl and len(opened) < 300 and not sanad_parse.opening(h[3]):
            opened.append(dict(id=h[0], kind="open", text=text, names=[]))
    items = known + opened
    random.shuffle(items)
    json.dump(items, open(f"{out}/items.json", "w"), ensure_ascii=False, indent=1)
    print(len(items), "hadiths")


def ask(out, model, workers, size=10):
    items = json.load(open(f"{out}/items.json"))
    path = f"{out}/{re.sub('[:/]', '_', model)}.json"
    done = json.load(open(path)) if os.path.exists(path) else {}
    items = [x for x in items if x["id"] not in done]
    groups = [items[k:k + size] for k in range(0, len(items), size)]

    def one(g):
        q = ASK + "\n\n".join(f"[{n}] {x['text']}" for n, x in enumerate(g, 1))
        if model.startswith("nvidia:"):                          # build.nvidia.com, free key in NVIDIA_API_KEY
            return g, nvidia(model[7:], q)
        if model.startswith("local:"):                           # ollama on this machine
            return g, local(model[6:], q)
        with tempfile.TemporaryDirectory() as d:                 # an empty folder: nothing of the project is in reach
            try:
                t = subprocess.run(["opencode", "run", "-m", f"opencode/{model}", q], cwd=d, capture_output=True, text=True, timeout=170, stdin=subprocess.DEVNULL).stdout
            except subprocess.TimeoutExpired:
                return g, None
        m = re.search(r"\{.*\}", t, re.S)
        try:
            return g, json.loads(m.group(0)) if m else None
        except ValueError:
            return g, None
    todo = groups
    saved = time.time()

    def save():                                                  # whole or not at all: a stop in the middle loses a minute, never the file
        json.dump(done, open(path + ".new", "w"), ensure_ascii=False)
        os.replace(path + ".new", path)
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        for f in concurrent.futures.as_completed([ex.submit(one, g) for g in todo]):
            g, a = f.result()
            for n, x in enumerate(g, 1):
                if isinstance(a, dict) and isinstance(a.get(str(n)), list):
                    done[x["id"]] = [str(y) for y in a[str(n)]]
            if time.time() - saved > 30:
                save()
                saved = time.time()
    save()
    print(model, len(done), "answered,", sum(x["id"] not in done for x in items), "not")


def nvidia_key():
    """From NVIDIA_API_KEY, else the file ~/.nvidia_key (outside every repository)."""
    return os.environ.get("NVIDIA_API_KEY") or open(os.path.expanduser("~/.nvidia_key")).read().strip()


_gate, _next = threading.Lock(), [0.0]
errors = collections.Counter()                                            # what the server refused, by code (the long run prints it)


def nvidia(model, q, per_minute=int(os.environ.get("NVIDIA_RPM", "30"))):
    """One question to NVIDIA's API, never faster than ``per_minute`` over all workers; waits when it is told to (429)."""
    import urllib.error, urllib.request
    body = json.dumps(dict(model=model, temperature=0, max_tokens=6000, messages=[dict(role="user", content=q)],
                           chat_template_kwargs=dict(enable_thinking=False))).encode()
    for attempt in range(40):
        with _gate:
            time.sleep(max(0.0, _next[0] - time.time()))
            _next[0] = time.time() + 60 / per_minute
        try:
            r = urllib.request.Request("https://integrate.api.nvidia.com/v1/chat/completions", body,
                                       {"Content-Type": "application/json", "Authorization": "Bearer " + nvidia_key()})
            t = json.load(urllib.request.urlopen(r, timeout=180))["choices"][0]["message"].get("content") or ""
            m = re.search(r"\{.*\}", re.sub(r"<think>.*?</think>", "", t, flags=re.S), re.S)
            return json.loads(m.group(0)) if m else None
        except urllib.error.HTTPError as x:
            if x.code in (401, 403, 404):
                raise SystemExit(f"{model}: {x.code} {x.read()[:200]!r}")
            errors[x.code] += 1
            if x.code == 429:                                             # (a busy model refuses two of three at once, whatever the pace: ask again soon; the gate keeps all of it under the limit)
                time.sleep(int(x.headers.get("Retry-After") or 0) or 2)
            else:
                if attempt > 6:
                    return None
                time.sleep(10 * (attempt + 1))
        except (OSError, ValueError, KeyError) as x:
            errors[type(x).__name__] += 1
            if attempt > 6:
                return None
            time.sleep(5)
    return None


def local(model, q):
    import urllib.request
    r = urllib.request.Request("http://localhost:11434/api/generate", json.dumps(dict(model=model, prompt=q, stream=False, think=False, format="json", keep_alive="5m",
                               options=dict(temperature=0, num_ctx=12000, num_predict=1500))).encode(), {"Content-Type": "application/json"})
    try:
        return json.loads(json.load(urllib.request.urlopen(r, timeout=300))["response"])
    except (OSError, ValueError, KeyError):
        return None


def score(out):
    items = json.load(open(f"{out}/items.json"))
    models = [f[:-5] for f in sorted(os.listdir(out)) if f.endswith(".json") and f != "items.json"]
    got, n = {}, sanad_parse.norm
    for m in models:
        a = json.load(open(f"{out}/{m}.json"))
        s = collections.Counter()
        for x in items:
            if x["id"] not in a:
                continue
            t = f" {n(x['text'])} "
            ok = [y for y in a[x["id"]] if n(y) and f" {n(y)} " in t]
            got[m, x["id"]] = {written_key(y) for y in ok}
            s["names"] += len(a[x["id"]]); s["copied"] += len(ok); s[x["kind"]] += 1
            if x["kind"] == "known":
                gold = {written_key(y) for y in x["names"]}
                hit = {g for g in gold if any(g == y or f" {g} " in f" {y} " or f" {y} " in f" {g} " for y in got[m, x["id"]])}
                s["gold"] += len(gold); s["hit"] += len(hit)
                s["extra"] += sum(not any(g == y or f" {g} " in f" {y} " or f" {y} " in f" {g} " for g in gold) for y in got[m, x["id"]])
            elif ok:
                s["open_with"] += 1
        print(f"{m}: answered {s['known'] + s['open']}, exact copies {s['copied']}/{s['names']}, known found {s['hit']}/{s['gold']} "
              f"({s['hit'] / max(1, s['gold']):.1%}), extra {s['extra']}, open hadiths with a name {s['open_with']}/{s['open']}")
    both = {}
    for x in items:
        if x["kind"] == "open":
            v = collections.Counter(y for m in models for y in got.get((m, x["id"]), ()))
            y = [k for k, c in v.items() if c >= 2]
            if y:
                both[x["id"]] = dict(text=x["text"], names=y)
    json.dump(both, open(f"{out}/agreed.txt", "w"), ensure_ascii=False, indent=1)
    print("open hadiths where two models agree on a name:", len(both))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("step", choices=("draw", "ask", "score")); p.add_argument("--out", required=True)
    p.add_argument("--model"); p.add_argument("--workers", type=int, default=5); p.add_argument("--size", type=int, default=10)
    a = p.parse_args()
    os.makedirs(a.out, exist_ok=True)
    draw(a.out) if a.step == "draw" else ask(a.out, a.model, a.workers, a.size) if a.step == "ask" else score(a.out)
