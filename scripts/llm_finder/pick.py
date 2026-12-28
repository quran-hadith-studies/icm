"""The hadiths worth a question to a language model: no narrator in the table, and a name our databases write often in the first 420 letters.

    python scripts/llm_finder/pick.py --out DIR      -> DIR/items.json ({id, kind: open, text, names: [], same: [ids of the same text]})
"""
import argparse, collections, json, os, re, sqlite3, sys
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from icm import config, names, sanad_parse as sp

URI = f"file:{config.V02_DB}?mode=ro"


def one(ids):
    c, out = sqlite3.connect(URI, uri=True), []
    for k in range(0, len(ids), 900):
        q = ids[k:k + 900]
        for i, s, m in c.execute(f"select id, coalesce(sanad,''), coalesce(matn,'') from hadith where rowid in ({','.join(map(str, q))})"):
            text = re.sub(r"\s+", " ", sp._OPEN_TAGS.sub(" ", s + " " + m[:700]))[:420 + len(s)].strip()
            t = [x for x in sp.norm(text).split() if not x.isdigit()]
            out.append((i, text, " ".join(t[:60]), any(named(t, j) for j in range(len(t)))))
    return out


def named(t, j):
    """Whether a man's name begins at word ``j``."""
    if t[j] in sp._HEAD_NOT or t[j] in sp._HEAD_PROPHETS or t[j] in sp.HONORIFIC or sp._starts_with(t[j:j + 3], sp.PROPHET):
        return False
    w = [t[j], t[j][1:] if t[j][:1] in ("و", "ف", "ل", "ب") and len(t[j]) > 4 else t[j]]
    return any(names.is_usual(names.written_key(x)) for x in w) or any(names.is_usual(names.written_key(" ".join([w[1]] + t[j + 1:j + n])), more=5) for n in (2, 3))


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--out", required=True); a = a.parse_args(); os.makedirs(a.out, exist_ok=True)
    c = sqlite3.connect(URI, uri=True)
    ids = [r[0] for r in c.execute("select rowid from hadith where rowid not in (select hrow from chain_narrator where role='narrator' and tier<>'frag')")]
    rows = [x for y in Pool(6).imap(one, [ids[k:k + 3000] for k in range(0, len(ids), 3000)]) for x in y]
    groups = collections.OrderedDict()
    for i, text, key, has in rows:
        if has and len(key) > 15:
            groups.setdefault(key, []).append((i, text))
    items = [dict(id=g[0][0], kind="open", text=g[0][1], names=[], same=[x[0] for x in g[1:]]) for g in groups.values()]
    json.dump(items, open(f"{a.out}/items.json", "w"), ensure_ascii=False)
    print(f"{len(ids)} without a narrator, {sum(r[3] for r in rows)} with a possible name, {len(items)} different texts, {sum(len(x['text']) for x in items) / 1e6:.0f} M letters")
