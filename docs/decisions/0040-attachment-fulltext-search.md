---
id: ADR-0040
title: 대화 첨부 본문 검색 — PostgreSQL tsvector와 GIN
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 대화 첨부가 2건·8,000자까지 늘어나도 본문 검색 수단이 없어 사용자가 파일을 열어 확인해야 함
- 첨부 목록은 메타데이터만 제공하고, 어떤 첨부가 현재 질문과 관련성 확인 불가
- 외부 검색 엔진을 도입하면 Phase 16 로컬 실험 환경의 인프라·동기화 부담 증가

## 기존 방식

- `conversation_attachment` 테이블과 추가·목록·조회·교체·삭제 API
- 본문은 Agent Run 맥락에 전체 포함
- 검색은 대화 제목·메시지 본문 ILIKE에 한정

## 측정 근거

- `ConversationAttachmentControllerTests` 검색 2건·오류 1건
- `JdbcConversationAttachmentRepositoryTests` tsvector 검색·교체·삭제 2건
- 검색 지연·Recall 분포 미측정

## 요구사항

- 대화 한정 첨부 본문 키워드 검색
- 순위 내림차순 결과와 발췌 snippet
- 빈 질의·200자 초과·limit 1~10 외 오류
- 본문 저장·검증 규칙 재사용
- 외부 검색 인프라 미도입

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | PostgreSQL 전문 검색. 기술 단계표의 DB 하위 단계이며 검색 엔진 미도입 |
| 하위·대체 기술과 검토한 대안 | (1) `ILIKE '%q%'`: 구현 0, 순위·발췌 0건, 대화당 2건이라도 순위 품질 낮음 → 기각. (2) trigram(`pg_trgm`): 오타·부분 일치 강점, 현재 키워드 검색·순위 요구에 과잉 → 보류. (3) Elasticsearch: 게이트 기술·동기화 비용, 첨부 8KB 규모에 과잉 → 미도입. (4) PostgreSQL `tsvector` + GIN: 기존 DB·트랜잭션 재사용, 순위·snippet 지원 → 선택 |
| 상향 조건 | 첨부가 대화당 수십 건·수 MB로 늘거나 다국어 형태소 분석·오타 허용이 필요하면 trigram·검색 엔진 검토. 검색 Recall이 요구 미달이면 색인 모델·사전 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| PostgreSQL `tsvector` (선택) | 순위·snippet, 기존 DB, GIN 색인 | `simple` 구성은 형태소 분석 0건 | EXP-0069 |
| `ILIKE` | 구현 최소 | 순위·발췌 0건 | 미해당 |
| `pg_trgm` | 부분 일치·오타 | 순위·언어 처리 한계 | 보류 |
| Elasticsearch | 대규모 검색 | 게이트 기술·동기화 | 미도입 |

## 선정 이유

- V8에서 `content_search` 생성 열 `to_tsvector('simple', content)`와 GIN 색인 추가
- 조회는 `plainto_tsquery('simple', :q)`와 `ts_rank_cd`, `ts_headline` 사용
- 대화 ID 조건으로 다른 대화 첨부 격리
- API는 `GET /v1/conversations/{id}/attachments/search?q=&limit=`
- 결과는 `attachment_id`·`filename`·`media_type`·`snippet`·`rank`

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| API 검색 | `./gradlew :services:chat-api:test --tests '*ConversationAttachmentControllerTests'` | 일치 1건·불일치 0건·빈 질의 400 |
| DB 검색 | `./gradlew :services:chat-api:integrationTest --tests '*JdbcConversationAttachmentRepositoryTests'` | tsvector 검색·교체·삭제 (Compose PostgreSQL) |
| 기존 채팅 | `:services:chat-api:test` | 통과 |
| 전체 검사 | `make check` | 통과 |

- 검색 지연·Recall·snippet 품질 미측정

## 트레이드오프

- `simple` 구성은 한국어 형태소 분석 미지원으로 조사·어미 변형 검색 취약
- 생성 열·GIN 색인으로 저장 공간·쓰기 비용 증가
- snippet은 `ts_headline` 기본 표시로 `<b>` 태그 포함 가능성

## 남은 한계

- 한국어 형태소·동의어·오타 검색 미지원
- 대화 간 통합 첨부 검색 미구현
- 검색 결과에서 첨부 본문으로 바로 이동하는 UI 동작 미검증
- 검색 지연·처리량 미측정

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:chat-api:test`, `./gradlew :services:chat-api:integrationTest`
- 마이그레이션: `V8__add_attachment_search.sql`
- 환경: JDK 21, Compose PostgreSQL

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 추가 검증

- 공백 질의·201자 질의·limit 0·11 모두 400
- 대화 ID 조건의 검색 결과 포함
- 교체·삭제 후 검색 결과 갱신
