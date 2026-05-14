# DB Schema — fire_risk.db

SQLite 단일 파일. 4개 테이블 + 6개 인덱스. region을 중심으로 fire_event / training_window / risk_prediction이 외래키로 연결된다.

## ERD

```
                ┌──────────────┐
                │   region     │  622 row (광주 5구 + 전남 22 시군구의 622 읍면동)
                │ PK region_code (8자리)
                │   sigungu_code (5자리)
                │   ... 정적 신호 5 + 출처 5 + match_status 3 + 행정 메타
                └─────┬────────┘
                      │ FK
        ┌─────────────┼──────────────┬─────────────┬─────────────────────┐
        ▼             ▼              ▼             ▼                     ▼
┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────────────────┐
│  fire_event  │ │training_window│ │risk_prediction│ │region_dryness_timeseries │
│ 420 row      │ │ 5028 row      │ │ 2.46M row    │ │ 2.34M row (v4)           │
│ 산림청 산불피해대장│ │ 24 feature    │ │ 622 × 3960   │ │ 622 × ~3,762일 일별 dryness│
└──────────────┘ └──────────────┘ │ (3h grid v4) │ └──────────────────────────┘
                                  └──────────────┘
```

## region (622 행)

읍면동 단위 마스터. 정적 신호 5개와 출처 5개를 한 row에 담는다.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `region_code` PK | TEXT | 8자리 행정구역코드 (예: `46720250` = 곡성군 곡성읍) |
| `region_name` | TEXT | 읍면동명 (예: `곡성읍`, `황금동`, `오곡면`) |
| `sigungu_code` | TEXT | 5자리 시군구 prefix (예: `46720` = 곡성군) |
| `sigungu_name` | TEXT | 시군구명 (예: `곡성군`, `광산구`) |
| `sido_name` | TEXT | `광주광역시` / `전라남도` |
| `admin_unit` | TEXT | `urban_dong` / `town_eup` / `rural_myeon` |
| `admin_unit_urban_dong` | INT | one-hot (1/0) |
| `admin_unit_town_eup` | INT | one-hot (1/0) |
| `admin_unit_rural_myeon` | INT | one-hot (1/0) |
| `representative_longitude` | REAL | 폴리곤 centroid 경도 (125~128) |
| `representative_latitude` | REAL | 폴리곤 centroid 위도 (33~36) |
| **`forest_interface_signal`** | REAL | 0~1, 산림 접점 (FUEL mock proxy) |
| **`road_access_context_signal`** | REAL | 0~1, 도로 접근 맥락 |
| **`slope_signal`** | REAL | 0~1, 경사 (시군구 dict) |
| **`dryness_class_signal`** | REAL | 0~1, 건조 등급 (공식 API max_risk_index/100) |
| **`settlement_interface_signal`** | REAL | 0~1, 취락 접점 (인구 percentile rank) |
| `forest_interface_source` | TEXT | `SURFACE_FUEL_CONDITION_mock` |
| `road_access_source` | TEXT | `ROAD_ACCESS_CONSTRAINTS_mock` |
| `slope_source` | TEXT | `sigungu_dict_v1` |
| `dryness_source` | TEXT | `OFFICIAL_FIRE_RISK_FORECAST` |
| `settlement_source` | TEXT | `POPULATION_STATISTICS` |
| `forest_match_status` | TEXT | `emd_direct` (619) / `sigungu_fallback` (3) — v0.3 |
| `road_match_status` | TEXT | `emd_direct` (619) / `sigungu_fallback` (3) — v0.3 |
| `settlement_match_status` | TEXT | `haengjeong_name_match` (293) / `sigungu_fallback` (329) — v0.3 |

**Note (v0.3 PATCH v3 Layer 1)**: 정적 신호 5개 중 ROAD/FUEL/SETTLEMENT는 **읍면동 단위 직접 매칭** (8자리+"00"→10자리 또는 (sigungu_name, region_name) 이름 매칭)으로 변별력을 회복했다. DRYNESS·SLOPE는 sigungu broadcast 유지. `*_match_status` 컬럼 3개로 매칭 단계 추적해 시멘틱 레이어가 "이 신호의 도출 방식이 emd 직접인가 시군구 fallback인가"를 LLM에 노출 가능.

**Note (v0.4 PATCH v4 Layer 2)**: dryness가 정적 → 시간 가변으로 승격. region 테이블의 `dryness_class_signal`은 fallback용 대표값으로 유지하고, 시간 가변 dryness는 **`region_dryness_timeseries`** 테이블에 별도 적재. region 테이블의 `dryness_source`는 `OFFICIAL_FIRE_RISK_FORECAST` 그대로 두되, 학습/추론 시에는 (region_code, reference_date) 키로 timeseries 테이블 join을 우선.

## fire_event (420 행)

산림청 산불피해대장(2016-2025) + 2026 추가본. 광주·전남만 필터.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `event_id` PK | INT | 1부터 |
| `region_code` FK | TEXT | region.region_code (NULL 가능) |
| `event_started_at` | TEXT | ISO 8601 KST |
| `event_ended_at` | TEXT | 진화 종료 (이상치는 빈 문자열) |
| `sido` | TEXT | 원본 `광주` / `전남` |
| `sigungu` | TEXT | 원본 시군구 (예: `곡성`, `남`) |
| `eupmyeon` | TEXT | 원본 읍면 |
| `dongri` | TEXT | 원본 동리 |
| `cause_category` | TEXT | 원인 구분 |
| `cause_detail` | TEXT | 세부 원인 |
| `cause_etc` | TEXT | 기타 |
| `damage_area_ha` | REAL | 피해면적 합계 |
| `match_level` | TEXT | `emd` / `sigungu_only` / NULL |
| `source_file` | TEXT | `sanbul.xls` / `sanbul (1).xls` |

**매칭 정책**: (시도, 시군구, 읍면) → region_code. 읍면명 exact 매칭 → suffix(읍/면) 보정 → startswith → 실패 시 시군구 첫 읍면동(`sigungu_only`) → 실패 시 NULL. 420건 중 모두 매칭 (363 emd + 57 sigungu_only).

## training_window (5028 행)

학습 데이터. 사건당 6h + 24h 두 horizon × negative 5배.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `row_id` PK | INT | |
| `region_code` FK | TEXT | |
| `reference_time` | TEXT | ISO KST, 정시 |
| `target_start_time` | TEXT | reference_time |
| `target_end_time` | TEXT | reference_time + horizon |
| `target_window_hours` | INT | 6 또는 24 (feature이기도 함) |
| **시간 feature 13개** | | reference_month/hour/day_of_year, month_sin/cos, hour_sin/cos, day_of_year_sin/cos, is_spring_fire_season, is_winter_dry_season, is_daytime, is_nighttime |
| **위경도 2개** | REAL | representative_longitude, representative_latitude |
| **행정구역 3개** | INT | admin_unit_urban_dong, admin_unit_town_eup, admin_unit_rural_myeon |
| **정적 신호 5개** | REAL | forest/road/slope/dryness/settlement |
| `label_fire_occurred_in_window` | INT | 0/1 |
| `split` | TEXT | year-based(`train`/`val`/`test`) — 7:3 재학습 시 무시 |

24 feature = 1(target_window_hours) + 13(시간) + 2(위경도) + 3(행정) + 5(정적). PLAN.md §4-1 그대로.

**Positive 생성**: 매칭된 사건 t에 대해 `reference = t - h`, target=[t-h, t]. h ∈ {6, 24}. 광주·전남 419건 × 2 horizon × 일부 boundary 제외 = **838 positive**.

**Negative 생성**: positive 1개당 5개. random region × random reference (2016-01-01~2026-05-31, 정시) × random horizon. 같은 region에 그 window 안에 사건이 있으면 reject. seed=20260505. **4190 negative**.

## risk_prediction (2,463,120 행, v0.4 3h batch)

v0.3까지는 `train_recall.py`의 test 결과 1,509행만 들어 있었으나, v0.4 PATCH §10 (`10_populate_risk_prediction_periodic.py`)이 **622 region × 3,960 시점(3시간 grid, 2025-01-01 ~ 2026-05-10)** 으로 확장 적재. 각 row는 모델이 그 시점의 **시간 가변 dryness**를 사용해 즉시 추론한 결과.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `prediction_id` PK | INT AUTOINCREMENT | |
| `region_code` FK | TEXT | |
| `reference_time` | TEXT | ISO KST |
| `target_window_hours` | INT | 6 또는 24 |
| `rf_ranking_score` | REAL | RF predict_proba (0~1) |
| `threshold_passed` | INT | rf_ranking_score ≥ threshold (0.1813, v0.4) |
| `risk_tier` | TEXT | `low` / `medium` / `high` |
| `predicted_at` | TEXT | UTC ISO |

**risk_tier 산출** (FastAPI `risk_tier()`):
- `score >= 0.5` → `high`
- `score >= max(threshold, 0.3)` → `medium`
- 그 외 → `low`

지도 색상은 risk_tier가 아니라 **rf_ranking_score 그대로** 매핑된다 (frontend `colors.js`):

| score | 색상 |
|---|---|
| < 0.137 | 초록 |
| < 0.30 | 노랑 |
| < 0.50 | 주황 |
| ≥ 0.50 | 빨강 |

## region_dryness_timeseries (2,340,188 행, v0.4 신설)

KMA ASOS historical (14 광주·전남 station, 2016-2026) → 실효습도(EH) 5일 가중 평균 → 산림청 등급(EH<30 / <50 / <65 / ≥65) → 622 읍면동 nearest neighbor 매핑.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `region_code` PK | TEXT | region.region_code FK |
| `reference_date` PK | TEXT | YYYY-MM-DD |
| `dryness_class_signal` | REAL | 0.15 / 0.40 / 0.65 / 0.90 (산림청 4단계) |
| `eh` | REAL | 원시 실효습도 (디버그용) |
| `source_station` | INT | 매핑된 ASOS station id |

**Index**: `idx_dryness_time(reference_date)`, `idx_dryness_region(region_code)`.

학습/추론 시 (region_code, reference_date) 키로 join. 미매칭 행은 region 테이블의 `dryness_class_signal` (sigungu broadcast 정적값)으로 fallback.

## 인덱스

```sql
CREATE INDEX idx_event_region ON fire_event(region_code);
CREATE INDEX idx_event_started ON fire_event(event_started_at);
CREATE INDEX idx_tw_region ON training_window(region_code);
CREATE INDEX idx_tw_split ON training_window(split);
CREATE INDEX idx_pred_region ON risk_prediction(region_code);
CREATE INDEX idx_pred_ref ON risk_prediction(reference_time);
```

## 시멘틱 레이어 매핑 가이드 (이주훈 책임용)

- **출처 추적이 필요한 신호**: region 테이블의 `*_source` 컬럼 5개를 join 결과에 노출하면 LLM이 "이 신호의 출처가 무엇인가" 답할 수 있다.
- **사건 ↔ 예측 비교**: `fire_event` ↔ `risk_prediction`을 reference_time 윈도우 + region_code로 join하면 "예측이 적중했는가" 평가 쿼리 가능.
- **시군구 단위 집계**: region 622행을 sigungu_code로 GROUP BY하면 시군구 27행으로 축약 가능.
- **시간 정렬**: 모든 시각 컬럼은 ISO 8601 KST 문자열 (`+09:00` 또는 `+09:00` 미포함). LLM에 시간 비교 요청 시 KST로 명시.

상세 SQL 예시는 [sample_queries.md](sample_queries.md).
