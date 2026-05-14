# PATCH v3 — Layer 1: 정적 신호 변별력 회복

> 적용 위치: `/Users/mspark/workspace/ontology/mspark_prediction_db/`
> 적용 시점: 2026-05-10 발표 직전 보강
> 패치 대상: `backend/etl/02_build_region_master.py` (재실행) + `backend/etl/04_load_to_sqlite.py` 재실행 + `backend/ml/train_recall.py` 재실행
> 24 feature 체계는 그대로 유지. 컬럼명·개수·label 정의 변경 없음.
> **변경되는 것은 정적 신호 5개 중 3개의 도출 단위**: sigungu(27) → emd(622) 직접 매칭

---

## 0. 패치 사유 (왜 v3로 가는가)

v2 산출물 검증 결과:
```
forest_interface_signal:    [0.20, 0.35]  mean=0.246  ← 27개 값만 등장
road_access_context_signal: [0.44, 0.58]  mean=0.510  ← 27개 값만 등장
settlement_interface_signal: [0.04, 1.00] mean=0.694  ← 27개 값만 등장
```

`02_build_region_master.py`의 `groupby("sigungu_code").mean()`이 **읍면동 단위 풍부한 mock·raw를 시군구 평균으로 집계**해버려서 같은 시군구 내 622 읍면동이 동일 값을 가짐.

실제 mock·raw의 단위 (재확인):
- `ROAD_ACCESS_CONSTRAINTS mock` — 읍면동마다 1행, 7개 컬럼 (access_constraint_class 등)
- `SURFACE_FUEL_CONDITION mock` — 읍면동마다 1행, 4개 컬럼 (surface_fuel_load_class 등)
- `POPULATION_STATISTICS` — 행정동마다 1행, 0~110세 인구

→ 이 단위 그대로 매칭하면 **24 feature 체계는 그대로**, **값의 변별력만 회복**.

---

## 1. region_code 매핑 — 8자리 ↔ 10자리

핵심 병목. 한 번만 점검하면 됨.

| Source | region_code 형식 | 길이 | 예 |
|---|---|---|---|
| `SOURCE_ADMIN_BOUNDARIES` (ADMIN) | 읍면동코드 | **8자리** | `46110140` |
| `ROAD_ACCESS_CONSTRAINTS` mock | region_code | **10자리** (법정동) | `4611014000` |
| `SURFACE_FUEL_CONDITION` mock | region_code | **10자리** (법정동) | `4611014000` |
| `POPULATION_STATISTICS` | 행정기관코드 | **10자리** (행정동) | `2911052500` |
| `national_legal_dong_gwangju_jeonnam.csv` | 법정동코드 | **10자리** | — 매핑 테이블 |

**전략**:

1. **법정동 매핑** (ROAD, FUEL): ADMIN 8자리 + `"00"` = 10자리 법정동 (대부분의 경우 성립). 안 맞으면 `national_legal_dong_gwangju_jeonnam.csv`를 join 테이블로 활용.
2. **행정동 매핑** (POPULATION): 법정동(ROAD/FUEL과 같은 단위) ↔ 행정동(POPULATION 단위)은 다름. `kostat_admin_dong_gwangju_jeonnam.csv`로 매핑 (행정동 ↔ 법정동 1:N 또는 N:1).

**구현 우선순위**:
- (1차) 단순 변환 시도: ADMIN 8자리 + "00" → 10자리 법정동, mock과 직접 join
- (2차) 매칭 안 되는 행만 `national_legal_dong_gwangju_jeonnam.csv`로 fallback
- (3차) 끝까지 매칭 안 되는 행은 sigungu 평균으로 fallback (v2 방식)

`match_status` 컬럼에 매칭 단계 기록: `'emd_direct'` / `'emd_via_legal_table'` / `'sigungu_fallback'`.

---

## 2. `02_build_region_master.py` 수정 가이드

### 2-1. import + 경로 추가

```python
LEGAL_TABLE_PATH = ONT_ROOT / "data/raw/SOURCE_REGION_CODE_TABLE/snapshots/full/national_legal_dong_gwangju_jeonnam.csv"
ADMIN_DONG_TABLE_PATH = ONT_ROOT / "data/raw/SOURCE_REGION_CODE_TABLE/snapshots/full/kostat_admin_dong_gwangju_jeonnam.csv"
```

### 2-2. ADMIN 처리 시 10자리 코드 컬럼 추가

```python
# 기존:
adm = adm.rename(columns={
    "읍면동코드": "region_code",
    "읍면동명": "region_name",
    "객체시군구코드": "sigungu_code",
})

# 추가: 8자리 region_code → 10자리 mock·법정동 매핑용 컬럼
adm["region_code_10"] = adm["region_code"].astype(str) + "00"
# 검증: 622행 모두 10자리 변환 가능한지 (read_helper에서 nan 체크)
```

### 2-3. ROAD — sigungu 집계 → 읍면동 직접 매칭

```python
def build_road_by_emd() -> pd.DataFrame:
    """ROAD_ACCESS_CONSTRAINTS mock — 읍면동(10자리)별 access_constraint_class → 0~1."""
    df = pd.read_csv(ROAD_PATH, dtype=str)
    # 읍면동별 1행이 보장되지 않을 수 있음 (한 읍면동에 여러 segment 가능)
    # access_constraint_class별 최대값 (보수적) 또는 빈도수 가중 평균
    # 보수적 선택: 한 읍면동의 worst-case class 사용
    score_order = {"accessible": 0.15, "limited_turnaround": 0.50, "restricted": 0.85}
    df["score"] = df["access_constraint_class"].map(score_order)
    if df["score"].isna().any():
        unknown = df.loc[df["score"].isna(), "access_constraint_class"].unique()
        print(f"  ⚠️ road unknown classes: {unknown}", file=sys.stderr)
    # 읍면동별 max (worst case 우선)
    out = (
        df.groupby("region_code", as_index=False)["score"]
        .max()
        .rename(columns={"score": "road_access_context_signal", "region_code": "region_code_10"})
    )
    print(f"  road: {len(out)} 읍면동")
    return out
```

### 2-4. FUEL — sigungu 집계 → 읍면동 직접 매칭

```python
def build_fuel_by_emd() -> pd.DataFrame:
    df = pd.read_csv(FUEL_PATH, dtype=str)
    df["score"] = df["surface_fuel_load_class"].map(FUEL_TO_SCORE)
    if df["score"].isna().any():
        unknown = df.loc[df["score"].isna(), "surface_fuel_load_class"].unique()
        print(f"  ⚠️ fuel unknown classes: {unknown}", file=sys.stderr)
    out = (
        df.groupby("region_code", as_index=False)["score"]
        .max()  # worst case 우선
        .rename(columns={"score": "forest_interface_signal", "region_code": "region_code_10"})
    )
    print(f"  fuel: {len(out)} 읍면동")
    return out
```

### 2-5. POPULATION — sigungu 합계 → 행정동 직접 percentile

```python
def build_population_by_emd() -> pd.DataFrame:
    """행정동(10자리)별 인구 합계 → 622 ADMIN과 매칭하기 위해 행정동→법정동 매핑 거침."""
    df = pd.read_csv(POP_AGE_PATH, encoding="cp949", dtype=str)
    df["계"] = pd.to_numeric(df["계"], errors="coerce").fillna(0.0)
    
    # 행정동 → 법정동 매핑 테이블 로드
    admin_to_legal = pd.read_csv(ADMIN_DONG_TABLE_PATH, encoding="cp949", dtype=str)
    # 컬럼명 확인 후 적절한 join key 선택. 일반적으로:
    # - 행정동코드 (10자리) 컬럼
    # - 법정동코드 (10자리) 컬럼
    # 행정동 한 개가 법정동 여러 개 커버하는 경우 인구를 비율로 분할 (단순화: 균등 분할)
    
    # 단순화: 행정동코드 = 법정동코드라고 가정하고 우선 join 시도 → 실패 시 매핑 테이블 활용
    pop_by_haengjeong = df.groupby("행정기관코드", as_index=False)["계"].sum()
    pop_by_haengjeong = pop_by_haengjeong.rename(columns={"행정기관코드": "region_code_10", "계": "population"})
    
    # 622 ADMIN의 region_code_10에 매칭
    # 매칭 안 되는 부분은 fallback에서 처리
    # percentile rank는 622 단위로 매기되, 인구 0인 행은 percentile 0.5로 기본값
    return pop_by_haengjeong  # population_density 컬럼은 ADMIN과 join 후 폴리곤 면적으로 나눠서 계산
```

> ⚠️ POPULATION의 행정동 → 법정동 매핑은 1:N일 수 있음 (한 행정동이 여러 법정동을 커버). 단순화: ADMIN 622행 각각에 가장 가까운 행정동 코드를 매칭(prefix 가장 긴 것). 미매칭 행은 sigungu fallback. `kostat_admin_dong_gwangju_jeonnam.csv`의 컬럼 구조를 코드로 먼저 점검 (head 3 출력 후 결정).

### 2-6. DRYNESS, SLOPE — 변경 없음

`build_dryness_by_sigungu()`와 `slope_dict`는 그대로. dryness는 산림청 API 자체가 시군구 단위라 한계, slope는 박민수 합성이라 변경 이유 없음.

### 2-7. merge 변경 — sigungu broadcast → emd 직접 + sigungu fallback

```python
# 기존 (v2):
merged = adm.merge(sig, on="sigungu_code", how="left")

# 변경 (v3):
# 1단계: 읍면동 직접 매칭
emd_signals = (
    build_road_by_emd()
    .merge(build_fuel_by_emd(), on="region_code_10", how="outer")
    .merge(build_population_by_emd(), on="region_code_10", how="outer")
)
merged = adm.merge(emd_signals, on="region_code_10", how="left")

# 2단계: 매칭 안 된 행만 sigungu 평균으로 fallback
# (v2의 build_*_by_sigungu 함수를 fallback용으로 보존)
fallback_road = build_road_by_sigungu()  # v2 그대로
fallback_fuel = build_fuel_by_sigungu()
fallback_pop = build_population_by_sigungu()

# road_access_context_signal이 null인 행만 sigungu 평균으로 채움
mask = merged["road_access_context_signal"].isna()
merged.loc[mask, "road_access_context_signal"] = merged.loc[mask, "sigungu_code"].map(
    fallback_road.set_index("sigungu_code")["road_access_context_signal"]
)
# forest, settlement 동일

# 3단계: dryness, slope는 v2 그대로
merged = merged.merge(dryness[["sigungu_code", "dryness_class_signal"]], on="sigungu_code", how="left")
# slope_signal은 위에 이미 sigungu_meta에 있음

# 출처 컬럼 — match_status 추가
merged["forest_interface_source"] = "SURFACE_FUEL_CONDITION_mock"
merged["road_access_source"] = "ROAD_ACCESS_CONSTRAINTS_mock"
merged["settlement_source"] = "POPULATION_STATISTICS"
merged["slope_source"] = "sigungu_dict_v1"
merged["dryness_source"] = "OFFICIAL_FIRE_RISK_FORECAST"

# 매칭 단계 추적 (선택, 발표용)
merged["forest_match_status"] = np.where(
    merged["region_code_10"].isin(emd_signals["region_code_10"]), "emd_direct", "sigungu_fallback"
)
merged["road_match_status"] = ...   # 동일 패턴
merged["settlement_match_status"] = ...
```

### 2-8. settlement는 인구밀도 기준으로 normalize (선택 강화)

기존 v2는 행정동 인구의 percentile rank만 사용. v3에서 polygon 면적으로 나눠 인구밀도로 변경하면 시멘틱 의미가 강화됨:

```python
# polygon 면적 (geom.area는 도 단위라 m² 환산 필요)
# 단순화: lat/lon → 평면 m² 근사 (광주·전남 위도에서 1도 ≈ 111km)
merged["polygon_area_km2"] = [g.area * 111 * 111 * np.cos(np.deg2rad(c[1])) 
                                for g, c in zip(geometries, centroids)]
merged["population_density"] = merged["population"] / merged["polygon_area_km2"]
merged["settlement_interface_signal"] = (
    rankdata(merged["population_density"].fillna(0.0)) / len(merged)
)
```

> 시간 부족하면 v2 방식 그대로 유지. 검증만 622행 단위 percentile로 다시 돌리면 됨.

### 2-9. 검증 (수정된 출력 메시지)

```python
print("\n=== 검증 (v3) ===")
for c in ["forest_interface_signal", "road_access_context_signal", "settlement_interface_signal"]:
    s = merged[c]
    unique_n = s.nunique()
    print(f"  {c}: range=[{s.min():.3f}, {s.max():.3f}] unique={unique_n}")
    # 27개보다 많아야 함 (v2는 27, v3 목표 100+)

# match_status 분포
for prefix in ["forest", "road", "settlement"]:
    counts = merged[f"{prefix}_match_status"].value_counts().to_dict()
    print(f"  {prefix} match: {counts}")
    # emd_direct가 80%+ 나와야 보강 의미 있음
```

---

## 3. SQLite 재적재 (`04_load_to_sqlite.py`)

스키마 변경 없음. region 테이블 재적재만:
- `*_match_status` 컬럼 3개 추가 가능 (선택). 추가 시:
  ```sql
  ALTER TABLE region ADD COLUMN forest_match_status TEXT;
  ALTER TABLE region ADD COLUMN road_match_status TEXT;
  ALTER TABLE region ADD COLUMN settlement_match_status TEXT;
  ```
  추가 안 해도 무방 (region_master.csv에만 두고 발표 시 "출처별 매칭률" 통계로만 활용).

---

## 4. ML 재학습 (`backend/ml/train_recall.py`)

코드 수정 불필요. **그대로 재실행만 하면 됨**.

```bash
cd /Users/mspark/workspace/ontology/mspark_prediction_db
source .venv/bin/activate
python backend/etl/02_build_region_master.py
python backend/etl/03_build_training_windows.py
python backend/etl/04_load_to_sqlite.py
python backend/ml/train_recall.py
```

기존 train_recall.py가 시간 기반 split을 사용하도록 이미 수정된 상태(직전 patch)라면 그대로. 만약 random stratified split으로 돌려놨다면 v2의 시간 split 수정 적용 후 재실행.

---

## 5. 검증 — 보강 효과 측정

수정 전후 비교:

```sql
-- region_master 변별력 비교
SELECT 'forest' AS sig, COUNT(DISTINCT forest_interface_signal) AS unique_n FROM region
UNION ALL
SELECT 'road',     COUNT(DISTINCT road_access_context_signal) FROM region
UNION ALL
SELECT 'settlement', COUNT(DISTINCT settlement_interface_signal) FROM region;
```

| 신호 | v2 unique | v3 목표 |
|---|---|---|
| forest_interface_signal | ~27 (sigungu 수) | 100+ (읍면동 단위) |
| road_access_context_signal | ~27 | 100+ |
| settlement_interface_signal | ~27 | 600+ (행정동 단위) |
| dryness_class_signal | ~27 | ~27 (변경 없음) |
| slope_signal | 3 (low/med/high + noise) | 3 (변경 없음) |

ML 재학습 결과는 ROC-AUC 0.905 ± 0.02 변동 예상. 변별력 회복으로 살짝 오를 수도, feature가 진짜 분포에 가까워져서 살짝 내릴 수도 있음. **숫자 자체는 v2와 큰 차이 없을 가능성**.

→ **발표 메시지의 임팩트는 ROC-AUC가 아니라 "출처와 변별력 명시화"** 자체에 있음.

---

## 6. 발표 메시지 (Layer 1 적용 후)

> "v0(sigungu broadcast 27개 값) → v1(읍면동 직접 매칭 100+ 값)으로 정적 신호 변별력을 회복했습니다.
>
> 24 feature 체계와 컬럼명은 03번 md 그대로 유지했고, **값의 도출 단위만 시군구 → 읍면동**으로 정밀화했습니다.
>
> 가능했던 이유는 4주차 동료의 ROAD·FUEL mock이 사실 622 읍면동 단위로 풍부한 컬럼을 갖고 있었기 때문이고, **박민수의 작업은 그 mock의 region_code 형식(10자리 법정동)을 ADMIN_BOUNDARIES(8자리)와 매핑하는 join 단위를 만든 자리**입니다.
>
> SQLite의 region 테이블에 `*_source` 컬럼 5개 + `*_match_status` 컬럼 3개로 출처와 매칭 단계를 추적해, 다음 단계(이주훈 책임 시멘틱 레이어)가 그 위에 올라올 수 있게 했습니다.
>
> Layer 2 — `firetruck_accessible_ratio`, `vulnerable_population_ratio` 같은 추가 신호는 시멘틱 레이어 확장의 영역이라 다음 단계로 인계합니다."

---

## 7. Open Questions (작업 중 결정 필요)

- [ ] ADMIN 8자리 + "00" → 10자리 변환이 622행 모두 성립하는지 첫 단계에서 확인. 안 성립하면 national_legal_dong 테이블 join 필요
- [ ] POPULATION 행정동 ↔ ADMIN 법정동 매핑 1:N 처리 — `kostat_admin_dong_gwangju_jeonnam.csv` 컬럼 구조 head 확인 후 결정
- [ ] ROAD mock에서 한 읍면동에 여러 segment가 있을 때 max(worst case) vs mean — 위 가이드는 max 채택. 변경 시 한 줄 수정
- [ ] settlement를 인구 percentile vs 인구밀도 percentile 중 어느 쪽으로 갈지 — 시간 여유 있으면 후자, 없으면 전자

---

## 8. Quick Diff 요약

| 파일 | 변경 |
|---|---|
| `02_build_region_master.py` | sigungu groupby → emd 직접 join + sigungu fallback. 약 50줄 추가 |
| `03_build_training_windows.py` | 변경 없음 (region join만 함) |
| `04_load_to_sqlite.py` | 변경 없음 (스키마 동일) 또는 `*_match_status` 컬럼 3개 추가 |
| `train_recall.py` | 변경 없음 (재실행만) |
| `main.py` (FastAPI) | 변경 없음 (region 테이블만 다르게 채워짐) |
| `frontend/` | 변경 없음 |

**작업 분량**: 02 수정 30~45분 + 재실행 10분 + 검증 15분 = **약 1시간**
