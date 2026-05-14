"""Task 4 — SQLite 4 테이블 생성 + 적재.

region / fire_event / training_window / risk_prediction (빈 테이블).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
REGION_PATH = ROOT / "data/processed/region_master.csv"
EVENTS_PATH = ROOT / "data/processed/fire_events.csv"
TW_PATH = ROOT / "data/processed/training_windows.csv"
DB_PATH = ROOT / "data/sqlite/fire_risk.db"

SCHEMA_SQL = """
DROP TABLE IF EXISTS risk_prediction;
DROP TABLE IF EXISTS training_window;
DROP TABLE IF EXISTS fire_event;
DROP TABLE IF EXISTS region;

CREATE TABLE region (
    region_code TEXT PRIMARY KEY,
    region_name TEXT,
    sigungu_code TEXT,
    sigungu_name TEXT,
    sido_name TEXT,
    admin_unit TEXT,
    admin_unit_urban_dong INTEGER,
    admin_unit_town_eup INTEGER,
    admin_unit_rural_myeon INTEGER,
    representative_longitude REAL,
    representative_latitude REAL,
    forest_interface_signal REAL,
    road_access_context_signal REAL,
    slope_signal REAL,
    dryness_class_signal REAL,
    settlement_interface_signal REAL,
    forest_interface_source TEXT,
    road_access_source TEXT,
    slope_source TEXT,
    dryness_source TEXT,
    settlement_source TEXT,
    forest_match_status TEXT,
    road_match_status TEXT,
    settlement_match_status TEXT
);

CREATE TABLE fire_event (
    event_id INTEGER PRIMARY KEY,
    region_code TEXT,
    event_started_at TEXT,
    event_ended_at TEXT,
    sido TEXT, sigungu TEXT, eupmyeon TEXT, dongri TEXT,
    cause_category TEXT,
    cause_detail TEXT,
    cause_etc TEXT,
    damage_area_ha REAL,
    match_level TEXT,
    source_file TEXT,
    FOREIGN KEY (region_code) REFERENCES region(region_code)
);

CREATE TABLE training_window (
    row_id INTEGER PRIMARY KEY,
    region_code TEXT,
    reference_time TEXT,
    target_start_time TEXT,
    target_end_time TEXT,
    target_window_hours INTEGER,
    reference_month INTEGER, reference_hour INTEGER, reference_day_of_year INTEGER,
    month_sin REAL, month_cos REAL,
    hour_sin REAL, hour_cos REAL,
    day_of_year_sin REAL, day_of_year_cos REAL,
    is_spring_fire_season INTEGER, is_winter_dry_season INTEGER,
    is_daytime INTEGER, is_nighttime INTEGER,
    representative_longitude REAL, representative_latitude REAL,
    admin_unit_urban_dong INTEGER, admin_unit_town_eup INTEGER, admin_unit_rural_myeon INTEGER,
    forest_interface_signal REAL, road_access_context_signal REAL,
    slope_signal REAL, dryness_class_signal REAL, settlement_interface_signal REAL,
    label_fire_occurred_in_window INTEGER,
    split TEXT,
    FOREIGN KEY (region_code) REFERENCES region(region_code)
);

CREATE TABLE risk_prediction (
    prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_code TEXT,
    reference_time TEXT,
    target_window_hours INTEGER,
    rf_ranking_score REAL,
    threshold_passed INTEGER,
    risk_tier TEXT,
    predicted_at TEXT,
    FOREIGN KEY (region_code) REFERENCES region(region_code)
);

CREATE INDEX idx_event_region ON fire_event(region_code);
CREATE INDEX idx_event_started ON fire_event(event_started_at);
CREATE INDEX idx_tw_region ON training_window(region_code);
CREATE INDEX idx_tw_split ON training_window(split);
CREATE INDEX idx_pred_region ON risk_prediction(region_code);
CREATE INDEX idx_pred_ref ON risk_prediction(reference_time);
"""


def main() -> int:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    conn.commit()

    # region
    rm = pd.read_csv(REGION_PATH)
    rm.to_sql("region", conn, if_exists="append", index=False)
    print(f"region: {len(rm)}")

    # fire_event — match_level 채움 (Task 3에서 한 매칭 정보 재사용)
    # 간단히 다시 매칭 (match_level 정보)
    import sys
    sys.path.insert(0, str(ROOT))
    from backend.etl import match_helper  # noqa: E402

    ev = pd.read_csv(EVENTS_PATH, dtype=str)
    ev = ev.fillna("")
    region_codes, match_levels = match_helper.match_events(ev, rm)
    ev["region_code"] = region_codes
    ev["match_level"] = match_levels
    # 빈 region_code → NULL (FK는 NULL 허용)
    ev["region_code"] = ev["region_code"].replace("", None)
    ev["match_level"] = ev["match_level"].replace("", None)
    ev["damage_area_ha"] = pd.to_numeric(ev["damage_area_ha"], errors="coerce").fillna(0.0)
    ev["event_id"] = pd.to_numeric(ev["event_id"], errors="coerce").astype(int)
    ev_cols = [
        "event_id", "region_code", "event_started_at", "event_ended_at",
        "sido", "sigungu", "eupmyeon", "dongri",
        "cause_category", "cause_detail", "cause_etc",
        "damage_area_ha", "match_level", "source_file",
    ]
    ev[ev_cols].to_sql("fire_event", conn, if_exists="append", index=False)
    print(f"fire_event: {len(ev)} (matched {(ev['region_code']!='').sum()})")

    # training_window
    tw = pd.read_csv(TW_PATH)
    tw.to_sql("training_window", conn, if_exists="append", index=False)
    print(f"training_window: {len(tw)}")

    conn.commit()

    # 외래키 검증
    cur = conn.cursor()
    cur.execute("PRAGMA foreign_key_check;")
    fk_violations = cur.fetchall()
    print(f"\n외래키 위반: {len(fk_violations)} {'✓' if not fk_violations else '❌'}")

    # 검증
    print("\n=== 검증 ===")
    for tbl in ("region", "fire_event", "training_window", "risk_prediction"):
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        print(f"  {tbl}: {cur.fetchone()[0]}")
    conn.close()
    print(f"\nDB: {DB_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
