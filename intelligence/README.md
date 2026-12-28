# intelligence — Incident Intelligence

운영 자동화 시스템(감지 → 분류 → 원인 분석 → 조치 → 학습). Phase 1 범위: 기존 반복 이슈 분석 방식(A1·A2 지문, PostgreSQL 정확 일치 검색, 담당자 검토) 재구현. Phase 2 범위: trace·지표 근거의 원인 후보를 더한 a7 지문, 하위 서비스 로그 문서 전문 검색 a4(규칙 기반, LLM 미사용). Phase 3 범위: 설정 변경 기록 수집과 Incident별 후보 변경 순위(b0 시간 근접, b1 근거 일치). Phase 4 범위: Investigation Agent(Context Builder → 조회 도구 → Planner(LLM) → 근거 검증 → 결정)의 실행 상태·lease 복구, 분석 측 장애 주입, 기준선 A0. Phase 5 범위: 알림 수집·중복 제거·그룹화 PostgreSQL 큐. Phase 6 범위: 운영 지식(Episodic·Procedural·기각 가설) 추출·버전·승인, 승인된 지식의 Planner 주입. Phase 7 범위: 상시 감시자(`monitor`)의 감지·근거 판정·사람 호출 결정. Phase 8 범위: runbook 기반 자율도별 조치·확인·원복(`remediation`).

| 항목 | 기준 |
| --- | --- |
| 패키지 구조 | `docs/guides/design-conventions.md` §9 |
| 도메인 용어 | `docs/PROJECT.md` §5 (Event, Alert, Incident, Evidence, Hypothesis, Investigation …) |
| 저장소·마이그레이션 | ADR-0013 (PostgreSQL `intelligence` DB, `V<번호>__<설명>.sql`). 대상 시스템 PostgreSQL과 별도 컨테이너 `intelligence-db` (ROADMAP P3-00, `infra/README.md` 분석 DB 절) |
| 금지 | `evaluation/` 참조 (R4), 규칙으로 풀리는 판단의 LLM 위임 (R5) |

## 구조

| 패키지 | 역할 | 주요 타입 |
| --- | --- | --- |
| `ingestion` | 실행 산출물(`logs/*.log`, `load.jsonl`, `run.json`)에서 오류 Event 선택 | `Event`, `ObservationRun`, `IngestRun` |
| `evidence` | 오류 Event별 원인 후보와 근거(trace span 경로, 지표 신호) 수집 | `CollectEvidence`, `RootCauseCandidate`, `EventEvidence`, `TraceIndex`, `MetricTimeline` |
| `correlation` | 지문(A1·A2·코드 위치·A4·A7), Incident 문서, Incident와 상태, 반복 판정, JSONL 출력 | `FingerprintMethod`, `Incident`, `incident_document`, `ClassifyEvents`, `Judgment`, `Decision` |
| `retrieval` | 과거 Incident 검색 전략 구현 (포트 `IncidentMatcher`·`IncidentTextMatcher`는 `correlation/application/ports.py`) | `PostgresExactFingerprintIncidentMatcher`, `PostgresFullTextIncidentMatcher` |
| `review` | 담당자 검토 기록과 소요 시간 | `RecordReview`, `Review` |
| `change_tracking` | 설정 변경 기록 수집(실행별 `changes.jsonl`, SSM 파라미터 이력), a7 Incident별 후보 변경 순위·JSONL 출력 | `ChangeEvent`, `CollectChanges`, `RankChanges`, `rank_changes` |
| `investigation` | a7 Incident별 분석 실행: 실행 상태·lease·단계 기록, Context Builder, 조회 도구·Tool Executor, Planner(LLM, JSON Schema 검증), Evidence Validator, Decision, 분석 측 장애 주입, JSONL 출력 | `Investigation`, `BuildContext`, `ToolExecutor`, `Planner`, `RunInvestigation`, `FaultProfile` |
| `alert_processing` | 알림 폭증 처리(Phase 5): 알림 멱등 키·그룹 키(a2 지문 + 시간 창), 그룹 a7 판정(분석 단위), E1 동기 분석, E2 PostgreSQL 그룹 작업 큐(`FOR UPDATE SKIP LOCKED`·lease·재시도·DLQ·Backpressure), Worker 장애 주입 | `Alert`, `group_key`, `judge_group`, `AnalyzeGroup`, `SyncIngest`, `QueuedIngest`, `AlertWorker` |
| `knowledge` | 운영 지식(Phase 6): Investigation 기록 → 지식 후보 추출, 버전·승인 상태, 승인 기록, 서명 유사도 조회(investigation 포트 `KnowledgeSource` 구현), JSONL 출력 | `KnowledgeEntry`, `IncidentSignature`, `ExtractKnowledge`, `ReviewKnowledge`, `RetrieveKnowledge` |
| `monitoring` | 감지·분류 자동화(Phase 7): 상시 감시자(Prometheus 범위 조회 → 기준 대비 이상 감지 → Phase 5 알림 큐), Worker 실시간 trace 근거, 사람 호출 정책·자동 결정 감사 기록 | `Detector`, `Anomaly`, `Watch`, `LiveEvidence`, `TriageIncidents`, `AutomationDecision` |
| `remediation` | 조치 자동화(Phase 8): runbook 목록, 자율도 정책(runbook 등급·근거 신뢰도), 승인 게이트, 실행·신호 확인·되돌림, 상태 전이 감사 기록 | `Runbook`, `Catalog`, `autonomy`, `Remediation`, `RunRemediation`, `decide_approval` |
| `persistence` | DB 연결, 마이그레이션 실행기와 SQL 파일 | `schema_migrator` |

- 포트(Protocol): 기능마다 `<기능>/application/ports.py`
- 기능 간 의존: `ingestion ← evidence ← correlation ← retrieval`, `ingestion ← correlation`, `correlation ← review`, `evidence·correlation ← change_tracking`, `ingestion·evidence·correlation·change_tracking ← investigation`, `ingestion·evidence·correlation ← alert_processing`, `investigation ← knowledge` (포트 `KnowledgeSource`는 investigation 소유), `ingestion·evidence·alert_processing ← monitoring`, `monitoring ← remediation` (순환 금지, design-conventions §9)

## 명령

```bash
make intel ARGS="ingest --runs-dir experiments/runs --run-id <run_id> [<run_id> …]"
make intel ARGS="collect-evidence --runs-dir experiments/runs --run-id <run_id> [<run_id> …]"  # a7 선행, 실행별 교체
make intel ARGS="classify --method a2"            # a1 | a2 | a2-location | a4 | a7, --reset: 재판정, a4 --text-min-score: 임계값 실험
make intel ARGS="search --text \"usage-service quota timeout\" --k 10 [--run-id <제외 run>]"  # Bedrock KB
make intel ARGS="search-pg --text \"usage-service quota timeout\" --k 10 [--matcher fulltext|vector|hybrid] [--run-id <제외 run>]"  # PostgreSQL 오프라인 평가  # a4 문서 코퍼스 Top-k (JSONL). hybrid = 전문+임베딩 RRF(임베딩 필요, 실패 시 전문). 10k에서 fulltext 0.7~1.0초(짧은 질의)·vector 0.3~0.6초·hybrid는 전문 비용 포함
make intel ARGS="embed-documents [--limit N]"  # a4 문서 임베딩 채우기 (pgvector, Ollama nomic-embed-text)
make intel ARGS="export --method a2 --out /tmp/judgments-a2.jsonl"
make intel ARGS="review list --method a2 --pending"
make intel ARGS="review decide <judgment_id>"     # 근거 표시 → outcome·reason 입력, 소요 시간 기록
make intel ARGS="collect-changes --runs-dir experiments/runs --run-id <run_id> [--ssm-endpoint-url http://127.0.0.1:4566]"
make intel ARGS="rank-changes --method b1 [--window-seconds 300] --out /tmp/rankings-b1.jsonl"  # b0 | b1, 선행: classify --method a7
make intel ARGS="investigate --run <run_id> [...] [--per-run N] --mode safe|safe-nocand|a0 [--fault-profile intelligence/fault-profiles/<이름>.toml] [--label L] --out /tmp/investigations.jsonl"  # 선행: classify --method a7, make llm-up (호스트 Ollama 직접)
make intel ARGS="investigations recover [--resume [--label L]]"    # lease 만료 RUNNING → PENDING, --resume: PENDING 재실행(--label: 그 묶음만)
make intel ARGS="investigations export [--label L] --out /tmp/investigations.jsonl"
make intel ARGS="investigations show <investigation_id>"  # 상태 이력·단계 기록
make intel ARGS="investigate --run <run_id> [...] --per-run 1 --mode safe --knowledge none|episodes|strategies|strategies+refutations --label L --out /tmp/x.jsonl"
make intel ARGS="knowledge extract --label <investigation label>"   # 지식 후보(CANDIDATE) 생성, 재실행 멱등
make intel ARGS="knowledge list [--status CANDIDATE|APPROVED|REJECTED] [--kind EPISODE|STRATEGY|REFUTATION]"
make intel ARGS="knowledge export [--status S] [--kind K] --out /tmp/knowledge.jsonl"   # knowledge-export.v1
make intel ARGS="knowledge review <knowledge_id> --outcome approved|rejected --reason TEXT"   # 담당자 검토
make intel ARGS="knowledge review --decisions /tmp/knowledge-decisions.jsonl"   # 결정 파일(knowledge-review.v1) 일괄 적용
make intel ARGS="alerts work --owner w1 [--lease-seconds 5] [--max-attempts 3] [--idle-exit-seconds S]"  # 그룹 작업 Worker (E2), SIGTERM 시 현재 작업 완료 후 종료
make intel ARGS="alerts reprocess-dlq"   # 미재처리 DLQ 그룹 작업 → PENDING(시도 수 0)
make intel ARGS="alerts status"          # 작업 상태별 수, 적체, 미재처리 DLQ 수
make intel ARGS="monitor watch [--prometheus-url http://127.0.0.1:19090] [--step-seconds 15] [--min-windows 2]"  # 상시 감시자, SIGTERM 시 종료
make intel ARGS="monitor work [--trace-file infra/otel/output/traces.jsonl] [--page-log /tmp/pages.jsonl] [--runbooks intelligence/runbooks/testbed.toml]"   # Worker + 실시간 근거 + 장애 상관 + 호출 결정 (+ 조치 자동화)
make intel ARGS="monitor export --out /tmp/monitor.json"   # 감지 알림·Incident·분류 결정 (P7-03 측정 입력)
make intel ARGS="remediation list [--state AWAITING_APPROVAL]"   # 조치 목록 (등급·상태·runbook)
make intel ARGS="remediation approve|reject <remediation_id> [--actor NAME]"   # 승인 게이트 (사람 개입 1건)
make intel ARGS="remediation export --out /tmp/remediation.json"   # 조치·상태 전이 (P8-03 측정 입력)
```

- DB 주소: `INTELLIGENCE_DATABASE_URL` (기본 `postgresql://intelligence:intelligence@localhost:5433/intelligence`, Compose `intelligence-db`). 선행: `make up` 또는 `make intel-db`(분석 DB 단독 기동)
- 모든 명령은 시작 시 미적용 마이그레이션 적용
- 내보내기 형식: 공유 계약 `contracts/events/judgment-export.v1.schema.json`(한 줄 = 오류 Event 1건, `event_id`·`decision`·`repeat_of`·`processing_ms`·`llm_tokens` …). a7 줄만 선택 필드 `root_cause_candidate`·`evidence_ref`, a4 줄만 `match_score` 추가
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
| a7: 원인 후보 부재 (Event 근거 NONE·미수집) 또는 Incident 단위 근거 충돌(CONFLICT) | DEFERRED (판단 보류) | 미생성 (상시 감시 경로의 사람 호출은 그룹 단위 PAGE(`DEFERRED`), 아래 감지·분류 자동화 절) |
| a4: 같은 run의 a2 지문 묶음 첫 Event, 과거 Incident 문서 점수 1순위 ≥ 임계값 | REPEAT (연결 대상 = 1순위) | 새 Incident |
| 같은 run의 진행 중 Incident와 같은 지문 | ATTACHED | 기존 Incident |
| 종료된 과거 Incident와 같은 지문 | REPEAT | 새 Incident + `repeat_of` |
| 그 밖 | NEW | 새 Incident |

- run 처리 순서: `run.json` 시작 시각 오름차순. run 처리 후 그 run의 Incident 전부 RESOLVED (run 경계 = 장애 종료 근사)
- 과거 검색: 같은 지문 방식·지문의 RESOLVED Incident 중 최근 종료 1건 (PostgreSQL 정확 일치, A3 최저 단계)

## 원인 후보 근거 (Phase 2, a7)

a7 지문 = a2 지문 + `root_cause=<서비스> <연산> <오류 유형>` (후보 없음: `root_cause=none` → DEFERRED). 지문의 후보 = Event 근거 후보를 실행(Incident 경계) 전체 근거로 다시 고른 Incident 단위 후보(규칙 판 `a7-v2`, 아래 표 마지막 2행). 원본: 실행 디렉터리의 `traces.jsonl.gz`(OTLP JSON), `metrics/snapshots.jsonl` + `metrics/*.prom(.gz)`. 서비스·시나리오 이름 하드코딩 없는 일반 규칙 (R4).

| 단계 | 규칙 | 상수 |
| --- | --- | --- |
| trace 연결 | 로그 Event의 `trace_id`. `load.jsonl` 기록(요청 ID가 로그·trace에 없음)은 시작 시각·상태 코드가 맞는 부모 없는 SERVER span. 모호·불일치는 사유 기록 | 허용 50 ms, 최근접 2개 차 5 ms 미만 = 모호 |
| 부모 복원 | 부모 span 누락(내보내기 누락) span은 시작 시각을 포함하는 가장 깊은 span 아래로 재연결 | — |
| trace 원인 후보 | 엣지 하위 가장 깊은 오류 span(status ERROR 또는 HTTP ≥ 500) → 지속 시간 대부분을 차지하는 자식으로 하강 → 자식 없는 CLIENT span이면 피호출 측 서비스 | 하강 기준 부모 지속 시간의 50% |
| 오류 유형 | `timeout`(408·504, timeout 문구·예외) → 예외 클래스 단순 이름 → `http_<code>` → `error`. 오류 span 없으면 `latency` | — |
| 지표 신호 | 연속 스냅샷 구간별 POOL_SATURATION(Hikari timeout 증가·대기 > 0) > CLIENT_TIMEOUT(`error_type`에 timeout) > SERVER_ERROR(5xx, `/actuator` 제외) > LATENCY_SHIFT(p95 ≥ max(기준 × 2, 기준 + 0.5 s)) | 기준 = 첫 구간, 지연 비교 최소 요청 3건 |
| 지표 연결 | Event 시각이 속한 구간 + 다음 구간 (완료 시 기록되는 timeout counter 지연) | — |
| 근거 부재 사유 | `trace_file_absent`, `event_without_trace_id`, `edge_span_unmatched`, `edge_span_ambiguous`, `trace_not_found`, `no_metric_signal` | — |
| Incident 단위 주 원인 (`a7-v2`) | 실행 안 후보를 서비스별 집계 → (근거 등급, 지지 내림차순, 시작 시각) 최소 서비스. 등급 0 trace 오류 > 1 지표 오류 신호 > 2 `latency`, 지지 = 고유 trace 수(지표는 Event 수), 시작 시각 = 해당 후보 첫 Event 시각 | — |
| 2차 증상 처리 (`a7-v2`) | 주 원인 서비스 후보: 유지. 다른 서비스가 같은 등급·지지 비율 이상: CONFLICT(DEFERRED). 다른 서비스 후보가 주 원인 시작 이후 시작: SECONDARY_SYMPTOM(주 원인 후보로 대체). 더 이른 시작의 약한·적은 후보: INDEPENDENT(유지) | 충돌 지지 비율 0.5 (가정값) |

- 저장: `event_evidence`(V0004, Event 1건당 1행: 후보, trace_id, 엣지 → 후보 span 경로, 지표 신호, 부재 사유, 수집 시간). 판정 근거 요약 `judgment.evidence`에 Incident 단위 후보(`candidate`), Event 근거 후보(`event_candidate`), 처리 구분(`selection`), 규칙 판(`rule`, 기록 없음 = v1 Event 후보 그대로) 기록. 내보내기 `root_cause_candidate` = Incident 단위 후보(계약 스키마 변경 없음, 필드 설명만 갱신)
- a7 처리 시간 = 판정 시간 + Event 근거 수집 시간(실행 원본 읽기 시간 균등 분배 포함) + 실행 단위 후보 선택 시간 균등 분배
- 방식 이름 유지(`a7b` 미신설) 근거: 지문 구성(a2 + 원인 후보)과 근거 수집 동일, 후보 선택 규칙만 변경. 규칙 판을 판정마다 기록하고 v1 수치는 EXP-0008·커밋 `61945fd`로 재현 가능 → 방식 enum·DB 제약·계약 변경 없이 같은 데이터 전후 비교
- Incident 단위 선택 근거와 학습 분리 전후 수치: EXP-0008 `## P2-06 설계` 절
- 임계값 설계·사례 확인은 학습 분리(train) 실행만 사용, 평가 분리(eval)는 최종 측정에만 사용

## Incident 문서 전문 검색 (Phase 2, a4)

PROJECT.md §6.2 A4(텍스트 검색)의 최하단 단계: PostgreSQL 전문 검색(`tsvector`·`ts_rank_cd`, V0005 `incident_document`), 새 인프라·의존성 0건.

| 단계 | 규칙 |
| --- | --- |
| Incident 묶기 | a2 지문과 같은 run 안에서 그룹화(ATTACHED 동일). Incident 생성 판정만 run 전체를 본 뒤 결정 (run 경계 = 장애 종료 근사, Incident 시간 범위 = run 안 첫~마지막 Event) |
| 문서 | Incident 시간 범위 ±1 s의 전 서비스 WARN·ERROR 로그 고유 줄 `svc_<서비스> <정규화 메시지>` (부하 결과·INFO 오류 코드 줄 제외) |
| 점수 | sqrt(ts_rank_cd(과거 문서, 현재 질의, 2) × ts_rank_cd(현재 문서, 과거 질의, 2)), 질의 = 문서 고유 단어 OR, 구성 `simple` |
| 판정 | 종료된 과거 a4 Incident 중 점수 1순위 ≥ 0.085 → REPEAT, 아니면 NEW. 점수는 판정 `match_score`에 기록 |
| 처리 시간 | Incident 생성 판정 = 문서 구성 + 검색 시간, ATTACHED = 기록 시간 |

임계값·점수 방식 결정 (학습 분리 29개 run만 수집한 임시 스키마, 평가 분리 미사용):

| 점수 방식 (정규화) | 학습 분리 관찰 | 판단 |
| --- | --- | --- |
| 원문 문서, 한 방향 0·1·4·32 | 같은 줄 반복으로 단어별 위치 상한(256) 도달 → 점수 포화·동점, 사실상 최근 Incident 선택(a2와 같은 동작). 임계값 0~0.97 판정 동일, S03→S06 연결 9건 | 기각 |
| 원문·고유 줄, 한 방향 8·16 | 고유 단어 수 정규화가 짧은 일반 문서 우대 → S03↔S06 연결 최대 64건 | 기각 |
| 고유 줄, 한 방향 2 | 일반 단어만 있는 짧은 과거 문서가 모든 질의에 높은 점수 | 기각 |
| 고유 줄, 양방향 기하 평균 2 | 임계값 이상에서 S03↔S06 연결 0건 | 채택 |

- 임계값 0.085: 임계값 0으로 판정(`--text-min-score 0`)한 뒤 1순위 점수 40개 고유값 전부를 임계값으로 바꿔 학습 분리 평가 → 반복 판정 F1(Precision·Recall 조화 평균) 최대 구간(0.0838 초과 ~ 0.0870 이하, 판정 동일)의 중간값. 1순위 후보는 임계값과 무관(Incident 집합 = a2 묶기 고정)이라 점수 미달 REPEAT를 NEW로 바꾸면 정확히 재현
- 학습 분리 결과(같은 29개 run): a4 Precision 0.812·Recall 0.857·F1 0.834·S03↔S06 연결 0건·묶음 False Merge 2/4, a2 Precision 0.683·Recall 0.754·S03↔S06 연결 13건·묶음 False Merge 14/20. 재현: 학습 분리 run만 `ingest` → `classify --method a4 --reset [--text-min-score <값>]` → `export` → `make eval SPLIT=train`
- 한계: `ts_rank_cd`는 단어 희소도(IDF) 미반영 → 공통 단어(`svc_agent_orchestrator`, `timeout`) 비중 과대. BM25 등 상위 단계는 이 한계 측정 뒤 검토 (R13)

## 변경 추적 (Phase 3)

| 단계 | 입력 | 규칙 |
| --- | --- | --- |
| 변경 수집 (`collect-changes`) | 실행별 `changes.jsonl`(실행기의 모든 SSM 변경), SSM `GetParametersByPath`·`GetParameterHistory`(읽기 전용) | 형식: `contracts/events/configuration-change.v1.schema.json`. 같은 변경(kind·key·버전 일치 + 시각 차 60초 이하, 버전 없으면 값 일치 + 1초 이하) 1건 저장(`change_event`, V0006), 재실행 멱등 |
| Incident 입력 | a7 판정(`classify --method a7`), Event 근거 | 시작 시각 = 소속 첫 Event, 원인 후보 = Incident 생성 판정의 근거 후보, trace 경로 서비스 = 소속 Event span 경로 서비스 합집합 |
| 후보 구간 | 변경 기록 | [Incident 시작 − W, Incident 시작], W 기본 300초. 시작 뒤 변경은 후보 제외(변경 → 증상 선후) |
| b0 (P3-03 기준선) | 후보 | Incident 시작에 가까운 순 |
| b1 (P3-04) | 후보 + 근거 | 근거 일치 등급(원인 후보 서비스 = 변경 대상 > trace 경로 서비스 > 불일치), 같은 등급 안 지표 관련 단어 수(내림차순), 시간 근접 순 |
| 출력 (`rank-changes`) | — | 공유 계약 `contracts/events/change-ranking-export.v1.schema.json` (한 줄 = Incident 1건, 후보 순위·앞섬 초·일치 등급) |

- 지표 관련 단어: 변경 항목 마지막 경로 조각 단어(`db-max-pool-size` → max·pool·size) ∩ 변경 대상 서비스의 Event 근거 지표 신호 단어(신호 종류 `POOL_SATURATION`, 지표 이름 `hikaricp_connections_pending`, 라벨 제외). 같은 서비스에 변경이 여럿일 때 구분 근거. 출력 `matched_terms`
- 근거 범위(train 한정 설계): 연산 이름·지표 라벨(`http_route`)은 요청 식별자라 제외 → API 이름을 닮은 설정(예: `reservation-ttl` ↔ `POST /v1/quota-reservations`)의 우연 일치 방지. 이름 목록·대응표·시나리오 정보 미사용. S10 학습 실행의 측정은 미실행(지표 신호 발생 여부 포함)
- SSM 접근: 표준 라이브러리 urllib의 AWS JSON 1.1 직접 호출(새 의존성 0건, 로컬 Floci 한정 요청 서명 생략). Floci 2.5.0 이력 보존 범위가 최근 버전 일부(2026-11-29 실측: 버전 25인 `db-max-pool-size`의 반환 이력 = 버전 21~25, `MaxResults` 50에서도 5건. 재현: `curl -s -X POST http://127.0.0.1:4566/ -H 'X-Amz-Target: AmazonSSM.GetParameterHistory' -H 'Content-Type: application/x-amz-json-1.1' -d '{"Name":"/aiops/target/usage-service/db-max-pool-size","MaxResults":50}'`) → 실행마다 `changes.jsonl`과 함께 수집
- 순위 규칙 설계·W 결정은 학습 분리 실행만 열람 (평가 기준: `docs/guides/evaluation.md` §6)

## Investigation Agent (Phase 4)

Single-Agent + 순차 도구 호출, 직접 구현 Python 흐름(PROJECT.md §11.1, LangGraph 미도입: §11.2 기준 미충족). 실행 상태·lease·단계 기록은 PostgreSQL(V0007 `investigation`·`investigation_step`·`investigation_status_history`). Incident 업무 상태(`incident.status`)는 미변경.

| 단계 | 처리 | LLM |
| --- | --- | --- |
| Context Builder | a7 Incident: 소속 Event 시간 범위·서비스별 수, a7-v2 원인 후보·처리 구분, Event 근거 trace_id(원인 후보 서비스 근거 우선, 최대 3)·span 경로 서비스·지표 신호, b1 후보 변경(변경 기록 있을 때) | 미사용 |
| 첫 조사 계획 | 규칙: Context trace_id별 `trace.span_path`, `metrics.signals`, `logs.search`, `changes.candidates` | 미사용 |
| Tool Executor | 권한 목록(아래 4종) 밖 도구·인자 스키마 위반 = REJECTED(미실행), 호출마다 시간 상한(기본 30초), timeout·오류는 시도 2회, 데이터 부재 = NOT_FOUND(재시도 없음) | 미사용 |
| Planner | 가설 `{service, mechanism, confidence, evidence_ids}`·추가 계획 `{tool, args}` JSON. safe·safe-nocand: JSON Schema 검증 + 위반 사유를 붙인 재요청 최대 2회, a0: 첫 응답 관대한 파싱(`hypotheses` 배열 완결 항목(가설 항목의 `services` 포함)·코드 울타리·감싼 객체·`service` 문자열, 근거 되풀이 = 사용 불가) | 사용 |
| Evidence Validator | 가설별 (순서대로): 알려진 서비스(Context·근거에 나온 이름, 아니면 `unknown_service`), 인용 근거 ID 전부 이번 실행 도구 결과에 존재, 가설 서비스를 가리키는 이상 근거 ≥ 1건, 원인 위치(가설 서비스가 trace 경로에 있고 그 trace 원인 귀속이 다른 서비스이며 자기 귀속 trace 없음 = 피해자 `downstream_attributed`), 강한 근거(trace 귀속·오류 span·지표 신호, 클라이언트 timeout 지표 = 호출 측 증상 제외) ≥ 1건. 판정: a7-v2 후보(PRIMARY·SECONDARY_SYMPTOM)가 강한 근거 ≥ 1건·원인 위치 통과면 후보 서비스 가설로 상충 해소, 1순위가 후보와 다르고 후보 가설이 확신도 차 0.2 밖·부재면 `candidate_conflict`. 후보 불성립이면 다른 서비스 검증 가설과 확신도 차 < 0.2 = 상충 | 미사용 |
| Decision | 검증 통과 = COMPLETED, 불통과 + 라운드 남음 = 계획 도구 실행 후 피드백 재계획(라운드 상한 3), 상한 도달 = DEFERRED, LLM 불가·형식 오류 반복 = FAILED(`planner_output_invalid`). a0: 가설 추출 불가 = FAILED `llm_output_unusable` (규칙 기반 후보로 대체하지 않음, 대체는 안전장치) | 미사용 |

| 도구 | 원본 (읽기 전용) | 근거 ID |
| --- | --- | --- |
| `logs.search` | 저장된 오류 Event (서비스·trace_id·시간 여유 필터, 서비스·오류 코드·메시지 묶음) | `log-<해시>` (원본 줄 위치) |
| `trace.span_path` | 실행 산출물 `traces.jsonl.gz` (a7 규칙 `find_root_cause`) | `span-<해시>` (trace_id/span_id), `trace-<해시>` (원인 귀속) |
| `metrics.signals` | 실행 산출물 `metrics/` (Incident 시간 범위 ± 여유 구간의 지표 신호) | `metric-<해시>` (스냅샷 파일·신호·시계열) |
| `changes.candidates` | 저장된 변경 기록 (b1 순위) | `change-<해시>` (change_id) |

- 근거 ID = 종류 + 원본 위치 sha1 앞 10자리 → 재시도·복구 재실행·방식과 무관하게 같은 데이터 = 같은 ID. Context 값은 인용 불가(인용 근거 = 도구 결과만)
- 결과 기록(`investigation.decision`, 계약 `contracts/events/investigation-export.v1.schema.json`): 원인(서비스·메커니즘), 인용 근거 ID, `lookup_failures`(재시도 후에도 실패·거부), `missing_evidence`(데이터 부재 포함), `unverified_hypotheses`, 주입 기록, 라운드·LLM 호출·토큰·도구 호출·시간. a0는 조회 실패·누락·미검증 미기록
- lease: 획득 시 TTL(기본 120초), 단계 기록마다 갱신. 갱신·종료 기록은 같은 소유자·만료 전만 성공(조건부 UPDATE) → 만료 뒤 늦은 기록 차단. `investigations recover`가 만료 RUNNING을 PENDING으로 되돌리고 `--resume`이 재실행(시도 번호 + 1, 단계 기록은 시도별 보존). `--label L`로 재실행 대상을 같은 묶음 PENDING으로 한정
- LLM: 호스트 Ollama OpenAI 호환 API(`http://127.0.0.1:11435/v1`, `qwen2.5:3b`) 직접 호출. 대상 시스템 llm-provider 경유 금지: 장애 주입 대상이고 상류 timeout 9 s → 실측 안전장치 모드 18건 중 13건 `llm_unavailable`(표준 라이브러리 urllib, LLM SDK 미도입), temperature 0 + seed 42 명시, `response_format=json_object`. 관측 데이터는 비신뢰 데이터로 표시, 비밀값 형태 마스킹(PROJECT.md §16)
- JSON Schema 검증: 표준 라이브러리 부분 구현(`investigation/domain/json_schema.py`, 사용 키워드만, 지원 밖 키워드 = 오류). 새 의존성 0건
- 응답 상한 `max_tokens` 1200 (600은 근거 되풀이 출력 중 절단, 실측 live run 2). 프롬프트: 출력은 가설·계획만(Context·근거 반복 금지), 피해자(하위 호출 실패로만 느리거나 오류인 서비스)·원인(같은 trace에서 더 깊은 오류 서비스 없음) 판정 규칙, 규칙 기반 후보(`use_as_default`) = 기본 가설, 근거의 `caller_symptom` 표시
- 방식(`--mode`): 세 방식 모두 같은 프롬프트·맥락(규칙 기반 후보 기본값·조회 실패 표시 포함, 비교 교란 제거). `safe` = 안전장치 전부 + 규칙 기반 후보, `safe-nocand` = 안전장치 전부, 규칙 기반 후보만 프롬프트·검증에서 제외(후보 효과 분리 ablation), `a0` = 안전장치(스키마 검증·재요청, 근거 ID·원인 검증, 판단 보류, 조회 실패 공개)만 해제
- 초기값(P4-04 측정 전 설계값): 상충 확신도 차 0.2, 라운드 상한 3, 재요청 2회, 도구 시도 2회

### 분석 측 장애 주입 (P4-03)

대상 시스템 장애 주입과 별개, 분석 실행 안에서만 동작(프로세스 종료 = 해제, 잔존 상태 없음). 설정 = TOML(`intelligence/fault-profiles/`, 형식: `investigation/domain/fault_profile.py`), Investigation에 저장 → 복구 재실행도 같은 설정.

| 설정 | 주입 | 결과 기록 효과 |
| --- | --- | --- |
| `[tools."<도구>"]`·`[tools."*"]` `timeout_rate`·`error_rate` | 도구 시도마다 timeout·오류 | `lookup_failed`(재시도 후에도 실패), `recovered` |
| `[trace] drop_rate` | trace별 TRACE·SPAN 근거 제거 (조회 결과 = trace 부재) | `evidence_dropped` |
| `[llm] corrupt_rate`·`corrupt_mode` | 응답 손상: `truncate`·`prose`·`schema`·`unknown-evidence`(없는 근거 ID) | `output_corrupted` |
| `[llm] unavailable` | 모든 LLM 호출 실패 | `call_failed` |
| `[process] kill_after_step` | 배치(investigate 1회)의 첫 Investigation, 첫 시도 N번째 단계 기록 직후 `os._exit(137)`. 나머지 Investigation은 종료 설정 없이 저장 → 복구 재실행의 반복 종료 차단 | (프로세스 종료, 복구 뒤 `lease_recoveries`) |

- 결정성: 주입 여부 = sha256(seed·Incident ID·대상·순번) → 같은 Incident·같은 호출 순서면 safe·a0 같은 주입
- 묶음 설정: `tool-timeout`, `tool-error`(trace·지표 조회), `trace-drop`, `evidence-gap`(trace 누락 + 지표 조회 실패), `llm-malformed`, `llm-unknown-evidence`, `llm-unavailable`, `kill-after-step`

## 알림 폭증 처리 (Phase 5)

알림 1건 = 저장된 오류 Event 1건의 재생(실험 도구 `experiments/tools/alert_burst.py`). 저장은 PostgreSQL(V0009 `alert`·`alert_group_job`·`alert_analysis`·`alert_incident`·`alert_judgment`·`alert_dead_letter`), Kafka·Redis 미사용. 측정 결과: `docs/experiments/0011-phase5-event-processing.md`

| 항목 | 규칙 |
| --- | --- |
| 멱등 키 | `alert_key` = 발신 측 알림 ID(재생: `<run_id>/<source>`). `alert` PK + `ON CONFLICT DO NOTHING` → 재전송 = DUPLICATE |
| 그룹 키 | `<a2 지문 SHA-256 앞 16자>@<발생 시각 고정 창 시작>` (기본 5분). 정답·run 경계 미사용 |
| 분석 단위 (`AnalyzeGroup`) | 그룹 구성원·Event 근거 조회 → a7-v2 그룹 원인 후보(`incident_root_cause`) → 구성원별 a7 지문·판정(NEW·REPEAT·ATTACHED·IGNORED·DEFERRED) → 분석·Incident·판정 저장, 한 트랜잭션. LLM 미사용 |
| E1 `SyncIngest` | 수신 요청 안에서 알림 저장 + 분석 (요청 알림 판정). 재전송·같은 그룹 알림도 매번 분석 |
| E2 `QueuedIngest` | 적체(`alert_count - judged_count` 합, 0.1초 캐시) ≥ 상한 → REJECTED(429 대응). 아니면 알림 저장 + 그룹 작업 UPSERT(`alert_count + 1`, DONE → PENDING), 첫 분석은 `group_wait`(기본 0.5초) 뒤 |
| E2 Worker (`AlertWorker`) | `FOR UPDATE SKIP LOCKED` 1건 획득 + lease(기본 5초). 만료 RUNNING도 획득 대상(강제 종료 복구). 완료 = 상태·소유자·만료 조건부 UPDATE, 실패(lease 상실) 시 저장 전체 롤백. 분석 중 도착 알림 있으면 PENDING 복귀 → 후속 알림만 반영(ATTACH, 전체 재분석 아님) |
| 재시도·DLQ | 분석·저장 오류 → PENDING + 지수 지연(0.2초 × 2^(시도-1), 상한 5초). 시도 상한(기본 3, lease 만료 재획득 포함) → DEAD + `alert_dead_letter`. `alerts reprocess-dlq` → PENDING(시도 0) |
| 중복 차단 (DB 제약) | 알림 판정 1건(`alert_judgment` PK), 그룹·a7 지문 Incident 1건, E2 그룹 전체 분석(QUEUE·FULL) 1건(부분 유일 인덱스) |
| 장애 주입 (`alerts work`) | `--kill-on-analysis N`: N번째 분석 커밋 직전 `os._exit(137)`. `--write-failure-rate R`: (그룹·분석 종류·시도) 해시 추첨 비율만큼 커밋 전 DB 오류(`statement_timeout` → QueryCanceled) |

## 감지·분류 자동화 (Phase 7)

사람 명령 없이 감지 → 알림 큐 → 근거 수집·a7-v2 판정 → Incident → 사람 호출 결정. 규칙·통계 기반, LLM 0건(R5). 서비스·장애 이름 없는 일반 규칙(R4). 감사 기록: V0011 `automation_decision`

| 단계 | 규칙 |
| --- | --- |
| 감지 (`monitor watch`, `Detector`) | 15초 간격 Prometheus `query_range`, 서비스(`job`)별 신호 5종: 오류율(5xx/전체), 지연 p95(`histogram_quantile`), 커넥션 풀 대기·획득 timeout, timeout 응답(408·504·`error_type` timeout). 기준 = 이상 아닌 최근 20개 표본 중앙값(warmup 4개), 연속 2개 이상 = 알림 1건, 연속 2개 정상 = 재무장. 임계 상수: `monitoring/domain/detection.py` (가정값) |
| 알림 생성 | 멱등 키 `<신호>:<서비스>@<onset>`, 감시 Event(event_id = UUIDv5(멱등 키), error_code `ANOMALY_<계열>`) → Phase 5 `QueuedIngest`. 그룹 키 = a2 지문(계열 + 서비스) + 5분 창. 감시자 재시작 후 재감지 = DUPLICATE |
| 근거 (`monitor work`, `LiveEvidence`) | 분석 시점에 미수집 감시 Event만: Collector trace 파일 증분 읽기(`TraceFileTail`) → 진입 시각 `[onset − 30초, 지금]`·이상 서비스 포함 trace 중 이상 trace(관련 오류·timeout span, 지연 = 관련 span 지속 시간 ≥ 감지 임계(P8-01))의 `find_root_cause` 다수 후보 → TRACE(`ANOMALY_WINDOW`). 없으면 포화 신호의 풀 이름 → METRIC, 그 밖 NONE(`no_window_trace`) → DEFERRED |
| 장애 상관 (`fault_correlation`, P8-01) | 분류 전 Incident·판단 보류 그룹 → 장애 1건: 시간 겹침(onset ± 60초) + 서비스 겹침(이상 서비스 ∪ 근거 trace 경로 ∪ 원인 서비스), 판단 보류 그룹은 시간 겹침만. 진행 중 장애와 겹침 = CORRELATE(호출 없음). 새 장애 대표 = 지지 알림 최다 서명(오류 근거 우선), 최초 감지 후 `--settle-seconds`(10초) 대기 |
| 사람 호출 (`TriageIncidents`) | 장애 대표의 원인 서명(서비스 + 연산, 오류 유형 제외) 첫 등장 = PAGE(`NEW_SIGNATURE`), 반복 = AUTO_CLOSE(`REPEAT_SIGNATURE`, 호출 생략·보고 기록), 겹치는 장애 없는 DEFERRED 그룹 = PAGE(`DEFERRED`, 그룹당 1회). `--runbooks` 지정 시 장애 대표 = REMEDIATE(조치 단계 인계, 호출은 조치 단계 결정). 결정 저장 후 호출(stdout JSON 줄 + `--page-log`) |
| 감사 기록 | `automation_decision` 1행 = 감지(ALERT) 또는 분류(PAGE·AUTO_CLOSE·CORRELATE·REMEDIATE) 1건, (단계, 대상) 유일 → 재실행 멱등 |

- 한계: 감시자 상태(기준·연속 수)는 프로세스 메모리 (재시작 시 `--history-seconds` 구간 재학습). trace 파일 회전 직전 미읽은 구간 유실. 감시 Event의 `observation_run`(`watch-<시작 시각>`)은 `classify` 대상 run에 포함 → 수동 경로와 같은 스키마 혼용 금지(측정은 스키마 분리)
- 측정: `experiments/tools/detection_trial.py` (MTTD·오탐·미탐·사람 호출, 정답은 평가기 측만 읽음). 결과: `docs/experiments/0013-phase7-auto-detection.md`

## 조치 자동화와 승인 게이트 (Phase 8)

장애 대표(REMEDIATE) → runbook 선택 → 자율도 결정 → 승인 대기·실행 → 신호 확인 → 되돌림·호출. 규칙 기반, LLM 0건(R5). 감사 기록: V0012 `remediation`·`remediation_transition`(전이 1건 = 1행, 승인자 = actor)

| 단계 | 규칙 |
| --- | --- |
| runbook (`intelligence/runbooks/testbed.toml`) | 일치 = 원인 서비스 + 감지 신호 1개 이상, 적용 조건(SSM 값 ≠ 기준값 또는 기준값 미만) 선택. 목록 순서 = 선택 순서: 설정 드리프트 복원(값 < 10 → 10), 풀 상향(값 ≠ 20 → 20). `requires_approval`은 3상태: `false` = 운영자 사전 승인 선언, `true` = 항상 L2, 미선언 = 구조 판정(서비스 범위 + `check` + SSM put·복원만 + verify 대상 + 포화 증거 + 이력 정상이면 사전 승인 도출, ADR-0072). 조치·되돌림 = 대상 시스템 운영 기능(SSM 파라미터, HTTP 운영 API), 확인 상한·자율도 상한·영향 범위·되돌림 가능 필드 |
| 원인 대표 (`Fault.lead`) | 계획 시점 장애 구성원 전체로 재선정: 포화 신호 지지 수 → 오류 근거 수 → 전체 지지 수 (USE 순서). 근거 부족이면 대표 감지 후 `--evidence-window-seconds`(60초)까지 계획 보류. 대표 서명에 포화 근거가 없어도 같은 상한까지 대기(호출 측 오류·지연 선점 방지) |
| 자율도 (`policy.autonomy`) | min(runbook 등급, 근거 상한). 근거 상한: 충분(원인 서명 최고 등급 지지 알림 ≥ 2, 같은 등급 경쟁 서명보다 많음) + 반복 서명(이전 조치·분류 결정) + 같은 서명·runbook의 **가장 최근 실행 결과 VERIFIED** + **정의 지문 일치** = L3, **사전 승인(선언 `requires_approval = false` 또는 미선언 시 구조 도출) + 되돌림 가능(rollback 필수) + 서비스 범위 + (이력 0건 또는 최신 VERIFIED) = L3, 최신 실행 실패 = L2**, 그 밖의 충분·신규 = L2, 부족 = L1. runbook 없음 = L1 |
| 상태 (`RunRemediation`) | L3 → EXECUTING, L2 → AWAITING_APPROVAL(승인 요청), L0·L1 → PAGED. 조치 없는 원인은 `--resolution-window-seconds`(120초)까지 신호 정상 재확인: 정상이면 VERIFIED(`SIGNALS_NORMAL`, 호출 없음), 계속 이상이면 PAGED. 승인 시간 초과(`--approval-timeout-seconds`) → PAGED. 실행 선점 후 조치 1회 → 확인 대상(장애 구성 알림의 신호·서비스·감지 임계) 전부 임계 미만(30초 구간) → VERIFIED, `verify_seconds` 초과 → 되돌림(있으면, ROLLED_BACK) → PAGED |
| 승인 게이트 | `remediation approve <id>`·`remediation reject <id>` (`--actor`) (승인·거절 = 사람 개입 1건). 거절 → PAGED(추가 호출 없음) |

- 조치 구현 방식 = 대상 시스템 운영 기능만: usage-service DB 커넥션 풀 최대 크기 SSM 상향(`raise-db-pool-size`, 실행 중 반영, 조치 전 값 복원 = 되돌림). 장애 주입 관리 API(`/admin/…`) 참조 금지(`make lint-guardrails` R4). 운영 기능 없는 원인(llm-provider 지연: 호출 측 timeout은 재기동 필요, 요청 제한 없음) = runbook 없음 → L1 호출. 조치 이름은 메커니즘, 원인 라벨 미사용
- 한계: 공통 진입 서비스가 trace 경로에 늘 포함 → 같은 시간대 서로 다른 장애의 1건 병합 가능성(확인 실패 → 호출로 노출). 확인 대상은 계획 시점 신호만(이후 2차 증상 제외). 조치 후 Worker 비정상 종료 시 조치 재실행 없음(최대 1회), 확인 단계부터 재개
- 측정: `experiments/tools/remediation_trial.py` (사람 개입·자동 처리율·MTTR·잘못된 자동 조치, 정답은 평가기 측만 읽음). 결과: `docs/experiments/0014-phase8-auto-remediation.md`

## 운영 안정성 (Phase 13)

측정·운영 중 확인한 실패 지점과 인프라 선택. 새 게이트 기술 도입 0건(R2, `docs/guides/tech-adoption.md`).

| 항목 | 확인된 문제 | 검토한 대안 | 결정 |
| --- | --- | --- | --- |
| DB 일시 단절 | intelligence DB 복구 중 `watch`·`work`가 연결 오류로 즉시 종료(EXP-0017 시험 2: 종료 코드 3, 시험 무효) | compose 자동 재시작(내부 복구에는 효과 없음), DB 이중화(단일 호스트·근거 부족), 클라이언트 재연결 | `watch`·`work`가 지수 백오프(1·2·4·8·10초)로 재연결, 같은 run_id 유지. 재연결 시 감지 기준선 재학습 |
| Trace 저장 | `infra/otel/output` 누적 890MB(256MB 회전 파일 3개 + 진행 파일, 재현 `du -sh infra/otel/output`·`ls -l infra/otel/output`) | 저장소 교체(Jaeger·Tempo), 회전 크기 축소 | 파일 회전 유지(ADR-0005 L0). 조회·재구성 한계가 측정되면 L1 검토 |
| 모델 콜드스타트 | 기동 직후 첫 호출 지연이 지연 장애로 감지·호출(EXP-0017 시험 1) | 제품 측 워밍, 시험 조건 예열 | 시험 전 llm-provider 예열 3회를 시험 조건으로 고정. 제품 워밍은 보류 |
| 호스트 절전 | 시험 중 절전으로 주입 해제가 78분 지연(EXP-0017 시험 1) | 전원 설정 변경, 실험 도구 절전 방지 | 실험 실행을 `caffeinate`로 감싸는 절차 고정(`docs/experiments/0017`) |
| Docker 컨텍스트 | `default` 컨텍스트 소켓 부재로 `make up` 실패 | Docker Desktop, colima | colima 컨텍스트 사용(로컬 환경 설정) |

## 운영 지식 (Phase 6)

PROJECT.md §8.2·§8.3 메모리 구분 중 Episodic·Procedural과 실패 가설 재사용. 저장은 PostgreSQL 관계형 + JSONB(V0010 `knowledge_item`·`knowledge_source`·`knowledge_review`), 새 인프라·의존성 0건, LLM 미사용(R5).

| 종류 | 내용 (JSONB) | 생성 조건 | Planner 주입 형태 | 원인 서비스 |
| --- | --- | --- | --- | --- |
| EPISODE | 확정 원인(서비스·메커니즘), 인용 근거 종류, 인용 근거 요약(최대 3) | COMPLETED | `past_incident` (연산·오류 유형·과거 원인) | 포함 → 정답 재생 가능 |
| STRATEGY | 인용 근거를 낸 도구의 실행 순서, 적용 조건(오류 유형·지표 신호 종류·trace 유무·후보 처리 구분), 인용 근거 종류 | COMPLETED + 인용 근거를 낸 도구 ≥ 1 | `investigation_strategy` + 첫 조사 계획 = 1순위 전략 도구 순서 | 미포함(허용 필드 고정) |
| REFUTATION | 기각 가설(서비스·메커니즘), 기각 사유, 반박 근거 종류 | 미검증 가설 중 내용 기각 사유(`downstream_attributed`·`no_supporting_evidence`·`weak_evidence_only`) | `rejected_hypothesis` | 기각 서비스만(부정 정보) |

| 단계 | 규칙 |
| --- | --- |
| 추출 (`knowledge extract --label L`) | 입력 = Investigation 결정·단계 기록(마지막 시도)·Context만, 정답 미참조. 대상 = 안전장치 방식(safe·safe-nocand) COMPLETED·DEFERRED. 제외 사유 집계: `not_concluded`, `unverified_mode`(a0), `fault_injected`, `knowledge_injected`(자기 강화 차단), `no_signature` |
| 서명 | a2 지문(a7 지문의 원인 후보 부분 제외) + a7-v2 규칙 기반 원인 후보(서비스·연산·오류 유형). 단어 = 소문자 영숫자 2자 이상, HTTP 메서드·경로 버전(`v1`)·정규화 자리표시 제외 |
| 버전 | 키 = 서명 + 종류별 주장(EPISODE 원인 서비스, STRATEGY 도구 순서, REFUTATION 기각 서비스·사유). 같은 내용 = 출처 Investigation 추가(CANDIDATE만), 다른 내용 = 새 버전 |
| 상태 | CANDIDATE → APPROVED·REJECTED, APPROVED → REJECTED(철회). 조건부 UPDATE(상태·버전) + `knowledge_review` 기록 |
| 승인 | 담당자 1건 검토 또는 결정 파일 일괄 적용(같은 유스케이스·기록). Phase 6 측정에서는 사람 검토 대신 평가기가 학습 분리(train) 출처 Investigation만 정답과 대조해 만든 결정 파일 사용(`make eval-knowledge`). 분석 코드의 입력은 결정·사유만 (R4) |
| 조회 | (종류, 키)별 최신 APPROVED 버전 중 오류 유형 같음 + 연산 단어 1개 이상 공유. 점수 = 연산 단어 Jaccard + 지문 단어 Jaccard, 종류별 상한 EPISODE 3·STRATEGY 1·REFUTATION 3 (초기값). PostgreSQL 배열 연산(`&&`, `INTERSECT`·`UNION`), 인메모리 테스트 대역과 같은 결과(통합 테스트) |
| 주입 (`investigate --knowledge`) | none = Phase 4 safe와 같은 프롬프트·첫 계획. episodes = EPISODE, strategies = STRATEGY, strategies+refutations = STRATEGY + REFUTATION. 지식 있을 때만 `knowledge` 입력·사용 규칙(근거 아님, 인용 불가) 추가, 지식 ID는 프롬프트 제외. 주입 지식 ID·버전·서비스는 CONTEXT 단계와 결정 `knowledge_items`, 방식은 설정 `knowledge` |

- strategies에 EPISODE 미포함 근거: PROJECT.md §8.4 "과거 사례의 정답을 그대로 불러오는 것은 조사 전략의 개선과 구분" → 전략 효과와 정답 재생 효과 분리 측정. 평가기는 주입 EPISODE 서비스와 확정 원인 일치 여부(`followed_episode`)로 정답 재생 구분
- 첫 조사 계획 대체: 전략의 도구 순서만 실행(전략 밖 도구는 검증 불통과 시 Planner 추가 계획으로만) → 도구 호출 수 변화가 전략 효과의 측정 대상(§8.1 반복 조회)
- 내보내기: 지식 `knowledge-export.v1`(출처별 확정 원인·`claim_service` = 검토 입력), Investigation 선택 필드 `knowledge_mode`·`knowledge_items`(Phase 6 이전 Investigation = `none`·빈 목록)

## Incident 상태

업무 상태(Incident)와 분석 실행 상태(Investigation, Phase 4 이후)는 별개 (PROJECT.md §5.1).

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

## 검색 백엔드

- `search`: Bedrock Knowledge Base Retrieve. `BEDROCK_KNOWLEDGE_BASE_ID`·AWS 자격 증명 필요.
- `search-pg`: PostgreSQL 전문 검색·pgvector·RRF 오프라인 평가 경로.
- PG 검색의 언어·의미·운영 한계와 Bedrock 미측정 항목: `docs/decisions/0044-bedrock-knowledge-base-retrieval.md` §PostgreSQL 한계.
- Bedrock 인덱싱은 S3 Knowledge Base 동기화 담당. 어댑터 `index`는 미지원.

## 테스트

| 종류 | 명령 | 범위 |
| --- | --- | --- |
| 단위 | `make test-py` (`uv run pytest`) | 도메인 규칙, 유스케이스, CLI 구성 루트(`tests/test_cli.py`), 오류 코드 분류와 계약 대조. 테스트 대역 `tests/in_memory_{ingestion,correlation,review,evidence,change_tracking,investigation,knowledge}.py`(investigation: 조건부 전이 저장소, 고정 응답 LLM `FixedResponseLanguageModel` — 형식 오류 응답 포함; alert_processing: 롤백 가능한 알림·큐 저장소 `tests/in_memory_alert_processing.py`), 객체 생성 `tests/factories.py` |
| DB 통합 | `make test-integration` (`uv run pytest -m integration`) | PostgreSQL 어댑터(V0007 조건부 전이·lease 만료 복구, V0009 알림 멱등·`SKIP LOCKED` 동시 획득·lease 복구·저장 실패 롤백·DLQ 포함, V0010 지식 버전·조건부 검토·유사도 조회의 인메모리 테스트 대역 일치), CLI 전체 흐름. 대상 `intelligence-db`(localhost:5433, `make intel-db` 단독 기동 가능), 테스트마다 임시 스키마, DB 미연결 시 실패 |
