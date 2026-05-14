"""Task 5 — RandomForest 학습 + threshold tuning + test 예측 → risk_prediction 적재.

03번 md 그대로:
  RF(n_estimators=100, max_depth=8, min_samples_split=20, min_samples_leaf=8, seed=20260505)
  val에서 F1 최대 threshold → test 평가 → risk_prediction 적재.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
TW_PATH = ROOT / "data/processed/training_windows.csv"
DB_PATH = ROOT / "data/sqlite/fire_risk.db"
MODEL_PATH = ROOT / "backend/ml/model.pkl"
THRESH_PATH = ROOT / "backend/ml/threshold.json"

SEED = 20260505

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

LABEL_COL = "label_fire_occurred_in_window"


def risk_tier(score: float, threshold: float) -> str:
    if score >= 0.5:
        return "high"
    if score >= max(threshold, 0.3):
        return "medium"
    return "low"


def main() -> int:
    df = pd.read_csv(TW_PATH)
    assert len(FEATURE_COLS) == 24, f"feature count {len(FEATURE_COLS)} ≠ 24"

    train = df[df["split"] == "train"]
    val = df[df["split"] == "val"]
    test = df[df["split"] == "test"]
    print(f"train={len(train)} val={len(val)} test={len(test)}")

    Xtr, ytr = train[FEATURE_COLS].values, train[LABEL_COL].values
    Xv, yv = val[FEATURE_COLS].values, val[LABEL_COL].values
    Xte, yte = test[FEATURE_COLS].values, test[LABEL_COL].values

    model = RandomForestClassifier(
        n_estimators=100,
        max_depth=8,
        min_samples_split=20,
        min_samples_leaf=8,
        random_state=SEED,
        n_jobs=-1,
    )
    model.fit(Xtr, ytr)
    print("학습 완료")

    # threshold tuning on val (F1 max)
    p_val = model.predict_proba(Xv)[:, 1]
    best_t, best_f1 = 0.5, -1.0
    candidates = np.linspace(0.05, 0.95, 91)
    for t in candidates:
        f1 = f1_score(yv, (p_val >= t).astype(int), zero_division=0)
        if f1 > best_f1:
            best_f1, best_t = f1, t
    print(f"val F1 max threshold={best_t:.4f} F1={best_f1:.4f}")

    # test 평가
    p_te = model.predict_proba(Xte)[:, 1]
    pred_te = (p_te >= best_t).astype(int)
    test_metrics = {
        "roc_auc": float(roc_auc_score(yte, p_te)),
        "f1": float(f1_score(yte, pred_te, zero_division=0)),
        "precision": float(precision_score(yte, pred_te, zero_division=0)),
        "recall": float(recall_score(yte, pred_te, zero_division=0)),
        "threshold": float(best_t),
    }
    print(f"\ntest 평가:")
    for k, v in test_metrics.items():
        print(f"  {k}: {v:.4f}")

    # feature importance
    fi = sorted(zip(FEATURE_COLS, model.feature_importances_), key=lambda x: -x[1])
    print("\nfeature importance Top 10:")
    for name, imp in fi[:10]:
        print(f"  {name}: {imp:.4f}")

    # 저장
    joblib.dump(model, MODEL_PATH)
    THRESH_PATH.write_text(json.dumps({
        "threshold": float(best_t),
        "val_f1": float(best_f1),
        "test_metrics": test_metrics,
        "feature_cols": FEATURE_COLS,
        "model_params": model.get_params(),
        "trained_at": datetime.now(tz=timezone.utc).isoformat(),
    }, indent=2, ensure_ascii=False))
    print(f"\n저장: {MODEL_PATH}")
    print(f"저장: {THRESH_PATH}")

    # risk_prediction 적재 (test set 결과)
    predicted_at = datetime.now(tz=timezone.utc).isoformat()
    test_preds = test.copy()
    test_preds["rf_ranking_score"] = p_te
    test_preds["threshold_passed"] = pred_te
    test_preds["risk_tier"] = [risk_tier(s, best_t) for s in p_te]
    test_preds["predicted_at"] = predicted_at

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("DELETE FROM risk_prediction")
    rows = test_preds[[
        "region_code", "reference_time", "target_window_hours",
        "rf_ranking_score", "threshold_passed", "risk_tier", "predicted_at",
    ]].to_records(index=False)
    cur.executemany(
        "INSERT INTO risk_prediction "
        "(region_code, reference_time, target_window_hours, rf_ranking_score, threshold_passed, risk_tier, predicted_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(str(r[0]), str(r[1]), int(r[2]), float(r[3]), int(r[4]), str(r[5]), str(r[6])) for r in rows],
    )
    conn.commit()
    cur.execute("SELECT COUNT(*) FROM risk_prediction")
    print(f"\nrisk_prediction 적재: {cur.fetchone()[0]}건")
    cur.execute("SELECT risk_tier, COUNT(*) FROM risk_prediction GROUP BY risk_tier")
    print("tier 분포:", dict(cur.fetchall()))
    conn.close()

    # 검증 출력
    print("\n=== PLAN.md §7 검증 ===")
    print(f"ROC-AUC ≥ 0.65: {test_metrics['roc_auc']:.4f} {'✓' if test_metrics['roc_auc'] >= 0.65 else '⚠️'}")
    print(f"recall > 0.85:  {test_metrics['recall']:.4f} {'✓' if test_metrics['recall'] > 0.85 else '⚠️'}")
    print(f"threshold ≈ 0.13~0.15: {best_t:.4f} {'✓' if 0.10 <= best_t <= 0.20 else '⚠️ (참고치)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
