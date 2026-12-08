# EXP-0062: 대화 분기 계보

- 날짜: 2026-12-08
- Phase / 작업: 분기 계보·요약 복제
- 대상: `GET /v1/conversations/{id}/lineage`

## 질문

- 분기 대화의 부모·자식 계보 조회 가능한가
- 부모 대화에서 자식 목록이 조회되는가

## 원시 데이터

- `ConversationControllerTests.exportsAndImportsConversation`의 lineage 절
- `target-system/services/chat-api/build/test-results/test/`

## 재현 명령

```bash
curl -s http://127.0.0.1:8080/v1/conversations/<child-id>/lineage
cd target-system
./gradlew :services:chat-api:test --tests '*ConversationControllerTests' --console=plain
```

## 결과

| 항목 | 값 |
| --- | --- |
| 자식 lineage.parent | 원본 conversation_id |
| 자식 tree.ancestors | 1 |
| 부모 tree.descendants | 1 |
| 부모 lineage.children | 1건 |
| 자식 through_message_id | 복제된 message_id |
| DB | `conversation_fork` V6 |

## 해석

- 분기 시 계보 1건 저장
- 부모·자식 양방향 조회
- UI에 부모·분기 이동 버튼 추가

## 한계

- 다단계 트리 전체 조회 API 추가, 다단계 데이터 시험 0건
- 요약 복제는 구현했으나 전용 시험 0건
- 분기 삭제·재분기 UI 미검증
