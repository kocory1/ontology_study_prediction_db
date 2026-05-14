"""Task 3 — 학습 데이터 생성 (training_windows.csv).

각 사건 → positive 2개(6h, 24h horizon) × neg 5개씩 = 12 row/event 정도.
24 feature + label + split.

v4: dryness_class_signal은 region_dryness_timeseries에서 (region, reference_date) 매칭.
미매칭 행은 region 테이블 정적 dryness로 fallback.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
EVENTS_PATH = ROOT / "data/processed/fire_events.csv"
REGION_PATH = ROOT / "data/processed/region_master.csv"
DRYNESS_TS_PATH = ROOT / "data/processed/region_dryness_timeseries.csv"
OUT_PATH = ROOT / "data/processed/training_windows.csv"

KST = timezone(timedelta(hours=9))
HORIZONS = [6, 24]
NEG_PER_POS = 5
SEED = 20260505

T_MIN = datetime(2016, 1, 1, 0, 0, tzinfo=KST)
# 오늘(2026-05-10) 기준 — 미래 시점 negative 샘플링 방지
T_MAX = datetime(2026, 5, 10, 23, 59, tzinfo=KST)


def parse_iso(s: str) -> datetime:
    # '2025-12-31T15:56:00+09:00'
    return datetime.fromisoformat(s)


def make_sigungu_lookup(rm: pd.DataFrame) -> dict[tuple[str, str], str]:
    """(sido_short, sigungu_short_or_full) → sigungu_code (5-digit)."""
    lookup: dict[tuple[str, str], str] = {}
    for _, r in rm[["sido_name", "sigungu_name", "sigungu_code"]].drop_duplicates().iterrows():
        sido_short = "광주" if r["sido_name"] == "광주광역시" else "전남"
        full = r["sigungu_name"]
        lookup[(sido_short, full)] = r["sigungu_code"]
        # short keys: '곡성' from '곡성군', '동' from '동구'
        if full.endswith(("시", "군", "구")):
            short = full[:-1]
            lookup[(sido_short, short)] = r["sigungu_code"]
    return lookup


def _s(v) -> str:
    if v is None:
        return ""
    s = str(v)
    if s in ("nan", "None"):
        return ""
    return s.strip()


def match_event_to_region(event_row, sigungu_lookup, region_by_sigungu, region_by_name):
    """Return (region_code, match_level) or (None, None)."""
    sido = _s(event_row.get("sido"))
    sigungu = _s(event_row.get("sigungu"))
    eupmyeon = _s(event_row.get("eupmyeon"))

    # (1) sigungu 매칭 (sido_short + sigungu)
    sigungu_code = sigungu_lookup.get((sido, sigungu))
    if sigungu_code is None:
        return None, None

    candidates = region_by_sigungu.get(sigungu_code, [])

    # (2) 읍면동 exact match within sigungu
    if eupmyeon:
        # exact name match
        for cand in candidates:
            if cand["region_name"] == eupmyeon:
                return cand["region_code"], "emd"
        # suffix-append heuristic
        for suffix in ("면", "읍"):
            target = eupmyeon + suffix
            for cand in candidates:
                if cand["region_name"] == target:
                    return cand["region_code"], "emd"
        # startswith fallback
        for cand in candidates:
            if cand["region_name"].startswith(eupmyeon):
                return cand["region_code"], "emd"

    # (3) sigungu broadcast: 첫 번째 읍면동
    if candidates:
        return candidates[0]["region_code"], "sigungu_only"
    return None, None


def time_features(ref: datetime, horizon: int) -> dict:
    month = ref.month
    hour = ref.hour
    doy = ref.timetuple().tm_yday
    return {
        "reference_month": month,
        "reference_hour": hour,
        "reference_day_of_year": doy,
        "month_sin": math.sin(2 * math.pi * month / 12),
        "month_cos": math.cos(2 * math.pi * month / 12),
        "hour_sin": math.sin(2 * math.pi * hour / 24),
        "hour_cos": math.cos(2 * math.pi * hour / 24),
        "day_of_year_sin": math.sin(2 * math.pi * doy / 366),
        "day_of_year_cos": math.cos(2 * math.pi * doy / 366),
        "is_spring_fire_season": int(2 <= month <= 5),
        "is_winter_dry_season": int(month in (11, 12, 1)),
        "is_daytime": int(6 <= hour < 18),
        "is_nighttime": int(not (6 <= hour < 18)),
        "target_window_hours": horizon,
    }


def split_by_year(year: int) -> str:
    if year <= 2023:
        return "train"
    if year == 2024:
        return "val"
    return "test"


def main() -> int:
    random.seed(SEED)
    rng = np.random.default_rng(SEED)

    events = pd.read_csv(EVENTS_PATH, dtype=str)
    rm = pd.read_csv(REGION_PATH, dtype=str)
    # numeric region cols
    for c in [
        "representative_longitude", "representative_latitude",
        "forest_interface_signal", "road_access_context_signal",
        "slope_signal", "dryness_class_signal", "settlement_interface_signal",
    ]:
        rm[c] = pd.to_numeric(rm[c], errors="coerce")
    for c in ["admin_unit_urban_dong", "admin_unit_town_eup", "admin_unit_rural_myeon"]:
        rm[c] = pd.to_numeric(rm[c], errors="coerce").astype(int)

    region_by_code = {r["region_code"]: r for _, r in rm.iterrows()}

    # v4: dryness 시계열 (region_code, reference_date) → dryness_class_signal
    dryness_ts_lookup: dict[tuple[str, str], float] = {}
    if DRYNESS_TS_PATH.exists():
        dts = pd.read_csv(DRYNESS_TS_PATH, dtype={"region_code": str, "reference_date": str})
        dts["dryness_class_signal"] = pd.to_numeric(dts["dryness_class_signal"], errors="coerce")
        dts = dts.dropna(subset=["dryness_class_signal"])
        for _, r in dts.iterrows():
            dryness_ts_lookup[(r["region_code"], r["reference_date"])] = float(r["dryness_class_signal"])
        print(f"dryness_timeseries lookup: {len(dryness_ts_lookup):,}")
    else:
        print(f"⚠️ {DRYNESS_TS_PATH} 없음. 정적 dryness만 사용 (v3 mode).")

    # sigungu lookup + region grouping
    sigungu_lookup = make_sigungu_lookup(rm)
    region_by_sigungu: dict[str, list] = {}
    for _, r in rm.iterrows():
        region_by_sigungu.setdefault(r["sigungu_code"], []).append({
            "region_code": r["region_code"], "region_name": r["region_name"],
        })

    # 사건 → region_code 매칭
    matched: list[dict] = []
    match_levels = {"emd": 0, "sigungu_only": 0, "fail": 0}
    for _, ev in events.iterrows():
        rc, lvl = match_event_to_region(ev, sigungu_lookup, region_by_sigungu, None)
        if rc is None:
            match_levels["fail"] += 1
            continue
        match_levels[lvl] += 1
        matched.append({
            "event_id": ev["event_id"],
            "region_code": rc,
            "match_level": lvl,
            "event_started_at": ev["event_started_at"],
        })
    print(f"매칭: emd={match_levels['emd']} sigungu_only={match_levels['sigungu_only']} fail={match_levels['fail']}")

    # event-region-time set: positive window 충돌 회피용
    event_set: set[tuple[str, int, int]] = set()  # (region_code, event_epoch_hour, _)

    pos_rows: list[dict] = []
    for m in matched:
        try:
            t_event = parse_iso(m["event_started_at"])
        except ValueError:
            continue
        rc = m["region_code"]
        # positive: target = [t_event - h, t_event], reference = target_start
        for h in HORIZONS:
            ref = t_event - timedelta(hours=h)
            if ref < T_MIN or ref > T_MAX:
                continue
            pos_rows.append({
                "region_code": rc,
                "reference_time": ref,
                "horizon": h,
                "label": 1,
                "event_id": m["event_id"],
                "match_level": m["match_level"],
            })
            # mark: this region had an event in [ref, ref+h]
            event_set.add((rc, t_event.year, t_event.month, t_event.day, t_event.hour))
    print(f"positive: {len(pos_rows)}")

    # 빠른 충돌 체크용: region별 사건 시각 set
    region_event_times: dict[str, list[datetime]] = {}
    for m in matched:
        try:
            t = parse_iso(m["event_started_at"])
        except ValueError:
            continue
        region_event_times.setdefault(m["region_code"], []).append(t)

    def has_event_in_window(region_code: str, ref: datetime, horizon: int) -> bool:
        end = ref + timedelta(hours=horizon)
        for t in region_event_times.get(region_code, []):
            if ref <= t <= end:
                return True
        return False

    region_codes = list(region_by_code.keys())
    total_minutes = int((T_MAX - T_MIN).total_seconds() / 60)

    neg_rows: list[dict] = []
    for p in pos_rows:
        for _ in range(NEG_PER_POS):
            for _attempt in range(50):
                rc = region_codes[rng.integers(0, len(region_codes))]
                offset_min = int(rng.integers(0, total_minutes))
                ref = T_MIN + timedelta(minutes=offset_min)
                # round to hour
                ref = ref.replace(minute=0, second=0, microsecond=0)
                horizon = HORIZONS[rng.integers(0, len(HORIZONS))]
                if not has_event_in_window(rc, ref, horizon):
                    neg_rows.append({
                        "region_code": rc,
                        "reference_time": ref,
                        "horizon": horizon,
                        "label": 0,
                        "event_id": "",
                        "match_level": "",
                    })
                    break
    print(f"negative: {len(neg_rows)}")

    all_rows = pos_rows + neg_rows

    # Build feature rows
    dryness_ts_hits = 0
    dryness_fallback = 0
    out: list[dict] = []
    for i, w in enumerate(all_rows, start=1):
        rc = w["region_code"]
        r = region_by_code[rc]
        ref = w["reference_time"]
        h = w["horizon"]
        target_start = ref
        target_end = ref + timedelta(hours=h)
        feat = time_features(ref, h)
        # v4: dryness 시계열 lookup, fallback to region static
        ref_date = ref.strftime("%Y-%m-%d")
        dryness_val = dryness_ts_lookup.get((rc, ref_date))
        if dryness_val is not None:
            dryness_ts_hits += 1
        else:
            dryness_val = float(r["dryness_class_signal"])
            dryness_fallback += 1
        out.append({
            "row_id": i,
            "region_code": rc,
            "reference_time": ref.isoformat(),
            "target_start_time": target_start.isoformat(),
            "target_end_time": target_end.isoformat(),
            **feat,
            "representative_longitude": float(r["representative_longitude"]),
            "representative_latitude": float(r["representative_latitude"]),
            "admin_unit_urban_dong": int(r["admin_unit_urban_dong"]),
            "admin_unit_town_eup": int(r["admin_unit_town_eup"]),
            "admin_unit_rural_myeon": int(r["admin_unit_rural_myeon"]),
            "forest_interface_signal": float(r["forest_interface_signal"]),
            "road_access_context_signal": float(r["road_access_context_signal"]),
            "slope_signal": float(r["slope_signal"]),
            "dryness_class_signal": dryness_val,
            "settlement_interface_signal": float(r["settlement_interface_signal"]),
            "label_fire_occurred_in_window": w["label"],
            "split": split_by_year(ref.year),
        })

    if dryness_ts_lookup:
        total = dryness_ts_hits + dryness_fallback
        print(f"\ndryness 매칭: timeseries {dryness_ts_hits} / fallback {dryness_fallback} "
              f"({100*dryness_ts_hits/total:.1f}% 시간 가변)")

    df = pd.DataFrame(out)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_PATH, index=False)
    print(f"\n저장: {OUT_PATH} ({len(df)}행)")

    # 검증
    print("\n=== 검증 ===")
    print(f"positive: {(df['label_fire_occurred_in_window']==1).sum()}")
    print(f"negative: {(df['label_fire_occurred_in_window']==0).sum()}")
    print(f"horizon 분포: {df['target_window_hours'].value_counts().to_dict()}")
    print(f"split 분포: {df['split'].value_counts().to_dict()}")
    feat_cols = [
        "reference_month", "reference_hour", "reference_day_of_year",
        "month_sin", "month_cos", "hour_sin", "hour_cos",
        "day_of_year_sin", "day_of_year_cos",
        "is_spring_fire_season", "is_winter_dry_season",
        "is_daytime", "is_nighttime",
        "representative_longitude", "representative_latitude",
        "admin_unit_urban_dong", "admin_unit_town_eup", "admin_unit_rural_myeon",
        "forest_interface_signal", "road_access_context_signal",
        "slope_signal", "dryness_class_signal", "settlement_interface_signal",
        "target_window_hours",
    ]
    print(f"feature 개수: {len(feat_cols)} (목표 24)")
    null_count = df[feat_cols].isna().sum().sum()
    print(f"24 feature null 합: {null_count} {'✓' if null_count == 0 else '❌'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
