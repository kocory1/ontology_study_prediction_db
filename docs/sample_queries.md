# Sample SQL Queries — 이주훈 책임용

시멘틱 레이어 ↔ SQL 매핑 시연을 위한 질의 묶음. SQLite (`data/sqlite/fire_risk.db`) 기준.

## 사용법

```bash
sqlite3 data/sqlite/fire_risk.db
```

또는 Python:

```python
import sqlite3
conn = sqlite3.connect("data/sqlite/fire_risk.db")
conn.row_factory = sqlite3.Row
```

각 쿼리에는 **자연어 질의**(LLM 입력 예시) → **SQL** → **기대 출력 형태**를 함께 표기. 시멘틱 레이어 정의 시 참고.

---

## Q1. 시군구별 평균 위험도

> "광주·전남 시군구별 평균 산불 위험도가 가장 높은 곳은?"

```sql
SELECT
    r.sigungu_name,
    r.sido_name,
    AVG(p.rf_ranking_score) AS avg_risk,
    COUNT(*) AS n_pred
FROM risk_prediction p
JOIN region r ON p.region_code = r.region_code
GROUP BY r.sigungu_name, r.sido_name
ORDER BY avg_risk DESC
LIMIT 10;
```

→ `sigungu_name | sido_name | avg_risk | n_pred` 행. 위험도 상위 시군구 확인.

---

## Q2. 정적 신호 출처 추적 (시멘틱 레이어 핵심 시연)

> "곡성군의 산림 접점 신호와 경사 신호는 각각 어디서 왔어?"

```sql
SELECT
    region_name,
    forest_interface_signal,
    forest_interface_source,
    slope_signal,
    slope_source,
    dryness_class_signal,
    dryness_source
FROM region
WHERE sigungu_name = '곡성군'
ORDER BY region_name;
```

→ 11개 읍면 모두 동일한 `forest_interface_source = SURFACE_FUEL_CONDITION_mock`, `slope_source = sigungu_dict_v1`, `dryness_source = OFFICIAL_FIRE_RISK_FORECAST` 표시. **"이 값은 mock인가 진짜인가"** 답할 수 있음.

---

## Q3. threshold 통과 high-risk + 실제 발생 여부 (정답·예측 비교)

> "예측에서 threshold를 넘은 high-risk 케이스 중 실제로 사건이 발생했던 곳은?"

```sql
SELECT
    r.region_name,
    r.sigungu_name,
    p.reference_time,
    p.rf_ranking_score,
    p.risk_tier,
    CASE WHEN e.event_id IS NOT NULL
         THEN '실제 발생'
         ELSE '발생 없음'
    END AS actual,
    e.event_started_at,
    e.cause_category
FROM risk_prediction p
JOIN region r ON p.region_code = r.region_code
LEFT JOIN fire_event e ON e.region_code = p.region_code
   AND e.event_started_at BETWEEN p.reference_time
                              AND datetime(p.reference_time, '+' || p.target_window_hours || ' hours')
WHERE p.threshold_passed = 1
ORDER BY p.rf_ranking_score DESC
LIMIT 50;
```

→ 적중(`실제 발생`) vs 오탐(`발생 없음`) 구분 가능. recall 0.9 정책 모델이라 적중 비율 높음.

---

## Q4. 봄철(2~5월) 광주·전남 사건 상위 시군구

> "봄철에 산불이 가장 많이 났던 광주·전남 시군구 5곳"

```sql
SELECT
    sigungu,
    COUNT(*) AS n_events,
    SUM(damage_area_ha) AS total_damage_ha
FROM fire_event
WHERE substr(event_started_at, 6, 2) BETWEEN '02' AND '05'
GROUP BY sigungu
ORDER BY n_events DESC
LIMIT 5;
```

→ PLAN.md 검증의 봄철 spike 재현. 순천·화순·보성 등 상위.

---

## Q4-bis. dryness 시간 가변 확인 (v0.4) ⭐

> "곡성읍의 1월 15일~25일 일별 dryness 변동 보여줘"

```sql
SELECT r.region_name, dts.reference_date,
       dts.dryness_class_signal AS dryness, dts.eh
FROM region_dryness_timeseries dts
JOIN region r ON dts.region_code = r.region_code
WHERE r.region_name = '곡성읍'
  AND dts.reference_date BETWEEN '2026-01-15' AND '2026-01-25'
ORDER BY dts.reference_date;
```

→ 1/20일 EH 42.3(높음 0.65), 1/22일 EH 52.7(보통 0.40) 등 **일별로 진짜 변동**. v0.3까지는 region 단일 정적값이라 같은 region이면 항상 같은 dryness였으나 v0.4에서 KMA ASOS historical 기반 시계열로 회복.

## Q5. 곡성 사건(2026-01-22) 시점 곡성군 11개 읍면 위험도

> "곡성 사건 직전 시점에 곡성군 어느 읍면이 가장 위험했어?"

```sql
SELECT
    r.region_name AS 읍면,
    p.rf_ranking_score AS 점수,
    p.risk_tier AS 등급,
    p.target_window_hours AS 윈도우_h
FROM region r
LEFT JOIN risk_prediction p ON p.region_code = r.region_code
WHERE r.sigungu_name = '곡성군'
  AND date(p.reference_time) = '2026-01-22'
ORDER BY p.rf_ranking_score DESC NULLS LAST;
```

→ 곡성읍·목사동면 등 score 0.4대 medium tier. (기본 risk_prediction은 7:3 split 결과라 곡성 사건 시각 데이터가 안 들어 있을 수 있음 — Q5'를 사용)

### Q5'. (대안) FastAPI batch 엔드포인트 활용

```bash
curl "http://127.0.0.1:8000/predict/batch?reference_time=2026-01-22T14:00:00%2B09:00&window=24" \
  | jq '.predictions | map(select(.region_code | tostring | startswith("46720")))'
```

11개 곡성 읍면 모두 medium(주황)으로 반환됨.

---

## Q6. 정적 신호와 사건 발생률 상관

> "산림 접점 신호가 높은 지역이 실제로 산불이 더 많이 났어?"

```sql
WITH region_events AS (
    SELECT
        r.region_code,
        r.sigungu_name,
        r.forest_interface_signal,
        r.dryness_class_signal,
        COUNT(e.event_id) AS event_count
    FROM region r
    LEFT JOIN fire_event e ON e.region_code = r.region_code
    GROUP BY r.region_code
)
SELECT
    CASE
        WHEN forest_interface_signal < 0.25 THEN '1. low'
        WHEN forest_interface_signal < 0.40 THEN '2. medium'
        ELSE '3. high'
    END AS forest_class,
    AVG(event_count) AS avg_events_per_region,
    SUM(event_count) AS total_events,
    COUNT(*) AS n_regions
FROM region_events
GROUP BY forest_class
ORDER BY forest_class;
```

→ 신호 등급별 사건 평균. signal과 outcome이 monotonic하면 신호의 valid 입증.

---

## Q7. 인구 percentile rank vs 사건 빈도

> "인구가 많은 지역에 산불이 더 많이 나? 적게 나?"

```sql
SELECT
    CASE
        WHEN settlement_interface_signal < 0.34 THEN '하위 1/3'
        WHEN settlement_interface_signal < 0.67 THEN '중위 1/3'
        ELSE '상위 1/3'
    END AS pop_tier,
    AVG(rf_ranking_score) AS avg_predicted_risk,
    (SELECT COUNT(*) FROM fire_event e
     WHERE e.region_code IN (
         SELECT r2.region_code FROM region r2 WHERE
            CASE
                WHEN r2.settlement_interface_signal < 0.34 THEN '하위 1/3'
                WHEN r2.settlement_interface_signal < 0.67 THEN '중위 1/3'
                ELSE '상위 1/3'
            END = pop_tier
     )) AS actual_events
FROM region r
JOIN risk_prediction p ON p.region_code = r.region_code
GROUP BY pop_tier;
```

→ 인구가 많은(도시) 지역일수록 사건은 많지만 면적당 risk는 다를 수 있음 — 발표 토론 자료.

---

## Q8. region_code 매핑 시연 (행정안전부 ↔ ADMIN 8자리)

> "곡성읍의 행정구역 코드는?"

```sql
SELECT region_code, region_name, sigungu_code, sigungu_name, sido_name
FROM region
WHERE region_name = '곡성읍';
```

→ `46720250 | 곡성읍 | 46720 | 곡성군 | 전라남도`. 5자리 sigungu_code(46720)는 mock과 공식 API 모두 공유 — 시멘틱 레이어 join 키.

---

## Q9. 시간 feature가 어떻게 들어가는지

> "동일 region이라도 시간대에 따라 점수가 어떻게 달라져?"

```sql
SELECT
    p.reference_time,
    p.target_window_hours,
    p.rf_ranking_score,
    p.risk_tier,
    -- training_window에서 같은 reference_time의 시간 feature 매칭 (학습 분포 확인용)
    tw.is_daytime, tw.is_nighttime,
    tw.is_spring_fire_season, tw.is_winter_dry_season
FROM risk_prediction p
LEFT JOIN training_window tw
       ON tw.region_code = p.region_code
      AND tw.reference_time = p.reference_time
      AND tw.target_window_hours = p.target_window_hours
WHERE p.region_code = '46720250'  -- 곡성읍
ORDER BY p.reference_time;
```

→ 시간대(주간/야간), 계절(봄철/겨울 건조)이 동시에 보이면서 점수 변동 확인.

---

## Q10. 학습 분포 sanity check

```sql
-- positive : negative 비율
SELECT label_fire_occurred_in_window, COUNT(*)
FROM training_window
GROUP BY label_fire_occurred_in_window;
-- → 0:4190, 1:838 (1:5)

-- horizon 분포
SELECT target_window_hours, COUNT(*)
FROM training_window
GROUP BY target_window_hours;
-- → 6:2577, 24:2451

-- region별 positive 빈도 (사건 많은 곳)
SELECT
    r.region_name, r.sigungu_name,
    SUM(tw.label_fire_occurred_in_window) AS pos_count
FROM training_window tw
JOIN region r ON r.region_code = tw.region_code
GROUP BY r.region_code
HAVING pos_count > 0
ORDER BY pos_count DESC
LIMIT 10;
```

---

## 시멘틱 레이어 정의 후보 (제안)

이주훈 책임의 시멘틱 레이어에서 정의될 만한 개념과 그에 대응하는 SQL 패턴:

| 시멘틱 개념 | SQL 패턴 |
|---|---|
| `Region` (관측 대상) | `region` 테이블 단일 row |
| `RiskScore`(region, time, window) | `risk_prediction` row → rf_ranking_score |
| `RiskTier`(region, time, window) | `risk_prediction.risk_tier` |
| `StaticSignal`(region, type) | `region.<signal_name>` + `region.<signal_name>_source` |
| `FireEvent`(region, time) | `fire_event` row |
| `PredictionAccuracy` | Q3 패턴 (predicted vs actual join) |
| `SignalProvenance`(signal, region) | `region.<signal_name>_source` 직접 노출 |

LLM이 "곡성 사건 직전 위험도"를 묻는다면 → `RiskScore('곡성군', '2026-01-22T13:00', 24h)` → `risk_prediction` 또는 `/api/predict` 호출.
