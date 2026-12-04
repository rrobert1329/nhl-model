from pathlib import Path
PB = Path(__file__).parents[1] / "playbooks/deepdive"
def test_playbook_files_exist():
    for f in ["README.md", "PROCESS.md", "CHECKS.md", "NOTES.md"]: assert (PB / f).is_file()
def test_ground_rule_written():
    assert "never" in (PB / "PROCESS.md").read_text().lower() and "model input" in (PB / "PROCESS.md").read_text().lower()
