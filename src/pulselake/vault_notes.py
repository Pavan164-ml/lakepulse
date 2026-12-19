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

from pulselake import privacy

FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
DATED_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")


def parse_note(rel_path: str, text: str) -> dict | None:
    """One note as a row, with private parts cut and recognisable private numbers masked; None if private."""
    meta: dict = {}
    m = FRONTMATTER.match(text)
    if m:
        try:
            loaded = yaml.safe_load(m.group(1))
            meta = loaded if isinstance(loaded, dict) else {}
        except (yaml.YAMLError, ValueError):
            meta = {}
        text = text[m.end():]
    if privacy.is_private(meta):
        return None
    meta = privacy.mask_value(meta)
    text = privacy.mask(privacy.strip_private(text))
    parts = rel_path.split("/")
    title = parts[-1].removesuffix(".md")
    day = DATED_NAME.fullmatch(title)
    local_date = None
    # the file name first, then the date the vault's templates write (decisions, weeklies, trackers)
    for value in (day.group(1) if day else None, *(meta.get(k) for k in ("date", "start_date", "started", "date_of_inception"))):
        try:
            local_date = dt.date.fromisoformat(str(value)[:10]).isoformat()
            break
        except ValueError:
            continue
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
            note = parse_note(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8-sig"))
            if note:
                notes.append(note)
    return notes


def to_ndjson(notes: list[dict]) -> str:
    return "".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes)


WIKILINK = re.compile(r"\[\[([^\]|#^]+)")


def _link_names(row: dict) -> list[str]:
    text = f"{row.get('properties') or ''} {row.get('content') or ''}"
    return list(dict.fromkeys(m.strip().rstrip("\\").split("/")[-1] for m in WIKILINK.findall(text)))


def links(rows: list[dict], name: str) -> list[dict]:
    """One hop around a note: the notes it links to, then the notes linking back. [] for an unknown name."""
    wanted = name.strip().removesuffix(".md").lower()
    me = next((r for r in rows if wanted in (r["title"].lower(), r["path"].removesuffix(".md").lower())), None)
    if not me:
        return []
    by_title = {r["title"].lower(): r for r in rows}
    out = [{"direction": "links to", "title": n, "path": by_title[n.lower()]["path"]}
           for n in _link_names(me) if n.lower() in by_title]
    out += [{"direction": "linked from", "title": r["title"], "path": r["path"]} for r in rows
            if r is not me and me["title"].lower() in (n.lower() for n in _link_names(r))]
    return out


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
