"""Task 6 — regions.geojson + RF 모델 → regions_with_score.geojson.

곡성 2026-01-22 14:00 KST 기준, 622 region 모두에 inference.
시간 슬라이더 dynamic은 FastAPI에서 처리.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
GEOJSON_IN = ROOT / "data/geojson/regions.geojson"
GEOJSON_OUT = ROOT / "data/geojson/regions_with_score.geojson"
REGION_PATH = ROOT / "data/processed/region_master.csv"
MODEL_PATH = ROOT / "backend/ml/model.pkl"
THRESH_PATH = ROOT / "backend/ml/threshold.json"

KST = timezone(timedelta(hours=9))
# 곡성 사건 시각 — PLAN.md §8 검증용
DEMO_REFERENCE = datetime(2026, 1, 22, 14, 0, tzinfo=KST)
DEMO_HORIZON = 24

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


def risk_tier(score: float, threshold: float) -> str:
    if score >= 0.5:
        return "high"
    if score >= max(threshold, 0.3):
        return "medium"
    return "low"


def main() -> int:
    with GEOJSON_IN.open(encoding="utf-8") as f:
        fc = json.load(f)

    rm = pd.read_csv(REGION_PATH)
    model = joblib.load(MODEL_PATH)
    thresh_json = json.loads(THRESH_PATH.read_text())
    threshold = float(thresh_json["threshold"])

    tf = time_features(DEMO_REFERENCE, DEMO_HORIZON)
    # Build feature matrix for 622 regions
    X = pd.DataFrame({
        **{k: [v] * len(rm) for k, v in tf.items()},
        "representative_longitude": rm["representative_longitude"].values,
        "representative_latitude": rm["representative_latitude"].values,
        "admin_unit_urban_dong": rm["admin_unit_urban_dong"].values,
        "admin_unit_town_eup": rm["admin_unit_town_eup"].values,
        "admin_unit_rural_myeon": rm["admin_unit_rural_myeon"].values,
        "forest_interface_signal": rm["forest_interface_signal"].values,
        "road_access_context_signal": rm["road_access_context_signal"].values,
        "slope_signal": rm["slope_signal"].values,
        "dryness_class_signal": rm["dryness_class_signal"].values,
        "settlement_interface_signal": rm["settlement_interface_signal"].values,
    })[FEATURE_COLS]
    scores = model.predict_proba(X.values)[:, 1]

    pred_by_region: dict[str, dict] = {}
    for i, rc in enumerate(rm["region_code"].astype(str).values):
        s = float(scores[i])
        pred_by_region[rc] = {
            "reference_time": DEMO_REFERENCE.isoformat(),
            "target_window_hours": DEMO_HORIZON,
            "rf_ranking_score": s,
            "threshold_passed": int(s >= threshold),
            "risk_tier": risk_tier(s, threshold),
        }

    matched = 0
    for feat in fc["features"]:
        rc = str(feat["properties"]["region_code"])
        pred = pred_by_region.get(rc)
        if pred:
            feat["properties"].update(pred)
            matched += 1

    with GEOJSON_OUT.open("w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False)

    size_mb = GEOJSON_OUT.stat().st_size / 1024 / 1024
    print(f"저장: {GEOJSON_OUT} ({size_mb:.2f} MB)")
    print(f"reference_time: {DEMO_REFERENCE.isoformat()} (horizon {DEMO_HORIZON}h)")
    print(f"매칭: {matched} / {len(fc['features'])}")
    # tier 분포
    tiers = [feat["properties"]["risk_tier"] for feat in fc["features"]]
    from collections import Counter
    print(f"tier 분포: {dict(Counter(tiers))}")
    # 곡성 검증
    gokseong = [f for f in fc["features"] if f["properties"].get("sigungu_name") == "곡성군"]
    print(f"\n곡성군 {len(gokseong)}개 읍면 score:")
    for g in gokseong:
        p = g["properties"]
        print(f"  {p['region_name']}: {p['rf_ranking_score']:.3f} ({p['risk_tier']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
