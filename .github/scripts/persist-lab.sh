#!/usr/bin/env bash
# A separate index preserves the source revision that passed this job's tests.
set -euo pipefail
git config user.name 'market-evolution-lab'
git config user.email 'market-evolution-lab@users.noreply.github.com'
task_temp=$(mktemp -d)
export GIT_INDEX_FILE="$task_temp/index"
trap 'rm -f "$task_temp/index" "$task_temp/remote.json"; rmdir "$task_temp"' EXIT
for attempt in 1 2 3; do
  git fetch origin main
  git show origin/main:lab-v3/data/ledger-parts/manifest.json > "$task_temp/remote.json"
  (cd lab-v3 && python -m mel.publication "$task_temp/remote.json")
  git read-tree origin/main
  git add lab-v3/data lab-v3/reports lab-v3/DELIVERY.md
  publication_tree=$(git write-tree)
  if git diff --quiet "$publication_tree" 'origin/main^{tree}'; then exit 0; fi
  publication_commit=$(git commit-tree "$publication_tree" -p origin/main -m "lab-v3: persist ${LAB_PHASE:-final} official snapshots and immutable research records")
  if git push origin "$publication_commit:refs/heads/main"; then exit 0; fi
done
echo 'Publication lease changed repeatedly; canonical ledger was not force-pushed.' >&2
exit 1
