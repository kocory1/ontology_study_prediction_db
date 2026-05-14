"""Task 10 — risk_prediction 3h batch 적재 (24h horizon).

622 region × ~3,800 시점 (3시간 grid, 2025-01-01 ~ 2026-05-10) = ~240만 행.
각 시점은 region_dryness_timeseries에서 그날의 dryness를 사용해 시간 가변 추론.

PATCH v4 §9 그대로.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = ROOT / "backend/ml/model.pkl"
THRESH_PATH = ROOT / "backend/ml/threshold.json"
DB_PATH = ROOT / "data/sqlite/fire_risk.db"

KST = timezone(timedelta(hours=9))
GRID_START = datetime(2025, 1, 1, 0, 0, tzinfo=KST)
GRID_END = datetime(2026, 5, 10, 21, 0, tzinfo=KST)
GRID_HOURS = 3
HORIZON = 24

FEATURE_COLS = [
    "reference_month", "reference_hour", "reference_day_of_year",
    "month_sin", "month_cos",
    "hour_sin", "hour_cos",
    "day_of_year_sin", "day_of_year_cos",
    "is_spring_fire_season", "is_winter_dry_season",
    "is_daytime", "is_nighttime",
    "representative_longitude", "representative_latitude",
    "admin_unit_urban_dong", "admin_unit_town_eup", "admin_unit_rural_myeon",
    "forest_interface_signal", "road_access_context_signal",
    "slope_signal", "dryness_class_signal", "settlement_interface_signal",
    "target_window_hours",
]


def time_features(ref: datetime, horizon: int) -> dict:
    return {
        "reference_month": ref.month,
        "reference_hour": ref.hour,
        "reference_day_of_year": ref.timetuple().tm_yday,
        "month_sin": math.sin(2 * math.pi * ref.month / 12),
        "month_cos": math.cos(2 * math.pi * ref.month / 12),
        "hour_sin": math.sin(2 * math.pi * ref.hour / 24),
        "hour_cos": math.cos(2 * math.pi * ref.hour / 24),
        "day_of_year_sin": math.sin(2 * math.pi * ref.timetuple().tm_yday / 366),
        "day_of_year_cos": math.cos(2 * math.pi * ref.timetuple().tm_yday / 366),
        "is_spring_fire_season": int(2 <= ref.month <= 5),
        "is_winter_dry_season": int(ref.month in (11, 12, 1)),
        "is_daytime": int(6 <= ref.hour < 18),
        "is_nighttime": int(not (6 <= ref.hour < 18)),
        "target_window_hours": horizon,
    }


def risk_tier(score: float, recall_t: float, precision_t: float) -> str:
    """3단계 tier — 심각/경계/안전."""
    if score >= precision_t:
        return "high"
    if score >= recall_t:
        return "medium"
    return "low"


def main() -> int:
    model = joblib.load(MODEL_PATH)
    th_j = json.loads(THRESH_PATH.read_text())
    recall_t = float(th_j.get("recall_threshold", th_j["threshold"]))
    precision_t = float(th_j.get("precision_threshold", 0.5))
    print(f"model loaded, recall_t={recall_t:.4f}, precision_t={precision_t:.4f}")

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys = OFF;")  # bulk insert speed
    region = pd.read_sql("SELECT * FROM region", conn)
    region["region_code"] = region["region_code"].astype(str)
    print(f"region: {len(region)}")

    dryness_ts = pd.read_sql(
        "SELECT region_code, reference_date, dryness_class_signal "
        "FROM region_dryness_timeseries",
        conn,
    )
    dryness_ts["region_code"] = dryness_ts["region_code"].astype(str)
    dryness_lookup_by_date: dict[str, dict[str, float]] = {}
    for _, r in dryness_ts.iterrows():
        d = r["reference_date"]
        dryness_lookup_by_date.setdefault(d, {})[r["region_code"]] = float(r["dryness_class_signal"])
    print(f"dryness_ts dates: {len(dryness_lookup_by_date):,}")

    # static fallback
    static_dryness = dict(zip(region["region_code"], region["dryness_class_signal"].astype(float)))

    # 3h grid 시점들
    grid: list[datetime] = []
    cur = GRID_START
    while cur <= GRID_END:
        grid.append(cur)
        cur = cur + timedelta(hours=GRID_HOURS)
    print(f"3h grid 시점: {len(grid):,}")

    # 사전 준비: region 정적 feature 행렬 (시점 변하지 않는 부분)
    region_static = region[[
        "region_code", "representative_longitude", "representative_latitude",
        "admin_unit_urban_dong", "admin_unit_town_eup", "admin_unit_rural_myeon",
        "forest_interface_signal", "road_access_context_signal",
        "slope_signal", "settlement_interface_signal",
    ]].copy()
    n_region = len(region_static)
    static_arr = region_static[[
        "representative_longitude", "representative_latitude",
        "admin_unit_urban_dong", "admin_unit_town_eup", "admin_unit_rural_myeon",
        "forest_interface_signal", "road_access_context_signal",
        "slope_signal", "settlement_interface_signal",
    ]].values.astype(float)
    region_codes = region_static["region_code"].values

    cur = conn.cursor()
    cur.execute("DELETE FROM risk_prediction;")
    conn.commit()

    predicted_at = datetime.now(tz=timezone.utc).isoformat()
    BATCH = 200  # 3h × 200 grid 시점씩 한 번에 추론
    total_inserted = 0
    import time as _t
    t0 = _t.time()

    for batch_start in range(0, len(grid), BATCH):
        batch = grid[batch_start:batch_start + BATCH]
        rows_to_insert: list[tuple] = []
        for ref in batch:
            ref_date = ref.strftime("%Y-%m-%d")
            ref_iso = ref.isoformat()
            tf = time_features(ref, HORIZON)
            # X = 시간 feature 14개 broadcast + region static 9개 + dryness column
            time_arr = np.array([
                tf["reference_month"], tf["reference_hour"], tf["reference_day_of_year"],
                tf["month_sin"], tf["month_cos"], tf["hour_sin"], tf["hour_cos"],
                tf["day_of_year_sin"], tf["day_of_year_cos"],
                tf["is_spring_fire_season"], tf["is_winter_dry_season"],
                tf["is_daytime"], tf["is_nighttime"],
            ])
            # dryness lookup per region
            today_lookup = dryness_lookup_by_date.get(ref_date, {})
            dryness_arr = np.array([
                today_lookup.get(rc, static_dryness.get(rc, 0.5)) for rc in region_codes
            ])
            # FEATURE_COLS 순서대로 X 구성
            X = np.zeros((n_region, len(FEATURE_COLS)))
            X[:, 0:13] = time_arr
            X[:, 13] = static_arr[:, 0]   # representative_longitude
            X[:, 14] = static_arr[:, 1]   # representative_latitude
            X[:, 15] = static_arr[:, 2]   # admin_unit_urban_dong
            X[:, 16] = static_arr[:, 3]   # admin_unit_town_eup
            X[:, 17] = static_arr[:, 4]   # admin_unit_rural_myeon
            X[:, 18] = static_arr[:, 5]   # forest_interface_signal
            X[:, 19] = static_arr[:, 6]   # road_access_context_signal
            X[:, 20] = static_arr[:, 7]   # slope_signal
            X[:, 21] = dryness_arr        # dryness_class_signal (시간 가변)
            X[:, 22] = static_arr[:, 8]   # settlement_interface_signal
            X[:, 23] = HORIZON            # target_window_hours

            probs = model.predict_proba(X)[:, 1]
            tiers = [risk_tier(float(s), recall_t, precision_t) for s in probs]
            for rc, s, t in zip(region_codes, probs, tiers):
                rows_to_insert.append((
                    str(rc), ref_iso, HORIZON,
                    float(s), int(s >= recall_t), t, predicted_at,
                ))

        cur.executemany(
            "INSERT INTO risk_prediction "
            "(region_code, reference_time, target_window_hours, rf_ranking_score, "
            " threshold_passed, risk_tier, predicted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows_to_insert,
        )
        conn.commit()
        total_inserted += len(rows_to_insert)
        elapsed = _t.time() - t0
        eta = elapsed * (len(grid) - (batch_start + BATCH)) / max(batch_start + BATCH, 1)
        print(f"  [{min(batch_start + BATCH, len(grid))}/{len(grid)}] "
              f"inserted {total_inserted:,} | elapsed={elapsed:.0f}s eta={eta:.0f}s")

    cur.execute("SELECT COUNT(*) FROM risk_prediction")
    n = cur.fetchone()[0]
    cur.execute("SELECT MIN(reference_time), MAX(reference_time) FROM risk_prediction")
    rmin, rmax = cur.fetchone()
    cur.execute("SELECT risk_tier, COUNT(*) FROM risk_prediction GROUP BY risk_tier")
    tier_dist = dict(cur.fetchall())
    conn.close()
    print(f"\nrisk_prediction: {n:,}행")
    print(f"  reference_time: {rmin} ~ {rmax}")
    print(f"  tier 분포: {tier_dist}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
