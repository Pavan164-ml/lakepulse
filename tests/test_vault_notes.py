"""Vault notes: only allowed folders are collected, and the agent's tools find them. Fake vault only."""
from pulselake import vault_notes
from pulselake.agent import tools


def _vault(tmp_path):
    files = {"01 Daily/2026-11-28.md": "---\nmood: 4\n---\nSolved two sum. Recited a sloka.",
             "08 Trackers/Slokas Learned.md": "Vakratunda Mahakaya",
             "07 Money/Money.md": "secret budget", "People/Friend.md": "private",
             "learning.md": "top level"}
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


def test_only_allowed_folders_are_collected(tmp_path, cfg):
    notes = vault_notes.collect(_vault(tmp_path), cfg["vault"]["folders"])
    assert [n["path"] for n in notes] == ["01 Daily/2026-11-28.md", "08 Trackers/Slokas Learned.md"]
    assert notes[0]["local_date"] == "2026-11-28" and '"mood": 4' in notes[0]["properties"]


def test_tools_search_and_read_notes(tmp_path, cfg, fake_sql, today):
    notes = vault_notes.collect(_vault(tmp_path), cfg["vault"]["folders"])
    hidden = dict(notes[0], path="07 Money/x.md", folder="07 Money", content="sloka")
    ctx = tools.ToolContext(fake_sql({"vault_notes": notes + [hidden]}), cfg, None, today)
    found = tools.call(ctx, "search_notes", {"query": "sloka"})["data"]
    assert [f["path"] for f in found] == ["08 Trackers/Slokas Learned.md", "01 Daily/2026-11-28.md"]
    assert len(tools.call(ctx, "search_notes", {"start_date": "2026-11-01"})["data"]) == 1
    assert "two sum" in tools.call(ctx, "read_note", {"path": "01 Daily/2026-11-28.md"})["data"][0]["content"]
    assert tools.call(ctx, "read_note", {"path": "07 Money/x.md"})["error"]

    wrong = tools.call(ctx, "search_notes", {"query": "sloka", "folder": "02 Knowledge"})["data"]
    assert [f["path"] for f in wrong] == [f["path"] for f in found]
    dated = tools.call(ctx, "search_notes", {"query": "vakratunda", "folder": "08 Trackers", "start_date": "2026-11-01"})
    assert dated["data"][0]["path"] == "08 Trackers/Slokas Learned.md" and "loosened" in dated["note"]

    # the app's real call: folder and dates, no query. Undated trackers must survive, daily notes must not flood in
    listed = tools.call(ctx, "search_notes", {"folder": "08 Trackers", "start_date": "2026-01-01",
                                              "end_date": "2026-12-19"})["data"]
    assert [f["path"] for f in listed] == ["08 Trackers/Slokas Learned.md"]

    trackers = tools.call(ctx, "list_notes", {"folder": "08 Trackers"})
    assert [r["path"] for r in trackers["data"]] == ["08 Trackers/Slokas Learned.md"] and not trackers["note"]
    assert "08 Trackers" in tools.call(ctx, "list_notes", {"folder": "02 Knowledge"})["note"]
