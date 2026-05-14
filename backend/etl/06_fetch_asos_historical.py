"""Task 06 — KMA ASOS Historical 시간자료 다운로드 (resume + chunk save).

14 광주·전남 station × 2016-01 ~ 2026-05 (약 1,750 호출).

각 (station, year, month) 호출 후 즉시 jsonl에 append → 프로세스가 중간에 죽어도 손실 없음.
이미 완료된 (station, year, month)는 skip → resume 가능.
모든 호출 끝난 후 jsonl을 csv로 정리.

출력:
  data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/asos_hourly_progress.jsonl
  data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/asos_hourly_2016_2026.csv
"""
from __future__ import annotations

import calendar
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
ONT_ROOT = ROOT.parent
load_dotenv(ROOT / ".env")

KEY = os.environ.get("KMA_ASOS_SERVICE_KEY")
if not KEY:
    print("⚠️ KMA_ASOS_SERVICE_KEY 미설정. .env 확인.", file=sys.stderr)
    raise SystemExit(1)

ENDPOINT = "https://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList"

STATIONS = [156, 165, 168, 169, 170, 174, 252, 258, 259, 260, 261, 262, 266, 268]

START_YEAR, START_MONTH = 2016, 1
END_YEAR, END_MONTH = 2026, 5

OUT_DIR = ONT_ROOT / "data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026"
OUT_DIR.mkdir(parents=True, exist_ok=True)
JSONL_PATH = OUT_DIR / "asos_hourly_progress.jsonl"
DONE_PATH = OUT_DIR / "asos_hourly_done.txt"
OUT_PATH = OUT_DIR / "asos_hourly_2016_2026.csv"

KEEP_COLS = ["tm", "stnId", "ta", "hm", "ws", "rn"]


def log(msg: str):
    print(msg, flush=True)


def fetch_month(stn: int, year: int, month: int) -> list[dict]:
    last_day = calendar.monthrange(year, month)[1]
    params = {
        "serviceKey": KEY,
        "dataType": "JSON",
        "dataCd": "ASOS",
        "dateCd": "HR",
        "startDt": f"{year}{month:02d}01",
        "startHh": "00",
        "endDt": f"{year}{month:02d}{last_day:02d}",
        "endHh": "23",
        "stnIds": str(stn),
        "pageNo": "1",
        "numOfRows": "999",
    }
    r = requests.get(ENDPOINT, params=params, timeout=30)
    r.raise_for_status()
    body = r.json().get("response", {}).get("body", {})
    items = body.get("items", {})
    if not items:
        return []
    item_list = items.get("item", [])
    if isinstance(item_list, dict):
        return [item_list]
    return item_list


def load_done() -> set[tuple[int, int, int]]:
    """이미 완료된 (stn, year, month) 조합."""
    if not DONE_PATH.exists():
        return set()
    done = set()
    with DONE_PATH.open() as f:
        for line in f:
            parts = line.strip().split("\t")
            if len(parts) == 3:
                done.add((int(parts[0]), int(parts[1]), int(parts[2])))
    return done


def main() -> int:
    log(f"ASOS Historical 다운로드 시작 (resume 모드)")
    log(f"  station 수: {len(STATIONS)}")
    log(f"  기간: {START_YEAR}-{START_MONTH:02d} ~ {END_YEAR}-{END_MONTH:02d}")
    months = [(y, m) for y in range(START_YEAR, END_YEAR + 1)
              for m in range(1, 13)
              if not (y == START_YEAR and m < START_MONTH)
              and not (y == END_YEAR and m > END_MONTH)]
    total_calls = len(STATIONS) * len(months)

    done = load_done()
    log(f"  이미 완료: {len(done)} / {total_calls}")
    log(f"  남은 호출: {total_calls - len(done)}")

    failed: list[tuple[int, int, int, str]] = []
    call_n = len(done)
    new_rows = 0
    start_t = time.time()

    with JSONL_PATH.open("a") as jsonl_f, DONE_PATH.open("a") as done_f:
        for stn in STATIONS:
            for y, m in months:
                if (stn, y, m) in done:
                    continue
                call_n += 1
                try:
                    items = fetch_month(stn, y, m)
                    for it in items:
                        jsonl_f.write(json.dumps(it, ensure_ascii=False) + "\n")
                    jsonl_f.flush()
                    done_f.write(f"{stn}\t{y}\t{m}\n")
                    done_f.flush()
                    new_rows += len(items)
                    if call_n % 25 == 0 or call_n == total_calls:
                        elapsed = time.time() - start_t
                        remaining = total_calls - call_n
                        per_call = elapsed / max(call_n - len(done), 1)
                        eta = remaining * per_call
                        log(f"  [{call_n}/{total_calls}] stn {stn} {y}-{m:02d}: "
                            f"{len(items):3d} rows | new_total={new_rows:,} | "
                            f"elapsed={elapsed:.0f}s eta={eta:.0f}s")
                except Exception as e:
                    failed.append((stn, y, m, str(e)[:80]))
                    log(f"  ⚠️ stn {stn} {y}-{m:02d} 실패: {e}")
                time.sleep(0.3)

    log(f"\n다운로드 종료. 신규 행수: {new_rows:,}, 실패: {len(failed)}")

    # jsonl → csv 정리
    log("jsonl → csv 정리 중...")
    rows = []
    with JSONL_PATH.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    log(f"  jsonl total rows: {len(rows):,}")

    if not rows:
        log("⚠️ 수집된 데이터 없음.")
        return 1

    df = pd.DataFrame(rows)
    keep = [c for c in KEEP_COLS if c in df.columns]
    df = df[keep].copy()
    df["tm"] = pd.to_datetime(df["tm"])
    df["stnId"] = pd.to_numeric(df["stnId"], errors="coerce").astype("Int64")
    for c in ["ta", "hm", "ws", "rn"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.drop_duplicates(subset=["stnId", "tm"]).sort_values(["stnId", "tm"]).reset_index(drop=True)
    df.to_csv(OUT_PATH, index=False, encoding="utf-8-sig")

    log(f"\n저장: {OUT_PATH}")
    log(f"  rows: {len(df):,}")
    log(f"  unique stations: {df['stnId'].nunique()}")
    log(f"  time range: {df['tm'].min()} ~ {df['tm'].max()}")
    if "hm" in df.columns:
        log(f"  hm null %: {df['hm'].isna().mean()*100:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
