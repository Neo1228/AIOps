# EXP-0060: 대화 내보내기·가져오기

- 날짜: 2026-12-08
- Phase / 작업: 대화 데이터 이동
- 대상: chat-api `GET /v1/conversations/{id}/export`, `POST /v1/conversations/import`

## 질문

- 대화·메시지·요약 메타데이터를 JSON으로 내보내기·재가져오기 가능한가
- 가져온 대화가 메시지 이력과 함께 조회되는가

## 원시 데이터

- 내보내기: `experiments/runs/conversation-export.json`
- 가져오기 응답: `experiments/runs/conversation-import.json`

## 재현 명령

```bash
curl -s http://127.0.0.1:8080/v1/conversations/<id>/export
curl -s -X POST http://127.0.0.1:8080/v1/conversations/import \
  -H 'Content-Type: application/json' \
  -d '{"workspace_id":"...","agent_id":"...","title":"imported","messages":[
       {"role":"user","content":"q"},{"role":"assistant","content":"a"}]}'
```

## 결과

| 항목 | 값 |
| --- | --- |
| 내보내기 형식 | `aiops.conversation.v1` |
| 내보낸 메시지 | 2 |
| 가져오기 응답 | 201 |
| 가져온 대화 제목 | `import-smoke` |
| 가져온 메시지 | 2 (user·assistant) |

## 해석

- 사용자·완료 어시스턴트 쌍을 새 ID로 저장
- 메시지 상태·내용·완료 시각 보존
- 요약 메타데이터는 내보내기 문서에 포함, 가져오기에서는 미복원

## 한계

- FAILED·OUTCOME_UNKNOWN 메시지 미가져오기
- 요약 본문 복원 0건
- 가져오기 멱등 키는 새로 생성
