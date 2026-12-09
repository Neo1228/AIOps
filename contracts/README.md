# contracts: 서비스 API·이벤트·내보내기 계약

target 서비스 간 HTTP API와 이벤트 계약. 구현보다 계약 변경 우선 (계약 우선). 근거: `docs/guides/design-conventions.md` §5, `docs/architecture/target-system.md` §2.

## 파일

| 경로 | 형식 | 소유 서비스 | 내용 |
|---|---|---|---|
| `http/common.yaml` | OpenAPI 3.1 | 공통 | 오류 응답(Problem), 표준 헤더, 공통 타입, 상태 enum, 오류 코드 |
| `http/chat-api.openapi.yaml` | OpenAPI 3.1 | chat-api | 대화 생성, 메시지 전송·목록 |
| `http/agent-orchestrator.openapi.yaml` | OpenAPI 3.1 | agent-orchestrator | Agent Run 생성·조회·취소 |
| `http/usage-service.openapi.yaml` | OpenAPI 3.1 | usage-service | 쿼터 예약·확정(capture)·해제, 워크스페이스 쿼터 조회 |
| `http/llm-gateway.openapi.yaml` | OpenAPI 3.1 | llm-gateway | 모델 호출 |
| `http/tool-runtime.openapi.yaml` | OpenAPI 3.1 | tool-runtime | 툴 목록, 툴 실행 |
| `http/intelligence-api.openapi.yaml` | OpenAPI 3.1 | intelligence | 읽기 전용 Incident 조회(목록, 타임라인, 처리 결과), 자동화 KPI, 조회 범위. 쓰기 엔드포인트 0건. 소비: tool-runtime `incident_list`·`incident_detail`·`automation_kpi` (ADR-0069). 시험: `intelligence/tests/test_incident_query.py` |
| `events/model-usage-recorded.v1.schema.json` | JSON Schema 2020-12 | llm-gateway | `ModelUsageRecorded` v1 |
| `events/judgment-export.v1.schema.json` | JSON Schema 2020-12 | intelligence | 판정 내보내기 JSONL 1줄(오류 Event 1건). a7 줄은 선택 필드 `root_cause_candidate`·`evidence_ref` 추가(필드 추가 = 같은 버전). 소비: evaluation. 생산자·소비자 각각 필드·형식 시험 (`intelligence/tests/test_judgment_export_contract.py`, `evaluation/tests/test_judgment_contract.py`) |
| `events/configuration-change.v1.schema.json` | JSON Schema 2020-12 | 실험 실행기, intelligence | 설정 변경 기록 1줄(변경 시각·대상 서비스·종류·항목·이전/이후 값·버전·행위자). 생산: 실행별 `changes.jsonl`(실행기의 모든 SSM 변경), intelligence SSM 이력 정규화. 소비: intelligence `collect-changes`. 원인 여부 미기록. 시험: `experiments/tests/test_configuration_changes.py`, `intelligence/tests/test_change_tracking.py` |
| `events/change-ranking-export.v1.schema.json` | JSON Schema 2020-12 | intelligence | 변경 후보 순위 내보내기 JSONL 1줄(Incident 1건의 후보 변경 순위). 소비: evaluation `--change-rankings`. 생산자·소비자 시험 (`intelligence/tests/test_change_tracking.py`, `evaluation/tests/test_change_rankings.py`) |
| `events/investigation-export.v1.schema.json` | JSON Schema 2020-12 | intelligence | Investigation 내보내기 JSONL 1줄(a7 Incident 1건의 분석 실행: 상태, 원인 서비스·메커니즘, 인용 근거 ID, 조회 실패·누락 근거·미검증 가설, 분석 측 장애 주입 기록, lease 복구, 토큰·시간). 선택 필드 `knowledge_mode`·`knowledge_items`(Phase 6 운영 지식 주입, 필드 추가 = 같은 버전). 소비: evaluation `--investigations`. 생산자·소비자 시험 (`intelligence/tests/test_investigation_agent.py`·`test_knowledge.py`, `evaluation/tests/test_investigations.py`) |
| `events/knowledge-export.v1.schema.json` | JSON Schema 2020-12 | intelligence | 운영 지식 내보내기 JSONL 1줄(지식 버전 1건: 종류, 버전, 상태, 서명, 주장 서비스, 내용, 출처 Investigation별 확정 원인). 소비: evaluation `--knowledge-candidates`(검토 대역). 생산자·소비자 시험 (`intelligence/tests/test_knowledge.py`, `evaluation/tests/test_knowledge_review.py`) |
| `events/knowledge-review.v1.schema.json` | JSON Schema 2020-12 | evaluation(자동 검토)·담당자 | 지식 검토 결정 JSONL 1줄(승인·기각, 검토 버전, 사유). 소비: intelligence `knowledge review --decisions`. 대조 원본 미포함. 생산자·소비자 시험 (`evaluation/tests/test_knowledge_review.py`, `intelligence/tests/test_knowledge.py`) |
| `fixtures/iso8601-timestamps.json` | 시험 벡터 | 공통 | ISO-8601 시각 해석 규칙(`Z`, 나노초 절삭, 시간대 없는 값 = UTC). intelligence·evaluation·experiments 각 파서가 같은 벡터를 시험 |

- 계약 범위 밖: 외부 LLM 제공자 API(`target-system/external/llm-provider`). 외부 형식(OpenAI Chat Completions 호환 형태) 그대로 사용, llm-gateway가 내부 계약으로 변환
- 외부 LLM 제공자 응답 헤더 `X-Upstream-Model`: 실제 업스트림 모델 이름. llm-gateway가 이벤트 `response_model`에 기록, 헤더 부재 시 요청 별칭

## 공통 규칙

| 항목 | 규칙 |
|---|---|
| 경로 | `/v1/<복수 명사, kebab-case>`. 상태 전이는 하위 리소스 `POST` (`/capture`, `/release`, `/cancel`) |
| 생성 | `POST` → `201 Created` + `Location`. `Idempotency-Key` 필수, 같은 키·같은 본문 → 같은 결과, 같은 키·다른 본문 → 422 `IDEMPOTENCY_KEY_REUSED`, 첫 요청 처리 중 → 409 `IDEMPOTENCY_REQUEST_IN_PROGRESS` |
| 모델 필드 | HTTP 요청·응답 `model` = 모델 별칭(`aiops-chat-small`, OpenAI 호환 형태 유지). 실제 업스트림 모델 이름은 이벤트 `response_model` (`request_model` = 별칭) |
| 필드 | JSON `snake_case`, 시각 ISO-8601 UTC, 식별자 UUID 문자열 |
| 토큰 필드 | `input_tokens`, `output_tokens` (OTel GenAI 용어. 제공자 형식 토큰 필드는 llm-gateway에서 변환) |
| 상태 | `status` 필드 1개 + enum. 상태 이름은 형용사·과거분사, 진행 중은 `IN_PROGRESS`, boolean 상태 플래그 금지. enum 정의는 `common.yaml` 한 곳 |
| 오류 기록 | 상태가 아닌 별도 객체 `error`(`code`, `message`). 미완료 사유는 `incomplete_reason` |
| 표준 헤더 | `traceparent`, `baggage`(workspace_id), `Idempotency-Key`, `X-Request-Id` |

## 오류 응답

RFC 9457 Problem Details, `Content-Type: application/problem+json`. 스키마: `common.yaml#/components/schemas/ProblemDetail`.

| 멤버 | 구분 | 내용 |
|---|---|---|
| `type`, `title`, `status`, `detail`, `instance` | RFC 9457 표준 | `detail`에는 증상만 기재, 원인 추측 금지 |
| `code` | 확장 | UPPER_SNAKE(`^[A-Z][A-Z0-9_]+[A-Z0-9]$`), 63자 이하, 한 번 정한 코드 변경 금지 |
| `category` | 확장 | `POLICY_REJECTION`(400·404·409·422·429) 또는 `SYSTEM_FAILURE`(500·502·503·504) |
| `request_id`, `trace_id` | 확장 | 요청 추적용 |

- 하위 서비스 정책 거절(`QUOTA_EXCEEDED`): 그대로 전달
- 하위 서비스 시스템 장애: 호출한 쪽에서 `UPSTREAM_TIMEOUT`·`UPSTREAM_UNAVAILABLE`로 변환. 하위 서비스 이름은 응답 대신 span 속성 `server.service.name`에 기록

## 버전 관리

| 변경 | 호환성 | 처리 |
|---|---|---|
| 선택 필드·새 엔드포인트·새 오류 코드·새 enum 값 추가 | 하위 호환 | 같은 버전 유지, `info.version` minor 증가 |
| 필수 필드 추가, 필드 삭제·이름 변경·의미 변경 | 비호환 | HTTP: `/v2` 경로 신설, 기존 `/v1` 병행 유지 |
| 이벤트 필드 추가 | 하위 호환 | 같은 `.v<N>.schema.json` 수정 |
| 이벤트 필드 삭제·의미 변경 | 비호환 | `<event-name>.v<N+1>.schema.json` 신설, `schema_version` 증가, 소비자 전환 후 이전 버전 제거 |

- 소비자 측 주의: 새 enum 값 수신 가능성 전제 (모르는 값 처리 경로 필요)

## 이벤트 규칙

| 항목 | 규칙 |
|---|---|
| 이름 | 과거형 사건 `<명사><과거분사>` (`ModelUsageRecorded`). 비동기 명령은 명령형(`CaptureReservation`), 이벤트와 혼용 금지 |
| 공통 필드 | `event_id`(UUID), `event_type`, `schema_version`, `occurred_at`, `producer`, `payload` |
| 메시지 속성 | `traceparent` |
| 소비 | `event_id` 기준 멱등 처리(DB unique 제약), 순서 보장 가정 금지, 중복 전달 전제 |
| 전달 | SQS 큐 (`infra/README.md` 큐 목록) |

## 검증

```sh
uv run --with pyyaml python -c "import sys,yaml; [yaml.safe_load(open(f)) for f in sys.argv[1:]]" contracts/http/*.yaml
python3 -m json.tool contracts/events/model-usage-recorded.v1.schema.json >/dev/null
```

## 확장 절차

### 새 서비스 API

| 순서 | 작업 |
|---|---|
| 1 | `http/<service>.openapi.yaml` 작성: `openapi: 3.1.0`, 공통 요소는 `./common.yaml#/components/...` 참조 |
| 2 | 새 상태 enum은 `common.yaml` 상태 enum 구역에 소유 서비스 표시와 함께 추가 |
| 3 | 오류 응답은 `common.yaml#/components/responses/*` 재사용 |
| 4 | 이 문서 파일 표 갱신 → 구현 |

### 새 이벤트

| 순서 | 작업 |
|---|---|
| 1 | `events/<event-name>.v1.schema.json` 작성: JSON Schema 2020-12, 공통 필드 + `payload` |
| 2 | `event_type`·`schema_version`·`producer`는 `const` 지정 |
| 3 | 전달 큐 추가 시 `infra/aws/init/ready.d/01-aiops-target-resources.sh` `QUEUES` 갱신 |
| 4 | 이 문서 파일 표 갱신 → 발행·소비 구현 |

### 새 오류 코드

| 순서 | 작업 |
|---|---|
| 1 | `common.yaml` `ErrorCode` enum에 추가 (HTTP 상태 주석 포함), 카테고리 기준은 오류 응답 표 |
| 2 | 해당 엔드포인트 `description`에 발생 조건 기재 |
