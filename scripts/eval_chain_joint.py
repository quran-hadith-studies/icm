"""Chain-as-a-whole decoding (icm.identity._joint) on v02's chains that carry ids: the exact places of ``chain_narrator`` (python -m icm build
chain-narrators) are hidden, the person of each place is decoded from the written names (prior) and the teacher/student pairs counted from the
other books, a chain that occurs in several books counted once. Prints the precision by margin.   usage: eval_chain_joint.py N_CHAINS"""
import sqlite3, collections, math, random, sys, json, time
random.seed(5)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
import os, sys as _s
_s.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icm import config
c = sqlite3.connect(f'file:{config.V02_DB}?mode=ro', uri=True)
t0 = time.time()
book = {r[0]: r[1] for r in c.execute("select rowid, book from hadith where rowid in (select distinct hrow from chain_narrator)")}
rows = c.execute("select hrow, aid, seq, k, pid, tier, kind from chain_narrator where role='narrator' order by hrow, aid, seq").fetchall()
print('rows', len(rows), time.time() - t0)
chains = collections.defaultdict(list)
for h, aid, seq, k, pid, tier, kind in rows:
    chains[(h, aid)].append((k, pid if tier == 'exact' else None, kind))
# counts
prior = collections.defaultdict(collections.Counter)          # k -> pid -> n   (exact places)
prior_b = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))   # k -> book -> pid -> n
pair = collections.Counter(); pair_b = collections.defaultdict(collections.Counter)      # (student_pid, teacher_pid) -> n ; per book
seen_seq = set()
for (h, aid), pl in chains.items():
    b = book.get(h)
    sig = tuple((k, pid) for k, pid, _ in pl)
    if sig in seen_seq: continue                       # the same chain in another book (a twin) counts once
    seen_seq.add(sig)
    for i, (k, pid, kind) in enumerate(pl):
        if pid and kind == 'name':
            prior[k][pid] += 1; prior_b[k][b][pid] += 1
        if i + 1 < len(pl) and pid and pl[i + 1][1]:
            pair[(pid, pl[i + 1][1])] += 1; pair_b[b][(pid, pl[i + 1][1])] += 1
print('counted', len(prior), len(pair), time.time() - t0)
# evaluation chains: all narrator places exact, 3..9 places, kind name (no relatives), distinct books
cand_chains = [(key, pl) for key, pl in chains.items() if 3 <= len(pl) <= 9 and all(p[1] and p[2] == 'name' for p in pl)]
print('fully exact chains', len(cand_chains))
random.shuffle(cand_chains)
ev=[]; used=set()
for key,pl in cand_chains:
    sig=tuple((k,pid) for k,pid,_ in pl)
    if sig in used: continue
    used.add(sig); ev.append((key,pl))
    if len(ev)>=N: break

def pool_for(k, b):
    cn = collections.Counter(prior[k])
    for pid, n in prior_b[k][b].items():
        cn[pid] -= n
    return [(p, n) for p, n in cn.most_common(12) if n > 0]

def pairc(a, bq, b):          # a = student side (earlier in list), bq = teacher
    return pair.get((a, bq), 0) - pair_b[b].get((a, bq), 0)

def decode(pl, b, known=None):
    """pl: list of keys; known: {i: pid} fixed. Returns per position (best pid, margin) via forward-backward max-marginals."""
    pools = []
    for i, k in enumerate(pl):
        if known and i in known: pools.append([(known[i], 1)]); continue
        p = pool_for(k, b)
        pools.append(p if p else [])
    n = len(pl)
    if any(not p for p in pools): return None
    tot = [sum(x[1] for x in p) + 0.5 * len(p) for p in pools]
    lp = [[math.log((x[1] + 0.5) / tot[i]) if not (known and i in known) else 0.0 for x in pools[i]] for i in range(n)]
    # forward
    F = [lp[0][:]]
    for i in range(1, n):
        row = []
        for j, (cj, _) in enumerate(pools[i]):
            row.append(lp[i][j] + max(F[i - 1][m] + math.log(1 + pairc(pools[i - 1][m][0], cj, b)) for m in range(len(pools[i - 1]))))
        F.append(row)
    B = [None] * n; B[n - 1] = [0.0] * len(pools[n - 1])
    for i in range(n - 2, -1, -1):
        row = []
        for m, (cm, _) in enumerate(pools[i]):
            row.append(max(lp[i + 1][j] + math.log(1 + pairc(cm, pools[i + 1][j][0], b)) + B[i + 1][j] for j in range(len(pools[i + 1]))))
        B[i] = row
    out = []
    for i in range(n):
        mm = sorted(((F[i][j] + B[i][j], pools[i][j][0]) for j in range(len(pools[i]))), reverse=True)
        margin = mm[0][0] - mm[1][0] if len(mm) > 1 else 99.0
        out.append((mm[0][1], margin, len(pools[i])))
    return out

stats = collections.defaultdict(lambda: [0, 0])
miss = 0; tot = 0; unamb = 0
for scenario in ('all_open', 'one_open'):
    stats = collections.defaultdict(lambda: [0, 0]); miss = 0; tot = 0
    for (h, aid), pl in ev:
        b = book.get(h); ks = [p[0] for p in pl]; truth = [p[1] for p in pl]
        if scenario == 'all_open':
            res = decode(ks, b)
            if res is None: continue
            for i, (pid, margin, npool) in enumerate(res):
                tot += 1
                if npool == 1: unamb += 1
                if not any(x[0] == truth[i] for x in pool_for(ks[i], b)): miss += 1; continue
                bin_ = min(int(margin), 12) if npool > 1 else 'single'
                stats[bin_][0] += 1; stats[bin_][1] += (pid == truth[i])
        else:
            for i in range(len(pl)):
                known = {j: truth[j] for j in range(len(pl)) if j != i}
                res = decode(ks, b, known)
                if res is None: continue
                pid, margin, npool = res[i]
                tot += 1
                if not any(x[0] == truth[i] for x in pool_for(ks[i], b)): miss += 1; continue
                bin_ = min(int(margin), 12) if npool > 1 else 'single'
                stats[bin_][0] += 1; stats[bin_][1] += (pid == truth[i])
    print('==', scenario, 'places', tot, 'true person not in the pool', miss)
    acc = 0; n_all = 0
    for k in sorted(stats, key=lambda x: (isinstance(x, str), x)):
        n, r = stats[k]
        print(f"  margin {k}: n={n} right={r} ({100*r/n:.1f}%)")
print('time', time.time() - t0)
