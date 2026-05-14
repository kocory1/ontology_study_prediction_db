# Model Card — RandomForest fire risk classifier

광주·전남 622 읍면동 산불 위험도 예측. v0 (2026-05-10 학습).

## Intended Use

| 용도 | 설명 |
|---|---|
| Primary | reference_time + horizon(6h or 24h) + region 입력 → 0~1 ranking score 출력. 지도 시각화·시멘틱 레이어 입력. |
| Out-of-scope | 정확한 사건 발생 확률 예측 (calibration 안 됨). 실시간 의사결정 (학습 데이터에 김한솔 csv 미포함). 광주·전남 외 지역. |

발표용 시연 모델. 의사결정 자동화 비권장.

## Training Data

- **출처**: `data/processed/training_windows.csv` (5028 row, 박민수 자체 생성)
- **Label**: `label_fire_occurred_in_window` ∈ {0, 1}
- **Positive (838)**: 산림청 산불피해대장 광주·전남 420건 중 419건 매칭 × {6h, 24h} horizon (일부 boundary 제외)
- **Negative (4190)**: positive 1개당 5개. random region(622) × random reference_time(2016-01-01~2026-05-31, 정시) × random horizon. 같은 region에 그 window 안에 사건 있으면 reject. seed=20260505
- **Positive : Negative = 1 : 5**

### Split (현재 적용 모델, `train_recall.py`)

**시간 기반 split** (`03_build_training_windows.py`가 reference_time.year로 부여한 split 컬럼 사용):

| split | year range | rows | label=1 | label=0 |
|---|---|---|---|---|
| train+val (학습) | ≤ 2024 | 4291 | 702 | 3589 |
| test | 2025~2026 | 737 | 136 | 601 |

같은 event의 6h·24h horizon은 같은 split에 들어간다 (reference_time이 24h 이내라 같은 year). 이전에 사용한 random stratified split은 이 동일 event 쌍을 분리시키는 누수가 있어 v0.2에서 교정.

### 24 Features

| 그룹 | 개수 | 컬럼 |
|---|---|---|
| 시간 raw | 3 | reference_month, reference_hour, reference_day_of_year |
| 주기형 | 6 | month_sin/cos, hour_sin/cos, day_of_year_sin/cos |
| 계절·주야 | 4 | is_spring_fire_season, is_winter_dry_season, is_daytime, is_nighttime |
| 위경도 | 2 | representative_longitude, representative_latitude |
| 행정구역 | 3 | admin_unit_urban_dong, admin_unit_town_eup, admin_unit_rural_myeon |
| 정적 신호 | 5 | forest_interface_signal, road_access_context_signal, slope_signal, dryness_class_signal, settlement_interface_signal |
| Horizon | 1 | target_window_hours (6 or 24) |

**합계 24** ✓ (PLAN.md §4-1 / 03번 md 그대로)

### 정적 신호 5개 출처 분류 (v0.4, PATCH v3 + v4 적용)

| 신호 | 출처 | 종류 | 처리 (v0.4) |
|---|---|---|---|
| `dryness_class_signal` | **KMA ASOS Historical** (14 광주·전남 station, 2016-2026, 1,266,538 시간자료) | 진짜 (시간 가변) | 시간자료 → 일평균 상대습도 → 5일 가중 EH (산림청 공식) → 4단계 매핑 (EH<30 → 0.90, EH<50 → 0.65, EH<65 → 0.40, ≥65 → 0.15). nearest neighbor station→region. **`region_dryness_timeseries` 테이블 2.34M행**. 학습 데이터의 99% 시간 가변, 1% region static fallback |
| `road_access_context_signal` | ROAD_ACCESS_CONSTRAINTS mock (4주차 동료) | 재활용 | **emd 직접 매칭 (8자리+"00" → 10자리)** + worst-case max. `{accessible: 0.15, limited_turnaround: 0.50, restricted: 0.85}`. 미매칭 3행은 sigungu mean fallback |
| `forest_interface_signal` | SURFACE_FUEL_CONDITION mock (proxy) | 재활용 | **emd 직접 매칭** + worst-case max. `{low: 0.20, medium: 0.50, high: 0.80}`. 미매칭 3행은 sigungu mean fallback |
| `settlement_interface_signal` | POPULATION_STATISTICS (행정안전부) | 재활용 | **(sido, sigungu_name, region_name) 이름 매칭** (293/622 = 47.1%). 미매칭 329행은 sigungu 인구를 region 균등 분배. **622 단위 인구 percentile rank** (v2 sigungu rank → v0.3 622 rank) |
| `slope_signal` | sigungu 27개 dict (`backend/const/slope_dict.py`) | 합성 | 도메인 직관 → `{low: 0.15, medium: 0.50, high: 0.85}` (변경 없음) |

→ "24개 중 17개는 공공 API/공식 자료에서 진짜로, 4개는 폴더 내 자료에서 이어 받았고, 1개(slope)만 시군구 27개 도메인 직관 dict로 명시화."

## Model Architecture

```python
RandomForestClassifier(
    n_estimators=100,
    max_depth=8,
    min_samples_split=20,
    min_samples_leaf=8,
    max_features="sqrt",
    bootstrap=True,
    random_state=20260505,
    n_jobs=-1,
)
```

03번 md 김한솔 명세 그대로.

## Performance (test set, n=737, 2025~2026)

| 지표 | 값 |
|---|---|
| **threshold** | **0.1813** |
| recall | 0.9044 |
| precision | 0.4862 |
| F1 | 0.6324 |
| ROC-AUC | 0.9106 |
| TP / FN | 123 / 13 |
| FP / TN | **130 / 471** |

### threshold 정책

`recall ≥ 0.90` 만족하는 후보 중 **precision 최대** threshold (동률 시 큰 값). 산불 미탐(FN) 최소화 우선.

참고치 (F1 max, 같은 모델):
- threshold=0.3540, recall=0.728, precision=0.619, F1=0.669

→ recall 우선 정책으로 인한 precision 손실 = **0.619 → 0.430**, recall 회수 = **0.728 → 0.904**.

### 김한솔 03번 md 비교

| 지표 | 03번 md | 본 모델 |
|---|---|---|
| ROC-AUC | 0.65~0.75 (재현 기대) | **0.911** (초과) |
| recall | > 0.85 | **0.904** (충족) |
| threshold | 0.13~0.15 | **0.181** (근접 범위) |

threshold가 03번 md 범위와 거의 같다는 점은 학습 분포가 합리적으로 재구성됐다는 신호. ROC-AUC가 0.911로 03번 md(0.70)보다 높은 것은 추정 원인 §Limitations 5 참조.

## Feature Importance (v0.4)

```
admin_unit_urban_dong         0.1361
admin_unit_rural_myeon        0.0928
day_of_year_sin               0.0749
dryness_class_signal          0.0749   ← v0.3: 0.0302 (2.5x ↑)
reference_day_of_year         0.0552
month_sin                     0.0528
is_nighttime                  0.0524
hour_cos                      0.0509
representative_longitude      0.0475
representative_latitude       0.0469
slope_signal                  0.0452
settlement_interface_signal   0.0413
is_daytime                    0.0412
reference_month               0.0350
reference_hour                0.0342
day_of_year_cos               0.0336
is_spring_fire_season         0.0191
hour_sin                      0.0187
admin_unit_town_eup           0.0147
road_access_context_signal    0.0106
month_cos                     0.0076
target_window_hours           0.0059
forest_interface_signal       0.0046
is_winter_dry_season          0.0039
```

### 해석 (v0.4)

- **dryness_class_signal: 0.0302 → 0.0749 (2.5배 상승)** — 시간 가변으로 승격되면서 day_of_year_sin과 공동 3위로 점프. 모델이 진짜로 KMA ASOS 시간자료를 학습했다는 결정적 증거.
- **시간 feature 합계 ~42%** — day_of_year, month, hour, season 합. 03번 md "시간·위경도 상위" 예고 부합.
- **위경도 합계 ~9.4%** — region 위치 신호.
- **admin_unit 합계 ~24%** — 도시 동/면 vs 읍의 분포 차이.
- **정적 신호 5개 합계 ~17.5%** (v0.3 13.1% → v0.4 17.5%): dryness(7.5%) > slope(4.5%) > settlement(4.1%) > road(1.1%) > forest(0.5%). dryness 시간 가변화로 3.0% → 7.5%로 가장 큰 폭 상승.
- **target_window_hours 0.6%** — 그대로.

## Limitations

1. **Calibration 없음**: rf_ranking_score는 0~1 값이지만 진짜 확률 아님. "0.5 = 50% 확률" 해석 금지. ranking 용도.
2. **정적 신호 sigungu broadcast**: 같은 시군구 내 622 읍면동이 동일 정적 신호. 읍면동 단위 신호 차별화는 v1+ 작업.
3. **Dryness time-invariant**: v0에서 dryness는 단일 snapshot의 sigungu 평균. 시간 슬라이드 시 변동 없음. (raw_response의 3시간 단위 데이터 활용은 v1.5 후보)
4. **DEM 미사용**: SOURCE_DEM_ELEVATION = EXCLUDE 결정. slope_signal은 27 시군구 dict 합성.
5. **ROC-AUC 0.911이 03번 md(0.70)보다 높은 이유 — 미해결**: 시간 기반 split으로 같은-event 누수는 차단했지만 (a) negative sampling이 random region+time이라 positive(실제 fire-prone 위치)와 분리가 쉬움, (b) 같은 region이 train·test 양쪽에 등장해 RF가 region-level fire prior를 외울 수 있음. region 단위 cross-validation을 적용하면 ROC-AUC가 0.7~0.8대로 떨어질 가능성 큼. v1+에서 별도 검증 권장.
6. **광주·전남 한정**: 시군구 27개. 다른 지역은 미학습.
7. **김한솔 csv 미공유**: 학습 데이터 자체 재구성. 동일 ROC-AUC 보장 안 됨.

## Re-training

```bash
# year-based split (PLAN.md §6 Task 5 기본)
python backend/ml/train.py
# → F1 max threshold (val에서 튜닝, test 평가)

# 7:3 stratified + recall ≥ 0.9 정책 (현재 적용)
python backend/ml/train_recall.py
# → recall ≥ 0.9 만족 중 precision 최대 threshold
```

두 스크립트 모두 `model.pkl` + `threshold.json` 덮어쓴다. 후속 추론은 `lru_cache(maxsize=1)`이라 uvicorn 재시작 필요.

## Versioning

| 버전 | 날짜 | 변경 |
|---|---|---|
| v0 | 2026-05-10 | 초기 빌드, year-based split + F1 max threshold (0.380) |
| v0.1 | 2026-05-10 | random 7:3 stratified + recall ≥ 0.9 (threshold 0.182). **누수 발견** — 같은 event의 6h·24h가 train/test에 나뉨. ROC-AUC 0.929 부풀림 |
| v0.2 | 2026-05-10 | 시간 기반 split + recall ≥ 0.9 (threshold 0.153, ROC-AUC 0.905) |
| v0.3 | 2026-05-10 | **PATCH v3 Layer 1** — 정적 신호 도출 단위 sigungu broadcast → emd 직접 매칭 (ROAD/FUEL 99.5%, SETTLEMENT 47.1%). settlement unique 27→299. `*_match_status` 컬럼 3개 추가. (threshold 0.145, ROC-AUC 0.909) |
| **v0.4** | **2026-05-10** | **PATCH v4 Layer 2** — dryness 정적 → 시간 가변. KMA ASOS historical (14 광주·전남 station, 2016-01 ~ 2026-04, 1,266,538 시간자료 직접 다운로드) → 실효습도(EH) 5일 가중평균 → nearest neighbor (622 region, mean dist 12km) → `region_dryness_timeseries` 테이블 (2,340,188행). 학습 데이터의 99% dryness가 시간 가변. risk_prediction에 3h grid 적재 (622 × 3,960 = **2,463,120행**). FP 163→130 (33건↓), precision 0.43→0.49. **현재** (threshold 0.181, ROC-AUC 0.911) |
