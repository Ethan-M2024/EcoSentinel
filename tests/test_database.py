"""Tests for the DuckDB persistence layer."""
import json

from ecosentinel.database import (
    init_schema, db, save_scene, save_analysis, save_change_event,
    query_analyses, query_change_events,
)


def test_init_schema_idempotent():
    init_schema()
    init_schema()  # second call must not raise


def test_all_tables_exist():
    init_schema()
    with db() as conn:
        tables = {r[0] for r in conn.execute("SHOW TABLES").fetchall()}
    assert {"scenes", "analyses", "change_events", "monitors",
            "monitor_checks", "alerts"} <= tables


def test_save_and_query_scene():
    save_scene("S2_TEST", "sentinel-2-l2a", "2024-07-01T10:00:00",
               [-105.5, 39.9, -105.2, 40.1], 12.5, "https://x")
    with db() as conn:
        row = conn.execute("SELECT cloud_cover FROM scenes WHERE scene_id='S2_TEST'").fetchone()
    assert row[0] == 12.5


def test_save_scene_upsert_no_duplicates():
    for _ in range(3):
        save_scene("S2_DUP", "c", "2024-07-01T10:00:00", [0, 0, 1, 1], 1.0, "u")
    with db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM scenes WHERE scene_id='S2_DUP'").fetchone()[0]
    assert n == 1


def test_save_and_query_analysis():
    save_scene("S2_A", "c", "2024-07-01T10:00:00", [0, 0, 1, 1], 1.0, "u")
    save_analysis("a1", "S2_A", "ndvi", {"type": "Polygon"}, {"mean": 0.5})
    df = query_analyses(analysis_type="ndvi")
    assert len(df) == 1
    assert json.loads(df.iloc[0]["result_json"])["mean"] == 0.5


def test_save_and_query_change_event():
    save_change_event("e1", {}, "2024-01-01", "2024-06-01", "ndvi",
                      -0.15, 2.5, "moderate")
    df = query_change_events()
    assert len(df) == 1
    assert df.iloc[0]["severity"] == "moderate"


def test_monitors_table_has_alert_email_column():
    init_schema()
    with db() as conn:
        cols = {r[0] for r in conn.execute("DESCRIBE monitors").fetchall()}
    assert "alert_email" in cols
