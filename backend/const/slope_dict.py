"""slope_signal 합성용 시군구 27개 dict.

배경:
- SOURCE_DEM_ELEVATION = EXCLUDE 결정 (2026-04-30)으로 raster 분석 불가.
- 김한솔도 03번 md에서 "low/medium/high class를 0~1 점수로 변환"한 휴리스틱.
- 이 dict는 그 휴리스틱을 명시화한 것 (재현성 확보).
"""
from __future__ import annotations

from typing import Literal

import numpy as np

SIGUNGU_SLOPE_CLASS: dict[str, Literal["low", "medium", "high"]] = {
    # 전남 산림지대 (내륙)
    "곡성": "high", "구례": "high", "화순": "high",
    "담양": "high", "장성": "high", "순천": "high",
    "광양": "high",
    # 전남 중간 (구릉지+해안 혼재)
    "보성": "medium", "해남": "medium", "강진": "medium",
    "장흥": "medium", "영암": "medium", "고흥": "medium",
    # 전남 평야·해안·도서
    "나주": "low", "함평": "low", "영광": "low",
    "무안": "low", "신안": "low", "진도": "low",
    "완도": "low", "여수": "low", "목포": "low",
    # 광주 5구 (도시 평지)
    "동구": "low", "서구": "low", "남구": "low",
    "북구": "low", "광산구": "low",
}

CLASS_TO_SCORE = {"low": 0.15, "medium": 0.50, "high": 0.85}

EXPECTED_SIGUNGU_COUNT = 27
assert len(SIGUNGU_SLOPE_CLASS) == EXPECTED_SIGUNGU_COUNT, (
    f"시군구 dict 개수 오류: {len(SIGUNGU_SLOPE_CLASS)} ≠ {EXPECTED_SIGUNGU_COUNT}"
)


def normalize_sigungu_name(raw: str) -> str:
    """live/mock의 시군구명(예: '곡성군', '광양시', '동구')을 dict 키 형식으로 정규화."""
    raw = raw.strip()
    if raw in {"동구", "서구", "남구", "북구", "광산구"}:
        return raw
    if raw.endswith("시") or raw.endswith("군"):
        return raw[:-1]
    return raw


def get_slope_signal(sigungu_name: str, seed_offset: int = 0) -> float:
    """시군구 이름 → slope_signal 0~1 값. 시드 고정으로 재현 가능."""
    rng = np.random.default_rng(20260507 + seed_offset)
    key = normalize_sigungu_name(sigungu_name)
    cls = SIGUNGU_SLOPE_CLASS.get(key, "medium")
    base = CLASS_TO_SCORE[cls]
    noise = rng.normal(0, 0.05)
    return float(np.clip(base + noise, 0.0, 1.0))
