---
id: ADR-0064
title: 채팅 UI - React·Vite·shadcn/ui 전면 교체
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes: ADR-0062
---

## 문제

- 기존 채팅 UI는 단일 `index.html`의 수작업 CSS와 vanilla DOM 코드로 유지비 증가
- shadcn 디자인 토큰만 이식하고 React 컴포넌트·Radix 접근성 기능은 미사용
- 화면이 늘수록 상태·포커스·모달·스크롤 처리 중복
- UI 소스와 Java 정적 자산이 한 파일에 섞여 빌드 경계가 불명확

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 기존 UI | `index.html` 907줄, CSS·JS 인라인 | 삭제 전 `static/index.html` |
| 새 UI 빌드 | Vite 1925 modules, 1.52초 | `ui/dist/` |
| JS 번들 | 510.33 kB, gzip 158.93 kB | `ui/dist/assets/index-*.js` |
| CSS 번들 | 42.89 kB, gzip 7.92 kB | `ui/dist/assets/index-*.css` |
| 패키지 | 276개 | `ui/package-lock.json` |
| 실제 화면 | 데스크톱·모바일·증거 대화상자 | `docs/evidence/2026-12-08/chat-mono*.png` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 단일 `index.html` | CSS·JS·마크업 결합, 테스트 어려움 |
| vanilla shadcn 토큰 | Radix 접근성·컴포넌트 상태 직접 구현 |
| Tailwind CDN | 런타임 네트워크 의존 |
| React 없이 유지 | 상태 증가 시 수동 DOM 동기화 |

## 요구사항

- shadcn/ui 컴포넌트와 Radix primitives 실제 사용
- 대화·메시지·첨부·분기·증거·Markdown 기능 동등 이상
- 모바일 사이드바·모달 포커스·키보드 접근성
- 단일 Jar 배포 유지
- 기존 정적 `index.html` 제거

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 기존 vanilla UI | 빌드 0건 | 유지비·중복 |
| shadcn 토큰 vanilla | 오프라인 | 컴포넌트 직접 구현 |
| **React + Vite + Tailwind + shadcn/ui** | **표준 컴포넌트·접근성** | Node 빌드·번들 |
| Next.js | 서버 렌더 | 단일 Jar·정적 배포에 과도 |

## 선정 이유

shadcn/ui는 컴포넌트 소스를 저장소에 두고 Radix primitive를 사용하는 방식이다. Vite 정적 빌드를 Docker 다단계에서 만들고 Jar에 넣으면 기존 단일 Jar 배포를 유지하면서 React 상태·접근성·컴포넌트 일관성을 얻는다.

## 단계 검토

| 단계 | 방식 (하위·대체 포함) | 판정 |
| --- | --- | --- |
| 1 | vanilla shadcn 토큰 (ADR-0062) | 대체 |
| 2 | React + Vite + Tailwind + shadcn/ui | 채택 |
| 3 | UI 패키지 분리·Storybook | 화면 증가 시 상향 |
| 4 | Next.js·SSR | 다중 사용자 웹 제품 전환 시 상향 |

## 결정

- `target-system/services/chat-api/ui`: React 18, TypeScript, Vite 5, Tailwind 3
- shadcn/ui 컴포넌트: Button·Input·Textarea·Badge·Card·Dialog·Sheet·Sidebar·ScrollArea·Separator·Skeleton·Avatar·Tooltip
- Radix primitives로 Dialog·Sheet·ScrollArea·Separator·Avatar·Tooltip
- Markdown: `react-markdown` + `remark-gfm`, 증거 이미지 상대 경로 정규화
- Docker `node:22-alpine` stage에서 `npm ci && npm run build`
- 빌드 산출물을 Gradle 정적 자원으로 복사, 기존 `static/index.html` 삭제
- `npm` dev 서버는 `/v1`을 `127.0.0.1:8080`으로 프록시

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 정적 UI | `/` 200, `/assets/*.js` 200 |
| 렌더링 | 대화·메시지·증거 이미지 표시 |
| 증거 대화상자 | 시작·끝 조회, 이미지 2건 |
| 모바일 | 390×844, Sheet 사이드바 |
| 빌드 | Docker chat-api image 성공, 1925 modules |
| 기존 파일 | `static/index.html` 삭제 |

## 재현 조건

```bash
cd target-system/services/chat-api/ui
npm ci
npm run build
docker compose -p aiops -f infra/compose.yaml build chat-api
docker compose -p aiops -f infra/compose.yaml up -d chat-api
curl -s http://127.0.0.1:8080/ | grep assets/
```

## 트레이드오프

- Node 빌드 단계와 276개 패키지 추가
- JS 번들 459 kB (gzip 142 kB)
- UI 소스와 Java 서비스가 같은 디렉터리에 공존
- 브라우저 번들 캐시 무효화는 Vite 해시 파일명에 의존

## 개정 (2026-12-09): monochrome·icon-first

- 색상 토큰을 무채색으로 고정, gradient·상태색·강조색 제거
- shadcn `Sidebar` 컴포넌트로 대화 목록·그룹·축소 모드 교체 (기존 custom sidebar 제거)
- 컨트롤은 아이콘과 tooltip 중심, 텍스트는 대화 내용·상태에 한정
- 증거는 단일 Grafana panel(`panel_id`)과 panel 설명을 대화에 포함 (ADR-0063 개정)

## 남은 한계

- UI 단위·E2E 테스트 0건
- 번들 코드 분할 0건
- 라이트 테마 0건
- 접근성 자동 검사 0건

## 개정 (2026-12-09): 표시 문구

- header·sidebar에서 `로컬`, `assistant-basic` 표기 제거
- 사용자 화면에는 대화·워크스페이스 상태만 표시
