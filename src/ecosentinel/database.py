"""DuckDB persistence layer for EcoSentinel analysis results."""
import json
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pandas as pd

from .config import settings


_initialized_paths: set[str] = set()


def get_connection() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(settings.db_path)


@contextmanager
def db():
    # Lazily create the schema once per database file
    if settings.db_path not in _initialized_paths:
        _initialized_paths.add(settings.db_path)
        init_schema()
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_schema():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scenes (
                scene_id     VARCHAR PRIMARY KEY,
                collection   VARCHAR,
                datetime     TIMESTAMP,
                bbox_geojson VARCHAR,
                cloud_cover  DOUBLE,
                stac_url     VARCHAR,
                fetched_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS analyses (
                id           VARCHAR PRIMARY KEY,
                scene_id     VARCHAR REFERENCES scenes(scene_id),
                analysis_type VARCHAR,
                aoi_geojson  VARCHAR,
                result_json  VARCHAR,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS monitors (
                id              VARCHAR PRIMARY KEY,
                name            VARCHAR,
                aoi_geojson     VARCHAR,
                bbox_json       VARCHAR,
                index_name      VARCHAR,
                threshold_pct   DOUBLE,
                webhook_url     VARCHAR,
                baseline_mean   DOUBLE,
                baseline_date   VARCHAR,
                check_interval_hours INTEGER DEFAULT 6,
                last_checked    TIMESTAMP,
                last_scene_date VARCHAR,
                last_mean       DOUBLE,
                status          VARCHAR DEFAULT 'pending',
                active          BOOLEAN DEFAULT TRUE,
                created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            "ALTER TABLE monitors ADD COLUMN IF NOT EXISTS alert_email VARCHAR")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS monitor_checks (
                id          VARCHAR PRIMARY KEY,
                monitor_id  VARCHAR,
                checked_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                scene_date  VARCHAR,
                index_mean  DOUBLE,
                delta_pct   DOUBLE
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id            VARCHAR PRIMARY KEY,
                monitor_id    VARCHAR,
                monitor_name  VARCHAR,
                triggered_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                scene_date    VARCHAR,
                baseline_mean DOUBLE,
                current_mean  DOUBLE,
                delta_pct     DOUBLE,
                severity      VARCHAR,
                message       VARCHAR
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS change_events (
                id           VARCHAR PRIMARY KEY,
                aoi_geojson  VARCHAR,
                date_start   TIMESTAMP,
                date_end     TIMESTAMP,
                index_name   VARCHAR,
                mean_change  DOUBLE,
                area_changed_km2 DOUBLE,
                severity     VARCHAR,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


def save_scene(scene_id: str, collection: str, datetime_str: str,
               bbox: list, cloud_cover: float, stac_url: str):
    with db() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO scenes
            (scene_id, collection, datetime, bbox_geojson, cloud_cover, stac_url)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [scene_id, collection, datetime_str, json.dumps(bbox), cloud_cover, stac_url])


def save_analysis(analysis_id: str, scene_id: str, analysis_type: str,
                  aoi: dict, result: dict):
    with db() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO analyses
            (id, scene_id, analysis_type, aoi_geojson, result_json)
            VALUES (?, ?, ?, ?, ?)
        """, [analysis_id, scene_id, analysis_type, json.dumps(aoi), json.dumps(result)])


def save_change_event(event_id: str, aoi: dict, date_start: str, date_end: str,
                      index_name: str, mean_change: float,
                      area_changed_km2: float, severity: str):
    with db() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO change_events
            (id, aoi_geojson, date_start, date_end, index_name,
             mean_change, area_changed_km2, severity)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, [event_id, json.dumps(aoi), date_start, date_end,
              index_name, mean_change, area_changed_km2, severity])


def query_analyses(analysis_type: str | None = None, limit: int = 100) -> pd.DataFrame:
    with db() as conn:
        q = "SELECT * FROM analyses"
        if analysis_type:
            q += f" WHERE analysis_type = '{analysis_type}'"
        q += f" ORDER BY created_at DESC LIMIT {limit}"
        return conn.execute(q).df()


def query_change_events(limit: int = 100) -> pd.DataFrame:
    with db() as conn:
        return conn.execute(
            f"SELECT * FROM change_events ORDER BY created_at DESC LIMIT {limit}"
        ).df()
