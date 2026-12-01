# 실험과 평가 데이터 가이드

## 용어

| 용어 | 뜻 | 예 |
| --- | --- | --- |
| 시나리오 | 재현 대상 장애 유형 (S01~S14, PROJECT.md §4.3). 정의 위치 `evaluation/scenarios/` | S03 |
| 주입 메커니즘 | 장애 발생 실제 구현 방식. 시나리오 하나에 메커니즘 여러 개 가능 | `llm-provider latency_ms=3000`, `db.connection-hold connections=10` |
| 실행(run) | 시나리오 1회 실행. `run_id`는 시나리오가 드러나지 않는 무작위 ID | `r-20261127-7f3a` |

## 데이터 위치와 접근 규칙

| 위치 | 내용 | 분석 Agent 접근 | git |
| --- | --- | --- | --- |
| `experiments/runs/<run_id>/` | 관측 데이터: 부하 결과, 로그, 메트릭, trace export | 가능 (Agent 입력) | 무시 (용량) |
| `evaluation/scenarios/` | 시나리오 정의, 주입 조건, 기대 근본 원인 | **금지** | 커밋 |
| `evaluation/ground-truth/<run_id>.json` | 실행별 정답: 시나리오, 주입 시각, 파라미터, 근본 원인 | **금지** | 무시 |
| `docs/experiments/` | 사람용 실험 보고서 | 미해당 | 커밋 |

## 정답 누출 경로 (AGENTS.md R4)

분석 Agent의 정답 열람 시 평가 결과 무효. 차단 대상:

| # | 경로 | 누출 예 | 차단 |
| --- | --- | --- | --- |
| 1 | 코드 참조 | `intelligence/`의 `evaluation/` 읽기·import | `make lint-guardrails` |
| 2 | 텔레메트리 라벨 | 장애 대상 시스템 로그·span 속성·메트릭 라벨·HTTP 헤더의 시나리오 ID·원인 이름 | 시나리오 ID는 `target-system/` 대상 guardrails 검사. 원인 이름("pool exhaustion" 같은 문자열의 의도적 로그 기록)은 리뷰. 라이브러리 기본 오류 메시지(예: Hikari `Connection is not available, request timed out`)는 실제 운영 환경에도 보이는 근거라 허용 |
| 3 | run_id·파일명 | `runs/S03-1/`처럼 이름에 시나리오 포함 | 무작위 ID |
| 4 | 시각 정보 | 실행 산출물의 주입 시작·종료 시각 | 정답 파일 한정 기록. 예외: 변경 기록(`changes.jsonl`)의 설정 변경 시각은 Phase 3 관측 입력(운영 환경 변경 이력과 같은 정보) → 원인 변경과 무관 변경을 같은 형식·같은 행위자로 함께 기록, 원인 여부 미기록 |
| 5 | 실행기 로그 | 실행기 자체 로그(`inject latency...`)의 관측 데이터 폴더 혼입 | 실행기 로그는 `evaluation/ground-truth/` 쪽 기록 |

## 실행 단계 (P0-13 실행기 기준)

```text
baseline (정상 부하) → inject (주입) → hold (장애 유지) → remove (해제) → recover (회복 확인)
```

- 단계별 길이: 시나리오 정의에 기재 (형식: `evaluation/scenarios/README.md`)
- 모든 주입에 TTL 필수. 실행기 비정상 종료(SIGKILL 포함) 시 TTL 만료로 자동 해제
- 실행기의 `finally` 해제 호출 + 해제 성공 확인. SIGINT·SIGTERM도 같은 `finally` 경로

```mermaid
stateDiagram-v2
    [*] --> baseline: 정상 부하
    baseline --> inject: 주입 시작 (TTL 지정)
    inject --> hold: 주입 확인
    hold --> remove: 유지 시간 경과
    remove --> recover: 해제 확인
    recover --> [*]
    inject --> remove: 주입 실패
    hold --> remove: 실행기 오류
```

| 단계 시작 | 실행기 동작 | 정답 기록 사건 |
| --- | --- | --- |
| baseline 전 (사전 조건 있는 시나리오) | 사전 조건 적용(원래 값 기록), 대상 반영 확인(최대 30초). 실패 시 단계 진행 없이 중단(종료 코드 2) | `precondition_applied`, `precondition_verified` |
| baseline | 부하 시작 | `phase_started` |
| inject | 주입 요청(TTL = inject + hold + 여유 30초), 활성 확인 | `injection_applied`, `injection_active_verified` |
| hold | 활성 재확인 | `injection_active_verified` |
| remove | 해제 요청, 비활성 확인(GET) | `injection_removed` |
| recover | 비활성 재확인 | `injection_absence_verified` |
| recover 종료 | 진행 중 요청 완료 대기, 컨테이너 로그 수집, 실행별 trace 추출 | `load_drain_started` |
| 관측 수집 종료 후 | 사전 조건 원래 값 복원·반영 확인(최대 3회). 복원 흔적의 관측 구간 혼입 방지 목적의 수집 뒤 배치 | `precondition_restored` 또는 `precondition_restore_unverified` |
| 오류·신호·부하 작업 실패 | 단계 진행 중단, 미해제 주입 해제·확인(최대 3회) | `run_aborted`, `cleanup_removed` 또는 `cleanup_unverified` |
| inject 시작 + 무관 변경별 시드 결정 시각 (무관 변경 있는 시나리오) | 무관 변경 적용(원래 값 기록)·저장 값 확인. 단계 진행과 별도 작업 | `decoy_applied`, `decoy_verified` |
| 관측 수집 종료 후 (무관 변경 있는 시나리오) | 무관 변경 원래 값 복원·확인(최대 3회, 사전 조건 복원보다 먼저) | `decoy_restored` 또는 `decoy_restore_unverified` |

- 관측 구간: 단계와 무관한 고정 길이(`[load] window_seconds`, 기본 10초) 시간 구간. 구간 경계 = 지표 스냅숏 시각(고정 주기)
- 단계 시작과 구간 경계가 같은 시각이면 단계 동작 먼저(주입 시각 지연 방지)
- 주입 요청 실패도 정리 대상: 요청 시도 시점부터 해제 목록 등록
- 해제 미확인 시 종료 코드 3, 정답 파일 `cleanup_verified: false`. 남은 주입은 TTL 만료까지 유지
- 사전 조건 복원 미확인 시 종료 코드 3, 정답 파일 `preconditions_restored: false`. 자동 만료 없음 → 다음 실행 전 수동 복원. 무관 변경도 같은 규칙(`decoys_restored`)

### 사전 조건 (precondition)

장애 주입과 별개로 실행 동안 유지하는 대상 설정. 평가 조건(학습·평가 분리 키)의 일부 (`docs/guides/evaluation.md` §4).

| 메커니즘 | 적용·복원 | 반영 확인 |
| --- | --- | --- |
| `ssm.parameter` | SSM Parameter Store(Floci `127.0.0.1:4566`) `GetParameter`로 원래 값 기록 → `PutParameter`(Overwrite). 복원 = 원래 값 `PutParameter` | 파라미터별 대상 지표. `/aiops/target/usage-service/db-max-pool-size` → usage-service `hikaricp_connections_max` 표본 전부 = 설정값 |

- SSM 접근: AWS JSON 1.1 HTTP API의 httpx 직접 호출(기존 의존성, 로컬 Floci 한정 요청 서명 생략). 새 SDK·CLI 의존성 0건
- 허용 파라미터: 반영 확인 지표가 정의된 이름 한정. 값 범위 1~50(대상 서비스 허용 범위), `db.connection-hold` 점유 수 ≤ 풀 크기 검사
- 정답 기록: 헤더 `preconditions`(메커니즘·파라미터), `preconditions_applied`(원래 값 포함), 적용·확인·복원 사건
- 관측 데이터 영향: 변경된 설정값 자체(예: 스냅숏의 `hikaricp_connections_max`)는 실제 운영 설정과 같은 관측 근거. 적용 시각은 baseline 이전, 복원은 관측 수집 이후

### 설정 변경 주입과 무관 변경 (Phase 3, S10)

시간상 가까운 무관 변경과 원인 변경의 구분 실험용 (ROADMAP P3-02, PROJECT.md §7). 구현: `experiments/src/aiops_experiments/runner/adapters/configuration_changes.py`.

| 구분 | 시나리오 키 | 적용 | 해제·복원 | 확인 |
| --- | --- | --- | --- | --- |
| 원인 변경 `config.parameter` | `[[injections]]` | inject 시작, 같은 단계 관리 API 주입 뒤 | remove 단계에서 원래 값 | 저장 값. 적용·복원 15초 경과 뒤 확인 시점(hold·recover)에 반영 지표(`hikaricp_connections_max`)도 확인 |
| 무관 변경 | `[[decoys]]` | inject 시작 + [`offset_min_seconds`, `offset_max_seconds`] 안 부하 시드 결정 난수 시각(무관 변경마다 독립, `--seed`·`SEED_BASE`로 실행별 변경) | 관측 수집 종료 후 원래 값 | 저장 값 |

- 원인 변경 대상: 실행 중 반영 파라미터 한정(현재 `/aiops/target/usage-service/db-max-pool-size`). 무관 변경 대상: 기동 시 1회 조회 파라미터 한정(chat-api·agent-orchestrator·llm-gateway timeout, usage-service `reservation-ttl`, `docs/architecture/target-system.md` §9) → 실행 중 대상 동작 불변. usage-service 무관 변경 = 원인과 같은 서비스, 서비스 일치만으로 구분 불가 조건
- 지표 확인 지연 이유: 반영 대기(조회 주기 최대 5초)를 단계 동작 안에서 기다리면 구간 경계 스냅숏 시각 지연. 무관 변경도 같은 이유로 단계 진행과 별도 작업
- 대상 쪽 TTL 없음(SSM 자동 만료 미지원): TTL 대신 복원 확인으로 수용(AGENTS.md R6, target-system.md §7). 해제 = 실행기 `finally` 복원·확인 + `run_batch.sh` 실행마다 독립 확인 + 정답 파일 원래 값 기록. SIGKILL 시 다음 실행 전 수동 복원 (사전 조건과 같은 처리)
- 정답 기록: 원인 변경 = `injection_applied` 응답(`name`, `value`, `original_value`, `version`, `changed_at`), 무관 변경 = 헤더 `decoys`(시각 구간과 실제 시각 `offset_seconds`), `decoys_applied`, `decoy_*` 사건
- 선행: `/aiops/target/usage-service/reservation-ttl` 파라미터 존재(Floci 초기화 스크립트 `PARAMETERS`, 기존 Floci는 초기화 스크립트 재실행 필요). 부재 시 무관 변경 적용 실패 → 실행 실패(정리 경로)
- 변경 기록(`changes.jsonl`): 실행기의 모든 SSM 변경(사전 조건·원인 변경·무관 변경과 각 복원) 1건 1줄. 형식: `contracts/events/configuration-change.v1.schema.json`. 실행 시작 시 빈 파일 생성(파일 부재 = 기록 도입 전 실행)

## 실행 방법

선행: `make up`, LLM 응답이 필요한 실행은 `make llm-up`. `run_batch.sh`는 실행 전 Docker VM 가용 메모리 확인(기본 1,024 MiB 미만이면 중단, `MIN_VM_FREE_MIB`), `resources.jsonl`에 `vm_free_mib`·`container_states`(재시작 횟수·OOM 종료) 기록. (종료 후 `make llm-down`). `run_batch.sh`는 실행 전후 llm-provider `/health/upstream` 확인, 실패 시 배치 중단(exit 4)·기록 `llm_unavailable`, 배치 동안 LLM 사용 잠금 보유.

| 명령 | 용도 |
| --- | --- |
| `make exp-run SCENARIO=evaluation/scenarios/S06-provider-latency.toml` | 실험 1회 (주입 대상 URL 기본값: llm-provider `127.0.0.1:8090`, usage-service `127.0.0.1:8083`) |
| `make exp-run SCENARIO=<파일> PHASE_SECONDS=20 RPS=1` | 모든 단계 길이·RPS 일괄 변경 (확인 실행) |
| `make exp-preflight` | 시험 사전 점검: JVM 서비스·llm-provider·PostgreSQL·intelligence DB·Prometheus·Ollama·모델 별칭. 실패 = 종료 코드 1, 조치 힌트 출력. 장기 시험 전 실행 |
| `make exp-load RPS=1 DURATION=60 SEED=42` | 주입 없는 단독 부하 |
| `experiments/tools/run_batch.sh -n 2 -l <기록 파일> <시나리오 파일>...` | 시나리오 목록 반복 실행(기본 `PHASE_SECONDS=20 RPS=1`), run_id·종료 코드·주입 해제와 SSM 복원 독립 확인(`experiments/tools/ssm_restore_check.py`: `changes.jsonl` 항목별 실행 전 값 = 현재 값)·실행 간 실제 대기 기록, 실행별 자원 표본(`resources.jsonl`). 형식: `docs/guides/evaluation.md` §5 |
| `make exp-summary RUNS="r-… r-…" [TRACES=infra/otel/output/traces.jsonl]` | 실행 결과 요약: 단계별 성공률·오류 코드·지연, 회복 시간, 반복 실행 집계, 단계별 엣지 오류 trace의 가장 깊은 오류 span(원인 위치) 집계. trace 입력: 실행별 `traces.jsonl.gz` 우선, 없으면 `TRACES` 전역 파일의 실행 구간 span (평가 도구, 정답 파일 사용. `--ground-truth-dir`·`--invalidated-runs`로 경로 변경, 사후 무효 실행은 회복 통계 제외) |
| `uv run --project experiments --locked python experiments/tools/extract_run_traces.py [run_id ...]` | 기존 실행의 `traces.jsonl.gz` 보충 추출(추가 전용, 이미 있으면 건너뜀). Collector 파일 범위 밖 실행은 `uncovered` |

사전 점검 = 긴 시험 전 환경 실패 조기 확인 절차. 절전 방지(`caffeinate -dimsu`)·모델 예열·DB 준비 미확인 시험 무효 사례: EXP-0017 시험 1(절전), 시험 2(DB 복구), EXP-0019(콜드스타트).

회복 시간 기준: 해제(remove) 시작부터 연속 5건이 성공이고 지연 ≤ baseline p95 × 1.5가 되는 첫 요청까지의 시간. 끝까지 미충족이면 미회복.

| 종료 코드 | 뜻 |
| --- | --- |
| 0 | 완료 |
| 1 | 실행 실패 (정리 경로 수행) |
| 2 | 시나리오 거부 (형식 오류, 미구현 메커니즘, 실행 산출물 미생성) 또는 사전 조건 적용·반영 확인 실패(단계 진행 없음, 복원 시도) |
| 3 | 주입 해제 미확인 또는 사전 조건·무관 변경 복원 미확인 |
| 130 | 신호 중단 (정리 경로 수행) |

## 실행 산출물

| 위치 | 파일 | 내용 |
| --- | --- | --- |
| `experiments/runs/<run_id>/` | `load.jsonl` | 요청 1건당 1줄: `ts`, `window`, `status`, `latency_ms`, `error_code`, `request_id`, `lag_ms` |
| | `run.json` | 실행 시작·종료 시각, 고정 길이 구간 시각, RPS·시드·대상 URL, 기록 건수 |
| | `metrics/b<n>-<서비스>.prom.gz`, `metrics/snapshots.jsonl` | 구간 경계(고정 주기)마다 서비스 5개 `/actuator/prometheus` 원문(gzip)과 수집 결과. ADR-0014 이전 실행은 `.prom`(평문). 읽기: `aiops_experiments.artifact_files`(두 형식 모두) |
| | `logs/<서비스>.log` | 실행 구간 컨테이너 로그 (`docker compose logs --since --until --timestamps`) |
| | `traces.jsonl.gz` | 실행 구간 [started_at − 5초, ended_at + 30초]에 시작한 span. Collector 출력(`infra/otel/output/traces.jsonl`, 회전 파일 `traces-*.jsonl`)에서 실행 종료 시 추출, OTLP JSON 줄 형식(ResourceSpans 단위) 유지 (ADR-0014) |
| | `resources.jsonl` | `run_batch.sh` 실행 한정(`make exp-run` 단독 실행은 미기록, ROADMAP P3-00). 실행기 시작 직전(`point` `start`)·종료 직후(`end`) 2줄: `at`(조회 시작 UTC), `host_load_avg`(1·5·15분), `host_cpus`, `containers`(Compose 프로젝트 `aiops` 실행 중 컨테이너의 `docker stats --no-stream` `{{json .}}` 원문: `Name`, `CPUPerc`, `MemUsage`, `MemPerc`, `NetIO`, `BlockIO`, `PIDs`), 조회 실패 시 `error`. 실험 환경 교란(동시 작업·자원 경합) 판단 근거, 시나리오 정보 미포함 |
| | `changes.jsonl` | 실행기가 수행한 SSM 변경 1건 1줄(변경 시각, 대상 서비스, 항목, 이전·이후 값, 버전, 행위자). 원인 여부 미기록 |
| `evaluation/ground-truth/<run_id>.json` | — | 시나리오 ID, 기대 원인, 주입 메커니즘·파라미터·TTL, 사전 조건과 원래 값, 단계↔구간 대응, 사건 시각, 실행기 로그, 입력 종류 집계, trace 추출 결과(span 수, Collector 기록 대기) |

- 구간 id `w1`~`wN`: 순서 기반 중립 이름, 단계와 무관한 고정 주기 경계. 단계 시각과 구간별 겹치는 단계 목록은 정답 파일(`events`, `window_phases`) 한정
- 중단 실행의 정답 파일 `load_payload_counts`(발사 수)와 `load_record_count`(기록 수) 차이: 취소된 진행 중 요청은 미기록
- `error_code`: chat-api Problem 본문 `code`. 응답 미수신은 `CLIENT_TIMEOUT`(30초), `CLIENT_TRANSPORT_ERROR`
- 관측 로그 제외 대상: 주입 제어 요청(`/admin/` 경로) 접근 로그 줄. 제외 건수는 정답 파일 `observation` 항목. usage-service는 `/admin/**` 요청을 HTTP 지표·span에서도 제외 (ADR-0012)
- 무효 입력 종류(빈 내용, 공백, 길이 초과, 없는 에이전트)는 `load.jsonl` 미기록, 정답 파일 `load_payload_counts` 한정
- trace 추출 대기: Collector 배치·파일 기록 지연 흡수 목적. 종료 시각 ≥ `ended_at`인 span 기록 확인까지 최대 10초 대기 후 추출. 추출은 줄 단위 스트리밍(전역 파일 전체 적재 없음)
- 실행 구간 겹침(보충 추출 한정): 실행 간 대기 35초 미만 기존 실행은 끝 여유(30초)에 다음 실행 baseline span 포함 가능. 실행 종료 시 추출은 다음 실행 시작 전이라 미해당. 단계별 집계는 정답 단계 시각 기준이라 영향 미해당
- 자원 표본 시각: `start`는 실행기 기동 전(사전 조건 적용·`run.json` `started_at` 이전), `end`는 실행기 종료 후(trace 추출 이후). 실행 중간 변화는 지표 스냅숏(`metrics/`) 한정. `docker stats --no-stream` 1회 약 2초(CPU 사용률 = 조회 구간 평균)
- 자원 표본 해석: macOS(Docker Desktop, colima)의 `host_load_avg`·`host_cpus`는 호스트 macOS 값, `MemUsage` 분모는 컨테이너 VM 메모리. 분석 DB(`intelligence-db`)도 `aiops` 프로젝트 컨테이너라 표본 포함 → 실행 중 분석 작업 여부 확인 가능

## 부하 생성기

| 항목 | 결정 | 근거 |
| --- | --- | --- |
| 발사 방식 | 열린 루프: 요청 i 예약 시각 = 시작 + i / RPS, 응답 대기와 무관 | 닫힌 루프(동시성 고정)는 지연 증가 시 발사 속도도 감소 → 장애 구간 요청 수 축소(coordinated omission) |
| 결정성 | 시드 기반 메시지 선택, 요청마다 난수 2개 고정 소비 | 무효 입력 비율 변경과 무관한 같은 순서 |
| 대상 | 기본 워크스페이스 `...0001`, 에이전트 `assistant-plain`(`...0102`), 대화 8개 순환 | 툴 호출 없는 1단계 Run으로 LLM 호출 수 고정 |
| 연결 수 | 상한 없음(httpx `max_connections=None`), 응답 대기 30초 | 연결 풀 대기의 발사 지연 방지 (지연 주입 시 동시 요청 수 증가) |
| 자체 한계 측정 | `lag_ms`: 예약 시각 대비 실제 발사 지연 | 부하 도구 상향 조건 측정값 |

기술 단계: L0 표준 asyncio + httpx 스크립트. 게이트 기술 k6(ROADMAP 게이트 표)는 `lag_ms` p95 증가로 목표 RPS 미달 확인 시 ADR로 검토 (`docs/guides/tech-adoption.md` 부하 생성 표).

## 수치 보고 규칙 (AGENTS.md R3)

- 측정값마다 `run_id`(또는 원시 데이터 경로)와 재현 명령 병기
- 반복 실행 결과는 평균 단독 금지. 실행 횟수, 최소·최대(또는 p50·p95) 병기
- 합성 데이터 결과와 실제 주입 실험 결과 구분 (PROJECT.md §13.1)
- 장애 분석 품질 실험과 시스템 처리 성능 실험 분리 보고 (PROJECT.md §2.2)
