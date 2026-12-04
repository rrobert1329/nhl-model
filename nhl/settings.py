"""Shared settings: where data lives, how seasons are named, and the data-source web addresses.
Everything else in the repo imports these instead of repeating them.
"""
import os
from datetime import date
from pathlib import Path

# Data never goes in git. Local copy is <repo>/data (git-ignored); the real copy is Drive NHL_Data/.
DATA_DIR = Path(os.environ.get("NHL_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
RAW_DIR = DATA_DIR / "raw"          # downloads exactly as received
WORK_DIR = DATA_DIR / "work"        # cleaned tables the model reads
REPORT_DIR = DATA_DIR / "reports"   # plain-English check reports

MP_TEAM_GAMES_URL = "https://moneypuck.com/moneypuck/playerData/careers/gameByGame/all_teams.csv"
NHL_API_BASE = "https://api-web.nhle.com/v1"


def MP_GOALIE_GAMES_URL(season: int | str) -> str:
    """MoneyPuck goalie file for one season (2026) or a span like "2008_to_2024"."""
    return f"https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/goalies/{season}.zip"


def season_label(start_year: int) -> str:
    """MoneyPuck labels a season by its start year: 2026 -> "2026-27"."""
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def season_of(d: date) -> int:
    """Start year of the season a date falls in: Sep-Dec -> same year, Jan-Aug -> year - 1."""
    if d.year == 2020 and d.month == 9:
        return 2019  # COVID bubble: the 2019-20 playoffs ran until Sep 28, 2020
    return d.year if d.month >= 9 else d.year - 1
