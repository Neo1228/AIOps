---
id: ADR-0028
title: 상용화 수준 에이전트 플랫폼 역량 흡수 로드맵
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- 후보 프레임워크(Agno·LibreChat·Spring AI Alibaba·Dify·Open WebUI·AgentScope·Mastra·LangGraph)는 UI, 메모리, RAG, 워크플로, 평가, 관측을 폭넓게 제공.
- 우리 저장소는 실행 사가·도구 정책·관측은 갖췄지만, 긴 대화 맥락·메모리·재개·지식 검색 결합·UI 부족.
- 전면 도입은 라이선스·스택·실험 통제 비용 과대. 필요한 역량을 하나씩 이식 필요.

## 기존 방식

- 자체 사가 + 도구 정책 체인, PostgreSQL 상태·검색, OTel/Prometheus
- 채팅 UI 0건, 대화 맥락 최근 100건, 에이전트 메모리 0건

## 측정 근거

| 항목 | 값 | 출처 |
| --- | --- | --- |
| 대화 맥락 상한 | 100건, 8,000자/메시지 | 계약·`inputMessages` |
| 맥락 문자 예산 | 32,000자 적용(대략 8k 토큰) | 이 ADR 구현 |
| 도구 정책 | 인터셉터 체인 이식 | ADR-0027 |
| 검색 | 하이브리드 pgvector, Recall@10 0.826(짧은 질의) | EXP-0028 |
| 추론·도구 품질 | 다단계 10/10, 도구 13~15/18 | EXP-0038·0040·0042 |

## 요구사항

- 후보의 역량을 **라이선스·스택 적합성** 기준으로 단계 도입.
- 각 단계는 측정 지표·롤백 조건 보유.
- UI·RAG 등 라이선스가 불명확한 코드는 법무 확인 전 복사 금지.
- 실험 통제(장애 주입·도구 정책·쿼터)를 프레임워크 위임 금지.

## 단계 검토

| 단계 | 역량 | 참고 | 현재 | 상향 조건 |
| --- | --- | --- | --- | --- |
| A | 도구 정책·인터셉터 | AgentScope, Spring AI Alibaba | 완료(ADR-0027). 수명주기 콜백·전후 훅 추가(PR #208·#210) | 정책 5개 이상 |
| 하위·대체 기술 검토 | 프레임워크 전면 도입 대신 자체 사가 유지, 필요한 역량만 이식. 후보별 라이선스·스택 비교는 ADR-0027·NOTICE | — | — | — |
| B | 대화 맥락 예산·요약 메모리 | LibreChat, Open WebUI, Agno | 문자 예산 적용(PR #207), 요약 미적용 | 대화 20턴 초과 또는 토큰 한도 근접 2회 |
| C | 에피소틱·세만틱 메모리 검색 | Agno, LangGraph, Dify | 검색 인프라 있음, 에이전트 미연결 | 동일 원인 반복 분석 3회 |
| D | 워크플로 체크포인트·재개 | LangGraph, AgentScope durable | DB 상태·승인 재개 있음, 중단 재개 0건 | Run 중단 복구 요구 2회 |
| E | 평가·관측 대시보드 | Mastra, Langfuse | 평가기·궤적 채점기(PR #211), 품질 패널 0건 | 품질 지표 수동 집계 2회 |
| F | 채팅 UI | LibreChat, Open WebUI | 최소 정적 UI 추가(PR #229) | API 소비자 2개 이상 또는 데모 요구 |

## 기술 후보

| 후보 | 라이선스 | 판정 |
| --- | --- | --- |
| AgentScope Java | Apache-2.0 | A 완료, D 참고 |
| Agno | Apache-2.0 | B·C 참고 |
| Spring AI Alibaba | Apache-2.0 | 도구·워크플로 참고 |
| LangGraph | MIT | C·D 참고 |
| LibreChat | MIT | B·F 참고(코드 복사는 UI 단계) |
| Dify | NOASSERTION | RAG 설계 참고, 코드 복사 금지 |
| Open WebUI | NOASSERTION | B·F 설계 참고, 코드 복사 금지 |
| Mastra | NOASSERTION | E 설계 참고, 코드 복사 금지 |

## 선정 이유

- 이미 갖춘 실행·관측·검색을 재사용하고, 부족한 역량만 단계적으로 충원.
- 각 단계는 측정 가능한 트리거가 있어 과잉 도입 차단.
- 라이선스가 명확한 프로젝트만 코드 이식 대상 한정.

## 도입 결과

- A 완료: 도구 정책 인터셉터 체인.
- B 착수: 대화 맥락 32,000자 예산 적용(오래된 메시지 제거, 마지막 사용자 유지).
- C~F는 트리거 충족 시 별도 ADR·측정으로 진행.

## 트레이드오프

- 단계별 구현으로 초기 완성도가 프레임워크 올인원보다 낮은 편.
- 기능별 자체 코드·시험 잔존.
- 요약 메모리 도입 시 추가 LLM 호출·요약 품질 평가 필요.

## 남은 한계

- B의 요약 메모리, C~F 미착수.
- UI·RAG 코드 복사는 라이선스 검토 전 불가.
- 각 단계의 정량 트리거는 아직 실측 누적 부족.

## 재현 조건

```bash
cd target-system && ./gradlew :services:chat-api:test --tests '*ConversationServiceTests'
make check
```
