#!/usr/bin/env bash
# Run only after validation, in the manifest writer's fresh main checkout.
set -euo pipefail
git add -- versions-manifest.json 'versions-manifests/*.json'
if git diff --cached --quiet; then
    echo "Both manifest layers are current." >> "$GITHUB_STEP_SUMMARY"
    exit 0
fi
git diff --cached --check
base=$(git rev-parse HEAD)
git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit -s -m 'Reconcile Python release manifests [skip ci]' \
    -- versions-manifest.json 'versions-manifests/*.json'
log=$(mktemp)
trap 'rm -f "$log"' EXIT
if git push --porcelain origin HEAD:refs/heads/main 2>&1 | tee "$log"; then
    echo "Published manifest commit $(git rev-parse HEAD)." >> "$GITHUB_STEP_SUMMARY"
elif grep -Eiq 'GH006|GH013|protected branch|changes must be made through a pull request' "$log"; then
    # Restore this job's local commit as staged changes for create-pull-request.
    git reset --soft "$base"
    echo "fallback=true" >> "$GITHUB_OUTPUT"
    echo "Branch policy requires review. Proposing the validated files by PR." >> "$GITHUB_STEP_SUMMARY"
else
    echo "Manifest push failed. Refusing to overwrite remote changes." >&2
    exit 1
fi
