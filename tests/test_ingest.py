from pulselake.ingest import health_connect, samsung

CSV = ("﻿com.samsung.shealth.tracker.heart_rate,6313005,1\n"
       "com.samsung.health.heart_rate.start_time,com.samsung.health.heart_rate.heart_rate,"
       "com.samsung.health.heart_rate.time_offset,com.samsung.health.heart_rate.binning_data,\n"
       "2026-11-01 01:00:00.000,62,UTC+0530,abc.binning_data.json,\n"
       "2026-11-01 02:00:00.000,58,UTC+0530,,\n")


def test_parse_samsung_csv_drops_metadata_and_prefixes():
    rows = samsung.parse_csv_text(CSV.lstrip("﻿"))
    assert len(rows) == 2
    assert rows[0] == {"start_time": "2026-11-01 01:00:00.000", "heart_rate": "62", "time_offset": "UTC+0530",
                       "binning_data": "abc.binning_data.json"}
    assert "binning_data" not in rows[1]  # empty values are dropped


def test_private_columns_are_dropped(tmp_path):
    p = tmp_path / "com.samsung.shealth.exercise.20261201.csv"
    p.write_text("com.samsung.shealth.exercise,1,1\nstart_time,start_latitude,start_longitude,duration\n"
                 "2026-11-01 01:00:00.000,12.9,77.6,600000\n", encoding="utf-8")
    rows = samsung.read_file(str(p))
    assert rows == [{"start_time": "2026-11-01 01:00:00.000", "duration": "600000"}]
    assert {"start_latitude", "start_longitude"} <= samsung.PRIVATE_COLUMNS


def test_mood_free_text_dropped_by_default(tmp_path):
    p = tmp_path / "com.samsung.shealth.mood.20261201.csv"
    p.write_text("com.samsung.shealth.mood,1,1\nstart_time,mood_type,notes,place,company\n"
                 "2026-11-01 01:00:00.000,4,private words,home,friend\n", encoding="utf-8")
    assert samsung.read_file(str(p)) == [{"start_time": "2026-11-01 01:00:00.000", "mood_type": "4"}]


def test_json_link_path():
    assert samsung.json_path("/x", "com.samsung.health.heart_rate", "abc.json").endswith(
        "jsons/com.samsung.health.heart_rate/a/abc.json")


def test_health_connect_ndjson_skips_bad_lines():
    text = '{"type":"Steps","id":"1","count":10}\nnot json\n{"no_type":1}\n'
    assert health_connect.parse_lines(text) == [{"type": "Steps", "id": "1", "count": 10}]
