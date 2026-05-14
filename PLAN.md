# Fire Risk Prediction DB — 박민수 5주차 빌드업 작업 계획 (v2)

> 이 문서는 Claude Code에 작업을 인계하기 위한 작업 계획서다.
> 작업 위치: `/Users/mspark/workspace/ontology/mspark_prediction_db/`
> 인계 시점: 2026-05-07
> 발표 일정: 5주차 모임 → 5월 22일 사인의집 세미나 빌드업
> v2 변경: 정적 신호 5개 중 4개를 폴더 내 자료에서 재활용하도록 변경

---

## 1. Context

### 1-1. 이 작업의 자리

화재 재난 온톨로지 프로젝트 5주차 빌드업의 일환이다. 박민수의 역할은 **재난 위험도 예측 DB 구현 + 지도 시각화**이며, 다음 두 사람의 출발점이 된다.

```
[김한솔, 4주차]      [박민수, 5주차]            [이주훈 책임]              [김성욱 대표]
RandomForest 모델  →  예측 DB + 지도 시각화  →  시멘틱 레이어와 SQL 쿼리  →  LLM 자연어 질의응답
(03번 md만 공유)     (이 작업)                  (다음 단계)               (다음 단계)
```

### 1-2. 핵심 제약 — 김한솔 csv가 없다

김한솔의 RandomForest 학습 데이터 csv (4,608행), 모델 가중치 .pkl, 예측 결과 csv는 **공유되지 않았다**. 03번 md (`예측모델의설계/03_재난_위험도_예측모델_수행_과정.md`)의 컬럼 명세와 수치만 있다.

→ 박민수는 03번 md의 24 feature 체계 그대로 따르되, **학습 데이터 자체를 재구성**해야 한다.

### 1-3. 데이터의 결 — 진짜 / 재활용 / 합성 (v2 핵심)

24 feature 중 17개는 **실제 공개 데이터**로, 4개는 **다른 발표자가 만든 mock 또는 폴더 내 자료**로, 1개만 **박민수 명시 합성**으로 채운다.

```
[진짜] 시간 feature 14개          → 발생 시각에서 자동 계산
[진짜] 위경도 2개                  → SOURCE_ADMIN_BOUNDARIES centroid
[진짜] 행정구역 유형 3개           → 읍면동 이름 끝글자
[진짜] label                       → 산림청 산불피해대장 실제 397+23=420건

[진짜] dryness_class_signal         → SOURCE_OFFICIAL_FIRE_RISK_FORECAST의 maxi → 0~1 normalize ⭐ 공식 API
[재활용] road_access_context_signal → SOURCE_ROAD_ACCESS_CONSTRAINTS mock (4주차 동료 산출물, 623행 광주·전남 읍면동) ⭐
[재활용] forest_interface_signal    → SOURCE_SURFACE_FUEL_CONDITION mock의 surface_fuel_load_class 매핑
[재활용] settlement_interface_signal → SOURCE_POPULATION_STATISTICS raw 인구밀도 → 0~1 normalize
[합성] slope_signal                  → 시군구 27개 도메인 직관 dict (SOURCE_DEM_ELEVATION = EXCLUDE 결정 강제)
```

### 1-4. Mock의 결 — 김한솔과 동일

03번 md에서 김한솔의 정적 신호 처리 방식이 명시돼 있다:

> "산림 접점 신호 — **지역 class를 0~1 점수로 변환**"
> "경사 신호 — **`low`, `medium`, `high` class를 0~1 점수로 변환**"

02번 md 4장:
> "산림 접점, 도로 접근 맥락, 경사, 건조 등급, 취락 접점 같은 지역 맥락 신호는 **0~1 사이의 값으로 단순화해 넣는다**."

즉 김한솔도 raster GIS 가공이 아니라 **휴리스틱 class → 0~1 매핑**을 했다. `SOURCE_DEM_ELEVATION = EXCLUDE` 결정 (2026-04-30) 이후에도 `slope_signal`이 24 feature에 살아있는 것이 그 증거 — DEM 없이 slope를 만들었다는 뜻.

박민수의 길은 김한솔의 휴리스틱을 **systematic하게 재현**하는 것이지 후퇴가 아니다. 시드 고정 + source별 명시 + 시군구 dict 명시화로 재현성이 더 높다.

### 1-5. 발표에서 정직하게 말할 표현

> "24개 중 17개는 공공 API/공식 자료에서 진짜로, 4개는 폴더 내 정리된 자료(공식 위험예보 + 4주차 동료 mock + 인구통계)에서 이어 받았고, 1개(slope)만 SOURCE_DEM_ELEVATION이 EXCLUDE 결정으로 시군구 27개 도메인 직관 dict로 명시화했습니다. 모델 학습은 sklearn으로 진짜입니다."

박신일 대표가 강조한 "Claude로 만든 자료를 설명할 줄 알아야 한다"의 모범 답안.

---

## 2. Decisions

| 항목 | 결정 |
|---|---|
| Stack | FastAPI + React + Leaflet |
| DB | SQLite 단일 .db 파일 |
| 시각화 단위 | 읍면동 622개 |
| Polygon | shapely.simplify(tolerance=0.001) → ~3MB |
| Feature 체계 | 김한솔 24개 그대로 |
| Label 출처 | sanbul.xls (산림청 산불피해대장) |
| 시간 범위 | 2016-01-01 ~ 2026-05-XX |
| 정적 신호 | 4개 폴더 내 재활용 + 1개(slope) 시군구 dict |

### 2-1. 하지 말 것

- ❌ 시멘틱 레이어 재정의
- ❌ DEM raster 가공 (EXCLUDE 결정)
- ❌ SHP 임상도 raster 가공 — `data/raw/SOURCE_FOREST_STAND_MAP/`의 raw_links 비어있음. SURFACE_FUEL_CONDITION mock으로 대체
- ❌ 김한솔 csv 다시 요청
- ❌ typeDB 사용
- ❌ 25MB 그대로 브라우저로
- ❌ 정적 신호 5개를 처음부터 합성 — 폴더 자료 먼저 활용

---

## 3. Data Inventory

### 3-1. 박민수 작업 폴더

```
mspark_prediction_db/data/raw_fire_history/
├── sanbul.xls                               5,291건 (2016-2025), 광주·전남 397건
├── sanbul (1).xls                             334건 (2026), 광주·전남 23건
└── 산림청_산불통계데이터_20250911.csv      2,020건 ← xls의 부분집합, 무시
```

xls 컬럼 18개 (한글, cp949), 헤더 행2, 데이터 행3부터.

### 3-2. 프로젝트 공유 폴더 — 5개 정적 신호 source

| 경로 | 사용처 |
|---|---|
| `data/raw/SOURCE_ADMIN_BOUNDARIES/snapshots/full/LP_AA_EMD_gwangju_jeonnam.csv` (cp949) | region 마스터 + 폴리곤 + centroid |
| `data/raw/SOURCE_OFFICIAL_FIRE_RISK_FORECAST/snapshots/sample_20260430_jeonnam_sigungu/raw_response.json` | ⭐ dryness_class_signal |
| `data/mock/SOURCE_ROAD_ACCESS_CONSTRAINTS/scenario_baseline/road_access_constraints.csv` | ⭐ road_access_context_signal |
| `data/mock/SOURCE_SURFACE_FUEL_CONDITION/scenario_baseline/surface_fuel_condition_mock.csv` | forest_interface_signal (proxy) |
| `data/raw/SOURCE_POPULATION_STATISTICS/snapshots/...` | settlement_interface_signal |
| `data/raw/SOURCE_REGION_CODE_TABLE/snapshots/full/national_legal_dong_gwangju_jeonnam.csv` | 법정동/행정동 코드 매핑 (Task 3) |
| `data/reference/source_inventory.json` | 29개 source 카탈로그, EXCLUDE 결정 추적 |

### 3-3. ADMIN_BOUNDARIES 컬럼 (cp949)

```
공간정보일렬번호 | 읍면동코드(8자리) | 읍면동명 | 객체시군구코드(5자리) | 오브젝트아이디 | 공간정보(WKB hex MultiPolygon)
```

WKB → Shapely → GeoJSON 622/622 변환 검증 완료.

### 3-4. OFFICIAL_FIRE_RISK_FORECAST → dryness_class_signal

산림청 공공API 시군구×3시간 단위 raw_response.json:
- `analdate`, `sido`, `sigungu`, `maxi` (1~4), `d1/d2/d3/d4` 비율

```python
# 공식 1: maxi 등급으로 매핑
dryness_score = {1: 0.15, 2: 0.40, 3: 0.65, 4: 0.90}.get(maxi, 0.40)

# 공식 2 (대안): 위험 등급 비율 직접 사용
dryness_score = (d3 + d4) / 100.0
```

> Region 단위로 시군구별 평균값을 저장 (region 테이블). 시간 가변 처리는 v1+ 단계.

### 3-5. ROAD_ACCESS_CONSTRAINTS → road_access_context_signal

광주·전남 623행 mock (4주차 동료 산출물, mock_seed=20260501).

```python
ROAD_CLASS_TO_SCORE = {'low': 0.15, 'medium': 0.50, 'high': 0.85, 
                       'restricted': 0.85, 'open': 0.15}
road_access_signal = ROAD_CLASS_TO_SCORE.get(row['road_access_class'], 0.50)
```

> ⚠️ csv 한 번 열어서 컬럼 의미 확인 — 만약 "접근 가능성 = high"라면 1에서 빼서 사용. 만약 "접근 제약 = high"라면 그대로.

### 3-6. SURFACE_FUEL_CONDITION → forest_interface_signal

광주·전남 623행 mock. 컬럼:
- `region_code`, `region_name`, `geometry_wkt`
- `surface_fuel_type`, `surface_fuel_load_class` (low/med/high)
- `wetting_response_class`, `risk_pressure_class`

```python
FUEL_TO_FOREST = {'low': 0.20, 'medium': 0.50, 'high': 0.80}
forest_score = FUEL_TO_FOREST.get(row['surface_fuel_load_class'], 0.50)
```

> 정확한 forest_interface가 아니라 proxy. 발표에서 "지표연료 부하 mock을 산림 접점 신호로 매핑"이라고 정직하게.

> ⚠️ region_code 형식 주의 — ADMIN은 8자리, FUEL mock은 10자리(2911010100)로 다를 수 있음. SOURCE_REGION_CODE_TABLE의 매핑 활용.

### 3-7. POPULATION_STATISTICS → settlement_interface_signal

```python
# 인구밀도 또는 인구수의 percentile rank를 0~1로 매핑
from scipy.stats import rankdata
settlement_signal = rankdata(population) / len(population)
```

---

## 4. Schema

### 4-1. 24 features + label + metadata 컬럼

| 그룹 | 개수 | 컬럼 |
|---|---|---|
| metadata | 4 | region_code, region_name, reference_time, target_window_hours |
| 시간창 | 1 | target_window_hours (feature이기도) |
| 기준 시각 raw | 3 | reference_month, reference_hour, reference_day_of_year |
| 주기형 변환 | 6 | month_sin/cos, hour_sin/cos, day_of_year_sin/cos |
| 계절·주야 | 4 | is_spring_fire_season, is_winter_dry_season, is_daytime, is_nighttime |
| 위경도 | 2 | representative_longitude, representative_latitude |
| 행정구역 유형 | 3 | admin_unit_urban_dong, admin_unit_town_eup, admin_unit_rural_myeon |
| 정적 신호 | 5 | forest_interface_signal, road_access_context_signal, slope_signal, dryness_class_signal, settlement_interface_signal |
| label | 1 | label_fire_occurred_in_window |

### 4-2. 행정구역 유형 분류

```python
def classify_admin_unit(name):
    if name.endswith('동') or name.endswith('가'): return 'urban_dong'
    if name.endswith('읍'): return 'town_eup'
    if name.endswith('면'): return 'rural_myeon'
    return 'urban_dong'  # default
```

### 4-3. 시간 feature 변환 공식

```python
month_sin = sin(2*pi * month / 12);   month_cos = cos(2*pi * month / 12)
hour_sin = sin(2*pi * hour / 24);     hour_cos = cos(2*pi * hour / 24)
day_of_year_sin = sin(2*pi * doy / 366); day_of_year_cos = cos(2*pi * doy / 366)

is_spring_fire_season = 1 if 2 <= month <= 5 else 0
is_winter_dry_season = 1 if month in [11, 12, 1] else 0
is_daytime = 1 if 6 <= hour < 18 else 0
is_nighttime = 1 - is_daytime
```

### 4-4. SQLite 스키마

```sql
CREATE TABLE region (
  region_code TEXT PRIMARY KEY,
  region_name TEXT,
  sido TEXT, sigungu_code TEXT, sigungu_name TEXT, emd_name TEXT,
  admin_unit_urban_dong INTEGER,
  admin_unit_town_eup INTEGER,
  admin_unit_rural_myeon INTEGER,
  representative_longitude REAL,
  representative_latitude REAL,
  -- 정적 신호
  forest_interface_signal REAL,
  road_access_context_signal REAL,
  slope_signal REAL,
  dryness_class_signal REAL,
  settlement_interface_signal REAL,
  -- 출처 추적 (시멘틱 레이어 연결 시연용)
  forest_interface_source TEXT,         -- 'SURFACE_FUEL_CONDITION_mock'
  road_access_source TEXT,              -- 'ROAD_ACCESS_CONSTRAINTS_mock'
  slope_source TEXT,                    -- 'sigungu_dict_v1'
  dryness_source TEXT,                  -- 'OFFICIAL_FIRE_RISK_FORECAST'
  settlement_source TEXT                -- 'POPULATION_STATISTICS'
);

CREATE TABLE fire_event (
  event_id INTEGER PRIMARY KEY,
  region_code TEXT,
  event_started_at TEXT,
  event_ended_at TEXT,
  cause_category TEXT, cause_detail TEXT,
  damage_area_ha REAL,
  match_level TEXT,                     -- 'emd' | 'sigungu_only'
  FOREIGN KEY (region_code) REFERENCES region(region_code)
);

CREATE TABLE training_window (
  row_id INTEGER PRIMARY KEY,
  region_code TEXT,
  reference_time TEXT,
  target_window_hours INTEGER,
  target_start_time TEXT, target_end_time TEXT,
  -- 24 features (위 4-1 그대로 컬럼화)
  reference_month INTEGER, reference_hour INTEGER, reference_day_of_year INTEGER,
  month_sin REAL, month_cos REAL, hour_sin REAL, hour_cos REAL,
  day_of_year_sin REAL, day_of_year_cos REAL,
  is_spring_fire_season INTEGER, is_winter_dry_season INTEGER,
  is_daytime INTEGER, is_nighttime INTEGER,
  representative_longitude REAL, representative_latitude REAL,
  admin_unit_urban_dong INTEGER, admin_unit_town_eup INTEGER, admin_unit_rural_myeon INTEGER,
  forest_interface_signal REAL, road_access_context_signal REAL,
  slope_signal REAL, dryness_class_signal REAL, settlement_interface_signal REAL,
  label_fire_occurred_in_window INTEGER,
  split TEXT,                           -- 'train' | 'val' | 'test'
  FOREIGN KEY (region_code) REFERENCES region(region_code)
);

CREATE TABLE risk_prediction (
  prediction_id INTEGER PRIMARY KEY,
  region_code TEXT,
  reference_time TEXT,
  target_window_hours INTEGER,
  rf_ranking_score REAL,
  threshold_passed INTEGER,
  risk_tier TEXT,                       -- 'low' | 'medium' | 'high'
  predicted_at TEXT,
  FOREIGN KEY (region_code) REFERENCES region(region_code)
);
```

---

## 5. Project Structure

```
mspark_prediction_db/
├── PLAN.md (v2)
├── README.md
├── data/
│   ├── raw_fire_history/  (이미 있음)
│   ├── processed/
│   │   ├── fire_events.csv
│   │   ├── region_master.csv
│   │   └── training_windows.csv
│   ├── geojson/
│   │   ├── regions.geojson
│   │   └── regions_with_score.geojson
│   └── sqlite/
│       └── fire_risk.db                 ← 핵심 핸드오프
├── backend/
│   ├── requirements.txt
│   ├── etl/
│   │   ├── 01_extract_fire_events.py
│   │   ├── 02_build_region_master.py    ← v2 핵심 (정적 신호 5개 결합)
│   │   ├── 03_build_training_windows.py
│   │   ├── 04_load_to_sqlite.py
│   │   └── 05_export_geojson.py
│   ├── ml/
│   │   ├── train.py
│   │   ├── predict.py
│   │   └── model.pkl
│   ├── const/
│   │   └── slope_dict.py                ← §11 그대로
│   └── api/
│       ├── main.py
│       ├── models.py
│       └── routes.py
└── frontend/
    ├── package.json
    └── src/
        ├── App.jsx
        ├── Map.jsx
        ├── TimeSlider.jsx
        └── RegionDetail.jsx
```

---

## 6. Tasks

### Task 1 — 산불 사건 추출 (`backend/etl/01_extract_fire_events.py`)

**입력**: `data/raw_fire_history/sanbul.xls` + `sanbul (1).xls`

**처리**:
1. xlrd로 읽음 (행2가 헤더, 행3부터 데이터)
2. 두 파일 합산 + 중복 제거 (key: 발생일시_년/월/일/시간 + 발생장소_시도/시군구)
3. `발생장소_시도 ∈ {'광주', '전남'}` 필터
4. 발생일시 → ISO 8601 KST `event_started_at`
5. 진화종료시간 변환 (이상치 연도 → null)

**출력**: `data/processed/fire_events.csv`

**검증**:
- 광주·전남 합산 ~420건 (397+23)
- 연도별 분포 03번 md와 일치 (2016:24, 2017:35, ..., 2025:45)
- 봄철 spike (3월 53건 1위) 확인

---

### Task 2 — 행정구역 마스터 + 정적 신호 5개 결합 + GeoJSON (v2 핵심)

**파일**: `backend/etl/02_build_region_master.py`

**입력 5개**: §3-2 표 참조

**처리 7 step**:

```python
# Step 1: ADMIN_BOUNDARIES → region 마스터 + centroid + polygon
df_adm = pd.read_csv(admin_path, encoding='cp949')
for row in df_adm.iterrows():
    geom = shapely.wkb.loads(bytes.fromhex(row['공간정보']))
    centroid_lon, centroid_lat = geom.centroid.x, geom.centroid.y
    admin_unit = classify_admin_unit(row['읍면동명'])  # §4-2

# Step 2: ROAD_ACCESS_CONSTRAINTS mock → road_access_context_signal
df_road = pd.read_csv(road_path)
# region_code FK join, §3-5 공식 적용
# road_access_source = 'ROAD_ACCESS_CONSTRAINTS_mock'

# Step 3: SURFACE_FUEL_CONDITION mock → forest_interface_signal
df_fuel = pd.read_csv(fuel_path)
# region_code FK join, §3-6 공식 적용
# forest_interface_source = 'SURFACE_FUEL_CONDITION_mock'

# Step 4: OFFICIAL_FIRE_RISK_FORECAST → dryness_class_signal
forecast = json.load(open(forecast_path))
# 시군구 단위 maxi 평균을 시군구의 모든 읍면동에 broadcast
# §3-4 공식 적용
# dryness_source = 'OFFICIAL_FIRE_RISK_FORECAST'

# Step 5: POPULATION_STATISTICS → settlement_interface_signal
# §3-7 공식 (percentile rank)
# settlement_source = 'POPULATION_STATISTICS'

# Step 6: 시군구 dict → slope_signal (§11)
from backend.const.slope_dict import get_slope_signal
slope_signal = get_slope_signal(sigungu_name)
# slope_source = 'sigungu_dict_v1'

# Step 7: polygon 단순화 → GeoJSON 저장
geom_simplified = geom.simplify(tolerance=0.001, preserve_topology=True)
# regions.geojson + region_master.csv 저장
```

**출력**:
- `data/processed/region_master.csv` (622행, 정적 신호 5개 + 출처 5개 컬럼 포함)
- `data/geojson/regions.geojson` (~3MB)

**검증**:
- 622행, region_code 중복 없음
- 광주 5구 + 전남 22시군 = 27 시군구
- 5개 정적 신호 모두 [0, 1] 범위
- 5개 출처 컬럼 모두 채워짐
- centroid lon 125~128, lat 33~36
- GeoJSON < 5MB

> ⚠️ **region_code 형식 주의**: ADMIN(8자리) ↔ ROAD_ACCESS·FUEL mock(10자리) ↔ POPULATION 등 source마다 다를 수 있음. SOURCE_REGION_CODE_TABLE의 `national_legal_dong_gwangju_jeonnam.csv`를 매핑 테이블로 활용. 매핑 안 되면 시군구 단위 broadcast로 fallback.

---

### Task 3 — 학습 데이터 생성 (`backend/etl/03_build_training_windows.py`)

**입력**: `fire_events.csv` + `region_master.csv` (이미 정적 신호 5개 결합됨)

**처리**:
1. **읍면동 매칭**: `발생장소_시도 + 시군구 + 읍면` → `region.region_code`
   - SOURCE_REGION_CODE_TABLE 활용
   - fallback: 시군구 단위 broadcast → match_level='sigungu_only'
2. **Positive window**: 매칭 사건 × 2 horizon(6h, 24h)
   - target_end = event_started_at, target_start = end - hours, reference = start
3. **Negative sampling**: positive 1개당 5개 (다른 region 또는 다른 시각, 사건 없는 곳)
   - random_state=20260505 (김한솔 그대로)
4. **24 feature 채우기**:
   - 시간 14개: §4-3 공식
   - 위경도/admin_unit 5개: region join
   - 정적 신호 5개: region join (Task 2에서 이미 결정)
5. **Split**: train 2016~2023 / val 2024 / test 2025~2026

**출력**: `data/processed/training_windows.csv`

**검증**:
- positive ≈ 매칭 사건 × 2
- positive : negative = 1 : 5
- 24 feature null 0
- label 분포 확인

---

### Task 4 — SQLite 적재 (`backend/etl/04_load_to_sqlite.py`)

§4-4 스키마로 4개 테이블 생성 + 적재. risk_prediction은 빈 테이블.

**검증**: 4개 테이블, 외래키 무결성, region 622행, fire_event ~420건, training_window ~4,000행.

---

### Task 5 — RandomForest 학습 (`backend/ml/train.py`)

03번 md 그대로:
```python
RandomForestClassifier(
    n_estimators=100, max_depth=8,
    min_samples_split=20, min_samples_leaf=8,
    random_state=20260505
)
```

train fit → val에서 threshold tuning (F1 최대) → test 평가 → joblib `model.pkl` + `threshold.json`.
test 결과를 `risk_prediction` 테이블에 적재.

**검증** (03번 md):
- ROC-AUC ≈ 0.7 (재현 0.65~0.75)
- threshold ≈ 0.13~0.15
- recall > 0.85
- importance 상위에 longitude/day_of_year_sin/latitude

---

### Task 6 — GeoJSON 결합 (`backend/etl/05_export_geojson.py`)

각 polygon properties에 rf_ranking_score, risk_tier 추가. `regions_with_score.geojson` 저장.

---

### Task 7 — FastAPI (`backend/api/`)

```
GET  /regions
GET  /events?sido=&year=&limit=
GET  /predict?region_code=&reference_time=&window=24
GET  /predict/batch?reference_time=&window=24
GET  /geojson?reference_time=&window=24
```

**검증**: `uvicorn main:app --reload` → http://localhost:8000/docs OpenAPI 동작.

---

### Task 8 — React + Leaflet (`frontend/`)

Vite + React + react-leaflet. 광주·전남 중심 (lat 35.0, lon 127.0, zoom 8).

**색상 매핑**:
```
rf_score < 0.1367 → 초록 (#2ecc71)
rf_score < 0.3    → 노랑 (#f39c12)
rf_score < 0.5    → 주황 (#e67e22)
rf_score >= 0.5   → 빨강 (#e74c3c)
```

**검증**: 곡성 사건(2026-01-22) 시점 곡성군 폴리곤이 빨간색으로 보이는지.

---

## 7. Validation Checklist

```
[ ] sanbul 두 파일 합산 광주·전남 ~420건 (397+23)
[ ] 622 폴리곤 GeoJSON 변환 (실패 0)
[ ] 단순화 후 < 5MB
[ ] 정적 신호 5개 모두 [0,1], 5개 출처 컬럼 채워짐
[ ] 학습 데이터 24 feature null 0
[ ] positive : negative = 1 : 5
[ ] SQLite 4 테이블, 외래키 OK
[ ] RF ROC-AUC ≥ 0.65
[ ] FastAPI /docs 동작
[ ] React 지도 색상 표시
[ ] 시간 슬라이더로 색상 변화
[ ] 곡성 2026-01-22 빨간색 확인
```

---

## 8. Handoff (단톡방 업로드)

```
mspark_prediction_db/
├── data/sqlite/fire_risk.db           ← 핵심
├── data/geojson/regions_with_score.geojson
├── README.md
└── docs/
    ├── schema.md
    ├── sample_queries.md (이주훈 책임용)
    └── llm_integration.md (김성욱 대표용)
```

### 8-1. 이주훈 책임용 sample SQL

```sql
-- 시군구별 평균 위험도
SELECT r.sigungu_name, AVG(p.rf_ranking_score) AS avg_risk
FROM risk_prediction p JOIN region r USING (region_code)
GROUP BY r.sigungu_name ORDER BY avg_risk DESC;

-- 정적 신호 출처 추적 (시멘틱 레이어 연결 시연)
SELECT region_name, 
       forest_interface_signal, forest_interface_source,
       slope_signal, slope_source
FROM region WHERE sigungu_name = '곡성';

-- threshold 통과 high-risk + 실제 발생 여부
SELECT r.region_name, p.reference_time, p.rf_ranking_score,
       CASE WHEN e.event_id IS NOT NULL THEN '실제 발생' ELSE '발생 없음' END AS actual
FROM risk_prediction p
JOIN region r ON p.region_code = r.region_code
LEFT JOIN fire_event e ON e.region_code = p.region_code
   AND e.event_started_at BETWEEN p.reference_time AND datetime(p.reference_time, '+24 hours')
WHERE p.threshold_passed = 1;
```

### 8-2. 김성욱 대표용 LLM 흐름

```
사용자: "광양시 다압면의 위험도 얼마야?"
   ↓ LLM이 SQL 생성:
SELECT r.region_name, p.rf_ranking_score, p.risk_tier
FROM region r JOIN risk_prediction p USING (region_code)
WHERE r.region_name LIKE '%광양%다압%'
ORDER BY p.reference_time DESC LIMIT 1;
   ↓ "광양시 다압면의 최근 위험도는 0.42 (medium)입니다."
```

LangChain SQL agent 또는 OpenAI function calling으로 자연어 → SQL → 결과.

---

## 9. References

| 파일 | 용도 |
|---|---|
| `예측모델의설계/03_재난_위험도_예측모델_수행_과정.md` | 24 feature 명세, 검증 기준 |
| `예측모델의설계/02_재난_위험도_예측모델_설계.md` | 모델 설계 배경 |
| `예측모델의설계/01_재난온톨로지와_예측모델.md` | 도메인 컨텍스트 |
| `data/reference/source_inventory.json` | 29개 source, EXCLUDE 결정 |
| `data/reference/source_dossiers/` | source별 컬럼 명세 |
| `2026__5__6__오후_7_07_녹음.txt` | 박민수 과제 지시 (02:31:20) |

---

## 10. Quick Start

```bash
cd /Users/mspark/workspace/ontology/mspark_prediction_db

mkdir -p backend/{etl,ml,api,const} frontend data/{processed,geojson,sqlite}

python -m venv .venv && source .venv/bin/activate
pip install pandas numpy xlrd shapely scikit-learn==1.8.0 fastapi uvicorn joblib scipy

# Task 1~5
python backend/etl/01_extract_fire_events.py
python backend/etl/02_build_region_master.py
python backend/etl/03_build_training_windows.py
python backend/etl/04_load_to_sqlite.py
python backend/ml/train.py

# Backend
cd backend/api && uvicorn main:app --reload  # http://localhost:8000/docs

# Frontend (다른 터미널)
cd frontend && npm create vite@latest . -- --template react
npm install react-leaflet leaflet
npm run dev
```

---

## 11. SIGUNGU_SLOPE_CLASS dict (slope_signal 합성)

`backend/const/slope_dict.py`에 다음 그대로:

```python
"""
slope_signal 합성용 시군구 27개 dict.

배경:
- SOURCE_DEM_ELEVATION = EXCLUDE 결정 (2026-04-30)으로 raster 분석 불가.
- 김한솔도 03번 md에서 "low/medium/high class를 0~1 점수로 변환"한 휴리스틱.
- 이 dict는 그 휴리스틱을 명시화한 것 (재현성 확보).

도메인 직관 근거:
- 곡성·구례: 지리산 자락, 산림 80% 이상
- 화순·담양·장성: 무등산·내장산 권역
- 순천·광양: 백운산 권역
- 보성·해남·강진·장흥·영암·고흥: 구릉지+해안 혼재
- 나주·함평·영광·무안·신안·진도·완도·여수·목포: 평야/도서/해안
- 광주 5구: 도시 평지
"""

import numpy as np
from typing import Literal

SIGUNGU_SLOPE_CLASS: dict[str, Literal['low', 'medium', 'high']] = {
    # 전남 산림지대 (내륙)
    '곡성': 'high',   '구례': 'high',   '화순': 'high',
    '담양': 'high',   '장성': 'high',   '순천': 'high',
    '광양': 'high',
    
    # 전남 중간 (구릉지+해안 혼재)
    '보성': 'medium', '해남': 'medium', '강진': 'medium',
    '장흥': 'medium', '영암': 'medium', '고흥': 'medium',
    
    # 전남 평야·해안·도서
    '나주': 'low',    '함평': 'low',    '영광': 'low',
    '무안': 'low',    '신안': 'low',    '진도': 'low',
    '완도': 'low',    '여수': 'low',    '목포': 'low',
    
    # 광주 5구 (도시 평지)
    '동구': 'low',    '서구': 'low',    '남구': 'low',
    '북구': 'low',    '광산구': 'low',
}

CLASS_TO_SCORE = {'low': 0.15, 'medium': 0.50, 'high': 0.85}


def get_slope_signal(sigungu_name: str, seed_offset: int = 0) -> float:
    """
    시군구 이름 → slope_signal 0~1 값.
    노이즈는 시드 고정으로 재현 가능.
    """
    rng = np.random.default_rng(20260507 + seed_offset)
    cls = SIGUNGU_SLOPE_CLASS.get(sigungu_name, 'medium')
    base = CLASS_TO_SCORE[cls]
    noise = rng.normal(0, 0.05)
    return float(np.clip(base + noise, 0.0, 1.0))


# 검증용 — 27개 시군구 모두 등록되어 있는지
EXPECTED_SIGUNGU_COUNT = 27
assert len(SIGUNGU_SLOPE_CLASS) == EXPECTED_SIGUNGU_COUNT, \
    f"시군구 dict 개수 오류: {len(SIGUNGU_SLOPE_CLASS)} ≠ {EXPECTED_SIGUNGU_COUNT}"
```

---

## 12. Open Questions

- [ ] ROAD_ACCESS_CONSTRAINTS mock의 `road_access_class` 컬럼 의미 (가능성? 제약?) — csv 한 번 열어 확인 후 부호 결정
- [ ] SURFACE_FUEL_CONDITION mock의 region_code 형식이 ADMIN_BOUNDARIES와 일치 여부 — ADMIN 8자리 vs FUEL 10자리(2911010100)로 다를 가능성. SOURCE_REGION_CODE_TABLE 매핑 활용
- [ ] POPULATION_STATISTICS 실제 파일 경로 및 컬럼 — 폴더 들어가 metadata.json 확인
- [ ] dryness_class_signal을 region 평균값(static)으로 갈지, 시간 가변으로 risk_prediction에서 계산할지 — v0는 static default
- [ ] 시간 슬라이더 시간축 범위 — 곡성 2026-01-22 ±7일 추천
- [ ] 폴리곤 단순화 tolerance 0.001로 광주 도시 작은 폴리곤이 깨지면 0.0005로 낮춤
- [ ] React 색상 — 위 4단계 그대로 vs colorbrewer YlOrRd

---

## 13. v2 변경 요약

- §1-3 데이터의 결: 정적 신호 "[합성] 5개" → "[진짜] 1개 + [재활용] 3개 + [합성] 1개"
- §1-4 신설: 김한솔도 동일한 휴리스틱이라는 근거 인용
- §1-5 신설: 발표 정직 표현
- §3-2: mock 폴더 + raw 폴더 source 5개 명시
- §3-3~3-7: 정적 신호 5개 도출 공식 명시
- §4-4: SQLite region 테이블에 `*_source` 컬럼 5개 추가
- §6 Task 2: 정적 신호 5개 도출을 source별 7 step으로 분리
- §11 신설: SIGUNGU_SLOPE_CLASS dict 명시화
- §12: Open Questions 7개로 확장
