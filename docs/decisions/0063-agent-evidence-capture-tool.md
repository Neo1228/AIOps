---
id: ADR-0063
title: 에이전트 증거 캡처 툴 - evidence-capture 서비스와 timeout 예산
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- `latest_evidence`는 기존 증거만 조회하고, 에이전트의 새 Grafana·Tempo 캡처 생성 불가
- 호스트 OMP만 `make evidence-capture` 실행 가능, target 채팅 에이전트와 경로 분리
- 캡처는 실제 브라우저 작업으로 17.9초가 걸리지만 기존 tool-runtime read timeout 5초, Agent Run 20초로 실행 불가
- Grafana `/render` API는 현재 구성에서 500 반환, 대안 아님

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 실제 캡처 | 17.939초 | evidence-capture API 실행 |
| metrics PNG | 1100×700, 31,454 bytes | `docs/evidence/20261208T131700-cd782b1e-1796735820000/metrics.png` |
| trace PNG | 1100×700 | 같은 디렉터리 |
| Grafana render API | HTTP 500 | `/render/d/aiops-target-system` |
| 기존 timeout | tool read 5s, Run 20s | `application.yml` |
| 변경 timeout | tool read 70s, Run 90s, chat read 100s | SSM·application.yml |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 호스트 CLI | target 에이전트가 실행 불가 |
| Grafana render API | 500, 이미지 렌더러 미설치 |
| Mock 이미지 | 실제 화면 아님 (R3 위반) |
| 캡처를 비동기 큐로 분리 | 결과 대기·폴링·도구 2개 필요 |

## 요구사항

- 에이전트가 `capture_evidence` 툴로 직접 캡처
- trace ID·from·to·interval 지정
- 실제 Grafana dashboard·Tempo trace PNG
- 캡처 실패의 성공 가장 금지
- 기존 `docs/evidence`와 chat UI 경로 공유
- 경로 탈출·임의 URL 차단

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 호스트 브라우저 브리지 | 기존 Chrome 재사용 | target 컨테이너에서 호스트 접근 불가 |
| Grafana render API | 서버 측 렌더 | HTTP 500, renderer 미설치 |
| **Playwright 캡처 서비스** | **실제 브라우저·같은 코드** | 이미지·메모리 증가 |
| 비동기 캡처 큐 | 긴 timeout 불필요 | 폴링·도구·상태 추가 |

## 선정 이유

Playwright 캡처를 독립 서비스로 두면 target 에이전트가 HTTP 툴로 호출하고, 호스트 OMP와 같은 방식으로 실제 화면을 만든다. 캡처 시간은 서비스 내부에서만 소비하고, tool-runtime은 단일 요청으로 결과 URL을 받는다.

## 단계 검토

| 단계 | 방식 (하위·대체 포함) | 판정 |
| --- | --- | --- |
| 1 | 기존 증거 조회만 | 캡처 요구 미충족 |
| 2 | 호스트 CLI·수동 캡처 | 에이전트 연계 불가 |
| 3 | Playwright 캡처 서비스 + HTTP 툴 | 채택 |
| 4 | 캡처 큐·비동기 폴링 | 동시 캡처 증가 시 상향 |

## 결정

- `target-system/external/evidence-capture`: FastAPI, Playwright Chromium, 포트 8092
- `POST /v1/captures`: `trace_id`, `from`, `to`, `interval`, `dashboard_uid`
- 출력: `/evidence/<YYYYMMDDTHHMMSS>-<trace8>-<from_ms>/`
- chat-api가 `docs/evidence`를 공유 마운트해 `/v1/evidence/...`로 서빙
- tool-runtime `capture_evidence`: 60초 timeout, 실패 시 `captured=false`
- agent `assistant-basic`: V14 툴 허용·프롬프트
- timeout: tool read 70s, Agent Run 90s, chat-api read 100s, SSM 초기값 동일
- 단일 캡처 락, 동시 요청 503, 범위 24시간 상한

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 실제 캡처 | 17.939초, PNG 2장 |
| API | 201, `captured=true` |
| 툴 | `captured=true`, URL 2건 |
| 서비스 상태 | `/health` 200 |
| 출력 경로 | `docs/evidence/20261208T131700-cd782b1e-1796735820000/` |
| 기존 UI | 새 캡처를 `/v1/evidence/latest`로 조회 |

## 재현 조건

```bash
docker compose -p aiops -f infra/compose.yaml up -d --build evidence-capture tool-runtime agent-orchestrator
curl -s -X POST http://127.0.0.1:8092/v1/captures \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-capture-token' \
  -d '{"trace_id":"cd782b1e7ebbd15a03fe3adfd306bb42","from":"2026-12-08T22:17:00+09:00","to":"2026-12-08T22:33:00+09:00","interval":"1m"}'
```

## 트레이드오프

- Playwright 이미지 약 1GB대, 컨테이너 메모리 2GB
- 캡처 1건이 15~25초, Agent Run timeout 90초로 증가
- 동시 캡처 1건 제한, 대기 요청 503
- 브라우저·Grafana 로그인 실패 시 502

## 개정 (2026-12-09): 단일 패널·설명

- 전체 dashboard 대신 `dashboard_uid`·`panel_id` 기반 Grafana `d-solo` 단일 패널 캡처
- dashboard catalog: target-system·postgres·logs·spanmetrics·traces
- 5개 dashboard 실측: EXP-0090, 13.683~18.613초, PNG 1100×700
- 기본 `panel_id=4` (p95 지연), 선택: 3 오류율, 6 DB active, 7 DB pending, 8 DB timeout, 10 모델 p95, 11 모델 호출, 15 툴 p95
- captureresponse에 `panel_title`·`panel_description`·`panel_observation`·`dashboard_url`·`trace_explore_url` 포함, agent V16이 답변에 설명·링크 포함
- 실제 캡처 1100×700 단일 패널, 31,454 bytes
- 전체 dashboard 캡처는 제거하지 않고 `panel_id` 미지정 시 기본 패널 사용

## 남은 한계

- 다중 프레임(간격별 PNG 시퀀스) 0건
- 캡처 큐·재시도 0건
- 캡처 결과의 자동 삭제·보존 정책 0건
- Tempo trace 없음·Grafana 패널 빈 구간 판정 0건

## 개정 (2026-12-09): trace 캡처 경로

- Grafana Explore `traceId` 조회 후 Trace panel에서 `Show all spans` 클릭
- `section[data-testid="data-testid Panel header Trace"]` panel 단위 screenshot
- 자체 HTML waterfall 제거 (Grafana와 이중 경로 방지)
- `trace_observation`은 Grafana panel text에서 spans·services·duration 추출
- 실측: 1080×493 PNG, span 4, 5.85ms

## 개정 (2026-12-09): trace 높은 패널 crop

- span 목록이 가상 스크롤이라 뷰포트가 낮으면 높은 trace의 하단이 빈 영역으로 캡처
- trace 캡처 뷰포트 높이 2400, 패널 clip 높이 상한 1400
- 실측: 46 spans·5 services trace, 1080×1909(하단 빈 영역) → 1080×1400 전체 waterfall (EXP-0100)
