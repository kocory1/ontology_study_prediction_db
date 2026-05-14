"""Task 07 — 실효습도(Effective Humidity) 계산.

산림청 산불위험예보 입력. 5일 가중 평균 (감쇠 계수 r=0.7):
  EH(today) = 0.7 × H(today) + 0.21 × H(d-1) + 0.063 × H(d-2)
            + 0.019 × H(d-3) + 0.006 × H(d-4)

EH → dryness_class_signal 매핑 (산림청 등급):
  EH < 30   → 0.90 (매우 높음)
  EH < 50   → 0.65 (높음)
  EH < 65   → 0.40 (보통)
  EH ≥ 65   → 0.15 (낮음)

입력: data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/asos_hourly_2016_2026.csv
출력: data/processed/asos_effective_humidity.csv
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
ONT_ROOT = ROOT.parent
IN_PATH = ONT_ROOT / "data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/asos_hourly_2016_2026.csv"
OUT_PATH = ROOT / "data/processed/asos_effective_humidity.csv"

WEIGHTS = [0.7, 0.21, 0.063, 0.019, 0.006]


def eh_to_dryness(eh: float) -> float:
    if pd.isna(eh):
        return float("nan")
    if eh < 30:
        return 0.90
    if eh < 50:
        return 0.65
    if eh < 65:
        return 0.40
    return 0.15


def main() -> int:
    df = pd.read_csv(IN_PATH, parse_dates=["tm"])
    print(f"입력: {len(df):,}행, station {df['stnId'].nunique()}개")

    df["date"] = df["tm"].dt.date
    daily = df.groupby(["stnId", "date"], as_index=False)["hm"].mean()
    daily = daily.rename(columns={"hm": "h_daily"})
    daily["date"] = pd.to_datetime(daily["date"])
    print(f"일평균 행수: {len(daily):,}")

    out_frames = []
    for stn, g in daily.groupby("stnId"):
        g = g.sort_values("date").reset_index(drop=True)
        # 연속된 날짜로 reindex (중간 빈 날짜는 NaN)
        full_range = pd.date_range(g["date"].min(), g["date"].max(), freq="D")
        g = g.set_index("date").reindex(full_range)
        g["stnId"] = stn
        # 5일 가중 평균
        eh_series = sum(w * g["h_daily"].shift(k) for k, w in enumerate(WEIGHTS))
        g["eh"] = eh_series
        g = g.reset_index().rename(columns={"index": "date"})
        out_frames.append(g[["stnId", "date", "h_daily", "eh"]])

    eh_df = pd.concat(out_frames, ignore_index=True)
    eh_df = eh_df.dropna(subset=["eh"]).copy()
    eh_df["dryness_class_signal"] = eh_df["eh"].apply(eh_to_dryness)
    eh_df["date"] = eh_df["date"].dt.strftime("%Y-%m-%d")

    eh_df = eh_df[["stnId", "date", "h_daily", "eh", "dryness_class_signal"]]
    eh_df.to_csv(OUT_PATH, index=False)

    print(f"\n저장: {OUT_PATH}")
    print(f"  rows: {len(eh_df):,}")
    print(f"  station: {eh_df['stnId'].nunique()}")
    print(f"  date 범위: {eh_df['date'].min()} ~ {eh_df['date'].max()}")
    print(f"  EH range: [{eh_df['eh'].min():.1f}, {eh_df['eh'].max():.1f}]")
    print(f"  dryness 분포: {eh_df['dryness_class_signal'].value_counts().sort_index().to_dict()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
