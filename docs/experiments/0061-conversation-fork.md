# EXP-0061: 대화 분기

- 날짜: 2026-12-08
- Phase / 작업: 대화 분기
- 대상: `POST /v1/conversations/{id}/fork`

## 질문

- 지정 assistant 메시지까지 새 대화로 복제 가능한가
- 분기 대화의 메시지 수와 제목이 올바른가

## 원시 데이터

- `ConversationControllerTests.exportsAndImportsConversation`의 fork 절
- `target-system/services/chat-api/build/test-results/test/`

## 재현 명령

```bash
curl -s -X POST http://127.0.0.1:8080/v1/conversations/<id>/fork \
  -H 'Content-Type: application/json' \
  -d '{"through_message_id":"<assistant-message-id>"}'
cd target-system
./gradlew :services:chat-api:test --tests '*ConversationControllerTests' --console=plain
```

## 결과

| 항목 | 값 |
| --- | --- |
| 분기 응답 | 201 |
| 제목 | 원본 + `(fork)` |
| 분기 메시지 | 2 |
| 메시지 상태 | user ACCEPTED, assistant COMPLETED |

## 해석

- export 문서의 메시지 ID로 분기 지점 지정
- user/assistant 완료 쌍만 새 ID로 복제
- UI assistant 메시지에 `분기` 버튼 추가

## 한계

- assistant 메시지에서만 분기
- 분기 계보(parent-child) 저장 0건
- 요약·오류 메시지 복제 0건
