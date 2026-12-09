# EXP-0094: 채팅 에이전트의 Incident Intelligence 조회

- 날짜: 2026-12-09
- 작업: ADR-0069
- 환경: 로컬 Docker Compose `aiops`, chat-api 8080 → agent-orchestrator → llm-gateway(OpenAI), tool-runtime 8084 → `intelligence-api` 8093 → `intelligence-db`, 호스트 Ollama OFF
- 변경 대상: `intelligence-api`(신규), `tool-runtime`, `agent-orchestrator`(V22) 재빌드·재기동

## 질문

- 조회 API의 KPI가 `make kpi`와 같은 값을 내는가
- 도구 3종이 실제 DB 값과 근거 링크를 반환하는가
- 채팅 에이전트가 "인시던트, 자동 조치, 사람 필요, KPI" 질문에 DB 값으로 답하는가
- Incident에서 파생한 인자로 `capture_evidence` 증거 첨부 경로가 동작하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 분석 DB | `aiops-intelligence-db-1` (`intelligence`). 운영 범위 `public` Incident 0건. 실험 스키마 48개 중 Incident·조치 테이블 보유 46개(합계 Incident 569건) |
| 데이터 적재 | 신규 적재 0건. 기존 실험이 프로젝트 감시·조치 경로로 기록한 행만 사용. 행 삽입·가공 0건. 실험 Incident는 `p8_*` 스키마의 2026-11-30 기록 |
| 에이전트 | `assistant-basic` (`00000000-0000-4000-8000-000000000101`), 한도 10 스텝, `max_output_tokens` 512 |
| 호출 경로 | `POST /v1/conversations`, `POST /v1/conversations/{id}/messages` (질문마다 새 대화, `chat-probe.py`가 EXP-0092 `probe.py` 재사용) |
| 도구 직접 호출 | `POST /v1/tool-executions` (`call-tool.sh`) |
| 반복 | 질문마다 1회 (분산 미측정) |

## 결과

### KPI 일치 (조회 API 대 `make kpi`)

| 범위 | incidents | auto_verified | paged | human_interventions | rollbacks | auto rate | MTTD | MTTR | 일치 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 전 실험 스키마(46) | 569 | 17 | 20 | 17 | 5 | 0.0299 | 31.245 s | 101.317 s | 9개 지표·스키마 목록 일치 |
| `p8_p25` | 9 | 2 | 0 | 0 | 0 | 0.2222 | 20.977 s | 137.571 s | 일치 |

원시: `docs/evidence/2026-12-09/incident-bridge/api-kpi-all.json`, `make-kpi-all.json`, `make-kpi-p8_p25.json`, `tool-runtime/automation_kpi-*.json`

### 도구 직접 호출

| 호출 | 결과 | 원시 |
| --- | --- | --- |
| `incident_list {}` (운영 범위) | `total` 0, 실험 스키마 안내 문구(Incident 많은 순 상위 8개) | `tool-runtime/incident_list-operational-empty.json` |
| `incident_list {"schema":"p8_p9"}` | `total` 3 (연결된 중복 28건 제외), 처리 결과별 수 `CORRELATED` 28·`HUMAN_REQUIRED` 1·`AUTO_REMEDIATED` 1·`REMEDIATED_WITH_APPROVAL` 1, 항목마다 `dashboard_url`·`capture_evidence_args` | `tool-runtime/incident_list-p8_p9.json` |
| `incident_list` 존재하지 않는 스키마 | `available=false`, `reason=unknown_schema` | `tool-runtime/incident_list-unknown-schema.json` |
| `incident_detail` 사람 호출 Incident (`37f42371-…`) | 타임라인 4건: ALERT → TRIAGE REMEDIATE → PROPOSED → PAGED (`reason` NO_RUNBOOK) | `tool-runtime/incident_detail-p8_p9-human.json` |
| `incident_detail` 승인 후 조치 Incident (`4f5c6f8e-…`) | 타임라인 8건, `AWAITING_APPROVAL` 뒤 `trial-operator`가 `human=true`로 `APPROVED`, 이후 `ACTION_EXECUTED`, `VERIFIED` | `tool-runtime/incident_detail-p8_p9-approved.json` |
| `automation_kpi {}` (운영 범위) | `incidents` 0, 비율 0.0, 평균 null, `note`에 "not measured" | `tool-runtime/automation_kpi-operational.json` |
| `automation_kpi {"all_experiments":true}` | `scope=experiment_sample_all`, 569건 | `tool-runtime/automation_kpi-all-experiments.json` |

- 툴 실행 시간(소규모 표본): `incident_list` 평균 143.7 ms·최대 174 ms (n=3), `automation_kpi` 평균 151.5 ms·최대 175 ms (n=2), 원시 `tool-durations.txt`. 조회 API 직접 호출 1회 0.133초(목록, 단일 측정)

### 채팅 E2E

| 질문 | 구성 | Run 상태 | 결과 | 원시 |
| --- | --- | --- | --- | --- |
| 최근 인시던트, 자동 조치·사람 필요, KPI | 최종 | COMPLETED | 운영 범위 최근 7일 인시던트 0건, 30일 KPI 0건·"측정되지 않았다" 응답. DB와 일치 | `chat/q1-incidents-and-kpi.json` |
| 실험 표본 `p8_p9` 인시던트와 KPI | 도구 `days` 기본 7 (초기) | COMPLETED | "자동 조치 0건·사람 필요 0건" 응답이지만 KPI는 31건·자동 1건: 원인: 목록 호출의 7일 창 공백 (오답) | `chat/q2a-experiment-sample-default-days-7.json` |
| 같은 질문 | 도구 설명에 `days` 안내 추가 | COMPLETED | 여전히 7일 창 사용. 원인: 오케스트레이터가 도구 정의를 메모리에 보관(`ToolCatalog`), 재시작 전이라 이전 설명 사용 | `chat/q2b-*.json`, `chat/q2c-stale-tool-schema-cache.json` |
| 같은 질문 | 범위 기본값(실험 스키마는 전체 기록) + 오케스트레이터 재시작 | INCOMPLETE `OUTPUT_LIMIT_REACHED` | 인시던트 3건과 링크 서술 중 응답이 잘림: 목록의 긴 `trace_explore_url`이 응답 토큰을 소모 | `chat/q2d-output-limit-before-compact-list.json` |
| 같은 질문 | 목록에서 `trace_explore_url` 제외, 기본 5건 | INCOMPLETE `OUTPUT_LIMIT_REACHED` | 같은 한도에서 잘림 (출력 577 토큰) | `chat/q2e-output-limit-before-v22-brevity-hint.json` |
| 같은 질문 | V22에 "인시던트당 한 줄, URL 생략" 지시 | COMPLETED | 3건(자동 조치 1·사람 필요 1·승인 후 조치 1)과 KPI(31건, 자동 1, MTTD 22.87 s, MTTR 56.73 s) 서술. DB 값과 일치 | `chat/q2f-experiment-sample-v22-final.json` |
| 실험 표본 자동 조치 Incident의 Grafana 캡처 첨부 | 최종 | COMPLETED (응답: 502 실패 안내) | `incident_list` → `capture_evidence` 호출, 캡처 실패를 성공으로 가장하지 않고 안내 | `chat/q3-capture-evidence-for-incident.json` |

`q2f` 응답 요약: `37f42371…` HUMAN_REQUIRED(llm-provider POST /v1/chat/completions timeout), `2a978b7b…` AUTO_REMEDIATED(usage-service POST /v1/quota-reservations timeout), `4f5c6f8e…` REMEDIATED_WITH_APPROVAL(같은 원인). 모두 `tool-runtime/incident_list-p8_p9.json` 값과 일치.

### 증거 첨부

- `incident_list`가 돌려준 `capture_evidence_args`(`trace_id=37bd8124…, from=2026-11-30T00:21:45Z, to=2026-11-30T00:32:16.209875Z, dashboard_uid=aiops-target-system`)는 `POST /v1/tools/capture_evidence/validate`에서 200 (`capture-evidence-validate.json`)
- 같은 인자로 `POST /v1/captures` 직접 호출: 실패, `trace 패널 대기 15000ms timeout` (`capture-old-window-response.txt`). Prometheus 보존 1주(`--storage.tsdb.retention.time`)를 넘긴 2026-11-30 구간이라 시각 근거 부재. 채팅 Run도 같은 502로 종료
- 보존 기간 안의 Incident가 없어 캡처 성공 경로의 E2E는 미확인 (운영 범위 Incident 0건)

## 해석

- 도구 3종이 실제 DB 행과 `make kpi` 값을 반환 (비교 시험 2건 일치)
- 운영 범위가 비어 있을 때 빈 결과를 그대로 전달하고 실험 표본을 운영 값으로 말하는 사례 0건 (`scope` 필드와 안내 문구)
- 첫 구성의 오답(자동 조치 0건): 원인은 모델의 목록 창 인자(`days`) 명시와 오케스트레이터의 도구 정의 보관 둘 다. 범위 기본값을 도구 쪽(`days=0`)으로 이동, 오케스트레이터 재시작으로 해소. 개별 기여는 분리 측정 미실시
- 응답 길이 한도(512 토큰)가 인시던트 3건 서술의 상한에 가까움. 링크 제외와 V22 간결 지시를 함께 적용한 구성에서 완결, 개별 기여는 미측정
- 같은 질문의 반복 분산은 미측정 (질문당 1회)

## 한계

- 질문당 1회 실행, LLM 응답 변동 미측정
- 운영 범위 실제 Incident가 0건이라 운영 데이터 E2E는 "비어 있음" 응답만 확인
- 증거 캡처 성공은 보존 기간 안 Incident가 필요: 장애 주입 실험(오케스트레이터 전용) 후 재측정 필요
- DB 읽기 전용은 세션 옵션이며 계정 권한 차단은 미적용 (ADR-0069 남은 한계)
- 도구 지연은 소표본(n=2~3)

## 원시 데이터

- `docs/evidence/2026-12-09/incident-bridge/api-kpi-all.json`, `make-kpi-all.json`, `make-kpi-p8_p25.json`
- `docs/evidence/2026-12-09/incident-bridge/tool-runtime/*.json`, `tool-durations.txt`, `orchestrator-v22-state.txt`
- `docs/evidence/2026-12-09/incident-bridge/chat/*.json`
- `docs/evidence/2026-12-09/incident-bridge/capture-evidence-validate.json`, `capture-old-window-response.txt`
- 수집기: `call-tool.sh`, `chat-probe.py` (같은 폴더)

## 재현 명령

```bash
# 단위·통합 (intelligence, 통합은 intelligence-db 필요)
cd intelligence && uv run --locked pytest -q && uv run --locked pytest tests/integration/test_postgres_incident_reader.py -m integration -q
# 도구 시험
cd target-system && ./gradlew spotlessApply :services:tool-runtime:test --console=plain -q
# 기동
docker compose -p aiops -f infra/compose.yaml up -d --build intelligence-api tool-runtime agent-orchestrator
docker restart aiops-agent-orchestrator-1   # 도구 정의 변경 반영
# KPI 일치
make kpi DAYS=3650 ALL=1
curl -s -H 'Authorization: Bearer local-intelligence-token' 'http://127.0.0.1:8093/v1/kpi?all_experiments=true&days=3650'
# 도구 직접 호출
docs/evidence/2026-12-09/incident-bridge/call-tool.sh incident_list '{"schema":"p8_p9"}'
docs/evidence/2026-12-09/incident-bridge/call-tool.sh incident_detail '{"incident_id":"4f5c6f8e-079a-49cb-99cb-e4988ab0430f","schema":"p8_p9"}'
# 채팅 E2E
python3 docs/evidence/2026-12-09/incident-bridge/chat-probe.py --label q2f --out /tmp \
  --prompt '기록된 실험 표본 p8_p9의 인시던트를 보여줘. 자동 조치된 것, 사람이 필요했던 것, 그리고 p8_p9의 자동화 KPI를 알려줘.'
```
