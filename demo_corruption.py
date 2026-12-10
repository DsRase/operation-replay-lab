"""Run the corruption demonstration from the project root."""
from runpy import run_path
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "replay"))
run_path("replay/demo_corruption.py", run_name="__main__")
