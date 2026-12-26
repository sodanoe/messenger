"""Bilingual guides must be reviewed together and links must remain usable."""
from pathlib import Path
import subprocess
import sys


def test_reviewed_translation_pairs():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(repo / "docs" / "check_translations.py")],
        cwd=repo, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
