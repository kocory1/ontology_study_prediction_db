# 5/22 사인의집 발표 초안 — 박민수 5주차 빌드업

**일자**: 2026-05-22 (목)
**자리**: 화재 재난 온톨로지 5주차 모임
**시간 예상**: 본인 발표 15~20분 + Q&A 10분
**역할**: 김한솔(4주차 RandomForest) → **박민수(5주차 예측 DB + 지도)** → 이주훈 책임(시멘틱 레이어 SQL) → 김성욱 대표(LLM 자연어 질의응답)

박신일 대표 강조: **"Claude로 만든 자료를 설명할 줄 알아야 한다"** → 본 발표는 그 모범 답안.

---

## 발표 흐름 (제안)

### 1. 자리 잡기 (1분)

> "저는 박민수입니다. 4주차 김한솔 책임의 RandomForest 모델을 받아 **광주·전남 622개 읍면동 단위 산불 위험도 예측 DB와 지도 시각화**를 5주차 산출물로 만들었습니다. 다음 단계는 이주훈 책임의 시멘틱 레이어 SQL과 김성욱 대표의 LLM 자연어 질의응답으로 이어집니다."

### 2. 제약 한 줄 (30초)

> "한 가지 짚고 시작하면, **김한솔 책임의 학습 csv와 모델 가중치는 공유되지 않았습니다.** 03번 md의 24 feature 명세와 검증 기준만 가지고 학습 데이터 자체를 재구성했고, 박신일 대표가 강조하신 정직성 원칙에 맞춰 어디까지가 진짜고 어디서부터 재활용·합성인지 명시 추적하는 구조로 설계했습니다."

### 3. 데이터의 결 — v2 정직 표현 ⭐ (3분)

> "24 feature 중 정적 신호 5개의 출처를 다음과 같이 분류했습니다."

| 신호 | 출처 | 종류 |
|---|---|---|
| `dryness_class_signal` | 산림청 공식 API (`SOURCE_OFFICIAL_FIRE_RISK_FORECAST`) | **진짜** |
| `road_access_context_signal` | 4주차 동료 mock | **재활용** |
| `forest_interface_signal` | 4주차 동료 mock (proxy) | **재활용** |
| `settlement_interface_signal` | 행정안전부 인구 통계 | **재활용** (percentile rank) |
| `slope_signal` | 시군구 27개 도메인 직관 dict | **합성** |

> "**24개 중 17개는 공공 API/공식 자료에서 진짜로, 4개는 폴더 내 자료에서 이어 받았고, 1개(slope)만 시군구 27개 도메인 직관 dict로 명시화했습니다. 모델 학습은 sklearn으로 진짜입니다.**"
>
> "특히 slope는 4월 30일 결정에서 `SOURCE_DEM_ELEVATION = EXCLUDE`로 빠진 후, 김한솔도 03번 md에서 'low/medium/high class를 0~1 점수로 변환'한 휴리스틱을 썼다는 게 명시돼 있어 그 휴리스틱을 시군구 27개 dict로 재현성 있게 명시화한 것입니다."
>
> "이 출처는 region 테이블의 `*_source` 컬럼 5개에 그대로 저장되어 LLM이 '이 신호 어디서 왔어?' 물으면 답할 수 있습니다."

### 4. 시연 — 지도 (5분, 핵심)

> "직접 보여드리겠습니다."

**시연 시퀀스 (v0.4)**:
1. http://127.0.0.1:5173 열기. 광주·전남 지도, 622 폴리곤이 색으로 분류됨.
2. 시간 슬라이더를 **2026-01-22 14:00 KST**(곡성 사건 직전)으로 이동.
3. **곡성군 11개 읍면 중 10개가 high tier(빨간색)** 표시됨 (옥과면 0.581 최고). v0.3에서는 모두 medium이었지만 v0.4 dryness 시간 가변으로 high로 승급.
4. 곡성읍 폴리곤 클릭 → 사이드바에 score 0.487, threshold 통과 ✓ 표시.
5. **6h ↔ 24h 토글** 보여주기. 24h이 더 높게 잡힘.
6. **시간 슬라이더 1시간씩 슬라이드**하면 색상이 미세하게 변함. **하루 단위로 슬라이드하면 dryness가 진짜로 변동** — 2026-01-20(EH 42 → dryness 0.65)일과 2026-01-22(EH 53 → dryness 0.40)일이 다르게 보임.
7. 슬라이더를 **2026-04 봄철**로 이동 → 전체적으로 빨강 비율 증가. 같은 곡성읍 평균 점수가 1월 0.36 → 4월 0.58로 변동.
8. 슬라이더를 **2026-07 여름**으로 → 다시 초록 비율 증가.

**나레이션 포인트**:
- "임계값 0.181을 넘으면 사이드바에 'threshold 통과 ✓' 표시. 색상은 별도로 4단계 매핑."
- "v0.4에서 시간 슬라이드 시 시간 feature 14개 + dryness가 변합니다. dryness는 KMA ASOS 시간자료에서 계산한 일별 실효습도라 **하루 단위로 진짜로 변동**합니다 — 1시간 슬라이드는 하루 안의 시간대 패턴, 일/주/월 슬라이드는 계절 + 건조도 변동."
- "곡성 사건일을 시연한 이유: 2026-01-22 곡성읍 EH가 52.7로 보통 등급(0.40)인데, 모델은 그 입력을 받고도 시간 feature(겨울 건조 시즌, day_of_year)와 결합해 high tier(0.487~0.581)로 잡아냈습니다."

### 5. 모델 성능 (3분, 정직 우선) — v0.4

| 지표 | 값 | 03번 md 목표 |
|---|---|---|
| threshold | **0.181** | 0.13~0.15 (근접) |
| recall | **0.904** | > 0.85 (충족) |
| precision | 0.486 | — |
| F1 | 0.632 | — |
| ROC-AUC | 0.911 | ≥ 0.65 (초과) |
| FP / FN | 130 / 13 | — |

> "RandomForest n=100, depth=8, seed=20260505. 03번 md의 김한솔 명세 그대로입니다. **시간 기반 split으로 train+val(2024 이전)과 test(2025~2026)을 가른 뒤** 학습했고, recall 0.9 우선 정책으로 임계값 0.181을 잡았습니다. 산불 미탐(FN)을 최소화하는 선택이라 precision은 0.486인데, **v0.3의 0.43에서 v0.4의 dryness 시간 가변화로 false positive가 33건 줄어 0.49로 회복**했습니다."

> "Top feature는 `admin_unit_urban_dong`(13.6%), `admin_unit_rural_myeon`(9.3%), 그 다음으로 **`day_of_year_sin`(7.5%)와 `dryness_class_signal`(7.5%)이 공동 3위**입니다. dryness가 v0.3에서 3.0%였는데 v0.4에서 시간 가변이 되면서 7.5%로 2.5배 점프 — KMA ASOS 시간자료를 모델이 진짜로 학습했다는 정량적 증거입니다."

#### 정직성 단서 (질문 받기 전에 먼저 언급)

> "한 가지 짚어드리면, ROC-AUC 0.911은 03번 md의 0.70보다 높은데 이건 모델이 더 잘해서가 아니라 두 가지 task 단순화 때문일 가능성이 큽니다. 첫째, 이 학습 데이터의 negative sampling은 random region × random time이라 positive(실제 fire-prone 위치)와 분리가 쉽습니다. 둘째, 같은 region이 train·test 양쪽에 등장해서 RF가 'region-level fire prior'를 외울 수 있습니다. **region 단위 cross-validation을 적용하면 ROC-AUC가 0.7~0.8대로 떨어질 가능성이 큽니다.** 시간 일반화는 시간 split으로 잡았지만 region 일반화는 v1+에서 별도 검증이 필요합니다."

(이 단서를 박민수가 먼저 말하면 "왜 03번 md보다 높냐"는 첫 질문이 무력화된다.)

#### 누수 교정 이력 (선택, 질문 시 답변)

v0.1에서는 random stratified 7:3 split을 썼다가 같은 사건의 6h·24h가 train·test에 나뉘는 누수 발견 → 시간 기반 split(`training_window.split` 컬럼)으로 교정. 자세한 내역은 `docs/model_card.md` Versioning.

### 5-bis. v0.3 변별력 회복 (1분, Layer 1 메시지)

> "v0(sigungu broadcast 27 unique 값) → v0.3(읍면동 직접 매칭)으로 정적 신호 변별력을 회복했습니다. **24 feature 체계와 컬럼명은 03번 md 그대로** 유지했고, 값의 도출 단위만 시군구 → 읍면동으로 정밀화했습니다."
>
> "가능했던 이유는 4주차 동료의 ROAD·FUEL mock이 사실 622 읍면동 단위로 풍부한 컬럼을 갖고 있었기 때문이고, 박민수 작업의 자리는 **mock의 region_code 형식(10자리 법정동)을 ADMIN_BOUNDARIES(8자리)와 매핑하는 join 단위를 만든 것**입니다. ADMIN 8자리에 '00'을 붙이면 99.5%가 mock의 10자리와 매칭됐습니다."
>
> "SQLite의 region 테이블에 `*_source` 컬럼 5개 + `*_match_status` 컬럼 3개로 출처와 매칭 단계를 추적해, 다음 단계(이주훈 책임 시멘틱 레이어)가 그 위에 올라올 수 있게 했습니다."

### 5-ter. v0.4 dryness 시간 가변 (2분, Layer 2 메시지) ⭐

> "v0.3에서 dryness는 산림청 API 단일 snapshot의 시군구 평균이었고 정적 신호였습니다. v0.4에서 **dryness를 시간 가변으로 승격**시켰습니다."
>
> "방법: **KMA ASOS 시간자료 historical을 직접 다운로드** — 2016년 1월부터 2026년 4월까지 광주·전남 14 ASOS station × 약 9만 시간 = 1,266,538건의 진짜 기상 관측. 산림청 산불위험예보의 입력인 **실효습도(EH)를 5일 가중 평균(r=0.7)으로 계산**하고 산림청 등급(EH<30 매우높음 0.90, <50 높음 0.65, <65 보통 0.40, ≥65 낮음 0.15)으로 매핑했습니다."
>
> "14 ASOS station을 622 읍면동에 nearest neighbor로 매핑(평균 거리 12km, 최대 51.9km) → `region_dryness_timeseries` 테이블에 **2,340,188행** 적재. 학습 데이터의 **99%가 시간 가변 dryness**, 1%만 region static fallback (EH 5일 lag로 첫 4일 + 일부 station 운영 시작 전 시점)."
>
> "효과: feature importance에서 **dryness가 v0.3의 3.0%에서 v0.4의 7.5%로 2.5배 점프** — day_of_year_sin과 공동 3위. **false positive가 163건에서 130건으로 33건 감소**, precision 0.43→0.49로 회복. 동일 recall에서 정밀도 향상은 진짜 정보가 추가됐다는 증거입니다."
>
> "또한 **risk_prediction에 3시간 grid로 622 region × 3,960 시점 = 2,463,120 행을 적재**해 SQL 한 번으로 (지역, 시각, 위험도, 위경도, 주기) grid 쿼리가 가능합니다. 이주훈 책임 시멘틱 레이어가 받는 SQLite는 정적 신호 4개 + 시간 가변 신호 1개 + 시간 feature 14개의 완전한 시간 grid가 깔린 상태입니다."

> "Layer 2 — `firetruck_accessible_ratio`, `vulnerable_population_ratio` 같은 추가 신호는 시멘틱 레이어 확장의 영역이라 다음 단계로 인계합니다."

### 6. 다음 핸드오프 (2분)

> "산출물은 `data/sqlite/fire_risk.db`(2.6MB)와 `data/geojson/regions_with_score.geojson`(1.7MB), 그리고 README + 6개 docs입니다. 단톡방에 일괄 업로드하겠습니다."

**이주훈 책임용** (`docs/sample_queries.md`):

```sql
-- "곡성군의 산림 접점 신호와 경사 신호는 각각 어디서 왔어?"
SELECT region_name, forest_interface_signal, forest_interface_source,
       slope_signal, slope_source
FROM region WHERE sigungu_name = '곡성군';
```

→ **시멘틱 레이어 핵심 시연**: 출처 5개 컬럼이 그대로 노출됨.

**김성욱 대표용** (`docs/llm_integration.md`):

```
사용자: "광양시 다압면의 위험도 얼마야?"
   ↓ LLM이 SQL 생성 또는 tool 호출
   ↓
"광양시 다압면의 최근 위험도는 0.42 (medium)이며,
 정적 신호 5개 중 forest는 SURFACE_FUEL_CONDITION mock에서,
 dryness는 산림청 공식 API에서 유도되었습니다."
```

→ tool calling으로 안전하게 read-only 조회. LangChain SQL agent로 임의 질의도 가능.

### 7. 한계 / v1+ 후보 (1분)

- **시간 가변 dryness**: 산림청 raw_response가 이미 3시간 단위 실데이터. 이걸 시간축으로 살리면 시간 슬라이드 흐름이 풍부해짐.
- **읍면동 단위 신호 차별화**: 현재 sigungu broadcast → 같은 시군구는 동일 신호. REGION_CODE_TABLE 매핑 정밀화.
- **DEM 해제 시 slope 실측화**: SOURCE_DEM_ELEVATION EXCLUDE 결정 변경 시.
- **calibration**: rf_ranking_score는 ranking용. 진짜 확률화하려면 isotonic regression.

### 8. 마무리 (30초)

> "5주차 산출물은 핸드오프 가능한 4개 테이블 SQLite + 시연 가능한 React 지도입니다. 이주훈 책임이 시멘틱 레이어를 정의해 주시고 김성욱 대표가 LLM 자연어 응답을 붙이시면 6주차에는 사용자가 한국어로 광주·전남의 산불 위험도를 물을 수 있게 됩니다. 감사합니다."

---

## 예상 질문 + 답변

### Q1. "왜 dryness가 시간에 따라 안 변해? 그러면 시간 슬라이더의 의미가 뭐야?"

> "현재 v0에서 dryness는 산림청 API의 단일 snapshot 평균을 sigungu broadcast 한 정적 값입니다. 시간 슬라이드는 시간 feature 14개 — hour_sin/cos, day_of_year_sin/cos, month_sin/cos, is_daytime, is_spring_fire_season 등 — 이 reference_time에서 다시 계산되면서 점수가 변합니다. 일·계절·시간대 패턴은 잡히지만 dryness 일별 변동은 v0에 안 들어 있습니다. dryness를 시간 가변으로 끌어올리는 것이 v1.5의 가장 임팩트 큰 다음 단계입니다."

### Q2. "ROC-AUC가 0.91까지 나오는데 김한솔의 0.70보다 너무 좋다. 데이터 누수 아니냐?"

> "맞는 의심입니다. 빌드 도중 실제로 누수를 한 번 발견하고 교정했습니다. 초기에는 random 7:3 stratified split을 썼는데 같은 사건의 6h·24h horizon row가 train·test에 나뉘어 ROC-AUC가 0.929로 부풀려졌습니다. 시간 기반 split으로 바꿔서 0.911까지 떨어졌고요."
>
> "그래도 0.911이 03번 md의 0.70보다 높은데, 추가 두 가지 추정 원인이 있습니다. 첫째, negative sampling이 random region × random time이라 positive(실제 fire-prone 위치)와 분리가 쉽습니다. 둘째, 같은 region이 train·test 양쪽에 들어가서 RF가 region-level prior를 외울 수 있습니다. **region 단위 cross-validation을 적용하면 0.7~0.8대로 떨어질 가능성이 큽니다.** 시간 일반화는 잡았지만 region 일반화는 v1+에서 별도 검증이 필요합니다. 그리고 calibration이 없어서 0.5 = 50% 확률 같은 절대 해석은 금지입니다 — ranking 용도입니다."

### Q3. "시군구 broadcast로 622 읍면동에 같은 신호 주는 것은 신호 가치를 떨어뜨리지 않나?"

> "맞는 지적입니다. dryness는 산림청 API 자체가 시군구 단위라 자연스럽지만, road/fuel/population mock는 사실 10자리 법정동 단위 데이터가 있는데 ADMIN의 8자리 행정동과 매핑이 비자명해 v0는 sigungu 평균으로 뭉갰습니다. SOURCE_REGION_CODE_TABLE의 행정동↔법정동 매핑을 활용해서 emd 단위 신호를 살리는 것이 v1의 후보입니다. 다만 이 작업은 매핑이 1:N 관계라 단순하지 않아 v0에서는 의도적으로 미뤘습니다."

### Q4. "slope_signal이 시군구 27개 dict라는 건 휴리스틱 아니냐? 김한솔도 이렇게 했나?"

> "네, 김한솔도 03번 md에 'low/medium/high class를 0~1 점수로 변환'한다고 명시돼 있고, DEM raster를 가공하지 않은 것은 SOURCE_DEM_ELEVATION = EXCLUDE 결정이 4월 30일에 내려졌기 때문입니다. 이 결정 후에도 slope_signal이 24 feature에 살아있다는 사실 자체가 휴리스틱이라는 증거입니다. 박민수는 김한솔의 휴리스틱을 시군구 27개 dict로 명시화·시드 고정해서 재현성을 높였습니다. 후퇴가 아니라 추적성 향상입니다."

### Q5. "왜 SQLite를 쓰나? typeDB 같은 그래프 DB가 더 적합하지 않나?"

> "PLAN.md §2-1에서 typeDB 사용은 의도적으로 배제됐습니다. 이유는 (1) 핸드오프 단순성 — 단일 .db 파일, (2) 이주훈 책임의 시멘틱 레이어가 그 위에 정의되는 구조이지 DB 자체가 시멘틱 레이어가 아니어야 함, (3) 시연 환경 이식성. 그래프 관계가 풍부해지면 typeDB가 적합하지만 v0의 4 테이블 관계는 단순 외래키로 충분합니다."

### Q6. "리얼타임 의사결정에 쓸 수 있나?"

> "지금은 시연·랭킹 용도이고 의사결정 자동화는 권장하지 않습니다. precision 0.47이라 high-risk의 절반 이상이 false positive입니다. 의사결정에 쓰려면 (1) 시간 가변 dryness 도입, (2) calibration, (3) 광역 데이터 확장, (4) 별도 검증 기간이 필요합니다."

---

## 시연 사전 체크리스트 (당일 아침)

- [ ] `data/sqlite/fire_risk.db` 정상 (region 622, fire_event 420, training_window 5028)
- [ ] `backend/ml/model.pkl` + `backend/ml/threshold.json` 존재 (threshold 0.181, v0.4)
- [ ] `threshold.json` split.policy = "time-based via training_window.split" 확인 (random split 누수 방지)
- [ ] uvicorn `127.0.0.1:8000` 응답 (`/healthz` → `threshold: 0.181`)
- [ ] region 테이블에 `*_match_status` 컬럼 3개 존재, emd_direct 비율 ROAD/FUEL 99.5% / SETTLEMENT 47.1% (v3 보강 효과)
- [ ] `region_dryness_timeseries` 테이블 2.34M행 (v4)
- [ ] `risk_prediction` 테이블 2.46M행, 622 region × 3,960 시점 (v4 3h grid)
- [ ] 곡성 2026-01-22 시점 곡성군 11개 읍면 중 10개가 high tier (빨간색)
- [ ] Vite `127.0.0.1:5173` 응답 + 지도 폴리곤 색상 표시
- [ ] 시간 슬라이더 1시간 step 작동
- [ ] 6h ↔ 24h 토글 작동
- [ ] 곡성 2026-01-22 14:00 → 11개 읍면 모두 주황(medium)
- [ ] 4월 봄철 → 노랑·주황 비율 증가
- [ ] 폴리곤 클릭 → 사이드바 score + tier + region_code 표시
- [ ] 백업 화면녹화 1개 (네트워크 끊겨도 시연 가능하도록)

---

## 핸드오프 자료 (단톡방 업로드)

```
mspark_prediction_db/
├── README.md
├── PLAN.md
├── docs/
│   ├── schema.md
│   ├── sample_queries.md
│   ├── llm_integration.md
│   ├── architecture.md
│   ├── model_card.md
│   └── presentation_draft.md  ← 이 파일
├── data/sqlite/fire_risk.db          (2.6 MB)
├── data/geojson/regions_with_score.geojson (1.7 MB)
├── backend/ (코드 + model.pkl + threshold.json)
└── frontend/ (Vite + React)
```

zip 압축 시 ~10 MB 예상.

---

## 발표 슬라이드 후보 (선택, 필요 시 5장)

1. **표지** — 타이틀 + 자리 + 일자 + 박민수
2. **자리 잡기** — 김한솔 → 박민수 → 이주훈 → 김성욱 흐름도
3. **데이터의 결 v2** — 17 진짜 + 4 재활용 + 1 합성 표
4. **지도 시연** — 곡성 2026-01-22 스크린샷
5. **모델 성능 + Top features** — recall 0.904, threshold 0.181, dryness importance 3% → 7.5% 점프
6. **v0.3 변별력 회복** — settlement 27→299 unique, ROAD/FUEL emd_direct 99.5%, match_status 추적
7. **v0.4 dryness 시간 가변** — KMA ASOS 1.27M 시간자료 → 622 region × 일별 시계열, FP 33건 감소
6. **다음 단계** — v1.5 dryness 가변, 이주훈·김성욱 핸드오프

스크린샷 미리 찍어두기: 곡성 14:00 + 곡성 4월 봄철 비교용.
