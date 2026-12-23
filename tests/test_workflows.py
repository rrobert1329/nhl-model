"""Checks that the two GitHub workflow files parse and keep the settings the daily run depends on."""
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def load(name):
    d = yaml.safe_load((WF / name).read_text())
    d["on"] = d.pop(True, d.get("on"))  # YAML reads a bare `on:` as the boolean True
    return d


def test_workflows_parse():
    daily, play = load("daily-data.yml"), load("playbook.yml")
    assert daily["on"]["schedule"][0]["cron"] == "27 10 * * *"
    assert "backfill" in daily["on"]["workflow_dispatch"]["inputs"]
    steps = daily["jobs"]["daily"]["steps"]
    push = [s for s in steps if "drive_sync.sh push" in s.get("run", "")]
    assert len(push) == 1 and push[0]["if"] == "always()"
    assert any("update_data.py" in s.get("run", "") for s in steps)
    assert daily["concurrency"]["group"] == "nhl-data"
    assert play["on"]["push"]["branches"] == ["main"]
    assert "playbooks/deepdive/**" in play["on"]["push"]["paths"]
    assert any("playbook_sync.sh" in s.get("run", "") for s in play["jobs"]["sync"]["steps"])


def test_study_workflow_parses():
    wf = load("study.yml")
    assert "study" in wf["on"]["workflow_dispatch"]["inputs"] and "args" in wf["on"]["workflow_dispatch"]["inputs"]
    assert wf["concurrency"]["group"] == "nhl-study"
    job = wf["jobs"]["study"]
    assert job["timeout-minutes"] == 360  # must exceed retune --budget-min (300)
    push = [s for s in job["steps"] if "drive_sync.sh push-results" in s.get("run", "")]
    assert len(push) == 1 and push[0]["if"] == "always()"
    assert any("drive_sync.sh pull-study" in s.get("run", "") for s in job["steps"])
    assert "score_holdout" in wf["on"]["workflow_dispatch"]["inputs"]["study"]["options"]
    assert "retune_diagnostics" in wf["on"]["workflow_dispatch"]["inputs"]["study"]["options"]
    assert "retune" in wf["on"]["workflow_dispatch"]["inputs"]["study"]["options"]
    assert "holdout_predictions.parquet" in (WF.parents[1] / "scripts" / "drive_sync.sh").read_text()


def test_card_workflows():
    card, close = load("card.yml"), load("close.yml")
    # started by Claude scheduled tasks (D44 amendment 2): manual starts only, no GitHub schedule
    assert "schedule" not in card["on"] and "date" in card["on"]["workflow_dispatch"]["inputs"]
    assert "schedule" not in close["on"] and "workflow_dispatch" in close["on"]
    for wf, job, mode in ((card, "card", "card"), (close, "close", "close")):
        assert wf["concurrency"] == {"group": "card", "cancel-in-progress": False}
        steps = wf["jobs"][job]["steps"]
        assert sum(f"drive_sync.sh pull-{mode}" in s.get("run", "") for s in steps) == 1
        push = [s for s in steps if f"drive_sync.sh push-{mode}" in s.get("run", "")]
        assert len(push) == 1 and push[0]["if"] == "always()"
        text = (WF / f"{job}.yml").read_text()
        assert text.count("ODDS_API_KEY") == 2 and "${{ secrets.ODDS_API_KEY }}" in text  # name + secrets reference only
    assert not any("fetch_" in s.get("run", "") for s in card["jobs"]["card"]["steps"])  # morning never reads them
    sync = (WF.parents[1] / "scripts" / "drive_sync.sh").read_text()
    close_part = sync[sync.index("  pull-close)"):sync.index("  *)")]
    assert "pull work --include odds_log.parquet" in close_part
    assert "push work --include odds_log.parquet" in close_part and "pull reports" not in close_part
    assert "recheck" not in load("close.yml")["jobs"]["close"]["steps"].__repr__()  # the goalie watch owns it (D50)


def test_goalie_watch_workflow():
    wf = load("goalie-watch.yml")
    assert "schedule" not in wf["on"] and "workflow_dispatch" in wf["on"]  # started by a Claude scheduled task
    assert wf["concurrency"] == {"group": "card", "cancel-in-progress": False}  # it writes the bet log
    runs = [s.get("run", "") for s in wf["jobs"]["watch"]["steps"]]
    assert runs.index("scripts/drive_sync.sh pull-watch") < runs.index("python -m scripts.card recheck") \
        < runs.index("scripts/drive_sync.sh push-watch")
    assert "ODDS_API_KEY" not in (WF / "goalie-watch.yml").read_text()  # never spends odds credits
    sync = (WF.parents[1] / "scripts" / "drive_sync.sh").read_text()
    part = sync[sync.index("  pull-watch)"):sync.index("  *)")]
    assert "bet_log.parquet" in part and "goalie_log.parquet" in part and "recheck_" in part


def test_cashout_workflow():
    wf = load("cashout.yml")
    assert set(wf["on"]["workflow_dispatch"]["inputs"]) == {"date", "team", "stake", "cash"}
    assert wf["concurrency"] == {"group": "card", "cancel-in-progress": False}  # it writes the bet log
    runs = [s.get("run", "") for s in wf["jobs"]["cashout"]["steps"]]
    assert not any("${{" in r for r in runs)  # typed-in text never goes straight into a shell command
    assert runs[-1] == "scripts/drive_sync.sh push-watch" and "scripts/drive_sync.sh pull-watch" in runs
    assert (WF.parents[1] / "scripts" / "drive_sync.sh").read_text().count("--include nhl_cashouts.csv") == 2
