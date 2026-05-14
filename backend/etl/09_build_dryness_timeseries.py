"""Task 09 — region_dryness_timeseries 테이블 적재.

622 region × ~3,800 일 = ~240만 row. region × date × dryness_class_signal.

입력:
  data/processed/asos_effective_humidity.csv
  data/processed/region_to_station.csv
출력:
  data/processed/region_dryness_timeseries.csv  (CSV)
  data/sqlite/fire_risk.db                       (SQLite 테이블 추가/갱신)
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
EH_PATH = ROOT / "data/processed/asos_effective_humidity.csv"
MAP_PATH = ROOT / "data/processed/region_to_station.csv"
OUT_CSV = ROOT / "data/processed/region_dryness_timeseries.csv"
DB_PATH = ROOT / "data/sqlite/fire_risk.db"

SCHEMA_SQL = """
DROP TABLE IF EXISTS region_dryness_timeseries;

CREATE TABLE region_dryness_timeseries (
    region_code TEXT,
    reference_date TEXT,
    dryness_class_signal REAL,
    eh REAL,
    source_station INTEGER,
    PRIMARY KEY (region_code, reference_date),
    FOREIGN KEY (region_code) REFERENCES region(region_code)
);
CREATE INDEX idx_dryness_time ON region_dryness_timeseries(reference_date);
CREATE INDEX idx_dryness_region ON region_dryness_timeseries(region_code);
"""


def main() -> int:
    eh = pd.read_csv(EH_PATH)
    mapping = pd.read_csv(MAP_PATH)
    print(f"EH rows: {len(eh):,}, mapping rows: {len(mapping)}")

    # region × date × dryness — left join: 모든 region에 모든 date의 EH를 매핑
    ts = mapping[["region_code", "nearest_stnId"]].merge(
        eh[["stnId", "date", "eh", "dryness_class_signal"]],
        left_on="nearest_stnId",
        right_on="stnId",
        how="left",
    )
    ts = ts.rename(columns={"date": "reference_date", "stnId": "source_station"})
    ts = ts[["region_code", "reference_date", "dryness_class_signal", "eh", "source_station"]]
    ts = ts.dropna(subset=["reference_date"])
    print(f"timeseries rows (after join): {len(ts):,}")

    # CSV 저장
    ts.to_csv(OUT_CSV, index=False)
    print(f"저장: {OUT_CSV}")

    # SQLite 적재
    conn = sqlite3.connect(str(DB_PATH))
    conn.executescript(SCHEMA_SQL)
    ts.to_sql("region_dryness_timeseries", conn, if_exists="append", index=False)
    conn.commit()

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM region_dryness_timeseries")
    n = cur.fetchone()[0]
    cur.execute("SELECT MIN(reference_date), MAX(reference_date) FROM region_dryness_timeseries")
    dmin, dmax = cur.fetchone()
    cur.execute("PRAGMA foreign_key_check;")
    fk = cur.fetchall()
    conn.close()

    print(f"\nSQLite region_dryness_timeseries: {n:,}행")
    print(f"  date 범위: {dmin} ~ {dmax}")
    print(f"  FK 위반: {len(fk)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
