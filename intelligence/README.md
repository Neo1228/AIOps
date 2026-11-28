# intelligence — Incident Intelligence

장애 분석 시스템. Phase 1 범위: 기존 반복 이슈 분석 방식(A1·A2 지문, PostgreSQL 정확 일치 검색, 담당자 검토) 재구현.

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
| `correlation` | 지문(A1·A2·코드 위치), Incident와 상태, 반복 판정, JSONL 출력 | `FingerprintMethod`, `Incident`, `ClassifyEvents`, `Judgment`, `Decision` |
| `retrieval` | 과거 Incident 검색 전략 구현 (포트 `IncidentMatcher`는 `correlation/application/ports.py`) | `PostgresExactFingerprintIncidentMatcher` |
| `review` | 담당자 검토 기록과 소요 시간 | `RecordReview`, `Review` |
| `persistence` | DB 연결, 마이그레이션 실행기와 SQL 파일 | `schema_migrator` |

- 포트(Protocol): 기능마다 `<기능>/application/ports.py`
- 기능 간 의존: `ingestion ← correlation ← retrieval`, `correlation ← review` (순환 금지, design-conventions §9)

## 명령

```bash
make intel ARGS="ingest --runs-dir experiments/runs --run-id <run_id> [<run_id> …]"
make intel ARGS="classify --method a2"            # a1 | a2 | a2-location, --reset: 재판정
make intel ARGS="export --method a2 --out /tmp/judgements-a2.jsonl"
make intel ARGS="review list --method a2 --pending"
make intel ARGS="review decide <judgment_id>"     # 근거 표시 → outcome·reason 입력, 소요 시간 기록
```

- DB 주소: `INTELLIGENCE_DATABASE_URL` (기본 `postgresql://intelligence:intelligence@localhost:5432/intelligence`)
- 모든 명령은 시작 시 미적용 마이그레이션 적용
- 내보내기 형식: Phase 1 공유 계약(한 줄 = 오류 Event 1건, `event_id`·`decision`·`repeat_of`·`processing_ms`·`llm_tokens` …)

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
| 같은 run의 진행 중 Incident와 같은 지문 | ATTACHED | 기존 Incident |
| 종료된 과거 Incident와 같은 지문 | REPEAT | 새 Incident + `repeat_of` |
| 그 밖 | NEW | 새 Incident |

- run 처리 순서: `run.json` 시작 시각 오름차순. run 처리 후 그 run의 Incident 전부 RESOLVED (run 경계 = 장애 종료 근사)
- 과거 검색: 같은 지문 방식·지문의 RESOLVED Incident 중 최근 종료 1건 (PostgreSQL 정확 일치, A3 최저 단계)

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
