"""Copy phone habit ticks and check-ins from the Databricks volume into Obsidian daily notes.

    python scripts/vault_sync.py --vault "C:/path/to/vault" [--daily-dir "01 Daily"] [--days 7] [--dry-run]

Needs a Databricks login (databricks auth login). Reads raw/habits/<date>/ for the last --days days,
so ticks show up in the vault minutes after the phone syncs, without waiting for the daily job.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake.config import Config  # noqa: E402
from pulselake.vault import latest_state, set_frontmatter  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default=os.environ.get("PULSELAKE_VAULT"))
    ap.add_argument("--daily-dir", default="01 Daily")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not a.vault:
        sys.exit("Give --vault or set PULSELAKE_VAULT")
    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient()
    root = Config.load().raw_path("habits_dir")
    today = dt.date.today()
    lines: list[str] = []
    # Ticks for a day can be uploaded the day after, so read one folder past the window too.
    for i in range(a.days + 1):
        folder = f"{root}/{today - dt.timedelta(days=i)}"
        try:
            entries = list(w.files.list_directory_contents(folder))
        except Exception:  # folder doesn't exist: no uploads that day
            continue
        for f in entries:
            if f.path.endswith(".ndjson"):
                lines += w.files.download(f.path).contents.read().decode("utf-8").splitlines()
    state = latest_state(lines)
    for day, values in sorted(state.items()):
        note = Path(a.vault) / a.daily_dir / f"{day}.md"
        if not note.exists():
            print(f"skip {day}: no daily note yet")
            continue
        old = note.read_text(encoding="utf-8")
        new = set_frontmatter(old, values)
        if new != old:
            print(f"{'would update' if a.dry_run else 'updated'} {day}: {len(values)} fields")
            if not a.dry_run:
                note.write_text(new, encoding="utf-8", newline="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
