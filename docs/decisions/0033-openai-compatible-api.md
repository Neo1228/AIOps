---
id: ADR-0033
title: OpenAI 호환 Chat Completions API
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- 외부 채팅 UI(LibreChat·Open WebUI 등)는 OpenAI Chat Completions 형식 기대.
- target의 `/v1/conversations` 계약은 외부 UI 어댑터 없는 연결 난해.

## 기존 방식

- target 전용 chat-api 계약만 제공
- 외부 UI 연동 어댑터 0건

## 측정 근거

- 실제 호출 3,068.3 ms, usage 3/9/12, `finish_reason=stop` (EXP-0058)
- `/v1/models` 2개 별칭 반환

## 요구사항

- `GET /v1/models`, `POST /v1/chat/completions`
- OpenAI 응답 형식(`chat.completion`, choices, usage)
- 기존 Agent Run 경로·쿼터 재사용
- 스트리밍(`stream=true`)은 `chat.completion.chunk`·`[DONE]` 형식

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | L1 OpenAI 호환 어댑터 |
| 하위·대체 기술과 검토한 대안 | L0 target 전용 API는 외부 UI 수정 필요. L1 어댑터는 기존 Agent Run 재사용·추가 인프라 0건. L2 네이티브 LangChain/OpenAI SDK 서버는 추가 의존성·기능 범위 과대 |
| 상향 조건 | 외부 UI 2종 이상 연결, 스트리밍 요구, 도구 호출·이미지 입력 필요 시 L2 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| target API 유지 | 추가 코드 0건 | 외부 UI 어댑터 | 미해당 |
| OpenAI 호환 어댑터 | 외부 UI 즉시 연결 | 스트리밍·고급 필드 제한 | 3,068 ms |
| LiteLLM 프록시 | 기능 풍부 | 추가 서비스·설정 | 미측정 |

## 선정 이유

- chat-api가 이미 Agent Run 생성 경로와 하위 오류 매핑을 보유
- 프로토콜 변환만 추가해 외부 UI 호환 확보
- 게이트 기술 추가 0건

## 도입 결과

- `OpenAiCompatibleController`, `OpenAiChatService`, 기본 workspace·agent 설정
- `/v1/models` 2건, 비스트리밍·SSE 스트리밍 동작
- `OpenAiChatServiceTests` 통과

## 트레이드오프

- 스트리밍은 Agent Run 완료 후 24자 분할. 토큰 단위·첫 토큰 지연 개선 0건
- system 메시지 무시, 에이전트 시스템 프롬프트 사용
- 요청별 새 Run·대화 저장 0건
- workspace·agent 기본값 고정

## 남은 한계

- 도구 호출·이미지·JSON mode 미지원
- 외부 UI 인증·권한 매핑 0건
- 모델 별칭별 실제 에이전트 매핑 고정

## 재현 조건

```bash
curl -s http://127.0.0.1:8080/v1/models
curl -s -X POST http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aiops-chat-small","messages":[{"role":"user","content":"hi"}],"stream":false}'
cd target-system
./gradlew :services:chat-api:test --tests '*OpenAiChatServiceTests' --console=plain
```
