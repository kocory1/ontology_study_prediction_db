# PATCH v4 — 작업 보고서

> 작성일: 2026-05-10
> 대상 패치: `PATCH_v4_dryness_timeseries.md`
> 작업 디렉토리: `/Users/mspark/workspace/ontology/mspark_prediction_db/`

---

## 1. 패치 목적 (요약)

v3의 모순 — `dryness_class_signal`이 region 평균값(정적)이라 같은 region·같은 날 24시점의 rf_score가 hour feature 4개에서만 변동 → 3h batch 적재의 변별력이 약함 → 의미 약함.

**v4 해결**: KMA ASOS 시간자료 historical (2016~2026, 14 ASOS station)을 직접 받아 실효습도(EH) 5일 가중평균 계산 → 622 읍면동에 nearest-neighbor 매핑 → `region_dryness_timeseries` 테이블 신설 → 학습 데이터의 dryness도 시계열 join으로 재구성 → 재학습 → 3h batch grid로 `risk_prediction` 적재.

**24 feature 체계와 컬럼명은 유지**, dryness의 시간 차원만 추가.

---

## 2. 구현된 파일 (신규 5 + 수정 2)

| Task | 파일 | 종류 | 크기 |
|---|---|---|---|
| 06 | `backend/etl/06_fetch_asos_historical.py` | 신규 | 6.3KB |
| 07 | `backend/etl/07_compute_effective_humidity.py` | 신규 | 3.0KB |
| 08 | `backend/etl/08_map_station_to_region.py` | 신규 | 3.6KB |
| 09 | `backend/etl/09_build_dryness_timeseries.py` | 신규 | 2.8KB |
| 10 | `backend/etl/10_populate_risk_prediction_periodic.py` | 신규 | 8.4KB |
| 03 | `backend/etl/03_build_training_windows.py` | 수정 | 12.8KB |
| API | `backend/api/main.py` | 수정 | — |

### 2-1. 03번 수정 핵심

- `region_dryness_timeseries` (region_code, reference_date) → `dryness_class_signal` lookup 추가
- 정적 신호 4개(forest, road, slope, settlement)는 region 테이블 그대로
- dryness만 시계열 join, 미매칭 시 region 정적 dryness로 fallback
- **dryness 매칭 결과: 시계열 5,008 / fallback 20 (99.6% 시간 가변)**

---

## 3. 산출 데이터

| 산출물 | 위치 | 행수 | 비고 |
|---|---|---|---|
| ASOS 시간자료 | `data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/` | ~1.2M | 14 station × 2016-01 ~ 2026-04 |
| 실효습도 일별 | `data/processed/asos_effective_humidity.csv` | 52,665 | 14 station × ~3,800일 |
| station 매핑 | `data/processed/region_to_station.csv` | 622 | 622 읍면동 → 14 ASOS nearest |
| dryness 시계열 (CSV) | `data/processed/region_dryness_timeseries.csv` | 2,340,188 | 622 × 3,769일 |
| training_windows | `data/processed/training_windows.csv` | 5,028 | positive 838 / negative 4,190 |

### 3-1. SQLite 테이블 (`data/sqlite/fire_risk.db`)

| 테이블 | 행수 | 시간 범위 |
|---|---|---|
| `region` | 622 | (정적) |
| `fire_event` | 420 | 2016-01-01 ~ 2026-05-XX |
| `training_window` | 5,028 | 2016-01-01 ~ **2026-05-09** |
| `region_dryness_timeseries` | 2,340,188 | 2016-01-05 ~ 2026-04-30 |
| `risk_prediction` | 2,463,120 | 2025-01-01 ~ **2026-05-10 21:00** (3h grid) |

---

## 4. 작업 중 발견된 이슈와 수정

### 4-1. [백엔드] `T_MAX = 2026-05-31` 하드코딩 — 미래 시점 negative 샘플링

**문제**:
- `03_build_training_windows.py` line 31의 `T_MAX = datetime(2026, 5, 31, ...)`
- negative sample 생성 시 `[T_MIN, T_MAX]` 구간에서 랜덤 샘플링 (line 233-238)
- 오늘이 2026-05-10인데 T_MAX가 5-31이라 **5-11 ~ 5-31 미래 21일 구간에서도 negative 샘플 생성됨**
- training_window의 max(reference_time)이 **2026-05-30 09:00**까지 찍힘
- 미래 시점은 본질적으로 "산불 라벨 없음" → 자명한 음성 신호로 ROC-AUC가 약간 부풀려짐

**영향도**:
- `split_by_year()`에서 2025년 이후를 모두 `test`로 분류 → train/val(≤2024)는 깨끗
- 단, **test set 일부에 미래 시점 negative가 섞여** 평가 지표 신뢰도 ↓

**수정**:
```python
# 변경 전
T_MAX = datetime(2026, 5, 31, 23, 59, tzinfo=KST)

# 변경 후
# 오늘(2026-05-10) 기준 — 미래 시점 negative 샘플링 방지
T_MAX = datetime(2026, 5, 10, 23, 59, tzinfo=KST)
```

### 4-2. [백엔드] `04` 재실행 시 v4 테이블이 drop됨

**문제**:
- `04_load_to_sqlite.py`는 v3 시점 작성된 스크립트라 `region_dryness_timeseries`를 모름
- 04 재실행 후 sqlite_master 확인: `region_dryness_timeseries` 테이블이 사라짐, `risk_prediction`도 0행

**수정**:
- 04 → 09 → train_recall.py → 10 순서로 재실행하여 복구
- (장기적으로는 04에 v4 테이블 보존 로직을 추가하거나, 09를 `04` 다음에 항상 따라 붙이는 방식 검토 필요)

### 4-3. [프론트엔드] TimeSlider 최대치 하드코딩

**문제**:
- `frontend/src/App.jsx:8` `const MAX_ISO = '2026-05-31T00:00:00+09:00'`
- 백엔드 `risk_prediction`이 5-10까지만 있는데 슬라이더는 5-31까지 표시
- 사용자가 5-11 ~ 5-31 구간으로 드래그 시 **데이터 없는 시점 조회**

**수정**:
```jsx
// 변경 전
const MAX_ISO = '2026-05-31T00:00:00+09:00'

// 변경 후
const MAX_ISO = '2026-05-10T21:00:00+09:00'
```

이후 `npm run build`로 `dist/` 재생성 (HMR과 별개로 production 번들 갱신).

### 4-4. [API] `predict_batch()`가 정적 dryness만 사용 — v4 효과 UI 미반영

**문제**:
- `backend/api/main.py:145` (수정 전) — `dryness_class_signal`을 `region` 테이블의 **정적값**에서 읽음
- 학습 데이터는 시계열 dryness로 재구성됐는데 **추론 입력은 v3 정적값** → 같은 region이면 시점이 달라도 dryness feature 동일
- 결과: 모델은 시간 가변 dryness로 학습됐지만 **UI에서 v4 효과 안 보임** (silent 회귀)

**원인**:
- `risk_prediction` 테이블(246만 행)은 API가 직접 조회하지 않음 — 시멘틱 레이어/LLM SQL 분석용 사전 캐시
- 프론트엔드 슬라이더 → `/geojson` → `predict_batch()` 실시간 추론 경로가 별도

**수정**:

1. `get_dryness_ts()` 함수 신규 추가 — `region_dryness_timeseries` 테이블을 `(region_code, 'YYYY-MM-DD') → dryness_class_signal` dict로 일괄 로드 후 `lru_cache(maxsize=1)`로 메모리 캐시

2. `predict_batch()` 수정 — `reference_time.strftime('%Y-%m-%d')`로 lookup, 미매칭 시 region 테이블 정적값 fallback

```python
# 핵심 변경
dts = get_dryness_ts()
ref_date = ref.strftime("%Y-%m-%d")
static_dryness = rm["dryness_class_signal"].values
region_codes = rm["region_code"].astype(str).values
dryness_vals = np.array([
    dts.get((rc, ref_date), static_dryness[i])
    for i, rc in enumerate(region_codes)
], dtype=float)
```

**검증** (uvicorn `--reload` 자동 반영 후):

- `dryness_ts` lookup 캐시: 2,340,188 entries 로드
- 같은 region을 2026-01-22 vs 2026-04-15 두 시점에 추론 → score 차이:
  - max abs diff: **0.3938** (특정 region에서 39%p 차이)
  - mean abs diff: **0.1058** (평균 11%p)
- curl 실측:
  - 2026-01-22 14:00 top3 score: 0.6623 / 0.6547 / 0.6541 (겨울)
  - 2026-04-15 14:00 top3 score: 0.8403 / 0.8380 / 0.8339 (봄 건조기)
  - 계절성 + 시간 가변 dryness가 추론에 그대로 반영됨

**성능 영향**:
- 첫 요청 시 234만 entry dict 로드 1회 (~5초)
- lru_cache 덕분에 이후 요청은 16ms (변경 전과 동일)

### 4-5. [정책] tier 임계값에 임의 고정값 0.3 / 0.5 — 통계적 근거 없음

**문제**:
- v3까지 risk_tier 로직: `score ≥ 0.5 → high`, `score ≥ max(threshold, 0.3) → medium`
- 0.5와 0.3은 **임의 고정값** — 모델 통계에서 도출된 게 아니라 코드에 박혀있던 값
- 추가로 LEGEND의 색상 경계(0.1367)는 옛 threshold 잔재라 현재 threshold(0.1615)와 어긋남
- 박신일 추궁 카드: "왜 0.5? 왜 0.3?" → 답할 근거 없음

**수정 — 3단계 tier 정책으로 재설계**:

| Tier | 정책 | threshold | 통계적 의미 |
|---|---|---|---|
| **심각** (high) | precision ≥ 0.7 만족 최저 t | **0.4630** | 심각 표시한 것의 70%는 진짜 산불 |
| **경계** (medium) | recall ≥ 0.9 만족 중 precision 최대 (기존 단일 threshold) | **0.1615** | 실제 산불의 90%를 경계 이상으로 포함 |
| **안전** (low) | 그 외 | < 0.1615 | — |

```python
# 새 risk_tier 로직 (train_recall.py / main.py / 10 동일)
def risk_tier(score, recall_t, precision_t):
    if score >= precision_t: return "high"
    if score >= recall_t:    return "medium"
    return "low"
```

**수정 파일**:
- `backend/ml/train_recall.py` — `PRECISION_TARGET = 0.70` 추가, `precision_threshold` 계산 + 저장
- `backend/api/main.py` — `get_thresholds()` 신설, 모든 엔드포인트 meta에 두 threshold 노출
- `backend/etl/10_populate_risk_prediction_periodic.py` — 같은 로직 적용
- `frontend/src/colors.js` — 4단계 → 3단계, API meta 기반 동적 경계
- `frontend/src/Map.jsx`, `RegionDetail.jsx`, `App.jsx` — "낮음" → "안전" 라벨, 동적 legend

**검증** (재학습 + 재적재 + uvicorn reload 후):

- `threshold.json`:
  - `recall_threshold`: 0.1615 (rec 0.904 / prec 0.513 / f1 0.654)
  - `precision_threshold`: 0.4630 (rec 0.625 / prec 0.703 / f1 0.661)
  - ROC-AUC 0.9088 (변동 없음)
- API `/healthz`: 두 threshold 모두 노출
- 2026-01-22 14:00 622 region tier 분포: **심각 113 / 경계 133 / 안전 376**
- test set tier 분포 (696행): 심각 121 / 경계 119 / 안전 456
- `risk_prediction` 3h batch 재적재 (2,463,120행): 심각 173,567 / 경계 431,011 / 안전 1,858,542

**발표 메시지**:
> "심각 등급은 **precision 0.7 보장** — 표시한 것의 70%가 실제 산불.
> 경계 이상은 **recall 0.9 보장** — 실제 산불의 90%를 잡음.
> 두 임계값 모두 모델 통계에서 도출, 임의 고정값(0.3·0.5) 제거."

---

## 5. 재실행 순서 (이슈 발견 후)

```
1. 03_build_training_windows.py 수정 (T_MAX)
2. 03 재실행 → training_windows.csv (5,028행)
3. 04_load_to_sqlite.py 재실행 → fire_risk.db 갱신
4. 09_build_dryness_timeseries.py 재실행 → region_dryness_timeseries 복구 (2.34M)
5. backend/ml/train_recall.py 재실행 → model.pkl, threshold.json 갱신
6. 10_populate_risk_prediction_periodic.py 재실행 → risk_prediction 재적재 (2.46M)
7. App.jsx MAX_ISO 수정 + npm run build
8. backend/api/main.py 수정 (predict_batch에 시계열 dryness lookup)
9. uvicorn --reload 자동 반영 + curl 검증 (max abs diff 0.39 확인)
10. train_recall.py / main.py / 10 / frontend(colors·Map·RegionDetail·App)에 3단계 tier 정책 적용
11. train_recall.py 재실행 → 새 threshold 저장 (recall 0.1615 / precision 0.4630)
12. 10 재실행 → risk_prediction 새 tier로 재적재 (2.46M, 심각 17만 / 경계 43만 / 안전 186만)
13. npm run build → 새 색상 정책 반영
14. uvicorn reload 트리거 + curl 검증 (meta에 두 threshold 노출 확인)
```

---

## 6. 모델 성능 변화

| 지표 | v3 (정적 dryness) | v4-1차 (T_MAX 5-31) | **v4-최종 (T_MAX 5-10)** |
|---|---|---|---|
| ROC-AUC | 0.909 | 0.9106 | **0.9088** |
| Recall | 0.904 | 0.9044 | **0.9044** |
| Precision | — | 0.486 | **0.5125** |
| F1 | — | 0.6324 | **0.6543** |
| Threshold | 0.145 | 0.1813 | **0.1615** |
| TP / FN / FP / TN | — | 123 / 13 / 130 / 471 | **123 / 13 / 117 / 443** |
| Train / Test | — | 4,291 / 737 | **3,911+421(val) / 696** |

### 해석

- ROC-AUC가 0.0018 미세 ↓ — 미래 음성(쉬운 negative)이 빠지면서 자연스러운 보정
- Precision/F1은 ↑ — test set이 깨끗해져 모델 평가가 더 정확
- Recall은 정책 고정(≥ 0.9 만족 중 precision 최대)이라 동일
- 발표 본문 수치 변화 미미 + **시간 정합성 확보 + 정직성 ↑**

---

## 7. risk_prediction 3h batch 적재 결과

```
622 region × 3,960 시점 (2025-01-01 ~ 2026-05-10, 3h grid) × horizon 24h
= 2,463,120 행
```

**Tier 분포**:
- high: 141,345 (5.7%)
- medium: 170,319 (6.9%)
- low: 2,151,456 (87.3%)

**시간 정합성 검증**:
```
training_window           : 2016-01-01 ~ 2026-05-09 17:00  ✓ 오늘 이전
risk_prediction           : 2025-01-01 ~ 2026-05-10 21:00  ✓ 오늘
region_dryness_timeseries : 2016-01-05 ~ 2026-04-30        ✓ ASOS 종료일
```

---

## 8. 발표 메시지 (정직 표현)

> "**dryness_class_signal을 정적에서 시간 가변으로 승격**시켰습니다. KMA ASOS 시간자료 historical (2016-2026, 광주·전남 14 ASOS station)을 직접 받아 실효습도를 5일 가중 평균(산림청 공식)으로 계산하고, 14 ASOS를 622 읍면동에 nearest-neighbor로 매핑해 `region_dryness_timeseries` 테이블에 약 234만 행을 적재했습니다.
>
> **batch 적재는 3시간 grid**로, 산림청 산불위험예보 갱신 주기와 정합. 학습 데이터의 dryness도 시간 가변으로 다시 채워 재학습했고, **ROC-AUC 0.9088, recall 0.9044, threshold 0.1615**.
>
> 박민수 자리에서 **시간 가변 처리까지 통합**했기 때문에, 다음 단계 이주훈 책임/김성욱 대표가 받는 SQLite는 정적 신호 4개 + 시간 가변 신호 1개 + 시간 feature 14개의 완전한 시간 grid가 깔린 상태입니다."

---

## 9. v3 → v4 변경 요약

| 변경 | 내용 |
|---|---|
| 신규 파일 | `06_fetch_asos_historical.py`, `07_compute_effective_humidity.py`, `08_map_station_to_region.py`, `09_build_dryness_timeseries.py`, `10_populate_risk_prediction_periodic.py` |
| 수정 | `03_build_training_windows.py` (dryness 시계열 join + T_MAX 5-10), `backend/api/main.py` (`get_dryness_ts`/`get_thresholds`, 시계열 dryness lookup, 3단계 tier 로직), `backend/ml/train_recall.py` (precision_threshold 추가), `backend/etl/10_populate_risk_prediction_periodic.py` (3단계 tier), `frontend/src/{App,Map,RegionDetail,colors}` (3단계 안전/경계/심각, 동적 legend), `frontend/src/App.jsx` (MAX_ISO 5-10) |
| 신규 SQL | `region_dryness_timeseries` 테이블 + 인덱스 2개 |
| 신규 데이터 | ASOS raw csv ~150MB, EH csv 52,665행, station 매핑 622, dryness 시계열 2.34M행 |
| 재학습 | model.pkl, threshold.json (2026-05-10 갱신) |
| risk_prediction | 1,509행(test) → **2,463,120행** (3h batch) |

---

## 10. 잔여 / 후속 작업

- [ ] `04_load_to_sqlite.py`에 v4 테이블 보존 로직 추가 (재실행 시 09 자동 호출 또는 v4 테이블 skip)
- [ ] 6h horizon batch 추가 적재 여부 (현재 24h만, 발표 시연에 6h vs 24h 비교 필요시 추가)
- [ ] ASOS 도서지역(신안·진도·완도) 매핑 거리 검토 — 50km 이상 시 sigungu fallback 옵션
- [ ] 프론트엔드 MAX_ISO를 `/api/meta` 같은 엔드포인트에서 동적으로 받도록 리팩터 (하드코딩 제거)
- [ ] DB 658MB — 단톡방 첨부 vs 클라우드 링크 결정

---

## 11. 검증 SQL / API (재현용)

```bash
# API 동작 + 시간 가변 dryness 반영 확인
curl -s "http://127.0.0.1:8000/healthz"
# 기대: {"ok":true,"regions":622,"threshold":0.1615...}

curl -s "http://127.0.0.1:8000/predict/batch?reference_time=2026-01-22T14:00:00%2B09:00&window=24" | jq '.predictions | sort_by(-.rf_ranking_score) | .[0:3]'
curl -s "http://127.0.0.1:8000/predict/batch?reference_time=2026-04-15T14:00:00%2B09:00&window=24" | jq '.predictions | sort_by(-.rf_ranking_score) | .[0:3]'
# 기대: 두 시점 top3 score가 유의미하게 다름 (계절·dryness 차이 반영)
```

```sql
-- 시간 정합성 (모든 테이블 끝 시점이 오늘 이전)
SELECT 'training_window' AS t, MIN(reference_time), MAX(reference_time) FROM training_window
UNION ALL
SELECT 'risk_prediction', MIN(reference_time), MAX(reference_time) FROM risk_prediction
UNION ALL
SELECT 'region_dryness_timeseries', MIN(reference_date), MAX(reference_date) FROM region_dryness_timeseries;

-- dryness가 시간 가변임을 확인 (같은 region이 날짜마다 다른 값)
SELECT region_code, reference_date, dryness_class_signal
FROM region_dryness_timeseries
WHERE region_code = '29110101'
  AND reference_date BETWEEN '2026-01-15' AND '2026-01-25'
ORDER BY reference_date;

-- training_window의 dryness도 시계열 반영됐는지
SELECT reference_time, dryness_class_signal
FROM training_window
WHERE region_code = '29110101'
ORDER BY reference_time
LIMIT 20;

-- risk_prediction tier 분포
SELECT risk_tier, COUNT(*) FROM risk_prediction GROUP BY risk_tier;
```

---

*보고서 끝. PATCH v4 완료.*
