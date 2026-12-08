# EXP-0051: L2 LLM 대화 요약

- 날짜: 2026-12-08
- Phase / 작업: 대화 요약 L2
- 엔드포인트: `POST /v1/conversation-summaries`
- 모델: `aiops-chat-small` → `gpt-4o-mini`

## 질문

- agent-orchestrator가 Run과 분리된 요약 호출에서 쿼터를 사용하며 요약을 반환하는가
- 지연·토큰 사용량은 얼마인가

## 원시 데이터

- `experiments/runs/l2-summary-openai.json`

## 재현 명령

```bash
curl -s -X POST http://127.0.0.1:8081/v1/conversation-summaries \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: summary-1' \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000001",
       "messages":[{"role":"USER","content":"..."}],
       "max_output_tokens":128}'
```

## 결과

| 지표 | 값 |
| --- | --- |
| 응답 시간 | 2560.1 ms |
| 입력 토큰 | 98 |
| 출력 토큰 | 54 |
| 요약 | 두 가설(DB 풀 고갈·외부 결제 API 지연)과 확인 지표 보존 |

## 해석

- Run과 분리된 경로에서도 쿼터 예약·확정 경로를 재사용
- 입력 대화의 핵심 가설과 확인 항목을 요약에 유지

## 한계

- 단일 요청·짧은 대화
- 요약 정확도 자동 평가 0건
- OpenAI 비용·rate limit 변동 미측정
