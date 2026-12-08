---
id: ADR-0056
title: 인프라 증거 캡처 - Grafana 지표·Tempo trace 실제 화면
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- AI 에이전트의 지표·trace 텍스트 설명만으로는 담당자의 화면 재확인 필요
- 채팅·PR용 실제 Grafana 지표·Tempo trace waterfall 캡처 절차 0건
- 수동 스크린샷의 time range 불일치·빈 구간 위험

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 캡처 시간 | 14.913초 (지표+ trace) | `docs/evidence/2026-12-08/evidence.json` |
| 지표 PNG | 209.2KB | `metrics.png` |
| trace PNG | 137.3KB | `trace.png` |
| trace | `cd782b1e7ebbd15a03fe3adfd306bb42` | Tempo Explore |
| time range | 고정 epoch ms | `evidence.json` |
| 로그인 | Grafana admin, Skip password | Playwright |
| 실행 | `make evidence-capture` | Makefile |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 텍스트 지표 설명 | 화면 재확인 필요 |
| 수동 스크린샷 | time range·로그인·재현성 |
| Grafana Image Renderer | dashboard 패널만, Explore trace 미지원 |
| 합성 차트 | 실제 화면 아님 |

## 요구사항

- Grafana 지표 dashboard 실제 화면
- Tempo trace waterfall 실제 화면
- 고정 epoch ms time range
- PNG + JSON manifest + Markdown
- 채팅·PR에 바로 첨부 가능
- 로컬 자격 증명 외 저장 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Playwright + system Chrome | dashboard·Explore 모두 캡처 | 호스트 Chrome 의존 |
| Grafana Image Renderer | 공식 renderer | Explore trace 미지원 |
| Chrome headless CLI | 설치 0건 | 로그인·대기 제어 어려움 |
| 수동 캡처 | 단순 | 재현성·자동화 0건 |

## 선정 이유

Grafana Explore trace waterfall은 일반 dashboard renderer 캡처 대상이 아니다. Playwright로 로그인·대기·전체 화면 캡처를 코드에 고정하며, 지표 dashboard도 같은 경로로 처리한다. 시스템 Chrome을 사용해 브라우저 다운로드 0건이다.

## 결정

- `experiments/tools/infra_evidence.py`
- Playwright Chromium + `CHROME_PATH` 시스템 Chrome
- Grafana admin 로그인, 최초 비밀번호 변경 Skip
- dashboard URL: `/d/<uid>?...&from=<ms>&to=<ms>&kiosk`
- trace URL: `/explore?left={tempo datasource, traceql query}`
- 출력: `metrics.png`, `trace.png`, `evidence.json`, `evidence.md`
- Make target `evidence-capture`

```mermaid
flowchart LR
  A[Agent] --> T[infra_evidence.py]
  T --> B[Playwright Chrome]
  B --> G[Grafana dashboard]
  B --> E[Tempo Explore]
  G --> M[metrics.png]
  E --> R[trace.png]
  M --> C[Chat / PR]
  R --> C
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 텍스트 설명 | 실제 화면 0건 |
| 하위 | L1 | 수동 스크린샷 | 재현성 0건 |
| 대체 | L2 | Grafana Image Renderer | dashboard만 |
| 채택 | L3 | Playwright 실제 화면 | dashboard·trace |
| 상위 | L4 | 전용 캡처 서비스 | 현재 단일 호스트에 과도 |

상향 조건: 다중 사용자·격리 실행·캡처 서비스 API가 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 지표 PNG | 생성 |
| trace PNG | 생성 |
| manifest | JSON |
| Markdown | 생성 |
| time range | 고정 |
| 실행 시간 | 14.913초 |

## 트레이드오프

- 호스트 Chrome 경로 의존
- Grafana admin 자격 증명 필요
- 화면 크기·해상도 고정
- Playwright 의존성 추가 (약 46.5MB)
- 캡처 시 Grafana UI 상태·로딩 대기 필요
- trace URL은 Grafana 버전에 따라 형식 변경 가능

## 남은 한계

- Docker 격리 캡처 0건
- 다중 Grafana·Tempo 테넌트 0건
- 화면 요소별 crop·주석 0건
- 캡처 실패 재시도·타임아웃 세밀 제어 0건
- 이미지 민감정보 마스킹 0건
- CI 환경 Chrome 0건
- 로그인 세션 재사용 0건

## 재현 조건

```bash
make evidence-capture \
  TRACE_ID=cd782b1e7ebbd15a03fe3adfd306bb42 \
  FROM=1796735832049 TO=1796736732141 OUT=docs/evidence/2026-12-08
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.
