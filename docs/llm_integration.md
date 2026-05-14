# LLM Integration — 김성욱 대표용

자연어 질의 → SQL 또는 API 호출 → 결과를 자연어로 응답하는 흐름 가이드. fire_risk.db와 FastAPI를 LLM이 사용하도록 연결하는 두 가지 패턴.

## 흐름 (PLAN.md §8-2)

```
사용자: "광양시 다압면의 위험도 얼마야?"
   ↓ LLM 추론
SELECT r.region_name, p.rf_ranking_score, p.risk_tier
FROM region r
JOIN risk_prediction p ON p.region_code = r.region_code
WHERE r.sigungu_name = '광양시'
  AND r.region_name LIKE '%다압%'
ORDER BY p.reference_time DESC
LIMIT 1;
   ↓ DB 조회
"광양시 다압면의 최근 위험도는 0.42 (medium)입니다."
```

## 두 가지 통합 패턴

### A. SQL Agent (LangChain SQLDatabaseToolkit)

**장점**: DB 스키마를 LLM이 자연스럽게 탐색. 임의 질의 가능.
**단점**: 잘못된 SQL 생성 가능. read-only 강제 + 결과 검증 필요.

```python
from langchain_community.utilities import SQLDatabase
from langchain_community.agent_toolkits import SQLDatabaseToolkit
from langchain.agents import create_sql_agent
from langchain_anthropic import ChatAnthropic

db = SQLDatabase.from_uri("sqlite:///data/sqlite/fire_risk.db")
llm = ChatAnthropic(model="claude-sonnet-4-6")
toolkit = SQLDatabaseToolkit(db=db, llm=llm)
agent = create_sql_agent(llm=llm, toolkit=toolkit, verbose=True,
                         agent_executor_kwargs={"handle_parsing_errors": True})

response = agent.invoke({
    "input": "곡성군 11개 읍면 중 위험도 가장 높은 곳 3곳을 알려줘"
})
```

**프롬프트 가이드** (시스템 메시지에 포함):

> 이 데이터베이스는 광주·전남 622개 읍면동의 산불 위험도 예측 결과를 담고 있습니다.
> - region 테이블의 *_source 컬럼은 각 정적 신호의 출처를 추적합니다. 사용자가 "이 신호의 출처"를 물으면 이 컬럼을 노출하세요.
> - rf_ranking_score는 0~1 연속값이며, threshold 0.1813을 넘으면 threshold_passed=1입니다.
> - 시간 비교 시 ISO 8601 KST(`+09:00`) 문자열 그대로 비교하면 됩니다.
> - 시군구명은 '곡성군', '광산구' 형식으로 조회하세요. 이름만('곡성') 입력 시 LIKE '%...%'을 활용.

### B. Tool Calling (Anthropic SDK)

**장점**: 임의 SQL이 아니라 정해진 함수만 호출 → 안전.
**단점**: 미리 정의한 함수 외 질의 불가.

```python
import anthropic, sqlite3, json

client = anthropic.Anthropic()

TOOLS = [
    {
        "name": "get_risk",
        "description": "특정 region의 최근 위험도를 조회. 시간/윈도우 기본값은 가장 최근.",
        "input_schema": {
            "type": "object",
            "properties": {
                "region_name": {"type": "string", "description": "읍면동명 (예: '곡성읍')"},
                "sigungu_name": {"type": "string", "description": "시군구명 (예: '곡성군')"},
                "reference_time": {"type": "string", "description": "ISO KST. 생략 시 최신."},
                "window": {"type": "integer", "enum": [6, 24]},
            },
        },
    },
    {
        "name": "list_high_risk_regions",
        "description": "위험도 high인 region 상위 N개 목록.",
        "input_schema": {
            "type": "object",
            "properties": {
                "top_n": {"type": "integer", "default": 10},
                "sigungu_name": {"type": "string", "description": "선택. 시군구로 필터."},
            },
        },
    },
    {
        "name": "get_signal_provenance",
        "description": "region의 정적 신호 5개 + 출처 노출. '이 신호 어디서 왔어?' 질의에 사용.",
        "input_schema": {
            "type": "object",
            "properties": {"region_name": {"type": "string"}},
            "required": ["region_name"],
        },
    },
    {
        "name": "compare_predicted_vs_actual",
        "description": "예측 high-risk + 실제 사건 발생 여부 비교.",
        "input_schema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 20}},
        },
    },
]

def execute_tool(name, args):
    conn = sqlite3.connect("data/sqlite/fire_risk.db")
    conn.row_factory = sqlite3.Row
    if name == "get_risk":
        # ... region_name + sigungu_name으로 region_code 조회 후 risk_prediction 최신 1건
        ...
    elif name == "get_signal_provenance":
        rows = conn.execute("""
            SELECT region_name, sigungu_name,
                   forest_interface_signal, forest_interface_source,
                   road_access_context_signal, road_access_source,
                   slope_signal, slope_source,
                   dryness_class_signal, dryness_source,
                   settlement_interface_signal, settlement_source
            FROM region WHERE region_name = ?
        """, (args["region_name"],)).fetchone()
        return dict(rows) if rows else {"error": "not found"}
    # ... 나머지 tool

# 호출 루프
messages = [{"role": "user", "content": "광양시 다압면의 위험도가 어떤지 알려줘"}]
while True:
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        tools=TOOLS,
        messages=messages,
    )
    if resp.stop_reason == "tool_use":
        for block in resp.content:
            if block.type == "tool_use":
                result = execute_tool(block.name, block.input)
                messages.append({"role": "assistant", "content": resp.content})
                messages.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }],
                })
    else:
        print(resp.content[0].text)
        break
```

## 권장: 하이브리드

- **Pattern B** (Tool calling)을 기본으로 두고, "무거운/임의 질의"는 Pattern A로 fallback.
- 각 tool의 output에 `*_source` 컬럼을 항상 포함 → 답변 끝에 출처 자동 인용.

## 안전 가이드라인

1. **Read-only 강제**: SQL agent 사용 시 `database.dialect_name` 단계에서 INSERT/UPDATE/DELETE 차단.
2. **결과 자릿수 제한**: 일반 질의는 LIMIT 50 이하.
3. **답변에 출처 명시**: "이 값은 SURFACE_FUEL_CONDITION mock에서 유도되었으므로 4주차 동료 산출물에 의존합니다" 같은 disclaimer.
4. **DEM EXCLUDE 안내**: slope 관련 질의에 "현재는 시군구 27개 도메인 직관 dict로 산출되며, 실측 DEM raster는 사용하지 않습니다" 명시.

## 예상 질의 시나리오 5개

| 질의 | 사용 tool / SQL |
|---|---|
| "광양 다압면 위험도?" | `get_risk(region_name='다압면', sigungu_name='광양시')` |
| "곡성에서 위험한 곳 top 3" | `list_high_risk_regions(sigungu_name='곡성군', top_n=3)` |
| "이 점수 출처가 뭐야?" | `get_signal_provenance(region_name='...')` → 5개 출처 인용 |
| "예측이 맞은 적 있어?" | `compare_predicted_vs_actual(limit=10)` (Q3 패턴) |
| "왜 곡성이 medium만 나왔어?" | rf_ranking_score 0.39~0.43 + threshold 0.18 + 색상 분기 0.5 미달 설명 |

## 주의

- LLM이 사용자에게 점수 보여줄 때 **"확률"이 아니라 "ranking score"**라고 부를 것. RF predict_proba는 calibrated probability가 아님.
- threshold가 0.181로 낮은 이유는 **recall ≥ 0.9 우선 정책** 때문. v0.4에서 precision은 0.49 (v0.3 0.43에서 dryness 시간 가변화로 33건 FP 감소) — "high-risk"는 여전히 "주의 권고" 수준으로 해석.
- 시간 변화 흐름이 1시간 단위로 부드럽게 보이지만 **dryness/road/fuel/settlement는 v0에서 region static**이라 진짜 시간 가변은 시간 feature 14개 + horizon 1개에 한정.

상세 모델 한계는 [model_card.md](model_card.md) 참조.
