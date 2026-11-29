# 평가 가이드

Incident Intelligence 판정 결과의 채점 기준 (ROADMAP P1-06, P1-07, Phase 3 변경 추적 P3-03·P3-04). 지표 목록 원본: PROJECT.md §6.5·§17, 데이터 분리 원칙: PROJECT.md §13.2.

## 1. 구성과 격리

| 구성 요소 | 위치 | 입력 | 출력 |
| --- | --- | --- | --- |
| 분석 시스템 | `intelligence/` | `experiments/runs/<run_id>/` 관측 데이터 | 판정 내보내기 JSONL (Phase 1부터 공유 계약: `contracts/events/judgment-export.v1.schema.json`) |
| 평가기 | `evaluation/` (uv 프로젝트 `aiops-evaluation`, 패키지 `aiops_evaluation`) | 판정 JSONL, `evaluation/ground-truth/<run_id>.json` | 평가 보고 JSON |

- 의존 방향: 평가기 → 판정 JSONL 읽기 한정. 분석 시스템의 평가기·정답 참조 금지 (AGENTS.md R4, `make lint-guardrails`)
- 평가기 외부 의존: 표준 라이브러리 한정. LLM 미사용 (AGENTS.md R5)
- 선택 필드(`root_cause_candidate`·`evidence_ref` a7 근거, `match_score` a4 검색 점수): 평가기 채점 미사용, 필수 필드만 있는 Phase 1 줄과 호환
- 계약 검사: 생산자(`intelligence/tests/test_judgment_export_contract.py`)와 소비자(`evaluation/tests/test_judgment_contract.py`)가 각각 스키마 파일 기준으로 시험. 시각 해석 규칙은 `contracts/fixtures/iso8601-timestamps.json` 공통 벡터

```mermaid
flowchart LR
    RUNS[experiments/runs<br/>관측 데이터] --> II[intelligence<br/>판정]
    II --> J[판정 JSONL]
    J --> EV[aiops_evaluation]
    GT[evaluation/ground-truth<br/>정답] --> EV
    EV --> R[평가 보고 JSON]
```

```bash
uv run --project evaluation python -m aiops_evaluation \
  --judgments <판정.jsonl> --ground-truth-dir evaluation/ground-truth [--split train|eval|all] \
  [--grace-seconds <초>] [--out <보고.json>]
# 또는
make eval JUDGMENTS=<판정.jsonl> SPLIT=all|train|eval [OUT=<보고.json>]
```

`--judgements`는 `--judgments`의 이전 철자 별칭 (사용 중단 예정, 사용 시 표준 오류에 안내).

| 종료 코드 | 뜻 |
| --- | --- |
| 0 | 완료 |
| 2 | 입력 오류 (판정 파일 부재, 필수 필드 누락·형식 오류, 방식(`method`) 혼합, 정답 파일 형식 오류) |

## 2. Event 정답 라벨

| 순서 | 조건 | 라벨 |
| --- | --- | --- |
| 1 | 정답 파일 부재, 시작 전 실패, `status ≠ completed`, `cleanup_verified ≠ true` | 채점 제외 (`excluded_runs`에 사유) |
| 2 | 정답 구간 밖 Event | `NOISE` |
| 3 | 정답 구간 안 Event, 정책 거절 시나리오(S01·S02) | `POLICY` |
| 4 | 정답 구간 안 Event, 그 밖 시나리오 | 원인 라벨 = 시나리오 ID (`S03`, `S06`) |

- 정답 구간: `inject` 단계 시작 ≤ `observed_at` < `remove` 단계 시작 + 유예
- 단계 시각: 정답 파일 `events`의 `phase_started` 기록. 기록 부재 시 `started_at` + 계획 오프셋
- 유예 기본값 = 실행별 부하 생성기 응답 대기 상한: 정답 파일 `load.client_timeout_seconds`(실행기가 기록, 현재 30초). `remove` 직전 발사 요청의 오류 기록 시각 흡수. 기록 도입 전 실행은 30초(당시 상한과 같음). `--grace-seconds`로 전체 실행에 같은 값 강제
- 원인 라벨 = 시나리오 ID: 같은 시나리오의 파라미터 변형(S06 12초·15초·20초)은 같은 근본 원인
- 정책 거절 판정 근거: 시나리오 정의(PROJECT.md §4.3 S01 정상 입력 오류, S02 정상 비즈니스 정책 거절). 판정 JSONL의 `category` 미사용 (채점 대상 출력과 정답의 분리)

```mermaid
stateDiagram-v2
    [*] --> 제외: 정답 없음·무효 실행
    [*] --> 구간판정: 유효 실행
    구간판정 --> NOISE: 정답 구간 밖
    구간판정 --> POLICY: 구간 안, S01·S02
    구간판정 --> 원인라벨: 구간 안, 그 밖 시나리오
```

## 3. 지표 정의

### 3.1 Incident 재구성

- Incident = 판정 JSONL의 같은 `incident_id` Event 묶음 (`incident_id` null Event 제외)
- Incident 실행 = 가장 이른 Event의 `run_id`. 분리(train·eval) = 그 실행의 분리
- Incident 원인 = 소속 Event 라벨 다수결, 동률 시 가장 이른 Event 라벨
- 예측 반복 = `decision = REPEAT` Event 보유 Incident, 연결 대상 = 그 Event의 `repeat_of`

### 3.2 지표 표

| 보고 키 | 지표 | 정의 | 분모 0 |
| --- | --- | --- | --- |
| `repeat.precision` | 반복 판정 Precision | TP / 예측 반복 Incident 수 | null |
| `repeat.recall` | 반복 판정 Recall | TP / (TP + FN) | null |
| `false_merge.rate` | False Merge Rate (Incident 내) | 정답 라벨 2종 이상 Incident 수 / Incident 수 | null |
| `issue_false_merge.rate` | False Merge Rate (반복 연결 묶음) | 원인 2종 이상 묶음 수 / Incident 2개 이상 묶음 수 | null |
| `coverage.rate` | Coverage | 결정(NEW·REPEAT·ATTACHED·IGNORED) Event 수 / Event 수. 그 밖 값(a7 근거 부족 판단 보류 `DEFERRED` 등)은 보류, 값별 건수 `coverage.deferred_decisions` | null |
| `processing_time.p95_ms` | P95 처리 시간 | `processing_ms` 95번째 백분위수(nearest-rank: 오름차순 ceil(0.95 × n)번째. `make exp-summary` 단계별 p95·회복 기준과 같은 정의). a7은 Event 근거 수집 시간 포함 | null |
| `llm_tokens` | 비용 | `llm_tokens` 합계 (Phase 1·a7 기대값 0) | 0 |
| `policy.policy_ignored_rate` | 정책 거절 구분 | `POLICY` Event 중 IGNORED 비율. 보조: POLICY 아닌 IGNORED 수, 원인 POLICY Incident 수 | null |

| 반복 판정 구분 | 조건 |
| --- | --- |
| TP | 예측 반복 ∧ Incident 원인이 원인 라벨(POLICY·NOISE 아님) ∧ 연결 대상 Incident 원인 동일 ∧ 연결 대상 실행 시작이 더 이름 |
| FP | TP 외 예측 반복 (다른 원인 연결, NOISE·POLICY Incident의 반복 판정, 판정 파일 밖 연결 대상) |
| FN | TP 외 정답 반복 |
| 정답 반복 | Incident 원인이 원인 라벨 c ∧ 더 이른 시작의 유효 실행에 c 라벨 Event 존재 |

- 반복 연결 묶음: `repeat_of` 연결의 연결 요소. S03 Incident와 S06 Incident의 같은 지문 연결(`504 UPSTREAM_TIMEOUT`) 같은 원인 혼합 검출 목적. Incident 경계 규칙(run 경계 = 장애 종료)상 Incident 내 혼합은 정답 구간 경계의 NOISE 혼입 위주
- `repeat.links`: `<Incident 원인>-><연결 대상 원인>` 건수. 오연결 사례 분석용
- `repeat.unresolved_targets`: 판정 파일 밖 연결 대상 건수(FP 포함분, 연결 대상 원인 `UNRESOLVED`)
- `excluded_runs`: 정답 디렉터리의 무효 실행 전부(판정 Event 유무 무관)와 정답 없는 판정 실행, 사유 병기
- 보고 보조 항목: `scored_runs`(실행별 조건·분리·Event 수), `runs_without_events`(오류 Event 0건 유효 실행), `conditions`(조건별 실행 수), `events_by_label`

## 4. 학습·평가 분리

원칙 (PROJECT.md §13.2): 같은 장애의 단순 변형의 학습·평가 동시 포함 금지. 무작위 실행 단위 분리 금지.

| 항목 | 결정 |
| --- | --- |
| 분리 단위 | 조건 키 = 시나리오 ID + 주입 메커니즘·파라미터 + 사전 조건 + 무관 변경 (예: `S06 provider.latency:latency_ms=12000`) |
| 사전 조건 표기 | 주입 뒤 `pre:<메커니즘>:<파라미터>` (예: `S03 db.connection-hold:connections=6 pre:ssm.parameter:name=/aiops/target/usage-service/db-max-pool-size,value=6`). 사전 조건 없는 실행의 키는 도입 전 형식과 동일. 같은 주입이라도 사전 조건이 다르면 다른 조건 |
| 무관 변경 표기 | 사전 조건 뒤 `decoy:<메커니즘>:<파라미터>,offset_max_seconds=<초>,offset_min_seconds=<초>` (S10, inject 기준 시각 구간). 대상·값·구간 중 하나라도 다르면 다른 조건. 구간 안 실제 시각은 시드 결정 난수라 조건 키 제외(시드와 같은 실행 설정 취급) |
| 학습(train) | 시나리오별 기본 조건 파일 |
| 평가(eval) | 기본 조건과 파라미터가 다른 변형 파일 |
| 미배정 | 표에 없는 조건. train·eval 제외, `all`에만 포함 |
| 조건 키 제외 항목 | 단계 길이(`PHASE_SECONDS`), RPS, 시드: 실행 설정이라 같은 조건으로 취급 |
| 이력 범위 | 정답 반복 여부와 연결 대상 원인은 분리 무관 전체 유효 실행 기준. eval 실행의 과거 = train 실행 포함 |
| 기계적 근거 | `evaluation/src/aiops_evaluation/domain/split.py` `CONDITION_SPLITS` |

| 시나리오 | 학습 조건 (파일) | 평가 조건 (파일) |
| --- | --- | --- |
| S01 정상 입력 오류 | `ratio=0.5` (`S01-invalid-input.toml`) | `ratio=0.3`, `ratio=0.7` (`-30pct`, `-70pct`) |
| S02 정상 정책 거절 | `ratio=0.5` (`S02-quota-exceeded.toml`) | `ratio=0.2` (`-20pct`) |
| S03 DB 커넥션 풀 고갈 | `connections=10` (`S03-db-connection-pool-exhaustion.toml`) | `connections=8` (`-8conn`), 풀 6개 + `connections=6` (`-pool6`), 풀 16개 + `connections=16` (`-pool16`) |
| S06 제공자 응답 지연 | `latency_ms=15000` (`S06-provider-latency.toml`) | `latency_ms=12000`, `20000` (`-12s`, `-20s`) |
| S10 잘못된 설정 변경 | 풀 10 → 2 + 점유 2개, 무관 변경 4개(같은 서비스 `reservation-ttl` 1개, 원인 전·뒤·양쪽 걸친 구간) (`S10-config-change.toml`) | 풀 10 → 3 + 점유 3개, 무관 변경 5개(같은 서비스 1개, 대상·값·구간 상이) (`-pool3`) |

- Phase 1 분석 방식(A1·A2)은 학습 단계 없는 규칙 기반 → train = 규칙 조정 시 열람 허용 범위, eval = 규칙 조정 후 1회 채점 범위
- S03 풀 크기 평가 조건(`-pool6`, `-pool16`): 사전 조건 `ssm.parameter`(`db-max-pool-size`)로 풀 크기를 바꾼 전체 고갈 조건. 학습 조건(풀 10개 전체 점유)과 같은 원인, 풀 크기만 차이 → 규칙의 풀 크기 의존 여부 확인 목적. 실행 결과 미측정(대상 시스템의 실행 중 풀 크기 반영 구현 #99 후 실행)
- S03 평가 조건(`connections=8`): 풀 최대 10개 중 2개 잔여 조건. 1 RPS 실행 2회(`r-20261127-dd62`, `r-20261127-6e13`)의 엣지 오류 0건(`experiments/runs/<run_id>/load.jsonl`, 재현: `experiments/tools/run_batch.sh evaluation/scenarios/S03-db-connection-pool-exhaustion-8conn.toml`) → 증상 없는 경계 조건. 오류 Event 0건 실행은 `runs_without_events`로 표시, 반복 판정 분모 미포함
- S10 무관 변경 시각: 원인 변경(inject 시작) 기준 원인 전 구간(−18~−2초), 원인 뒤 구간(0.2~1.8초: 풀 축소 반영 최대 5초 + 쿼터 예약 timeout 2초 전), 양쪽 걸친 구간 혼합. 같은 서비스 무관 변경은 원인 근처 좁은 구간(−4~1.8초, eval −3~1.8초)이라 시드에 따라 원인보다 장애 시작에 가까움 → 시간 근접(b0)·서비스 일치만으로 순위 미확정. 증상 발생 여부·장애 시작 시각 미측정 (P3-02 실행 후 기록)

## 5. 평가 데이터 확대 (P1-07)

| 항목 | 결정 |
| --- | --- |
| S02 재현 | 부하 측 메커니즘 `request.low-quota-workspace`(`ratio`): 지정 비율 요청을 소량 한도 워크스페이스(`...0002`, 1,000 토큰) 대화로 송신 → `429 QUOTA_EXCEEDED`. 쿼터 예약 거절은 사용량 미변경, target 코드 변경 0건 |
| 반복 실행 | `experiments/tools/run_batch.sh -n <반복> -l <기록> <시나리오>...`: 반복 회차 바깥·파일 목록 안쪽 순서, 기본 `PHASE_SECONDS=20 RPS=1` |
| 실행 기록 | 기록 파일 첫 줄 시작 시각, 실행마다 run_id·종료 코드·주입 해제 독립 확인(`/admin/faults`, `/admin/faults/db-connection-hold`의 `active: false`), 끝 줄 종료 시각 |
| 자원 표본 | 실행마다 실행기 시작 직전·종료 직후 `docker stats --no-stream`(Compose 프로젝트 `aiops` 컨테이너)·호스트 load average → 실행 디렉터리 `resources.jsonl` (관측 데이터, 시나리오 정보 미포함, ROADMAP P3-00). 조건 오염 사후 판단 근거. 형식: `docs/guides/experiments.md` 실행 산출물 |
| 중단 조건 | 종료 코드 2·3·130, 실행 후 주입 잔존. 종료 코드 1(실행 실패, 정리 경로 수행)은 기록 후 계속 |
| 실행 간 대기 | 조건 기반: 최소 `COOLDOWN_SECONDS`(기본 10초) 뒤 agent-orchestrator 게이지 `aiops_agent_runs_outcome_unknown` = 0까지 5초 간격 조회, 상한 `COOLDOWN_MAX_SECONDS`(기본 300초). 게이지 조회 불가(지표 부재·응답 실패) 시 실행 종료부터 고정 160초(결과 미확인 Run 정리 2분 + 주기 30초 이상). 기록 열 `cooldown_seconds`(실제 대기 초), `cooldown_result`(`drained`·`timeout(outcome_unknown=N)`·`fallback`·`last`·`stopped`·`interrupted`). 근거: 결과 미확인 Run 정리 2분 + 30초 > 기존 고정 대기 10~20초의 다음 실행 잔류 (#93) |
| 무효 실행 | 삭제 금지. 정답 파일 `status`·`cleanup_verified` 기준 평가기 자동 제외, 실행 목록에 사유 표시. 정상 완료였으나 조건 오염이 사후 확인된 실행은 `evaluation/invalidated-runs.toml`(git 추적)에 사유와 함께 등록 → 평가기 기본 제외 (`--invalidated-runs`로 경로 변경) |

```mermaid
sequenceDiagram
    participant B as run_batch.sh
    participant R as 실험 실행기
    participant T as target
    B->>T: 주입 비활성 확인 (GET /admin/...)
    loop 반복 회차 × 시나리오 파일
        B->>B: 자원 표본 start (docker stats, load average)
        B->>R: runner --scenario --phase-seconds 20 --rps 1
        R->>T: 부하 + 주입·해제 (TTL)
        R-->>B: run_id, 종료 코드
        B->>B: 자원 표본 end → 실행 디렉터리 resources.jsonl
        B->>T: 주입 비활성 독립 확인
        B->>T: 결과 미확인 Run 게이지 조회 (최소 대기 후, 0까지·상한)
        B->>B: 기록 1줄(실제 대기 초 포함)
    end
```

## 6. 변경 추적 평가 (Phase 3)

| 항목 | 결정 |
| --- | --- |
| 입력 | 변경 후보 순위 JSONL (공유 계약 `contracts/events/change-ranking-export.v1.schema.json`, 한 줄 = Incident 1건, 한 파일 = 순위 방식 1종), 정답 파일 |
| 정답 원인 변경 | 정답 파일 사건 `injection_applied`(메커니즘 `config.parameter`) 응답의 파라미터 이름·SSM 버전·변경 시각 |
| 같은 변경 판정 | 항목(`key`) 일치 + 버전 일치. 버전 없는 후보는 변경 시각 차 ≤ 1초 |
| 채점 대상 Incident | 유효 실행(완료 + 해제 확인) + 원인 변경 기록 + 선택 분리 소속 + Incident 시작 ∈ [원인 변경 시각, remove 시작 + 유예). 원인 변경 전 시작 Incident는 그 변경의 결과가 아니므로 제외(`unscored_incidents` 사유별 집계) |
| Top-k Accuracy | 원인 변경이 후보 k위 이내인 채점 대상 Incident 비율 (k = 1, 3). 후보 미포함(구간 밖, 수집 누락)은 실패 |
| 실행 단위 보조 | 실행마다 가장 이른 채점 대상 Incident 1건의 Top-k (`run_top_k`): Incident 분할 수의 영향 제거 |
| 탐지 누락 | 원인 변경 기록 실행 중 채점 대상 Incident 0건 실행 = `runs_without_scored_incident` (분모 미포함, 별도 보고) |
| 그 밖 출력 | 원인 변경 순위 분포(`cause_ranks`, 미포함 = `absent`), 평균 후보 수, 평균 처리 시간 |

```bash
uv run --project evaluation python -m aiops_evaluation \
  --change-rankings <순위.jsonl> --ground-truth-dir evaluation/ground-truth [--split train|eval|all] [--out <보고.json>]
# 또는
make eval-changes RANKINGS=<순위.jsonl> SPLIT=all|train|eval [OUT=<보고.json>]
```

- `--judgments`와 `--change-rankings`는 둘 중 하나만 지정. 종료 코드는 §1과 동일
- 순위 규칙 설계(근거 일치 등급, 후보 구간 길이)는 train 조건만 열람, eval은 규칙 확정 후 1회 채점 (ROADMAP P3-04)
- 계약 검사: 생산자 `intelligence/tests/test_change_tracking.py`, 소비자 `evaluation/tests/test_change_rankings.py`

## 7. Investigation 평가 (Phase 4)

| 항목 | 결정 |
| --- | --- |
| 입력 | Investigation 결과 JSONL (공유 계약 `contracts/events/investigation-export.v1.schema.json`, 한 줄 = Investigation 1건, 방식·장애 주입 설정 혼재 가능), 정답 파일 |
| 정답 원인 서비스 | 정답 파일 `expected_root_cause.service` |
| 채점 대상 | 유효 실행(완료 + 해제 확인)의 장애 실행(정책 거절 실행 제외) + 선택 분리 소속 + Incident 시작 ∈ [inject 시작, remove 시작 + 유예). 그 밖은 `unscored_investigations` 사유별 집계 |
| 집계 단위 | `mode/fault_profile` (mode = `safe`·`safe-nocand`(규칙 기반 후보 제외 ablation)·`a0`, 예: `safe/trace-drop`, `a0/none`). 같은 Incident 집합 여부 `same_incident_set`, 공통 Incident 수 `common_incidents` |
| 원인 서비스 정확도 | COMPLETED이고 원인 서비스 = 정답인 비율 (분모 = 채점 대상 전체, 보류·실패 = 오답). 보조: COMPLETED 중 정답 비율(`completed_precision`) |
| 근거 손실 | 주입기 기록(`injected_faults`) 중 효과 `lookup_failed`(재시도 후에도 조회 실패) 또는 `evidence_dropped`(trace 근거 제거) 존재. 재시도로 회복한 주입(`recovered`)은 제외 |
| 잘못된 확정 비율 | COMPLETED이고 (원인 서비스 ≠ 정답 또는 근거 손실 미공개). 오답(`false_confirmations_wrong_service`)·미공개(`false_confirmations_undisclosed`) 분리 |
| 공개율 | 근거 손실 Investigation 중 `lookup_failures` 또는 `missing_evidence` 기록 비율 (PROJECT.md §15 "조회 실패·누락 근거 명시") |
| 판단 보류율 | DEFERRED 비율. 근거 손실 유무별 분리(`deferral_rate_with_evidence_loss`·`without`) → 보류 적절성 판단 입력 |
| 복구 | lease 복구 1회 이상 Investigation 수, 그중 종료 상태 도달 수, 미종료(PENDING·RUNNING) 수 |
| 비용 | LLM 토큰 합·평균, 도구 호출 합·평균(`tool_calls_total`·`tool_calls_mean`), 분석 시간(마지막 시도) 평균·중앙값 |
| 운영 지식 (Phase 6) | 선택 필드 `knowledge_mode` 기록 시 집계 단위 `mode/fault_profile/knowledge=<방식>`(필드 없는 이전 결과는 기존 단위 유지). 지식 주입 수 `knowledge_injected` |
| 정답 재생 구분 (Phase 6) | `episode_answer_available`(주입 EPISODE 과거 원인에 정답 포함), `followed_episode`(확정 원인 = 주입 EPISODE 과거 원인), 정답 분리 `correct_following_episode`·`correct_without_episode`, `predicted_refuted`(확정 원인 = 주입 REFUTATION 기각 서비스). PROJECT.md §8.4 정답 재생과 전략 개선 구분 입력 |

```bash
uv run --project evaluation python -m aiops_evaluation \
  --investigations <결과.jsonl> --ground-truth-dir evaluation/ground-truth [--split train|eval|all] [--out <보고.json>]
# 또는
make eval-investigations INVESTIGATIONS=<결과.jsonl> SPLIT=all|train|eval [OUT=<보고.json>]
```

- `--judgments`·`--change-rankings`·`--investigations`·`--knowledge-candidates` 중 하나만 지정. 종료 코드는 §1과 동일
- 근거 손실 판정은 주입기 기록 사용(Agent 출력과 무관, safe·a0 공통 규칙) → a0의 미기록이 공개율 0으로 측정
- 계약 검사: 생산자 `intelligence/tests/test_investigation_agent.py`, 소비자 `evaluation/tests/test_investigations.py`

### 7.1 지식 자동 검토 (Phase 6)

PROJECT.md §8.3 "담당자 검토 → 검증 통과 지식만 활성"을 측정에서 대신하는 자동 검토. 담당자 검토(`knowledge review <id>`)와 같은 기록 경로, 결정 근거만 차이.

| 항목 | 결정 |
| --- | --- |
| 입력 | 지식 후보 JSONL (계약 `contracts/events/knowledge-export.v1.schema.json`), 정답 파일 |
| 대조 범위 | 학습 분리(train) 실행 출처만 (`--split` 무시). 출처 중 하나라도 정답 없음·무효·정책 거절·train 밖·정답 구간 밖이면 결정 없음(`unreviewed` 사유별) → 평가 분리 실행은 지식 승인 근거로 미사용 |
| EPISODE·STRATEGY | 출처 Investigation 확정 원인 = 정답 원인 서비스(전부) → APPROVED `source_cause_correct`, 아니면 REJECTED `source_cause_incorrect` |
| REFUTATION | 기각 서비스 ≠ 정답 원인 서비스(전부) → APPROVED `refuted_service_not_cause`, 아니면 REJECTED `refuted_service_is_cause` |
| 출력 | 결정 JSONL (계약 `contracts/events/knowledge-review.v1.schema.json`, 결정·버전·사유만, 정답 값 미포함), 보고 JSON(종류별 승인·기각 수, 사유별 미검토 수), 검토자 이름 `train-split-reviewer-standin` |
| 적용 | 분석 측 `knowledge review --decisions <jsonl>` (버전 불일치·전이 불가 = 거부 집계) |

```bash
uv run --project evaluation python -m aiops_evaluation \
  --knowledge-candidates <지식.jsonl> --decisions-out <결정.jsonl> --ground-truth-dir evaluation/ground-truth [--out <보고.json>]
# 또는
make eval-knowledge KNOWLEDGE=<지식.jsonl> DECISIONS=<결정.jsonl> [OUT=<보고.json>]
```

- 자동 검토 선택 근거: 사람 검토는 재현 불가·측정 시간 증가, 분석 코드의 정답 참조는 R4 위반 → 평가기가 학습 분리 출처만 대조해 결정 파일 생성, 분석 코드의 입력은 결정만
- 한계: 출처 원인 일치만 검사(전략의 효율·조건 적합성 미검사). 학습 분리 실행이 평가 분리와 같은 장애 메커니즘 계열이면 EPISODE 주입 = 정답 재생 가능성 → `followed_episode`로 분리 보고
- 계약 검사: 생산자·소비자 `intelligence/tests/test_knowledge.py`, `evaluation/tests/test_knowledge_review.py`

## 8. 한계

| 한계 | 영향 | 대응 시점 |
| --- | --- | --- |
| 시간 구간 기반 라벨 | 주입과 무관한 동시 오류의 원인 라벨 부여, 유예 밖 지연 오류의 NOISE 처리 | 요청 단위(`request_id`·trace) 정답 연결 필요 시 |
| 원인 = 시나리오 ID | 같은 시나리오 안 원인 위치 차이(서비스·메커니즘 조합) 미구분 | S12(원인 2개 동시) 도입 시 |
| 정책 거절 = 시나리오 단위 | 정책 시나리오 정답 구간 안 시스템 장애 Event의 POLICY 처리 | 정책·장애 동시 주입 실험 도입 시 |
| Recall@K, MRR, RCA Top-1 미측정 | 후보 순위 출력 없는 Phase 1 판정 형식 | 반복 판정의 검색 순위 출력 도입 시 (변경 순위 Top-1·Top-3은 Phase 3 측정, EXP-0009) |
| S10 원인 라벨 = `S10` | 반복 판정 평가(§3)에서 S10 실행의 풀 고갈 증상이 S03과 다른 원인으로 채점 (증상 경로는 같은 Hikari 풀 고갈) | S10 실행을 반복 판정 평가에 포함하는 시점 |
| 변경 추적 정답 = 실행당 원인 변경 1건 | 원인 변경 2건 이상·배포 변경 조합 미평가 | S09(배포 변경) 도입 시 |
