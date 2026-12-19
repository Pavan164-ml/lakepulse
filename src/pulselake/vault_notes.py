"""Obsidian notes -> the agent. Only the folders listed in ``vault.folders`` ever leave the laptop.

``scripts/vault_push.py`` uploads one snapshot (NDJSON, one note per line) to the raw volume; the daily
ingest step overwrites the ``vault_notes`` table from it, so edited and deleted notes follow the vault.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import yaml

FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
DATED_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")


def parse_note(rel_path: str, text: str) -> dict:
    meta: dict = {}
    m = FRONTMATTER.match(text)
    if m:
        try:
            loaded = yaml.safe_load(m.group(1))
            meta = loaded if isinstance(loaded, dict) else {}
        except (yaml.YAMLError, ValueError):
            meta = {}
        text = text[m.end():]
    parts = rel_path.split("/")
    title = parts[-1].removesuffix(".md")
    day = DATED_NAME.fullmatch(title)
    try:
        local_date = dt.date.fromisoformat(day.group(1)).isoformat() if day else None
    except ValueError:
        local_date = None
    return {"path": rel_path, "folder": parts[0], "title": title, "local_date": local_date,
            "properties": json.dumps(meta, default=str), "content": text.strip()}


def collect(vault: str | Path, folders: list[str]) -> list[dict]:
    """Every Markdown note inside the allowed top-level folders, and nothing else."""
    root = Path(vault).resolve()
    notes = []
    for folder in folders:
        base = root / folder
        for path in sorted(base.rglob("*.md")):
            # a link inside an allowed folder must not pull in a file from somewhere else
            if not path.resolve().is_relative_to(base.resolve()):
                continue
            notes.append(parse_note(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8-sig")))
    return notes


def to_ndjson(notes: list[dict]) -> str:
    return "".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes)


def search(rows: list[dict], query: str | None, limit: int = 20, snippet: int = 600) -> list[dict]:
    """Keyword ranking: title and path matches count more than body matches. No query = newest first."""
    words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 2]
    scored = []
    for r in rows:
        head = f"{r['path']} {r['title']}".lower()
        body = f"{r.get('properties') or ''} {r.get('content') or ''}".lower()
        score = sum(5 * (w in head) + min(body.count(w), 3) for w in words)
        if words and not score:
            continue
        scored.append((score, str(r.get("local_date") or ""), r))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    out = []
    for _, _, r in scored[:limit]:
        content = r.get("content") or ""
        hits = [i for i in (content.lower().find(w) for w in words) if i >= 0]
        start = max(min(hits) - 100, 0) if hits else 0
        out.append({"path": r["path"], "date": r.get("local_date"), "properties": r.get("properties"),
                    "excerpt": content[start:start + snippet]})
    return out
