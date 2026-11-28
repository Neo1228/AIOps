# intelligence — Incident Intelligence

장애 분석 시스템. Phase 1 범위: 기존 반복 이슈 분석 방식(A1·A2 지문, PostgreSQL 정확 일치 검색, 담당자 검토) 재구현. Phase 2 범위: trace·지표 근거의 원인 후보를 더한 a7 지문(규칙 기반, LLM 미사용).

| 항목 | 기준 |
| --- | --- |
| 패키지 구조 | `docs/guides/design-conventions.md` §9 |
| 도메인 용어 | `docs/PROJECT.md` §5 (Event, Alert, Incident, Evidence, Hypothesis, Investigation …) |
| 저장소·마이그레이션 | ADR-0013 (PostgreSQL `intelligence` DB, `V<번호>__<설명>.sql`) |
| 금지 | `evaluation/` 참조 (R4), 규칙으로 풀리는 판단의 LLM 위임 (R5) |

## 구조

| 패키지 | 역할 | 주요 타입 |
| --- | --- | --- |
| `ingestion` | 실행 산출물(`logs/*.log`, `load.jsonl`, `run.json`)에서 오류 Event 선택 | `Event`, `ObservationRun`, `IngestRun` |
| `evidence` | 오류 Event별 원인 후보와 근거(trace span 경로, 지표 신호) 수집 | `CollectEvidence`, `RootCauseCandidate`, `EventEvidence`, `TraceIndex`, `MetricTimeline` |
| `correlation` | 지문(A1·A2·코드 위치·A7), Incident와 상태, 반복 판정, JSONL 출력 | `FingerprintMethod`, `Incident`, `ClassifyEvents`, `Judgment`, `Decision` |
| `retrieval` | 과거 Incident 검색 전략 구현 (포트 `IncidentMatcher`는 `correlation/application/ports.py`) | `PostgresExactFingerprintIncidentMatcher` |
| `review` | 담당자 검토 기록과 소요 시간 | `RecordReview`, `Review` |
| `persistence` | DB 연결, 마이그레이션 실행기와 SQL 파일 | `schema_migrator` |

- 포트(Protocol): 기능마다 `<기능>/application/ports.py`
- 기능 간 의존: `ingestion ← evidence ← correlation ← retrieval`, `ingestion ← correlation`, `correlation ← review` (순환 금지, design-conventions §9)

## 명령

```bash
make intel ARGS="ingest --runs-dir experiments/runs --run-id <run_id> [<run_id> …]"
make intel ARGS="collect-evidence --runs-dir experiments/runs --run-id <run_id> [<run_id> …]"  # a7 선행, 실행별 교체
make intel ARGS="classify --method a2"            # a1 | a2 | a2-location | a7, --reset: 재판정
make intel ARGS="export --method a2 --out /tmp/judgments-a2.jsonl"
make intel ARGS="review list --method a2 --pending"
make intel ARGS="review decide <judgment_id>"     # 근거 표시 → outcome·reason 입력, 소요 시간 기록
```

- DB 주소: `INTELLIGENCE_DATABASE_URL` (기본 `postgresql://intelligence:intelligence@localhost:5432/intelligence`)
- 모든 명령은 시작 시 미적용 마이그레이션 적용
- 내보내기 형식: 공유 계약 `contracts/events/judgment-export.v1.schema.json`(한 줄 = 오류 Event 1건, `event_id`·`decision`·`repeat_of`·`processing_ms`·`llm_tokens` …). a7 줄만 선택 필드 `root_cause_candidate`·`evidence_ref` 추가
- `collect-evidence` 이후 Event 근거를 다시 수집하면 `classify --method a7 --reset`으로 재판정 (판정은 판정 시점 근거 요약을 `judgment.evidence`에 보관)

## 오류 Event 선택

| 원본 | 선택 조건 | service | category |
| --- | --- | --- | --- |
| 서비스 JSON 로그 | level WARN·ERROR 계열 또는 `error_code` 존재 | 컨테이너 이름(복제 번호 제거) | 오류 코드 목록(`contracts/http/common.yaml`) |
| 서비스 일반 텍스트 로그 | 선택 제외, `unparsed_log_lines` 집계 | — | — |
| `load.jsonl` | status ≥ 400 또는 `error_code` 존재 | `load-generator` | 4xx 정책 거절, 5xx 시스템 장애 |

## 반복 판정

| 조건 | 판정 | Incident |
| --- | --- | --- |
| 정책 거절 | IGNORED | 미생성 |
| a7: 원인 후보 부재 (Event 근거 NONE·미수집) | DEFERRED (판단 보류) | 미생성 |
| 같은 run의 진행 중 Incident와 같은 지문 | ATTACHED | 기존 Incident |
| 종료된 과거 Incident와 같은 지문 | REPEAT | 새 Incident + `repeat_of` |
| 그 밖 | NEW | 새 Incident |

- run 처리 순서: `run.json` 시작 시각 오름차순. run 처리 후 그 run의 Incident 전부 RESOLVED (run 경계 = 장애 종료 근사)
- 과거 검색: 같은 지문 방식·지문의 RESOLVED Incident 중 최근 종료 1건 (PostgreSQL 정확 일치, A3 최저 단계)

## 원인 후보 근거 (Phase 2, a7)

a7 지문 = a2 지문 + `root_cause=<서비스> <연산> <오류 유형>` (후보 없음: `root_cause=none` → DEFERRED). 원본: 실행 디렉터리의 `traces.jsonl.gz`(OTLP JSON), `metrics/snapshots.jsonl` + `metrics/*.prom(.gz)`. 서비스·시나리오 이름 하드코딩 없는 일반 규칙 (R4).

| 단계 | 규칙 | 상수 |
| --- | --- | --- |
| trace 연결 | 로그 Event의 `trace_id`. `load.jsonl` 기록(요청 ID가 로그·trace에 없음)은 시작 시각·상태 코드가 맞는 부모 없는 SERVER span. 모호·불일치는 사유 기록 | 허용 50 ms, 최근접 2개 차 5 ms 미만 = 모호 |
| 부모 복원 | 부모 span 누락(내보내기 누락) span은 시작 시각을 포함하는 가장 깊은 span 아래로 재연결 | — |
| trace 원인 후보 | 엣지 하위 가장 깊은 오류 span(status ERROR 또는 HTTP ≥ 500) → 지속 시간 대부분을 차지하는 자식으로 하강 → 자식 없는 CLIENT span이면 피호출 측 서비스 | 하강 기준 부모 지속 시간의 50% |
| 오류 유형 | `timeout`(408·504, timeout 문구·예외) → 예외 클래스 단순 이름 → `http_<code>` → `error`. 오류 span 없으면 `latency` | — |
| 지표 신호 | 연속 스냅샷 구간별 POOL_SATURATION(Hikari timeout 증가·대기 > 0) > CLIENT_TIMEOUT(`error_type`에 timeout) > SERVER_ERROR(5xx, `/actuator` 제외) > LATENCY_SHIFT(p95 ≥ max(기준 × 2, 기준 + 0.5 s)) | 기준 = 첫 구간, 지연 비교 최소 요청 3건 |
| 지표 연결 | Event 시각이 속한 구간 + 다음 구간 (완료 시 기록되는 timeout counter 지연) | — |
| 근거 부재 사유 | `trace_file_absent`, `event_without_trace_id`, `edge_span_unmatched`, `edge_span_ambiguous`, `trace_not_found`, `no_metric_signal` | — |

- 저장: `event_evidence`(V0004, Event 1건당 1행: 후보, trace_id, 엣지 → 후보 span 경로, 지표 신호, 부재 사유, 수집 시간)
- a7 처리 시간 = 판정 시간 + Event 근거 수집 시간(실행 원본 읽기 시간 균등 분배 포함)
- 임계값 설계·사례 확인은 학습 분리(train) 실행만 사용, 평가 분리(eval)는 최종 측정에만 사용

## Incident 상태

업무 상태(Incident)와 분석 실행 상태(Investigation, Phase 2 이후)는 별개 (PROJECT.md §5.1).

```mermaid
stateDiagram-v2
    [*] --> DETECTED
    DETECTED --> INVESTIGATING
    INVESTIGATING --> UNDER_REVIEW
    UNDER_REVIEW --> CONFIRMED
    CONFIRMED --> MITIGATED
    DETECTED --> RESOLVED
    INVESTIGATING --> RESOLVED
    UNDER_REVIEW --> RESOLVED
    CONFIRMED --> RESOLVED
    MITIGATED --> RESOLVED
    RESOLVED --> [*]
```

- Phase 1 사용 전이: DETECTED → RESOLVED (run 종료). 전이 이력은 `incident_status_history`

## 테스트

| 종류 | 명령 | 범위 |
| --- | --- | --- |
| 단위 | `make test-py` (`uv run pytest`) | 도메인 규칙, 유스케이스, CLI 구성 루트(`tests/test_cli.py`), 오류 코드 분류와 계약 대조. 테스트 대역 `tests/in_memory_{ingestion,correlation,review}.py`, 객체 생성 `tests/factories.py` |
| DB 통합 | `make test-integration` (`uv run pytest -m integration`) | PostgreSQL 어댑터, CLI 전체 흐름. 테스트마다 임시 스키마, DB 미연결 시 실패 |
