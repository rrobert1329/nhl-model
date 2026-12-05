"""Study: downloads MoneyPuck shot files for 2015-2024, slims them, checks goals against team_games, caches on Drive.
A season whose goals disagree for more than 1% of games writes nothing and the study exits 1.
Usage: python -m scripts.studies.fetch_shots --out <folder>
"""
import argparse
import sys
import tempfile
from pathlib import Path

import pandas as pd
import requests

from nhl import settings
from nhl.ingest.moneypuck import download
from nhl.ingest.shots import check_goal_counts, slim_shots
from scripts.studies import results_dir

SEASONS = range(2015, 2025)  # never 2025: it is the locked season
URL = "https://peter-tanner.com/moneypuck/downloads/shots_{season}.zip"


def run(out: str, get=requests.get) -> int:
    folder, lines, failed = results_dir(out), [], False
    shots_dir = settings.RAW_DIR / "shots"
    tg_path = settings.WORK_DIR / "team_games.parquet"
    if not tg_path.exists():
        (folder / "report.md").write_text(f"# Shot files\n\nFAILED: {tg_path} is missing, so goals cannot be checked.\n")
        return 1
    tg = pd.read_parquet(tg_path)
    for s in SEASONS:
        dest = shots_dir / f"shots_slim_{s}.parquet"
        if dest.exists():
            lines.append(f"- {s}: already saved, skipped.")
            continue
        try:
            with tempfile.TemporaryDirectory() as t:
                slim = slim_shots(download(URL.format(season=s), Path(t) / f"shots_{s}.zip", get=get))
            note = check_goal_counts(slim, tg, s)
            shots_dir.mkdir(parents=True, exist_ok=True)
            slim.to_parquet(dest)
            lines.append(f"- {s}: saved {len(slim):,} shots from {slim.game_id.nunique():,} games. Goal check passed: {note}.")
        except Exception as e:  # keep going so the other seasons still get saved
            failed = True
            lines.append(f"- {s}: FAILED, nothing written. {e}")
    head = "FAILED: at least one season did not pass." if failed else "All seasons saved or already present."
    (folder / "report.md").write_text("# Shot files\n\n" + head + "\n\n" + "\n".join(lines) + "\n\n"
        + "Goal check: a game counts as matching if the goals in the shot file equal MoneyPuck's team goals, either "
        "without or with shootout shots (we do not yet know whether MoneyPuck counts the shootout-winning goal). "
        "A season fails if more than 1% of its games match neither way.\n")
    return 1 if failed else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("args", nargs="*")
    sys.exit(run(p.parse_args().out))
