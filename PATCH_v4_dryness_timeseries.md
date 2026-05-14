# PATCH v4 — Layer 2: Dryness 시간 가변 + 3h Batch 적재

> 적용 위치: `/Users/mspark/workspace/ontology/mspark_prediction_db/`
> 적용 시점: 2026-05-10 v3 이후 보강
> 목표: dryness를 정적 → 시간 가변으로 승격 + 3h batch grid 적재 + 학습 재실행
> **24 feature 체계 + 컬럼명은 그대로 유지**. dryness의 시간 차원만 추가.

---

## 0. 패치 사유

v3 검증에서 박민수가 짚은 정확한 모순:

```
박민수 v3 모델은 dryness가 정적 (region 평균)
   ↓
같은 region·같은 날 24시점의 rf_score는 hour feature 4개에서만 변함
   ↓
3h batch 적재해도 변별력 약함 → batch 적재의 진짜 가치 없음
```

v4 해결:

```
KMA ASOS 시간자료 historical (2016~2026, 14 ASOS station) 직접 가져오기
   ↓
실효습도(EH) 시간별 계산 (5일 가중 평균)
   ↓
14 ASOS → 622 읍면동 nearest neighbor 매핑
   ↓
region_dryness_timeseries 테이블 신설 (region × time × dryness)
   ↓
학습 데이터의 dryness도 시간 가변으로 다시 채움
   ↓
재학습 (이게 α 옵션)
   ↓
3h batch 적재의 진짜 의미 회복
```

발표 메시지:
> "박민수의 자리가 dryness 시간 가변 처리까지 포함. KMA ASOS historical (2016-2026) → 실효습도 → 622 읍면동 시계열로 매핑. 3h grid가 산림청 위험예보 주기와 정합."

---

## 1. 박민수 직접 작업 (5~10분)

### 1-1. 공공데이터포털 인증키 발급

```
1. https://www.data.go.kr 접속 (회원가입 안 되어 있으면 가입)
2. 검색: "기상청_지상(종관, ASOS) 시간자료 조회서비스"
3. 신청 → 활용신청 클릭 → 자동 승인 (즉시)
4. 마이페이지 → 데이터활용 → 일반 인증키(Encoding) 또는 (Decoding) 복사
```

### 1-2. .env 파일에 인증키 저장

```bash
cd /Users/mspark/workspace/ontology/mspark_prediction_db
echo "KMA_ASOS_SERVICE_KEY=발급받은_인증키_여기에" >> .env
```

> 인증키는 **Decoding 키**를 쓰면 Python에서 따로 url decode 안 해도 됨.

### 1-3. requirements.txt에 추가 패키지

```bash
echo "python-dotenv" >> backend/requirements.txt
echo "scipy" >> backend/requirements.txt   # nearest neighbor용
echo "geopandas" >> backend/requirements.txt  # spatial join용 (선택)
pip install python-dotenv scipy
```

### 1-4. 박민수 직접 확인 — 14 ASOS station id 목록

폴더의 `data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_gwangju_jeonnam_20260415_20260421/station_master_active_asos_used.csv`에 14개 광주·전남 ASOS station id가 있음. 이걸 그대로 historical 호출에 사용:

```
156(광주), 165(목포), 168(여수), 169(흑산도), 170(완도), 174(순천),
252(영광), 258(보성), 259(장흥), 260(해남), 261(고흥), 262(녹동),
266(광양), 268(나주)
```

박민수 작업은 여기까지. 인증키 발급 + .env 저장 + 14 station id 확인.

---

## 2. Claude Code 자동 처리 — 작업 분량과 순서

| Task | 파일 | 입력 | 출력 | 시간 |
|---|---|---|---|---|
| **06** | `backend/etl/06_fetch_asos_historical.py` | KMA API 인증키 | ASOS 14 station × 2016-2026 시간자료 csv | ~30분 (API rate) |
| **07** | `backend/etl/07_compute_effective_humidity.py` | 시간자료 raw | station × hourly EH | ~5분 |
| **08** | `backend/etl/08_map_station_to_region.py` | EH + 622 region | region × hourly EH | ~5분 |
| **09** | `backend/etl/09_build_dryness_timeseries.py` | 위 결과 | region_dryness_timeseries 테이블 | ~5분 |
| **수정** | `backend/etl/03_build_training_windows.py` | dryness join 로직 변경 | training_windows.csv 새 dryness | ~5분 |
| **재실행** | `04_load_to_sqlite.py` | 위 csv | fire_risk.db 갱신 | ~1분 |
| **재학습** | `backend/ml/train_recall.py` | 새 학습 데이터 | model.pkl + threshold.json 갱신 | ~3분 |
| **10** | `backend/etl/10_populate_risk_prediction_periodic.py` | 모델 + region_dryness_timeseries | risk_prediction 3h batch 적재 | ~5분 |

**총 ~60분 + API 다운로드 30분 = 약 1.5시간**.

---

## 3. Task 06 — ASOS Historical 다운로드

### 3-1. KMA API endpoint

```
https://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList
```

파라미터:
- `serviceKey`: 인증키
- `dataType`: `JSON`
- `dataCd`: `ASOS`
- `dateCd`: `HR` (시간 단위)
- `startDt`: `20160101` (YYYYMMDD)
- `startHh`: `00`
- `endDt`: `20160131`
- `endHh`: `23`
- `stnIds`: `156` (한 번에 한 station)
- `pageNo`: `1`
- `numOfRows`: `999`

응답 컬럼 (주요):
- `tm` — 관측 시각 (YYYY-MM-DD HH:mm)
- `stnId` — station id
- `ta` — 기온(°C)
- `hm` — 상대습도(%)
- `ws` — 풍속(m/s)
- `rn` — 강수량(mm)

### 3-2. 호출 전략

월 단위 호출 (한 달치 한 번에) — 14 station × 124개월(2016-01 ~ 2026-04) = **1,736 호출**.

API 일일 제한: 보통 일 1만 회 → 충분. 호출 사이 0.3초 sleep으로 안전.

### 3-3. 코드 골자

```python
# backend/etl/06_fetch_asos_historical.py
import os, time, json, requests, pandas as pd
from pathlib import Path
from datetime import date
from dotenv import load_dotenv

load_dotenv()
KEY = os.environ["KMA_ASOS_SERVICE_KEY"]
ENDPOINT = "https://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList"

STATIONS = [156, 165, 168, 169, 170, 174, 252, 258, 259, 260, 261, 262, 266, 268]
OUT_DIR = Path("data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def fetch_month(stn, year, month):
    """한 station의 한 달치 시간자료 가져옴."""
    import calendar
    last_day = calendar.monthrange(year, month)[1]
    params = {
        "serviceKey": KEY,
        "dataType": "JSON",
        "dataCd": "ASOS",
        "dateCd": "HR",
        "startDt": f"{year}{month:02d}01",
        "startHh": "00",
        "endDt": f"{year}{month:02d}{last_day:02d}",
        "endHh": "23",
        "stnIds": str(stn),
        "pageNo": "1",
        "numOfRows": "999",
    }
    r = requests.get(ENDPOINT, params=params, timeout=30)
    r.raise_for_status()
    body = r.json().get("response", {}).get("body", {})
    items = body.get("items", {}).get("item", [])
    return items if items else []

def main():
    rows = []
    for stn in STATIONS:
        for y in range(2016, 2027):
            for m in range(1, 13):
                if y == 2026 and m > 5: break
                try:
                    items = fetch_month(stn, y, m)
                    rows.extend(items)
                    print(f"  ASOS {stn} {y}-{m:02d}: {len(items)} rows")
                except Exception as e:
                    print(f"  ⚠️ ASOS {stn} {y}-{m:02d} 실패: {e}")
                time.sleep(0.3)  # rate limit 안전
    
    df = pd.DataFrame(rows)
    df = df[["tm", "stnId", "ta", "hm", "ws", "rn"]].copy()
    df["tm"] = pd.to_datetime(df["tm"])
    df["stnId"] = df["stnId"].astype(int)
    for c in ["ta", "hm", "ws", "rn"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    
    out_path = OUT_DIR / "asos_hourly_2016_2026.csv"
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n저장: {out_path} — {len(df):,}행")

if __name__ == "__main__":
    main()
```

**예상 출력**: 14 station × 약 91,000 시간(10.4년 × 8760시간) = 약 **1,200,000행** csv (~150MB).

> 만약 API rate limit에 걸리면 sleep을 0.5초로 늘리거나 batch를 분기별로 줄임.

### 3-4. 검증

```python
# 다운로드 후 빠른 sanity check
df = pd.read_csv("data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/asos_hourly_2016_2026.csv")
print(f"행수: {len(df):,}")
print(f"station 종류: {df['stnId'].nunique()} (목표 14)")
print(f"시간 범위: {df['tm'].min()} ~ {df['tm'].max()}")
print(f"hm null %: {df['hm'].isna().mean()*100:.1f}%")
# null 5% 이상이면 다운로드 재시도 또는 보간 필요
```

---

## 4. Task 07 — 실효습도 계산

### 4-1. 실효습도(EH) 공식

산림청 산불위험예보의 핵심 입력. 5일 가중 평균:

```
EH(t) = (1-r) × Σ r^k × H(t-24×k)    for k = 0..4
       
   where r = 0.7 (감쇠 계수)
         H(t) = 그 시각의 일평균 상대습도
```

실용적으로는:

```
EH(today) = 0.7 × H(today) + 0.21 × H(yesterday) 
          + 0.063 × H(2일전) + 0.019 × H(3일전) + 0.006 × H(4일전)
```

→ **시간별 EH는 직전 5일의 일평균 H를 가중**한 값. 그러므로 같은 날 24시간은 EH 같은 값. 다만 **자정에 갱신**되어 매일 다름.

### 4-2. 코드 골자

```python
# backend/etl/07_compute_effective_humidity.py
import pandas as pd
from pathlib import Path

IN = Path("data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/asos_hourly_2016_2026.csv")
OUT = Path("data/processed/asos_effective_humidity.csv")

df = pd.read_csv(IN, parse_dates=["tm"])

# 일평균 상대습도
df["date"] = df["tm"].dt.date
daily = df.groupby(["stnId", "date"])["hm"].mean().reset_index()
daily = daily.rename(columns={"hm": "h_daily"})
daily["date"] = pd.to_datetime(daily["date"])

# 5일 가중 평균 EH
def compute_eh(g):
    g = g.sort_values("date").set_index("date")
    weights = [0.7, 0.21, 0.063, 0.019, 0.006]
    eh = sum(w * g["h_daily"].shift(k) for k, w in enumerate(weights))
    return pd.DataFrame({"date": g.index, "eh": eh.values})

eh_df = daily.groupby("stnId", group_keys=False).apply(compute_eh).reset_index(drop=True)
eh_df = eh_df.merge(daily[["stnId", "date"]], on=["stnId", "date"])
eh_df = eh_df.dropna(subset=["eh"])

# EH → dryness_class_signal (0~1)
# 산림청 등급: <30 매우높음(0.90), 30-49 높음(0.65), 50-65 보통(0.40), >65 낮음(0.15)
def eh_to_dryness(eh):
    if eh < 30: return 0.90
    elif eh < 50: return 0.65
    elif eh < 65: return 0.40
    else: return 0.15

eh_df["dryness_class_signal"] = eh_df["eh"].apply(eh_to_dryness)
eh_df.to_csv(OUT, index=False)
print(f"저장: {OUT} — {len(eh_df):,}행 (14 station × 일별)")
```

**예상 출력**: 14 station × 약 3,800일 = **~53,000행**.

---

## 5. Task 08 — 14 ASOS → 622 읍면동 매핑

### 5-1. nearest neighbor 전략

각 읍면동 centroid에서 가장 가까운 ASOS station 선정.

```python
# backend/etl/08_map_station_to_region.py
import pandas as pd
from scipy.spatial import cKDTree
from pathlib import Path

# 1. ASOS station 좌표 로드
station_master = pd.read_csv(
    "data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/"
    "full_gwangju_jeonnam_20260415_20260421/station_master_active_asos_used.csv"
)
# 컬럼: stnId, lon, lat 등 (실제 컬럼명은 csv head로 확인)

# 2. region centroid 로드 (이미 region_master.csv에 있음)
region = pd.read_csv("data/processed/region_master.csv")

# 3. nearest neighbor (위경도 → KDTree)
tree = cKDTree(station_master[["lon", "lat"]].values)
_, idx = tree.query(region[["representative_longitude", "representative_latitude"]].values, k=1)
region["nearest_stnId"] = station_master.iloc[idx]["stnId"].values

# 4. 저장
region[["region_code", "region_name", "sigungu_name", "nearest_stnId"]].to_csv(
    "data/processed/region_to_station.csv", index=False
)
print(f"저장: 622 region → 14 station 매핑 완료")
```

---

## 6. Task 09 — `region_dryness_timeseries` 테이블 신설

### 6-1. 새 테이블 스키마

```sql
CREATE TABLE region_dryness_timeseries (
    region_code TEXT,
    reference_date TEXT,           -- 일별 단위 (EH가 일 단위로 계산됨)
    dryness_class_signal REAL,
    eh REAL,                       -- 원시 실효습도값 (디버그용)
    source_station INTEGER,        -- 매핑된 ASOS station
    PRIMARY KEY (region_code, reference_date),
    FOREIGN KEY (region_code) REFERENCES region(region_code)
);
CREATE INDEX idx_dryness_time ON region_dryness_timeseries(reference_date);
```

### 6-2. 적재 코드 골자

```python
# backend/etl/09_build_dryness_timeseries.py
import pandas as pd

eh = pd.read_csv("data/processed/asos_effective_humidity.csv", parse_dates=["date"])
mapping = pd.read_csv("data/processed/region_to_station.csv")

# region × date × dryness 만들기 (cross join)
ts = mapping.merge(eh, left_on="nearest_stnId", right_on="stnId")
ts = ts[["region_code", "date", "dryness_class_signal", "eh", "stnId"]]
ts = ts.rename(columns={"date": "reference_date", "stnId": "source_station"})
ts["reference_date"] = ts["reference_date"].dt.strftime("%Y-%m-%d")

ts.to_csv("data/processed/region_dryness_timeseries.csv", index=False)
print(f"저장: {len(ts):,}행 (622 region × ~3,800일)")
# 예상: 622 × 3800 = 약 2,360,000행
```

---

## 7. Task 03 수정 — training_windows의 dryness join 로직

### 7-1. 변경 핵심

```python
# 기존 (v3): region 테이블에서 정적 dryness join
windows = windows.merge(
    region[["region_code", "dryness_class_signal", ...]], 
    on="region_code"
)

# 변경 (v4): region_dryness_timeseries에서 reference_time 기준 시계열 join
windows["reference_date"] = pd.to_datetime(windows["reference_time"]).dt.strftime("%Y-%m-%d")

# 정적 신호 4개는 region 테이블 그대로
windows = windows.merge(
    region[["region_code", "forest_interface_signal", "road_access_context_signal",
            "slope_signal", "settlement_interface_signal", ...]], 
    on="region_code"
)

# dryness만 시계열 join
dryness_ts = pd.read_csv("data/processed/region_dryness_timeseries.csv")
windows = windows.merge(
    dryness_ts[["region_code", "reference_date", "dryness_class_signal"]],
    on=["region_code", "reference_date"],
    how="left"
)

# 매칭 안 되는 행은 region 테이블의 정적 dryness로 fallback
fallback = region.set_index("region_code")["dryness_class_signal"]
windows.loc[windows["dryness_class_signal"].isna(), "dryness_class_signal"] = (
    windows.loc[windows["dryness_class_signal"].isna(), "region_code"].map(fallback)
)
```

### 7-2. region 테이블의 dryness는 어떻게?

옵션 두 가지:
- **유지**: region 테이블에 `dryness_class_signal`을 region별 평균값으로 유지 (fallback 용도, 또한 호환성)
- 제거: region 테이블에서 dryness 컬럼 제거 → 모든 조회를 region_dryness_timeseries에서

→ **유지 권장**. UI/API의 호환성 + fallback 안전망.

---

## 8. Task 04~ML 재실행

수정된 03 → 04 → train_recall.py 차례로 재실행:

```bash
python backend/etl/03_build_training_windows.py
python backend/etl/04_load_to_sqlite.py
python backend/ml/train_recall.py
```

### 8-1. 재학습 결과 변화 예상

| 지표 | v3 | v4 (예상) |
|---|---|---|
| ROC-AUC | 0.909 | **변동 가능** (새 신호 진폭 추가, 약간 ↑ 또는 ↓) |
| recall | 0.904 | 거의 비슷 (정책 동일) |
| threshold | 0.145 | 0.13~0.16 변동 |

→ **수치 자체보다 "dryness가 시간 가변으로 모델에 진짜 들어갔다"는 사실이 중요**. 만약 ROC-AUC가 살짝 떨어져도 정직한 결과로 유지.

---

## 9. Task 10 — risk_prediction 3h batch 적재

### 9-1. 코드 골자

```python
# backend/etl/10_populate_risk_prediction_periodic.py
import pandas as pd, joblib, sqlite3
from pathlib import Path
from datetime import datetime

# 모델 + region 로드
model = joblib.load("backend/ml/model.pkl")
threshold = json.load(open("backend/ml/threshold.json"))["threshold"]
con = sqlite3.connect("data/sqlite/fire_risk.db")
region = pd.read_sql("SELECT * FROM region", con)
dryness_ts = pd.read_sql("SELECT * FROM region_dryness_timeseries", con)

# 3h grid 시점들
ref_times = pd.date_range(
    start="2025-01-01 00:00", end="2026-05-10 21:00", 
    freq="3H", tz="Asia/Seoul"
)
print(f"3h grid 시점 수: {len(ref_times)}")  # ~3,800 시점

# 622 region × 시점 × horizon (24h만 우선)
rows = []
for ref_time in ref_times:
    ref_date = ref_time.strftime("%Y-%m-%d")
    # dryness 시계열에서 해당 일자 가져오기
    today_dryness = dryness_ts[dryness_ts["reference_date"] == ref_date]
    if today_dryness.empty:
        continue
    
    # 622 region × 24 feature 입력 행렬 만들기
    df = region.merge(today_dryness[["region_code", "dryness_class_signal"]], 
                      on="region_code", suffixes=("_static", ""))
    # 시간 feature 14개 채우기 (reference_time에서 자동 계산)
    df = add_time_features(df, ref_time, window_hours=24)
    
    # 모델 추론
    X = df[FEATURE_COLS].values
    probs = model.predict_proba(X)[:, 1]
    
    for code, score in zip(df["region_code"], probs):
        tier = "high" if score >= 0.5 else "medium" if score >= threshold else "low"
        rows.append({
            "region_code": code,
            "reference_time": ref_time.isoformat(),
            "target_window_hours": 24,
            "rf_ranking_score": float(score),
            "threshold_passed": int(score >= threshold),
            "risk_tier": tier,
            "predicted_at": datetime.now().isoformat(),
        })

# 한 번에 insert
batch_df = pd.DataFrame(rows)
print(f"적재 행수: {len(batch_df):,}")
# 예상: 622 × 3,800 시점 = 약 2,360,000행

# 기존 risk_prediction 백업 후 새로 채움
con.execute("DELETE FROM risk_prediction")  # 또는 DROP/CREATE
batch_df.to_sql("risk_prediction", con, if_exists="append", index=False)
con.commit()
con.close()
```

### 9-2. 적재 결과

```
622 region × ~3,800 시점 × 1 horizon (24h만) = 약 2,360,000행
                                + 6h horizon 추가 시 = 약 4,720,000행
```

→ DB 크기 +200~400MB. 단톡방 첨부 부담 시 클라우드 링크.

---

## 10. 검증 (재학습 + 적재 후)

```sql
-- dryness 시간 가변 확인
SELECT region_name, reference_date, dryness_class_signal
FROM region_dryness_timeseries r
JOIN region g USING (region_code)
WHERE g.sigungu_name = '곡성' AND reference_date BETWEEN '2026-01-15' AND '2026-01-25'
ORDER BY reference_date;
-- 같은 region이지만 날짜별로 다른 dryness 값이 나와야 함

-- training_window의 dryness가 시간 가변인지
SELECT reference_time, dryness_class_signal
FROM training_window
WHERE region_code = (SELECT region_code FROM region WHERE region_name LIKE '%곡성%오산%' LIMIT 1)
ORDER BY reference_time;
-- 같은 region에서도 reference_time별로 dryness가 변해야 함

-- risk_prediction 3h batch 확인
SELECT COUNT(*), MIN(reference_time), MAX(reference_time)
FROM risk_prediction;
-- 약 2.4M 행, 2025-01-01 ~ 2026-05-10
```

---

## 11. 발표 메시지 v4

> "**dryness_class_signal을 정적에서 시간 가변으로 승격**시켰습니다. KMA ASOS 시간자료 historical (2016-2026, 광주·전남 14 ASOS station)을 직접 받아 실효습도를 5일 가중 평균(산림청 공식)으로 계산하고, 14 ASOS를 622 읍면동에 nearest neighbor로 매핑해 `region_dryness_timeseries` 테이블에 약 240만 행을 적재했습니다.
>
> **batch 적재는 3시간 grid**로, 산림청 산불위험예보 갱신 주기와 정합. 학습 데이터의 dryness도 시간 가변으로 다시 채워 재학습했고, ROC-AUC ?.??, recall 0.??, threshold 0.??.
>
> 박민수 자리에서 **시간 가변 처리까지 통합**했기 때문에 다음 단계 이주훈 책임/김성욱 대표가 받는 SQLite는 정적 신호 4개 + 시간 가변 신호 1개 + 시간 feature 14개의 완전한 시간 grid가 깔린 상태입니다."

→ 박신일 대표 추궁 카드 5개 모두 보강:
- "왜 ROC-AUC?" → 시간 가변 신호 도입 후 정직한 측정
- "정적 신호 mock 정당?" → dryness는 진짜 KMA historical
- "다음 단계?" → 시멘틱 레이어 영역으로 넘어감 (그대로)
- "왜 sigungu broadcast 아닌 emd?" → 그대로
- "recall 도메인?" → 그대로

---

## 12. v3 → v4 변경 요약

| 변경 | 내용 |
|---|---|
| 신규 파일 | `06_fetch_asos_historical.py`, `07_compute_effective_humidity.py`, `08_map_station_to_region.py`, `09_build_dryness_timeseries.py`, `10_populate_risk_prediction_periodic.py` |
| 수정 | `03_build_training_windows.py` — dryness만 시계열 join |
| 신규 SQL | `region_dryness_timeseries` 테이블 + 인덱스 |
| 신규 데이터 | `data/raw/SOURCE_KMA_OBSERVED_WEATHER/snapshots/full_2016_2026/` (~150MB), `data/processed/asos_effective_humidity.csv`, `data/processed/region_to_station.csv`, `data/processed/region_dryness_timeseries.csv` |
| 재실행 | 04 → train_recall.py (모델 가중치·threshold 갱신) |
| risk_prediction | test 1,509행 → 3h batch 약 240만 행 |

---

## 13. Open Questions (작업 중 결정 필요)

- [ ] KMA API 일일 호출 제한 초과 시 — sleep 0.3 → 0.5초로 늘리거나 일자 분기별 batch
- [ ] EH 계산 시 첫 4일은 NaN — train_test split의 train 시작일을 2016-01-05 이후로 조정
- [ ] 14 ASOS 매핑 시 도서 지역(신안·진도·완도) — 가까운 ASOS가 멀 수 있음. distance 임계 (예: 50km 이상) 시 sigungu fallback 검토
- [ ] region 테이블의 dryness_class_signal — 유지(fallback) vs 제거(스키마 깨끗) — 권장: 유지
- [ ] batch 적재 horizon — 24h만 vs 6h+24h 둘 다 — 발표 시연에 6h vs 24h 비교 보일거면 둘 다, 아니면 24h만
- [ ] 재학습 ROC-AUC 변동 — 어느 방향이든 정직 표시, 0.65~0.95 사이는 모두 합리
- [ ] 적재 후 DB 사이즈 — 200~400MB. 단톡방 첨부 vs 클라우드 링크 결정

---

## 14. 작업 순서 요약 (Claude Code에 던질 명령)

```
PATCH_v4_dryness_timeseries.md 읽고 다음 순서대로 진행해줘:

1. .env에 KMA_ASOS_SERVICE_KEY 있는지 확인. 없으면 박민수에게 알려줌.
2. Task 06 — backend/etl/06_fetch_asos_historical.py 생성, 14 station × 2016-2026 ASOS historical 다운로드. 호출 실패 추적 + sleep 0.3초.
3. Task 07 — 실효습도 계산 → asos_effective_humidity.csv
4. Task 08 — 14 ASOS → 622 region 매핑 → region_to_station.csv
5. Task 09 — region_dryness_timeseries 테이블 + csv
6. Task 03 수정 — training_window의 dryness만 시계열 join. 정적 신호 4개는 그대로.
7. Task 04 재실행 — fire_risk.db 갱신. region_dryness_timeseries 테이블 추가.
8. Task ML 재학습 — train_recall.py. ROC-AUC, recall, threshold 보고.
9. Task 10 — 3h batch 적재 (24h horizon만 우선). risk_prediction 약 2.4M 행.
10. §10 검증 SQL 실행 결과 보고.

각 Task 끝날 때마다 출력 행수와 검증 결과 알려줘.
```

박민수님은 .env에 인증키만 넣어두면 끝. 나머지는 Claude Code가 처리.
