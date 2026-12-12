"""Make ``src/`` importable when a job runs a file straight from the bundle's workspace folder."""
import os
import sys


def add_src() -> None:
    here = os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0]))
    src = os.path.join(here, "..", "src")
    if src not in sys.path:
        sys.path.insert(0, os.path.abspath(src))
