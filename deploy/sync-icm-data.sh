#!/usr/bin/env bash
# Upload the ICM data files (narrator database, KG extract, term frequencies, Noor relations, hadith.ai segments, and the
# narrator-database versions directory narrators_versions/) to the server.
# They are databases, so deploy.sh never ships them. Resumable (rsync --partial --inplace).
#
#   ./deploy/sync-icm-data.sh          # preview
#   ./deploy/sync-icm-data.sh --yes    # upload
#
# Source: analysis/external/icm/ of the quran-hadith-studies/icm checkout; build it with
#   python3 -m icm build all          (kg.sqlite, termdf.sqlite, noor_relations.sqlite, books_meta.json, hadithai.sqlite)
#   python3 -m icm build roots (conda env dev3: camel-tools) then  build lex      (lex.sqlite: words, roots, sanad, books of both corpora)
#   python3 -m icm build vec --model BAAI/bge-m3    (vec/: the semantic index; hours on a GPU; needs torch)
#   python3 -m narwiki version build v1m   (narrators_versions/v1m.sqlite; the server may build its own, see README)
#   python3 -m icm build corpus-ctx        (corpus_ctx.sqlite: a name beside the same settled neighbours over v02's table; needs the chain_narrator table; ship it BEFORE the code too)
#   python3 -m icm build names             (names.sqlite: written names -> persons, the middle level of step «راویان»; ship it BEFORE the code, or every
#                                           project recomputes identify twice)
#   python3 -m narwiki names build         (name_patterns.sqlite: what the wiki's «نام‌ها در سندها» page reviews)
# narrators.sqlite there is a standalone copy:  VACUUM INTO 'external/icm/narrators.sqlite'  (no WAL files).
set -euo pipefail
HOST="${EBAD_DEPLOY_HOST:-ubuntu@132.145.99.75}"
DEST="${EBAD_DEPLOY_DEST:-ebadollah}"
# server still uses data/ until the cutover (ops/docs/CUTOVER.md, "flatten the data root")
SRC="${ICM_DATA_SRC:-$HOME/Downloads/hadith-project/analysis/external/icm}"
FILES=(narrators.sqlite kg.sqlite noor_relations.sqlite termdf.sqlite books_meta.json hadithai.sqlite lex.sqlite)
for f in "${FILES[@]}"; do [ -f "$SRC/$f" ] || { echo "missing $SRC/$f" >&2; exit 2; }; done
FLAGS=(-ah --partial --inplace --progress)
[ "${1:-}" = "--yes" ] || FLAGS+=(--dry-run)
ssh -o BatchMode=yes "$HOST" "mkdir -p ~/$DEST/data/icm"
cd "$SRC" && rsync "${FLAGS[@]}" "${FILES[@]}" "$HOST:$DEST/data/icm/"
if [ -d "$SRC/narrators_versions" ]; then
  rsync "${FLAGS[@]}" narrators_versions "$HOST:$DEST/data/icm/"
else
  echo "==> no $SRC/narrators_versions/ (build one with: python3 -m narwiki version build v1m); ICM on the server uses raw until it has a version file"
fi
# the written-names model (identity.auto_links) and the wiki's review queue; names_wiki.sqlite is written ON the server by the wiki's «انتشار», never shipped
# the book authors' table (python3 -m icm build authors): who a collector is; it is in the identify key, so ship it BEFORE the code too
# author_wiki.json (authors no database holds, as wiki persons) is NOT shipped: after authors.json is on the server run `python3 -m narwiki authors --yes`
# there; it makes the same persons with the same wiki ids in the server's wiki and writes the file next to authors.json
# twins.sqlite (python3 -m icm build twins, ~1 min): per hadith the same-text hadiths that carry ids (twin_fuzzy); in the identify key, so ship it BEFORE the code
for f in authors.json twins.sqlite names.sqlite corpus_ctx.sqlite name_patterns.sqlite; do
  if [ -f "$SRC/$f" ]; then rsync "${FLAGS[@]}" "$f" "$HOST:$DEST/data/icm/"; else echo "==> no $SRC/$f (python3 -m icm build names / python3 -m narwiki names build): step «راویان» then finds no automatic links by written names"; fi
done
# the semantic index (python3 -m icm build vec): vectors, lists and the model's weights; not the chunk texts or raw vectors it is built from
if [ -d "$SRC/vec" ]; then
  rsync "${FLAGS[@]}" vec "$HOST:$DEST/data/icm/"
else
  echo "==> no $SRC/vec/ (python3 -m icm build vec): the server searches by words and roots only"
fi
[ "${1:-}" = "--yes" ] || echo "==> preview only; re-run with --yes"
