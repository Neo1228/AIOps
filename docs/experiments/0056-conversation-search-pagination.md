# EXP-0056: 대화 검색·페이지네이션·삭제

- 날짜: 2026-12-08
- Phase / 작업: 대화 목록 관리
- 환경: 로컬 Compose 스택, chat-api 8080

## 질문

- 대화 목록이 검색·페이지네이션·소프트 삭제를 지원하는가
- UI 검색 결과와 active 항목이 표시되는가

## 원시 데이터

- 스크린샷: `docs/experiments/assets/chat-ui-search.png`
- API 시험: `ConversationControllerTests.paginatesSearchesAndDeletesConversations`

## 재현 명령

```bash
curl -s 'http://127.0.0.1:8080/v1/conversations?workspace_id=00000000-0000-4000-8000-000000000001&limit=2'
curl -s 'http://127.0.0.1:8080/v1/conversations?workspace_id=00000000-0000-4000-8000-000000000001&q=안녕'
curl -s -X DELETE 'http://127.0.0.1:8080/v1/conversations/<id>'
cd target-system
./gradlew :services:chat-api:test --tests '*ConversationControllerTests' --console=plain
```

## 결과

| 항목 | 값 |
| --- | --- |
| 페이지 크기 2 | 2건 + `next_page_token` |
| 다음 페이지 | 1건 |
| 검색 `안녕` | 1건 |
| active 항목 | `6380a6a5` |
| 삭제 | 204, 이후 목록 제외 |

## 해석

- 제목·메시지 본문 부분 일치 검색
- 커서 `(created_at, conversation_id)`로 안정적인 다음 페이지
- 소프트 삭제는 목록·조회에서 제외, 기존 메시지 보존

## 한계

- 검색은 `ILIKE` 부분 일치. 형태소·랭킹 0건
- 삭제 복구·휴지통 0건
- UI 검색은 입력 250 ms 디바운스
