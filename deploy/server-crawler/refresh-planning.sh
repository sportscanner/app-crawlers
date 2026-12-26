#!/usr/bin/env bash
# Rebuild the planning snapshots and publish whichever sports completed.
# Only for the server set up before deploy/crawl-host existed, whose timer still calls
# this path. Delete this folder once that server has been replaced.
set -uo pipefail
repo=sportscanner/app-crawlers
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT

.venv/bin/python -m sportscanner.insights.refresh_planning --output-dir "$out"
status=$?

shopt -s nullglob
files=("$out"/*.json.gz)
if ((${#files[@]})); then
  if ! gh release view planning-data -R "$repo" >/dev/null 2>&1; then
    gh release create planning-data -R "$repo" --title "Planning snapshots" \
      --notes "Daily PlanIt snapshots for /insights/planning. Assets are replaced by the crawl server." \
      --latest=false || exit 1
  fi
  gh release upload planning-data "${files[@]}" -R "$repo" --clobber || exit 1
fi
exit "$status"
