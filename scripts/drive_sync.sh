#!/usr/bin/env bash
# Copy data between Drive (gdrive:, rooted at the NHL_Data folder) and $NHL_DATA_DIR.
# Usage: drive_sync.sh pull | push | pull-study | push-results | pull-card | push-card. Only "rclone copy" is used, so nothing is ever deleted on Drive or here.
set -euo pipefail
: "${NHL_DATA_DIR:?NHL_DATA_DIR must be set}"
D="$NHL_DATA_DIR"

# Pull one Drive folder; a folder that does not exist yet (first run) is fine, any other error is not.
pull() { # <folder> <rclone filter args...>
  local dir="$1"; shift
  rc=0; rclone copy "gdrive:$dir" "$D/$dir" "$@" || rc=$?
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then exit "$rc"; fi # 3 = directory not found
}
# Push a local folder, skipping it if the run did not create it.
push() { # <folder> <rclone filter args...>
  local dir="$1"; shift
  if [ -d "$D/$dir" ]; then rclone copy "$D/$dir" "gdrive:$dir" "$@"; fi
}

case "${1:-}" in
  pull)
    pull raw --include sizes.json --include home_fixes.json --include "goalies_*.zip"
    pull work --include results.parquet
    ;;
  push)
    push work
    push reports
    push raw/nhl_api
    push raw --include sizes.json --include home_fixes.json --include "goalies_*.zip" # only these files: never all_teams.csv or incoming/
    ;;
  pull-study) # everything a study reads
    pull work
    pull raw/shots
    pull raw --include sizes.json --include results_history.parquet
    ;;
  push-results) # study outputs only
    push results
    push raw/shots # cached data these studies produce
    push raw --include results_history.parquet
    push work --include history_predictions.parquet --include holdout_predictions.parquet --include retune_predictions.parquet # Phase 3 files
    ;;
  pull-card) # everything the daily card reads (tables, logs, shots, results, check reports)
    pull work
    pull raw/shots
    pull raw --include results_history.parquet
    pull reports
    ;;
  push-card) # card outputs, the three logs, and the data the morning fetches refreshed
    push cards
    push work --include bet_log.parquet --include goalie_log.parquet --include odds_log.parquet
    push raw/dailyfaceoff
    push raw/shots
    push raw --include results_history.parquet
    ;;
  *) echo "usage: drive_sync.sh pull|push|pull-study|push-results|pull-card|push-card" >&2; exit 2 ;;
esac
