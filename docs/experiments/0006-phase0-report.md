# EXP-0006: Phase 0 보고서 — 같은 증상, 다른 원인

- 날짜: 2026-11-27
- Phase / 작업: P0-18 (이슈 #14)
- 근거 실험: EXP-0001(llm-provider 기준), EXP-0002(S01), EXP-0003(S03 1회), EXP-0004(S06 5회·trace), EXP-0005(S03·S06 반복성)

## 질문

- 분산 AI 채팅·에이전트 플랫폼(target system)에서 서로 다른 원인의 장애가 엣지에서 같은 증상으로 보이는지
- 기존 오류 메시지 기반 분류(PROJECT.md §6.2 A1·A2)가 두 장애를 구분하는지
- 구분 근거가 어느 관측 데이터에 남는지 (Phase 1 이후 분석 시스템의 입력)

## 결론 요약

| 항목 | 결과 |
| --- | --- |
| 엣지 증상 | S03(usage-service DB 커넥션 풀 고갈)·S06(LLM 제공자 지연) 모두 504 `UPSTREAM_TIMEOUT`, 정규화 후 오류 로그 문자열 동일 |
| A1 메시지 정확 일치 | 오류 로그 618줄 → 지문 618개 (ID·지연값 차이). 같은 장애의 그룹화 실패 |
| A2 가변값 정규화 | 지문 1개, S03·S06 공유. 다른 원인을 같은 장애로 통합 (False Merge) |
| 구분 근거 | trace 하위 서비스 span 특성, 하위 서비스 지표(HikariCP pending·timeout), 엣지 지연 수준, 회복 시간 |
| 정책 거절 분리 | S01 무효 입력은 4xx만 증가, 시스템 장애 지표 불변 |

## 같은 증상: 엣지 오류 로그

chat-api 오류 로그 (S03 5회 294줄, S06 5회 324줄). ID·지연값 정규화 후 문자열

```text
assistant_message_outcome_unknown conversation_id=<id> message_id=<id> run_id=<id> error_code=UPSTREAM_TIMEOUT server.service.name=agent-orchestrator detail=upstream request timed out duration_ms=<n>
```

- `server.service.name=agent-orchestrator`: 엣지 입장의 하위 서비스는 두 장애 모두 orchestrator. 실제 원인 서비스(usage-service, llm-provider)는 엣지 로그에 부재
- 오류 응답 본문도 같은 형식(RFC 9457, `code=UPSTREAM_TIMEOUT`, `category=SYSTEM_FAILURE`, `detail=upstream request timed out`). 설계 규칙 §5.4(증상만 기재, 원인 추측 금지)에 따른 의도된 결과

## 다른 원인: 구분 근거

주입·유지 구간 엣지 504 trace 기준 (각 시나리오 5회 합계)

| 근거 | S03 | S06 | 출처 |
| --- | --- | --- | --- |
| 엣지 504 trace | 292 | 300 | EXP-0004·0005 |
| 엣지 지연 p50 | 약 2.05초 (orchestrator → usage read timeout 2s) | 약 10.1~10.2초 (llm-gateway → llm-provider 10s) | EXP-0005 |
| usage-service 예약 서버 span 중앙값 | 30,004 ms (커넥션 획득 대기) | 25 ms | EXP-0004 |
| llm-gateway 서버 span | 0건 (모델 호출 전 실패) | 300건, 중앙값 10,029 ms | EXP-0004 |
| 오류 기록된 orchestrator client span 대상 | usage-service(:8083) | llm-gateway(:8082) | EXP-0004 |
| usage-service HikariCP | pending 최대 35, active = 최대 10, `timeout_total` 증가 | 변화 0 | EXP-0003 |
| 해제 후 회복 | 9~12초 (중앙값 11초) | 31~36초 (중앙값 32초) | EXP-0005 |

```mermaid
flowchart LR
    subgraph same[엣지에서 같은 증상]
        E[chat-api 504 UPSTREAM_TIMEOUT<br/>정규화 로그 1종]
    end
    subgraph s03[S03 근거]
        A[orchestrator → usage-service<br/>2s timeout]
        B[usage-service 서버 span 30s<br/>Hikari pending 35]
    end
    subgraph s06[S06 근거]
        C[orchestrator → llm-gateway<br/>12s 예산 내 실패]
        D[llm-gateway → llm-provider<br/>10s timeout, 서버 span 10s]
    end
    E --> A --> B
    E --> C --> D
```

## Phase 0 완료 조건 점검 (PROJECT.md §20)

| 조건 | 판정 | 근거 |
| --- | --- | --- |
| 정상적인 대화 메시지와 에이전트 실행 처리 | 충족 | 전 구간 E2E(계산 툴 포함) 반복 확인, 각 실험 baseline 성공률 1.0 |
| 두 가지 장애(S03, S06)의 독립 재현 | 충족 | EXP-0003·0004·0005 |
| 동일 조건 반복 실험 | 충족 | 시나리오별 5회, 매회 같은 엣지 증상 (EXP-0005) |
| 장애별 로그, 지표, trace 확보 | 충족 | 실행별 `load.jsonl`·지표 스냅샷·컨테이너 로그, `traces.jsonl` |
| 장애 주입 해제 후 정상 상태 회복 | 충족 | 10회 모두 회복, `cleanup_verified=True` |
| 실제 장애 원인과 관측 증상의 차이 설명 | 충족 | 위 "같은 증상"·"다른 원인" 절 |
| 기존 분류 방식의 한계 검증용 데이터 확보 | 충족 | A1 618 지문·A2 1 지문(False Merge), 실행 10회 데이터와 정답 파일 |

## ADR-0005 2단계(Jaeger) 판정

- 1단계(Collector file exporter + `trace_check.py`·`aiops_experiments.analysis.traces`)로 서비스 경유 순서, SQS 발행→소비 연결, 단계별 원인 span 집계까지 확인
- P0-18의 trace 관계 확인에 조회 UI 불필요 → 2단계 상향 조건 미충족, Jaeger 미도입 유지

## Phase 1 입력

| 항목 | 내용 |
| --- | --- |
| 기준선 대상 | A1(정확 일치)·A2(정규화) 분류기의 Precision·Recall·False Merge Rate |
| 평가 데이터 | 유효 실행 13회: S01 1회(EXP-0002), S03 6회(EXP-0003 1회 + EXP-0005 5회, 무효 실행 `r-20261127-805d` 제외), S06 6회(EXP-0004 5회 + P0-13 확인 실행 `r-20261127-1c5e`, 단계 20초) |
| 예상 한계 | A2는 S03·S06 False Merge. 하위 서비스 trace·지표를 쓰는 방식(A7·A8)의 비교 필요 |
| 주의 | 평가 데이터 규모 소형(시나리오 3종, 실행 13회). Phase 1 착수 시 시나리오·반복 확대 필요 |

## 한계와 위협 요인

- 시나리오 3종(S01·S03·S06), 실행 13회. 통계적 일반화 불가
- 지연 수준 차이는 timeout 설정값에서 비롯. 같은 timeout이면 지연으로도 구분 불가
- 단일 호스트, 외부 Docker 스택 동시 실행, 실행 순서 고정
- 소형 로컬 모델(qwen2.5) 사용. 툴 호출 성공률 0.67 (EXP-0001 2차). 장애 실험의 측정 대상(상태 코드·지연·지표)과 무관
- S06 회복 지연 원인(Ollama 대기열)은 추정

## 원시 데이터

- 실험별 원시 데이터: EXP-0002~0005 각 문서의 "원시 데이터" 절
- 오류 로그 지문 계산 대상: `experiments/runs/<run_id>/logs/chat-api.log` (S03·S06 각 5회, EXP-0005 run_id)
- trace: `infra/otel/output/traces.jsonl` (git 제외)

## 재현 명령

```bash
make up && make llm-up
# EXP-0005 재현 명령으로 S03·S06 각 5회 실행
make exp-summary RUNS="<S03 run_id …> <S06 run_id …>" TRACES=infra/otel/output/traces.jsonl
make llm-down
```

오류 로그 지문(A1·A2) 계산: chat-api JSON 로그의 `WARN`·`ERROR` 또는 `outcome_unknown`·`failed` 메시지에서 UUID와 `duration_ms` 값 치환 후 고유 문자열 개수 집계 (A1: 치환 없음, A2: 치환 후)
