---
id: ADR-0062
title: 채팅 UI - shadcn 디자인 토큰 이식과 범위 증거 조회
status: superseded
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
superseded_by: ADR-0064
---

## 문제

- 채팅 UI가 임의 색상·간격·버튼 스타일로 구성돼 화면마다 높이·대비·상태 표현이 불일치
- assistant 응답이 이미지 외 Markdown(제목·목록·코드·표·링크)을 렌더링 미지원
- 증거 조회가 최신 1건 고정, 사용자 시간 범위·Grafana interval 지정 0건
- 모바일에서 대화 목록·첨부·전송 동작 충돌

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 기존 CSS | 단일 `<style>` 474줄, 디자인 토큰 6개 | `static/index.html` |
| 기존 Markdown | 이미지 1종만 렌더링 | `renderContent` |
| 기존 증거 API | `latest` 1건, 시간 조건 0건 | `EvidenceController` |
| 변경 후 UI | shadcn 토큰 16개, 컴포넌트 9종 | `static/index.html` |
| 검증 화면 | `chat-ui-shadcn.png`(파일 부재: 이전 정리에서 제거, 경로 비참조) | Chromium 캡처 |
| 증거 대화상자 | 시작·끝 범위 조회 | `chat-evidence-dialog.png` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 임의 CSS | 상태·간격·대비 불일치 |
| React shadcn 빌드 | Node 빌드 단계·번들·정적 자산 파이프라인 추가 |
| Tailwind CDN | 런타임 네트워크 의존, 오프라인 실험 불가 |
| 최신 증거 1건 | 시간 범위 질문 답변 불가 |

## 요구사항

- shadcn 디자인 토큰과 컴포넌트 구조 사용
- 오프라인·단일 Jar 배포 유지, Node 런타임 의존 0건
- Markdown 제목·목록·코드·표·링크·이미지 렌더링
- 증거 시작·끝 범위 조회
- 모바일 사이드바·오버레이
- 기존 API·메시지 스키마 변경 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| React + Vite + shadcn/ui | 원본 컴포넌트 | Node 빌드·번들·Docker 단계 추가 |
| Tailwind CDN | 도입 빠름 | 네트워크 의존 |
| **shadcn 토큰·컴포넌트 vanilla 이식** | **오프라인·단일 Jar** | 컴포넌트별 수동 이식 |
| 기존 CSS 유지 | 변경 0건 | 불일치 지속 |

## 선정 이유

실험 UI는 단일 정적 자산으로 배포되고, target 스택은 오프라인 재현이 우선이다. shadcn의 CSS 변수·컴포넌트 계약(Button·Card·Input·Badge·Dialog·Separator)을 vanilla로 이식해 디자인 일관성을 얻고 빌드 의존을 늘리지 않는다. Markdown은 외부 라이브러리 없이 안전한 DOM 생성으로 처리한다.

## 단계 검토

| 단계 | 방식 (하위·대체 포함) | 판정 |
| --- | --- | --- |
| 1 | 기존 임의 CSS | 대체 |
| 2 | shadcn 토큰 vanilla 이식 | 채택 |
| 3 | React shadcn/ui 빌드 | UI 복잡도 증가 시 상향 |
| 4 | 디자인 시스템 패키지 분리 | 다중 UI 생길 때 상향 |

## 결정

- shadcn dark 토큰(`--background`, `--card`, `--primary`, `--border`, `--radius`) 적용
- 컴포넌트: Button·Input·Textarea·Badge·Card·Dialog·Separator·ScrollArea·Skeleton
- Markdown: 제목·목록·코드 블록·표·인용·링크·이미지, HTML 주입 금지
- 증거 대화상자: `datetime-local` 시작·끝, `GET /v1/evidence/latest?from=&to=`
- `latest_evidence` 툴: `from`·`to` ISO-8601 선택 인자
- `make evidence-capture`: `INTERVAL=1m`으로 Grafana query interval 전달

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 정적 자산 | 단일 HTML, 외부 JS·CSS 0건 |
| Markdown | 7종 블록·4종 인라인 |
| 증거 범위 | ISO-8601 조회, 범위 밖 404 |
| 모바일 | 사이드바 오프캔버스 |
| API 계약 | `from`·`to` 추가, 기존 응답 유지 |
| 메시지 스키마 | 변경 0건 |

## 재현 조건

```bash
make up
docker compose -p aiops -f infra/compose.yaml up -d --build chat-api tool-runtime
curl 'http://127.0.0.1:8080/v1/evidence/latest?from=2026-12-08T00:00:00Z&to=2026-12-09T00:00:00Z'
make evidence-capture TRACE_ID=<id> FROM=<epoch_ms> TO=<epoch_ms> INTERVAL=1m OUT=docs/evidence/<날짜>
```

## 트레이드오프

- shadcn React 컴포넌트의 상태·접근성 기능을 수동 구현
- vanilla DOM 코드가 React 컴포넌트보다 길이 증가
- Markdown 파서가 CommonMark 전체 미지원

## 남은 한계

- 증거 다중 프레임(간격별 시계열 PNG) 0건
- Markdown 중첩 목록·각주 0건
- 라이트 테마 0건
- UI 자동화 테스트 0건
