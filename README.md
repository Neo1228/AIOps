# AIOps

분산 환경의 운영 알림 수집, 근본 원인 분석, 과거 운영 경험과 장애 재현 기반 분석 정확도 개선을 목표로 하는 AI 장애 분석 플랫폼 연구 프로젝트.

## 구성

| 영역 | 위치 | 설명 |
| --- | --- | --- |
| 장애 대상 시스템 (target system) | `target-system/` | 분산 AI 채팅·에이전트 플랫폼. 서비스 5개 + 외부 LLM 제공자(llm-provider) |
| 서비스 계약 | `contracts/` | OpenAPI, 이벤트 JSON Schema |
| 로컬 인프라 | `infra/` | Docker Compose, PostgreSQL, Floci(AWS 에뮬레이터: SQS, SSM) |
| 실험 | `experiments/`, `evaluation/` | 부하 생성, 장애 주입 실행기, 실행 결과 요약 / 시나리오 정의, 정답 데이터, 평가기(분석 Agent 접근 금지) |
| 장애 분석 시스템 (Incident Intelligence) | `intelligence/` | Phase 1: 실행 로그 수집, 오류 Event 지문(A1·A2) 기반 반복 판정, 과거 Incident 검색, 담당자 검토. 근본 원인 분석은 후속 Phase |

```mermaid
flowchart LR
    chat[chat-api] --> orch[agent-orchestrator]
    orch --> usage[usage-service]
    orch --> lgw[llm-gateway]
    orch --> tools[tool-runtime]
    lgw --> llm[(llm-provider)]
    lgw -. SQS .-> usage
```

## 시작

| 단계 | 명령 |
| --- | --- |
| 필요 도구 | JDK 21, uv, Bun, Docker |
| git 신원·훅 설정 | `make git-identity` |
| 전체 검사 | `make check` |
| 로컬 실험 환경 | `make up` / `make down` |

## 문서

| 문서 | 내용 |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | 작업 규칙 (사람·AI 에이전트 공통) |
| [`docs/PROJECT.md`](docs/PROJECT.md) | 원본 기획서 |
| [`docs/ROADMAP.md`](docs/ROADMAP.md), [`docs/STATUS.md`](docs/STATUS.md) | Phase 작업과 현재 상태 |
| [`docs/architecture/target-system.md`](docs/architecture/target-system.md) | target 구조, 흐름, 상태 모델, 시나리오 대응 |
| [`docs/guides/`](docs/guides/) | 설계 규칙, 명명 기준, 품질 게이트, 기술 도입, 실험 |
| [`docs/decisions/`](docs/decisions/) | ADR |
