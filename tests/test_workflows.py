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
