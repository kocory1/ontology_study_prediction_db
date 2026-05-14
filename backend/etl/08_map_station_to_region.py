"""Task 08 — 14 ASOS station → 622 read region nearest neighbor 매핑.

각 region centroid에서 가장 가까운 ASOS station 선정 (KDTree).
도서지역(신안·진도)은 거리 임계 50km 초과 시 경고만 (fallback은 이후 EH NaN으로 자연 처리).

입력:
  data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_gwangju_jeonnam_20260415_20260421/station_master_active_asos_used.csv
  data/processed/region_master.csv
출력: data/processed/region_to_station.csv
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
ONT_ROOT = ROOT.parent
STATION_PATH = ONT_ROOT / "data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_gwangju_jeonnam_20260415_20260421/station_master_active_asos_used.csv"
REGION_PATH = ROOT / "data/processed/region_master.csv"
OUT_PATH = ROOT / "data/processed/region_to_station.csv"

DISTANCE_WARN_KM = 50.0


def haversine_km(lon1, lat1, lon2, lat2) -> float:
    R = 6371.0
    dlon = math.radians(lon2 - lon1)
    dlat = math.radians(lat2 - lat1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(a))


def main() -> int:
    stations = pd.read_csv(STATION_PATH)
    regions = pd.read_csv(REGION_PATH)
    print(f"stations: {len(stations)}, regions: {len(regions)}")

    # KDTree on (lon, lat) — euclidean approx for nearest neighbor (광주·전남 좁은 범위에 OK)
    tree = cKDTree(stations[["longitude", "latitude"]].values)
    region_xy = regions[["representative_longitude", "representative_latitude"]].values
    _, idx = tree.query(region_xy, k=1)

    regions = regions.copy()
    regions["nearest_stnId"] = stations.iloc[idx]["station_id"].values
    regions["nearest_station_name"] = stations.iloc[idx]["station_name"].values
    regions["nearest_station_lon"] = stations.iloc[idx]["longitude"].values
    regions["nearest_station_lat"] = stations.iloc[idx]["latitude"].values

    # 정밀 거리 (haversine km)
    regions["distance_km"] = [
        haversine_km(rlon, rlat, slon, slat)
        for rlon, rlat, slon, slat in zip(
            regions["representative_longitude"],
            regions["representative_latitude"],
            regions["nearest_station_lon"],
            regions["nearest_station_lat"],
        )
    ]

    out = regions[[
        "region_code", "region_name", "sigungu_name", "sido_name",
        "representative_longitude", "representative_latitude",
        "nearest_stnId", "nearest_station_name",
        "nearest_station_lon", "nearest_station_lat",
        "distance_km",
    ]]
    out.to_csv(OUT_PATH, index=False)

    print(f"\n저장: {OUT_PATH}")
    print(f"  거리 분포: min={out['distance_km'].min():.1f}km, "
          f"mean={out['distance_km'].mean():.1f}km, "
          f"max={out['distance_km'].max():.1f}km")
    far = out[out["distance_km"] > DISTANCE_WARN_KM]
    print(f"  거리 {DISTANCE_WARN_KM:.0f}km 초과 region: {len(far)}")
    if len(far):
        print(far[["region_name", "sigungu_name", "nearest_station_name", "distance_km"]].to_string())
    print(f"\n  station별 매칭된 region 수:")
    counts = out.groupby(["nearest_stnId", "nearest_station_name"]).size().reset_index(name="n_regions")
    counts = counts.sort_values("n_regions", ascending=False)
    print(counts.to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
