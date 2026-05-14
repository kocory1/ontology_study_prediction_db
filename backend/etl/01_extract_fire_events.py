"""Task 1 — 산불 사건 추출.

sanbul.xls + sanbul (1).xls → 광주·전남 ~420건 → data/processed/fire_events.csv
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import xlrd

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw_fire_history"
OUT_PATH = ROOT / "data" / "processed" / "fire_events.csv"

INPUT_FILES = [RAW_DIR / "sanbul.xls", RAW_DIR / "sanbul (1).xls"]

HEADER_ROW = 2
DATA_START_ROW = 3
TARGET_SIDO = {"광주", "전남"}

OUT_COLUMNS = [
    "event_id",
    "event_started_at",
    "event_ended_at",
    "sido", "sigungu", "eupmyeon", "dongri",
    "cause_category", "cause_detail", "cause_etc",
    "damage_area_ha",
    "source_file",
]


def _to_iso(year, month, day, hhmm) -> str | None:
    try:
        y, m, d = int(year), int(month), int(day)
    except (TypeError, ValueError):
        return None
    if not (1900 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    if not hhmm or ":" not in str(hhmm):
        hh, mm = 0, 0
    else:
        try:
            hh_s, mm_s = str(hhmm).split(":", 1)
            hh, mm = int(hh_s), int(mm_s)
        except ValueError:
            hh, mm = 0, 0
    return f"{y:04d}-{m:02d}-{d:02d}T{hh:02d}:{mm:02d}:00+09:00"


def _read_sheet(path: Path) -> list[dict]:
    wb = xlrd.open_workbook(str(path))
    sh = wb.sheet_by_index(0)
    headers = [str(sh.cell_value(HEADER_ROW, c)).strip() for c in range(sh.ncols)]
    rows = []
    for r in range(DATA_START_ROW, sh.nrows):
        rec = {}
        for c, h in enumerate(headers):
            v = sh.cell_value(r, c)
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            rec[h] = v
        rec["__source__"] = path.name
        rows.append(rec)
    return rows


def main() -> int:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    all_rows: list[dict] = []
    for f in INPUT_FILES:
        if not f.exists():
            print(f"missing: {f}", file=sys.stderr)
            return 1
        recs = _read_sheet(f)
        print(f"{f.name}: {len(recs)} rows")
        all_rows.extend(recs)

    # Filter 광주·전남
    filtered = [r for r in all_rows if str(r.get("발생장소_시도", "")).strip() in TARGET_SIDO]
    print(f"광주·전남 필터 후: {len(filtered)}")

    # Dedup key: 발생일시 + 시도 + 시군구 + 읍면 + 동리
    seen = set()
    deduped = []
    for r in filtered:
        key = (
            r.get("발생일시_년"), r.get("발생일시_월"), r.get("발생일시_일"),
            r.get("발생일시_시간"),
            r.get("발생장소_시도"), r.get("발생장소_시군구"),
            r.get("발생장소_읍면"), r.get("발생장소_동리"),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    print(f"중복 제거 후: {len(deduped)}")

    # Build output rows
    out_rows = []
    for i, r in enumerate(deduped, start=1):
        started = _to_iso(
            r.get("발생일시_년"), r.get("발생일시_월"), r.get("발생일시_일"),
            r.get("발생일시_시간"),
        )
        ended = _to_iso(
            r.get("진화종료시간_년"), r.get("진화종료시간_월"),
            r.get("진화종료시간_일"), r.get("진화종료시간_시간"),
        )
        if started is None:
            continue
        try:
            damage = float(r.get("피해면적_합계") or 0)
        except (TypeError, ValueError):
            damage = 0.0
        out_rows.append({
            "event_id": i,
            "event_started_at": started,
            "event_ended_at": ended or "",
            "sido": str(r.get("발생장소_시도", "")).strip(),
            "sigungu": str(r.get("발생장소_시군구", "")).strip(),
            "eupmyeon": str(r.get("발생장소_읍면", "")).strip(),
            "dongri": str(r.get("발생장소_동리", "")).strip(),
            "cause_category": str(r.get("발생원인_구분", "")).strip(),
            "cause_detail": str(r.get("발생원인_세부원인", "")).strip(),
            "cause_etc": str(r.get("발생원인_기타", "")).strip(),
            "damage_area_ha": damage,
            "source_file": r["__source__"],
        })

    with OUT_PATH.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=OUT_COLUMNS)
        w.writeheader()
        w.writerows(out_rows)

    # Validation summary
    print(f"\n출력: {OUT_PATH} ({len(out_rows)}건)")
    by_year: dict[int, int] = {}
    by_month: dict[int, int] = {}
    for r in out_rows:
        y = int(r["event_started_at"][:4])
        m = int(r["event_started_at"][5:7])
        by_year[y] = by_year.get(y, 0) + 1
        by_month[m] = by_month.get(m, 0) + 1
    print("연도별:", dict(sorted(by_year.items())))
    print("월별:", dict(sorted(by_month.items())))
    by_sido = {}
    for r in out_rows:
        by_sido[r["sido"]] = by_sido.get(r["sido"], 0) + 1
    print("시도별:", by_sido)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
