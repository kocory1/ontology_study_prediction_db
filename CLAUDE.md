# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 작업 경계

- **작업 디렉토리**: `/Users/mspark/workspace/ontology/mspark_prediction_db/` 안에서만 코드/데이터를 생성·수정한다.
- **참고용 (읽기 전용)**: 상위 `ontology/` 폴더의 다른 디렉토리들. 특히 다음을 자주 참조한다:
  - `예측모델의설계/01_*.md`, `02_*.md`, `03_*.md` — 도메인 컨텍스트, 24 feature 명세, 검증 기준
  - `data/raw/SOURCE_*/` — 공공 API/공식 자료 17개
  - `data/mock/SOURCE_*/` — 4주차 동료가 만든 mock (재활용 대상)
  - `data/reference/source_inventory.json` — 29개 source 카탈로그, EXCLUDE 결정 추적

## 핵심 문서

`PLAN.md`가 작업 명세서다. 작업 시작 전 반드시 통독한다. 특히:
- §1-3 (데이터의 결 — 진짜/재활용/합성)
- §3-2~3-7 (정적 신호 5개 도출 공식)
- §4 (스키마)
- §6 (Task 1~8 실행 순서)
- §11 (slope_dict 그대로 사용)

## 프로젝트 컨텍스트

화재 재난 온톨로지 5주차 빌드업. 박민수의 산출물(`fire_risk.db` + `regions_with_score.geojson`)은 다음 핸드오프 체인의 출발점이다:

```
김한솔 RandomForest 모델 (4주차, csv 미공유)
   → 박민수 예측 DB + 지도 (이 작업)
   → 이주훈 시멘틱 레이어 + SQL
   → 김성욱 LLM 자연어 질의응답
```

**김한솔의 학습 csv/모델은 공유되지 않았다.** 03번 md의 24 feature 명세만 가지고 학습 데이터를 재구성한다.

## v2 데이터 철학 (발표 정직성의 핵심)

24 feature 중 정적 신호 5개의 출처를 다음과 같이 명시 추적한다:

| 신호 | 출처 | 종류 |
|---|---|---|
| `dryness_class_signal` | `SOURCE_OFFICIAL_FIRE_RISK_FORECAST` | 진짜 (공식 API) |
| `road_access_context_signal` | `SOURCE_ROAD_ACCESS_CONSTRAINTS` mock | 재활용 (4주차 동료) |
| `forest_interface_signal` | `SOURCE_SURFACE_FUEL_CONDITION` mock | 재활용 (proxy) |
| `settlement_interface_signal` | `SOURCE_POPULATION_STATISTICS` | 재활용 (percentile rank) |
| `slope_signal` | `backend/const/slope_dict.py` 시군구 27개 dict | 합성 (DEM EXCLUDE) |

이 출처는 region 테이블의 `*_source` 컬럼 5개에 그대로 저장한다 (시멘틱 레이어 연결 시연용). PLAN.md §4-4 참조.

## 절대 하지 말 것

- ❌ 시멘틱 레이어 재정의
- ❌ DEM raster 가공 — `SOURCE_DEM_ELEVATION = EXCLUDE` (2026-04-30 결정)
- ❌ SHP 임상도 raster 가공 — `SOURCE_FOREST_STAND_MAP` raw_links 비어있음, FUEL mock으로 대체
- ❌ 김한솔에게 csv 다시 요청
- ❌ typeDB 사용 — SQLite 단일 .db 파일
- ❌ 정적 신호 5개를 처음부터 합성 — 위 표대로 폴더 자료 재활용 우선

## 스택 결정

| 항목 | 결정 |
|---|---|
| Backend | FastAPI + Python 3 |
| Frontend | Vite + React + react-leaflet |
| DB | SQLite 단일 파일 (`data/sqlite/fire_risk.db`) |
| 시각화 단위 | 읍면동 622개 (광주 5구 + 전남 22시군구) |
| Polygon | `shapely.simplify(tolerance=0.001)` → ~3MB |
| Feature 체계 | 03번 md의 24개 그대로 |
| Label 출처 | `data/raw_fire_history/sanbul.xls` + `sanbul (1).xls` (산림청 산불피해대장) |
| 시간 범위 | 2016-01-01 ~ 2026-05-XX |
| 시드 | `random_state=20260505` (김한솔 그대로) |

## 자주 쓰는 명령

```bash
cd /Users/mspark/workspace/ontology/mspark_prediction_db

# 초기 셋업 (한 번만)
mkdir -p backend/{etl,ml,api,const} frontend data/{processed,geojson,sqlite}
python -m venv .venv && source .venv/bin/activate
pip install pandas numpy xlrd shapely scikit-learn==1.8.0 fastapi uvicorn joblib scipy

# ETL → 학습 (Task 1~5 순차 실행)
python backend/etl/01_extract_fire_events.py
python backend/etl/02_build_region_master.py
python backend/etl/03_build_training_windows.py
python backend/etl/04_load_to_sqlite.py
python backend/ml/train.py

# Backend
cd backend/api && uvicorn main:app --reload   # http://localhost:8000/docs

# Frontend (다른 터미널)
cd frontend && npm run dev
```

## 인코딩 / 데이터 함정

- `sanbul.xls` 파일은 **xlrd**로 읽는다 (행2가 헤더, 행3부터 데이터, 18개 한글 컬럼).
- `LP_AA_EMD_gwangju_jeonnam.csv`는 **cp949** 인코딩.
- `공간정보` 컬럼은 **WKB hex MultiPolygon** → `shapely.wkb.loads(bytes.fromhex(...))`.
- **region_code 형식 불일치 주의**: ADMIN(8자리) vs FUEL/ROAD mock(10자리, 예: 2911010100) vs POPULATION. 매칭은 `SOURCE_REGION_CODE_TABLE`의 `national_legal_dong_gwangju_jeonnam.csv`로 한다. 매핑 실패 시 시군구 단위 broadcast → `match_level='sigungu_only'` 표시.
- `ROAD_ACCESS_CONSTRAINTS`의 `road_access_class` 부호는 csv를 직접 열어 의미 확인 후 결정 (가능성/제약 둘 다 가능 — PLAN.md §3-5, §12).

## 검증 기준 (PLAN.md §7)

작업 결과를 보고하기 전 다음을 모두 확인한다:
- 광주·전남 산불 사건 ~420건 (397+23)
- 622 폴리곤 GeoJSON 변환 (실패 0), 단순화 후 < 5MB
- 정적 신호 5개 모두 [0, 1] 범위, 5개 `*_source` 컬럼 채워짐
- 학습 데이터 24 feature null 0, positive:negative = 1:5
- SQLite 4 테이블, 외래키 무결성
- RF ROC-AUC ≥ 0.65 (03번 md 재현 범위 0.65~0.75), threshold ≈ 0.13~0.15, recall > 0.85
- 곡성 사건(2026-01-22) 시점 곡성군 폴리곤이 빨간색

## 일정 / 발표

- 인계 시점: 2026-05-07
- 5주차 발표: 5월 22일 사인의집 세미나
- 발표에서는 v2 정직 표현(PLAN.md §1-5)을 그대로 사용 — "17개 진짜 + 4개 폴더 재활용 + 1개(slope) 시군구 dict 명시화"
