# AIOps

분산 AI 서비스의 장애를 직접 재현하고, 장애 원인 분석 방식을 단계별로 비교·측정하는 연구 프로젝트.

- 질문: 같은 증상(예: 504 `UPSTREAM_TIMEOUT`)의 서로 다른 원인을 어떤 근거로, 어느 비용으로 구분 가능한지
- 방식: 단순한 방식의 한계를 먼저 측정하고, 측정 근거가 있을 때만 다음 기술 도입
- 산출물: 기술 데모가 아닌 실험 보고서(`docs/experiments/`)와 결정 기록(`docs/decisions/`)

## 구성

| 영역 | 위치 | 역할 |
| --- | --- | --- |
| 대상 시스템 (target system) | `target-system/` | 장애를 일으킬 분산 AI 채팅·에이전트 플랫폼. 서비스 5개 + LLM 제공자 프록시 |
| 장애 분석 시스템 (Incident Intelligence) | `intelligence/` | 오류 수집, 반복 장애 판별, trace·지표 근거, 변경 추적, 분석 Agent, 알림 큐, 운영 지식 |
| 실험 | `experiments/` | 부하 생성, 장애 주입 실행기, 반복 실행, 결과 요약 |
| 평가 | `evaluation/` | 시나리오 정의, 정답 데이터, 평가기 (분석 시스템의 접근 금지) |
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
    exp[실험 실행기<br/>부하·장애 주입] --> target
    target --> obs[(로그·지표·trace)]
    obs --> intel[Incident Intelligence]
    intel --> eval[평가기<br/>정답 대조]
```

## 진행 결과

| Phase | 주제 | 핵심 결과 | 보고서 |
| --- | --- | --- | --- |
| 0 | 장애 실험 환경 | 커넥션 풀 고갈(S03)·LLM 지연(S06)이 같은 엣지 오류 문자열 → 오류 메시지만으로 구분 불가 | EXP-0006 |
| 1 | 기존 방식 기준선 | 정규화 지문(A2) Precision 0.794, S03↔S06 오연결 발생 | EXP-0007 |
| 2 | 근본 원인 근거 | trace·지표 근거(a7-v2)로 신규 실행 S03↔S06 오연결 10 → 0 | EXP-0008 |
| 3 | 변경 추적 | 근거 기반 순위 Top-1 0.947 (시간 근접 0.000) | EXP-0009 |
| 4 | 분석 Agent 안전장치 | 근거 누락 시 잘못된 확정 1.00 → 0.00, 강제 종료 복구 | EXP-0010 |
| 5 | 대량 알림 처리 | PostgreSQL 큐로 2,000건/초 유실 0·그룹당 분석 1회 | EXP-0011 |
| 6 | 운영 경험 재사용 | 조사 전략 재사용으로 도구 호출 4.0 → 1.7 (학습한 원인 한정) | EXP-0012 |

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
