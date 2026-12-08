# EXP-0059: OpenAI 호환 SSE 스트리밍

- 날짜: 2026-12-08
- Phase / 작업: OpenAI 호환 스트리밍
- 대상: `POST /v1/chat/completions` `stream=true`

## 질문

- 외부 UI가 요구하는 `chat.completion.chunk`·`[DONE]` 형식을 반환하는가
- Agent Run 동기 완료 후 본문 분할 전송이 동작하는가

## 원시 데이터

- `experiments/runs/openai-stream.txt`

## 재현 명령

```bash
curl -N -s -X POST http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aiops-chat-small","messages":[{"role":"user","content":"stream test: reply with OK"}],"stream":true}'
```

## 결과

| 항목 | 값 |
| --- | --- |
| SSE 줄 | 8 |
| 첫 chunk | `delta.role=assistant` |
| 본문 chunk | `delta.content=OK` |
| 종료 | `finish_reason=stop` |
| 마지막 | `data: [DONE]` |
| 총 시간 | 약 2.97 s |

## 해석

- OpenAI 호환 SSE 형식으로 응답
- 토큰 단위가 아니라 Agent Run 완료 후 24자 단위 분할 전송
- 외부 UI 스트리밍 파서와 호환되는 최소 형식 확보

## 한계

- 첫 토큰 지연은 Agent Run 전체 완료 시간과 동일
- 중간 오류는 `data: {"error":...}` 후 `[DONE]`
- 스트리밍 취소·부분 저장 0건
