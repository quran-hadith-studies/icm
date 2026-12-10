# Earliest-recoverable-source inference for hadith families

Implementation of the Bayesian model

    P(S=s | X, C, M) ∝ P(S=s) · Z_s ,
    Z_s = Σ_G P(X|G,s) · P(C|G,s) · P(G|s,M)

where the sum runs over transmission arborescences `G` rooted at the candidate
source `s`, and ancestral matn states `A` are marginalised analytically inside
`P(X|G,s)`.

## Layout

```
hadith_phylogeny/
    data.py          Narrator / Attestation / Family containers, loaders
    collation.py     Arabic normalisation, clause & categorical variant encoding
    candidates.py    candidate parent sets P_v, candidate source set S
    text_model.py    Q_r, T_r(t)=exp(Q_r t), Felsenstein pruning, ancestral sampling
    sanad_model.py   pair-HMM (MATCH/DELETE/INSERT/SUBSTITUTE) + weighted-edit fallback
    graph_model.py   edge scores η_uv → ρ_uv, P(G|s,M), enumeration, prior sampling, MCMC move
    inference.py     exact / importance / annealed-SMC evidence, source posterior, ancestral posterior
    validation.py    simulation, recovery, permutation, prior & rate sensitivity, leave-one-collection-out
extract/             diagram (PDF mind-map) → sanad tree → Family
scripts/run_sitta.py the run on حدیث «ستة لعنهم الله»
tests/test_core.py   unit tests (pruning vs brute force, pair-HMM normalisation, ...)
outputs/             results
```

Only `numpy` is required (plus `pillow` + poppler's `pdftotext`/`pdftoppm` for the
PDF extractor).

## Method

The target is the posterior probability that narrator $s$ is the **earliest
recoverable source** of one hadith family: the earliest point that the surviving
texts and chains can be traced back to. The model does not claim to identify the
first speaker of the tradition.

### 1. Data

For $N$ surviving witnesses (a matn plus its isnād in one book):

| Symbol | Meaning |
|---|---|
| $X=(x_{ik})$ | matn matrix: witness $i=1..N$, variant unit $k=1..K$; $x_{ik}\in\{0..m_k-1\}$ or NA |
| $C_i=(c_{i1},\dots,c_{im_i})$ | recorded isnād of witness $i$, ordered source → collector |
| $a_i$ | anchor: the narrator the text is observed at (the last name in $C_i$) |
| $M$ | metadata: death year $d_v$, activity interval, cities $L_v$, documented teachers $R_v$ |
| $g(i)$ | independence group of witness $i$ (copies of one collection) |

For this family $N=44$, $K=8$: seven presence/absence clauses (الزائد في كتاب
الله، المكذّب بقدر الله، المتسلّط بالجبروت، المستحلّ لمحارم الله، التارك لسنّتي،
المستحلّ من عترتي، المتكبّر على عباد الله) and one categorical unit, the count word
(سبعة / ستة / خمسة / أربعة, $m_k=4$). A clause is NA, not absent, when the text is
abridged («بنحوه»، «وساق الحديث»، «فذكر الحديث»).

### 2. Target and decomposition

$$
P(S=s\mid X,C,M)=\frac{\pi_s Z_s}{\sum_{s'\in\mathcal S}\pi_{s'}Z_{s'}},\qquad
Z_s=\sum_{G\in\mathcal G_s}P(X\mid G,s)\,P(C\mid G,s)\,P(G\mid s,M).
$$

$Z_s$ is the marginal likelihood (evidence) of source $s$, averaged over every
transmission tree $G$ compatible with $s$. Ancestral matn states $A$ are summed
out inside $P(X\mid G,s)=\sum_A P(X,A\mid G,s)$. Posterior odds between two
sources are $\frac{\pi_{s_1}}{\pi_{s_2}}\cdot\frac{Z_{s_1}}{Z_{s_2}}$; with equal
priors this is the Bayes factor. Everything is computed in logs.

**Candidate sources** $\mathcal S$: the first narrator of every recorded chain (the
six companions), the six narrators with the most distinct recorded students
(at least two, companions excluded), and `UNKNOWN`, an unnamed source above all
of them. Default prior $\pi_s=1/|\mathcal S|$.

### 3. Chronology

Every narrator gets a year $y_v$ (lunar Hijri), from the first available source:

1. a date printed in the diagram, e.g. (287ق) or (مدینه؛ 98ق یا 106ق) → the
   interval $[98,106]$; «حدود» marks it approximate;
2. the death year of the linked biography (high or medium confidence, below);
3. linear interpolation along each chain between dated narrators (the
   companion counts as 60 when undated). Beyond the last dated narrator, add
   35 years per step; in a chain with no date other than the companion's, use
   40 years per step. The result is averaged over all chains through $v$.

The activity interval is $[y_v-45,\,y_v]$. Its end is the time key that orders
narrators.

### 4. Candidate teachers and the tree space

For each narrator $v$ the candidate teacher set $\mathcal P_v$ is:

* every recorded teacher of $v$;
* up to two recorded grand-teachers (the record dropped an intermediary), kept
  only if `compatible(u, v)` holds;
* `UNKNOWN`: an unnamed intermediary of $v$'s own between $s$ and $v$. Two narrators
  who both choose it do not share one unnamed teacher (nor his text): each gets a
  separate node `UNKNOWN_SOURCE#v` below $s$.

`compatible(u, v)` is false if $u$'s activity starts after $v$'s ends, or if both
have known cities, they share none, and there is no documented teacher/meeting
link.

A tree $G\in\mathcal G_s$ is a parent assignment $pa(v)\in\mathcal P_v$ such that:

* the **active set** is $s$ plus every narrator with $y_v>y_s$ (nobody earlier than
  $s$ can descend from $s$), plus `UNKNOWN_SOURCE#v` for each $v$ whose parent is
  `UNKNOWN` (its parent fixed to $s$; under $s=$ `UNKNOWN`, $v$ is the source's own student);
* every active node has exactly one parent inside the active set, there are no
  cycles, and every active node is reachable from $s$;
* if a witness's anchor $a_i$ is not active, then $P(X,C\mid G,s)=0$ for every $G$,
  hence $Z_s=0$ ($\log Z_s=-\infty$).

### 5. Tree prior $P(G\mid s,M)$

Edge score (section 5 of the plan, with fixed coefficients):

$$
\eta_{uv}=3\cdot\mathbb 1[(u,v)\text{ recorded}]+1\cdot\mathbb 1[L_u\cap L_v\neq\emptyset]
+2\cdot\mathbb 1[u\in R_v]+2\cdot\mathbb 1[\text{documented meeting}],\qquad
\eta_{\texttt{UNKNOWN},v}=-4.
$$

Parent probabilities are the softmax over the candidate set, and the tree prior is
their product renormalised over the valid trees of $s$:

$$
\rho_{uv}=\frac{e^{\eta_{uv}}}{\sum_{w\in\mathcal P_v}e^{\eta_{wv}}},\qquad
P(G\mid s,M)=\frac{1}{K_s}\prod_{v\neq s}\rho_{pa(v),v},\qquad
K_s=\sum_{G'\in\mathcal G_s}\prod_{v\neq s}\rho_{pa'(v),v}.
$$

There is no meeting data in this run, so that term is always 0. $R_v$
(documented teachers) comes from the narrator database: $u\in R_v$ when
$u$ and $v$ stand next to each other, as teacher and student, in at least one of
its 577,024 isnāds.

The −4 for `UNKNOWN` only acts relative to other candidates. A narrator whose only
candidate is `UNKNOWN` (a companion under another companion's hypothesis) gets
$\rho=1$. The cost of such a hypothesis is then paid in the sanad term (section 7),
not in the prior.

### 6. Matn likelihood $P(X\mid G,s)$ — pruning

**Evolution model.** Each unit $k$ belongs to a rate class $r$. A binary unit
(clause present/absent) has generator
$Q_r=\begin{pmatrix}-\lambda^+_r&\lambda^+_r\\ \lambda^-_r&-\lambda^-_r\end{pmatrix}$.
With $\sigma=\lambda^++\lambda^-$, $\pi_0=\lambda^-/\sigma$, $\pi_1=\lambda^+/\sigma$
and $e=e^{-\sigma t}$, the transition matrix has the closed form

$$
T_r(t)=e^{Q_rt}=\begin{pmatrix}\pi_0+\pi_1e&\pi_1(1-e)\\ \pi_0(1-e)&\pi_1+\pi_0e\end{pmatrix}.
$$

A unit with $m$ states uses the equal-rate model, scaled so that one step
($t=1$) changes the state with probability $\mu_r$:

$$
P(b\mid a,t)=\begin{cases}\frac1m+\left(1-\frac1m\right)\kappa^t,&a=b\\[3pt]
\frac{1}{m-1}\left[1-P(a\mid a,t)\right],&a\neq b\end{cases},\qquad
\kappa=1-\frac{\mu_r m}{m-1}.
$$

| Rate class | $\lambda^+$ (gain) | $\lambda^-$ (loss) | $\mu$ | Used for |
|---|---:|---:|---:|---|
| omission | 0.02 | 0.12 | 0.08 | the seven clauses |
| numeric | 0.03 | 0.03 | 0.03 | the count word |
| (orthography, lexical, addition, entity, narrative) | | | | defined, unused here |

The clauses use the *omission* class: losing a clause in transmission is taken to
be six times as likely as inventing one.

**Branch lengths.** $t=1$ per narrator-to-narrator step, not calendar years. Each
surviving copy hangs off its anchor narrator by its own pendant branch, also with
$t=1$. Without that branch, two different copies transmitted by one narrator
would be a contradiction (likelihood 0).

**Pruning.** For unit $k$, let $L_{v,k}(a)$ be the probability of everything
observed below $v$, given state $a$ at $v$:

$$
L_{v,k}(a)=\prod_{i:\,a_i=v}\Big[\sum_b T_k(1)_{ab}\,\ell_{ik}(b)\Big]^{w_i}
\prod_{c\in ch(v)}\sum_b T_k(1)_{ab}\,L_{c,k}(b),
\qquad
\ell_{ik}(b)=\begin{cases}\mathbb 1[x_{ik}=b]&x_{ik}\text{ observed}\\1&x_{ik}=\text{NA}\end{cases}
$$

$$
P(X\mid G,s)=\prod_k\sum_a\pi_k(a)\,L_{s,k}(a),\qquad\pi_k(a)=1/m_k .
$$

The units are conditionally independent given $G$. Vectors are rescaled when they
underflow, and the scale is carried in the log.

**Independence weights.** $w_i=1/|\{j:g(j)=g(i)\}|$, where the group is the
collector, e.g. two witnesses from الطحاوي get $w=\tfrac12$ each. The weight is
applied as a power on the witness's likelihood factor (a power likelihood). It is
a down-weighting, not a model of copying.

### 7. Sanad likelihood $P(C\mid G,s)$ — pair-HMM

The recorded chain $C_i$ is a noisy reading of the latent path
$P_i=(s=p_1,\dots,p_n=a_i)$ from the source to the anchor in $G$:

$$
\log P(C\mid G,s)=\lambda_C\sum_i w_i\,\log P(C_i\mid P_i),
$$

with $\lambda_C=1$ by default ($\lambda_C=0$ gives the matn-only ablation).

$P(C_i\mid P_i)$ is a forward recursion over alignments with four events. With
$\tilde p_x=p_x/(p_{match}+p_{sub}+p_{del})$ and $A$ the number of confusable
identities, $F_{0,0}=0$ and

$$
F_{j,l}=\operatorname{logaddexp}\Big(
F_{j-1,l-1}+\log(1-p_{ins})+e_{jl},\;
F_{j-1,l}+\log\tilde p_{del},\;
F_{j,l-1}+\log\tfrac{p_{ins}}{A}\Big),
$$

$$
e_{jl}=\begin{cases}\log\tilde p_{match}&p_j=c_{il}\\ \log\dfrac{\tilde p_{sub}}{A-1}&\text{otherwise}\end{cases},
\qquad\log P(C_i\mid P_i)=F_{n,m_i}.
$$

The three terms are, in order: match or substitution, an intermediary omitted
from the record, and a name inserted into the record.

| Parameter | Value |
|---|---:|
| $p_{match}$ | 0.90 |
| $p_{sub}$ | 0.04 |
| $p_{del}$ (omitted intermediary) | 0.04 |
| $p_{ins}$ (inserted name) | 0.02 |
| $A$ | 2000 |

The recursion has no termination state, so it is normalised per step but not
over chain length. Strictly it is a pseudo-likelihood, as the plan anticipated
for this stage.

A weighted-edit pseudo-likelihood,
$-\lambda_d n_d-\lambda_a n_a-\lambda_s n_s$ with $\lambda=(2,3,3)$, is also
implemented (`mode="edit"`) but not used.

### 8. Estimating $Z_s$

**Exact** (small spaces): enumerate $\mathcal G_s$ and compute
$\log Z_s=\operatorname{logsumexp}_G[\log P(X|G)+\log P(C|G)+\log\prod\rho]-\log K_s$.

**Importance sampling.** Draw each parent independently from $\rho_{\cdot v}$ and
reject invalid trees. This samples exactly from $P(G\mid s,M)$, so
$w_j=P(X\mid G_j,s)P(C\mid G_j,s)$ and

$$
\log\hat Z_s=\operatorname{logsumexp}_j\log w_j-\log J,\qquad
\mathrm{ESS}=1\Big/\textstyle\sum_j\tilde w_j^2 .
$$

On this family it collapses (ESS ≈ 1 at 800 draws), so it is not used.

**Annealed SMC** (used for every reported number). The targets are

$$
p_\gamma(G)\propto P(G\mid s,M)\,\big[P(X\mid G,s)P(C\mid G,s)\big]^{\gamma},\qquad
\gamma_t=t/T,\ t=0..T .
$$

1. Draw $N_p$ particles from the prior. Particles with zero likelihood are dropped,
   and $\log\hat Z_s$ starts at $\log(\text{kept}/\text{drawn})$.
2. At each step, incremental weight $\Delta\gamma\cdot\ell(G)$, where
   $\ell=\log P(X|G)+\log P(C|G)$. Accumulate
   $\log\hat Z_s\mathrel{+}=\operatorname{logsumexp}(\log w+\Delta\gamma\ell)-\operatorname{logsumexp}(\log w)$.
3. If ESS $<0.5N_p$, resample multinomially.
4. Apply $n_{mcmc}$ Metropolis moves per particle, each targeting $p_{\gamma_t}$.
   The proposal picks a random narrator with more than one candidate and gives it
   a different candidate teacher, uniformly. Trees with a cycle or a
   disconnection are rejected. The proposal is symmetric, so the acceptance ratio
   is the target ratio.

Settings: $N_p=150$, $T=15$, $n_{mcmc}=3$ for the main runs; 80/10/2 for the rate
sensitivity runs; 60/8/2 for permutations.

### 9. Posterior summaries

All of these are computed under the best-supported source $s^\ast$, from its
weighted SMC particles $\{G_j,\tilde w_j\}$.

* **Edge posterior:** $P(pa(v)=u\mid D,s^\ast)\approx\sum_j\tilde w_j\,\mathbb 1[pa_j(v)=u]$.
* **MAP tree:** the particle maximising $\log P(G|s^\ast,M)+\ell(G)$. It is the best
  tree the sampler visited, not a guaranteed global optimum. Its **mass** is the
  total weight of particles identical to it.
* **Ancestral matn:** after pruning, one pre-order (backward) sample of $A$ per
  particle. For each child $c$ of $v$,
  $A_c\sim T(1)_{A_v,\cdot}\odot L_c/\text{norm}$; then
  $P(A_{v,k}=a\mid D)\approx\sum_j\tilde w_j\mathbb 1[A^{(j)}_{v,k}=a]$.
* **95% credible set:** the smallest set of sources, by descending posterior, with
  mass ≥ 0.95.

### 10. Analyses run

| Analysis | What changes |
|---|---|
| whole family | all 44 witnesses; $\mathcal S$ as in section 2 |
| within each line | only one companion's witnesses; $\mathcal S$ = that companion, every narrator in the line with ≥2 recorded students, `UNKNOWN` |
| matn-only ablation | $\lambda_C=0$, and $\lambda_C=0.1$ |
| source-prior sensitivity | equal; `UNKNOWN` 0.5 and the rest equal; date-informed $\pi_s\propto e^{-(y_s-y_{\min})/50}$ with `UNKNOWN` at $y_{\min}$. $Z_s$ does not depend on $\pi$, so the stored $\log Z_s$ are re-weighted |
| rate sensitivity | every class set to $\lambda^+=\lambda^-=\mu\in\{0.02,0.08,0.2\}$ |
| sanad-error sensitivity | $p_{sub}=p_{del}=\epsilon\in\{0.02,0.1,0.2\}$, $p_{match}=1-2\epsilon$ |
| permutation test | rows of $X$ shuffled among witnesses, 8 times; $p=(\#\{\text{null}\ge\text{obs}\}+1)/(8+1)$ |

### 11. Assumptions and simplifications

From the plan, as implemented:

1. One coherent hadith family per analysis.
2. Narrator identities are fixed by the diagram. A person who appears in two
   branches is two nodes; the viewer marks them as the same person when both link
   to one biography.
3. Dates and cities are treated as known point values (an interval only when the
   diagram gives two dates). They are not inferred.
4. Transmission is a rooted tree: one teacher per narrator, no conflation (a
   narrator combining two sources).
5. Unnamed intermediaries: a narrator may hang from the source through an unnamed
   teacher of his own, fixed directly below the source; different narrators' unnamed
   teachers are different people. As a source hypothesis, `UNKNOWN` is one unnamed
   origin above everyone (the attributed speaker is not in the chains, so this is also
   where he would sit).
6. The matn is reduced to discrete variant units. The units are conditionally
   independent given the tree, and they share rates within a class.
7. Recorded isnāds are noisy observations of the true paths, with independent
   errors at each position.
8. Copies from one collection are down-weighted, not modelled as copies.

Further simplifications made in this implementation:

9. **Fixed parameters.** All rates ($\lambda,\mu$), sanad error rates and edge-score
   coefficients are set by hand and varied in the sensitivity runs; none is
   estimated from data.
10. **Restricted tree space.** Candidate teachers are only the recorded teacher, up
    to two recorded grand-teachers, and `UNKNOWN`. The graph search can repair
    omissions within a chain, but it cannot move a narrator to an unrelated branch.
11. **Coarse clock.** One transmission step is one unit of matn-change time,
    regardless of the years between teacher and student.
12. **Every later narrator must be in the tree.** Under source $s$, every narrator
    later than $s$ must attach somewhere below it, and every witness's anchor must
    be later than $s$. In the whole-family run, five of the six common links fail
    this (some witness is anchored at a narrator earlier than them), so
    $Z_s=0$; the sixth, زید بن علی بن الحسین, is admissible but very unlikely
    ($\log Z=-646.8$ against $-242.7$ for `UNKNOWN`).
13. **Uniform root prior** $\pi_k(a)=1/m_k$ for the source text; there is no
    stationary-distribution option in use.
14. **Not a proper likelihood:** the pair-HMM has no length normalisation (section 7),
    and the independence weights are a power likelihood.
15. **No fabrication model.** A chain invented wholesale up to a companion is not
    a hypothesis the model can express; errors are local (one name dropped,
    added or swapped).
16. **Automatic identity linkage.** The biography links are made by an algorithm
    (below). Only high/medium-confidence links feed the model, but some may be
    wrong.

### 12. Validation

* `python3 tests/test_core.py` checks four things:
  - pruning against brute-force summation over every ancestral state (including
    the pendant leaf branches);
  - that missing data are uninformative;
  - that $e^{Q t}$ rows sum to 1;
  - that the pair-HMM is normalised over short chains and prefers exact matches.
* `validation.source_recovery_test` simulates trees, matns and corrupted isnāds
  with a known source: 12 families, 8 witnesses, depth 3, 10 units. The true
  source was the MAP source in 12/12 cases and inside the 95% credible set in
  12/12 (`outputs/recovery_test.json`).
* These simulations come from the model itself. They show that the inference
  code recovers what the model generates, not that the model is right about
  real transmission.

### 13. Text extraction details that affect the data

* PDF text comes out in visual order. Paired punctuation is mirrored back, ( ) and
  « », and ھ is normalised to ه.
* The word الله is drawn as an unmapped ligature glyph. It is restored where its
  isolated shadda mark sits in a gap between words.
* A matn split by a highlight box, or wrapped onto a second line, is re-joined to
  the matn it continues. This recovered the only occurrence of the seventh
  clause, «المتكبّر على عباد الله» (الصدوق, 381ق).
* Clause matching uses normalised, space-free text, because glyph extraction
  inserts spaces inside words.

## The diagram pipeline (`extract/`)

The sample is a right-to-left mind-map PDF of the sanads of
حدیث «ستة لعنهم الله». The sanads are turned into a tree like this:

1. `extract_labels.py` — glyph boxes from `pdftotext -bbox-layout`, clustered
   into labels (Arabic presentation forms normalised, diacritics dropped,
   word gaps restored);
2. `raster_edges.py` — the page is rasterised and the orange connector strokes
   are recovered as connected components (the content stream does not expose
   all of them);
3. `build_graph.py` — a component's right end names the parent, each of its left
   ends names a child; label fragments not separated by a connector are one node;
4. `to_family.py` — internal nodes become narrators (dates as in Method §3),
   matn leaves become witnesses whose isnād is their root-to-collector path,
   and the matn is encoded as in Method §1.

Run: `python3 extract/build_graph.py <pdf> outputs/_work outputs/diagram_graph.json`
then `sh scripts/run_all.sh`.

## Narrator biographies (metadata M)

`external/match_narrators.py` links the diagram's narrators to the
[Hadith Knowledge Graph](https://huggingface.co/datasets/emadjumaah/hadith-kg)
(CC-BY-4.0; 49,819 narrator biographies and 577,024 isnāds). Download
`hadith-kg.db` (1.6 GB) into `external/` first.

A diagram name is matched on three signals: the share of its tokens found in a
biography's name or nickname (article-insensitive, and never on the father's name
alone), agreement of the biography's death year with ours (tight when the diagram
prints a date, loose when ours is interpolated), and chain context — whether the
candidate is attested in the KG's own isnāds as teacher or student of a candidate
for one of our recorded neighbours.

Scoring, for a diagram name $n$ and a biography $r$:

$$
\text{score}=\underbrace{c(n,r)-0.01\,e(n,r)+0.03\log_{10}(1+q_r)-0.1\,\mathbb 1[d_r\text{ unknown}]}_{\text{name}}
\;+\;\underbrace{\delta(n,r)}_{\text{dates}}\;+\;0.35\min(\text{ctx},3)
$$

* $c$ is the share of $n$'s name tokens found in $r$'s name or nickname. Tokens
  are normalised, ابن/بن are dropped, and ال is stripped for matching.
* $c$ is multiplied by 0.4 when $n$'s first name occurs in $r$ only after «بن»
  (so «أنس بن مالك» cannot match his son «نضر بن أنس بن مالك»). It is
  multiplied by 0.6 when «ابن X» in $n$ has no «بن X» in $r$.
* $e$ is the number of extra tokens in $r$; $q_r$ is $r$'s narration count.
* $\delta$, when the diagram prints a date: +0.3 if within 3 years, 0 if within 8,
  −0.6 otherwise. When our year is interpolated: +0.15 if within 30 years, 0 if
  within 70, −0.4 otherwise.
* ctx is the number of $n$'s recorded neighbours (teacher or students) that have
  a candidate standing next to $r$ in a KG isnād, in the same role.

Confidence:

* **high**: name ≥ 0.88, ctx ≥ 1, no date conflict, and a death year (or ctx ≥ 2);
* **medium**: name ≥ 0.72 with ctx ≥ 1 or a date match; or name ≥ 0.6 with ctx ≥ 2;
* **low**: anything else.

On this family, 127 of 197 narrators are linked (83 high, 44 medium). Of the
recorded edges whose two ends are both linked, 71 of 95 are attested as
teacher → student in the KG's own isnāds.

Only **high** and **medium** links enter the model:

* the biography's death year becomes a chronology anchor (dates: diagram →
  biography → linear interpolation along the chain);
* `iqama` becomes the narrator's cities (same-city edge score);
* every teacher → student pair attested in the KG's isnāds becomes teacher
  evidence (edge score +2), including for non-recorded candidate teachers.

Low-confidence links are shown in the viewer as unverified candidates only.
Collection authors with a laqab (البيهقي, ابو نعيم, …) and Shiʿi authors
(الصدوق, الكليني) are mostly absent from the KG and stay unlinked.

## Narrator database (`narrators/`)

A rule-based pipeline that replaces the per-case lookups above with data. It links
Noor's narrator ids (every slot of the 102,404 parsed isnāds in the Jāmiʿ al-Aḥādīth 4
extraction carries a resolved `RaviId`) to the classical Shia rijāl works, to WikiShia,
and to the Sunni sets, then extracts death years, Imam periods and cities with their
evidence. Everything lands in `external/narrators.sqlite` (schema: `narrators/schema.sql`).

```
python3 -m narrators noor        # Noor shards → ravi, slot, citation, adjacency      (~90 s)
python3 -m narrators fetch --book 14036          # Khoei's معجم رجال الحديث from lib.eshia.ir (resumable)
python3 -m narrators rijal       # OpenITI texts + Khoei pages → entry                 (~2 s)
python3 -m narrators wikishia    # fa/ar/en infobox crawl (resumable) + load
python3 -m narrators thaqalayn   # ThaqalaynData narrators (cross-check) + load
python3 -m narrators link        # (a) Infallibles (b) cited pages (c) alphabetical books (d) names
python3 -m narrators facts       # death years, Imam periods, cities (+ al-Ṯurayyā coordinates)
python3 -m narrators sunni       # hadith-kg / hawramani / muslimscholars / AR-Sanad
python3 -m narrators dirayah     # Dirayat al-Noor 3 export → external/dirayah.sqlite, linked to Noor (~2.5 min)
python3 -m narrators eval        # the evaluation protocol; samples → external/eval_samples.json
python3 -m narrators export --hadith-ids 106382,316143 --out meta.json --links links.json
python3 -m narrators export --dump external/narrators.json      # full dump (MCP contract)
python3 tests/test_narrators.py
python3 -m pytest tests/test_narrators_dirayah.py -q
```

How a narrator is linked, in order of reliability: the fourteen Infallibles by id
(`data/imam_reigns.json`); Noor's own page citations («رجال النجاشي1/16») into the
same-edition texts of al-Najāshī, Rijāl al-Ṭūsī and Ibn al-Ghaḍāʾirī, where the cited
page (±1) selects the entry and the name confirms it; for the alphabetical books in a
different edition (Khulāṣat al-aqwāl, al-Fihrist, Ibn Dāwūd) a weighted longest-increasing
subsequence over (Noor page, entry order) keeps the book's order; everything else by name
(token coverage with the father/son guard) plus tabaqa, nisba and chain-context agreement,
with the same confidence tiers as `external/match_narrators.py`. Ambiguity is kept as
several `low` rows, never resolved by guessing. Death years are read from «مات/توفي سنة …»
(number words included), «في أيام الإمام …» gives an interval, and a narrator's Imams
bound his death from below; cities come from geographic nisbas and «سكن/نزل/من أهل …»,
canonicalised through `data/city_alias.tsv` and geocoded with the al-Ṯurayyā gazetteer.
Every fact keeps its source entry and the clause it came from; conflicts are kept and
flagged at resolution time (`facts.resolve`).

`export` writes the `load_metadata` JSON the model reads (death interval, cities,
documented teachers = Noor teacher → student pairs seen in ≥ 2 isnāds) and a
`to_family`-compatible links file, so the model runs unchanged on a Noor family. Tabaqa is
deliberately not exported as `layer`: `compatible()` rejects `u.layer ≥ v.layer`, which
would forbid two companions of one Imam from transmitting to each other.

### Dirayat al-Noor 3 (`narrators/dirayah.py`, 2026-10-14)

CRCIS's rijal program (درایة النور ۳), extracted by its licence holder from the installation media
(`hadith-hub/dirayah3/README.md`: the program's Elasticsearch node, exported to JSONL). `python3 -m narrators
dirayah` writes `external/dirayah.sqlite` (496 MB) with Dirayah's data as given — 7,887 narrators (grade
«ثقة/ضعیف…», school, class = the Imams they are companions of, the eight rijal books' evaluations, subjects),
37,651 name forms, 61,338 biography locations in the rijal books, 183,296 rebuilt isnads (al-Kafi 17,611,
al-Tahdhib 71,031, al-Istibsar 24,263, al-Faqih 7,263, Wasa'il 54,383, al-Saduq's works) with their grading
(صحیح 84,941, موثق 23,058, ضعیف مهمل 50,222 …), type, the written isnad, its full reading, the author's route to
the book and the matn, and their 3,058,548 entities — and links it to Noor:

* **Records.** An isnad is tied to its Noor hadith (Jami' al-Ahadith HadithId, which is also the hadith.ai v2
  Noor id) on the same book, volume and page: by matn (161,699), or for a short matn («مثله», Wasa'il's further
  routes) by the names Noor wrote in the record's isnads (13,776); 175,475 of 183,296 (95.7 %), on 80,957
  hadith.ai v2 Noor records. The rest are ambiguous (3,395), dissimilar (3,287) or on a page v02 lacks (1,139).
  Ids never decide a record link; the Noor isnad of the record an isnad is aligned with is also chosen by the
  written names.
* **Persons.** The two databases share an id space, but not always the person: Noor 4305 «عبد الله بن جبلة» is
  Dirayah 3462 (Dirayah's 4305 is «عمر بن جبلة»), Noor 25744 «علي بن الحسين بن بابويه» is Dirayah 4005, and some
  namesakes sit under one id in one database and another in the other. So a Noor and a Dirayah id are one person
  only from the shared records: aligned at the same position of the same isnad >= 3 times, each >= 95 % of the
  other's aligned positions, and names that do not disagree on first name or father (`person_link.tier =
  'certain'`): **2,981 one-to-one pairs** (53 of them under different ids), 979,833 aligned positions, covering
  **97.5 % of Noor's linked isnad slots** and 370,464 hadith.ai v2 mentions; 1,134 of these Noor narrators gain a
  Dirayah evaluation. Weaker evidence (2,032 pairs, 4,267 positions; a name disagreement such as «إبراهيم بن
  إسحاق» / «إبراهيم بن زياد» at the same 32 places; «عمر» / «عمرو») and the same id with the same name but no
  shared record (449) are `'suggested'`; 2,479 Dirayah narrators (rijal entries never in an isnad) are
  linked to nothing. Only the written chain is aligned (the route to the book, `is_torog`, is not in Noor's
  isnad), and parallel narrators «X و Y» (`is_by_atf`) pair only by equal id.
* **Verified independently** (`dirayah.verify`, stored in `meta.verification`). Jami' al-Ahadith's narrator
  records — the Noor side, from its SanadInfo (`narrators.sqlite ravi`) — carry CRCIS's own evaluation, the one
  Dirayah computes (school, grade, the Imams of the narrator's class), and Noor cites the rijal pages that grade a
  narrator (`citation`) where Dirayah locates his entries (`tarjama`). Neither was used to link. Of the 2,981
  certain pairs, 1,516 can be compared on at least one of these and **none contradicts**: school 1,138/1,138,
  grade (first word: Noor «ضعيف» = Dirayah «ضعيف مصرح») 1,115/1,115, class 1,100/1,100, rijal page 923 of 924 (the
  other has no entry in a shared book). The 53 links between different ids agree 26 of 26 checkable, while the
  same-numbered Dirayah id agrees on the rijal page in 2 of 12 (Noor 4305's evaluation «غیر امامی، ثقة، الكاظم»
  is Dirayah 3462's; Dirayah 4305 «عمر بن جبلة» has none). Random pairs contradict in 62 % of the checkable
  cases, so the checks do catch a wrong person. The 1,465 certain pairs no check reaches share the id and the
  normalised name (1,406) or a spelling of it (59). Suggested pairs: 13 contradictions in 524 checkable.
* **Not read:** `Rijal/Dirayah.db`, an encrypted SQLite file (`hadith-hub/dirayah3/README.md`).

## The ICM wizard (`icm/`)

A website (ebadollah.ir/icm) that runs the whole analysis on any hadith family instead of one hand-made
diagram. One **project** per family; a user (logged in) walks through six steps and confirms each:

1. **Seed**: pick one hadith (id, `/h` link or words of the text).
2. **Search and selection**: all hadiths that share *parts* of the seed, each with its similarity per clause.
   The seed matn is cut into clauses; each clause is searched on its own (the two rarest words, and rare
   three-word phrases) in hadith-db-v02 (831k, Shia and Sunni) and the Sunni Hadith Knowledge Graph (715k),
   together with Noor's own groups/clusters, v02's consensus sets and the KG's meaning groups. Every candidate
   is scored order-free per clause (witnesses reorder clauses): `witness`, `variant`, `extended`, `abridged`,
   `partial`, `different`. The class is a suggestion; the user ticks the witnesses.
   The page colours each clause of the seed and the same clause inside every candidate's text (`marks`: character
   ranges added by `search.with_marks` when the API serves the stage; stage files are unchanged). The «در جستجو»
   ticks beside the clauses only restrict which clauses are *queried* in round 1 (`part_query`, "search again");
   scoring and alignment always use every clause.
   **Narrator database (step 2).** A card «پایگاه راویان» under the seed's parts chooses which ids steps 4-6 treat as one
   person: a `<select>` of `raw` (nothing merged; every link is only a suggestion) and every built version
   (`narrators_versions/<name>.sqlite`, e.g. `v1m`), each with its build date, number of multi-id persons and a
   precision line from its `eval` (Noor–KG death-year agreement, one-to-one conflicts). The default is `v1m` when its file
   exists, else `raw` (`ICM_NARRATOR_VERSION_DEFAULT`). «اعمال» appends a `narrators` decision `{name}` (owner or admin, any
   time; `POST decide/narrators` with payload `{version}`); the worker then recomputes identify onwards, earlier runs stay
   viewable, existing `identities` decisions still apply (ids are canonicalised in `resolve`). The identify hash includes
   `Version.key` (`[name, wiki_state]`, so a rebuilt file recomputes), `STAGE_VERSIONS` identify 8 and graph 4. The old
   silent kg→noor mapping from the link table is gone: under `raw` the link pairs are only `same_person` suggestions
   (every confidence, plus same name and close death); under a merged version the version's pairs are already one node
   (candidates carry `also`, the other ids) and the rest stay suggestions. Step 4 shows the run's version and the
   narrator card lists the merged members with rule and score. Static exports show the version name.
3. **Alignment**: per-clause multiple alignment of the selected witnesses and the variant units of the model
   (clause present/absent, words some witnesses omit, substituted words, number words), `icm/align.py`.
   A clause's slot in a witness is its matched span without isolated edge matches (the "الله" of "قال رسول
   الله"), widened by the clause's unmatched edge words plus up to `SLACK` inserted ones. The grid is a star
   alignment with cheap end gaps (a segment cut short is not shifted), gap costs weighted by column occupancy
   and two refinement passes; a conjunction written apart is joined to its word and number words align
   (`word_sim`). Every unit records its grid columns (`cols`). The page shows one row per witness, columns
   coloured by clause (all clauses in one table, or one table per clause), with each unit's number above its
   columns; clicking a unit lists the witnesses of each state. Units are the characters of the step-5 model.
   **Alternative parts** (align stage 10): parts that no witness has together, standing at one place (the same
   part before them or after them), with at least 90% (`ALT_SHARE`) of the witnesses whose text covers that place
   having one of them and none of the rest known to lack all of them, are a *region*. It gives one unit (`unit_kind="region"`, which alternative the witness has) instead of a presence
   unit per part, so one change is not counted twice; each alternative keeps its own grid and word units, NA for
   witnesses that have another. A witness that covers the place with nothing there keeps the parts apart. One with
   only a fragment of an alternative (or a third wording found as one) counts against the 90%; one that stops
   before the place, is abridged or «نحوه» is not counted. All of these are NA in the region's unit. The user separates or joins parts (`parts.alts = {join: [[part key, …]], apart: [[…]]}`); in a joined region a
   witness with none of them has the state `absent`.
4. **Narrators**: chains are read from Noor's parsed isnāds, the KG's chains or, for everything else, the
   rule-based isnād parser (`icm/sanad_parse.py`). Every name gets candidate persons (name agreement with the
   father/son guard, chain context from Noor/KG adjacency, popularity). Names whose identity the source gives
   are *exact*; the others become **name cards** (one per tradition and normalised name; a candidate keeps its
   best tier over the card's places, and the list is ordered by tier, then score). A card whose top candidate is
   `high` is chosen automatically. The page has three parts: (1) the hadiths in the step-3 order with their
   state (all exact / all identified / all decided / n undecided) and one square per name, or the list of
   names; (2) the chosen hadith's chains, each name marked exact / automatic / user's choice / undecided / name
   only; (3) the chosen name: all its places in other chains first, then its candidates and a search of both
   narrator databases (`/api/narrators?q=`). The hadith and the name are kept in the address (`?h=&n=`).
   A choice applies to every place of the name, or to one place (`overrides`);
   relatives («عن أبيه», «حدثني أبي», «عن جده», «عن أخيه»…, also when Noor gives them as a slot title) are not
   names: each is its own card in its own chain. Its candidates come from the narrator before it: an Imam's
   father/grandfather from the table of Imams, anyone else's from Noor's linked chains (`noor_relatives`:
   whom Noor's slots titled «أبيه…» after that narrator are linked to; «عن أبيه عن جده» is the father's father).
   It is taken automatically when that narrator is certain and Noor names the same person ≥80% of the time,
   or when its context makes it `high`. Slot titles that are rare for a narrator (Noor's own linking slips),
   relative or anonymous are not used as forms of his name. Under every name is its death date (narrator
   database, KG, or the work's author for a collector; `/api/narrators/deaths`); part 3 takes a date for the
   person (`noor:`/`kg:`, every chain) or for a name-only place (`occ:<aid>|<i>`), saved as `dates` in the
   `identities` decision and applied by the graph stage before interpolation (step 5 points here). The narrator card
   (grade, dated facts with evidence, rijāl entries, teachers/students) is one click away.
   **Suggestions** (`icm/suggest.py`, the card «پیشنهادها از پایگاه‌ها»): what the databases say about the names the
   sources did not link, each with its evidence and confidence, never applied without the user: a name Noor's linked
   isnads write exactly so for one narrator (an exact-title index: «ابن عباس» 670 times for عبد الله بن العباس); isnad
   words glued to a name («عایشه ان رسول الله», «سفیان الثوری باسناده», «علی بن الحسین یحدث»), stripped and the rest
   matched again; wording read as a name («لما ثقل», «وقال رسول الله», «اقول»; «فقد», «به» re-read from Noor's
   connectives): drop the place; relatives from Noor or the Imams' table below the automatic threshold, shown only
   while the narrator before them is the one they assume; a Noor id and a KG id of the family that the narrator
   database links with low confidence, or with the same name and death year: merge; a witness whose isnad names
   only its collector: leave it out in step 2. The automatic choices are listed too, to accept one by one; unreviewed
   ones still apply and are marked «خودکار (بازبینی‌نشده)». The decision gains `drops` (a place is no narrator; the
   graph leaves it out), `merges` (two ids are one person, called by the Noor id) and `dismissed` suggestions.
   `parse()` and the defaults are unchanged, so earlier choices keep their places. Older runs get their suggestions
   when the stage is served.
5. **Phylogeny**: the recorded transmission graph as the model's `Family`, dated and placed (death
   intervals from the narrator database / KG, the dates entered on step 4, interpolation along chains), with
   chronology warnings. The user confirms *this exact graph* (its hash). It is drawn in one of two shapes: a tree
   of the chains from their first narrator (a trie: no crossings, a narrator reached by two routes appears twice,
   every unnamed narrator its own node), or one node per narrator under the teacher
   most chains give (other teachers dashed; sibling subtrees ordered by barycentre to cross little). Each
   collector has a row and a teacher sits midway between its students; the horizontal axis is the place in the
   tree or time. Kinds of narrators (certain / chosen / automatic / name only / unnamed, dated / undated) can be
   hidden, their chains passing through dotted; any subtree can be closed, or all from a given depth. Warnings are grouped by kind and, opened, list their
   hadiths and narrators; these and the undated narrators link to the place in step 4 (`?h=<wid>&n=<aid>|<i>`,
   from the graph nodes' `occ`). The KG's gap markers («موضع تعليق», «موضع إرسال», «موضع انقطاع», «اسم مبهم»)
   are unnamed narrators of their own chain, not one shared node; one at a collector's place puts the work's
   author before it.
6. **Analysis**: the earliest-source model (annealed SMC per candidate source) and its results as sub-tabs
   (`icm/static/results.js`, the same code as the standalone page): نتیجه (the verdict, what the unnamed origin
   means), درخت (the recorded chains with the model's results on them: MAP edges, unsure edges, candidate sources
   ringed by their posterior, the unnamed origin as a node at the right edge; a details panel for a narrator, an edge
   or a book; a variant unit chosen colours every narrator by the probability that his text had it and badges every
   book with what its text has), متن‌ها (every text coloured by the seed's parts, the chosen unit's words marked),
   مبدأ, درخت بیشینه, حساسیت (says what the wizard does not compute), روش و محدودیت‌ها, راهنما. Only the tree box
   scrolls; the sub-tab is kept in the address (`?tab=`). The user chooses where it runs when confirming the graph:
   * **in the user's browser** (default): the model code (`icm/static/model.zip`: `hadith_phylogeny/` and
     `icm/{infer,client}.py`) runs in Pyodide Web Workers, one interpreter per core, one candidate source at a time
     per worker (`icm/static/model_worker.js`). The `quick` preset took 95 s with 6 workers in Chrome;
   * **on a helper machine** (`python3 -m icm helper`, outbound polling with a secret token, one process per core);
   * **in the desktop app** (`python3 -m icm app`, see below): the user's own computer, native speed;
   * **on the server**: the same run took 54 minutes on the 2-core box, so it is the last resort.
   A result computed away from the server is uploaded with its provenance and checked for consistency with the
   confirmed graph (normalised posterior, same preset, seed and narrator count), but it is **not re-computed**
   by the server: it is trusted as far as the logged-in user (or the helper token) is. The viewer says where a
   result was computed. `python3 -m icm build model` regenerates the zip; a test fails when it is stale.

**Desktop app (`icm/app.py`; user guide: `APP.md`).** For people who prefer their own computer to the browser tab. One-time setup:
`git clone https://github.com/quran-hadith-studies/icm && cd icm && ./install-app.sh` (macOS/Linux; `install-app.bat` on
Windows: double-click it; the registry entry runs `~/.icm_app/launch.pyw`, which starts the app without a console window, in the checkout, with `PYTHONHASHSEED=0`). It makes a private Python environment (`~/.icm_app/venv`: numpy and pywebview) and registers the `icm://` link and the
`.icmjob` file type with the system (macOS: `~/Applications/ICM.app`; Linux: a `.desktop` entry; Windows: the registry,
current user). Afterwards, on the awaiting page, **«اجرا با برنامه‌ی رومیزی»** asks the server for a one-job token
(`POST /api/project/<pid>/desktop-token`; only its SHA-256 is stored, because the project file is public in icm-cache) and
opens `icm://run?server=…&pid=…&token=…`. The app fetches the input with the token (`X-ICM-Job`), shows **شروع محاسبه**,
computes (same `client.py` code, one process per core), saves `~/.icm_app/results/<pid>.icmresult`, shows **فرستادن نتیجه**
and posts it with the same token; the awaiting page notices and moves on. Fallbacks when the link does not open: **دریافت
فایل کار** (an `.icmjob` file containing the input, opened by double-click or `python3 -m icm app open FILE`) and
**بارگذاری فایل نتیجه** (the saved result file, uploaded on the page by the logged-in owner). The page opens in a **native window** (pywebview: WebView2 on Windows, WKWebView on macOS, GTK/Qt on Linux; closing it quits the app). Without pywebview or a usable toolkit it falls back to an Edge/Chrome/Brave `--app` window (private profile in `~/.icm_app/profile`), then to a normal tab. The app serves its page on
127.0.0.1 only, behind a per-session secret and a Host check, and refuses servers other than `https://ebadollah.ir`
The app quits by itself (browser-window fallback only) after 5 minutes with no window open and nothing running (no console to close on Windows). Windows is untested on real hardware. (more in `~/.icm_app/config.json` → `"servers"`). It warns when its model code differs from the server's (`model` digest
in the input). The token is valid only while the project waits for that run's key. Provenance kind: `desktop`.

`/icm` is the list of projects; `/icm/new[?seed=<wid>]` is the page that searches a hadith and creates a project from it
(`/icm?seed=…` still works and opens the same page).

Every step has its own address: `/icm/p/<pid>/<step>` (`seed`, `selection`, `alignment`, `identities`, `phylogeny`,
`analysis`) and `/icm/p/<pid>/r/<run>/<step>` for an earlier run; `/icm/p/<pid>` opens the step that waits for the user.

**Accounts** (`ICM_AUTH=central`, `icm/central.py` + `icm/static/users.js`; default `ICM_AUTH=open`: everyone is an admin):
people, roles and quotas live in the central users service (ebadollah.ir/user), as the membership of the app `icm`.
The host site (web/icm_routes.py) passes each request's user in with that membership; the wizard keeps no accounts
of its own. `/icm/login`, `/icm/register` (needs `ICM_SIGNUP_KEY`, the app's sign-up key) and `/icm/account` lead to the
service's pages. A signed-in person whose membership is pending, rejected or blocked sees that, not a login link.
Roles: admin (everything + the users menu) / editor (makes projects, changes their own) / viewer (reads only); the
membership's `data.quota` is the per-user limit of unfinished projects (empty = 20). `/icm/users` (admins: header menu
«مدیریت کاربران») approves, blocks, deletes the membership, sets roles and quotas through the service; the service
tells new applicants' admins in Telegram/Bale/email and the member when approved. The project owner (`project.json`
`owner`, each decision's `user`) is the central username.

Every decision is a new, numbered file; nothing is overwritten or deleted. Stage outputs are stored by the hash
of their inputs, so changing an identity recomputes only what depends on it, and every earlier run stays
viewable. Hadith pages can ask `/icm/api/hadith/<id>/projects` whether a project about it is running or final.

```
python3 -m icm build all             # kg.sqlite, termdf.sqlite, noor_relations.sqlite, books_meta.json  -> external/icm/
ICM_DEV_USER=me uvicorn icm.devserver:app --port 8099        # the wizard with a fake login
python3 -m icm worker                # runs the jobs (one process, one job at a time)
python3 -m icm run --seed v02:800316143 --auto               # a whole project without the UI (defaults for every decision)
python3 -m icm eval                  # recall of the search against the diagram witnesses and the consensus sets
python3 -m icm sync --server ubuntu@HOST:ebadollah/data/icm/cache    # copy the server's cache here, commit, push
python3 tests/test_icm_*.py
```

Results and decisions live in the cache repository [quran-hadith-studies/icm-cache](https://github.com/quran-hadith-studies/icm-cache)
(`projects/<id>/{project.json, decisions/, stages/, runs/}`). The server writes a plain directory; the laptop
pulls it and pushes (the organisation has deploy keys disabled, so the server holds no GitHub credential).

What every step also offers (added 2026-10-13):

* **Full explanations.** Every section has a folded «توضیحات» block (`icm/static/help_fa.js`): what it does, its
  inputs and outputs, how to read it and its limits. The same texts are in the standalone page and the exports.
* **Full texts.** Step 2 (each candidate), step 3 (a witness's name), step 4 (the chosen hadith, and every other
  place of the chosen name, with the name marked) and step 5 (a book) open the whole sanad and matn from
  `/api/hadith/<wid>` with a link to `/h/i/<id>`. The model still sees the 1,500-character text of the search stage.
* **HTML export.** «دانلود HTML» in the project bar: `GET /icm/api/project/<pid>/runs/<run>/export/<step|all>.html`
  (`icm/export.py`) is the wizard page itself with the step's stages, full texts, narrator cards and help inlined;
  `icm.js` reads `window.ICM_STATIC` instead of the API, keeps a virtual address (a `file://` page cannot change its
  URL) and is read-only. The whole-project file of a 78-witness family is about 5 MB.
* **Chain editor (step 4, «ویرایش سند», 2026-10-22).** The chains ICM reads stop where the corpus's sanad/matn split
  does, so a narrator named inside the matn («… عن يحيى بن سعيد عن سعيد بن المسيب قال …») is missed, and a source's
  name boundaries can be wrong. The editor shows the whole hadith as words (`GET /api/hadith/<wid>/tokens?pid=`:
  `tokens` = `tokens(sanad) + tokens(matn)`, their raw spelling, which are transmission words, and where each place of
  the project's chains stands, `identity.anchor_elems`, computed when served). One popup does all of it: the chain as a list
  (✕ remove / restore / ↺ back to automatic, ↶ undo), and the text, where only the names are coloured. A narrator is
  selected from the list or by its name; then a click on a word outside its name moves the nearer edge of the name
  there, a click inside shortens it (a narrator not found in the text is located by the first word clicked);
  a plain word clicked with nothing selected only SUGGESTS a narrator (marked, grown by clicking the words next to it) and
  nothing changes until «افزودن» is pressed. The transmission
  phrase of a name is, by default, every word between it and the name before it in the text (`identity.fill_terms`;
  not reaching back over the start of the matn, and a blessing such as «رضي الله عنه» after the name before stays with
  that name: the phrase then starts at the first transmission word). In «✎ انتخاب لفظ نقل» mode (names cannot change
  there) a click on a word between two names makes it the phrase of the name after it; clicks beside it extend it, on
  it shorten it; «همه‌ی میانه» / «بی‌لفظ نقل». Saved as `term: {i: [t, e]}`; a choice whose gap changed (a name moved,
  added or removed next to it) falls back to the default, in the editor at once and on the server. A removal means the same everywhere: «✕ حذف» here (saved
  with «ذخیره») and «حذف از سند» on step 4's main page or an accepted «حذف از سند» suggestion (identities.drops, saved with
  «ذخیره»; `identity.merge_drops` folds them into the chain's `drop` before identify) both take the place out of the
  chain. A removal alone keeps the chain's order. Closing with unsaved edits asks (save / discard / go on). Saved as `parts.chain[aid] = {span: {i: {t, a, b}}, add:
  [{t, a, b}], drop: [i], term: {i: [t, e]}}` (the `t` of a span is no longer read: phrases come from `fill_terms`) (`identity.apply_chain_edits`, before `apply_renames`, which it overrides for the same
  place). Place ids never change: an added place is `1000 + its position in add`, for good, so every `aid|i` key of
  the identities decision stays valid; the chain is reordered by text position (a place not found in the text stays
  behind the one before it; the collector stays first and cannot be edited); a place whose words changed loses the
  source's link (`exact_was`); removed places stay in `chain.removed` so the editor can restore them. Only projects
  with a non-empty `parts.chain` get a new identify hash (no stage version bump). Noor chains anchor only partly (the
  v02 text is hadith.ai's, not Noor's; about half the names), KG chains not at all (canonical names): those places are
  listed under the text and can only be removed.
* **Merge and split (step 4).** «یکی کردن» joins any two identities of the project, name-only places included
  (`merges` now take `noor:`, `kg:`, `split:`, `name:`, `rel:`, `anon:` ids; `identity.with_node_ids` tells the page
  the id of a name-only place). «جدا کردن» moves ticked places of an identity to a new person: `overrides[place] =
  "split:<n>"` and `splits = {"split:<n>": {label, from}}`, applied before the source's own link. A user merge naming
  a kg id now applies after the database's kg→noor mapping (it used to be lost).
* **Maximum path (طریق بیشینه).** `icm/paths.py max_paths(bundle, graphs, log_w)`: per witness, the chain from the
  best source to its collector. Inside a run it is the modal path over the weighted particles, with its posterior
  mass (`bundle["max_paths"]`, also in browser and helper runs through `model.zip`); for older runs the API adds a
  marginal estimate (Dijkstra on −log of each narrator's parent posterior; a score, not a probability). Step 6 has a
  «طریق بیشینه» tab (recorded chain against the path, per-edge probabilities, differences) and draws a path on the tree.
* **Reconstructed text (متن بازسازی‌شده).** `icm/static/recon.js` builds the running text a narrator most probably had:
  per variant unit the most probable ancestral state, elsewhere the witnesses' common text, from the step-3 grids.
  Shown for the best source on the «نتیجه» tab and for any narrator on its own tab, words coloured by confidence.
  The unnamed root's vector comes from `results.ancestral_matn_at_map_source` (the bundle keeps only narrators').
* **Motif colours in the tree.** `icm/motifs.py`: runs of words that several of the tree's texts share, found over the
  whole matn without looking at the parts; the same word of the same motif has one colour in every text, a witness's own
  wording stays uncoloured. Served as the pseudo-stage `runs/<run>/motifs` (worked out when asked, nothing stored);
  the tree's toolbar switches between motif and part colours.
* **Suggested trees (شجره‌های پیشنهادی) and the candidate (نامزد بررسی).** From infer 4, `bundle["suggested"]` holds at
  most six distinct trees (`infer.suggested_trees`: the heaviest of the best source and the best of every other source
  with posterior ≥ 0.05), each with its exact ancestral states (`text_model.ancestral_marginals`) and witness paths.
  Distinct means some witness's path differs; particles that differ only off the witnesses' paths count as one tree and
  their weights are added.
  The results page lists them, draws two side by side, and shows the one chosen in the tree tabs. The choice is
  `picks = {infer key: tree id}` in the `phylogeny` decision, written only by `POST /api/project/<pid>/pick`; it is in no
  stage key, so it makes nothing out of date. Older analyses have no suggestions until «اجرا» is pressed again.
* **Segmentation (فرازبندی), corrected and confirmed by the user.** The automatic parts are suggestions. Steps 1 and 2 have
  «ویرایش فرازبندی»: the seed as words, a word click takes it out of (or back into) the parts, a click between two words
  cuts or joins; «تأیید همین فرازبندی» confirms the automatic cut. A new cut searches again (`search.run(params.clauses)`,
  the witnesses selected at that moment are passed as `keep_ids` and stay candidates; the «در جستجو» ticks are reset by a
  new `search` decision). Step 3 has «فرازبندی بخش‌ها در شاهدها»: per part, every witness's slot, which the user can move
  (first and last word of the witness's stored text), mark «ندارد» (absent, even in an abridged text) or «نامعلوم»; extra
  parts can be dropped, and a new one cut from a witness's text; each part is confirmed with the witnesses it was checked
  in («تأییدشده؛ n شاهد تازه» after more are selected). Everything is one append-only decision, `parts`: `seed` (token
  spans; null = automatic), `seed_confirmed`, `keep_ids`, `extras_dropped`, `extras_added` ({wid, span}), `slots`
  (part key → wid → [a, b) | absent | unknown) and `confirmed` (part key → wids). Part keys are kind + normalised text
  (`align.part_keys`), so a re-cut part starts unreviewed. Slot coordinates are tokens of the text the search stage keeps
  (`align.text_tokens`; `GET /runs/<run>/words/<wid>` gives them with character offsets and the aligned window).
  The decision never blocks the pipeline and enters a stage key only when it says something (automatic projects keep
  their hashes and run ids); confirmations change no computation, and step 5 reminds of unconfirmed parts.
* **hadith.ai v2 data (2026-10-13).** v02 now carries the hadith.ai v2 corpus (Noor books replaced, Dorar and
  sunnah.com added; `hadith-hub/README.md`, "hadith.ai v2"), and `external/icm/hadithai.sqlite`
  (`python3 -m icm build hadithai`, from the hub books; `icm/hadithai.py`) gives the wizard, per hadith, hadith.ai's
  segmentation and narrator tags. A Jami' al-Ahadith hadith (v02 id 800M + N) uses the hadith.ai record of Noor id N.
  * *Parts (steps 1-3).* When the seed has hadith.ai segments, the automatic parts are cut at the boundaries of
    both hadith.ai's segments and the rule-based cut (`text.union_cuts`; `search` output `auto_by: "hadith.ai+rules"`,
    each part's speaker from its segment in `clause_owners`); else the rule-based cut alone. hadith.ai's segments are
    semantic but coarse in lists (the sitta seed's «الزائد… والمكذب… والتارك… والمستحل…» is one segment), and a part is
    the unit of presence and of the order-free search: alone they dropped the sitta benchmark to 9 of 28 pre-selected;
    the union keeps 28 of 28 and adds hadith.ai's cuts the rules miss («…وكل نبي مجاب» | «الزائد في كتاب الله»).
    Segments are not cut by character offset: their tokens are aligned with the wizard's tokens of the v02 text and the
    boundaries carried over (both texts must agree on >= 85% of their tokens). The parts remain a suggestion the user
    corrects and confirms.
  * *Chains (step 4).* The order of chain sources is Noor's linked slots, the KG's chains, then **hadith.ai's
    narrator tags** (`source: "hadithai"`: the opening isnad's Narrator/Exporter tags, or for sunnah.com the isnad
    segment's owner list, each name classified by the isnad grammar: relatives, anonymous narrators, honorifics,
    the Prophet as speaker, an Imam ending the chain as speaker), then the rule-based parser. Measured on 5,000 random
    Noor hadiths against Noor's linked isnad (`evaluate.chains`): hadith.ai tags recall 0.702, precision 0.876, F1
    0.779, no chain 0%; the parser 0.622, 0.867, 0.724, 16.2%. (Noor's linked isnad can hold steps the text does not
    write, which lowers both recalls.) The names are still identified on step 4; hadith.ai gives no narrator ids.
  * *Copies across corpora.* sunnah.com books are now in v02 and their works in the KG: a v02 row and a KG row of one
    work (titles one inside the other) with near-identical texts (token similarity >= 0.92, lengths within 15%) are
    one witness (`search._fold_across_corpora`); the KG row is kept for its narrator ids.
  * *Narrator mentions (2026-10-14).* hadith.ai has no narrator identities (tags are character spans; the
    `/registry/owners` catalogue is a list of 369,608 owner strings with a category), so `hadithai.sqlite` keeps every
    tagged name as a **mention** (`mention`, 1,844,393 rows: Noor 1,107,393, sunnah.com 686,966, Dorar 50,034) and
    every segment speaker (`speaker`, 1,915,829 rows), and ties a mention to a person only where that is certain:
    `link = 'noor_slot'` when the same Noor record has Noor's linked isnad and the mention has the same normalised name
    as a slot in the same order (408,335 mentions, 384,757 with a RaviId; such an element of a `hadithai` chain is
    *exact*). Everything else stays unlinked. For Noor records without a linked isnad (Bihar, Wafi, Mustadrak, the
    tafsirs) a mention may carry a **suggestion** (`sugg_ravi`): every certain mention with the same name and neighbours
    is one Noor narrator (`ctx3` both neighbours, >= 2 such mentions; `ctx_prev`/`ctx_next` one neighbour, >= 3); a name
    alone, and a relative word opening the chain («عن أبيه»: whose father depends on the author), suggest nothing.
    282,347 suggestions. Leave-book-out precision (`evaluate.mentions`, folds by book title): ctx3 0.997, ctx_prev
    0.992, ctx_next 0.992, all 0.996, 74% of certain mentions would get one. Step 4 puts the suggested narrator first
    with its reason («… در N سند پیوندخورده‌ی نور همیشه همین راوی است»), tier high for ctx3 and medium for one
    neighbour unless the name evidence says more; it is never exact. Sunni mentions (sunnah.com, Dorar) are kept
    without links or suggestions: no source with identities shares their records, and the Shia chains the suggestions
    learn from say nothing certain about them. hadith.ai's speaker labels (`owner_canonical`) are not mapped to persons:
    outside Noor they are often wrong («محمد الباقر بن علي بن الحسين» labelled امام سجاد in 321 Dorar segments, «علي بن
    الحسين بن علي» امام حسین in 166, «الحسن بن علي الحلواني» امام حسن). On the sitta project the verdict is unchanged
    (unnamed origin, log BF 82.6 over ʿĀʾisha; 240 narrators, two names now exact from the same record's Noor slots).
    `hadithai.sqlite` is 791 MB.
  * `STAGE_VERSIONS` search 2, identify 7, `DATA_VERSION` 2026-10-14: a project's next run recomputes from search on.
* **Narrator wiki.** When `narwiki`'s database is present, `/api/narrators` and the narrator card carry the wiki person,
  and step 4 offers «یک شخص با دو شناسه» suggestions for ids the wiki holds as one person (computed when the stage is
  served, so later wiki edits show up; pairs a project's narrator-database version already merges are skipped, the rest are
  never applied without the user; versions, built from the wiki, bring merges into projects: see «Narrator database versions»). `project.refresh_indexes` writes
  `narrator_index.json` (id → projects) for the wiki's «پروژه‌های ICM».

What to keep in mind when reading a result:

* The suggested identities are suggestions. On the «ستة لعنهم الله» family built from the corpus with every
  default accepted, the best-supported source flipped between runs of different settings (Bayes factor 1.8 to 32
  between ʿĀʾisha and an unnamed source above all narrators), because one narrator appeared as two nodes. Decide
  the cards, then read the posterior.
* SMC is stochastic; the worker fixes `PYTHONHASHSEED=0` so a run is reproducible for the same inputs.
* Search quality is measured, not claimed: of the diagram's 28 substantive witnesses present in the corpora, all
  28 are found and pre-selected, the known look-alikes are not, and 30 random v02 consensus sets are recovered
  completely (`icm eval`). Recall for other families is not measured.
* The isnād parser reads grammar only. Anonymous narrators («عدة من أصحابنا»), anaphora («عنه») and a name with
  no candidate stay name-only nodes; they are shown, never guessed.

## ICM maintainer guide

Everything another person (or chat) needs to change the wizard safely. Read "The ICM wizard" above first.

### Where things are

| What | Where |
|---|---|
| Code (this repo) | `github.com/quran-hadith-studies/icm` (public), local `/Users/mfo19/Downloads/hadith-project/analysis` |
| Results cache | `github.com/quran-hadith-studies/icm-cache` (public), local `/Users/mfo19/Downloads/hadith-project/icm-cache` |
| Live site | `https://ebadollah.ir/icm`, FastAPI app of the ebadollah workspace, uvicorn on `127.0.0.1:8078` behind nginx + Cloudflare |
| Server | `ubuntu@132.145.99.75` (hostname `rezaei`, 2 cores, 951 MB RAM, Python 3.14 venv `~/.venv-ebad`) |
| Server code | `~/ebadollah/icm` (git clone of this repo; update with `git -C ~/ebadollah/icm pull --ff-only`, then `sudo systemctl restart icm-worker ebadollah-web`) |
| Server data | `~/ebadollah/data/icm/` (`narrators.sqlite`, `kg.sqlite`, `noor_relations.sqlite`, `termdf.sqlite`, `books_meta.json`, `hadithai.sqlite`, `icm_jobs.sqlite`, and `cache/` = the results, a plain directory) |
| Corpus the server reads | `~/ebadollah/data/v02/hadith.sqlite` (the /h database, 4.3 GB) and `~/ebadollah/web/quran/data/hadith/v02/consensus.sqlite` |
| Site-side glue (outside this repo) | `deploy/` here holds reference copies, see `deploy/README.md` |
| Secrets | helper token: `~/.icm_helper_token` on the laptop and `EBAD_ICM_HELPER_TOKEN` in the server's `config.env`. Never put either in git |

### Module map (`icm/`)

| Module | Job |
|---|---|
| `config.py` | all paths (env-overridable), SMC presets (`quick` 60/8/2, `standard` 150/15/3, `thorough` 300/20/4, `tiny` for tests), `DATA_VERSION` |
| `text.py` | `norm()` (byte-identical to `ebadollah/lib/hadith_text.normalize`, a test checks it), tokens, clause segmentation |
| `msa.py` | star alignment with affine gaps (copy of `hadith-hub/src/msa.py`, memoised similarity; added: `end_gap`, `weighted_gaps`, `refine`) |
| `similarity.py` | pair scoring: order-free per-clause alignment, classes `witness/variant/extended/abridged/partial/different` |
| `corpus.py`, `relations.py` | read-only access to v02 and the KG; Noor/consensus/KG relation signals |
| `search.py` | step 2: candidate generation (per-clause FTS + relation signals) and scoring |
| `align.py` | step 3: per-clause grids, extra-clause discovery, variant units (`X` rows) |
| `sanad_parse.py` | rule-based isnād grammar; data in `icm/data/*.json` |
| `hadithai.py` | hadith.ai v2 segments and narrator tags of a v02 hadith (`hadithai.sqlite`): seed parts, chains |
| `identity.py` | step 4: chains per corpus, name to person candidates, name cards, `resolve()` of the user's choices |
| `narrator_info.py` | narrator cards (facts with evidence, rijāl entries, teachers/students, KG judgements) |
| `graph.py` | step 5: the model's `Family`, dates, cities, teachers, chronology flags |
| `infer.py` | step 6: `Ctx` (shared context), per-source `source_evidence`, `assemble` (posterior, summaries, viewer bundle), `run` (whole run, server path) |
| `client.py` | the entry points Pyodide and the helper call (`init`, `source`, `graphs`, `finish`) |
| `helper.py` | `python3 -m icm helper` (laptop, outbound polling) |
| `app.py` | `python3 -m icm app`: the desktop app (local page, `icm://` link and `.icmjob` handler, installer for macOS/Linux/Windows) |
| `project.py` | storage: projects, append-only decisions, content-addressed stage files, runs, indexes |
| `pipeline.py` | `advance(pid)`: runs stages until a user decision is needed; the `awaiting` state |
| `jobs.py`, `worker.py` | SQLite queue; one worker process (sets `PYTHONHASHSEED=0`) |
| `api.py` | FastAPI router (`make_router(get_user)`), validation, permissions, compute-input/result, helper claim |
| `cache.py`, `cli.py`, `evaluate.py`, `viewer.py`, `devserver.py` | git sync, commands, search evaluation, results page, local dev server |
| `narrator_versions.py` | narrator database versions: `available()`, `get(name)`, `default_name()`; reads `narrators_versions/<name>.sqlite` (`ICM_NARRATOR_VERSIONS_DIR`, default `<data>/narrators_versions`; `ICM_NARRATOR_VERSION_DEFAULT`, default `v1m`, used only when its file exists, else `raw`) |
| `suggest.py` | step 4 suggestions from the databases (titles, glued words, non-names, relatives, same person, no isnad) |
| `static/` | `icm.html/css/js` (the wizard, vanilla JS, Persian RTL), `tree.js/css` (the transmission tree of steps 5 and 6), `results.js/css` (step 6 and the standalone page), `model_worker.js`, `model.zip`, `viewer.css/js` (the standalone page's frame) |
| `build/` | laptop-only builders: `kg_extract`, `noor_relations`, `termdf`, `books_meta`, `hadithai`, `model_zip` |

### Data flow and files

`search` → [user selects witnesses] → `align` and `identify` → [user decides name cards] → `graph` →
[user confirms *this graph's hash* and chooses where to compute] → `infer`. Each stage is a pure function of the
previous stage plus the decisions it depends on. In the cache:

* `projects/<pid>/decisions/<step>/<nnnn>.json`: append-only, the complete state each time (`search`, `selection`,
  `identities`, `phylogeny`, `parts`). Never edit or delete. A run id is the versions of these steps (`parts` only once
  the project has a `parts` decision) and a hash of its stage keys.
* `projects/<pid>/stages/<stage>/<hash>.json`: the output, named by the hash of its inputs (`pipeline.py`:
  `h(stage, upstream hashes, decisions, STAGE_VERSIONS[stage], DATA_VERSION)`). Never overwritten.
* `projects/<pid>/runs/<run>/manifest.json`: which stage files a combination of decision versions used.
* `project.json`: `status` (`running`, `draft` = waiting for a user decision, `awaiting` = waiting for an uploaded
  computation, `finalized`, `failed`), `step`, `current_run`, `graph_hash`, `awaiting`.
* `index.json`, `hadith_index.json`: regenerated by `project.refresh_indexes()`.

### How to change things

* **Change what a stage computes:** edit the module, bump `STAGE_VERSIONS[stage]` in `icm/__init__.py`. Old results stay;
  new runs recompute that stage and everything downstream of it.
* **Change corpus files** (`kg.sqlite`, etc.): bump `config.DATA_VERSION`, rebuild with `python3 -m icm build <what>`,
  upload with `deploy/sync-icm-data.sh --yes` of the ebadollah workspace.
* **Change anything the browser or helper runs** (`hadith_phylogeny/*`, `icm/infer.py`, `icm/client.py`, `icm/config.py`):
  run `python3 -m icm build model` and commit `icm/static/model.zip`. `tests/test_icm_client.py` fails if the zip is stale.
  Bump `STAGE_VERSIONS["infer"]` if results change.
* **Change the model itself** (`hadith_phylogeny/`): `python3 tests/test_core.py`, and remember the inference is
  stochastic: the same inputs reproduce only with `PYTHONHASHSEED=0` (the worker, helper and Pyodide workers set it).
* **Change the UI:** `icm/static/icm.js` / `icm.css` / `icm.html`. No build step. Text goes in with `textContent`/`el()`
  only, never `innerHTML` (names and matns come from the corpus). Test with the dev server below.
* **Rebuild a narrator database version** (after wiki edits or a policy change): on the server
  `cd ~/ebadollah/icm && NARWIKI_DB=~/ebadollah/user/narwiki/wiki.sqlite ~/.venv-ebad/bin/python -m narwiki version build v1m --out ~/ebadollah/data/icm/narrators_versions`,
  then `sudo systemctl restart icm-worker ebadollah-web`. On the laptop use the default paths, then `deploy/sync-icm-data.sh --yes`
  (it uploads `narrators_versions/`). Projects on that version recompute identify onwards on their next run.
* **Deploy:** push to GitHub, `git -C ~/ebadollah/icm pull --ff-only` on the server, restart `icm-worker` and `ebadollah-web`.
  Changes to `web/icm_routes.py`, nginx or the unit are site-side; see `deploy/README.md`.

### Run and test locally

```
python3 -m icm build all                      # data files into external/icm/ (kg first; takes a few minutes; hadithai needs the hub books)
python3 -m icm build model                    # icm/static/model.zip
ICM_CACHE_DIR=/tmp/c ICM_JOBS_DB=/tmp/c/jobs.sqlite ICM_GIT=0 ICM_DEV_USER=alice uvicorn icm.devserver:app --port 8099
ICM_CACHE_DIR=/tmp/c ICM_JOBS_DB=/tmp/c/jobs.sqlite ICM_GIT=0 python3 -m icm worker
python3 tests/test_core.py; for t in tests/test_icm_*.py; do python3 $t; done      # API tests need fastapi + httpx
python3 -m icm eval                           # search recall; needs the corpora on this machine
```

Tests that need the corpora or FastAPI skip themselves when those are absent. The UI was driven end to end in headless
Chrome with Playwright (search, selection, identities, graph, browser compute, results); there is no stored UI test, so
re-check the wizard after UI changes. Cloudflare blocks Python's default user agent (error 1010): any script that calls
the live site must send its own.

### Syncing results to GitHub

The server has no GitHub credential (the organisation has deploy keys disabled). From the laptop:
`python3 -m icm sync --server ubuntu@132.145.99.75:ebadollah/data/icm/cache` copies the server's cache, commits and pushes
`icm-cache`. To let the server push itself: enable deploy keys in the organisation settings (or give a machine-user
token), make `~/ebadollah/data/icm/cache` a clone of `icm-cache`, and remove `ICM_GIT=0` from `icm-worker.service`.

### Known limits and open work

* The identity suggestions are not decisions: one narrator appearing as two nodes can flip the best source. The user
  must decide the cards; name-only nodes that refer to one person are joined only by the user («یکی کردن»).
* `identities` decisions are keyed by the normalised name of a card, so one choice applies to every chain with that name;
  «فقط همین جا» in the editor stores a per-occurrence override instead.
* `merges`, `splits`, `drops` (step 4) and `dates` are decided in the UI; `chain_edits` (step 5) has no UI.
* Segmentation corrections fix where a part is; the words inside a part are still aligned automatically (no per-column
  edits). A slot can only point into the stored 1,500 characters of a witness's text.
* The marginal maximum path of older runs stitches per-narrator posteriors and may follow a chain no sampled tree
  contains; rerunning the analysis gives the particle estimate.
* Results computed in a browser or by the helper are checked for consistency but not recomputed by the server.
* Per-line (companion branch) results, the matn-only ablation and the sensitivity/permutation runs of the diagram case
  are not part of the wizard's analysis step (`infer.matn_only` exists but is not wired in).
* Search recall is measured only on the sitta family and on random v02 consensus sets (`icm eval`). The sanad parser is
  grammar only; anaphora and anonymous narrators stay name-only nodes.
* `work_aliases.json` does not exist: the same book in v02 and the KG is folded only when the matn is identical and one
  title is contained in the other (`search._fold_across_corpora`). Independence groups use the book title.
* Pyodide is loaded from `cdn.jsdelivr.net` (version pinned in `model_worker.js`); hosting it on the site would remove that dependency.
* The server run of the model takes about an hour for ~230 narrators; the model code is pure Python loops.

### The middle level of certainty: written names (`icm/names.py`, 2026-11-23)

Chains that come as raw text (Rezwan: 232k hadiths with a sanad and no narrator ids; hadith.ai's sunnah.com and Dorar) have
only *written* names. Step «راویان» now has three levels: **exact** (the databases give the id), **automatic, waiting for
approval** (`e["auto"]`: a person used at once and marked until the user approves it) and plain candidates.

Where an automatic link comes from (`identity.auto_links`, between `attach_candidates` and `_collapse_chains`; two sources that
disagree give nothing; the person is put first among the candidates with tier `auto` and the evidence as `reason`):

1. `family`: the same written name with the same neighbour(s) in an exact chain of the same project (a KG witness's written names
   come from `names.kg_written`, since `kg_chains` carries the database's names);
2. `twin`: the same hadith in a v02 consensus-set member that has Noor's linked isnad, aligned with this chain's names in order
   (`SequenceMatcher`);
3. the model: `names.sqlite` (`python3 -m icm build names`, 80 s) counts, over Noor's slots (1.44M names) and the KG's tagged isnads
   (`hadith_rawis`, 3.12M names), which person a written name stood for in which company: `ctx3` (both neighbours, ≥2 hadiths),
   `prev` / `next` (one neighbour, ≥3), `*_major` (one person has ≥95% of ≥20 hadiths of an ambiguous context), `name` (alone,
   ≥5, always one person), `pprev` / `pnext` (next to a person the chain already knows). Support is per hadith; the collector and
   the Prophet are not in the key space. Every rule is measured leave-book-out when the file is built (`meta.eval`) and switched
   off, or given a higher support, when it is not 98% right: Noor 84% of names decided, KG 76%, at 99.5% (ctx3), 99% (prev/next).
   `evaluate.names_twins` measures the real procedure on Rezwan against twin-derived persons (≈98–100% per rule, a lower bound).

`resolve` order: overrides[place] > exact > anon > `approved[place]` > derived relative > `choices[card]` > `auto` > card default >
name only. The tier stays `default` (tree.js, results.js, infer.py know only that); the output element carries `auto=<rule>`.
`identities.approved = {"<aid>|<i>": person}` is the user's confirmation; only an approval that names another person than the place's
automatic link goes into the graph's key (`identity.approved_pins`), so approving does not make the tree stale. A card default is
taken back (`_veto_defaults`) when one of its places has an automatic link to another person or the written name is, in ≥20
hadiths and 80%, someone else («ابن عمر» is عبد الله بن عمر, not عمر بن الخطاب). `_cov` treats «ابن X» as a patronymic;
an Imam's laqab written alone («الصادق») in an Imami chain is a `laqab` candidate (tier high).

The narrator wiki (`/narrator/names`, `narwiki/names.py`) reviews the same readings over the whole corpus
(`python3 -m narwiki names build`: `name_patterns.sqlite`, patterns per (written name, person) and the frequent names no database
has). A reviewer approves (the name is this person anywhere: as sure as a database), rejects (ICM never links the name to him
automatically) or makes a new wiki person for an unknown name; «انتشار» writes `names_wiki.sqlite` (`ICM_NAMES_WIKI_DB`), which
`names.wiki()` reads and `names.key()` includes, so every project recomputes identify at its next run. A person's wiki page lists the
names he is written under (`names.sqlite` `form`). Data to ship: `deploy/sync-icm-data.sh` (names.sqlite, name_patterns.sqlite).

#### What is still open, and what reads it (`icm/neighbours.py`, stage 13)

An open-place analysis of 1,200 Rezwan hadiths and 300 from sunnah.com (6,472 places, 33% still without a person after the middle
level) found four causes: 43% were not one narrator (isnad wording, sentences of commentary or matn glued into the isnad, two names
in one place), 38% were real names with several candidates, 9% relatives («عن أبيه»), 8% bare nisbas or kunyas with no candidate.

- **Cleaning before looking up.** `sanad_parse.strip_nonname` also cuts leading verbs and sigla («قلت لـ», «نبا», «ونا», «خ»), a
  leading «وبالاسناد الی», and the words that end a name («… انه», «… ببغداد»); `not_a_name` knows more wording and book names
  (`sanad_terms.json`: `lead_words`, `cut_after`, `junk_alone`). `identity.clean_parts` splits a place at «و» (and at a «و» glued to
  a name, «وزکریا», when the word is in no name and what follows is one) and looks up the first part (`e["clean"]`, the others in
  `e["parts"]`: the chain editor splits them; places and decisions keyed `aid|i` are untouched, `parse()` is unchanged). A place with no
  candidate at all whose words are in no narrator's name (`names.fragment`: two or more words absent from the names file) is `e["frag"]`
  and a «not a name» drop suggestion (0 of 130 well-matched places and 1 of 768 weak ones are flagged).
- **Wording that is no narrator** (`identity._without_wording`, in `build`): words Noor keeps between two narrators («قال سئل», «فقد»)
  are the link's phrase, not a hidden narrator (the words used to appear twice, as the link's label and as a «سيل» place); after a
  place whose words or phrase hold «سئل / سألت», the next place with the phrase «عن» is the question's subject («عن الخمر فقال»),
  not a narrator. A place with a database id is never removed, and places keep their numbers (as with a removal in the chain editor).
- **Parallel narrators** (`identity._split_parallel`, `par`; `graph._combinations`): «A و B» in one place («عن أبيه ومحمد بن يحيى»,
  «أحمد بن محمد وعدة من أصحابنا») is two places at one level. The first keeps the place's number, the others are `500 + 8·i + k − 1`
  (below `ADDED_BASE`, stable); each has its own name card and person. For everything that looks at neighbours (teacher/student pairs,
  `father_of_prev`, `_add_context`, `suggest._ctx`) the level is one (`_beside`); the written-name model keeps the text order, as it
  was learnt. The graph makes one chain per choice of one narrator per level (at most 8, aid `<aid>+k`), as for a hadith with several
  Noor isnads. A glued «و» («ومحمد») splits when the word without it is ≥10× as common in the names file; names that begin with «و»
  («وهب», «وكيع») do not. Decisions taken on the old one-place reading of such a name no longer apply (its card key changed).
- **Heads of the schools** (`identity._school_imams`, `school_imam`): «روى الإمام أحمد وغيره» — «الإمام» + أحمد / مالك / الشافعي / البخاري / مسلم is that person (a six-entry table `school_imams` in `sanad_terms.json`; the bare «أحمد» is anybody). «غيره / غيرهم» are the unnamed others (`anon_group`). In a term Noor kept, what follows «سئل» («أنه سئل عن الخمر فقال قال») is the question's subject and no narrator.
- **The Imams with their title** (`imam_title`): «الإمام الصادق / امام باقر / الإمام الرضا» is that Imam (the laqab table of `imam_reigns.json`, with «الإمام» / «امام»); the laqab alone stays a strong default only.
- **Spelling and wording** (identify 24): «عبدالله / عبدالرحمن» in one word are looked up as «عبد الله»; «ثوبان مولى رسول الله» is not cut at the Prophet; a place that opens with a verb or a word of commentary («دخلت على», «يدل على», «أخرج البخاري», «تفسير …», `wording_start`) or is the title of a book (`work_titles`: books_meta + `work_titles_extra`) has no candidates and `frag` = wording / work (step 4 proposes removing it).
- **Recurrent shapes** (`identity._pattern_rules`, identify 25): `imam_lineage` («جعفر بن محمد / علي بن الحسين / موسى بن جعفر / علي بن موسى / الحسين بن علي» before a relative or last in a Shia chain: 99.9% on Noor's linked isnads, auto), `imam_kunya_end` (the Imams' kunya as the last narrator: أبو عبد الله, أبو محمد, أبو إبراهيم auto; أبو جعفر suggestion), `one_of_two` («أحدهما»), `author_self` (the author's short name at the head of his own isnad), `author_father` («أبي» after the author, or after the source a Bihar citation `ك، [إكمال الدين]` names), `cited_author`. Bihar sigla, particles and hadith references (`4231/350/3`) are `frag` = siglum / wording / reference; «غيرهم كلهم / القميان / الثلاثة» are unnamed groups.
- **Book names, forefathers, fathers by name** (identify 26): `book_name` (in one book a written name settled ≥10 times with ≥95% one person: 99.6% on v02 → suggestion for the book's open places), `forefathers` («عن آبائه» in a Shia chain = the unspecified Imam; Noor links 341 of 343 so), `father_by_name` («أبيه» after a known narrator is the person his name says: Noor 97%, KG matched by the whole nasab; suggestion), a relative counted from an exact narrator (`derived`, certain) is `auto` in the v02 table, a single letter is a siglum.
- **Small deterministic fixes** (identify 27): «أبوه / أباه» are relatives (nominative forms), «ابن علية» is one name (the parser no longer reads «علية» as the honorific), an unnamed group written after a reference («الكافي 1/3/303/6 العدة», «الثلاثة») and «من أخبره» are anon, an ordinal before a name («الرابع أبو نعيم») is cut, a glued «ل» («لسعد بن عبد الله») is cut when the rest is the common word. No narrator (`frag`): the books a note cites (`work`: «والتهذيب», «في الكافي», «الكافي عنه»), places (`place`: «بنيسابور», a glued «ب» + a city of the KG), dates and numbers (`date`: «مائتين», «الخمسة»), more wording (`junk_phrases`). `prophet` («رسول الله» in a place) and `imam_title` («أمير المؤمنين») are auto; `cited_name` (authors and collectors cited where a narrator would stand: «روى مسلم والترمذي», table `cited_names`) is a suggestion, only in a short chain or a list item.
- **The chain read as a whole** (`identity._joint`, `chain_joint`, identify 29): the places of a run of names are decided together — each open place's persons (`names.persons_written` + its candidates, prior = how often the name is written for him) and how often two neighbours are teacher and student (`neighbours.around`) — and a place keeps the person that is best in the best reading of the run when the best reading with another person there is ≥ 4 (natural log) worse. Experiment on v02's chains that carry ids (`scripts/eval_chain_joint.py`: books left out, a chain in several books counted once): margin 4 → 97%, 5 → 99.6%, 9+ → 100%, with all the places open or only one. A suggestion. `book_name` now needs 3 settled places (99.3% leaving each place out). Relatives counted from a suggestion are suggestions; «جده / جدي» = the father of the father (`grandfather_by_name`); the source a note names gives its author (`cited_source`: «الشيخ في التهذيب»; the author's father for «ل، [الخصال]، أبي» / «المحاسن، عن أبيه»).
- **The names the databases do not know, read by hand** (identify 31): over v02, 1,393 written names that occur ≥5 times and no database matches (`external/icm/unknown_names.csv`) were read one by one. About 60% were wording, not names: verbs and sentences at the start («كان …», «دخل …», «وفي رواية …», «مسند …») and a place of nothing but isnad words are `frag` (wording); «عنه X», «قرانا على X», «حدثناه X» are cut to X, «A ان B» and «A واخبرنا B» are two narrators, a named relative («ابيه حذيفة بن اليمان») is that person, a hanging «بن» is cut. The people left were put on database persons by hand in `icm/data/manual_names.json` (about 110 written names, rule `manual`, the middle level: the user approves). Names with no person in either database stay open: they need a wiki person.
- **The corpus's own name-in-company model** (`icm/build/corpus_ctx.py`, `python -m icm build corpus-ctx`, identify 32): over v02's table `chain_narrator`, the written name with the settled person before and/or after it (`pn` / `p` / `n`); a context that is one person in ≥95% of ≥3 places in ≥2 books is stored in `corpus_ctx.sqlite` (212k contexts). Leaving each place's book out: 99.7% / 98.2% / 98.7%. `identity._corpus_ctx` uses it as a suggestion (`corpus_pn` / `corpus_p` / `corpus_n`) when the neighbours are settled themselves. Run it after `build chain-narrators`; the file ships beside `names.sqlite` and is part of the stage key (`names.key()`).
- **A book's own usage** (`icm/build/corpus_ctx.py`, rules `book_pn / book_p / book_n / book_name / author_pn / author_p / author_n / author_name`, identify 40): the same contexts counted inside one book and inside one author's books over *all* of v02's settled places (the table is built in slices of 1,000 hadiths and the older `book_name` saw only its slice, so a book's rule was invisible to most of its places). Book: 2 places and 90% (name alone 3 and 95%); author: 3 and 95%; precision of each tier measured leaving the place itself out and stored in `meta` (`lookup` order: book pn, corpus pn, book p, corpus p, book n, corpus n, book name, author tiers). Suggestions. `_corpus_ctx` runs before `_joint`; the slice-local `_book_names` is only a fallback.
- **The name alone, the neighbours' written names, a second hop, sentences** (identify 40): corpus-wide `corpus_name` (≥3 settled places in ≥2 books, 95%: 99.1% leaving the book out), `corpus_wpn` (3, 95%: 99.5%), `corpus_wp` / `corpus_wn` (5, 98%: 98.7 / 98.3%) count the name with the *written* names of its neighbours, so a neighbour that is itself open still tells; a place whose neighbour got a suggestion in the first pass is read once more with that person (`hop`, 99% on settled places; prec × the neighbour's, never vouches). `_corpus_ctx` now leaves collectors out of the chain, as the table the contexts were counted on does (the first narrator's previous neighbour is `^`, not the collector). `_sentence_like`: ≥3 words, no «بن», a function word, no candidate → `frag = wording`. Every `none` row of `chain_narrator` now carries why in `rule`: `open:ambiguous` (several persons carry the name), `open:one_candidate`, `open:no_candidate` (no database has it: a person to create, or not a name), `open:relative` (the person before is not settled).
- **A name only one person fits** (identify 40): `clear_lead` (middle level, no context needed): the written name's words (≥2 besides a kunya) stand in the top candidate's name in order, nothing in between (a skipped father only before a closing nisba), no other candidate fits that way (a second record of the same name counts as one person); 99.5% right on 60,000 of Noor's settled places.
- **A full name against every field of both databases** (identify 41, `icm/widefit.py`, rule `wide_lead`; 2026-11-26): what was left open after identify 40 was read apart: 245,743 narrator places = 7% of the names; 58% of them full names no candidate fits, 27% short names several persons carry, 12% relatives. The book's own usage was already spent (the same written name is settled elsewhere in its book for only ~7,900 open places; a short name read as the fuller name written shortly before: 78-82% right, not used). The databases are small beside the chains: Noor 8,120 persons and the KG 49,844, against 74,000 distinct full names that fit nobody. Of 40 such names searched by hand over every field, about a third are in a database after all: behind a title and a kunya («الشيخ الثقة أبو ياسر عبد الوهاب بن هبة الله …»), with a nisba or craft the KG keeps in `nasab` / `profession` (which no search read: «محمد بن سفيان الصفار» = the KG's «محمد بن سفيان بن موسى», nisba «المصيصي», craft «الصفار»), with isnad wording glued on («… إجازة»), or only in the other tradition's database (a Sunni narrator in a Shia compilation). `widefit.lead` reads those: titles and a kunya before the name off, cut at the isnad's wording, the words against the person's name with his fathers (the father never skipped; a skipped forefather or one unrecorded nisba only beside four words that fit), the name he is known by, his nisbas and crafts; the chain's own database first, the other only when it has nobody; only when one man fits. Strong fit (name and two fathers, or four words) = middle level, name + father + one nisba = suggestion `wide_lead_weak`. Against the databases' own tagged names (noisy) it is as right as `clear_lead`: KG 91.8% (157 of 171; `clear_lead` 91.1% on the same names), Noor 42 of 42. Expected on the table: ~12,000 open places settled, ~7,000 suggestions, ~3,800 suggestions raised to the middle level. Also: `book_full` / `corpus_full` in `corpus_ctx` (a name of three words and more settled once elsewhere in its book, or twice in the corpus, always as one person: a suggestion), and the open reason `open:unlisted` in the table (a full name whose nearest person covers under 85% of its words: a person to add, not a choice to make). Tried and dropped: a looser word-for-word fit with skipped fathers (73-83%).
- **The most frequent unlisted names, read by hand** (2026-11-26): the 541 full names with ≥10 places that fit nobody (9,089 places), each with the nearest persons of both databases by every field (scratch `top596.py`); the first 110 read: 17 are database persons under another form (Ibn al-Maghazili's shaykhs Ibn al-Sawadi kg:28294, Ibn Tawan kg:66673, al-Khuyuti kg:34760; Abu Ya'la al-Ja'fari kg:27601; the qadi Isma'il b. Ahmad al-Bayhaqi kg:12345; al-Jawhari al-Muqanna'i kg:14939; Ibn al-Akhdar kg:52123 …; five marked `unsure`), 53 are persons no database holds → `data/wiki_narrators.json` (55 persons now, made in the wiki by `python -m narwiki authors --yes`), 40 left alone (a bare kunya + nisba, two possible men, wording). «محمد بن سفيان الصفار», made a wiki person earlier the same day, was in the KG all along (kg:41670): the search then read names only; his rules point to the KG and he is off the list (his wiki person on the laptop is unused).
- **What a full name is like, and persons for the names nobody is like** (2026-11-27, identify 42; on the user's word: «check each one for the similar person, and if not, add new person, with a confidence»). 62,842 full names (97,330 narrator places) fitted nobody word for word (`open:unlisted`). Read in four steps. (1) *The cleaner* (`sanad_terms.json` `cut_after_wide`, `lead_words_wide`; `sanad_parse.strip_nonname(name, wide)`, `identity.clean_parts(name, wide)`): 200 verbs, particles and pronouns no database name holds end a name («… قدم علينا بغداد حاجا», «… يسأل أبا جعفر», «… لفظا»), transmission words and a list's «و» glued before it are cut («أنبأناه أبو بكر البرقاني», «وعمار بن سعد»), «حماد هو ابن زيد» / «يحيى يعني القطان» / «سعيد ابن المسيب» are «حماد بن زيد» / «يحيى القطان» / «سعيد بن المسيب», «أبو عباد هو ذو النون بن محمد …» is the name after «هو». All of it only when a place is *read*: which places a chain has (`_split_parallel`, `not_a_name`) is decided without it, a sentence whose head is no full name stays wording under its uncut words («ياقوت لا يدخلها إلا نبي»; «حميد بن مسلم كنت معهم …» is the narrator), and a hand rule written on the uncut name still holds (`e["k0"]`). Also: «عبد الله بن سلام» was cut at «سلام» as a blessing (124 KG persons had lost a forefather in `widefit`'s index). (2) *`widefit.like`*: what `lead` asks for, loosened. A name by its parts (`shape`: kunyas, the line of fathers, nisbas / crafts / the forefather he is known by; closing epithets «العدل», «الحافظ» are no evidence), compared with every person of both databases (`compare`): *same* = his name, his father and one more thing (a forefather, also a skipped one; a nisba, a craft, the town the KG says he lived in), nothing against (another forefather where the line has one, another kunya); the kunya is no third thing (the KG gives few men theirs). Words agree as written, but for dots / hamza, or a letter apart when one of the two is a word the databases hardly have. With the settled neighbours' KG layers (two neighbours stand 0–4 layers apart in 97% of chains) a man of another generation is ruled out. One man, agreeing as written → `wide_like` (middle level; 43 of 51 on the names the databases tag themselves and no other rule reads, 5 of the 8 the same man held twice; 43 of 45 by reading); one man otherwise → `wide_like_weak` (three things, not as written: 79%) or `wide_like_name` (the only man of that name and father, nothing more to compare: 72% on database names, less in late chains), suggestions; several → the place is `open:similar`, not unlisted. (3) *Names like a read one* (`data/like_written.json`, rule `like_written`, suggestion): 1,725 names that are a name the table reads as one person but for dots, a letter or a closing epithet, or a database person's name, father and one more thing but for a weak letter in one word («عمر بن أمية الضمري», «سلمان بن أحمد اللخمي»), or a known man a reader recognised under a slip. (4) *Persons* (`data/wiki_narrators_auto.json`, `narwiki.authors.narrators_apply(…, NARRATORS_AUTO_JSON)`, rule `new_person` / `new_person_low`): for the names of build 9 that were still unlisted, nobody alike, no read name near — one person per name (spellings and the shorter forms of one book together), each with `conf`: **high** (2,408: nobody of that name and father in either database, also dotless and a letter apart, and the name has three telling words), **medium** (6,175: namesakes whose nisba, forefather or layer speaks against; only a name and a father; a rare word a letter from a common name; a broken word), **low** (1,931: written by kunya or «ابن …», without a father, or with a word no database name has; only names with two places and more). The note of the wiki person says it (`auto_note`). Every one of the 11,456 candidates was then read by an agent (23 chunks; brief in the session scratchpad): one person's name cleanly cut (kept), stray or broken words (765: the clean name becomes the display name, or, when the table reads it, a `like_written` suggestion; a short name makes no person), two men in one place (149) and no name at all (143) dropped, a known man under a slip (44) → suggestion or dropped. Names with an Imam's or the Prophet's epithet were dropped. High and medium are the middle level, low a suggestion; only for a place nothing else decided. 10,514 persons made in the LAPTOP wiki (backup `wiki.pre-narrators7-20261127.sqlite`); 84 have no place in the final table (their names are read otherwise now). **Table after it (build 12, 13:58): undecided 200,884 → 144,262 (narrators 195,364 → 138,742: several alike 46,242, ambiguous short names 36,113, no candidate 18,023, unlisted 17,577, relatives 17,375, one weak candidate 3,412; authors 5,520), middle level 1,888,735 → 1,928,003, suggested 266,364 → 284,879.** Of the 97,330 unlisted places: 22,250 settled (`new_person` 14,834, `wide_like` 3,632, other rules once the name was clean 3,780), 28,900 suggestions (`wide_like_name` 13,035, `new_person_low` 6,576, `wide_like_weak` 5,215, `like_written` 2,595), 22,940 `open:similar`, 16,594 still unlisted (words no name has, names written once by kunya or without a father, what the readers dropped). `wide_like` also raised 7,800 suggestions of other rules that named the same man. Against build 8: 1,311 of 1.89M middle-level places lost their link (970 to a suggestion), most where a name now keeps its «بن سلام» or its «هو ابن …» and the names file (`names.sqlite`, built with the old keys) no longer knows it: rebuild it (`python -m icm build names`) when the KG source is at hand. Lessons: a rule's own places come back as same-person suggestions from the usage tables at the next rebuild and must not block the rule (`_wide_like_links`, `_new_persons` check the suggested id); never let a cleaner change decide which places exist.
- **The process of every place, in the database** (2026-11-28, still identify 46; the user: «for each assignment or newly added item store what the process was … in our database»). `chain_narrator` has a column `how` (JSON) for every exact, middle-level and suggested place (4.17 million rows) and for the groups: `by` for a sure link (Noor's linked isnad, hadith.ai's link, the book catalogue, the narrator wiki), and for a rule its counts (`n` of `tot`), measured precision, the settled neighbours it stood between (`before` / `after`; not for the rules that read only a name or a data file) and its evidence `ev`: the copy a hand tag was read from (`site_tag`, `text_twin`, `twin_like`: the data files have a new `refs` map, found again by the text, 97-100% of their places), the Noor hadiths of a `twin`, the chain of a `twin_fuzzy`, the key the project's own chains gave (`family`), the reader's note of a hand reading (`manual_names.json` has a new `notes` map: 2,844 notes the reading agents wrote), how a wiki person was made. New tables beside it: `chain_narrator_rule` (every rule and reason with its rows, precision and what it does, from the help page's table, the candidates' reasons and `chain_narrators.RULE_TEXT`) and `chain_narrator_added` (every item added by hand or made by a rule, with the process and its places now: 10,514 persons made by rule, 656 added by hand, 2,830 names and 1,217 wordings read by hand, 180 book places, 36 authors). The undecided places' attempts are in `chain_narrator_open` (what each check gave; written by a scratch script after the build, stamped in `chain_narrator_meta.open_tries`) and in `external/icm/undecided_narrators.tsv`. hadith.sqlite grows from 6.6 to 7.2 GB. Build 25 against 24: rows unchanged, 260 places moved between suggested and open (the usage tables).
- **The same hadith under another written name; the same book beside the same neighbours** (2026-11-28, identify 46; the user: «can we use other sources on the internet for *several persons alike*: the same book and hadith, or the list of narrators and their different names»). *What the internet still has was checked first:* hadith.islam-db.com tags the mawquf records too (the KG's `kgm` already holds them) and leaves the maqtu' ones without tags (three pages read); Noor's site is not reachable from here, and Dirayat al-Noor is published as 183,707 chains while `narrators.sqlite` holds 205,210, so there is nothing more to fetch; the works on men of one name (al-Muttafiq wa-l-muftariq, Muwaddih awham al-jam', the Ikmal and its supplements) and the collectors' teacher lists were among the 41 of identify 44. The modern dictionaries of one author's teachers (al-Hakim, al-Bayhaqi, al-Tabarani) would reach about 170 first places. So no new source, but both ideas hold inside what is already fetched. (1) *`twin_like`* (`data/twin_like.json`, through `identity._site_links`, the middle level): the copies of a hadith found by its text (as `text_twin`: the KG's tagged hadiths, the site's pages, v02's own chains, hand-tagged or settled) often write a narrator another way («محمد بن علي» here, «محمد بن علي بن محبوب» there), which `text_twin` (the same written key) does not see. The copy's person is taken when the written name may be him (`widefit.may_be`: his name and his father, nothing against; a short name: every word is a word of his), a neighbour of the place stands beside him in the copy too (written the same way, or the same person), and he is the only such man. Measured on 15,000 hadiths whose places the sources tag themselves, hidden (`scratchpad/sim2/twin_like.py`, `twin_stat.py`): a full name with one neighbour 98.3%, with two 100%, a name with a third thing of his 99.9%, a short name 99.4%; without a neighbour 30-50%, so never. A written name another place of the hadith has settled as another man is left out (the file is keyed by hadith and written name). 21,560 places when written: 2,914 undecided (similar 1,020, ambiguous 1,517), the rest suggestions, of which about 4,000 changed person. (2) *`book_alike`* (`identity._book_alike_links`, `corpus_ctx` table `bpair` / `book_beside`): a full name left open or only suggested by a usage table: of the persons the same book has settled right beside the same neighbours (before the first narrator, the book's author), the one man the name may be. Beside both: the middle level (99.6% of 60,000 settled places with their own pair taken out; read on open places 23 of 23 I could judge); beside one: the suggestion `book_alike_side` (98% settled, 26 of 30 read); the author alone before the first narrator: only a name with a third thing of his (`book_alike_author`; with name and father only about half were right, so nothing). No Imam, none of the chain's authors, not a name the wiki holds a person for. The rule's own places are kept out of the pairs (`PAIR_SKIP`), and a usage table's suggestion of the same man is no bar: without that, build 23 gave 190 of the rule's places back as `book_full` suggestions. **Builds 22-24** (each diffed place by place, rows unchanged): undecided 116,192 -> 111,767 (narrators 111,471: similar 35,982 -> 33,725, ambiguous 33,304 -> 31,840, no candidate 15,706, unlisted 15,283, relative 11,784, one candidate 3,133); middle level 2,001,105 -> 2,027,043 (`twin_like` 22,965, `book_alike` 3,022, of them 2,220 from usage-table suggestions of the same man and 591 relabelled from `name_major_adj`); suggested 235,700 -> 214,187 (`book_alike_side` 890, `book_alike_author` 236). What stays open of *several alike* is in chains no tagged copy and no other place of the book reaches: 848 books hold the 9,300 first places alone.
- **The same hadith by its text; the hadith site's own tags; authors and quoted fathers** (2026-11-28, identify 45; the user: «fetch all, and try to solve the rest»). (1) *`text_twin`* (`identity._site_links`, `data/text_twins.json`, middle level, before every other rule): a v02 hadith with open places is matched by its whole text (5-word shingles; three quarters of the shorter text's words; up to five copies, which must agree) to the KG's hand-tagged hadiths (`names.sqlite` `kgm`) and to v02's own hadiths with Noor's linked isnads; a name of two words and more takes the person its written key has there, a shorter name or a relative only when the place before or after it is written the same way in the other chain. The twins the opening words (`twins.sqlite`) missed: 54,744 places (about 9,400 undecided, the rest suggestions). **Where the table had decided a place itself, the twin is the same man in 98.8% of 154,500 places (KG) and 99.1% of 87,800 (Noor): the first independent measure of the middle level.** 741 persons the rules of identify 42 made in the wiki are KG / Noor persons under another spelling («شباب بن خياط» is Khalifa b. Khayyat); only there does a twin replace a settled person. (2) *`site_tag`* (`data/site_tags.json`): hadith.islam-db.com has 1,103 books, the KG 424 of them; the 63,812 hadith pages of the 695 others were fetched (tagged isnad and narrator table only, scratch folder) and matched the same way; its narrator ids are the KG's. 5,501 places. Both files hold ids only, and only the places a tag changed when written: the scripts add entries and never regenerate them from the current table. (3) *Authors* (`data/author_hand.json`): the 49 author names the catalogue check and the wiki's author maker left open, read by hand: an Imam the catalogue names as author, also of an attributed book, and authors under a short name are `author_hand` (middle level, 2,890 places); a group of authors, two authors of one volume and an unknown author are nobody (`author_group`, counted as unnamed, 2,320 places); two editors / modern authors were made wiki persons (`wiki_narrators.json`). (4) *Fathers*: «أبي / عن أبيه» as the first narrator of an isnad that a compilation written after 450 quotes without its son (Bihar's «ومنه، عن أبيه عن سعد») is, of the fathers of al-Saduq, Ali b. Ibrahim and al-Barqi, the one the settled narrator after him teaches in ten hadiths and twenty times the others (`father_by_teacher`, 2,504 places; 2,686 of 2,809 on settled places, most of the rest the table's own misreadings); after a quoted author, that author's father; a father the son's line names by his known-by name (`widefit._father_known`: «عبد الله بن بريدة بن الحصيب» → «عامر بن الحصيب», known as Burayda). **Table (build 21, 04:39; builds 17–21 diffed place by place, row count unchanged): undecided 134,242 → 116,192 (narrators 128,736 → 115,896: several alike 35,982, ambiguous 33,304, no candidate 16,105, unlisted 15,317, relatives 11,980, one candidate 3,208; authors 5,506 → 296), middle level 1,936,341 → 2,001,105, suggested 284,734 → 235,700.** The usage tables lag one build behind new settled places, so a rebuild after a large change first withdraws some suggestions (2,901 at build 19) and the next returns part of them.
- **What sources on the internet still give** (2026-11-27, identify 44; a test the user asked for, on 500 undecided places: 100 each from late Shia compilations, Zaydi amali, early Sunni collections, late Sunni collections and the manaqib works). (1) *Forty more biographical works* from OpenITI, cut into 290,000 person entries (Mu'jam rijal al-hadith and al-Mufid min it, Mustadrakat 'ilm rijal al-hadith, Jami' al-ruwat, Naqd al-rijal, Tabaqat a'lam al-Shi'a, Tahdhib al-Kamal, al-Jarh wa-l-ta'dil, two Thiqat, al-Tarikh al-kabir, Lisan al-Mizan, Tarikh Dimashq, the histories of Isbahan, Jurjan, Naysabur and Qazwin, two Dhayl Tarikh Baghdad, the teacher lists of al-Tabarani, al-Hakim, al-Daraqutni and al-Tabari, al-Muttafiq wa-l-muftariq, the Kuna books): an entry that agrees with the name and names a neighbour exists for 10.6% of the places (7.2% with the first batch alone); read, about two in three are the right man. As links (`data/source_links.json`, rule `source_entry`, still a suggestion, precision now stated as 0.7): the written name's own nisbas must stand in the entry and the person's death year / layer must fit both neighbours; 493 more places (1,934 in all). Another 1,701 places have such an entry but no database person with its line of fathers; nine in ten of them are `open:similar`, so they are not simply new persons and nothing was made in the wiki. (2) *A short name read from its neighbours' own teacher and student lists* (Itqan's lists, 310,000 pairs): one man fits for 9% of the look-alike and ambiguous places, about half right from one side, right in the three cases with both sides; not built. (3) *Chains somebody tagged by hand*: Islamweb's hadith encyclopedia is offline and the Ifta platform's address does not resolve; hadith.islam-db.com carries the same data and its narrator ids are the KG's ids (3629 al-A'mash, 4049 'A'isha, …), so the KG is that data: 379 of its 956 books, all the large ones. Narrators are tagged in Prophetic hadiths only: the KG's 191,935 maqtu' and 118,654 mawquf records have no tagged chain, on the site as in the KG. The 577 small books the KG lacks hold about 3,600 of our undecided places by title. Sanadset 650K is a scrape of that site with the narrator ids left out; the 2026 Zenodo link set joins its names to Hawramani's entries by name likeness alone. **Table (build 16, 21:58; diffed place by place, row count unchanged): undecided 134,714 → 134,242 (narrators 128,736), suggested 284,734; 10 middle-level places became suggestions and 4 suggestions middle level.**
- **Of the men a name is like, the one beside its neighbours; outside dictionaries; more wording** (2026-11-27, identify 43; on the user's word after reviewing a sample of `open:similar` and a survey of outside sources). (1) *`alike_both`* (`identity._alike_links`, middle level): a full name several persons are like (`widefit.like_fits`, one group per man even when both databases hold him) is the one who is the teacher of the settled narrator before the place and the student of the one after it, by the databases' pairs (`neighbours.around`) and v02's own settled pairs (`corpus_ctx.pair`, new table `pair` of `corpus_ctx.sqlite`, the rule's own places left out), the others next to neither or five times less. Measured on 17,500 places the sources settle themselves (the place's own hadith left out): 99.9%; read on open places: 56 of 62 (the misses: a Noor narrator, who has no layer, of another age). A place whose candidates include an Imam who stands beside a neighbour is left open (the only wrong picks of the first measurement). Next to both but another man next to one: `alike_both_top`; ten times ahead on one side: `alike_one_side` (about half right on open places, where the right man is often in no database): suggestions. (2) *Outside dictionaries* (`data/source_links.json`, rule `source_entry`, suggestion): Itqan's 115,735 narrator profiles (github.com/R3GENESI5/Itqan, no licence stated: only its entry ids are kept here) and OpenITI's Tarikh Baghdad, Siyar, Tarikh al-Islam, both Tabaqat al-Zaydiyya, Mu'jam rijal al-I'tibar, Mawsu'at rijal al-Zaydiyya and A'lam al-mu'allifin al-Zaydiyya, cut into 167,000 person entries; an undecided name and father is linked to a database person when every entry that agrees with the name and names the neighbour (three things of him or a rare name and father, not inside the entry's own lineage) is that one person by his line of fathers, and death years / KG layers allow the pair. 2,014 places of build 12; read: about three in four right. A survey of 300 undecided places showed what such sources give: nearly every man they identify is already a KG person (they choose among namesakes); 40% of undecided places are no name at all (wording, bare kunyas, kin words). (3) *Wording*: 200 words that open a sentence (`wording_start`), and, only when a place is read, books, Bihar sigla and verbs of meeting before a name cut (`lead_titles_wide`, `lead_phrases_wide`: «المناقب لابن شهراشوب حفص بن غياث», «قرب الاسناد هارون بن مسلم», «كنز الكراجكي», «جلست الى سعيد بن المسيب»; not «كنز العمال», `lead_titles_not_before`) and broken first words mended (`first_repair_wide`: «بو بكر», «بد الله», «ابونصر»; «الرحمن بن» / «لله بن» before «بن» only). A word glued to «ف» / «و» counts as the word in `wording_start`, so «لان» made «فلان» wording (taken out). **Table (build 15, 18:49; builds 13–15 diffed place by place, row count unchanged): undecided 144,262 → 134,714 (narrators 138,742 → 129,208: several alike 46,242 → 40,154, ambiguous 36,101, relatives 17,300, no candidate 16,422, unlisted 15,806, one candidate 3,425; authors 5,506), middle level 1,928,003 → 1,936,347, suggested 284,256, wording 134,589.** `alike_both` 7,517 places (about 1,340 undecided before, the rest suggestions of the usage tables it confirms), `alike_one_side` 4,056, `alike_both_top` 122, `source_entry` 1,441 suggestions. 12 middle-level places of build 12 lost their link.
- **Relatives, the unlisted names down to five places, dots** (2026-11-27, still identify 41): of the 29,000 open relatives («أبيه», «جده»), 10,000 stood in chains made from hadith.ai's tags, which leave a name out between two places: an Imam («أبو البختري عن جعفر عن أبيه»: the chain held only «أبو البختري · أبيه», the Imam sat in the words between, `term`) or a book title («المحاسن، عن أبيه»). `term_imam` (middle level): the Imam named at the end of the words before a relative is the one the relative counts from. The father after a cited source («ع، [علل الشرائع]، أبي عن سعد») is that book's author's father also when the compilation has its own author (it was looked up for al-Majlisi): `author_father`, the middle level when the citation is bracketed and the databases' pairs give a clear lead. `father_by_line` (`widefit.father`): «عن أبيه» after a settled KG narrator is the person whose line of fathers the narrator's own goes on with; the KG writes a person's own name without its article and cuts the lines at different lengths, so the old exact comparison seldom met (three names and more: 17,698 of 17,833 settled places agree, the middle level; two names: 93%, a suggestion). The 1,779 unlisted names with five to nine places and the 195 frequent short names were read in a compact list (name, places, book, nearest persons): about 150 on database persons, about 440 narrators made in the wiki (`data/wiki_narrators.json`: 658 persons; a display name is the name as its hadith writes it, the key comes from the written name), 28 words that are no narrators, 30 more place rules (180). Three checks for a person about to be made, each of which found people the searches had missed: (1) every field of both databases (`widefit`); (2) the table itself: is the same written name read as a database person anywhere (the same hadith in a book with ids, Noor's own slots)? 19 were; (3) the name without its dots against the databases (letter skeletons: «طريف» / «ظريف», «حبيب» / «خبيب», «نجيب» / «بخيت»): 23 more. The third is now a rule for every open name, `wide_lead_dots` (a suggestion). Measured and left out: a short name between two settled neighbours, read as the one person its words fit who is seen (anywhere in the table) after the one and before the other: 95% right on 21,000 settled ambiguous names, but it reaches only ~700 open places (it agrees with 17,000 suggestions, which it could raise). Not done: persons for the 62,000 unlisted names with fewer than five places (unreviewed bulk). After the rebuild with all of it (2026-11-27): undecided 200,884 of the table's rows (narrators 195,364 = 5.5% of the 3.52 million narrator names; authors 5,520), from 685,314 two days earlier; of the narrators' 195,364: 97,330 full names nobody in the databases fits (`open:unlisted`), 63,717 ambiguous short names, 17,692 relatives, 18,379 short names without a candidate, 3,766 with one weak candidate. 666 wiki persons stand in 9,734 narrator places. `data/relatives.json`: uncles, mothers and grandfathers of 14 narrators (`relative_by_hand`, 758 places). A fourth check before a person is made, for a late scholar known by a laqab: the KG by first names and death year (its record of Ibn Batta, al-Ghazali, the qadi Abd al-Jabbar, al-Jubba'i is their line of fathers and never the laqab).
- **A book's habit for a name, written by hand** (`data/manual_names.json` «places», `identity._manual_place`, rule `manual_place`, middle level): a written name that means a person only at a place of a book's chains: `{name, id, books, first, prev, next, late, why}` (`first`: the chain's first name; `prev` / `next`: the written name before / after, "^" / "$" the ends). 106 rules read by hand on 2026-11-26 from the largest groups of open places (name × book, with the names before and after), each checked against the persons the settled chains hold between the same neighbours: the transmitters who open a book's chains («حدثنا عبد الله» of Ibn Abi al-Dunya's books is the author, «حدثني يحيى عن مالك» is Yahya b. Yahya al-Laythi, «أخبرنا أبو طاهر نا أبو بكر» of Sahih Ibn Khuzayma is his grandson, «حدثنا محمد» of the Amali of Ahmad b. Isa is Muhammad b. Mansur al-Muradi), the chain of the Ja'fariyyat (Ibn al-Saqqa', Muhammad b. Muhammad b. al-Ash'ath, Musa b. Isma'il, his father: «أبي» there is a relative place and gets the person too), and the short names of al-Wafi («التيملي», «الخراز», «البجلي» …) and of Bihar al-anwar / 'Awalim («العطار», «الدقاق», «الأسدي», «الهمداني» …). A rule marked `late` (a frequent bare name: «محمد» opening a chain of al-Wafi) is read after family / twin / the name in company and takes only what they left. A word the lists drop when alone («القمي») stays a place in a book whose rules read it. On the identify-39 table the rules take about 18,500 open places and replace about 8,800 wrong suggestions or links (the Ja'fariyyat's «محمد» was suggested as Muhammad b. Muslim, its «أبي» as al-Sadiq).
- **Family inside one book at the chain's ends** (`identity._family_keys`): the corpus build's slices hold ~280 books of both traditions each, so a `family` key that leans only on the chain's end («علي» as a first name, from a chain of al-Kafi) reached other books: 84-89% right (leave-one-hadith-out on settled places) against 97-99.9% for keys with a real neighbour, and Noor persons inside Sunni books («محمد بن يحيى» as al-Attar, 16.6k such links). Such a key now holds inside its book only.
- **What a reader was not sure of is labelled** (2026-11-26): a hand link carries its certainty as a level, not only in its note. Authors: `"unsure": true` in `data/author_overrides.json` (27 links: a short catalogue name, a wrong year, a database person without a year: «عبد الوهاب الشعراني», Ibn al-Mashhadi, «القرشي المصري» for Ibn Abd al-Hakam) makes the author place the middle level (rule `author_unsure`, `identity._collector`: used, waiting for approval) instead of exact; the sure hand links and the wiki's author persons stay exact. Names and place rules: `"unsure": true` in `data/manual_names.json` (a name as `{id, unsure, books?}`, or a place rule) is read last of all (`identity._manual_unsure`) and is only a suggestion (rule `manual_unsure`) for a place nothing else decided or suggested. The same day the late authors cited where a narrator would stand got the wiki's author persons («ابن أبي الحديد», «البرسي», «الآمدي» in the Mustadrak, «ابن أبي جمهور», «المجلسي», «الراغب», «سبط الطبرسي»), and 17 more place rules were read from the largest open groups («حدثنا محمد» of Abu 'Ubayd's K. al-Tuhur is Muhammad b. Yahya b. Sulayman al-Marwazi, «قال محمد صلى الله عليه وآله» of Matla' al-Sabahatayn, «أحمد» among the Six in two takhrij books, «عن شريح / حماد / عطاء» closing a chain of Ibn Abi Shayba's Musannaf, the author opening his own chains in three books; unsure: «أحمد عن السراد» of al-Wafi, «مسلم» opening a chain of Bihar, «ابن نما» of the maqtal citations). On the identify-39 table: about 3,800 open places settled, 460 labelled suggestions.
- **After the rebuild at identify 40** (2026-11-26): the table went from 685,314 undecided places to 264,419 (the author place 363,580 → 5,520; narrators 321,734 → 258,899), exact 1,531,742 → 1,924,784, the middle level 1,776,901 → 1,817,329. What is left is a long tail: 107k written names for 229k places, 57k of them in names that occur once or twice. Read from it the same day: (1) *old spellings* (`names.modern`, in `written_key`, `title_key` and `identity.match`): «إسحق», «الحرث», «عبد الرحمان», «القسم», «داوود», «يحي», «اسمعيل», «ابوبكر», a hamza the print split off («عطا ء») are read as the databases write them (about 1,800 undecided places and 370 suggestions had such a word; a hand name keyed in the old spelling holds for the modern one); (2) *a place the rules never read* (`identity.is_place`): «وقال رسول الله», «فقال أبو عبد الله» were dropped as wording because of the first word although a name is left after it — they are places now (the Prophet, the Imam by the usual rules), and a word the lists drop when alone stays a place in a book where a hand name or place rule reads it («العالم» of Fiqh al-Rida, «الحبري»); the other such words («الله», a cut «أبو», «عليهم»: 3,800 rows that were counted as undecided names) are `frag` with rule `not_a_name` in the table; (3) *the name a person is known by* (`identity._lead_forms`): the unique word-for-word fit of `clear_lead` also reads the KG's «المشهور» name («محمد بن الحسن الأزدي» for «محمد بن الحسن بن تسنيم») and the name closed by its nisba (on the KG's own tagged names of two to five words, weighted by use: right in 212 of 218 places that only this reads, 97.2%, against 97.5% for the fit on the name alone there); (4) three narrators no database holds became wiki persons (`icm/data/wiki_narrators.json`, made by `narwiki authors --yes` with ids that come from their keys: «محمد بن جميل» and «جعفر» al-Nayrusi of the Amali of Ahmad b. 'Isa, «محمد» b. Sufyan al-Saffar who transmits K. al-Jihad; about 650 places) and 36 more hand rules and names from the largest groups (the author opening his own chains, shaykhs a book names by kunya, the Six in a third takhrij book, «الخوارزمي», «الحضيني», «المراغي», al-Murshid billah under his titles), the unsure ones as suggestions.
- **The open names as lists for an expert** (`python -m icm build open-names`, `icm/build/open_names.py`; run after `chain-narrators`): `open_names_for_expert.csv` (+ `open_names_top2000.csv`, `open_bare_names.csv`, `open_no_candidate_names.csv`) in `external/icm`: per written name the group, places, candidates with what the databases say of each, its books and authors, the names usually before and after it, and two examples with the book, author, volume / page / chapter, the whole chain as read, the isnad and the whole hadith.
- **Book authors by hand** (`data/author_overrides.json`, `data/author_aliases.json`, 2026-11-26): the author place (collector) was the largest group of open rows of v02's table: 363,580 undecided + 39,122 suggested, 535 catalogue spellings. 154 spellings whose person Noor or the KG holds were linked by hand (name read against the person's, death year where the database has one): 105,552 places (al-Tirmidhi, al-Bayhaqi, Abu Nu'aym, Malik, al-'Ayyashi, Ali b. Ibrahim, Ibn Shahrashub, al-Murshid billah …). An author the catalogue gives no death year is linked only this way (key «<author>|», `authors.lookup` reads it). The other 297k places are authors no database holds (al-Majlisi 68k, Hashim al-Bahrani 37k, al-Fayd 34k, al-Nuri 25k, al-Hurr al-'Amili 24k …; list in `external/icm/authors_missing.csv`): persons for them are made by `python -m narwiki authors --yes` (a wiki write). `author_aliases.json` joins spellings that are one author although the name + year rules do not (Arabic and Persian forms, 1110 / 1111): the link one spelling has holds for the others (`build.authors.spread_aliases`), and the wiki plan makes one person per group (418 → 399 persons). A second pass the same day read every author planned for the narrator wiki against the databases before any person was made (the plan's own check asks that one person's name hold every word of a spelling, so «أبو داود الطيالسي», «ابن قولويه», «القاضي عياض» catalogued under 282, «الخطابي» under 354 all passed as unknown): 217 more spellings linked, 42 marked `"absent": true` (read by hand: no database holds him; his suggestions are dropped and the wiki makes his person even when a database person carries the same words: «عبد الله بن نور الله البحراني», Ibn Kathir, Ibn Abi al-Hadid), 2 marked `"over": true` (the name + year check had taken another man: «المزي» d. 742 was Muhammad b. Abd al-Rahman al-Mizzi d. 741, «الخرائطي» another Muhammad b. Ja'far al-Samarri who died the same year). `build.authors.hand_link` applies them. A group of `author_aliases.json` may give the author's year (`death`: al-Amir al-San'ani catalogued under 211) and may hold a spelling the catalogue gives no year («شعیری، محمد بن محمد|»), which then shares the group's link or wiki person; the table lists such a spelling. After it: 1,132 of 1,178 spellings linked (774 to Noor or the KG, 358 to 272 wiki persons); of the 297k open author places 285k are a wiki person's, 5.8k a database person's, 6.1k stay open (Imams and works attributed to them, groups of authors, an editor, a few authors with no year: `external/icm/authors_missing.csv`).
- **What a book says about its own names** (`icm/data/book_rules.json`, `identity._book_rules`, identify 33): al-Kulayni's rule, quoted in al-Allama al-Hilli's Khulasa (closing benefit 3): «whenever I say in my book: a group of our companions from Ahmad b. Muhammad b. Isa — it is Muhammad b. Yahya al-Attar, Ali b. Musa al-Kumandani, Dawud b. Kura, Ahmad b. Idris, Ali b. Ibrahim»; the same for al-Barqi (4 names) and Sahl b. Ziyad (4). An unnamed «عدة من أصحابنا» before one of the three, as the first place of a chain or after al-Kulayni (the Tahdhib), is that group: `e["group"]`, table rule `group:kafi_adda`, `cand` = the members' ids. ~25k of the 26.6k «عدة» places of v02. The Khulasa's other rule (after Sa'd b. Abdullah, «أبو جعفر» is Ahmad b. Muhammad b. Isa) agrees with v02's settled places in 222 of 225.
- **The 1,000 most frequent open names, read by agents** (identify 34): ten agents read 100 names each (candidates and three example chains per name) and decided *person* (a database id, optionally for some books only: «القمي» in one book is its cited author, in another not), *wording* (no narrator; optionally for some books only) or skip (the default for bare first names, kunyas and nisbas many people carry). Every person id was checked against its label, and against v02's settled places with the same name (a decision the settled places contradict was dropped: «ابو بكره» in the Sharh Ma'ani al-Athar is Bakkar b. Qutayba, «الترمذي» was split). Result in `data/manual_names.json` (`names` and `wording`): 168 more persons, 152 wording names. Names with no person in either database (Ibn Abi al-Hadid, al-Amidi, Ibn Abi Jumhur, al-Hakim al-Tirmidhi …) stay open: they need wiki persons.
- **v02's narrator table** (`python -m icm build chain-narrators`, `icm/build/chain_narrators.py`): table `chain_narrator` in v02's `hadith.sqlite`, one row per place of every isnad (736k hadiths, 4.5M places): `tier` exact / auto / suggested / none / anon / frag, `pid`, `rule`, the best candidate of an undecided place (`cand`, `cand_tier`). *suggested* is never a sure link: a suggestion (`sugg`) or the name matching's clear best candidate (`default`, `derived`). Hours; resumable per slice.
- **The author naming himself** (`identity._author_again`, `author_again`): in the Amali al-Saduq the isnad opens «حدثنا الشيخ الفقيه أبو جعفر محمد بن علي بن الحسين بن موسى بن بابويه القمي رحمه الله قال حدثنا أبي»; Noor keeps those words in the term of the next slot, so the place has no person. When the first place after a collector the databases know is written with the collector's first word (after titles and the kunya) and holds the other words of his name in order (at least three), it is the collector (middle level, `src=author`); a son who carries the father's name after his own («محمد بن عبد الله بن جعفر الحميري» for «عبد الله بن جعفر الحميري») does not match. In Noor's terms the pattern is found for 3 authors (Saduq, Kulayni, Ibn Qulawayh), all right; the one other author with the name inside is the son and is rejected by the first-word test (a small sample; the link waits for the user's approval). The graph drops the repeated person.
- **Shortened names from the same hadith** (`identity._fuzzy_twins`, `twin_fuzzy`): the Wafi's «علي عن أبيه و محمد عن أحمد و العدة عن سهل» against the Kafi's chains that the project holds with ids and the Noor / KG isnads of the same-text hadiths (`_twin_rows`: the v02 consensus sets, and `twins.sqlite`, a preprocess, `python -m icm build twins`, which finds for every hadith of both corpora the others whose first nine normalised words are the same and which carry ids; 1,033,198 pairs for 384,074 hadiths, 23 MB, a minute). A word that begins very many names («ابو», «عبد») or a relative («ابيه») is never taken loosely. Measured on the twins the preprocess found, with names cut to the first word: Noor 98.05% of 512 places, KG 98.0% of 554. The two are put in order (longest common subsequence); a pair matches when the written names are the same, or the other chain's person is one of the place's own candidates; a loose match counts only next to another match. Measured with every written name cut to its first word (600 hadiths, twice): 98.1% and 98.7% of 1,155 places; a loose match alone is right in 62% (so it is not used).
- **Text after an Imam** (`identity._without_wording`, `matn_open` in `sanad_terms.json`): after an Imam's name a place whose phrase is «قال / وقال / فقال» and whose words begin with one that opens a hadith's text («ان ابلیس…», «ما بعث الله…»), or that begins with «وقال», is the text, not a narrator (several Imams in a row are still narrators). A leading «الحدیث» (the commentator's word, `lead_words`) is cut from a name.
- **Author by words** (`Source.contained`, `authors.words_link`, `author_words`): every word of the author's name is in one person's name, in any order (two words at least), his death year is within three of the book's or not recorded, and no other person of that database fits: a suggestion (94.7% with the years ignored). 68 authors, 274 books; Ibn Qutayba `noor:35983`, Abu al-Faraj `noor:23905`, Muslim `noor:9129`.
- **Author by prefix and year** (`Source.prefix_death`, `by: prefix+death`): the author's whole name (two words at least) begins one person's name, the death year is within one of the book's, and no other person of that database fits (no rare word is asked: «أحمد بن عيسى» d. 247 is `kg:34794`). Four more authors; on the 167 name+death links of one database it gives the same person every time.
- **Book authors the databases do not hold** (`python3 -m narwiki authors [--yes]`, `narwiki/authors.py`): the catalogue's authors that Noor and the KG do not know (late scholars: Fayd Kashani d. 1091, al-Majlisi, al-Hurr al-Amili…) are made persons of the narrator wiki, source `books` (a new source: OpenITI gives names and years only), with name, other spellings (same death year, one name inside the other), death year and the first titles; ext `author:<spelling key>`. Authors a database may hold (a person with the same words and no death year or within 3 years) are left out for a person to link. `author_wiki.json` next to `authors.json` links each spelling to `wiki:<token>`; `authors.lookup` reads it, so the collector is exact. Idempotent. Not a person, so never made: several authors of one volume (« / »), a group («مجموعة مؤلفين», «جمعى از نويسندگان»), an unknown author, an editor («تحقيق …»). The person's wiki token comes from his spellings (`token_of`), so the laptop's wiki (where v02's table is built) and the server's give him the same id: on a deploy ship `authors.json`, then run the command on the server (it writes `author_wiki.json` there). Run on the laptop on 2026-11-26: 272 persons (backup `narwiki-data/wiki.pre-authors-20261126.sqlite`).
- **Author by name only** (`build/authors.py` `Source.by_name`, `authors.name_link`, `author_name`): when no person agrees with a book's author in name *and* death year, one whose name begins with the author's full name (≥3 words; the last, a nisba, may come later) and who has no death year of his own is a suggestion. Measured on the authors name+death links, with the death years ignored: the same person in 110 of 110 cases where it gives one (it gives one for 110 of 389).
- **Pointers back** (`identity._without_backref`): «وبه قال: حدثنا …», «وبهذا الإسناد», «وعنه» as the first words of an isnad (3% of the
  hadiths of a 80 000 sample) mean «the isnad of the hadith before»; the place is removed (its number stays unused) and the chain gets
  the flag `gap:…`.
- **Reported narrators** (`identity._split_reported`, `rep`): «قرأت على أحمد بن قاسم أن قاسم بن اصبغ حدثهم» — the parser keeps «A أن B» as one
  place; when the word after it (in the text) is an isnad verb (حدثهم، حدثه، أخبره، أخبرهم، حدثنا …) it is two places in a row, B the next
  narrator (id `500 + 8·i + 7`, phrase «ان»). A story («أن عمر سأل النبي», «أن رسول الله») is left as it is; the words after «أن» are
  accusative («ابا» → «ابو», «مالكا» → «مالك»). Measured on 80 000 Rezwan/v02 isnads: 894 places (≈0.2% of places) split.
- **Written forms as candidates** (`names.persons_written`): «الثوري», «الشيباني» are nobody's *name* but isnads write them for one
  person; they are `low` candidates (never a default) when the name matching found nothing close.
- **`father_of_prev`** (middle level): «عن أبيه» after a narrator we know (exact, or an automatic link) is the person whose first name
  is the father's in the narrator's name («محمد بن **يعقوب** بن …») and who is most often *his teacher* in the databases' chains
  (`adjacency`, `kg_adjacency`; a son narrates from his father, and the narrator's own son has the same names); three times the
  runner-up's hadiths. Leave-book-out on Noor's «ابيه» slots (`evaluate.neighbours`): **99.8% right on 93%** of them (counting either
  side as a neighbour: 99.6% on 86%). An Imam's father comes from the table of Imams. «عن جده» after «عن أبيه» is the same rule from the father. A lead of any size (≥2 pairs) is only a suggestion (97.6%).
- **`name_major_adj`** (middle level): a name one person has ≥99% of ≥20 hadiths of, *and* in every group of books that has it often
  (`names.sqlite` tier `namem`; «الشيخ», Mufid or Tusi by author, is not), is that person when he stands next to a known neighbour
  in ≥3 hadiths: 98.0% (Noor) / 99.1% (KG), leave-book-out, on ≈1% of places. Without a neighbour, `name_major` alone is 96% (Noor and KG, 2.5% / 1.9% of places): a suggestion.
- **The suggestion tier** (`e["sugg"]`, tier `sugg`, step-4 group «پیشنهادها»): below the middle level. It is **used nowhere until
  the user approves it** (resolve ignores it; an approval writes `approved[place]` as for the middle level, but, since the tree then
  changes, `approved_pins` puts every such approval into the graph's key). Rules and measured precision: `father_of_prev` with a weak
  lead 97.6%; `name_major` 96%; `adj` (an ambiguous name: candidates ranked by (pairs with the neighbours + 1) × how often the name is
  written for them, twenty times ahead) 82% Noor / 95% KG; `adj_one` (both neighbours known and only one candidate was ever next to
  them, ≥3 hadiths) 99% Noor / 96% KG. The UI marks a row's precision; «accept all» takes only those ≥93%.

All figures: `python3 -c "from icm import evaluate; print(evaluate.neighbours('noor'), evaluate.neighbours('kg'))"` (leave-book-out, one fold of
three held out; person ids that two databases give one person count as errors, so they are lower bounds). `evaluate.names_twins` reports
the same rules end to end against twin-derived persons, the suggestions as `sugg:<rule>`.

## The HTML viewer


`outputs/sitta_viz.html` is a standalone page in Persian, right-to-left (no build
step, no network except the webfonts), built from the run's own outputs. The
whole pipeline is `sh scripts/run_all.sh`:

```
python3 scripts/export_viz.py 150   # posterior edge probabilities, MAP graph,
                                    # ancestral states, source posteriors → outputs/viz_bundle.json
python3 scripts/make_html.py        # → outputs/sitta_viz.html (+ .fragment.html, no <head>)
```

`export_viz.py` is family-agnostic: point it at another `diagram_graph.json`
and set `VIZ_TITLE` / `VIZ_HEADING` to get the same viewer for another family.

It is the results of step 6 of the wizard on a page of their own: `make_html.render` inlines `viewer.css`,
`tree.css`, `results.css` and `tree.js`, `results.js`, `viewer.js`; the wizard serves the same page for a run at
`/icm/api/project/<pid>/runs/<run>/viewer`, with the texts' clause marks, the variant units and how each name was
resolved (`page_context`). The sub-tabs are those of step 6 above. Panels whose numbers the bundle lacks (per-line
results, sensitivity, the permutation test, the recovery test) say so; the sitta bundle has them.

## The narrator wiki (`narwiki/`)

A wiki-like narrator (rijal) database at `https://ebadollah.ir/narrator/`: one page per narrator with both source
databases side by side, editing with full history, merge and split, a review queue, and merge suggestions. Persian,
right to left, built like the ICM wizard (FastAPI router + one static page, no build step).

**Model.** A *person* (`person`, numbered in the wiki) carries any number of external ids, stored generically as
`(kind, ext_id)` rows (`person_ext`): `noor` = Noor RaviId (`narrators.sqlite` `ravi`), `kg` = Hadith Knowledge Graph
rawi (`kg.sqlite` `rawis`), `dirayah` = Dirayat al-Noor 3 narrator (`external/dirayah.sqlite`), `wiki` = persons
created in the wiki (also the stable "anchor" of split-off persons). A further database (e.g. a real Rezwan narrator
export) is just another kind. Ids of different kinds share a person only when certain or accepted by a user. Every value is a `person_field` row
(name, alias, kunya, laqab, nisba, mazhab, grade, rank, tabaqa, death_lo/hi, birth, places, note) with its provenance:
`source` (`noor`, `noor/<rijal book of the fact>`, `kg`, `user`), the external id it came from, and the revision that
wrote it. Values are never deleted, only retired.

**Edits.** Open like ICM today: `NARWIKI_OPEN` (default `1`) makes every visitor an admin (anonymous = `guest`);
`NARWIKI_OPEN=0` requires a login for writes and an admin for reviews/reverts. Every write (add, edit, merge, split,
revert) applies at once and records a `revision` with the affected persons before and after, `review_status =
unreviewed`. The queue page (`/narrator/queue`) is the review: approve, reject, or reject and revert. Edits revert value
by value; merges and splits revert only while no later revision touched those persons. A merge marks the absorbed
person `merged` (`merged_into`; its ids and values move, old links follow); accepting a suggestion is a merge.

**Seeding and suggestions (laptop).**

```
python3 -m narwiki seed            # NARWIKI_DB (default ../narwiki-data/wiki.sqlite, outside the repo); --force rebuilds
python3 -m narwiki similar         # merge suggestions; re-run any time (replaces only still-proposed ones of its kinds)
python3 -m narwiki dirayah         # add Dirayat al-Noor 3: certain links joined, the rest link_dirayah suggestions
python3 -m narwiki stats
python3 -m narwiki export-revisions -o revs.json      # the edits made after seeding (+ decided suggestions)
python3 -m narwiki import-revisions revs.json         # replay them onto a re-seeded database (persons found by ext id)
python3 -m narwiki serve --port 8098                  # = uvicorn narwiki.devserver:app (NARWIKI_DEV_USER=alice for a name)
```

`dirayah` (after `python3 -m narrators dirayah`) puts each Dirayah narrator with a certain link (`person_link.tier`,
shared isnad places, verified against CRCIS's evaluation; "Dirayat al-Noor 3" above) on its Noor narrator's person —
2,981, 53 of them under another id (`noor:4305` + `dirayah:3462`) — with Dirayah's values (school, grade, class,
summaries, the eight books' evaluations, biography pages; `source = 'dirayah'`); the other 4,909 are persons of their
own, and the 2,479 weaker pairs `link_dirayah` suggestions with their evidence. Re-running adds only new ids.
Result 2026-10-15: 62,848 persons (dirayah+noor 2,981, noor 5,139, dirayah 4,909, kg 49,819), 90.8 MB.

`seed` makes one person per Noor narrator (8,120) and per non-stub KG narrator (49,819) with their fields (Noor death
dates and cities from `narrators.facts.resolve`, without the Imam-period estimate), one approved `seed` revision each,
and turns the `link` rows of `narrators/link_sunni.py` (target kg, confidence high/medium) into `link_kg` suggestions —
not merges. KG stubs are created on demand (`store.ensure_ext`). `similar` adds `name_chrono` (Noor ↔ KG: a port of
`link_kg`: name coverage over the KG narrators sharing the two rarest name tokens, with the father/son guards of
`match_narrators` and `identity._cov`; chronology +0.15/0/−0.4 at 30/70 years; +0.35 per Noor teacher/student whose
KG candidates are adjacent in the KG chains, at most 3; Imāmī narrators need one such context hit) and `noor_dup` /
`kg_dup` (same normalised name, or same name tokens with the same own and father's name; deaths within 5 years or both
undated; KG undated pairs need a shared teacher or student; name groups above 8 skipped). Seed takes ~5 s, similar
~12 s; the database is ~80 MB. Every suggestion stores its evidence (JSON), which the suggestions page explains.

**Pages** (`/narrator` + `/`, `/p/<id>`, `/p/<id>/edit`, `/p/<id>/split`, `/p/<id>/history`, `/merge?a=&b=`,
`/queue`, `/suggestions`, `/new`), each with a «توضیحات» block that explains the page, its data and what each action
changes. The person page shows the values with provenance, the `icm.narrator_info.card` of every Noor and KG id in two
columns, linked rijal entries, teachers and students mapped to wiki persons, suggestions with evidence, ICM projects
(`<ICM_CACHE_DIR>/narrator_index.json`, written by ICM: `{"noor:12": [{"pid", "title", "status"}]}`) and the hadith
occurrences read live (paged) from `narrators.sqlite slot` (links to `/h/i/<800000000 + id>`) and `kg.sqlite
sanad_rawis`; they are not copied into the wiki database. A third list, «پیشنهاد hadith.ai», shows the hadith.ai
mentions suggested for the person's Noor ids (`hadithai.sqlite` `mention.sugg_ravi`, see "Narrator mentions" above),
each with its record's tagged chain, marked as suggestions; the mentions Noor's own slots confirm are only counted
(they are the Noor occurrences already listed). hadith.ai creates no persons and no merges: it has no identities.
`/api/person/<id>/export.html` downloads a self-contained page (inline CSS, JS and data; the first 100 occurrences per
source).

A **version selector** in the header (all pages; options from `/api/versions`) puts the wiki in *version mode*: the choice lives in
the URL (`?version=v1m`, kept by every in-app link; no parameter = classic mode, unchanged) and is remembered in `localStorage`
only as an offer to continue. A banner names the version. In version mode `/suggestions` lists `/api/version/<name>/suggestions`
(status filter with counts, state chip with rule or conflict reason, «ادغام در این نسخه» / «ردکردن در این نسخه» / «بازگرداندن تصمیم»
with a note and the resulting group; `raw` is read-only), the person page gains a «گروه در نسخه‌ی …» block with the group's members
and the manual decisions touching it (each clearable), and `/merge` adds «ادغام فقط در این نسخه» (the wiki-level merge itself stays
unchanged and not version-specific).

**API** (`narwiki/api.py`, `make_router(get_user, prefix="/narrator")`): reads `/api/me`, `/api/stats`,
`/api/search?q=&kind=noor|kg|both|noor_only|kg_only|wiki&dated=1|0&sugg=1`, `/api/person/<id>` (+ `/hadiths?src=noor|kg|hadithai`,
`/history`, `/projects`, `/export.html`), `/api/by-ext/<kind>/<id>`, `/api/merge/preview?a=&b=`, `/api/queue`,
`/api/revision/<id>`, `/api/suggestions`; writes (header `X-NARWIKI: 1`) `POST /api/person`, `/api/person/<id>`,
`/api/merge`, `/api/person/<id>/split`, `/api/revision/<id>/revert`, `/api/revision/<id>/review`,
`/api/suggestion/<id>`, `/api/by-ext/<kind>/<id>` (create a KG stub's person). Per-version decisions (below): reads
`/api/versions`, `/api/version/<name>/suggestions?kind=&status=proposed|merged|rejected|all`, `/api/version/<name>/group?id=<kind:id>`,
`/api/person/<id>?version=<name>` (adds `version_group`); write `POST /api/version/<name>/decide` `{a, b, decision: accept|reject|clear, note}`. The web app never creates the database:
until it is installed every API call answers 503.

**ICM side.** `narwiki.lookup` (standard library only) is what ICM imports: `available()` and
`persons_for(["noor:12", "kg:5"]) -> {"noor:12": {"person_id", "name", "also": [other ids]}}` (read-only, follows
merges, `{}` on any error). Wiki merges reach a project through a *narrator database version* (below), built from the wiki and chosen on step 2; the live wiki itself is only consulted for suggestions.

### Narrator database versions

ICM does not read the live wiki to decide which ids are one person: a project uses a **version**, a read-only SQLite
snapshot built from the wiki by a policy file. `raw` (built in, no file) merges nothing. A version is the unit that
changes when merge rules change; the project records which one it used.

**Policy** (`narwiki/policies/<name>.json`; unknown keys are refused). The real `v1m`:

```
{"name": "v1m", "label_fa": "نسخه‌ی ۱ ادغام‌شده", "description_fa": "...",
 "wiki_merges": "all",                              // all | approved | none: the merges already made in the wiki
 "noor_kg": {"kinds": ["link_kg", "name_chrono"],   // suggestion kinds that may join a Noor and a KG id
             "confidence": ["high"], "min_ctx": 1,  // evidence: confidence, shared isnad neighbours
             "max_death_gap": 10, "require_dated_or_ctx2": true, "matching": "one_to_one"},
 "dup": {"kinds": ["noor_dup", "kg_dup"], "require_same_name_key": true,
         "max_death_gap": 5, "min_shared_if_undated": 2},          // duplicates of one person in one database
 "dirayah": {"suggested_same_id_and_name": true, "max_name_conflict": false}}   // Dirayat al-Noor 3
```

**Builder rules** (`narwiki/version.py`). It starts from the wiki's persons (seed rows, the 2,981 certain Noor–Dirayah
joins, wiki merges per `wiki_merges`; with `approved`, a merge not yet reviewed is un-applied; dismissed suggestions never
merge). Then it takes the policy's `merge_suggestion` rows whose evidence passes the thresholds, duplicates first and
cross-source pairs after, each in score order, and accepts an edge only if the two groups share no source kind
(one-to-one: a group holding a KG id refuses a second KG claim, likewise Noor and Dirayah). Refused pairs and pairs
below threshold go to the `conflict` table with the reason. Dirayah ids with the same number and a matching name are
joined as `dirayah_same_id`. Each group's canonical id is `noor:<min>`, else `kg:<min>` (what ICM calls the person).
Tables: `meta` (name, label, description, built, wiki_state, counts, eval, policy), `person`, `ext`, `edge` (with
evidence), `conflict`. `eval` is measured when the file is built: rule counts, conflicts by reason, the Noor–KG
death-year agreement and the Dirayah verification.

#### Manual decisions per version

A version is a *living* file: the user's accept / reject decisions on pairs of external ids ("noor:12", "kg:5") are stored per
version in the wiki database (`version_decision`, one current row per version and pair; older rows are `retired`), and
the version file is rebuilt after every decision (under a second; `POST /api/version/<name>/decide`, serialised by a file lock
`<versions dir>/.lock`; if the rebuild fails the decision is rolled back and the old file stays). The rebuild changes the file's
`wiki_state`, so ICM projects using it recompute from step 4 on their next advance. The wiki's own person merges
(`/api/merge`) are a separate thing and unchanged. The versions directory is `NARWIKI_VERSIONS_DIR` (default: ICM's `narrators_versions`).

Decisions apply after the policy rules: a **reject** removes the pair's candidate edge (conflict `manual_reject`; the
runner-up claims may then win); if the ids stay together by another route that is recorded as `manual_reject_transitive`
(chains are not broken), and a pair the wiki itself has joined (certain Dirayah join, wiki merge per `wiki_merges`) stays
joined, recorded as `manual_reject_ignored` (the response carries a `warning`). An **accept** is a forced edge (rule `manual`, score 1)
applied before the one-to-one matching, so clashing rule edges lose (`one_to_one`); if the two groups already hold different
ids of one kind the merge still happens and the edge evidence is `{"forced": true, "kind_clash": ["kg"]}`. Accepts naming an id
unknown to the wiki are recorded as conflict `manual_unknown_id`. `counts_json` gains `manual`, `manual_accept`, `manual_reject`.
`raw` and a version without a policy file are not editable.

**Measured, `v1m`** (laptop wiki): 2,981 certain Dirayah joins, 636 Noor–KG merges, 156 KG duplicates, 2,261 Dirayah
same-id-and-name joins (59,795 groups for 65,829 external ids; 782 persons hold at least two Noor/KG ids). Of the 636 Noor–KG pairs 155 have
death years in both databases, and 149 of them agree within 3 years (152 within 10). Four candidate pairs were lost to the
one-to-one rule; 1,664 more fall below the thresholds.

```
python3 -m narwiki version build v1m [--db WIKI] [--out DIR]   # writes <DIR>/v1m.sqlite (default external/icm/narrators_versions/), evaluates it
python3 -m narwiki version list [--out DIR]                    # the meta of each built version
python3 -m narwiki version eval FILE                           # recompute the precision figures
```

Merges inside a version are fixed in its file; changing a rule means editing the policy and rebuilding (a rebuilt file has a
new `wiki_state`, so projects recompute). ICM reads versions through `icm/narrator_versions.py`
(`available()`, `get(name)`, `default_name()`; `Version.canon/members/edges/key`). Tests: `tests/test_narwiki_version.py`.

**Deploy** (`deploy/`; the package is in the same `~/ebadollah/icm` checkout, so `git pull --ff-only` deploys code):

1. laptop: `seed` + `similar`, then `deploy/sync-narwiki-db.sh` (preview) and `--yes`: a `VACUUM INTO` standalone copy
   goes to `~/ebadollah/user/narwiki/wiki.sqlite` (`user/` is never deployed over); it refuses when the server already has
   one (`--force` replaces it and loses the site's edits — export them first).
2. server, once: `bash ~/ebadollah/icm/deploy/install_narwiki.sh`: copies `deploy/narwiki_routes.py` to `web/`, adds the
   guarded include after the ICM block of `web/app.py` (import test, rollback), `location /narrator` after every
   `location /icm` in the nginx conf (`nginx -t`, reload or restore), checks no existing route starts with `/narrator`,
   restarts `ebadollah-web` and calls `/narrator/api/me`. Idempotent.
3. backups (suggested crontab on the server; the live database exists only there once people edit it):
   `0 3 * * * sqlite3 ~/ebadollah/user/narwiki/wiki.sqlite ".backup ~/ebadollah/user/narwiki/backup-$(date +\%u).sqlite"`
   and `cd ~/ebadollah/icm && NARWIKI_DB=~/ebadollah/user/narwiki/wiki.sqlite ~/.venv-ebad/bin/python -m narwiki export-revisions -o ~/ebadollah/user/narwiki/revisions.json`.

Tests: `python3 -m pytest tests/test_narwiki_store.py -q` (store transitions on a temporary database; the API part
needs fastapi + httpx).
