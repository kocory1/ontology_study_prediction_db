"""FastAPI — fire risk prediction DB API.

라우트:
  GET /regions                                — 622 region 메타
  GET /events?sido=&year=&limit=              — 산불 사건
  GET /predict?region_code=&reference_time=&window=24
  GET /predict/batch?reference_time=&window=24
  GET /geojson?reference_time=&window=24      — 폴리곤 + score
  GET /healthz

uvicorn backend.api.main:app --reload --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data/sqlite/fire_risk.db"
GEOJSON_PATH = ROOT / "data/geojson/regions.geojson"
MODEL_PATH = ROOT / "backend/ml/model.pkl"
THRESH_PATH = ROOT / "backend/ml/threshold.json"
REGION_PATH = ROOT / "data/processed/region_master.csv"

KST = timezone(timedelta(hours=9))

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

app = FastAPI(title="Fire Risk Prediction DB", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@lru_cache(maxsize=1)
def get_model():
    return joblib.load(MODEL_PATH)


@lru_cache(maxsize=1)
def get_threshold() -> float:
    return float(json.loads(THRESH_PATH.read_text())["threshold"])


@lru_cache(maxsize=1)
def get_thresholds() -> dict:
    """3단계 tier 용 두 threshold. recall_threshold + precision_threshold."""
    j = json.loads(THRESH_PATH.read_text())
    recall_t = float(j.get("recall_threshold", j["threshold"]))
    precision_t = float(j.get("precision_threshold", 0.5))
    return {"recall_threshold": recall_t, "precision_threshold": precision_t}


@lru_cache(maxsize=1)
def get_regions() -> pd.DataFrame:
    df = pd.read_csv(REGION_PATH)
    return df


@lru_cache(maxsize=1)
def get_dryness_ts() -> dict[tuple[str, str], float]:
    """(region_code, 'YYYY-MM-DD') → dryness_class_signal lookup.
    region_dryness_timeseries 테이블에서 일괄 로드."""
    conn = sqlite3.connect(str(DB_PATH))
    try:
        rows = conn.execute(
            "SELECT region_code, reference_date, dryness_class_signal "
            "FROM region_dryness_timeseries"
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()
    return {(str(rc), str(d)): float(v) for rc, d, v in rows if v is not None}


@lru_cache(maxsize=1)
def get_geojson() -> dict:
    with GEOJSON_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def parse_ref(ref: str) -> datetime:
    try:
        # accept ISO with or without TZ; assume KST if naive
        if ref.endswith("Z"):
            ref = ref.replace("Z", "+00:00")
        dt = datetime.fromisoformat(ref)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt
    except ValueError as e:
        raise HTTPException(400, f"reference_time 파싱 오류: {e}")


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
    """3단계 tier — 심각(precision threshold)/경계(recall threshold)/안전."""
    if score >= precision_t:
        return "high"
    if score >= recall_t:
        return "medium"
    return "low"


def predict_batch(ref: datetime, horizon: int) -> pd.DataFrame:
    """Return df with region_code + rf_ranking_score + risk_tier for all 622 regions.

    v4: dryness_class_signal은 region_dryness_timeseries에서 (region, ref_date) lookup.
    미매칭 시 region 테이블 정적값 fallback.
    """
    rm = get_regions()
    model = get_model()
    th = get_thresholds()
    recall_t = th["recall_threshold"]
    precision_t = th["precision_threshold"]
    tf = time_features(ref, horizon)
    n = len(rm)

    # v4: 시간 가변 dryness lookup
    dts = get_dryness_ts()
    ref_date = ref.strftime("%Y-%m-%d")
    static_dryness = rm["dryness_class_signal"].values
    region_codes = rm["region_code"].astype(str).values
    dryness_vals = np.array([
        dts.get((rc, ref_date), static_dryness[i])
        for i, rc in enumerate(region_codes)
    ], dtype=float)

    X = pd.DataFrame({
        **{k: [v] * n for k, v in tf.items()},
        "representative_longitude": rm["representative_longitude"].values,
        "representative_latitude": rm["representative_latitude"].values,
        "admin_unit_urban_dong": rm["admin_unit_urban_dong"].values,
        "admin_unit_town_eup": rm["admin_unit_town_eup"].values,
        "admin_unit_rural_myeon": rm["admin_unit_rural_myeon"].values,
        "forest_interface_signal": rm["forest_interface_signal"].values,
        "road_access_context_signal": rm["road_access_context_signal"].values,
        "slope_signal": rm["slope_signal"].values,
        "dryness_class_signal": dryness_vals,
        "settlement_interface_signal": rm["settlement_interface_signal"].values,
    })[FEATURE_COLS]
    scores = model.predict_proba(X.values)[:, 1]
    out = rm[["region_code", "region_name", "sigungu_code", "sigungu_name", "sido_name"]].copy()
    out["region_code"] = out["region_code"].astype(str)
    out["rf_ranking_score"] = scores
    out["threshold_passed"] = (scores >= recall_t).astype(int)
    out["risk_tier"] = [risk_tier(float(s), recall_t, precision_t) for s in scores]
    return out


@app.get("/healthz")
def healthz():
    th = get_thresholds()
    return {
        "ok": True,
        "regions": int(len(get_regions())),
        "threshold": th["recall_threshold"],
        "recall_threshold": th["recall_threshold"],
        "precision_threshold": th["precision_threshold"],
    }


@app.get("/regions")
def regions(sigungu_code: str | None = None, sido: str | None = None):
    rm = get_regions()
    if sigungu_code:
        rm = rm[rm["sigungu_code"].astype(str) == sigungu_code]
    if sido:
        rm = rm[rm["sido_name"].str.contains(sido, na=False)]
    return rm.to_dict(orient="records")


@app.get("/events")
def events(
    sido: str | None = None,
    sigungu: str | None = None,
    year: int | None = None,
    limit: int = Query(500, le=2000),
):
    conn = db()
    where, params = [], []
    if sido:
        where.append("sido = ?")
        params.append(sido)
    if sigungu:
        where.append("sigungu = ?")
        params.append(sigungu)
    if year:
        where.append("substr(event_started_at, 1, 4) = ?")
        params.append(str(year))
    sql = "SELECT * FROM fire_event"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY event_started_at DESC LIMIT ?"
    params.append(limit)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()
    return rows


@app.get("/predict")
def predict(
    region_code: str = Query(...),
    reference_time: str = Query(...),
    window: int = Query(24),
):
    if window not in (6, 24):
        raise HTTPException(400, "window must be 6 or 24")
    ref = parse_ref(reference_time)
    rm = get_regions()
    row = rm[rm["region_code"].astype(str) == region_code]
    if row.empty:
        raise HTTPException(404, f"region_code {region_code} not found")
    df_all = predict_batch(ref, window)
    rec = df_all[df_all["region_code"].astype(str) == region_code].iloc[0]
    th = get_thresholds()
    return {
        "region_code": region_code,
        "region_name": rec["region_name"],
        "sigungu_name": rec["sigungu_name"],
        "reference_time": ref.isoformat(),
        "target_window_hours": window,
        "rf_ranking_score": float(rec["rf_ranking_score"]),
        "threshold_passed": int(rec["threshold_passed"]),
        "risk_tier": rec["risk_tier"],
        "threshold": th["recall_threshold"],
        "recall_threshold": th["recall_threshold"],
        "precision_threshold": th["precision_threshold"],
    }


@app.get("/region/detail")
def region_detail(
    region_code: str = Query(...),
    reference_time: str = Query(...),
    window: int = Query(24),
    compare_offset: str = Query("24h", regex="^(1h|6h|24h)$"),
):
    """단일 region의 현재 시점 + 비교 시점(1h / 6h / 24h 전) 상세.

    응답: region 정적 정보 + 정적 신호 5개 + current/compare 각각의 (score, tier, dryness 등).
    """
    if window not in (6, 24):
        raise HTTPException(400, "window must be 6 or 24")
    ref = parse_ref(reference_time)
    offset_h = {"1h": 1, "6h": 6, "24h": 24}[compare_offset]
    ref_prev = ref - timedelta(hours=offset_h)

    rm = get_regions()
    row = rm[rm["region_code"].astype(str) == region_code]
    if row.empty:
        raise HTTPException(404, f"region_code {region_code} not found")
    r = row.iloc[0]

    def snapshot(at: datetime) -> dict:
        df_all = predict_batch(at, window)
        rec = df_all[df_all["region_code"].astype(str) == region_code].iloc[0]
        dts = get_dryness_ts()
        ref_date = at.strftime("%Y-%m-%d")
        dryness_used = dts.get((region_code, ref_date), float(r["dryness_class_signal"]))
        return {
            "reference_time": at.isoformat(),
            "reference_date": ref_date,
            "rf_ranking_score": float(rec["rf_ranking_score"]),
            "threshold_passed": int(rec["threshold_passed"]),
            "risk_tier": rec["risk_tier"],
            "dryness_class_signal": float(dryness_used),
            "dryness_source": "timeseries" if (region_code, ref_date) in dts else "region_static_fallback",
        }

    cur = snapshot(ref)
    prev = snapshot(ref_prev)
    th = get_thresholds()

    return {
        "region_code": region_code,
        "region_name": r["region_name"],
        "sigungu_name": r["sigungu_name"],
        "sido_name": r["sido_name"],
        "target_window_hours": window,
        "compare_offset_hours": offset_h,
        "static_signals": {
            "forest_interface_signal": float(r["forest_interface_signal"]),
            "road_access_context_signal": float(r["road_access_context_signal"]),
            "slope_signal": float(r["slope_signal"]),
            "settlement_interface_signal": float(r["settlement_interface_signal"]),
            "dryness_class_signal_static": float(r["dryness_class_signal"]),
        },
        "thresholds": {
            "recall_threshold": th["recall_threshold"],
            "precision_threshold": th["precision_threshold"],
        },
        "current": cur,
        "compare": prev,
        "score_delta": cur["rf_ranking_score"] - prev["rf_ranking_score"],
        "tier_changed": cur["risk_tier"] != prev["risk_tier"],
    }


@app.get("/predict/batch")
def predict_batch_route(
    reference_time: str = Query(...),
    window: int = Query(24),
):
    if window not in (6, 24):
        raise HTTPException(400, "window must be 6 or 24")
    ref = parse_ref(reference_time)
    df = predict_batch(ref, window)
    th = get_thresholds()
    return {
        "reference_time": ref.isoformat(),
        "target_window_hours": window,
        "threshold": th["recall_threshold"],
        "recall_threshold": th["recall_threshold"],
        "precision_threshold": th["precision_threshold"],
        "predictions": df[[
            "region_code", "rf_ranking_score", "threshold_passed", "risk_tier",
        ]].to_dict(orient="records"),
    }


@app.get("/geojson")
def geojson(
    reference_time: str = Query(...),
    window: int = Query(24),
):
    if window not in (6, 24):
        raise HTTPException(400, "window must be 6 or 24")
    ref = parse_ref(reference_time)
    df = predict_batch(ref, window).set_index("region_code")
    fc_src = get_geojson()
    feats = []
    th = get_thresholds()
    for f in fc_src["features"]:
        rc = str(f["properties"]["region_code"])
        feat = json.loads(json.dumps(f))  # shallow copy
        if rc in df.index:
            r = df.loc[rc]
            feat["properties"].update({
                "rf_ranking_score": float(r["rf_ranking_score"]),
                "threshold_passed": int(r["threshold_passed"]),
                "risk_tier": r["risk_tier"],
                "reference_time": ref.isoformat(),
                "target_window_hours": window,
            })
        feats.append(feat)
    return {
        "type": "FeatureCollection",
        "features": feats,
        "meta": {
            "reference_time": ref.isoformat(),
            "target_window_hours": window,
            "threshold": th["recall_threshold"],
            "recall_threshold": th["recall_threshold"],
            "precision_threshold": th["precision_threshold"],
        },
    }
