"""Run the repository's conformance suite with the Rattle harness."""
from pathlib import Path
import runpy
import sys

here = Path(__file__).resolve().parent
suite = runpy.run_path(str(here.parent / "tests/conformance.py"))
programs = suite["PROGRAMS"]
programs.clear()
programs["rattle"] = [sys.executable, str(here / "channel.py")]
suite["matrix"]()
