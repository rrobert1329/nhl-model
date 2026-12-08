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
    assert card["on"]["schedule"][0]["cron"] == "7 12 * * *" and "date" in card["on"]["workflow_dispatch"]["inputs"]
    assert [s["cron"] for s in close["on"]["schedule"]] == ["47 23 * * *", "47 2 * * *"]
    for wf, job in ((card, "card"), (close, "close")):
        assert wf["concurrency"] == {"group": "card", "cancel-in-progress": False}
        steps = wf["jobs"][job]["steps"]
        push = [s for s in steps if "drive_sync.sh push-card" in s.get("run", "")]
        assert len(push) == 1 and push[0]["if"] == "always()"
        text = (WF / f"{job}.yml").read_text()
        assert text.count("ODDS_API_KEY") == 2 and "${{ secrets.ODDS_API_KEY }}" in text  # name + secrets reference only
    assert all(s.get("continue-on-error") for s in card["jobs"]["card"]["steps"] if "fetch_" in s.get("run", ""))
    assert "pull-card" in (WF.parents[1] / "scripts" / "drive_sync.sh").read_text()
