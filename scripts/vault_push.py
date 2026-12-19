"""Upload the allowed Obsidian folders to the Databricks raw volume.

    python scripts/vault_push.py --vault "C:/path/to/vault" [--dry-run]

Needs a Databricks login (databricks auth login). The next daily run loads the snapshot into vault_notes.
"""
from __future__ import annotations

import argparse
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake.config import Config  # noqa: E402
from pulselake.vault_notes import collect, to_ndjson  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default=os.environ.get("PULSELAKE_VAULT"))
    ap.add_argument("--dry-run", action="store_true", help="list what would be uploaded, upload nothing")
    a = ap.parse_args()
    if not a.vault or not Path(a.vault).is_dir():
        sys.exit("Give --vault (a folder) or set PULSELAKE_VAULT")
    cfg = Config.load()
    notes = collect(a.vault, cfg["vault"]["folders"])
    if not notes:
        sys.exit("No notes found in the allowed folders; nothing uploaded")
    target = f"{cfg.raw_path('vault_dir')}/notes.ndjson"
    if a.dry_run:
        print("\n".join(n["path"] for n in notes))
        print(f"would upload {len(notes)} notes to {target}")
        return 0
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    w.files.create_directory(cfg.raw_path("vault_dir"))
    w.files.upload(target, io.BytesIO(to_ndjson(notes).encode("utf-8")), overwrite=True)
    print(f"uploaded {len(notes)} notes to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
