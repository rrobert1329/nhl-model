"""Study: downloads MoneyPuck shot files for 2015-2024 (with --holdout: 2025 and 2026, D42), slims them, checks goals against team_games, caches on Drive.
A season whose goals disagree for more than 3% of games writes nothing and the study exits 1.
Usage: python -m scripts.studies.fetch_shots --out <folder> [--holdout]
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

SEASONS = range(2015, 2025)  # the locked seasons are fetched only with --holdout
IN_PROGRESS = 2026
HOLDOUT_SEASONS = [2025, IN_PROGRESS]  # 2026 is in progress: always re-downloaded, may not be published yet
HEADER = "Holdout fetch (D42): lock lifted for fetching only."
URL = "https://peter-tanner.com/moneypuck/downloads/shots_{season}.zip"


def run(out: str, get=requests.get, holdout: bool = False) -> int:
    folder, lines, failed = results_dir(out), [], False
    shots_dir = settings.RAW_DIR / "shots"
    tg_path = settings.WORK_DIR / "team_games.parquet"
    if not tg_path.exists():
        (folder / "report.md").write_text(f"# Shot files\n\nFAILED: {tg_path} is missing, so goals cannot be checked.\n")
        return 1
    tg = pd.read_parquet(tg_path)
    for s in HOLDOUT_SEASONS if holdout else SEASONS:
        dest = shots_dir / f"shots_slim_{s}.parquet"
        if dest.exists() and not (holdout and s == IN_PROGRESS):
            lines.append(f"- {s}: already saved, skipped.")
            continue
        try:
            with tempfile.TemporaryDirectory() as t:
                slim = slim_shots(download(URL.format(season=s), Path(t) / f"shots_{s}.zip", get=get))
            # in-progress season: the shot file lags, so only check games it already has
            chk = tg[tg.game_id.isin(slim.game_id)] if s == IN_PROGRESS else tg
            n = chk[(chk.season == s) & ~chk.playoff].game_id.nunique()
            if s == IN_PROGRESS and n == 0:  # an empty overlap would pass the check for nothing
                raise ValueError("no game is in both the shot file and team_games, nothing was checked")
            note = check_goal_counts(slim, chk, s)
            if s == IN_PROGRESS:
                note += f"; checked {n} games present in both files"
            shots_dir.mkdir(parents=True, exist_ok=True)
            slim.to_parquet(dest)
            lines.append(f"- {s}: saved {len(slim):,} shots from {slim.game_id.nunique():,} games. Goal check passed: {note}.")
        except requests.HTTPError as e:
            if holdout and s == IN_PROGRESS and e.response is not None and e.response.status_code == 404:
                lines.append(f"- {s}: not published yet (WARN), skipped.")
                continue
            failed = True
            lines.append(f"- {s}: FAILED, nothing written. {e}")
        except Exception as e:  # keep going so the other seasons still get saved
            failed = True
            lines.append(f"- {s}: FAILED, nothing written. {e}")
    head = "FAILED: at least one season did not pass." if failed else "All seasons saved or already present."
    (folder / "report.md").write_text((HEADER + "\n\n" if holdout else "") + "# Shot files\n\n" + head + "\n\n" + "\n".join(lines) + "\n\n"
        + "Goal check: a game counts as matching if the goals in the shot file equal MoneyPuck's team goals, either "
        "without or with shootout shots (we do not yet know whether MoneyPuck counts the shootout-winning goal). "
        "A season fails if more than 3% of its games match neither way.\n")
    return 1 if failed else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("--holdout", action="store_true")
    p.add_argument("args", nargs="*")
    a = p.parse_args()
    sys.exit(run(a.out, holdout=a.holdout))
