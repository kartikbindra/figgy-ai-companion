"""Where Figgy lives, and the folder for this computer's private Figgy files. Git ignores that folder."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIGGY_DIR = ROOT / '.figgy'
