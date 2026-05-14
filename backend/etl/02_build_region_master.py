"""Task 2 (v3) — 행정구역 마스터 + 정적 신호 5개 + GeoJSON.

v3 변경: ROAD/FUEL/SETTLEMENT를 sigungu broadcast → emd 직접 매칭 + sigungu fallback.
- ROAD/FUEL: ADMIN 8자리 + "00" → 10자리 법정동 (mock과 직접 join, 99.5% 매칭)
- SETTLEMENT: (sigungu_name, region_name) 이름 매칭 (POPULATION 419 행정동, 일부 sigungu fallback)
- DRYNESS, SLOPE: 변경 없음 (sigungu 단위 유지)

24 feature 체계는 그대로. 컬럼명·개수 변경 없음.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata
from shapely import wkb
from shapely.geometry import mapping

# Allow `from backend...` imports
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.const.slope_dict import (  # noqa: E402
    CLASS_TO_SCORE,
    SIGUNGU_SLOPE_CLASS,
    normalize_sigungu_name,
)

ROOT = Path(__file__).resolve().parents[2]
ONT_ROOT = ROOT.parent  # /Users/mspark/workspace/ontology

ADMIN_PATH = ONT_ROOT / "data/raw/SOURCE_ADMIN_BOUNDARIES/snapshots/full/LP_AA_EMD_gwangju_jeonnam.csv"
FORECAST_PATH = ONT_ROOT / "data/raw/SOURCE_OFFICIAL_FIRE_RISK_FORECAST/snapshots/live_live_20260501T020000/live_fire_risk_sigungu.csv"
ROAD_PATH = ONT_ROOT / "data/mock/SOURCE_ROAD_ACCESS_CONSTRAINTS/scenario_baseline/road_access_constraints.csv"
FUEL_PATH = ONT_ROOT / "data/mock/SOURCE_SURFACE_FUEL_CONDITION/scenario_baseline/surface_fuel_condition_mock.csv"
POP_AGE_PATH = ONT_ROOT / "data/raw/SOURCE_POPULATION_STATISTICS/snapshots/full_gwangju_jeonnam_20260331/age_gender_haengjeongdong_gj_jn_20260331.csv"

OUT_REGION_CSV = ROOT / "data/processed/region_master.csv"
OUT_GEOJSON = ROOT / "data/geojson/regions.geojson"

ROAD_TO_SCORE = {"accessible": 0.15, "limited_turnaround": 0.50, "restricted": 0.85}
FUEL_TO_SCORE = {"low": 0.20, "medium": 0.50, "high": 0.80}


def classify_admin_unit(name: str) -> str:
    if name.endswith("읍"):
        return "town_eup"
    if name.endswith("면"):
        return "rural_myeon"
    return "urban_dong"


def admin_unit_flags(unit: str) -> tuple[int, int, int]:
    return (
        int(unit == "urban_dong"),
        int(unit == "town_eup"),
        int(unit == "rural_myeon"),
    )


# ── DRYNESS / SLOPE — sigungu 단위 (변경 없음) ──────────────────────────

def build_dryness_by_sigungu() -> pd.DataFrame:
    df = pd.read_csv(FORECAST_PATH, dtype=str)
    df["max_risk_index"] = pd.to_numeric(df["max_risk_index"], errors="coerce")
    df["dryness_class_signal"] = (df["max_risk_index"] / 100.0).clip(0.0, 1.0)
    out = df[["sigungu_code", "sigungu_name", "sido_name", "dryness_class_signal"]].copy()
    print(f"  dryness: {len(out)} sigungu")
    return out


# ── ROAD/FUEL — emd 직접 매칭 (1차) + sigungu fallback (2차) ────────────

def build_road_by_emd() -> pd.DataFrame:
    """ROAD_ACCESS_CONSTRAINTS mock — 읍면동(10자리)별 access_constraint_class → 0~1."""
    df = pd.read_csv(ROAD_PATH, dtype=str)
    df["score"] = df["access_constraint_class"].map(ROAD_TO_SCORE)
    if df["score"].isna().any():
        unknown = df.loc[df["score"].isna(), "access_constraint_class"].unique()
        print(f"  ⚠️ road unknown classes: {unknown}", file=sys.stderr)
    # 한 읍면동에 여러 segment가 있을 수 있어 worst-case(max) 사용. mock은 실측 1:1.
    out = (
        df.groupby("region_code", as_index=False)["score"]
        .max()
        .rename(columns={"score": "road_access_context_signal", "region_code": "region_code_10"})
    )
    print(f"  road emd: {len(out)} 읍면동")
    return out


def build_road_by_sigungu() -> pd.DataFrame:
    df = pd.read_csv(ROAD_PATH, dtype=str)
    df["score"] = df["access_constraint_class"].map(ROAD_TO_SCORE)
    out = (
        df.groupby("sigungu_code", as_index=False)["score"]
        .mean()
        .rename(columns={"score": "road_access_context_signal_fb"})
    )
    return out


def build_fuel_by_emd() -> pd.DataFrame:
    df = pd.read_csv(FUEL_PATH, dtype=str)
    df["score"] = df["surface_fuel_load_class"].map(FUEL_TO_SCORE)
    if df["score"].isna().any():
        unknown = df.loc[df["score"].isna(), "surface_fuel_load_class"].unique()
        print(f"  ⚠️ fuel unknown classes: {unknown}", file=sys.stderr)
    out = (
        df.groupby("region_code", as_index=False)["score"]
        .max()
        .rename(columns={"score": "forest_interface_signal", "region_code": "region_code_10"})
    )
    print(f"  fuel emd: {len(out)} 읍면동")
    return out


def build_fuel_by_sigungu() -> pd.DataFrame:
    df = pd.read_csv(FUEL_PATH, dtype=str)
    df["sigungu_code"] = df["region_code"].str[:5]
    df["score"] = df["surface_fuel_load_class"].map(FUEL_TO_SCORE)
    out = (
        df.groupby("sigungu_code", as_index=False)["score"]
        .mean()
        .rename(columns={"score": "forest_interface_signal_fb"})
    )
    return out


# ── POPULATION — (sigungu_name, region_name) 이름 매칭 + sigungu fallback ──

def build_population_by_emd_name(sigungu_meta: pd.DataFrame) -> pd.DataFrame:
    """POPULATION 419 행정동 단위. sido + sigungu_name + region_name 키로 ADMIN과 매칭.

    행정안전부 행정동 코드 시스템(2911...)이 ADMIN의 행정구역코드(8자리+'00')와 직접 호환되지 않아
    이름 기반 매칭으로 보강. 일부 행정동은 ADMIN 여러 법정동을 커버하는 1:N 관계라 이름 일치 행만 emd 신호 부여.
    """
    df = pd.read_csv(POP_AGE_PATH, encoding="cp949", dtype=str)
    df["계"] = pd.to_numeric(df["계"], errors="coerce").fillna(0.0)
    # 같은 (sido, sigungu, name) 중복 시 합산 (보통 1행)
    pop_named = (
        df.groupby(["시도명", "시군구명", "읍면동명"], as_index=False)["계"]
        .sum()
        .rename(columns={"시도명": "sido_name", "시군구명": "sigungu_name",
                         "읍면동명": "region_name", "계": "population"})
    )
    print(f"  population emd-name: {len(pop_named)} 행정동")
    return pop_named


def build_population_by_sigungu() -> pd.DataFrame:
    df = pd.read_csv(POP_AGE_PATH, encoding="cp949", dtype=str)
    df["sigungu_code"] = df["행정기관코드"].str[:5]
    df["계"] = pd.to_numeric(df["계"], errors="coerce").fillna(0.0)
    out = df.groupby("sigungu_code", as_index=False)["계"].sum().rename(
        columns={"계": "sigungu_population"}
    )
    return out


def main() -> int:
    OUT_REGION_CSV.parent.mkdir(parents=True, exist_ok=True)
    OUT_GEOJSON.parent.mkdir(parents=True, exist_ok=True)

    # 1. ADMIN
    print("Step 1: ADMIN_BOUNDARIES")
    adm = pd.read_csv(ADMIN_PATH, encoding="cp949", dtype=str)
    print(f"  {len(adm)} polygons")

    geometries: list[dict] = []
    centroids: list[tuple[float, float]] = []
    for _, row in adm.iterrows():
        geom = wkb.loads(bytes.fromhex(row["공간정보"]))
        geometries.append(geom)
        centroids.append((geom.centroid.x, geom.centroid.y))
    adm["representative_longitude"] = [c[0] for c in centroids]
    adm["representative_latitude"] = [c[1] for c in centroids]
    units = adm["읍면동명"].apply(classify_admin_unit)
    adm["admin_unit"] = units
    flags = units.apply(lambda u: admin_unit_flags(u)).tolist()
    adm["admin_unit_urban_dong"] = [f[0] for f in flags]
    adm["admin_unit_town_eup"] = [f[1] for f in flags]
    adm["admin_unit_rural_myeon"] = [f[2] for f in flags]
    adm = adm.rename(columns={
        "읍면동코드": "region_code",
        "읍면동명": "region_name",
        "객체시군구코드": "sigungu_code",
    })
    # v3: 8자리 + "00" → 10자리 법정동 형식 (ROAD/FUEL mock과 join용)
    adm["region_code_10"] = adm["region_code"].astype(str) + "00"

    # 2. sigungu master (DRYNESS + name + slope)
    print("Step 2: sigungu master (dryness + slope)")
    dryness = build_dryness_by_sigungu()
    sigungu_meta = dryness[["sigungu_code", "sigungu_name", "sido_name"]].drop_duplicates().copy()
    sigungu_meta["slope_signal"] = sigungu_meta["sigungu_name"].apply(
        lambda n: CLASS_TO_SCORE[SIGUNGU_SLOPE_CLASS.get(normalize_sigungu_name(n), "medium")]
    )
    print(f"  sigungu master: {len(sigungu_meta)}")

    # 3. ROAD — emd 직접 매칭 (1차)
    print("Step 3: ROAD emd direct match (1차)")
    road_emd = build_road_by_emd()
    adm = adm.merge(road_emd, on="region_code_10", how="left")

    # 4. FUEL — emd 직접 매칭 (1차)
    print("Step 4: FUEL emd direct match (1차)")
    fuel_emd = build_fuel_by_emd()
    adm = adm.merge(fuel_emd, on="region_code_10", how="left")

    # 5. POPULATION — (sido, sigungu_name, region_name) 이름 매칭 (1차)
    print("Step 5: POPULATION emd name match (1차)")
    # ADMIN에 sigungu_name + sido_name 임시 부여
    adm = adm.merge(sigungu_meta[["sigungu_code", "sigungu_name", "sido_name"]],
                    on="sigungu_code", how="left")
    pop_emd = build_population_by_emd_name(sigungu_meta)
    adm = adm.merge(pop_emd, on=["sido_name", "sigungu_name", "region_name"], how="left")

    # 6. Sigungu fallback (미매칭 보완)
    print("Step 6: sigungu fallback")
    road_sg = build_road_by_sigungu()
    fuel_sg = build_fuel_by_sigungu()
    pop_sg = build_population_by_sigungu()

    adm = adm.merge(road_sg, on="sigungu_code", how="left")
    adm = adm.merge(fuel_sg, on="sigungu_code", how="left")
    adm = adm.merge(pop_sg, on="sigungu_code", how="left")

    # match_status + 최종값 채우기
    adm["road_match_status"] = np.where(
        adm["road_access_context_signal"].notna(), "emd_direct", "sigungu_fallback"
    )
    adm["road_access_context_signal"] = adm["road_access_context_signal"].fillna(
        adm["road_access_context_signal_fb"]
    )

    adm["forest_match_status"] = np.where(
        adm["forest_interface_signal"].notna(), "emd_direct", "sigungu_fallback"
    )
    adm["forest_interface_signal"] = adm["forest_interface_signal"].fillna(
        adm["forest_interface_signal_fb"]
    )

    # SETTLEMENT — emd 매칭된 행은 ADMIN per-row population 사용,
    # 미매칭은 sigungu 인구 / sigungu region 수로 대체 (균등 분배)
    sigungu_region_count = adm.groupby("sigungu_code").size().rename("sigungu_n_region")
    adm = adm.merge(sigungu_region_count, on="sigungu_code", how="left")
    adm["population_resolved"] = adm["population"].fillna(
        adm["sigungu_population"] / adm["sigungu_n_region"]
    )
    adm["settlement_match_status"] = np.where(
        adm["population"].notna(), "haengjeong_name_match", "sigungu_fallback"
    )
    # 622 단위 percentile rank
    adm["settlement_interface_signal"] = (
        rankdata(adm["population_resolved"].fillna(0.0)) / len(adm)
    )

    # DRYNESS — sigungu broadcast (변경 없음)
    adm = adm.merge(dryness[["sigungu_code", "dryness_class_signal"]], on="sigungu_code", how="left")
    # SLOPE — sigungu_meta에 이미 있음
    adm = adm.merge(sigungu_meta[["sigungu_code", "slope_signal"]], on="sigungu_code", how="left")

    if adm["dryness_class_signal"].isna().any():
        miss = adm[adm["dryness_class_signal"].isna()]["sigungu_code"].unique()
        print(f"  ⚠️ unmatched sigungu_code: {miss}", file=sys.stderr)

    merged = adm

    # 출처 컬럼
    merged["forest_interface_source"] = "SURFACE_FUEL_CONDITION_mock"
    merged["road_access_source"] = "ROAD_ACCESS_CONSTRAINTS_mock"
    merged["slope_source"] = "sigungu_dict_v1"
    merged["dryness_source"] = "OFFICIAL_FIRE_RISK_FORECAST"
    merged["settlement_source"] = "POPULATION_STATISTICS"

    # CSV 저장 (v3에서 match_status 3개 컬럼 추가)
    csv_cols = [
        "region_code", "region_name", "sigungu_code", "sigungu_name", "sido_name",
        "admin_unit", "admin_unit_urban_dong", "admin_unit_town_eup", "admin_unit_rural_myeon",
        "representative_longitude", "representative_latitude",
        "forest_interface_signal", "road_access_context_signal",
        "slope_signal", "dryness_class_signal", "settlement_interface_signal",
        "forest_interface_source", "road_access_source",
        "slope_source", "dryness_source", "settlement_source",
        "forest_match_status", "road_match_status", "settlement_match_status",
    ]
    merged[csv_cols].to_csv(OUT_REGION_CSV, index=False, encoding="utf-8")
    print(f"\n저장: {OUT_REGION_CSV} ({len(merged)}행)")

    # GeoJSON
    print("\nStep 7b: GeoJSON simplify(tolerance=0.001)")
    features = []
    for i, row in merged.reset_index(drop=True).iterrows():
        geom = geometries[i]
        simplified = geom.simplify(tolerance=0.001, preserve_topology=True)
        feat = {
            "type": "Feature",
            "geometry": mapping(simplified),
            "properties": {
                "region_code": row["region_code"],
                "region_name": row["region_name"],
                "sigungu_code": row["sigungu_code"],
                "sigungu_name": row["sigungu_name"],
                "sido_name": row["sido_name"],
                "centroid_lon": row["representative_longitude"],
                "centroid_lat": row["representative_latitude"],
            },
        }
        features.append(feat)
    fc = {"type": "FeatureCollection", "features": features}
    with OUT_GEOJSON.open("w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False)
    size_mb = OUT_GEOJSON.stat().st_size / 1024 / 1024
    print(f"저장: {OUT_GEOJSON} ({size_mb:.2f} MB, {len(features)} features)")

    # 검증 (v3)
    print("\n=== 검증 (v3) ===")
    print(f"622행: {len(merged)} {'✓' if len(merged) == 622 else '❌'}")
    print(f"sigungu 27개: {merged['sigungu_code'].nunique()} {'✓' if merged['sigungu_code'].nunique() == 27 else '⚠️'}")
    for c in ["forest_interface_signal", "road_access_context_signal", "slope_signal",
              "dryness_class_signal", "settlement_interface_signal"]:
        s = merged[c]
        unique_n = s.nunique()
        ok_range = (s.min() >= 0) and (s.max() <= 1)
        ok_null = s.isna().sum() == 0
        v2_n = {"forest_interface_signal": 27, "road_access_context_signal": 27,
                "settlement_interface_signal": 27, "dryness_class_signal": 27,
                "slope_signal": 3}.get(c, 0)
        improved = "🚀" if unique_n > v2_n else "≈"
        print(f"  {c}: range=[{s.min():.3f}, {s.max():.3f}] unique={unique_n} (v2: {v2_n}) {improved} null={s.isna().sum()} {'✓' if ok_range and ok_null else '❌'}")

    print("\nmatch_status 분포:")
    for prefix in ["forest", "road", "settlement"]:
        col = f"{prefix}_match_status"
        counts = merged[col].value_counts().to_dict()
        emd = counts.get("emd_direct", 0) + counts.get("haengjeong_name_match", 0)
        ratio = 100 * emd / len(merged)
        print(f"  {prefix}: {counts} → emd 비율 {ratio:.1f}%")

    lon_min, lon_max = merged["representative_longitude"].min(), merged["representative_longitude"].max()
    lat_min, lat_max = merged["representative_latitude"].min(), merged["representative_latitude"].max()
    print(f"\ncentroid lon=[{lon_min:.3f}, {lon_max:.3f}] lat=[{lat_min:.3f}, {lat_max:.3f}]")
    print(f"GeoJSON < 5MB: {'✓' if size_mb < 5 else '❌'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
