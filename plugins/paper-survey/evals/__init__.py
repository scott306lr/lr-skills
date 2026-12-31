import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The program is no installed package.
sys.path.insert(0, str(ROOT / "skills" / "paper-survey" / "scripts"))
