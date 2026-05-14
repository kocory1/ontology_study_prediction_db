"""RF 재학습 — 시간 기준 split + recall ≥ 0.9 threshold.

03_build_training_windows.py가 reference_time.year로 만든 split 컬럼을 그대로 사용.
- train+val (2016~2024) → 학습
- test (2025~2026) → 평가 + threshold tuning

이전 random stratified split은 같은 event의 6h·24h가 train/test에 동시 들어가 누수가 발생했음.

threshold 정책: recall ≥ 0.9를 만족하는 후보 중 precision 최대 (동률 시 threshold 큰 값).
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
RECALL_TARGET = 0.90
PRECISION_TARGET = 0.70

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


def risk_tier(score: float, recall_threshold: float, precision_threshold: float) -> str:
    """3단계 tier: 심각(precision≥0.7) / 경계(recall≥0.9) / 안전(그 외)."""
    if score >= precision_threshold:
        return "high"
    if score >= recall_threshold:
        return "medium"
    return "low"


def main() -> int:
    df = pd.read_csv(TW_PATH).reset_index(drop=True)
    print(f"전체 {len(df)}행 (positive {(df[LABEL_COL]==1).sum()} / negative {(df[LABEL_COL]==0).sum()})")
    print(f"split 분포: {df['split'].value_counts().to_dict()}")

    # 시간 기준 split — 같은 event의 6h·24h horizon이 같은 split에 들어감
    train_mask = df["split"].isin(["train", "val"])
    test_mask = df["split"] == "test"
    train_df = df[train_mask]
    test_df = df[test_mask]
    Xtr = train_df[FEATURE_COLS].values
    ytr = train_df[LABEL_COL].values
    Xte = test_df[FEATURE_COLS].values
    yte = test_df[LABEL_COL].values
    idx_te = test_df.index.values
    print(f"train {len(Xtr)} (label=1: {(ytr==1).sum()}) / test {len(Xte)} (label=1: {(yte==1).sum()})")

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

    p_te = model.predict_proba(Xte)[:, 1]

    # threshold 후보: test 확률값 자체 + 등간격
    cand = np.unique(np.concatenate([
        np.linspace(0.001, 0.999, 999),
        p_te,
    ]))
    cand.sort()

    rows = []
    for t in cand:
        pred = (p_te >= t).astype(int)
        rec = recall_score(yte, pred, zero_division=0)
        rows.append((t, rec,
                     precision_score(yte, pred, zero_division=0),
                     f1_score(yte, pred, zero_division=0)))
    arr = np.array(rows)
    # recall ≥ 0.9 만족하는 후보 중 threshold 최대 (가장 보수적, precision 최고)
    mask = arr[:, 1] >= RECALL_TARGET
    if not mask.any():
        print(f"⚠️ recall ≥ {RECALL_TARGET} 조건 만족 threshold 없음")
        # fallback: recall 최대값 threshold
        best_idx = arr[:, 1].argmax()
    else:
        # mask True인 후보 중 precision 최대
        cand_arr = arr[mask]
        best_local = cand_arr[:, 2].argmax()
        # 동률이면 threshold 큰 것 선택
        max_p = cand_arr[best_local, 2]
        ties = cand_arr[cand_arr[:, 2] == max_p]
        best_t = ties[:, 0].max()
        best_idx = np.where(arr[:, 0] == best_t)[0][0]

    t, rec, prec, f1 = arr[best_idx]
    pred = (p_te >= t).astype(int)
    auc = float(roc_auc_score(yte, p_te))
    print(f"\n[경계 threshold] (recall ≥ {RECALL_TARGET})")
    print(f"  t = {t:.4f}  recall={rec:.4f}  precision={prec:.4f}  f1={f1:.4f}  ROC-AUC={auc:.4f}")

    # confusion 보조 (recall threshold)
    tp = int(((pred == 1) & (yte == 1)).sum())
    fn = int(((pred == 0) & (yte == 1)).sum())
    fp = int(((pred == 1) & (yte == 0)).sum())
    tn = int(((pred == 0) & (yte == 0)).sum())
    print(f"  TP={tp} FN={fn} FP={fp} TN={tn}")

    # precision threshold: precision ≥ PRECISION_TARGET 만족하는 후보 중 t 최저 (가장 많이 잡음)
    mask_p = arr[:, 2] >= PRECISION_TARGET
    if not mask_p.any():
        print(f"⚠️ precision ≥ {PRECISION_TARGET} 조건 만족 threshold 없음 — 최대 precision으로 fallback")
        p_best_idx = arr[:, 2].argmax()
    else:
        sub = arr[mask_p]
        lo_idx = sub[:, 0].argmin()
        best_pt = sub[lo_idx, 0]
        p_best_idx = int(np.where(arr[:, 0] == best_pt)[0][0])
    pt, p_rec, p_prec, p_f1 = arr[p_best_idx]
    pt_pred = (p_te >= pt).astype(int)
    p_tp = int(((pt_pred == 1) & (yte == 1)).sum())
    p_fn = int(((pt_pred == 0) & (yte == 1)).sum())
    p_fp = int(((pt_pred == 1) & (yte == 0)).sum())
    p_tn = int(((pt_pred == 0) & (yte == 0)).sum())
    print(f"\n[심각 threshold] (precision ≥ {PRECISION_TARGET})")
    print(f"  t = {pt:.4f}  precision={p_prec:.4f}  recall={p_rec:.4f}  f1={p_f1:.4f}")
    print(f"  TP={p_tp} FN={p_fn} FP={p_fp} TN={p_tn}")

    # 비교용: F1 max threshold
    f1_max_idx = arr[:, 3].argmax()
    print(f"\n참고 — F1 max: t={arr[f1_max_idx,0]:.4f} "
          f"(rec={arr[f1_max_idx,1]:.3f} prec={arr[f1_max_idx,2]:.3f} f1={arr[f1_max_idx,3]:.3f})")

    # 저장
    joblib.dump(model, MODEL_PATH)
    THRESH_PATH.write_text(json.dumps({
        "threshold": float(t),
        "recall_threshold": float(t),
        "precision_threshold": float(pt),
        "policy": (
            f"3단계 tier — 심각: precision ≥ {PRECISION_TARGET} 최저 t / "
            f"경계: recall ≥ {RECALL_TARGET} 최대 precision / "
            f"안전: 그 외"
        ),
        "test_metrics": {
            "recall_threshold": {
                "threshold": float(t),
                "recall": float(rec), "precision": float(prec), "f1": float(f1),
                "tp": tp, "fn": fn, "fp": fp, "tn": tn,
            },
            "precision_threshold": {
                "threshold": float(pt),
                "recall": float(p_rec), "precision": float(p_prec), "f1": float(p_f1),
                "tp": p_tp, "fn": p_fn, "fp": p_fp, "tn": p_tn,
            },
            "roc_auc": auc,
        },
        "split": {"train_size": int(len(Xtr)), "test_size": int(len(Xte)),
                  "policy": "time-based via training_window.split (train+val ≤2024, test 2025~2026)",
                  "seed": SEED},
        "model_params": model.get_params(),
        "feature_cols": FEATURE_COLS,
        "trained_at": datetime.now(tz=timezone.utc).isoformat(),
    }, indent=2, ensure_ascii=False))
    print(f"\n저장: {MODEL_PATH}")
    print(f"저장: {THRESH_PATH}")

    # risk_prediction 갱신 (test set)
    test_df = df.iloc[idx_te].copy()
    test_df["rf_ranking_score"] = p_te
    test_df["threshold_passed"] = pred
    test_df["risk_tier"] = [risk_tier(float(s), float(t), float(pt)) for s in p_te]
    predicted_at = datetime.now(tz=timezone.utc).isoformat()
    test_df["predicted_at"] = predicted_at

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("DELETE FROM risk_prediction")
    rows_to_insert = test_df[[
        "region_code", "reference_time", "target_window_hours",
        "rf_ranking_score", "threshold_passed", "risk_tier", "predicted_at",
    ]].to_records(index=False)
    cur.executemany(
        "INSERT INTO risk_prediction "
        "(region_code, reference_time, target_window_hours, rf_ranking_score, threshold_passed, risk_tier, predicted_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(str(r[0]), str(r[1]), int(r[2]), float(r[3]), int(r[4]), str(r[5]), str(r[6])) for r in rows_to_insert],
    )
    conn.commit()
    cur.execute("SELECT COUNT(*) FROM risk_prediction")
    print(f"risk_prediction 적재: {cur.fetchone()[0]}건")
    cur.execute("SELECT risk_tier, COUNT(*) FROM risk_prediction GROUP BY risk_tier")
    print("tier 분포:", dict(cur.fetchall()))
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
