#!/usr/bin/env bash
# Build the submission zip: source code, infrastructure, scripts, tests, docs with their PDFs, and sample photos.
# Secrets (.env, .demo-password), virtualenvs, caches, cdk.out and spike build artifacts are never included.
set -euo pipefail
cd "$(dirname "$0")/.."

OUT=build/csci-e90-final-project-Al_Pacheco.zip
mkdir -p build
rm -f "$OUT"

# Tracked and untracked-but-not-ignored files, as git sees them (respects .gitignore), minus local-only extras.
git ls-files -co --exclude-standard -z \
  | grep -zv -E '^(build/|.*\.pdf$|\.claude/|\.superpowers/|.*\.DS_Store$)' \
  | xargs -0 zip -q "$OUT"

# Input data that lives outside the tracked tree, and the PDFs built by scripts/build_docs.py next to their markdown.
[ -d spikes/vision/samples ] && zip -q "$OUT" spikes/vision/samples/*.jpg
for f in docs/final-project-document_Al_Pacheco.pdf demo/demo-walkthrough.pdf demo/cheat-sheet.pdf demo/cheat-sheet-summary.pdf; do
  [ -f "$f" ] && zip -q "$OUT" "$f"
done

# Safety check: no secrets, no virtualenv, no credentials file of any kind.
if unzip -l "$OUT" | awk '{print $4}' | grep -E -q '(^|/)(\.env|\.demo-password|\.venv|cdk\.out|.*\.pem)(/|$)'; then
  echo "ERROR: the zip contains a file that must not be submitted" >&2
  unzip -l "$OUT" | grep -E '(\.env|\.demo-password|\.venv|cdk\.out|\.pem)' >&2
  exit 1
fi

echo "$OUT"
unzip -l "$OUT" | tail -1
