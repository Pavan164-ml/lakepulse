"""Fail if anything that looks like real health data or a secret is about to be committed.

Runs in the pre-commit hook and in CI. The repository is public: real exports, warehouses, reports
and tokens must stay on your own machine or in your Databricks volumes.

    python scripts/check_no_real_data.py          # checks every file git would commit
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2_000_000

# Paths that may hold these file types (all synthetic or reference data).
ALLOWED_CSV = ("transform/seeds/",)
ALLOWED_PDF = ("docs/sample_weekly_report.pdf",)
BLOCKED_PARTS = ("data/", "realdata", "jsons/", "metastore_db", ".local_warehouse", "spark-warehouse",
                 "transform/target/", "transform/logs/")
BLOCKED_SUFFIXES = (".ndjson", ".jsonl", ".parquet", ".db", ".sqlite", ".zip", ".apk", ".keystore", ".jks")
SECRETS = [
    (re.compile(r"\bdapi[0-9a-f]{32}\b"), "Databricks personal access token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{30,}"), "bearer token"),
    (re.compile(r"\bghp_[A-Za-z0-9]{30,}\b"), "GitHub token"),
    (re.compile(r"[A-Za-z0-9._%+-]+@(gmail|yahoo|outlook|hotmail|icloud)\.com", re.I), "personal email address"),
]
# Samsung export column holding GPS: never committed, even in samples.
GPS = re.compile(r"\b(start_latitude|start_longitude|location_data)\s*,\s*[-\d.]+", re.I)


def files() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
        return [f for f in out.splitlines() if f]
    except (subprocess.CalledProcessError, FileNotFoundError):
        skip = {".git", "__pycache__", "target", "logs", "build", ".gradle", "metastore_db", ".pytest_cache"}
        found = []
        for dirpath, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".local")]
            found += [str(Path(dirpath, n).relative_to(ROOT)) for n in names]
        return found


def problems(paths: list[str]) -> list[str]:
    bad = []
    for rel in paths:
        p = ROOT / rel
        low = rel.replace("\\", "/").lower()
        if not p.is_file():
            continue
        if any(part in low for part in BLOCKED_PARTS):
            bad.append(f"{rel}: data or warehouse folder")
            continue
        if low.endswith(BLOCKED_SUFFIXES):
            bad.append(f"{rel}: data or binary file type")
        if low.endswith(".csv") and not low.startswith(ALLOWED_CSV):
            bad.append(f"{rel}: CSV outside transform/seeds")
        if low.endswith(".pdf") and low not in ALLOWED_PDF:
            bad.append(f"{rel}: PDF (reports stay in your Databricks volume)")
        if "com.samsung" in low and low.endswith((".csv", ".json")):
            bad.append(f"{rel}: looks like a Samsung Health export file")
        if p.stat().st_size > MAX_BYTES:
            bad.append(f"{rel}: larger than {MAX_BYTES // 1_000_000} MB")
            continue
        if low.endswith((".png", ".jpg", ".jpeg", ".pdf", ".ico", ".gif", ".webp")):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if rel.endswith("check_no_real_data.py"):
            continue
        for rx, what in SECRETS:
            if rx.search(text):
                bad.append(f"{rel}: contains a {what}")
        if GPS.search(text):
            bad.append(f"{rel}: contains GPS coordinates")
    return bad


def main() -> int:
    bad = problems(files())
    if bad:
        print("Refusing: these files look like real data or secrets.\n  " + "\n  ".join(bad))
        print("Move them outside the repo (or into a .gitignored folder) and try again.")
        return 1
    print("ok: no real data or secrets found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
