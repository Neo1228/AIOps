---
id: ADR-0061
title: 채팅 인라인 증거 - latest_evidence 툴과 이미지 렌더링
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- 인프라 증거가 `docs/evidence/` 파일과 PR 링크에만 존재, 채팅 답변과 분리
- 사용자가 증거를 확인하려면 파일 경로를 직접 열어야 함
- 에이전트가 "지표 화면 첨부"를 말해도 채팅에 이미지 0건

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 기존 증거 산출 | PNG 2장 + JSON + Markdown | `docs/evidence/2026-12-08/` |
| 채팅 이미지 렌더링 | 0건 | 기존 `static/index.html` |
| 증거 조회 툴 | 0건 | 기존 tool-runtime 툴 목록 |
| 최신 manifest 조회 | 200 | `GET /v1/evidence/latest` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 파일 경로 안내 | 사용자가 수동으로 열어야 함 |
| Markdown 링크 | 클릭 후 외부 화면, 대화 흐름 단절 |
| PR 첨부 | 운영 채팅에서 사용 불가 |
| 데이터 URI | 본문 크기·메모리 증가 |

## 요구사항

- 증거 이미지를 채팅 말풍선 안에 표시
- 에이전트가 증거 URL을 도구 결과로 획득
- 디렉터리 탈출·비이미지 파일 차단
- 증거 부재·chat-api 장애의 은폐 금지
- 기존 메시지 스키마 변경 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 텍스트만 | 변경 0건 | 이미지 확인 불가 |
| 외부 링크 | 구현 단순 | 대화 흐름 단절 |
| 데이터 URI | 서버 0건 | 본문 비대·캐시 불가 |
| **정적 이미지 엔드포인트 + Markdown 이미지** | **기존 content 재사용·캐시** | content 길이 제한 |
| 전용 첨부 테이블 | 메타데이터 풍부 | 마이그레이션·계약 확대 |

## 선정 이유

메시지 content가 이미 Markdown을 담고, UI가 안전한 이미지 URL만 렌더링하면 스키마·계약 변경 없이 동작한다. 증거 파일은 `docs/evidence/`에 남아 실험 보고서와 같은 원본을 공유한다.

## 단계 검토

| 단계 | 방식 (하위·대체 포함) | 판정 |
| --- | --- | --- |
| 1 | 파일 경로·텍스트 요약 | 이미지 확인 불가 |
| 2 | Markdown 링크·PR 첨부 | 대화 흐름 단절 |
| 3 | 정적 엔드포인트 + 인라인 이미지 | 채택 |
| 4 | 전용 증거 첨부 테이블·주석 | 메시지 메타데이터 필요 시 상향 |

## 결정

- chat-api `GET /v1/evidence/latest`: 최신 `evidence.json`의 이미지 경로
- chat-api `GET /v1/evidence/{date}/{file}`: PNG·JPEG·WebP만, 루트 밖 차단
- tool-runtime `latest_evidence`: chat-api manifest 조회, 실패 시 `available=false`
- `assistant-basic` 허용 툴에 `latest_evidence` 추가 (V9)
- chat UI: assistant content의 `![alt](url)` 중 `/v1/evidence/`·localhost URL만 `<img>` 렌더링
- 수동 `증거` 버튼: 최신 증거 2장을 대화에 추가

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 채팅 이미지 렌더링 | assistant 메시지 인라인 |
| 증거 URL 출처 | `docs/evidence` 마운트 |
| 메시지 스키마 변경 | 0건 |
| 경로 탈출 테스트 | 404 |
| 툴 장애 출력 | `available=false` |

## 재현 조건

```bash
make evidence-capture TRACE_ID=<32자 hex> FROM=<epoch_ms> TO=<epoch_ms> OUT=docs/evidence/<날짜>
make up
curl -s localhost:8080/v1/evidence/latest
curl -s -o /tmp/metrics.png localhost:8080/v1/evidence/<날짜>/metrics.png
```

## 트레이드오프

- 메시지 content에 이미지 URL 문자열 잔존
- 정적 파일 서빙 범위를 `docs/evidence`로 제한
- 브라우저가 chat-api에서 이미지를 다시 조회

## 개정 (2026-12-09): 범위 조회와 UI

- `GET /v1/evidence/latest`에 `from`·`to`(ISO-8601) 추가, `generated_at` 기준 필터
- `latest_evidence` 툴에 `from`·`to` 선택 인자 추가, V12 프롬프트로 범위 호출 유도
- 채팅 UI 증거 대화상자에서 시작·끝 조회 (ADR-0062)
- `make evidence-capture`에 `INTERVAL` 추가, Grafana query interval 전달

## 남은 한계

- 이미지 자동 캡처 트리거 0건 (`make evidence-capture` 수동)
- 증거 만료·보존 정책 0건
- 이미지 접근 권한: 로컬 단일 사용자 가정
- 메시지별 증거 ID 연결 0건
