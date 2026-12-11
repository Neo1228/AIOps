# 인프라 증거 캡처

장애 분석 결과를 실제 Grafana·Tempo 화면 PNG로 남기는 절차. 근거: ADR-0056.

## 언제 사용

- 장애 원인 분석에 지표·trace 화면을 붙일 때
- 채팅 답변에 실제 지표/trace 이미지를 보여 줄 때
- PR·실험 보고서에 실제 GUI 증거를 넣을 때
- 텍스트 요약만으로 근거가 부족할 때

## 준비

| 항목 | 값 |
| --- | --- |
| Grafana | `http://127.0.0.1:13000` |
| Tempo datasource | `uid: tempo` |
| dashboard | `aiops-target-system`, `aiops-postgres`, `aiops-logs`, `aiops-spanmetrics`, `aiops-traces` |
| Chrome | `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` |
| 인증 | `GRAFANA_USER`·`GRAFANA_PASSWORD` (기본 admin) |

## 절차

- trace ID·time range 결정
- time range: trace 시작 전후 포함 **epoch ms** 고정
- 캡처 실행

```bash
make evidence-capture \
  TRACE_ID=<32자 hex> \
  FROM=<epoch_ms> TO=<epoch_ms> \
  INTERVAL=<1m|5m> OUT=docs/evidence/<날짜>
```

- 결과 확인

| 파일 | 내용 |
| --- | --- |
| `metrics.png` | Grafana 단일 panel (`d-solo`) |
| `trace.png` | Tempo Explore waterfall |
| `evidence.json` | URL·time range·interval·trace ID·경로 |
| `evidence.md` | 채팅·PR용 Markdown |

- PNG 축·범례·데이터 유무 확인
- 채팅: `evidence.md` 이미지 링크 첨부
- 채팅 UI: `증거` 버튼 또는 에이전트 `latest_evidence` 툴 결과의 Markdown 이미지 렌더링

## 에이전트 규칙

- 인프라 이상 설명 시 실제 화면 첨부 우선
- 빈 time range 캡처 게시 금지
- trace 부재 시 `trace.span_path` 근거와 "trace 화면 없음" 명시
- 합성 차트·HTML 표의 실제 화면 대체 금지
- 캡처 실패 시 원인(로그인·Chrome·Grafana·trace) 공개

## 에이전트 캡처

| 구성 | 역할 |
| --- | --- |
| `capture_evidence` 툴 | `trace_id`, `from`, `to`, `interval`, `dashboard_uid`, `panel_id`로 캡처 |
| evidence-capture | 8092, Playwright Chromium, Grafana·Tempo 실제 화면 |
| `POST /v1/captures` | 201, `panel_title`·`panel_description`·`panel_observation`·`dashboard_url`·`trace_explore_url` |
| timeout | tool 60s, tool read 70s, Agent Run 90s, chat read 100s |

- 호스트 수동 캡처와 같은 `docs/evidence` 경로를 공유
- 캡처 실패 시 `captured=false`, 에이전트의 성공 가장 금지
- 동시 캡처 1건, 초과 요청 503
- 시간 범위 24시간 상한, offset 필수
- target panel: 3 오류율, 4 p95, 6 DB active, 7 pending, 8 timeout, 10 모델 p95, 11 모델 호출, 15 툴 p95
- PostgreSQL: 1 connections, 2 size, 3 tuples, 4 cache hit
- Loki: 1 logs · spanmetrics: 1 calls, 2 p95, 3 top spans, 4 non-OK · Tempo: 1 trace search
- 응답 `panel_title`·`panel_description`·`panel_observation`·`dashboard_url`·`trace_explore_url`을 답변에 포함

```bash
curl -s -X POST http://127.0.0.1:8092/v1/captures \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-capture-token' \
  -d '{"trace_id":"<32hex>","from":"2026-12-08T22:17:00+09:00","to":"2026-12-08T22:33:00+09:00","interval":"1m"}'
```

## 수치 조회

| preset | 내용 |
| --- | --- |
| `http_p95_ms` | application별 HTTP p95 |
| `http_5xx_per_second` | application별 5xx 비율 |
| `db_pool_active`·`db_pool_pending`·`db_pool_timeouts_1h` | HikariCP |
| `postgres_connections`·`postgres_size_bytes`·`postgres_locks` | PostgreSQL |
| `otel_export_queue` | OTel exporter queue |
| `loki_dropped_entries_1h` | Loki drop |
| `targets_up` | Prometheus scrape |

- tool-runtime `infra_metrics`, 3초 timeout
- panel PNG는 추세, `infra_metrics`는 정확한 수치
- agent V17: preset 값 인용, 수치 창작 금지
- Redis·SQS exporter는 미연결

## 채팅 렌더링

| 구성 | 역할 |
| --- | --- |
| `GET /v1/evidence/latest?from=&to=` | 시간 범위 내 최신 manifest의 `metrics_url`·`trace_url` |
| `GET /v1/evidence/{date}/{file}` | 이미지 바이트, 경로 탈출·비이미지 차단 |
| `latest_evidence` 툴 | `from`·`to` ISO-8601로 manifest 조회, 실패 시 `available=false` |
| chat UI | assistant content의 `![alt](url)` 중 증거 URL만 `<img>` |

- `docs/evidence`는 chat-api 컨테이너에 읽기 전용 마운트
- 이미지 URL은 상대 경로(`/v1/evidence/...`) 사용, 호스트·컨테이너 차이 제거
- 채팅 UI `증거` 대화상자: 시작·끝 입력, 범위 밖이면 404 안내
- 에이전트: "10시부터 11시 증거" -> `latest_evidence {from, to}`

## 검증

- 5개 dashboard 단일 panel 캡처: EXP-0090
- target p95, postgres connections, logs service logs, spanmetrics p95, traces search
- 각 PNG 1100×700, 13.683~18.613초

## 보안

- Grafana admin 세션 사용
- 캡처의 사용자 프롬프트·토큰 포함 가능성
- 외부 공유 전 민감정보 마스킹 필요.
- PNG·JSON: `docs/evidence/<날짜>/` 한정
- 인증 정보: 환경 변수로만 전달

## 한계

- 호스트 Chrome 경로 의존
- Docker 격리 0건
- 다중 테넌트 0건
- 자동 재시도 0건
- 민감정보 마스킹 0건
- CI 실행 0건

## 증거 보관 정책

근거: ADR-0082. 목록: `docs/evidence/ARCHIVE-MANIFEST.md`.

| 구분 | 위치 | 기준 |
| --- | --- | --- |
| 추적 | git | 요약(`summary.*`), 비교표, 작은 tsv(약 50KB 이하), 수집 스크립트, 실험당 대표 이미지 1장 |
| 로컬 보관 | `~/.local/state/aiops/evidence-archive/<같은 상대 경로>` | 약 100KB 초과 파일, 표본 단위 시계열, docker events, Prometheus range JSON, 캡처 표본 폴더 |

- 캡처 기본 출력(`<UTC 시각>-<trace 앞 8자>-...` 폴더)은 `.gitignore` 대상. 대표 1장만 `git add -f`
- 보관 절차: 로컬 복사 → `shasum -a 256` 목록 대조 → 저장소 파일 삭제 → manifest 갱신
- 보관 검증: `cd ~/.local/state/aiops/evidence-archive && shasum -a 256 -c SHA256SUMS`
- 문서가 보관 파일을 인용할 때 "원시 데이터: 로컬 보관" 표기와 재현 명령 유지
- 경로 참조 검사: `bash docs/evidence/2026-12-11/repo-hygiene/check-refs.sh`
