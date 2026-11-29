---
id: ADR-0001
title: 저장소 구조와 초기 기술 스택
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- 장애 대상 시스템 target(Java), 외부 LLM 제공자 프록시(Python), 실험 실행기, 평가 데이터, 장애 분석 시스템 Incident Intelligence(Python)의 한 프로젝트 내 공동 발전 필요
- 여러 AI 에이전트 세션의 작업 인계 구조. 구조·규칙이 불명확하면 범위 초과 구현, 근거 없는 기술 도입, 정답 데이터 누출 위험

## 기존 방식

해당 없음 — 신규 저장소.

## 측정 근거

해당 없음 — 측정 대상이 아닌 구조 결정. 이후 구조 원인 문제는 측정 후 이 ADR의 대체 ADR로 기록.

## 요구사항

- 기획서 §12.1 초기 채택 기술만으로 Phase 0 진행 가능
- 분석 Agent 코드의 정답 데이터 접근을 막는 디렉터리 경계 (기획서 §13.1)
- 서비스 간 계약의 구현 선행 관리
- `make check` 한 번으로 규칙 검사, 린트, 테스트 실행
- 에이전트 세션 공통 규칙·하네스 상시 주입

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 저장소: 모노레포 1개. 빌드: Gradle 멀티 프로젝트 1개(Java) + `uv` 프로젝트별 관리(Python). 규칙 검사: 표준 라이브러리 검사기 + 기성 린터. 실행: Docker Compose (기술 단계표 배포·실행 L0) |
| 하위·대체 기술과 검토한 대안 | 단일 Gradle 프로젝트(서비스 5개를 한 모듈에): 서비스별 배포·장애 격리 실험 불가로 기각. 서비스별 독립 Gradle 빌드: 공통 규칙(`libs/arch-rules`) 공유·일괄 검사 비용 증가로 기각. 규칙 검사의 리뷰 단독 운용: 에이전트 세션 반복 위반 시 탐지 불가로 기각 |
| 상향 조건 | 저장소 분리: 독립 배포 주기 요구 또는 빌드 시간의 작업 루프 병목 측정값. 빌드 도구 상향(Bazel 등): 멀티 프로젝트 빌드 시간·캐시 적중률 한계 측정값 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 모노레포 (선택) | 실험 조건, 코드 버전, 결과의 커밋 1개 단위 재현 | 언어별 빌드 도구 혼재 | 미해당 |
| 컴포넌트별 저장소 | 독립 배포 | 실험 재현에 여러 저장소 버전 조합 필요 | 미해당 |
| target 빌드: Gradle 멀티 프로젝트 `target-system/` (선택) | 서비스별 모듈 분리 + 공통 `libs/` 공유, ArchUnit 규칙 일괄 적용 | 루트 빌드 설정 복잡도 | 미해당 |
| target 빌드: 서비스별 독립 빌드 | 서비스 간 결합 최소 | 공통 규칙·버전 중복 관리 | 미해당 |
| 외부 LLM 제공자 프록시: Python FastAPI `external/llm-provider` (선택) | 기획서 §12.1 채택 기술, 장애 주입 API 간결 구현, Incident Intelligence와 같은 언어 | 언어 2종 | 미해당 |
| 외부 LLM 제공자 프록시: Spring Boot | 언어 통일 | 단일 프록시 대비 과도한 구성 | 미해당 |

## 선정 이유

| 영역 | 결정 | 근거 |
| --- | --- | --- |
| 저장소 | 모노레포 | 실험 결과 재현 조건 = 커밋 1개 (기획서 §18) |
| `target-system/` | Gradle Kotlin DSL 멀티 프로젝트(`services/`, `libs/shared-web`, `libs/arch-rules`), Spring Boot 4.2.0, Java 21 toolchain | Spring Initializr 기본값(2026-11 기준). 서비스 경계 = Gradle 모듈 경계 |
| `target-system/external/llm-provider/` | Python FastAPI, 호스트 Ollama 전달 프록시 | ADR-0003 |
| `contracts/` | OpenAPI(`http/`), JSON Schema(`events/`) | 계약 우선 (target-system.md §2) |
| `intelligence/` | Incident Intelligence Python 패키지 (Phase 1부터) | design-conventions §9 |
| `evaluation/` | 정답 전용 영역. `intelligence/`의 참조 시 guardrails 실패 | 기획서 §13.1, AGENTS.md R4 |
| Python 의존성 | `uv` 관리. 개발 도구(`pytest`, `ruff`)는 게이트 대상 외 | — |
| `.omp/` 하네스 | `RULES.md`(상시 주입), `rules/`, `agents/`, `commands/`, `hooks/` | 에이전트 세션 간 규칙 일관성 |
| 품질 게이트 | 루트 `Makefile`의 `lint-*`·`test-*` 대상, 도구 버전 고정 (`docs/guides/quality-gates.md`) | `make check` 단일 진입점, CI와 로컬 동일 정의 |
| 규칙 검사기 | `tools/guardrails/guardrails.py`, Python 표준 라이브러리 한정 | 외부 의존 없이 모든 환경 실행 |

## 도입 결과

해당 없음 — 구조 결정. P0-01 완료 시점에 `make check` 통과 확인.

## 트레이드오프

- Java·Python 툴체인 2종 필요 (JDK 21, uv). Markdown·OpenAPI 린터용 Bun 추가
- 가드레일 검사는 문자열 패턴 기반이라 우회·오탐 가능. 리뷰 대체 불가

## 남은 한계

- Incident Intelligence의 컨테이너 실행 시 디렉터리 검사만으로 정답 격리 보장 불가. 그 시점에 분석 컨테이너의 `evaluation/` 미마운트 실행 구성까지 확인 필요

## 재현 조건

JDK 21, uv, Bun, Docker 환경에서 `make git-identity && make check`.

## 개정 (2026-11-29): 하네스 로컬 전용

- `.omp/`, `.claude/`, `CLAUDE.md`, `.githooks/`는 저장소에서 제외(`.gitignore`), 로컬 전용. 저장소 기준 규칙은 AGENTS.md, 강제 검사는 `make check`
- 근거: 개인 도구 설정·세션 상태 파일(`.gjc/state`)이 저장소 이력에 혼입, 사용자 결정
