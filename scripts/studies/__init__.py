"""Study scripts: read-only experiments run by the hand-started `study` GitHub job.
Each one writes its report files into the folder given by --out.
"""
from pathlib import Path


def results_dir(out: str) -> Path:
    """Create the output folder (and parents) and return it."""
    path = Path(out)
    path.mkdir(parents=True, exist_ok=True)
    return path
