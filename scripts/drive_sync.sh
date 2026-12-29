#!/usr/bin/env bash
# Copy data between Drive (gdrive:, rooted at the NHL_Data folder) and $NHL_DATA_DIR.
# Usage: drive_sync.sh pull | push | pull-study | push-results | pull-card | push-card | pull-close | push-close | pull-watch | push-watch | pull-openers | push-openers. Only "rclone copy" is used, so nothing is ever deleted on Drive or here.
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
    pull raw/players
    pull raw/boxscores
    pull raw --include sizes.json --include results_history.parquet
    ;;
  push-results) # study outputs only
    push results
    push raw/shots # cached data these studies produce
    push raw/players
    push raw/boxscores
    push raw --include results_history.parquet
    push work --include history_predictions.parquet --include holdout_predictions.parquet --include retune_predictions.parquet # Phase 3 files
    ;;
  pull-card) # everything the morning card reads (tables, logs, check reports)
    pull work
    pull reports
    ;;
  push-card) # card outputs, the logs and the opening-line formula's saved downloads (D61)
    push cards
    push work --include bet_log.parquet --include nhl_cashouts.csv --include goalie_log.parquet --include odds_log.parquet --include totals_log.parquet --include opener_looks.parquet --include open_calls.txt --include line_history.parquet --include skater_minutes.parquet
    push raw/dailyfaceoff
    ;;
  pull-close) # the close snapshot reads only the odds log, so the snapshot is taken fast
    pull work --include odds_log.parquet
    ;;
  push-close)
    push work --include odds_log.parquet
    ;;
  pull-watch) # the goalie watch (D50) reads the tables and the bet and goalie logs
    pull work --include bet_log.parquet --include goalie_log.parquet --include team_games.parquet --include goalie_games.parquet
    ;;
  push-watch) # bet log (re-check notes, goalie at close, alerts sent) and the re-check card
    push work --include bet_log.parquet --include nhl_cashouts.csv
    push cards --include "recheck_*.md"
    ;;
  pull-openers) # the opening-price log (D59)
    pull work --include opener_log.parquet --include opener_looks.parquet --include team_games.parquet --include line_history.parquet --include skater_minutes.parquet
    ;;
  push-openers)
    push work --include opener_log.parquet --include line_history.parquet --include skater_minutes.parquet
    ;;
  *) echo "usage: drive_sync.sh pull|push|pull-study|push-results|pull-card|push-card|pull-close|push-close|pull-watch|push-watch|pull-openers|push-openers" >&2; exit 2 ;;
esac
