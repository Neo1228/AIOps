---
id: ADR-0069
title: Incident Intelligence 조회 연결 - 읽기 전용 조회 API와 채팅 에이전트 도구
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- 채팅 에이전트(`assistant-basic`)가 "어떤 인시던트가 있었는가, 무엇이 자동 조치되었는가, 무엇이 사람을 필요로 했는가, KPI는 얼마인가"에 답할 경로 0건
- Incident Intelligence(`intelligence/`) 결과(Incident, 조치 상태 전이, 자동화 KPI)는 분석 DB(`intelligence-db`)와 CLI(`make kpi`)에만 존재
- 에이전트 도구 `infra_metrics`·`capture_evidence`는 현재 값과 시각 근거를 제공하지만 "어느 구간을 캡처할지"를 알려 줄 Incident 정보 부재
- 대상 시스템(target)이 분석 DB 스키마를 알면 target과 분석 시스템의 분리(ADR-0013) 위반

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| `make kpi`·`make intel ARGS=...` 수동 실행 | 채팅 경로에서 호출 불가, 결과 인용 불가 |
| 사람이 DB를 직접 조회 | 에이전트 인용·근거 링크 연결 불가 |
| 에이전트에 이력 요약을 프롬프트로 주입 | 최신성·근거 ID 부재, 값 날조 위험(R3) |

## 측정 근거

| 항목 | 결과 | 원시 경로 |
| --- | --- | --- |
| 분석 DB 운영 범위(`public`) Incident 수 | 0 (실험 스키마 48개, `p7_`·`p8_`·`p9_` 계열 46개가 Incident·조치 테이블 보유) | `docs/evidence/2026-12-09/incident-bridge/tool-runtime/incident_list-operational-empty.json` |
| 조회 API KPI와 `make kpi` 비교 (전 실험 스키마, 569건) | 9개 지표 전부 일치, 스키마 목록 일치 | `api-kpi-all.json`, `make-kpi-all.json` (같은 폴더) |
| 단일 스키마 `p8_p25` KPI 비교 | 일치 (incidents 9, auto_verified 2, MTTD 20.977 s, MTTR 137.571 s) | `tool-runtime/automation_kpi-p8_p25.json`, `make-kpi-p8_p25.json` |
| 툴 실행 시간 (조회 API 경유, 소규모 표본) | `incident_list` 평균 143.7 ms·최대 174 ms (n=3), `automation_kpi` 평균 151.5 ms·최대 175 ms (n=2) | `tool-durations.txt` |
| 채팅 E2E (최종 구성) | 질문 3건 중 2건 DB 값과 일치하는 응답, 1건 증거 캡처 실패(남은 한계 절) | `chat/q1-*.json`, `chat/q2f-*.json`, `chat/q3-*.json`, EXP-0094 |

- 재현: `docs/experiments/0094-incident-query-bridge.md` 재현 절

## 요구사항

- 채팅 에이전트가 최근 Incident 목록, Incident별 처리 결과(자동 조치, 승인 후 조치, 사람 호출, 반복 자동 종료, 장애 연결), 타임라인, 자동화 KPI를 실제 DB 값으로 조회
- 값은 DB 행에서 계산, LLM 생성 금지(R5). 정답 데이터(`evaluation/`) 미접촉(R4)
- 조회 전용: 쓰기 경로 0건
- Incident별로 `capture_evidence` 호출에 쓸 trace ID·시간 구간과 Grafana 링크 제공
- 운영 범위와 실험 표본 범위를 응답에서 구분 (실험 합산을 운영 KPI로 오인 금지, `docs/guides/automation-kpi.md` 해석 규칙)
- 분석 DB 장애·빈 결과·잘못된 입력에 명시적 사유 반환 (성공 가장 금지)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 조회 경로 0건. 분석 결과는 CLI·DB에만 존재 |
| 하위: 기존 CLI 재사용(서브프로세스) | 기각. target 컨테이너에 분석 코드·실행 환경(Python, 의존성) 동봉 필요, 호출마다 프로세스·DB 연결 생성, 출력이 CLI JSON 1줄이라 Incident 목록·타임라인 0건 |
| 하위: tool-runtime의 분석 DB 직접 JDBC 조회 | 기각. target이 분석 DB 스키마(테이블·컬럼)에 결합. 스키마 변경 시 target 재빌드 필요, ADR-0013의 분석 DB 분리 목적(대상과 분석 장애 격리) 약화. 분류 규칙(처리 결과 판정)을 Java로 중복 구현해 KPI 정의가 두 곳으로 분기 |
| 대체: MCP 서버 | 상향 조건부 보류. tool-runtime의 외부 MCP 클라이언트로 연결 가능하나, 클라이언트·서버 프로토콜 계층과 도구 발견·인증이 추가되고 도구 입력 검증·timeout·멱등 기록은 tool-runtime 네이티브 도구가 이미 제공. 조회 도구 3개 규모에서는 이득 미확인 |
| 채택: 읽기 전용 HTTP API + tool-runtime 네이티브 도구 | 새 컨테이너 1개(`intelligence-api`), 계약 우선(OpenAPI), KPI 계산은 `make kpi`와 같은 코드 재사용, 처리 결과 분류는 분석 쪽 한 곳 |
| 상향 조건 | 다른 소비자(대시보드, 외부 에이전트)가 같은 조회를 요구하면 MCP 서버 노출 재검토. 쓰기·승인 조작이 필요해지면 별도 ADR(권한·감사 설계 포함) |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| **`intelligence-api` 읽기 전용 FastAPI + 네이티브 도구 3종** | target과 분석 분리 유지, 계약·단위·통합 시험, KPI 코드 재사용, 도구 입력 검증·timeout 재사용 | 컨테이너 1개 추가(mem_limit 256m), `fastapi`·`uvicorn` 의존성 | KPI 일치 569건, 툴 지연 평균 약 0.15초 |
| tool-runtime JDBC 직접 조회 | 컨테이너 0개 | 스키마 결합, 분류 규칙 중복 | 미시험 (기각) |
| CLI 서브프로세스 | 코드 추가 최소 | 환경 동봉, 목록·타임라인 0건 | 미시험 (기각) |
| MCP 서버 | 표준 프로토콜, 외부 클라이언트 재사용 | 계층 추가, 검증·멱등 이중화 | 미시험 (보류) |
| 도입 보류(미도입) | 변경 0건 | 질문에 답할 경로 0건 | 기존 상태: 에이전트 도구 0개 |

- 참고 출처:
  - PostgreSQL `default_transaction_read_only`: <https://www.postgresql.org/docs/current/runtime-config-client.html>
  - FastAPI: <https://fastapi.tiangolo.com/>
  - OpenAI 호환 도구 호출(함수 정의 JSON Schema): <https://platform.openai.com/docs/guides/function-calling>
  - MCP 사양(대안 검토): <https://modelcontextprotocol.io/specification>

## 선정 이유

분석 시스템이 자기 데이터의 조회 계약을 소유하고 target은 계약만 소비하는 구조가 ADR-0013 분리와 맞다. 처리 결과 분류(`AUTO_REMEDIATED` 등)와 KPI 계산을 한 곳에 두면 `make kpi`와 채팅 응답이 같은 값을 낸다(비교 시험으로 확인). tool-runtime에는 이미 입력 스키마 검증, 도구별 timeout, 멱등 기록, 오류 변환이 있어 MCP 계층 없이 네이티브 도구 3개로 충분하다. 도구 출력은 근거 문자열만 담고 에이전트가 값을 인용하게 한다(툴 설명: `Quote returned values`).

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 계약 | `contracts/http/intelligence-api.openapi.yaml` (Redocly lint 통과). 엔드포인트: `GET /health`, `/v1/scopes`, `/v1/incidents`, `/v1/incidents/{incident_id}`, `/v1/kpi` |
| 서비스 | `intelligence/src/incident_intelligence/incident_query/` (domain·application·adapters), 이미지 `intelligence/Dockerfile`, Compose `intelligence-api`(127.0.0.1:8093) |
| 읽기 전용 | 연결 옵션 `default_transaction_read_only=on`, `statement_timeout` 8초, 스키마 이름 형식 검증. 통합 시험에서 `DELETE`·`CREATE TABLE` 거절 확인 |
| 처리 결과 분류 | 조치 상태 우선: VERIFIED+level 3 → `AUTO_REMEDIATED`(KPI `auto_verified`와 동일), VERIFIED+그 외 → `REMEDIATED_WITH_APPROVAL`, PAGED·AWAITING_APPROVAL → `HUMAN_REQUIRED`. 조치가 없으면 TRIAGE 결정: PAGE → `HUMAN_REQUIRED`, AUTO_CLOSE → `AUTO_CLOSED`, CORRELATE → `CORRELATED` |
| 도구 | `incident_list`(기본 최근 7일, 실험 스키마는 전체 기록, 기본 5건·최대 10건, 연결된 중복 Incident 기본 제외), `incident_detail`(타임라인, 사람 개입 `human` 표시), `automation_kpi` |
| 근거 링크 | 목록: `dashboard_url`과 `capture_evidence_args`, 상세: `trace_explore_url` 추가. Tempo Explore 형식은 evidence-capture `public_trace_url`과 동일(단위 시험으로 형식 고정) |
| 에이전트 | `V22__incident_tools_prompt.sql`: `assistant-basic` 허용 도구 3종 추가와 사용 지시 한 문장 |
| 시험 | `incident_query` 단위 28 통과, DB 통합 7 통과, tool-runtime `IncidentToolsTests` 10 통과 (EXP-0094) |

## 트레이드오프

- 컨테이너 1개 추가(`mem_limit` 256m, 읽기 전용 DB 세션 연결은 요청마다 생성·종료)
- 분류 규칙이 `automation_decision`·`remediation` 테이블 의미에 의존: 해당 테이블 변경 시 `incident_query` 통합 시험 갱신 필요
- 오케스트레이터는 도구 정의를 프로세스 메모리에 보관(`ToolCatalog`): 도구 설명·스키마를 바꾸면 `agent-orchestrator` 재시작 필요
- 모델이 `days` 같은 선택 인자를 명시하면 범위 기본값을 덮어씀: 도구 설명에 범위 기본값 안내, 비어 있는 결과에는 안내 문구(`note`) 동봉

## 남은 한계

- 세션 읽기 전용 옵션은 DB 권한 경계가 아님(세션에서 해제 가능). API는 고정 SELECT만 발행하지만, 계정 수준 차단(`SELECT` 전용 역할)은 미적용
- 운영 범위(`public`)는 현재 Incident 0건. 실제 채팅 응답은 기록된 실험 표본(`p8_*` 등)으로 검증했고, 운영 범위 비어 있음 응답은 확인
- 실험 표본 Incident는 2026-11-30 구간이라 Tempo·Prometheus 보존 기간(Prometheus 1주) 밖: 해당 Incident의 `capture_evidence`는 `502`(trace 패널 대기 15초 timeout, 아래 EXP-0094)로 실패. 보존 기간 안의 Incident로 캡처 성공은 미확인
- 사람 호출 정밀도와 오조치율은 정답 데이터가 필요해 API 계산 대상 아님(응답 `not_computed`에 표기, 에이전트의 값 생성 방지)
- 에이전트 응답 길이는 `max_output_tokens` 512 한도: 목록 4건 이상 요청 시 응답 절단 가능(`OUTPUT_LIMIT_REACHED`). 한도 도달 시 응답 처리는 ADR-0068 범위
- 인증은 정적 bearer 토큰(`local-intelligence-token`), 로컬 격리 환경 전제

## 재현 조건

```bash
cd intelligence && uv run --locked pytest -q && uv run --locked pytest tests/integration/test_postgres_incident_reader.py -m integration -q
cd target-system && ./gradlew spotlessApply :services:tool-runtime:test --console=plain -q
docker compose -p aiops -f infra/compose.yaml up -d --build intelligence-api tool-runtime agent-orchestrator
docs/evidence/2026-12-09/incident-bridge/call-tool.sh incident_list '{"schema":"p8_p9"}'
python3 docs/evidence/2026-12-09/incident-bridge/chat-probe.py --label q2f --out /tmp --prompt '기록된 실험 표본 p8_p9의 인시던트를 보여줘. 자동 조치된 것, 사람이 필요했던 것, 그리고 p8_p9의 자동화 KPI를 알려줘.'
```

## 개정 (2026-12-09): 신규 Incident 증거 캡처 검증

- 보존 기간 내 신규 Incident(`p8_p29`)에서 `incident_list` → `capture_evidence` 성공 (EXP-0100)
- 이전 502는 Prometheus 보존 7일 밖 Incident가 원인
