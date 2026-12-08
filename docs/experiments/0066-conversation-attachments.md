# EXP-0066: 대화 텍스트 첨부

- 날짜: 2026-12-08
- Phase / 작업: 대화 첨부
- 대상: `POST /v1/conversations/{id}/attachments`, `ConversationService.contextMessages`

## 질문

- 대화에 텍스트 첨부 추가·목록·삭제 가능 여부
- 첨부 내용이 Agent Run 맥락에 현재 사용자 메시지 앞으로 포함되는가
- 대화당 상한·미디어 타입·빈 내용을 거절하는가
- 첨부가 대화 메시지 이력에 저장되지 않는가

## 원시 데이터

- `target-system/services/chat-api/build/test-results/test/`
- `ConversationAttachmentControllerTests`, `ConversationServiceTests`
- 계약: `contracts/http/chat-api.openapi.yaml` (`listAttachments`, `uploadAttachment`, `deleteAttachment`)

## 재현 명령

```bash
cd target-system
./gradlew :services:chat-api:test --console=plain
./gradlew :services:chat-api:test --tests '*ConversationAttachmentControllerTests' --tests '*ConversationServiceTests' --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 업로드 | 201, `filename`·`media_type`·`content_chars` |
| 목록 | 1건, 본문 제외 |
| 삭제 | 204, 목록 0건 |
| 상한 | 3번째 업로드 409 `ATTACHMENT_LIMIT_EXCEEDED` |
| 미디어 타입 | `application/octet-stream` 422 `INVALID_ATTACHMENT` |
| 빈 내용 | 400 `INVALID_REQUEST` |
| 부재 | 대화 404, 첨부 404 |
| 맥락 | 첨부 텍스트가 현재 사용자 메시지 앞에 포함 |
| 기존 대화 | `:services:chat-api:test` 통과 |
| 내보내기·가져오기 | 첨부 1건 포함·복원 |
| 분기 | 자식 대화 첨부 1건 |
| 본문 조회 | 200, `content` |
| 다운로드 | 200, `Content-Disposition` |
| 교체 | 200, 파일명·내용 반영 |
| 교체 오류 | 422 |
| 전체 검사 | `make check` 통과 |

## 해석

- 첨부는 `conversation_attachment` 테이블에 대화 한정 저장
- `contextMessages`가 8,000자 상한의 첨부 맥락을 현재 사용자 메시지 앞에 삽입
- 대화 이력·메시지 테이블에는 첨부 행 0건

## 한계

- 업로드 지연·메모리 사용량 미측정
- 바이너리·PDF·이미지 미지원
- 브라우저 UI 업로드 스모크 미실행
- 대용량·바이너리 첨부 미지원
