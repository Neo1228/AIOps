# EXP-0069: 대화 첨부 본문 검색

- 날짜: 2026-12-08
- Phase / 작업: 첨부 검색
- 대상: `GET /v1/conversations/{id}/attachments/search`, `content_search`

## 질문

- 첨부 본문 키워드가 순위·snippet과 함께 반환되는가
- 대화 ID 조건이 다른 대화 첨부를 제외하는가
- 빈 질의·긴 질의·limit 범위 밖을 거절하는가
- 교체·삭제 후 검색 결과가 갱신되는가

## 원시 데이터

- `target-system/services/chat-api/build/test-results/test/`
- `target-system/services/chat-api/build/test-results/integrationTest/`
- `ConversationAttachmentControllerTests`, `JdbcConversationAttachmentRepositoryTests`
- 계약: `contracts/http/chat-api.openapi.yaml` (`searchAttachments`)

## 재현 명령

```bash
cd target-system
./gradlew :services:chat-api:test --tests '*ConversationAttachmentControllerTests' --console=plain
./gradlew :services:chat-api:integrationTest --tests '*JdbcConversationAttachmentRepositoryTests' --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 일치 검색 | 1건, filename·snippet·rank 반환 |
| 불일치 검색 | 0건 |
| 빈 질의 | 400 |
| limit 11 | 400 |
| 빈 DB 검색 | 0건 |
| 교체 후 검색 | 새 키워드 1건 |
| 삭제 후 조회 | 0건 |
| API 테스트 | 6건 통과 |
| DB 통합 시험 | 2건 (Compose PostgreSQL) |
| 전체 검사 | `make check` 통과 |

## 해석

- V8 `content_search` 생성 열과 GIN 색인 사용
- `plainto_tsquery`·`ts_rank_cd`·`ts_headline`으로 순위·발췌
- 대화 ID 조건으로 첨부 격리
- 교체·삭제는 기존 저장소 경로 재사용

## 한계

- 검색 지연·Recall·snippet 품질 미측정
- 한국어 형태소·동의어·오타 검색 미지원
- 대화 간 통합 검색 0건
- UI 검색 결과에서 첨부로 이동하는 동작 미검증

## 추가 확인

| 항목 | 결과 |
| --- | --- |
| 공백 질의 | 400 `INVALID_REQUEST` |
| 201자 질의 | 400 `INVALID_REQUEST` |
| limit 0·11 | 400 `INVALID_REQUEST` |
| 대화 격리 | 대화 ID 조건으로 다른 대화 제외 |
| snippet 태그 | `ts_headline` 기본 `<b>` 포함 가능 |

### 관측 한계

- 검색 결과 순위는 `ts_rank_cd` 기본값이며 도메인 평가 0건
- 첨부 2건 규모에서 색인 이득 미측정
- 검색어 하이라이트 UI 미구현
- 한국어 형태소 사전 미적용
- 검색 결과 정렬은 rank 내림차순, 동률은 생성 시각 내림차순
- V8 마이그레이션은 기존 첨부 본문을 자동 색인
- 검색 API는 대화 존재 확인 후 조회
