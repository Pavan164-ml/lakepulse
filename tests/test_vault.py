import json

from pulselake.vault import latest_state, set_frontmatter


def ev(**kw):
    return json.dumps(kw)


def test_latest_event_wins_and_checkin_range():
    lines = [
        ev(type="habit", habit_id="read", local_date="2026-01-02", action="tick", ticked_at="2026-01-02T21:00"),
        ev(type="habit", habit_id="read", local_date="2026-01-02", action="undo", ticked_at="2026-01-02T22:00"),
        ev(type="habit", habit_id="walk", local_date="2026-01-02", action="tick", ticked_at="2026-01-02T20:00"),
        ev(type="checkin", local_date="2026-01-02", mood=4, energy=9, at="2026-01-02T23:00"),
        "not json",
    ]
    assert latest_state(lines) == {"2026-01-02": {"read": False, "walk": True, "mood": 4}}


def test_set_frontmatter_only_touches_given_keys():
    note = "---\r\ndate: x\r\nread: false\r\nmood: \"\"\r\n---\r\n\r\nread: false in body\r\n"
    out = set_frontmatter(note, {"read": True, "mood": 4, "new_habit": True})
    assert out == "---\r\ndate: x\r\nread: true\r\nmood: 4\r\nnew_habit: true\r\n---\r\n\r\nread: false in body\r\n"
    assert set_frontmatter("no frontmatter", {"read": True}) == "no frontmatter"
