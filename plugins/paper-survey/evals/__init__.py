"""How good are the order of the papers to judge, the grades and whole surveys, by the
decisions of experts? See README.md. Nothing here is part of the plugin."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The program is no installed package, so `evals.program` finds it by this.
sys.path.insert(0, str(ROOT / "skills" / "paper-survey" / "scripts"))
