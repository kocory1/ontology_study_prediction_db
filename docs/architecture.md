# Architecture

박민수 5주차 빌드업 시스템의 컴포넌트, 데이터 플로우, API 명세.

## 컴포넌트 다이어그램

```
[원천 데이터]                 [ETL 5단계]               [핸드오프 산출물]            [서비스 레이어]
                                                                                 ┌──────────────────┐
sanbul.xls (5,291)        ┌── 01_extract_fire_events ─┐                          │ FastAPI :8000    │
sanbul (1).xls (334)      │                            │                          │  /regions        │
                          │                            ▼                          │  /events         │
ADMIN_BOUNDARIES (cp949)  │                  fire_events.csv (420)               │  /predict        │
OFFICIAL_FIRE_RISK_CSV    │                                                       │  /predict/batch  │
ROAD_ACCESS_mock          ├── 02_build_region_master ─┐                           │  /geojson        │
SURFACE_FUEL_mock         │                            ▼                          │  /healthz        │
POPULATION_STATISTICS     │                  region_master.csv (622)              │                  │
                          │                  regions.geojson (1.6 MB)             │  → model.pkl     │
slope_dict.py (27 시군구)  │                                                       │  → fire_risk.db  │
                          ├── 03_build_training_windows ──────────┐                │                  │
                          │                                        ▼                └────────▲─────────┘
                          │                          training_windows.csv (5028)             │
                          │                                                                    │ /api/*
                          ├── 04_load_to_sqlite ─────────────────┐                            │ proxy
                          │                                       ▼                            │
                          │                            ┌──────────────────────┐                │
                          │                            │ fire_risk.db         │      ┌────────▼────────┐
                          │                            │  region    622       │      │ Vite :5173      │
                          │                            │  fire_event 420      │      │ React + Leaflet │
                          │                            │  training_window 5028│      │  - 시간 슬라이더  │
                          │                            │  risk_prediction var │      │  - 6h/24h 토글   │
                          │                            └──────────────────────┘      │  - 폴리곤 클릭    │
                          │                                                           └────────▲────────┘
                          ├── train_recall.py ─────────────────────┐                          │
                          │                                          ▼                          │
                          │                                model.pkl + threshold.json           │
                          │                                                                       │
                          └── 05_export_geojson ──────────────────┐                              │
                                                                   ▼                              │
                                                        regions_with_score.geojson ──────────────┘
                                                        (정적 demo, 곡성 시각)
```

## 데이터 플로우

### 1. 원천 → 정형 (Task 1)

`sanbul.xls` 두 개 (xlrd 1.2.0 필수, 헤더 행2). 광주·전남 필터, 중복 제거, ISO 8601 KST 변환. 결과: `fire_events.csv` (420행).

### 2. 5개 정적 신호 sigungu 단위 broadcast (Task 2)

각 source의 region_code 자릿수가 다르므로 **5자리 sigungu_code**(29xxx 광주 / 46xxx 전남)를 공통 키로 사용.

| Source | 경로 | 자릿수 | 처리 (v0.3) |
|---|---|---|---|
| ADMIN_BOUNDARIES | `data/raw/SOURCE_ADMIN_BOUNDARIES/snapshots/full/LP_AA_EMD_gwangju_jeonnam.csv` | 8자리 (행정동) | 폴리곤 + centroid + `region_code_10` = `region_code + "00"` |
| OFFICIAL_FIRE_RISK_FORECAST | `data/raw/.../live_live_20260501T020000/live_fire_risk_sigungu.csv` | 5자리 시군구 | `max_risk_index / 100` (sigungu broadcast 유지) |
| ROAD_ACCESS_CONSTRAINTS | `data/mock/.../road_access_constraints.csv` | 10자리 (법정동) | **emd 직접 매칭** (region_code_10 join) + 읍면동별 worst-case max ({accessible: 0.15, limited_turnaround: 0.50, restricted: 0.85}). 미매칭 3행 sigungu mean fallback |
| SURFACE_FUEL_CONDITION | `data/mock/.../surface_fuel_condition_mock.csv` | 10자리 (법정동) | **emd 직접 매칭** + worst-case max ({low: 0.20, medium: 0.50, high: 0.80}). 미매칭 3행 sigungu mean fallback |
| POPULATION_STATISTICS | `data/raw/.../age_gender_haengjeongdong_gj_jn_20260331.csv` (cp949) | 10자리 (행정동) | **(sido, sigungu_name, region_name) 이름 매칭** (293/622). 미매칭 329행은 sigungu 인구 균등 분배. 622 단위 인구 percentile rank |
| slope_dict | `backend/const/slope_dict.py` | 시군구명 | normalize_sigungu_name(name) → CLASS_TO_SCORE |

ADMIN 622 ← emd 직접 매칭(ROAD/FUEL 99.5%, SETTLEMENT 47.1%). 미매칭은 sigungu fallback. `*_match_status` 3개 컬럼으로 매칭 단계 추적.

> v0.2까지는 모든 정적 신호를 sigungu groupby mean으로 broadcast했고, 같은 시군구 내 622 읍면동이 동일 값을 가졌다. v0.3(PATCH v3 Layer 1)에서 ROAD/FUEL/SETTLEMENT를 emd 직접 매칭으로 정밀화.

### 3. 학습 데이터 생성 (Task 3)

```
matched event (419) × 2 horizon(6h, 24h) = 838 positive
                                ×5 random region/time = 4190 negative
                                                       = 5028 row

split (year-based, 학습 시 무시 가능):
   train: ref_time.year ≤ 2023 (3,860)
   val:   ref_time.year == 2024 (431)
   test:  ref_time.year >= 2025 (737)
```

`train_recall.py`는 위 split 컬럼을 그대로 사용:
```
train+val (≤2024): 4291 (label=1: 702)
test     (2025~): 737  (label=1: 136)
```

⚠️ 초기 v0.1은 random stratified 7:3 split을 사용했으나 같은 event의 6h·24h horizon이 양쪽에 나뉘어 누수 발생. v0.2부터 시간 기반 split으로 교정 (model_card §Versioning 참조).

### 4. 모델 학습 + threshold (Task 5)

```
RandomForestClassifier(
    n_estimators=100, max_depth=8,
    min_samples_split=20, min_samples_leaf=8,
    random_state=20260505,
)
```

threshold 정책 (`train_recall.py`):
1. 후보 set: linspace(0.001, 0.999, 999) ∪ test 확률값
2. 각 후보로 confusion 계산
3. recall ≥ 0.9 만족 후보 중 precision 최대 (동률 시 threshold 큰 값)

현재 threshold = **0.1813** (recall 0.904, precision 0.486, ROC-AUC 0.911, test n=737, v0.4).

### 5. 추론 시 실제 변하는 입력 (FastAPI `/api/geojson`)

reference_time 1시간 슬라이드 시 24 feature 중 변화:

- 같은 날 안: `reference_hour`, `hour_sin`, `hour_cos` (3개만)
- 자정 넘을 때: + `reference_day_of_year`, `day_of_year_sin/cos` (3개 추가)
- 6시·18시 경계: + `is_daytime`, `is_nighttime` (2개)
- 월 바뀔 때: + `reference_month`, `month_sin/cos`, `is_spring_fire_season`, `is_winter_dry_season` (5개)
- 6h ↔ 24h 토글: `target_window_hours` (1개)

→ **위경도/admin/정적 신호 5개 = 10개는 region 고정**, **1개(target_window_hours) horizon 종속**, **나머지 13개가 reference_time 함수**.

## API 명세

uvicorn `backend.api.main:app` (port 8000)

### `GET /healthz`

서버 상태. region 수 + 현재 threshold.

### `GET /regions?sigungu_code=&sido=`

622 region 메타. sigungu 또는 sido 부분 매칭 필터.

### `GET /events?sido=&sigungu=&year=&limit=`

`fire_event` 테이블 직접 조회. `event_started_at DESC` 정렬, 기본 limit 500.

### `GET /predict?region_code=&reference_time=&window=`

단일 region 즉시 추론. `region_code`(8자리), `reference_time`(ISO KST, naive면 KST 가정), `window` ∈ {6, 24}.

응답:
```json
{
  "region_code": "46720250",
  "region_name": "곡성읍",
  "sigungu_name": "곡성군",
  "reference_time": "2026-01-22T14:00:00+09:00",
  "target_window_hours": 24,
  "rf_ranking_score": 0.4267,
  "threshold_passed": 1,
  "risk_tier": "medium",
  "threshold": 0.1813
}
```

### `GET /predict/batch?reference_time=&window=`

622 region 일괄 추론. 응답: `{ predictions: [{region_code, rf_ranking_score, threshold_passed, risk_tier}, ...] }`.

### `GET /geojson?reference_time=&window=`

`/predict/batch` 결과를 `regions.geojson`의 properties에 attach. 프론트엔드 지도 렌더링용.

## 프론트엔드 흐름

```
App.jsx
  ├── 상태: refTime, horizon, geojson, selected
  ├── useEffect([refTime, horizon]): fetchGeojson(/api/geojson)
  ├── FireMap.jsx: <MapContainer> + <GeoJSON style={colorForScore} onClick={setSelected}>
  ├── RegionDetail.jsx: 선택된 polygon properties 표시
  └── TimeSlider.jsx: range input → setRefTime(ISO KST)
```

색상 매핑 (`colors.js`):

```js
< 0.1367 → #2ecc71 (초록)
< 0.30   → #f39c12 (노랑)
< 0.50   → #e67e22 (주황)
≥ 0.50   → #e74c3c (빨강)
```

threshold(0.1813)는 색상이 아니라 `risk_tier`만 결정.

## 캐시 / 성능

FastAPI `lru_cache(maxsize=1)`로 model + threshold + region 마스터를 첫 요청에 로드. 슬라이드 1회 = `model.predict_proba(622×24)` 한 번 ≈ 30~50ms (M1 Mac 기준).

## 외부 의존

- **온톨로지 폴더 외 source 변경 시 ETL 재실행 필요** — `data/processed/*.csv`와 `data/sqlite/fire_risk.db`는 캐시.
- **`SOURCE_OFFICIAL_FIRE_RISK_FORECAST`의 live snapshot 갱신 시** dryness 갱신하려면 Task 2부터 다시 실행. v0는 `live_live_20260501T020000` 시점에 고정.

## 한계 / v1+ 후보

- Dryness 시간 가변화: `raw_response_*.json`의 3시간 단위 `analdate`별 maxi를 시간 feature로 → 추론 시 reference_time과 가장 가까운 forecast snapshot 매칭.
- 매칭 정밀도 향상: ROAD/FUEL mock의 10자리 법정동 → ADMIN 8자리 행정동 매핑(REGION_CODE_TABLE 활용)으로 sigungu broadcast 대신 emd 단위 신호.
- DEM raster (`SOURCE_DEM_ELEVATION` 해제 시): slope_dict → 실측 slope.
