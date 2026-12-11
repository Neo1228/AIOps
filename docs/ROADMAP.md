# ROADMAP

## 방향 (ADR-0015)

- 목표: 장애 **감지 → 분류 → 원인 분석 → 검증 → 조치 → 보고·학습** 업무 흐름의 AI 네이티브 재설계(AX), 사람 역할은 승인·예외 처리로 축소
- 1차 지표: 장애당 사람 개입 횟수, 자동 처리율, MTTD, 원인 확정 시간, MTTR, 잘못된 자동 조치 비율, 사람 호출 정밀도
- 대상 시스템·장애 주입·부하 = 검증용 테스트베드 (목적 아님)
- 자동화 우선순위: 규칙·통계 기반 자동화 먼저, LLM은 측정 근거가 있을 때 확대

```mermaid
flowchart LR
    D[감지<br/>지표·로그·trace 상시 감시] --> T[분류<br/>중복 제거·그룹화]
    T --> A[원인 분석<br/>근거 기반 판정]
    A --> V[검증<br/>근거·재현]
    V --> X{조치 자율도}
    X -->|L3 자율| R[조치 + 자동 확인]
    X -->|L2| H[사람 승인]
    H --> R
    X -->|L0·L1| N[사람 호출 + 분석 보고]
    R --> L[보고·학습]
    N --> L
```

| 구성 요소 | 현재 상태 | 근거 |
| --- | --- | --- |
| 테스트베드 | 완료 | Phase 0 |
| 분류(반복 판정·그룹화·대량 처리) | 완료 | Phase 1·2·5 |
| 원인 분석(근거·변경 추적·Agent 안전장치) | 완료 | Phase 2·3·4 |
| 학습(운영 지식) | 완료 | Phase 6 |
| **감지 자동화** | 완료 | Phase 7, EXP-0013 |
| **조치 자동화·승인 게이트** | 완료 | Phase 8, EXP-0014 |
| **사람 개입 지표 통합 평가** | 완료 | Phase 9, EXP-0015 |
| **설정 드리프트 복원·자율 조치 가드** | 완료 | Phase 10, EXP-0016 |
| **대표 원인 안정성·자율 조치 최신성** | 완료 | Phase 11, EXP-0017 |
| **runbook 정의 변경 추적** | 완료 | Phase 12, EXP-0018 |
| **자기 해소 호출 억제·감시 재연결** | 완료 | Phase 13, EXP-0019 |
| **사전 승인 runbook 자율 조치** | 완료 | Phase 14, EXP-0020 |
| **시험 사전 점검·클라이언트 오류 정밀도** | 완료 | Phase 15, EXP-0021 |
| **기술 게이트 재평가** | 완료 | ADR-0016, EXP-0022 |
| **검색 Recall@10 측정** | 완료 | EXP-0023, ADR-0017 |
| **검색 순위 실험(융합·재정렬)** | 완료 | EXP-0024, ADR-0018 |
| **도메인 적응 순위·코호트 평가** | 완료 | EXP-0025, ADR-0018 |
| **검색 코호트 분해** | 완료 | EXP-0026 |
| **검색 소비 기능(CLI)** | 완료 | EXP-0027 |
| **하이브리드 검색(pgvector)** | 완료 | EXP-0028, ADR-0019 |
| **대규모 통합 배치 10장애** | 완료 | EXP-0029 |
| **검색 10k 확장 시험** | 완료 | EXP-0030 |
| **승인 대기 경로·MTTR 유효성 가드** | 완료 | EXP-0031 |
| **근거 대기 60·90초 비교** | 완료(2+2회, 차이 미관측) | EXP-0032 |
| **runbook 원인 확장(제공자 지연)** | 완료: 다단계 상한 상향 | EXP-0034, ADR-0020 |
| **LLM 제공자 비교** | 완료(형식·지연·토큰) | EXP-0035, ADR-0021 |
| **폴백 실동작·동시성** | 완료(2·4·8, 오류 0) | EXP-0036, ADR-0022 |
| **OpenAI 도구 호출** | 완료(계산·시각 2건) | EXP-0037 |
| **OpenAI 다단계 도구** | 완료(10/10, 중복 호출 관찰) | EXP-0038 |
| **동일 도구 호출 재사용** | 완료(단위 시험·런타임) | EXP-0039, ADR-0023 |
| **calculator 리마인더** | 완료(도구 준수 13/15) | EXP-0040, ADR-0024 |
| **리마인더 패턴 확장** | 완료(한국어·시간, 오탐 0) | EXP-0041 |
| **산술 도구 선택 강제** | 완료(divide 3/3) | EXP-0042, ADR-0025 |
| **단계 한도·도구 오류 복구** | 완료(INCOMPLETE·FAILED 매핑) | EXP-0043, ADR-0026 |
| **실제 6단계 초과·사용자 안내** | 완료(2/2, 안내 문구) | EXP-0044 |
| **에이전트 프레임워크 재사용** | 완료(AgentScope 인터셉터 이식) | ADR-0027 |
| **상용화 역량 로드맵** | 완료(맥락 예산 착수) | ADR-0028 |

## 규칙

- Phase 종료 기준: 일정이 아닌 **완료 조건**
- 작업 ID(`P0-03`): 커밋 메시지와 STATUS에서 사용
- 체크박스: 완료 조건 충족과 `make check` 통과 이후에만 체크
- Phase 0~6: 원래 실험 연구 단계명 유지(기록), 의미는 자동화 구성 요소 검증

---

## Phase 0 — 최소 장애 실험 환경 구축 (완료, EXP-0006)

| 항목 | 내용 |
| --- | --- |
| 목표 | 분산 대상 시스템에서 관측 가능한 장애의 반복 재현, 오류 메시지 기반 분류의 한계를 검증할 데이터 확보 |
| 대상 구조 | `docs/architecture/target-system.md` (서비스 5개 + 외부 LLM 제공자(llm-provider) + Floci) |
| 제외 기술 | Kafka, Redis, Elasticsearch, Neo4j, Kubernetes, Temporal, LangGraph, Multi-Agent, 호스팅 LLM API |

### 기반

- [x] **P0-01 저장소 골격, 가드레일, 하네스**
  - 완료 조건: `make check` 통과. AGENTS.md, 에이전트 하네스(로컬 전용, 저장소 미포함), ADR·실험 템플릿, guardrails, 품질 게이트, git 신원 검사 구비
- [x] **P0-02 서비스 계약 확정** (`contracts/`)
  - 완료 조건: 5개 서비스 OpenAPI와 `ModelUsageRecorded` 스키마의 lint 통과, `naming-reference.md` 용어와 일치
- [x] **P0-03 외부 LLM 제공자(llm-provider)** (`target-system/external/llm-provider/`)
  - 완료 조건: 호스트 Ollama 전달, 모델 별칭 매핑, temperature·seed 기본값 주입, `provider.latency`·`provider.error-rate`·`provider.response-drop` 주입의 TTL 자동 해제와 즉시 해제를 테스트로 증명
  - 측정: 모델별 응답 지연 p50·p95, 같은 입력 반복 시 출력 일치율 (ADR-0003 도입 결과)
- [x] **P0-04 로컬 실행 환경** (`infra/compose.yaml`)
  - 완료 조건: `make up` 후 전체 컨테이너 healthy, Floci에 SQS 큐·SSM 파라미터 생성 확인, `make down`으로 정리

### 서비스 구현

- [x] **P0-05 usage-service: 쿼터 예약·확정·해제**
  - 결정 (ADR-0004): DB 접근 `JdbcClient`, 스키마 관리 Flyway, DB 테스트는 Compose PostgreSQL 통합 테스트(`make test-integration`, Testcontainers 미도입)
  - 완료 조건: 예약 상태 머신의 DB 원자 전이(조건부 UPDATE), 쿼터 부족 시 `429 QUOTA_EXCEEDED`, HikariCP 지표 노출
- [x] **P0-06 llm-gateway: 제공자 호출과 사용량 이벤트**
  - 완료 조건: SSM의 timeout 설정 적용, timeout 시 `504 UPSTREAM_TIMEOUT`, 호출마다 `ModelUsageRecorded` SQS 발행
- [x] **P0-07 tool-runtime: 툴 레지스트리와 실행**
  - 결정 (ADR-0007, proposed): 산술식 구문 분석기 직접 구현, 프로세스 안 BM25 검색, 입력 스키마 부분 집합 검증, 스레드 풀 timeout, 프로세스 메모리 멱등 기록
  - 완료 조건: 실제 동작 툴 `calculator`·`knowledge_search`·`current_time`, 허용 목록 밖 툴 거절, 입력 스키마 검증, 실행 timeout 적용
- [x] **P0-08 agent-orchestrator: Agent Run 사가(saga)**
  - 완료 조건: 쿼터 예약 → 모델 호출 → 툴 호출 → 반복 → 확정(capture) 흐름, 실패 시 보상(쿼터 해제), Run·Step 상태와 전이 이력 저장, `max_steps` 초과 시 `INCOMPLETE` + 실제 사용량 확정
- [x] **P0-09 chat-api: 대화·메시지 API**
  - 완료 조건: `Idempotency-Key` 멱등 처리, 입력 오류 `400 INVALID_MESSAGE`, 하위 시스템 장애의 `UPSTREAM_TIMEOUT`/`UPSTREAM_UNAVAILABLE` 변환, 하위 정책 거절의 그대로 전달
- [x] **P0-10 usage-service: 사용량 이벤트 소비**
  - 완료 조건: `event_id` 기준 멱등 처리, 중복 전달 테스트, 처리 실패 메시지의 DLQ 이동 확인

### 관측과 실험

- [x] **P0-11 관측 환경**: OpenTelemetry(trace, log), Prometheus, Grafana (PR #79, ADR-0011)
  - 결정 완료 (ADR-0005, accepted): trace 저장은 OTel Collector file exporter(jsonl) + jq. Jaeger는 측정 뒤 상향 후보 (게이트 기술)
  - 완료 조건: 메시지 1건의 trace에서 chat-api → orchestrator → usage·llm-gateway·tool-runtime → 제공자 span 연결 확인, SQS 메시지 경유 trace 연결 확인
- [x] **P0-12 부하 생성기** (`experiments/src/aiops_experiments/loadgen/`)
  - 완료 조건: 고정 RPS·시드·시간, 요청별 결과(시각, 상태 코드, 지연, 오류 코드)를 `experiments/runs/<run_id>/load.jsonl`에 기록
- [x] **P0-13 실험 실행기** (`experiments/src/aiops_experiments/runner/`)
  - 완료 조건: baseline → inject → hold → remove → recover 자동 실행, 관측 데이터(`experiments/runs/<run_id>/`)와 정답(`evaluation/ground-truth/<run_id>.json`) 분리 생성, 중단·실패 시에도 주입 해제
- [x] **P0-14 S01 정상 입력 오류**: 4xx 정책 거절 기록, 시스템 장애 지표 불변 (EXP-0002)
- [x] **P0-15 S03 usage-service DB 커넥션 풀 고갈** (PR #78, ADR-0012, EXP-0003)
  - 결정 필요: `db.connection-hold` 메커니즘 (커넥션 점유 스위치 / pool 축소 / `pg_sleep`)
  - 완료 조건: 엣지 `504 UPSTREAM_TIMEOUT`, usage-service의 Hikari pending·timeout 지표와 DB span에서 원인 관측
- [x] **P0-16 S06 LLM 제공자 지연** (EXP-0004)
  - 완료 조건: 엣지에서 **S03과 같은** `504 UPSTREAM_TIMEOUT`, llm-gateway의 HTTP client span 지연과 실패율에서 원인 관측
- [x] **P0-17 반복성과 회복 검증**: S03, S06 각 N회(기본 5회) 실행 (EXP-0005)
  - 완료 조건: 주입 해제 후 성공률·지연의 baseline 범위 복귀, 실행 간 편차 기록
- [x] **P0-18 Phase 0 보고서** (`docs/experiments/`, EXP-0006)
  - 완료 조건: S03·S06의 실제 원인과 관측 증상 차이를 원시 데이터 링크와 함께 기술, 엣지 오류 메시지만으로 두 장애 구분 불가를 수집 로그로 제시 (분류기 구현은 Phase 1)

### Phase 0 완료 조건 (PROJECT.md §20 기준)

- [x] 정상적인 대화 메시지와 에이전트 실행 처리
- [x] 두 가지 장애(S03, S06)의 독립 재현
- [x] 동일 조건 반복 실험
- [x] 장애별 로그, 지표, trace 확보
- [x] 장애 주입 해제 후 정상 상태 회복
- [x] 실제 장애 원인과 관측 증상의 차이 설명
- [x] 기존 분류 방식의 한계 검증용 데이터 확보

---

## Phase 1 — 기존 반복 이슈 분석 방식 재구현 (완료, EXP-0007)

| 항목 | 내용 |
| --- | --- |
| 목표 | 기존 방식(오류 메시지·코드 위치 비교, 과거 이슈 검색, 담당자 검토)의 정확도·시간·비용 기준선 확보 |
| 입력 | Phase 0 실험 산출물(`experiments/runs/`)과 확대 실행. 정답은 평가기만 사용 (R4) |
| 제외 기술 | LLM 호출, 검색 엔진(Elasticsearch·pgvector), 그래프 DB, 메시징 브로커 (A3 PostgreSQL 검색까지가 이 Phase 범위) |

```mermaid
flowchart LR
    R[experiments/runs 관측 데이터] --> I[수집·정규화<br/>Event]
    I --> F[A1·A2 지문<br/>오류 코드·메시지·코드 위치]
    F --> S[과거 Incident 검색<br/>PostgreSQL 정확 일치]
    S --> J[반복 여부 판정]
    J --> V[담당자 검토 기록]
    J --> E[평가기<br/>정답 비교]
    GT[evaluation/ground-truth] --> E
```

### 작업

- [x] **P1-01 Incident Intelligence 골격** (`intelligence/`)
  - 완료 조건: uv 프로젝트 `incident_intelligence`, design-conventions §9 패키지 구조, PostgreSQL `intelligence` DB와 마이그레이션, `make check` 포함, `evaluation/` 참조 금지 검사 통과
- [x] **P1-02 Event 수집·정규화**
  - 완료 조건: 실행 산출물(서비스 JSON 로그, 부하 결과)에서 오류 Event 추출. 서비스·로거·오류 코드·메시지·trace_id·시각 필드, 일반 코드로 처리 (R5)
- [x] **P1-03 A1·A2 지문**
  - 완료 조건: A1(오류 코드 + 메시지 정확 일치), A2(UUID·시각·숫자·ID 정규화), 코드 위치(로거·예외 클래스) 포함 변형. 지문 함수 단위 테스트
- [x] **P1-04 과거 Incident 저장·검색과 반복 판정**
  - 완료 조건: Incident 생성·지문 연결, 같은 지문의 과거 Incident 검색(PostgreSQL 정확 일치), 반복 판정 결과 저장 (PROJECT.md §5 처리 방식 표)
- [x] **P1-05 담당자 검토 기록**
  - 완료 조건: 반복 판정 확정·기각 기록(CLI), 검토 결과 저장, 검토 시간 측정
- [x] **P1-06 평가기** (`evaluation/`)
  - 완료 조건: 정답 파일 기준 Precision, Recall, False Merge Rate, Coverage, P95 처리 시간, 비용(LLM 토큰 0 포함) 계산 (PROJECT.md §6.5). 분석 시스템의 평가기 결과 참조 금지
- [x] **P1-07 평가 데이터 확대**
  - 완료 조건: S01·S02·S03·S06 파라미터 변형 포함 30회 이상 실행, 학습·평가 분리 기준(시나리오·조건) 문서화 (PROJECT.md §13.2)
- [x] **P1-08 Phase 1 기준선 보고서** (EXP-0007)
  - 완료 조건: A1·A2 방식의 정확도·시간·비용 수치와 실패 사례(S03·S06 False Merge 등), Phase 2 착수 근거

- [x] **P1-09 증상 있는 S03 평가 분리 조건** (#94, EXP-0007 갱신 절)
  - 완료 조건: S03 eval 조건 1종 이상에서 엣지 증상 발생, 2회 이상 실행, EXP-0007 eval 지표 갱신
- [-] **P1-10 담당자 검토 시간 기준선** (#96) — 사용자 결정(2026-11-28)으로 완료 조건 제외. 검토 기록 기능(P1-05)만 유지, 검토 시간 미측정을 EXP-0007 한계로 유지

### Phase 1 완료 조건 (PROJECT.md §17)

- [x] 기존 방식의 정확도·시간·비용 기준선 확보 (EXP-0007. 담당자 검토 시간은 사용자 결정으로 제외)

---

## Phase 2 — 근본 원인 기반 반복 이슈 판별 (A, #115, 완료 EXP-0008)

| 항목 | 내용 |
| --- | --- |
| 목표 | 동일 증상의 서로 다른 원인 구분 (PROJECT.md §6) |
| 기준선 | EXP-0007 A2: 전체 Precision 0.819·Recall 0.795, 묶음 False Merge 0.25, 서로 다른 원인 연결(S03↔S06) 16건 |
| 비교 방식 | a4: 전 서비스 로그 전문 검색(PostgreSQL, A3~A4 하단), a7: trace·지표 근거 규칙. LLM 미사용 (R5) |
| 계획 변경 | 초기 계획의 "A4~A6 생략"은 엣지 지문만 본 가정. 전 서비스 로그 BM25 측정에서 S03/S06 1순위 원인 일치 174/175 → a4를 비교 대상으로 추가 (EXP-0008) |

```mermaid
flowchart LR
    E[엣지 오류 Event<br/>trace_id] --> T[실행별 traces.jsonl.gz<br/>하위 오류·지연 span]
    E --> M[지표 스냅샷<br/>풀 대기·upstream timeout]
    T --> C[원인 후보<br/>서비스·연산·오류 유형]
    M --> C
    C --> F[a7 지문 = A2 + 원인 후보]
    F --> J[반복 판정·평가기 비교]
```

### 작업

- [x] **P2-01 trace 근거 수집**
  - 완료 조건: Event의 trace_id로 실행별 trace에서 원인 후보(가장 깊은 오류 span 또는 지연 기여 최대 span의 서비스·연산·오류 유형) 추출, 근거 span id 기록, trace 부재 시 사유 기록. 시나리오 ID·정답 미사용 (R4)
- [x] **P2-02 지표 근거 수집**
  - 완료 조건: 실행 구간 지표 스냅샷에서 서비스별 이상 신호(커넥션 대기, timeout 증가, 지연 분위 상승) 추출, Event 시각 구간과 연결
- [x] **P2-03 a7 지문과 반복 판정**
  - 완료 조건: `a7` 방식(A2 + 원인 후보), 근거 부족 시 판단 보류(Coverage 반영), 판정 export 계약 확장(근거 필드, 계약 스키마 v2 또는 선택 필드)
- [x] **P2-04 trace 포함 평가 데이터 재수집**
  - 완료 조건: 전 조건(13개 시나리오 파일) × 2회 이상, 실행별 trace 보관, 게이지 기반 실행 간 대기로 잔류 영향 제거 확인
- [x] **P2-05 Phase 2 보고서** (EXP-0008)
  - 완료 조건: 같은 데이터에서 A2 vs a4 vs a7 Precision·Recall·False Merge·Coverage·처리 시간, S03↔S06 연결 건수, 실패 사례, Phase 3 착수 근거

- [x] **P2-06 2차 증상 배제와 일반화 확인** (a7-v2, EXP-0008 갱신 절)
  - 완료 조건: a7 원인 후보의 2차 증상 배제(후보 여러 개·시간 선후·하위 우선), 규칙 고정 후 신규 실행으로 unseen eval 확대(조건당 2회 이상), S03↔S06 연결 기준선 이하

### Phase 2 완료 조건 (PROJECT.md §17)

- [x] 동일 증상의 서로 다른 원인 구분 (EXP-0008: 신규 14회 a7-v2 연결 10→0, 묶음 False Merge 0.50→0.00, Recall 0.987. 기준: S03↔S06 연결 감소, 묶음 False Merge 기준선 대비 감소, Recall 기준선 이상 유지)

---

## Phase 3 — 장애 유발 변경 사항 추적 (B, #118, 완료 EXP-0009)

| 항목 | 내용 |
| --- | --- |
| 목표 | 시간상 가까운 무관한 변경과 실제 원인 변경 구분 (PROJECT.md §7) |
| 기준선 | B0: 장애 시작 시각 기준 시간 근접성 단독 순위의 Top-3 Accuracy (P3-03에서 측정) |
| 입력 | 관측 가능한 변경 기록만: SSM 파라미터 변경 이력, 실행 중 기록되는 변경 로그. 정답(어떤 변경이 원인인지)은 평가기 전용 (R4) |
| 재사용 | Phase 2 a7-v2 원인 후보(서비스·연산·오류 유형)를 변경 대상과 연결 |

```mermaid
flowchart LR
    C[변경 기록<br/>SSM 이력·변경 로그] --> R[후보 변경 순위]
    I[Incident a7-v2 원인 후보] --> R
    R --> E[평가: Top-1·Top-3]
    B0[시간 근접 순위] --> E
```

### 작업

- [x] **P3-00 실험 환경 격리와 경합 가설 시험 (인프라)**
  - 완료 조건: 분석 DB(intelligence)를 대상 시스템 PostgreSQL과 다른 컨테이너로 분리(격리 위생), 실행별 호스트·컨테이너 자원 표본 기록. EXP-0008 2회차 14회 무효의 원인은 미확정 → 첫 Phase 3 배치를 가벼운 분석 작업과 동시에 실행해 경합 가설 시험
- [x] **P3-01 변경 기록 계약과 수집**
  - 완료 조건: 변경 이벤트 계약(대상 서비스·종류·이전/이후 값·시각), SSM 파라미터 이력 수집, 분석 시스템 저장
- [x] **P3-02 변경 유발 장애 시나리오와 무관 변경(decoy)**
  - 완료 조건: 원인 변경(설정값 변경으로 증상 유발) + 같은 시간대 무관 변경 1개 이상, 실행기 메커니즘·정답 기록, 조건별 2회 이상
- [x] **P3-03 기준선 B0 (시간 근접 순위)**
  - 완료 조건: Top-1·Top-3 Accuracy, 평가기 확장
- [x] **P3-04 근거 기반 변경 순위**
  - 완료 조건: a7-v2 원인 후보 서비스·연산과 변경 대상 일치, 변경→증상 시간 선후로 순위, 규칙 설계는 train 한정
- [x] **P3-05 Phase 3 보고서** (EXP-0009)

### Phase 3 완료 조건 (PROJECT.md §17)

- [x] 시간상 가까운 무관한 변경과 실제 원인 변경 구분 (EXP-0009 갱신: eval Top-3 b0 0.947 → b1 1.000, Top-1 0 → 0.947. Top-3 Accuracy가 B0보다 높고 원인 변경 Top-1 비율 보고)

### 인프라 고도화 검토 (측정 근거 기준)

| 후보 | 현재 측정 | 판단 | 상향 조건 |
| --- | --- | --- | --- |
| 분석 DB 분리 | 원인 미상 504 구간 14회가 공유 PostgreSQL 동시 작업과 시간 중첩, 원인 미확정 (S06→S01 재현 시험 0건) | 격리 위생으로 도입 (같은 PostgreSQL 이미지, 새 기술 0건). 원인 해결 주장 제외 | — |
| 실행별 자원 표본 | 교란 판단 근거 부재 | 도입 (`docker stats`, 실행 시작·종료). 경합 가설 검증 방식 | 시작·종료 표본으로 판단 불가 시 구간 경계 표본 |
| Testcontainers (게이트) | 통합 테스트가 공유 스택 사용, 실험 중 실행 금지로 운영 중 | 보류 | 실험 중 테스트 필요 빈도 증가 또는 공유 스택 테스트 간섭 재발 시 ADR |
| Jaeger·Tempo (게이트) | 실행별 trace 적재 0.06 s, 근거 수집 56회 35 s | 보류 (ADR-0014 상향 조건 미충족) | ADR-0014 조건 |
| BM25 엔진·pgvector | a4 PostgreSQL 전문 검색으로 신규 14회 Precision·Recall 1.0 | 보류 | 텍스트 검색이 주 방식이 되고 `ts_rank_cd` 희귀도 부재로 오판 측정 시 |
| Kafka·Redis (게이트) | E2 2,000/s 유실 0, 클레임 p95 ≤ 7.2 ms, DB CPU 최대 90% (EXP-0011) | 미도입 | Kafka: 독립 소비자 2개 이상 또는 지속 2,000/s 초과 또는 수신 p95 100 ms·클레임 p95 50 ms 초과. Redis: DB CPU 지속 560% 이상 또는 `SELECT 1` p95 20 ms 초과 |
| Kubernetes (게이트) | 단일 호스트 Compose, Phase 8(EXP-0014)까지 Compose로 측정 완료 | 미도입 | Compose 한계 측정 시 |

---

## Phase 4 — Agent 실행 안정성 개선 (#121, 완료 EXP-0010)

| 항목 | 내용 |
| --- | --- |
| 목표 | 분석 실패와 불완전한 근거에 대응 (PROJECT.md §11, §15, §17 Phase 04) |
| 대상 | Investigation Agent: Context Builder → Planner → Tool Executor → Evidence Validator → Decision (Single-Agent, 직접 구현 Python 흐름) |
| 기준선 | A0: 안전장치 없는 Agent(첫 LLM 응답 채택, 조회 실패 무시)의 도구 실패·근거 누락 주입 결과 |
| LLM | 원인 가설·조사 계획만 LLM(llm-provider 경유 로컬 모델), 나머지 일반 코드 (§11.1 표) |
| 상태 | Incident 업무 상태와 Investigation 실행 상태 분리, 실행 상태·lease는 PostgreSQL (LangGraph 미도입, §11.2 기준 미충족) |

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> RUNNING: lease 획득
    RUNNING --> RUNNING: 추가 조사 (상한 내)
    RUNNING --> COMPLETED: 근거 검증 통과
    RUNNING --> DEFERRED: 근거 부족·상충
    RUNNING --> FAILED: 복구 불가 오류
    RUNNING --> PENDING: lease 만료 (작업 복구)
```

### 작업

- [x] **P4-01 Investigation 실행 상태와 Context Builder**
  - 완료 조건: Investigation 상태 머신(PENDING·RUNNING·COMPLETED·DEFERRED·FAILED), 단계별 기록, lease·만료 복구, Context(a7-v2 원인 후보·근거·변경 후보) 구성
- [x] **P4-02 Planner·Tool Executor·Evidence Validator·Decision**
  - 완료 조건: 로그·trace·지표·변경 조회 도구(권한 목록·timeout·제한된 재시도), LLM 가설·계획 JSON Schema 검증과 제한된 재요청, 근거 ID 검증, 결과에 조회 실패·누락 근거·미검증 가설 명시
- [x] **P4-03 분석 측 장애 주입**
  - 완료 조건: 도구 timeout·실패, trace 누락, LLM 출력 형식 오류, LLM 불가, 작업 강제 종료를 분석 실행에 주입하는 일반 메커니즘 (대상 시스템 장애와 분리)
- [x] **P4-04 기준선 A0와 안전장치 Agent 평가**
  - 완료 조건: 원인 서비스 정확도, 근거 누락 시 잘못된 확정 비율, 판단 보류 적절성, 강제 종료 후 복구, LLM 토큰·시간. 같은 Incident 집합에서 A0 대비
- [x] **P4-05 Phase 4 보고서** (EXP-0010)
- [x] **P4-06 과잉 보류 완화** (EXP-0010 갱신: 원인 = Ollama 문맥 창 절단, 전용 포트·16K 문맥 후 safe 정확도 0 → 0.50·확정 정밀도 1.00, A0 0 → 1.00)

### Phase 4 완료 조건 (PROJECT.md §17)

- [x] 분석 실패 및 불완전한 근거에 대응 (EXP-0010: 근거 누락 시 잘못된 확정 A0 1.00 → safe 0.00, 공개 4/4, 강제 종료 복구 1/1. 과잉 보류는 P4-06. 근거 누락·도구 실패 주입 시 잘못된 확정 비율 A0 대비 감소, 결과에 실패·누락 명시 100%, 강제 종료 작업 복구)

---

## Phase 5 — 대량 이벤트 처리 (E, #126, 완료 EXP-0011)

| 항목 | 내용 |
| --- | --- |
| 목표 | 알림 폭증 상황에서 중복 분석과 데이터 유실 통제 (PROJECT.md §10, §17 Phase 05) |
| 단계 | E1 동기 처리(기준선) → E2 PostgreSQL 큐(lease·멱등·그룹화·Backpressure) → Kafka·Redis는 E2 한계 측정 후 ADR (§12.2) |
| 재사용 | Investigation lease(조건부 UPDATE + 소유자 + 만료), 이벤트 (run, source) 멱등 키 |

```mermaid
flowchart LR
    A[알림 발생기<br/>폭증 재생] --> I[수집 API]
    I -->|E1| S[동기 분석]
    I -->|E2| Q[(PostgreSQL 큐<br/>멱등 키·그룹 키)]
    Q --> W[Worker N<br/>lease·재시도·DLQ]
    W --> D[분석 1회 / 그룹]
```

### 작업

- [x] **P5-01 알림 폭증 재생기와 측정 지표**: 기존 실행 오류 Event를 알림으로 재생(속도·중복률·순서 뒤섞임 조절), 지표: 유실 수, 중복 분석 수, 그룹당 분석 수, 처리 지연 p95, 적체 길이
- [x] **P5-02 E1 동기 처리 기준선**: 수신 즉시 분석, 폭증 시 유실·지연 측정
- [x] **P5-03 E2 PostgreSQL 큐**: 멱등 키(중복 수신 무시), 그룹 키(지문·시간 창)로 분석 1회, Worker lease·재시도·DLQ, 적체 상한 Backpressure(429)
- [x] **P5-04 장애 상황**: Worker 강제 종료 복구, DB 저장 실패 시 중복 기록 방지, 재처리 도구
- [x] **P5-05 Phase 5 보고서와 Kafka·Redis 상향 판단 (측정 근거)** (EXP-0011: 상향 조건 미충족, PostgreSQL 큐 유지)

### Phase 5 완료 조건 (PROJECT.md §17)

- [x] (EXP-0011: E2 50~2,000/s 유실 0·중복 분석 0, E1 500/s 유실 120·1,000/s 390, Worker 종료 복구 3.0 s) 폭증 재생에서 E2 유실 0건, 그룹당 분석 1회(중복 분석 0건), E1 대비 지연·유실 개선 수치, Worker 강제 종료 후 복구

---

## Phase 6 — 운영 경험 축적 (C, #128, 완료 EXP-0012)

| 항목 | 내용 |
| --- | --- |
| 목표 | 과거 경험 재사용 시 품질·비용 변화 검증 (PROJECT.md §8, §17 Phase 06) |
| 비교군 | Baseline(지식 0건, Phase 4 safe) · E1 과거 장애 기록 검색 · E2 검증된 조사 전략 재사용 · E3 실패 가설·반박 근거 재사용 |
| 지표 | 원인 정확도, 도구 호출 수, 토큰, 분석 시간 (§8.4) |
| 저장 | PostgreSQL 관계형 + JSONB (Episodic·Procedural), 승인된 지식만 활성 (§8.3) |
| 측정 규모 | Phase 4 축소 방식: Incident 5건(학습 미사용 eval 조건), 비교군당 1칸, 장애 주입 0건 |

```mermaid
flowchart LR
    T[train Investigation 기록] --> X[경험 추출<br/>성공 조사 순서·실패 가설]
    X --> A{승인}
    A -->|승인| K[(knowledge 버전)]
    K --> P[Planner 맥락]
    P --> E[eval Incident 5건 비교]
```

### 작업

- [x] **P6-01 지식 저장소와 승인**: Episodic(과거 Incident·원인·근거 요약), Procedural(유효 조사 순서), 실패 가설·반박 근거, 버전·승인 상태, 승인된 항목만 조회
- [x] **P6-02 경험 추출**: train Investigation 기록에서 자동 후보 생성(정답 대조는 평가기 측에서만 승인 근거로 사용, 분석 코드는 정답 미참조)
- [x] **P6-03 Planner 지식 주입 모드**: `--knowledge none|episodes|strategies|strategies+refutations`
- [x] **P6-04 비교 측정과 보고서**: 같은 eval Incident 5건, 비교군 4칸

### Phase 6 완료 조건 (PROJECT.md §17)

- [x] (EXP-0012: 학습한 원인 strategies 도구 호출 4.0 → 1.7·토큰 −26%·정확도 동일, 학습하지 않은 원인 전이 0건) 학습 미사용 Incident에서 Baseline 대비 정확도·도구 호출·토큰 변화 정량 제시 (개선 또는 무효과 모두 보고, 정답 재생과 전략 개선 구분)

---

## Phase 7 — 감지·분류 자동화 (#133, 완료 EXP-0013)

| 항목 | 내용 |
| --- | --- |
| 목표 | 사람 명령 없이 장애 감지 → 알림 큐 → 근거 판정까지 자동 진행 (ADR-0015) |
| 기준선 | 자동화 이전 수동 절차: 실행마다 사람이 run_id 지정 후 ingest·collect-evidence·classify 명령 (사람 명령 수·소요 시간 측정) |
| 방식 | 규칙·통계 기반, LLM 0건. 상시 실행 감시자(`watch`)가 지표(Prometheus)·로그·trace를 주기 조회 → 이상 감지 → Phase 5 알림 큐 → Worker가 a7-v2 판정 → Incident 생성·사람 호출 여부 결정 |
| 측정 | MTTD(장애 주입 → Incident 생성), 오탐(장애 없는 구간의 Incident), 미탐, 사람 명령 수 |

```mermaid
sequenceDiagram
    participant T as 테스트베드
    participant W as watch (상시)
    participant Q as 알림 큐
    participant K as Worker
    participant H as 사람
    T-->>W: 지표·로그·trace
    W->>W: 이상 감지 규칙 (오류율·지연·포화)
    W->>Q: 알림 (멱등 키·그룹 키)
    Q->>K: 그룹 작업
    K->>K: 근거 수집·a7-v2 판정
    K-->>H: 호출 정책 충족 시만 (새 원인·근거 부족)
```

### 작업

- [x] **P7-01 상시 감시자**: 지표·로그 주기 조회, 서비스별 이상 감지 규칙(엣지 5xx 비율, 지연 p95, 커넥션 포화, timeout 증가), 기준선 대비 임계값, 알림 생성
- [x] **P7-02 자동 분석 연결**: 알림 → 큐 → Worker → 근거 수집(실시간 trace·지표) → a7-v2 판정 → Incident, 사람 호출 정책(반복 원인은 호출 생략, 새 원인·판단 보류는 호출)
- [x] **P7-03 측정과 보고서**: 테스트베드 장애 주입(S03·S06·S10) 중 watch 상시 실행, MTTD·오탐·미탐·사람 명령 수, 수동 절차 대비

### Phase 7 완료 조건

- [x] (EXP-0013: S03 1회, 사람 명령 0건, MTTD 46.8 s, 미탐·오탐 0) 사람 명령 0건으로 감지 → Incident 생성, MTTD·오탐·미탐 정량 제시, 수동 절차 대비 사람 명령 감소

---

## Phase 8 — 조치 자동화와 승인 게이트 (#136, 완료 EXP-0014)

| 항목 | 내용 |
| --- | --- |
| 목표 | 원인 판정 이후 조치까지 자동 진행, 사람은 승인·예외만 (ADR-0015) |
| 자율도 | L0 관찰, L1 제안(사람 호출), L2 승인 후 조치, L3 자율 조치. 등급 = runbook 정의(되돌림 가능·영향 범위)와 근거 신뢰도 |
| runbook | 테스트베드 한정 조치: usage-service 커넥션 점유 해제·풀 크기 복원(SSM), llm-provider 지연 해제, 해당 없음 → 사람 호출. 조치 후 자동 확인(신호 정상화), 실패 시 되돌림 실행 |
| LLM | 0건 |
| 측정 규모 | S03 1회 + S06 1회, 장애당 사람 개입·MTTR·잘못된 자동 조치 |

```mermaid
stateDiagram-v2
    [*] --> PROPOSED
    PROPOSED --> AWAITING_APPROVAL: L2
    PROPOSED --> EXECUTING: L3
    PROPOSED --> PAGED: L0·L1
    AWAITING_APPROVAL --> EXECUTING: 승인
    AWAITING_APPROVAL --> PAGED: 거절·시간 초과
    EXECUTING --> VERIFIED: 신호 정상화
    EXECUTING --> ROLLED_BACK: 확인 실패
    ROLLED_BACK --> PAGED
```

### 작업

- [x] **P8-01 장애 상관**: 같은 시간대·trace 경로가 겹치는 신호 알림 → 장애 1건, 같은 서비스·연산의 오류 유형 차이는 같은 원인으로 통합
- [x] **P8-02 runbook·자율도 정책·실행기**: runbook 목록(조치·되돌림·확인 조건·등급), 정책 판단, 승인 CLI, 실행·확인·되돌림, 감사 기록
- [x] **P8-03 측정과 보고서**: 사람 개입 횟수, 자동 처리율, MTTR(주입 → 신호 정상화), 잘못된 자동 조치

### Phase 8 완료 조건

- [x] (EXP-0014: 장애당 Incident 1건, S03 반복 L3 사람 개입 0·MTTR 92 s(주입 해제 전 복구), S06 오조치 0) 장애당 Incident 1건, L3 조치로 사람 개입 0건 복구 사례, 잘못된 자동 조치 0건, MTTR 정량 제시

---

## Phase 9 — 사람 개입 최소화 통합 평가 (#139, 완료 EXP-0015)

| 항목 | 내용 |
| --- | --- |
| 목표 | 자동화 이전 수동 절차 대비 사람 개입·자동 처리율·MTTR 통합 측정 (ADR-0015) |
| 범위 | 감지(Phase 7) → 상관·분류(Phase 8) → 조치(Phase 8) 전체 파이프라인 1회 연속 실행, S03 2회 + S06 1회, 장애 사이 무장애 구간 |
| 수동 기준선 | 장애당 사람 개입 2회(호출 1 + 조치 명령 1). 수동 MTTR은 측정 기록 없음 → 비교 제외 |
| LLM | 0건 |
| 측정 규모 | 장애 3건, 13.1분, 1회 실행 |

```mermaid
flowchart LR
    M["수동 대응<br/>사람 개입 2회/장애"] -.비교.-> A["자동 파이프라인"]
    A --> D["감지<br/>사람 개입 0"]
    D --> C["상관·분류<br/>사람 개입 0"]
    C --> R["조치<br/>승인 1회 또는 자동"]
    R --> V["확인<br/>사람 개입 0"]
```

### 작업

- [x] **P9-01 통합 시험 실행기**: 무장애 구간을 둔 복수 장애 연속 실행, 감시자·Worker·승인 모사 상시 기동, 실험기 상태(SSM 원복) 장애 사이 처리
- [x] **P9-02 측정과 보고서**: 장애당 사람 개입(수동 기준선 대비), 자동 처리율, MTTD·MTTR, 잘못된 자동 조치, 상관·오탐, 기동 직후 과거 장애 재감지 재발 여부

### Phase 9 완료 조건

- [x] (EXP-0015: 사람 개입 장애당 0.67회 vs 수동 기준 2회, 자동 처리율 0.33, MTTR 109.2·109.8 s, 오조치 0, 무장애 오탐 0) 테스트베드 장애에서 장애당 사람 개입 횟수·자동 처리율·MTTR을 수동 기준선 대비 정량 제시

---

## Phase 10 — 설정 드리프트 복원과 자율 조치 가드 (#141, 완료 EXP-0016)

| 항목 | 내용 |
| --- | --- |
| 목표 | runbook이 덮지 않던 원인군(설정 변경으로 인한 풀 축소)을 자동 복원으로 확장하고, 서명 혼합 시 자율 조치 차단 (Phase 9 병목 대응) |
| 선택 근거 | runbook 선택 = 원인 서비스·신호 일치 + 적용 조건 확인. 현재 SSM 풀 크기 < 기준값 10 = 설정 드리프트 → 값을 복원, 기준값 = 커넥션 점유 → 상향 |
| 자율도 가드 | L3는 같은 서명에서 같은 runbook의 검증 완료(VERIFIED) 이력이 있을 때만. 서명이 같아도 다른 원인군의 이력으로 자율 조치 미실행 |
| LLM | 0건 |
| 측정 규모 | S10 2회 + S03 2회, 17분, 1회 |

```mermaid
flowchart LR
    F["원인 서비스·신호 일치"] --> C{"SSM 풀 크기"}
    C -->|< 기준값 10| R["설정 드리프트 복원<br/>2 → 10"]
    C -->|기준값 10| U["풀 크기 상향<br/>10 → 20"]
    R --> V{"확인"}
    U --> V
    V -->|정상화| OK["VERIFIED"]
    V -->|실패| RB["되돌림 → 호출"]
    N["같은 서명·같은 runbook 검증 이력"] --> L3["L3 자율"]
    N -.없음.-> L2["L2 승인"]
```

### 작업

- [x] **P10-01 설정 드리프트 복원 runbook**: 적용 조건 `below` 추가(SSM 값 수치 비교), 기준값 미만이면 값 복원, 목록 첫 자리에서 선택
- [x] **P10-02 자율 조치 가드**: 반복 서명 자율 조치(L3)에 같은 서명·같은 runbook 검증 이력 조건 추가 (서명 혼합 방지)
- [x] **P10-03 측정과 보고서**: S10·S03 혼합 시험, 사람 개입·자동 처리율·MTTR·오조치, 대표 원인 오분류 발견

### Phase 10 완료 조건

- [x] (EXP-0016: S10 복원 2회 VERIFIED, 같은 신호에서 상향 runbook과 충돌 0, 오조치 0, S03 반복 서명이 가드로 L2 승인) 설정 드리프트 원인 자동 복원, 같은 서명의 다른 원인군 이력으로 자율 조치 미실행
- [x] 대표 원인 오분류(S03 2회차 llm-provider 지연)를 측정 결과와 함께 기록

---

## Phase 11 — 대표 원인 안정성과 자율 조치 이력 최신성 (#143, 완료 EXP-0017)

| 항목 | 내용 |
| --- | --- |
| 목표 | 첫 알림·잔여 지연이 대표 원인을 선점하는 문제를 포화 근거 우선 원칙으로 줄이고, 자율 조치 이력의 최신성을 반영 (Phase 10 발견 대응) |
| 대기 규칙 | 대표 서명에 포화 근거가 없으면 대표 감지 후 60초까지 계획 보류. 포화 근거 도착 시 즉시 진행, 없으면 호출 |
| 자율 조치 | L3 = 충분 + 반복 + 같은 서명·runbook의 가장 최근 실행 결과 VERIFIED |
| 측정 | S03 2회, MTTD·MTTR·사람 개입·오조치, 시험 실패 원인 3건 기록 |
| LLM | 0건 |
| 측정 규모 | 장애 2건, 12분, 유효 시험 1회(전체 3회 중 2회 무효·중단) |

```mermaid
flowchart LR
    A["장애 알림"] --> L["대표 원인<br/>근거 순위 (포화 > 오류 > 지연)"]
    L --> C{"포화 근거 존재"}
    C -->|있음| P["즉시 계획"]
    C -->|없음| W["60초 대기<br/>포화·오류 근거"]
    W --> P
    P --> G{"같은 서명·runbook<br/>최근 결과 VERIFIED"}
    G -->|예| L3["L3 자율"]
    G -->|아니오| L2["L2 승인"]
```

### 작업

- [x] **P11-01 포화 근거 우선 대기**: 대표 서명의 근거 등급이 포화 미만이면 계획 보류(상한 `evidence_window`)
- [x] **P11-02 자율 조치 이력 최신성**: 같은 서명·runbook의 가장 최근 실행 결과가 VERIFIED일 때만 L3 허용
- [x] **P11-03 측정과 보고서**: S03 2회, 사전 예열 조건, 시험 중단·무효 원인 기록

### Phase 11 완료 조건

- [x] (EXP-0017: S03 2회 모두 포화 근거가 대표, 반복 S03 L3 사람 개입 0·MTTR 122.6 s, 오조치 0, 사람 개입 0.5회/장애) 대표 선점 완화와 자율 조치 최신성 조건을 측정으로 확인
- [x] 무효·중단 시험 2건의 원인(준비 타임아웃, DB 복구) 기록

---

## Phase 12 — runbook 정의 변경 추적 (#145, 완료 EXP-0018)

| 항목 | 내용 |
| --- | --- |
| 목표 | 정의(값·적용 조건·등급)를 바꾼 뒤 과거 검증 이력으로 L3 자율 조치되는 공백 제거 (Phase 11 한계) |
| 지문 | 조치 시점 runbook 정의 SHA-256(`runbook_fingerprint`, V0013). 이름·서비스·신호·조치·되돌림·적용 조건·등급·영향 범위·확인 시간 |
| 자율 조치 | L3 = 충분 + 반복 + 같은 서명·runbook의 가장 최근 실행 결과 VERIFIED + 정의 지문 일치 |
| LLM | 0건 |
| 측정 규모 | 회귀 S03 2회, 10.7분. 정의 변경 차단은 단위 테스트 |

```mermaid
flowchart LR
    R["조치 계획"] --> F["정의 지문 계산<br/>SHA-256"]
    F --> Q{"최근 실행<br/>VERIFIED + 지문 일치"}
    Q -->|예| L3["L3 자율"]
    Q -->|아니오| L2["L2 승인"]
    F --> S["조치 기록에 지문 저장"]
```

### 작업

- [x] **P12-01 정의 지문 저장**: 마이그레이션 V0013, 조치·전이 저장소 매핑
- [x] **P12-02 L3 조건에 지문 일치 추가**: 최근 결과 조회에 지문 비교
- [x] **P12-03 회귀 시험·보고서**: S03 2회, DB 지문 기록 확인, 정의 변경 L2 회귀 테스트

### Phase 12 완료 조건

- [x] (EXP-0018: 신규 L2 승인 → 반복 L3 자율, MTTR 109.1·99.5 s, 오조치 0, 두 조치 지문 동일) 정의 지문 저장과 자율도 회귀
- [x] 정의 변경 시 L2 회귀 단위 테스트

---

## Phase 13 — 자기 해소 호출 억제와 감시 재연결 (#147, 완료 EXP-0019)

| 항목 | 내용 |
| --- | --- |
| 목표 | 조치 없이 정상화되는 장애의 불필요한 호출 억제(사람 호출 정밀도)와, DB 단절로 감시가 끊기던 문제 해결 |
| 자기 해소 | runbook 없는 원인은 계획 시점부터 120초까지 신호 정상 재확인. 정상 = VERIFIED(`SIGNALS_NORMAL`, 호출 없음), 계속 이상 = 호출 |
| 감시 재연결 | `watch`·`work`가 DB 연결 오류 시 지수 백오프(1·2·4·8·10초) 재연결, 같은 run_id 유지. 기준선 재학습 |
| 인프라 검토 | trace 저장(256MB 회전 유지), 모델 예열(시험 조건), 호스트 절전(실험 도구), Docker 컨텍스트(colima) 정리 |
| LLM | 0건 |
| 측정 규모 | 지연 60초·150초 각 1회, 4.5·5분 |

```mermaid
flowchart LR
    F["장애 (runbook 없음)"] --> N{"신호 정상"}
    N -->|정상| C["VERIFIED<br/>SIGNALS_NORMAL<br/>호출 0"]
    N -->|이상| W["120초까지 재확인"]
    W -->|정상| C
    W -->|계속 이상| P["PAGED<br/>사람 호출"]
    D["DB 단절"] --> R["지수 백오프 재연결<br/>같은 run_id"]
```

### 작업

- [x] **P13-01 자기 해소 확인**: 조치 없는 원인의 신호 정상 재확인 상한(`--resolution-window-seconds`), 정상 시 호출 없이 VERIFIED
- [x] **P13-02 감시 재연결**: `watch`·`work` DB 단절 백오프 재연결, 인프라 선택지 문서화
- [x] **P13-03 측정과 보고서**: 자기 해소·지속 각 1회, 조치 자동과 자기 해소 구분 집계

### Phase 13 완료 조건

- [x] (EXP-0019: 자기 해소 60초 = 호출 0·VERIFIED, 지속 150초 = 호출 1) 자기 해소 장애 호출 억제와 지속 장애 호출 유지
- [x] 조치 자동과 자기 해소 확인을 분리한 집계·정의 명시
- [x] DB 단절 재연결 단위 테스트

---

## Phase 14 — 사전 승인 runbook의 자율 조치 (#149, 완료 EXP-0020)

| 항목 | 내용 |
| --- | --- |
| 목표 | 되돌림 가능·서비스 범위 조치를 운영자가 사전 승인하면 신규 원인도 승인 없이 실행 (자동 처리율 상한 완화) |
| 사전 승인 | runbook `requires_approval = false` + `rollback` 존재(불변식) + 서비스 범위 |
| 자율도 | 충분 + 사전 승인 + (이력 0건 또는 최근 VERIFIED) = L3, 최근 실행 실패·정의 지문 불일치 = L2, 근거 부족 = L1 |
| LLM | 0건 |
| 측정 규모 | S03 2회, 11.8분, 1회 |

```mermaid
flowchart LR
    S["충분 근거"] --> P{"사전 승인<br/>+ rollback + 서비스 범위"}
    P -->|아니오| A["L2 승인"]
    P -->|예| H{"최근 실행"}
    H -->|이력 0건| L3["L3 자율"]
    H -->|VERIFIED·지문 일치| L3
    H -->|실패·지문 불일치| A
```

### 작업

- [x] **P14-01 사전 승인 runbook**: `requires_approval` 필드·카탈로그, 되돌림 가능·서비스 범위 조건
- [x] **P14-02 가드**: 최근 실행 (상태, 지문) 조회 포트, 최신 실패·지문 불일치 L2, `reversible ⇒ rollback` 불변식
- [x] **P14-03 측정과 보고서**: S03 2회, 승인 요청 0건·오조치 0

### Phase 14 완료 조건

- [x] (EXP-0020: 신규 S03 L3 승인 요청 0·MTTR 133.6 s, 반복 S03 L3·MTTR 113.8 s, 사람 개입 0, 오조치 0) 사전 승인 runbook의 신규 원인 자율 조치
- [x] 최신 실패 → L2, rollback 누락 → 기동 오류 단위 테스트

---

## Phase 15 — 시험 사전 점검과 클라이언트 오류 호출 정밀도 (#151, 완료 EXP-0021)

| 항목 | 내용 |
| --- | --- |
| 목표 | 장기 시험 전 환경 실패 조기 판별 도구와, 정상 업무 조건(4xx)의 불필요 호출 0 확인 |
| 사전 점검 | `make exp-preflight`: JVM 서비스·llm-provider·DB 2종·Prometheus·Ollama·모델 별칭. 실패 = 종료 코드 1 |
| 정밀도 | ERROR_RATIO = 5xx만 집계 → 무효 입력·쿼터 초과에서 알림·Incident·호출 0 |
| LLM | 0건 |
| 측정 규모 | S01·S02 각 1회, 9.7분 |

```mermaid
flowchart LR
    P["make exp-preflight"] --> C{"스택·DB·모델·Prometheus"}
    C -->|실패| F["종료 코드 1<br/>조치 힌트"]
    C -->|통과| T["시험 실행"]
    T --> A["S01 4xx · S02 429"]
    A --> Z["알림 0 · 호출 0"]
```

### 작업

- [x] **P15-01 사전 점검 도구**: `experiments/tools/preflight.py`, `make exp-preflight`, 실패 시 힌트·종료 코드
- [x] **P15-02 호출 정밀도 확인**: S01·S02 시험, 알림·Incident·호출·조치 0 확인
- [x] **P15-03 문서**: 실험 가이드 실행 방법, 보고서

### Phase 15 완료 조건

- [x] (EXP-0021: 알림 0·Incident 0·사람 호출 0, 조치 0) 클라이언트 오류에서 불필요한 호출 0
- [x] 사전 점검 도구가 실패를 종료 코드로 알리고 조치 힌트 출력

---

## Phase 16 — 대규모 통합 배치 10장애 (#169, 완료 EXP-0029)

| 항목 | 내용 |
| --- | --- |
| 목표 | 장애 유형 5종 × 2회 연속 실행에서 자동 조치·호출 정밀도·MTTR·오조치 유지 확인 |
| 범위 | S10·S03·S06·S01·S02 각 2회, 10장애 연속 |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS, 장애 사이 잠잠 90 s |
| LLM | 0건 |
| 측정 규모 | 10장애, 48분 |

```mermaid
flowchart LR
    S10["S10 ×2<br/>L3 복원"] --> S03["S03 ×2<br/>L3 상향"]
    S03 --> S06["S06 ×2<br/>호출"]
    S06 --> C["S01·S02 ×2<br/>Incident 0"]
    C --> M["사람 개입 2/10<br/>오조치 0"]
```

### 작업

- [x] **P16-01 10장애 배치 실행**: 사전 점검·예열·절전 방지, 10장애 연속
- [x] **P16-02 측정·보고서**: 자동 조치 4/4(조치 대상), 호출 2, 오조치 0, S01·S02 Incident 0

### Phase 16 완료 조건

- [x] (EXP-0029: 조치 대상 6건 중 자동 4·호출 2, 사람 개입 0.20/장애, MTTR 중앙 123.2 s, 오조치 0, S01·S02 Incident 0) 10장애 규모에서 자동 조치·호출 정밀도 유지
- [x] 주입 해제·SSM 원복 확인(hold 비활성, 풀 10)

---

## Phase 17 — 부정·보류 결론 재검토 후속과 목표 격차 해소 (제안, EXP-0109·ADR-0083)

| 항목 | 내용 |
| --- | --- |
| 목표 | PROJECT.md 해결 과제 A~E·1차 지표 대비 격차(평가 시나리오 5/14, RCA Top-1·MRR 미측정, 가설 재현 검증 미구현)와 EXP-0109가 드러낸 운영 결함(Floci 재시작 소실, 키·백업 단일 호스트) 해소 |
| 근거 | `docs/experiments/0109-negative-conclusion-review.md`, `docs/decisions/0083-negative-conclusion-review.md` |

### 작업

- [ ] **P17-01 Floci 저장 모드 `persistent` 적용**: 재시작·SIGKILL 뒤 SSM 변경값·큐 메시지 보존
- [ ] **P17-02 백업 다중 수신자와 키 보관 매체 절차**: 수신자 2개 암호화, 키 매체만으로 복원, 물리 독립 매체 연결 시 같은 시험 재실행
- [ ] **P17-03 RCA Top-1·MRR 지표**: 후보 순위 출력과 평가기 지표, 정답 183개 재생
- [ ] **P17-04 미구현 시나리오 확장**: S04·S05·S07·S08·S09 중 2개 이상, 메커니즘 이름 기준 주입
- [ ] **P17-05 가설 재현 검증 최소 기능(D)**: S03·S06 쌍에서 가설 주입·대안 가설 비교·판정 자동 실행
- [ ] **P17-06 검색 재평가**: 동점 처리 고정, 신뢰구간, 임베딩 클라이언트 경로 명시, 짧은 질의 RRF 이득 재판정
- [ ] **P17-07 네트워크 수준 주입 수단 결정**: `tc netem` 사이드카와 Toxiproxy를 같은 서비스 경로에서 비교 후 `proposed` ADR
- [ ] **P17-08 운영 문서 정합**: tech-adoption 표와 ROADMAP 게이트 표의 채택 상태 일치

### Phase 17 완료 조건

- [ ] P17-01: 재시작·SIGKILL 시험에서 SSM 변경값·큐 메시지 보존 3/3, 초기화 훅 재실행에도 변경값 유지
- [ ] P17-02: 키 매체만으로 복원한 table·행이 기본 경로 복원과 일치, 결과 보고서 기재
- [ ] P17-03: 시나리오별 Top-1·MRR 보고, 평가기 단위 시험 통과
- [ ] P17-04: 시나리오당 3회 이상 실행, reset·TTL 확인, 오분류·보류 비율 보고
- [ ] P17-05: 사람 개입 없이 가설 주입→비교→판정 1쌍 완료, 기록 첨부
- [ ] P17-06: 부트스트랩 신뢰구간 병기, 짧은 질의 RRF 이득 재판정 결과 기록
- [ ] P17-07: 같은 서비스 경로 비교 측정 후 ADR 상태 `proposed`(채택은 사용자 승인 뒤)
- [ ] P17-08: 두 문서의 Redis·Tempo·Loki·pgvector 상태 일치

---

## 이후 Phase (ADR-0015 방향)

- 다음 Phase는 승인 경로(EXP-0031·0032)와 대규모 배치(EXP-0029) 기준으로 결정. 1순위: 제공자 지연 부하·여유 재측정. 2순위: 근거 대기 표본 확대, 실사용 질의·10만 건 검색 재측정
- 인프라 고도화(초기 계획의 Phase 8 항목, 현 Phase 8은 조치 자동화): 측정 근거 기반으로 각 Phase 안에서 판단 (기술 게이트 표 상향 조건)
- 장애 재현 검증(초기 계획의 Phase 7 D 항목): 검증 단계의 선택 기능으로 Phase 9 측정에 필요 시 포함

---

## 기술 게이트 현황

- 게이트 기술: `docs/decisions/`의 `status: accepted` ADR 이후에만 의존성 추가 가능
- 검출 패턴: `tools/guardrails/guardrails.py`
- 상향 순서: `docs/guides/tech-adoption.md` 기술 단계표, 한 단계씩 (AGENTS.md R13)

| 기술 | 상태 | ADR | 재검토 시점 |
| --- | --- | --- | --- |
| Java 21, Spring Boot, Python, FastAPI, PostgreSQL, OpenTelemetry, Prometheus, Grafana, Docker Compose, JUnit, Pytest | 초기 채택 (PROJECT.md §12.1) | ADR-0001 | — |
| AWS 에뮬레이터(Floci), AWS SDK — SQS·SSM 한정 | 채택 | ADR-0002 | 다른 AWS 서비스 필요 시 |
| 로컬 LLM(호스트 Ollama) + llm-provider 프록시 | 채택 | ADR-0003 | 에이전트 정답 품질 실험 착수 시: 툴 호출 성공률 0.9 미만(EXP-0001 2차: 0.67) 또는 출력 일치율 1.0 미만 |
| usage-service 저장: Spring `JdbcClient`, Flyway | 채택 | ADR-0004 | 쿼터 행 잠금 대기 p95 측정 시 (S04) |
| llm-gateway 제공자 호출(JDK `HttpClient`), 시작 시 SSM 1회 조회, SQS 직접 발행, 이벤트 스키마 검증(networknt, 테스트 한정) | 채택 | ADR-0006 | SSM 값 변경 실험 등재 시(주기 갱신), 발행 실패가 실험 해석을 바꾸는 경우(Outbox, Phase 5) |
| Trace 저장소 (Collector file / Jaeger / Tempo) | Collector file exporter (L0) | ADR-0005·0016 | ADR-0016(EXP-0022): 누락 0·재구성 5.5 s·890MB 검색 23 s로 조건 미충족. 다중 사용자·보존 요구 측정 시 |
| Java 계측: OpenTelemetry Java agent 자동 계측 + 수동 GenAI·SQS span | 채택 | ADR-0011 | agent의 messaging semconv 새 이름 기본 지원 시(수동 SQS span 제거), agent 기동 지연·메모리의 실험 지표 영향 측정 시 |
| intelligence 저장: PostgreSQL `intelligence` DB(psycopg), 자체 SQL 마이그레이션 실행기 | 채택 | ADR-0013 | 마이그레이션 파일 20개 초과·backfill·분기 병합 필요 시(Alembic), P1-08 Recall@k·False Merge Rate 한계 확인 시(검색 L1) |
| Testcontainers | 게이트 (ADR-0004 미도입) | — | ADR-0016: CI 미사용, 통합 시험 간섭 0건 |
| Kafka, Redis | 게이트 | — | ADR-0016: 알림 2,000건/s 유실 0·Worker 재개 성공(EXP-0011). 측정 범위에서 미충족 |
| pgvector | 채택 (ADR-0019) | ADR-0019 | 짧은 질의 RRF +0.065(EXP-0028). 임베딩 실패 시 전문 대체 |
| Elasticsearch, Milvus | 게이트 | — | ADR-0017·0018·0019: 문서 질의 ES 0.817(전문 이하), 짧은 질의 ES 미측정. RRF 초과 시 |
| Neo4j | 게이트 | — | ADR-0016: 그래프 질의 요구 미측정(모델·시험 없음) |
| LangGraph, Multi-Agent, MCP SDK, LLM SDK | 게이트 | — | Phase 4 완료(EXP-0010): PostgreSQL 실행 상태로 운영(§11.2 기준 미충족). 해당 기준 충족 시 |
| Temporal | 게이트 | — | ADR-0016: 강제 종료 후 재개 성공(EXP-0010). 장기 타이머 요구 미측정 |
| Langfuse, DeepEval | 게이트 | — | 자체 기록·평가 방식의 한계 확인 후 |
| Toxiproxy, Chaos Mesh | 게이트 | — | ADR-0016: 네트워크 수준 장애(패킷 손실·DNS) 미시도. 해당 재현 요구 시 |
| k6 | 게이트 | — | ADR-0016: 자체 생성기 2,000건/s 수신 유지(EXP-0011). 채팅 경로 처리량 상한 미측정 |
| Kubernetes, Helm, Debezium, Terraform, Argo CD | 게이트 | — | Phase 8 완료(EXP-0014): 미도입. 단일 호스트 Compose 한계 측정 시 |
