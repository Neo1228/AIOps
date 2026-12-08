# EXP-0057: 대화 휴지통·복구

- 날짜: 2026-12-08
- Phase / 작업: 대화 삭제 복구
- 대상: chat-api `GET /v1/conversations?trash=true`, `POST /v1/conversations/{id}/restore`

## 질문

- 삭제한 대화가 휴지통 목록에 남는가
- 복구 후 일반 목록과 조회에 다시 나타나는가

## 원시 데이터

- `ConversationControllerTests.paginatesSearchesAndDeletesConversations`
- `target-system/services/chat-api/build/test-results/test/`

## 재현 명령

```bash
cd target-system
./gradlew :services:chat-api:test --tests '*ConversationControllerTests' --console=plain
```

## 결과

| 단계 | 결과 |
| --- | --- |
| 삭제 | 204 |
| 일반 목록 | 0건 |
| 휴지통 목록 | 1건 |
| 복구 | 204 |
| 복구 후 일반 목록 | 1건 |

## 해석

- `deleted_at` 소프트 삭제로 메시지 보존
- 휴지통 필터와 복구 API 동작
- UI 휴지통 보기·복원 버튼 연결

## 한계

- 영구 삭제·보존 기간 0건
- 휴지통 페이지네이션 UI 미검증
