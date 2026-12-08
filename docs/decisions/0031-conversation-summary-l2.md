---
id: ADR-0031
title: 대화 요약 L2 LLM 요약
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- L1 추출 요약은 문장 선택만 수행해 의미 압축·질문 우선순위 0건.
- 장기 대화에서 오래된 결정·제약을 짧고 일관된 형태로 유지 필요.

## 기존 방식

- chat-api가 오래된 메시지를 추출 요약(ADR-0030)하고 `conversation_summary`에 저장.
- LLM 호출 0건. 추출 요약 품질은 합성 표식 기준으로만 확인.

## 측정 근거

- L1: 합성 표식 앞 9/9·끝 8/8 보존(EXP-0047·0048).
- L2 단일 호출: 2,560 ms, 입력 98·출력 54 토큰(EXP-0051).
- 실제 대화 의미 보존 자동 평가: 미측정.

## 요구사항

- 예산 초과분을 모델로 요약, 실패 시 L1로 대체.
- Run과 분리된 호출도 쿼터 예약·확정·해제를 사용.
- chat-api는 설정으로 L1/L2 선택.

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | L2 LLM 요약: agent-orchestrator `/v1/conversation-summaries` |
| 하위·대체 기술과 검토한 대안 | L1 추출 요약은 비용 0·결정적이나 의미 압축 한계. L2는 추가 모델 호출·지연·비용 발생. L1을 기본값으로 유지하고 설정 시 L2 사용, 실패 시 L1 대체 |
| 상향 조건 | L2 요약 품질이 L1 대비 우수하고 비용·지연이 허용 범위일 때 기본값 전환. 품질 미달·비용 초과 시 L1 유지 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| L1 추출 유지 | 비용 0, 결정적 | 의미 손실 | 표식 보존 100% |
| L2 LLM 요약 | 의미 압축 | 호출 비용·지연 | 2,560 ms, 152 토큰 |
| 외부 요약 프레임워크 | 기능 풍부 | 스택·라이선스 | 미검토 |

## 선정 이유

- 기존 쿼터·모델 호출 경로를 재사용해 비용 추적 가능.
- chat-api 기본값은 L1, 배포 환경에서 `aiops.target.summary.mode=llm`으로 선택.
- 실패 시 자동 L1 대체로 대화 응답 보장.

## 도입 결과

- agent-orchestrator `POST /v1/conversation-summaries`, 쿼터 예약·모델 호출·확정·해제.
- chat-api `HttpConversationSummaryGenerator`, 설정 `mode=llm`, 실패 시 L1 대체.
- 생성기·프롬프트 버전 저장: `conversation_summary.generator`·`prompt_version`, L2 응답 `prompt_version=1`.
- `SummarizeConversationTests` 2건, `ConversationServiceTests` L2 경로 통과.
- 실제 OpenAI 호출 2,560 ms, 98/54 토큰.
- 식별자 보존: L2 2/20, L1 9/9 (EXP-0053). 기본값 L1 유지

## 트레이드오프

- 요약 1회마다 모델 호출·쿼터 사용.
- 요약 실패 시 L1으로 품질 급변 가능성.
- chat-api 요청 지연에 요약 시간 추가.

## 남은 한계

- 실제 대화 의미 보존 자동 평가 0건
- 반복·식별자 중심 대화에서 L2 보존율 미달
- 요약 모델·프롬프트 버전 관리: 생성기·프롬프트 버전 저장, 모델 별칭 변경 이력은 미지원
- 요약 캐시 만료·재생성 정책은 TTL 정리만 존재

## 재현 조건

```bash
curl -s -X POST http://127.0.0.1:8081/v1/conversation-summaries \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: summary-1' \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000001",
       "messages":[{"role":"USER","content":"..."}],"max_output_tokens":128}'
```

- 시험: `./gradlew :services:agent-orchestrator:test --tests '*SummarizeConversationTests'`
