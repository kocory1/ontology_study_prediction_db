# Fire Risk Prediction DB

광주·전남 622개 읍면동 단위의 산불 위험도 예측 시스템. RandomForest 모델 + FastAPI + React + SQLite로 구성된 end-to-end 파이프라인.

## 주요 기능

- **시계열 추론**: 임의 시점(reference_time)에 대한 622개 region의 위험도 실시간 계산
- **3단계 등급**: 심각 / 경계 / 안전 (모델 통계 기반 두 threshold)
- **시간 가변 건조도**: KMA ASOS 14개 station historical에서 실효습도 5일 가중평균 산출, 622 읍면동에 nearest-neighbor 매핑
- **지도 시각화**: react-leaflet 기반, 폴리곤 클릭 시 N시간 전 비교 (1h / 6h / 24h)
- **사전 계산 캐시**: 2025-01-01 ~ 2026-05-10 3시간 grid (약 246만 행) — SQL 분석용

## 스택

| 영역 | 기술 |
|---|---|
| Backend | Python 3.11, FastAPI, scikit-learn 1.8 |
| Frontend | Vite, React, react-leaflet |
| DB | SQLite (단일 `.db` 파일) |
| 데이터 처리 | pandas, numpy, scipy (KDTree) |

## 빠른 시작

### 필요 환경

- Python 3.11+, Node 18+
- KMA 공공데이터포털 인증키 (`KMA_ASOS_SERVICE_KEY`) — ASOS historical 다운로드용

### 셋업

```bash
# 1. 가상환경
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# 2. 환경변수
cp .env.example .env
# .env 편집 — KMA_ASOS_SERVICE_KEY 입력

# 3. ETL 파이프라인 (전체)
python backend/etl/01_extract_fire_events.py
python backend/etl/02_build_region_master.py
python backend/etl/06_fetch_asos_historical.py     # ~30분
python backend/etl/07_compute_effective_humidity.py
python backend/etl/08_map_station_to_region.py
python backend/etl/09_build_dryness_timeseries.py
python backend/etl/03_build_training_windows.py
python backend/etl/04_load_to_sqlite.py
python backend/etl/05_export_geojson.py

# 4. 학습 + 사전 계산
python backend/ml/train_recall.py
python backend/etl/10_populate_risk_prediction_periodic.py

# 5. 서버 기동
uvicorn backend.api.main:app --reload --port 8000   # 한 터미널
cd frontend && npm install && npm run dev           # 다른 터미널
```

브라우저: http://127.0.0.1:5173

## ETL 파이프라인

| Stage | 스크립트 | 입력 | 출력 |
|---|---|---|---|
| 01 | `01_extract_fire_events.py` | `sanbul.xls` (산림청) | `fire_events.csv` (420건) |
| 02 | `02_build_region_master.py` | 행정 DB, 정적 신호 4종 | `region_master.csv` (622) |
| 06 | `06_fetch_asos_historical.py` | KMA API | ASOS 시간자료 (~1.2M행, 10년) |
| 07 | `07_compute_effective_humidity.py` | ASOS 시간자료 | EH 일자료 (52,664행) |
| 08 | `08_map_station_to_region.py` | EH + region 좌표 | 14 ASOS → 622 region 매핑 |
| 09 | `09_build_dryness_timeseries.py` | 위 결과 | `region_dryness_timeseries` (2.34M행) |
| 03 | `03_build_training_windows.py` | 사건 + region + dryness 시계열 | 학습 데이터 (5,028행) |
| 04 | `04_load_to_sqlite.py` | 위 csv들 | `fire_risk.db` |
| 05 | `05_export_geojson.py` | region 폴리곤 | 시각화용 GeoJSON |
| 10 | `10_populate_risk_prediction_periodic.py` | 학습된 모델 + 시계열 | `risk_prediction` 3h batch (2.46M행) |

## 모델

**RandomForestClassifier** (sklearn 1.8)

| 항목 | 값 |
|---|---|
| 특징 수 | 24 (시간 14 + 위치 2 + 행정구분 3 + 정적 신호 4 + dryness + horizon) |
| 학습 데이터 | 5,028행 (positive 838 + negative 4,190) |
| Train/Val/Test | 시간 기반 split (≤2024 / 2024 / 2025~2026) |
| ROC-AUC | 0.9088 |
| 시드 | 20260505 |

### 두 threshold 정책

| Tier | 정책 | threshold | test 통계 |
|---|---|---|---|
| **심각** | precision ≥ 0.7 만족 최저 t | **0.4630** | precision 0.703, recall 0.625 |
| **경계** | recall ≥ 0.9 만족 중 precision 최대 | **0.1615** | recall 0.904, precision 0.513 |
| **안전** | 그 외 | — | — |

두 임계값 모두 모델 통계에서 도출, 임의 고정값 없음.

## API

```
GET /healthz                      서버 상태 + threshold 두 개
GET /regions                      622 region 메타
GET /events                       fire_event 필터 조회
GET /predict                      단일 region 단일 시점 추론
GET /predict/batch                622 region 한 시점 추론
GET /geojson                      폴리곤 + score (지도용)
GET /region/detail                현재 + 비교 시점(1h/6h/24h) + 정적 신호 5개
```

자세한 스펙은 http://127.0.0.1:8000/docs (FastAPI 자동 문서)

## DB 스키마

```
region (622)                       정적 마스터
fire_event (420)                   산불 사건 (2016~2026)
training_window (5,028)            학습 데이터 (24 feature + label + split)
region_dryness_timeseries (2.34M)  일 단위 dryness 시계열
risk_prediction (2.46M)            3h grid 사전 계산
```

자세한 컬럼 명세: [docs/schema.md](docs/schema.md)

## 데이터 출처

24 feature 중 정적 신호 5개의 출처:

| 신호 | 출처 |
|---|---|
| `dryness_class_signal` | KMA ASOS historical → 산림청 EH 공식 |
| `road_access_context_signal` | `SOURCE_ROAD_ACCESS_CONSTRAINTS` mock |
| `forest_interface_signal` | `SOURCE_SURFACE_FUEL_CONDITION` mock | 
| `settlement_interface_signal` | `SOURCE_POPULATION_STATISTICS` | 
| `slope_signal` | `backend/const/slope_dict.py` 시군구 27개 dict | 

## 디렉토리 구조

```
mspark_prediction_db/
├── README.md
├── PLAN.md                          작업 명세서
├── docs/                            상세 문서
├── backend/
│   ├── etl/      01~10_*.py         ETL 파이프라인 10단계
│   ├── ml/       train_recall.py    학습 + threshold 산출
│   ├── api/      main.py            FastAPI 라우트
│   ├── const/    slope_dict.py      시군구 dict
│   └── requirements.txt
├── data/
│   ├── raw_fire_history/            sanbul.xls (산림청 원본)
│   ├── raw/                         KMA ASOS, 외부 소스
│   ├── processed/                   파이프라인 중간/최종 CSV
│   ├── geojson/                     지도 시각화용
│   └── sqlite/fire_risk.db          최종 산출물
└── frontend/                        Vite + React + react-leaflet
    └── src/
        ├── App.jsx                  메인
        ├── Map.jsx                  지도 (legend, tooltip)
        ├── RegionDetail.jsx         우측 패널 (현재/비교 + 토글)
        ├── TimeSlider.jsx           기준 시각 슬라이더
        ├── colors.js                3단계 색상 매핑
        └── api.js
```

## 문서

| 문서 | 내용 |
|---|---|
| [docs/schema.md](docs/schema.md) | 5개 테이블 컬럼 명세 |
| [docs/sample_queries.md](docs/sample_queries.md) | SQL 시연 질의 |
| [docs/llm_integration.md](docs/llm_integration.md) | 자연어 → SQL → 결과 흐름 |
| [docs/architecture.md](docs/architecture.md) | 시스템 구성도, API spec |
| [docs/model_card.md](docs/model_card.md) | 모델 카드 |
| [PLAN.md](PLAN.md) | 작업 계획서 |
| [PATCH_v4_dryness_timeseries.md](PATCH_v4_dryness_timeseries.md) | v4 패치 계획 |
| [PATCH_v4_REPORT.md](PATCH_v4_REPORT.md) | v4 작업 보고서 |

## 라이선스

내부 학습/연구 용도. 외부 배포는 별도 협의.
