# EXP-0058: OpenAI 호환 Chat Completions

- 날짜: 2026-12-08
- Phase / 작업: 외부 채팅 UI 연동
- 대상: chat-api `GET /v1/models`, `POST /v1/chat/completions`
- 모델: `aiops-chat-small` → `gpt-4o-mini`

## 질문

- 외부 OpenAI 호환 클라이언트가 target 에이전트를 모델로 사용 가능한가
- 비스트리밍 응답 형식과 사용량 필드가 호환되는가

## 원시 데이터

- `experiments/runs/openai-compatible-chat.json`

## 재현 명령

```bash
curl -s http://127.0.0.1:8080/v1/models
curl -s -X POST http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aiops-chat-small","messages":[{"role":"user","content":"한 문장으로 자기소개해줘."}],"stream":false}'
```

## 결과

| 항목 | 값 |
| --- | --- |
| 모델 목록 | `aiops-chat-small`, `aiops-chat-large` |
| 응답 시간 | 3,068.3 ms |
| object | `chat.completion` |
| finish_reason | `stop` |
| usage | 3 / 9 / 12 |

## 해석

- 외부 UI가 기존 Agent Run 경로를 OpenAI 형식으로 호출
- 모델 별칭·assistant 메시지·usage 형식 호환

## 한계

- `stream=true` 400
- system 메시지 무시, 에이전트 시스템 프롬프트 사용
- workspace·agent 기본값 고정
- 다중 턴 문맥은 요청마다 새 Run으로 전달, 대화 저장 0건
