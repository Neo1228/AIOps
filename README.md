# AIOps

장애 대응 업무를 AI 네이티브로 재설계해 사람 개입을 최소화하는 운영 자동화 프로젝트 (AX: AI Transformation 관점).

- 목표: 장애 **감지 → 분류 → 원인 분석 → 검증 → 조치 → 보고·학습**을 자동으로 진행하고, 사람은 승인과 예외 처리만 담당
- 성과 기준: 모델 성능이 아니라 업무 흐름 변화. 1차 지표는 장애당 사람 개입 횟수, 자동 처리율, MTTD, 원인 확정 시간, MTTR, 잘못된 자동 조치 비율, 사람 호출 정밀도 ([ROADMAP §방향](docs/ROADMAP.md))
- 방식: 규칙·통계 기반 자동화부터 적용, LLM·새 기술은 측정으로 효과가 확인된 경우에만 확대
- 검증: 직접 만든 분산 AI 서비스(테스트베드)에 장애를 주입해 자동화가 실제로 사람 개입을 줄이는지 측정
- 방향 결정 근거: [ADR-0015](docs/decisions/0015-ax-operations-direction.md)

## 아키텍처

![AIOps 아키텍처: 장애 유입부터 감지·원인 분석·자동 복구까지](docs/architecture/aiops-overview.png)

| 구간 | 핵심 스택 | 역할 |
| --- | --- | --- |
| AI 채팅·에이전트 서비스 | Spring Boot(Java 21) 서비스 5개, Ollama, PostgreSQL, SQS·SSM(Floci) | 사용자 요청 처리. 지연·오류·설정 변경 장애의 유입 지점 |
| 관측 | OpenTelemetry, Prometheus, Grafana | trace·지표 수집 |
| Incident Intelligence | Python, PostgreSQL + pgvector | 장애 감지 → 원인 분석 Agent → runbook 자동 조치·원복. 담당자는 승인·예외만 |

- 원본: [`docs/architecture/aiops-overview.drawio`](docs/architecture/aiops-overview.drawio). draw.io 편집 후 PNG 재생성: `drawio -x -f png -s 2 -b 20 -o docs/architecture/aiops-overview.png docs/architecture/aiops-overview.drawio`
- 서비스 상세 흐름·상태 모델: [`docs/architecture/target-system.md`](docs/architecture/target-system.md)

## 구성

| 영역 | 위치 | 역할 |
| --- | --- | --- |
| 테스트베드: 대상 시스템 (target system) | `target-system/` | 자동화 검증용 분산 AI 채팅·에이전트 서비스. 서비스 5개 + LLM 제공자 프록시 |
| 운영 자동화 시스템 (Incident Intelligence) | `intelligence/` | 상시 감지(Phase 7), 알림 수집·중복 제거·그룹화(큐), 근거 기반 원인 판정, 변경 추적, 분석 Agent(안전장치), 운영 지식, 자동 조치(Phase 8) |
| 테스트베드: 장애 주입 | `experiments/` | 부하 생성, 장애 주입 실행기, 반복 실행, 결과 요약 |
| 평가 | `evaluation/` | 장애 시나리오 정의, 정답 데이터, 평가기 (운영 자동화 시스템 접근 금지) |
| 계약 | `contracts/` | 서비스 API(OpenAPI), 이벤트·내보내기 JSON Schema |
| 로컬 인프라 | `infra/` | Docker Compose, PostgreSQL, Floci(SQS·SSM), OpenTelemetry Collector, Prometheus, Grafana |

```mermaid
flowchart LR
    subgraph target[대상 시스템]
        chat[chat-api] --> orch[agent-orchestrator]
        orch --> usage[usage-service]
        orch --> lgw[llm-gateway]
        orch --> tools[tool-runtime]
        lgw --> llm[(llm-provider → 호스트 Ollama)]
        lgw -. SQS .-> usage
    end
    exp[장애 주입<br/>테스트베드] --> target
    target --> obs[(로그·지표·trace)]
    obs --> intel[운영 자동화<br/>감지·분류·분석·조치]
    intel -->|L2 승인·예외만| human((사람))
    intel -->|판정 내보내기| export[(판정 JSONL)]
    exp -->|주입 기록| eval[평가기<br/>정답 대조<br/>자동화 시스템 접근 금지]
    export --> eval
```

## 진행 결과

자동화 구성 요소별 검증 결과. Phase 9 이후는 장애 전체 흐름의 통합 지표 ([ROADMAP](docs/ROADMAP.md)).

| Phase | 자동화 구성 요소 | 핵심 결과 | 보고서 |
| --- | --- | --- | --- |
| 0 | 테스트베드 | 커넥션 풀 고갈(S03)·LLM 지연(S06)이 같은 엣지 오류 문자열 → 오류 메시지만으로 구분 불가 | EXP-0006 |
| 1 | 분류: 기존 방식 기준선 | 정규화 지문(A2) Precision 0.794, S03↔S06 오연결 발생 | EXP-0007 |
| 2 | 분석: 근본 원인 근거 | trace·지표 근거(a7-v2)로 신규 실행 S03↔S06 오연결 10 → 0 | EXP-0008 |
| 3 | 분석: 변경 추적 | 근거 기반 순위 Top-1 0.947 (시간 근접 0.000) | EXP-0009 |
| 4 | 분석 Agent 안전장치 | 근거 누락 시 잘못된 확정 1.00 → 0.00, 강제 종료 복구 | EXP-0010 |
| 5 | 분류: 대량 알림 처리 | PostgreSQL 큐로 2,000건/초 유실 0·그룹당 분석 1회 | EXP-0011 |
| 6 | 학습: 운영 경험 재사용 | 조사 전략 재사용으로 도구 호출 4.0 → 1.7 (학습한 원인 한정) | EXP-0012 |
| 7 | 감지: 상시 감시 | 사람 명령 0건으로 장애 감지, MTTD 46.8 s, 사람 호출 3·자동 종료 7 | EXP-0013 |
| 8 | 조치: 자율도별 자동 조치 | S03 반복 서명 L3 자동 조치로 사람 개입 0·MTTR 92 s, S06 오조치 0(사람 호출) | EXP-0014 |
| 9 | 통합: 사람 개입 최소화 | 사람 개입 장애당 0.67회(수동 기준 2회), 자동 처리율 0.33, 오조치 0, 무장애 오탐 0 | EXP-0015 |
| 10 | 조치: 설정 드리프트 복원 | S10 복원 2회 확인 완료, 같은 신호의 상향 runbook과 충돌 0, 오조치 0 | EXP-0016 |
| 11 | 감지: 대표 원인 안정성 | S03 2회 모두 포화 근거가 대표, 반복 S03 L3 사람 개입 0 | EXP-0017 |
| 12 | 조치: runbook 정의 지문 | 신규 L2 승인 → 반복 L3 자율 경로 유지, 정의 변경 시 L2 회귀 | EXP-0018 |
| 13 | 호출: 자기 해소 억제 | 자기 해소 60초 장애 호출 0, 지속 150초 장애 호출 1 | EXP-0019 |
| 14 | 조치: 사전 승인 runbook | 신규 S03 승인 요청 0·사람 개입 0, 오조치 0 | EXP-0020 |
| 15 | 호출: 클라이언트 오류 정밀도 | 4xx 장애 알림·Incident·사람 호출 0 | EXP-0021 |
| 16 | 통합: 10장애 연속 배치 | 사람 개입 0.20/장애, 조치 대상 6건 중 자동 4·호출 2, MTTR 중앙 123.2 s, 오조치 0 | EXP-0029 |

검색 품질(EXP-0023~0028, 0030)과 승인 경로(EXP-0031) 측정: [`docs/experiments/`](docs/experiments/)

현재 Phase와 다음 작업: [`docs/STATUS.md`](docs/STATUS.md)

## 시작

| 단계 | 명령 |
| --- | --- |
| 필요 도구 | JDK 21, uv, Bun, Docker, Ollama |
| git 신원 설정 | `make git-identity` |
| 전체 검사 | `make check` |
| 로컬 실험 환경 | `make up` / `make down` |
| 로컬 LLM | `make llm-up` / `make llm-down` (프로젝트 전용 포트 11435) |

## 문서

| 문서 | 내용 |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | 작업 규칙 (사람·AI 에이전트 공통) |
| [`docs/PROJECT.md`](docs/PROJECT.md) | 원본 기획서 (수정 금지) |
| [`docs/ROADMAP.md`](docs/ROADMAP.md), [`docs/STATUS.md`](docs/STATUS.md) | Phase 작업과 현재 상태 |
| [`docs/architecture/target-system.md`](docs/architecture/target-system.md) | 대상 시스템 구조, 흐름, 상태 모델 |
| [`docs/guides/`](docs/guides/) | 설계 규칙, 명명 기준, 품질 게이트, 기술 도입, 실험·평가 |
| [`docs/decisions/`](docs/decisions/) | ADR |
| [`docs/experiments/`](docs/experiments/) | 실험 보고서 (원시 데이터 위치·재현 명령 포함) |
