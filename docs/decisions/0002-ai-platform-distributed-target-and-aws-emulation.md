---
id: ADR-0002
title: 장애 대상 시스템 — 분산 AI 채팅·에이전트 플랫폼과 AWS 에뮬레이션(Floci)
status: accepted
tech: [aws-emulator, aws-sdk]
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- 장애 분석 시스템 검증용 실험 대상 필요: 사용자 요청 하나가 여러 프로세스를 거치고, 한 구성 요소의 장애가 다른 구성 요소의 증상으로 나타나는 구조
- 실험 대상: AI 채팅·AI 에이전트 플랫폼, 분산 아키텍처
- AWS 의존 기능의 계정·비용 없는 로컬 반복 실행 필요

## 기존 방식

해당 없음 — 첫 구성.

## 측정 근거

해당 없음 — 구조 결정. "같은 증상, 다른 원인" 검증 충분성은 P0-18 보고서에서 확인.

## 요구사항

- PROJECT.md §4.3 시나리오(S01~S14) 재현 가능. 대응표: `docs/architecture/target-system.md` §6
- 사용자 메시지 하나의 다중 서비스 경유, 서로 다른 서비스 장애의 엣지 동일 증상 가능
- AWS 의존 기능의 `docker compose` 단독 실행. 클라우드 계정·인증 토큰 불필요
- 외부 의존(LLM 제공자) 장애는 llm-provider 프록시에서 주입 (PROJECT.md §9.3 D1, 백엔드는 ADR-0003)

## 단계 검토

| 영역 | 현재 단계 | 하위·대체 기술과 검토한 대안 | 상향 조건 |
| --- | --- | --- | --- |
| 서비스 구조 | 서비스 5개 + llm-provider | 단일 애플리케이션: 프로세스 간 장애 전파·분산 추적 재현 불가(S03·S06 동일 증상 성립 불가)로 기각. 서비스 4개(툴 실행 제외): 툴 실행 timeout·실패 경로 부재로 기각 | 이 구성에 없는 계층(메시지 브로커, 서비스 메시) 장애 재현 요구 |
| 조율 | 워크플로 L0: 코드 상태 머신 + DB | Temporal·Step Functions: Agent Run 1건 20초 이내, 재개·타이머 요구 미확인 | Run 재개 실패 건수, 장시간 실행, 타이머 정책 증가 (기술 단계표 워크플로) |
| 비동기 메시징 | L2: SQS | L0 동기 HTTP: 사용량 기록의 중복 전달·DLQ·비동기 지연 재현 불가. L1 DB 작업 테이블: 서비스별 DB 원칙상 서비스 간 공유 큐 테이블 불가. 실험 자체가 SQS 의미(중복 전달, DLQ)를 요구하는 근거로 L0·L1 생략 | 독립 소비자 2개 이상 → SNS + SQS fan-out |
| AWS 실행 | 에뮬레이터(Floci) | 실제 AWS 계정: 비용·계정·반복 격리 문제. moto server: LocalStack 호환 init 흐름 부재 | 에뮬레이터 동작 차이가 실험 결론을 바꾸는 사례 확인 시 실제 AWS 검증 (Phase 8) |
| 배포·실행 | Docker Compose (L0) | — (최하위 단계) | 오토스케일·노드 장애 시나리오 요구 → kind/k3d |
| IaC | Floci init 스크립트 (L0) | — (최하위 단계) | 실제 AWS 배포, 리소스·환경 수 증가 → OpenTofu/Terraform |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 구조: 단일 애플리케이션 | 단순 | 프로세스 간 장애 전파와 분산 추적 재현 불가 | 미해당 |
| 구조: 서비스 4개 (툴 실행 제외) | 더 단순 | 에이전트 플랫폼 핵심인 툴 실행 경로 부재 | 미해당 |
| 구조: 서비스 5개 + llm-provider (선택) | 엣지·오케스트레이터·LLM 게이트웨이·쿼터·툴 실행이 AI 에이전트 플랫폼 책임 경계와 일치 | 빌드·실행 비용 증가 | 미해당 |
| 조율: 코레오그래피 (이벤트 단독 연결) | 낮은 결합도 | 다단계 에이전트 루프의 진행 상태 분산 | 미해당 |
| 조율: 오케스트레이션 사가(saga) (선택) | Agent Run 상태의 오케스트레이터 DB 단일 기록. 보상(쿼터 해제) 명시 실행 | 오케스트레이터의 중심 의존화 | 미해당 |
| 워크플로 엔진: Temporal | 내구성, 재개, 타이머 | 운영 복잡도. DB 상태 머신의 한계 근거 미확보 | 게이트 유지 |
| AWS: LocalStack | 최대 인지도 | 2026-03 저장소 보관(archived), 인증 토큰 필요 | `gh api repos/localstack/localstack` → archived=true |
| AWS: Floci (선택) | MIT, 토큰 불필요, LocalStack 호환(포트 4566, `/etc/localstack/init` 스크립트), SQS·SSM·S3·AppConfig·CloudTrail·FIS 지원 | 비교적 신규 프로젝트 | 2.5.0 (2026-11-15), GitHub 별 32k, 활발한 커밋 |
| AWS: MiniStack | 무료, 다수 서비스 | Floci 대비 적은 사용자 | GitHub 별 5k |
| AWS: moto server | 오래되고 안정적 | 테스트 대역(test double) 성격, LocalStack 호환 init 흐름 부재 | 미해당 |
| AWS: 실제 AWS 계정 | 실제와 동일 | 비용, 계정, 반복 실험 격리 문제 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 서비스 5개: `chat-api`(엣지), `agent-orchestrator`(오케스트레이션 사가), `llm-gateway`(LLM 게이트웨이), `usage-service`(쿼터 예약·확정·해제), `tool-runtime`(툴 실행) + `llm-provider` | AI 에이전트 플랫폼 책임 경계. 이름 출처: `docs/guides/naming-reference.md` §4 |
| 같은 증상, 다른 원인 | S03(usage-service DB 풀 고갈)과 S06(LLM 제공자 지연) 모두 `chat-api`에서 `504 UPSTREAM_TIMEOUT`. 원인은 서로 다른 서비스의 서로 다른 계층 (PROJECT.md §6.1) |
| 오케스트레이션 사가 | 에이전트 루프의 순서·분기·반복. 중앙 상태 머신(Agent Run / Agent Step)의 진행 상태 단일 기록 = 장애 분석 근거. 요청 경로가 기다리지 않는 부수 효과(사용량 기록)는 SQS 이벤트 |
| 워크플로 엔진 미사용 | PostgreSQL 기반 상태 머신으로 시작. 재개·타이머·장시간 실행 한계 측정 시 Temporal 검토 |
| Floci | 토큰 불필요, MIT, LocalStack 호환이라 init 스크립트·SDK 설정의 타 에뮬레이터 이전 용이 |
| Phase 0 AWS 서비스: SQS, SSM Parameter Store 2종 | 아래 표. 그 밖의 AWS 서비스는 이 ADR의 대체 ADR로 추가, `tools/guardrails/guardrails.py`의 `ALLOWED_AWS_SERVICES`가 강제 |

| AWS 서비스 | 용도 |
| --- | --- |
| SQS | llm-gateway → usage-service 사용량 이벤트 (비동기 전파, 중복 전달, DLQ) |
| SSM Parameter Store | 서비스 런타임 설정 (timeout, pool 크기, 라우팅). 버전 이력이 S10(잘못된 설정 변경)과 B(변경 추적)의 데이터 |

## 도입 결과

P0-04 측정 (2026-11-27, Apple M3 Pro, Docker Desktop, 1회 측정)

| 항목 | 값 |
| --- | --- |
| `make up` 최초(이미지 빌드 포함) | 150초 |
| `make up` 재기동(이미지 캐시 사용) | 58초, 컨테이너 8개 healthy |
| 기동 직후 메모리 | Spring Boot 서비스 5개 260~307 MiB씩, Floci 34 MiB, PostgreSQL 27 MiB, llm-provider 44 MiB, 합계 약 1.47 GiB |
| Floci 리소스 | SQS `model-usage-events`(VisibilityTimeout 30, DLQ maxReceiveCount 5)와 DLQ, SSM 파라미터 7개 생성 확인 |

- 병렬 이미지 빌드의 Gradle 캐시 잠금 충돌 발견 → Dockerfile 캐시 마운트 `sharing=locked` 적용
- 부하 상태 메모리, 반복 측정 편차 미측정

## 트레이드오프

- 서비스 간 계약(`contracts/`의 OpenAPI, 이벤트 스키마)의 초기 관리 부담
- Spring Boot 서비스 5개 기동 비용 (메모리, 빌드 시간)
- 에뮬레이터와 실제 AWS의 동작 차이 가능. 에뮬레이터 동작 의존 장애를 "AWS 장애 재현"으로 보고 금지
- Kubernetes는 게이트 기술 유지. 로컬 분산은 Docker Compose
- IaC는 Floci init 스크립트(`infra/aws/init/ready.d/`)로 시작. Terraform/OpenTofu는 게이트 기술 유지

## 남은 한계

- 메시지 브로커 장애·서비스 메시처럼 이 구성에 없는 계층의 장애 재현 불가
- 에뮬레이터 SQS의 전달 보장·지연 특성은 실제 SQS와 상이. 처리량 실험(Phase 5) 결과의 실제 AWS 성능 일반화 금지

## 재현 조건

Docker 환경에서 `make up`. Floci 이미지 `floci/floci:2.5.0-compat` 고정. AWS 자격 증명은 임의 값 (`AWS_ACCESS_KEY_ID=test`).
