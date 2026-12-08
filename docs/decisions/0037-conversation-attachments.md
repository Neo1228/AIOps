---
id: ADR-0037
title: 대화 텍스트 첨부 — 대화 한정 저장과 Agent Run 맥락 포함
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- AI 채팅에서 대화에 참고 문서를 붙일 수단이 없어 사용자가 문서 내용을 메시지에 직접 붙여야 함
- 첨부를 매번 새 메시지로 저장하면 대화 이력·요약·분기 계보 오염
- 파일 저장소를 새로 도입하면 Phase 16의 로컬 실험 환경과 운영 부담이 증가

## 기존 방식

- 대화·메시지·요약·분기만 존재
- Agent Run 맥락은 사용자·어시스턴트 메시지와 추출 요약으로 구성
- 첨부 개념 0건

## 측정 근거

- `ConversationServiceTests`의 맥락 조립 테스트 기존 37건
- 첨부 업로드·목록·삭제·상한 API 슬라이스 테스트 4건
- 첨부 포함 맥락 테스트 1건
- 첨부 파일 크기·업로드 지연 분포는 미측정

## 요구사항

- 대화 한정 텍스트 첨부 추가·목록·삭제
- 대화당 최대 2건, 첨부당 최대 4,000자, `text/plain`·`text/markdown`만 허용
- 첨부 내용을 Agent Run 맥락에 8,000자 이내로 포함
- 첨부의 대화 이력 메시지 미저장
- 새 인프라 없이 기존 PostgreSQL 사용
- 목록 응답의 본문 미포함

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | PostgreSQL 텍스트 컬럼. 기술 단계표의 저장 하위 단계이며 객체 저장소·검색 인덱스 불필요 |
| 하위·대체 기술과 검토한 대안 | (1) 메시지에 본문 붙여넣기: 구현 0, 대화 이력·요약 오염, 삭제·재사용 불가 → 기각. (2) 로컬 파일시스템: 컨테이너 재기동 시 유실, 볼륨·정리 정책 필요 → 기각. (3) S3·오브젝트 스토리지: 8KB 텍스트에 과잉, AWS 허용 서비스(SQS·SSM) 밖 → 기각. (4) PostgreSQL 텍스트: 기존 트랜잭션·백업·삭제 경로 재사용 → 선택 |
| 상향 조건 | 첨부가 바이너리·대용량(수 MB) 또는 대화당 수십 건으로 확대되면 오브젝트 스토리지·비동기 색인 검토. 첨부 검색이 필요하면 pgvector·전문 검색 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| PostgreSQL 텍스트 첨부 (선택) | 기존 DB·트랜잭션 재사용, 삭제 단순 | 대용량·바이너리 부적합 | EXP-0066 |
| 메시지 본문 삽입 | 변경 최소 | 이력·요약 오염 | 미해당 |
| 로컬 파일시스템 | DB 부하 0건 | 컨테이너 수명·백업 취약 | 미해당 |
| 오브젝트 스토리지 | 대용량·바이너리 | 인프라·자격 증명 추가 | 미도입 |

## 선정 이유

- `conversation_attachment` 테이블과 `ConversationAttachmentRepository`로 대화 한정 저장
- `ConversationAttachment.contextText`가 2건·8,000자 상한으로 맥락 문자열 생성
- `ConversationService.contextMessages`가 요약·이력 뒤, 현재 사용자 메시지 앞에 첨부 맥락 삽입
- 목록 응답은 `content_chars`만 노출해 본문 전송 최소화
- UI는 파일 선택 -> 텍스트 읽기 -> JSON 업로드, 4,000자 초과 차단

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 첨부 API | `cd target-system && ./gradlew :services:chat-api:test --tests '*ConversationAttachmentControllerTests'` | 4건 통과 |
| 맥락 포함 | `ConversationServiceTests` | 첨부 텍스트가 현재 사용자 메시지 앞에 포함 |
| 기존 대화 | `:services:chat-api:test` | 통과 |
| 내보내기·가져오기·분기 | `ConversationControllerTests` | 첨부 1건 왕복·복제 |
| 본문 조회·다운로드·교체 | `ConversationAttachmentControllerTests` | 200·404·422, 원문 헤더 |
| 계약 | `contracts/http/chat-api.openapi.yaml` | YAML 파서 통과 |
| 전체 검사 | `make check` | 통과 |

- 업로드 지연·파일 크기별 메모리 사용량 미측정
- 브라우저 UI 스모크 미실행

## 트레이드오프

- 텍스트만 지원: PDF·이미지·바이너리 미지원
- 첨부 본문을 매 요청마다 맥락에 넣어 토큰 사용량 증가
- 대화당 2건 상한과 4,000자 제한
- 첨부 개수 검사와 삽입이 트랜잭션이지만 다중 인스턴스 동시 업로드의 상한 경합은 DB 제약 미적용

## 남은 한계

- 바이너리·대용량 첨부 미지원
- 첨부 내용 검색·미리보기·다운로드 API 미구현
- 대용량·바이너리 첨부 미지원
- 실제 브라우저 업로드 스모크 미실행

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:chat-api:test`
- 마이그레이션: `V7__add_conversation_attachment.sql`
- 환경: JDK 21, PostgreSQL(통합 시)

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.
