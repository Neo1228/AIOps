# EXP-0076: Loki 로그 집계

- 날짜: 2026-12-08
- Phase / 작업: Loki 도입
- 대상: `infra/loki`, Promtail, `loki_query.py`

## 질문

- Compose 서비스 로그가 Loki에 수집되는가
- 서비스 라벨·trace_id가 보존되는가
- LogQL 조회가 CLI·Grafana에서 동작하는가
- Docker logs 대비 조회 지연은 얼마인가

## 원시 데이터

- Loki `/ready` 200, Promtail Docker target 로그
- `experiments/tools/loki_query.py`
- `experiments/tests/test_loki_query.py`
- 측정: Loki 0.08초, Docker grep 0.09초
- ADR: `docs/decisions/0047-loki-log-aggregation.md`

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d loki promtail
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3100/ready
make log-query QUERY='{service="tool-runtime"}' LIMIT=2
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Loki health | healthy·200 |
| Promtail target | Docker 컨테이너 수집 |
| 로그 조회 | tool-runtime 1건 |
| trace_id 보존 | JSON 원문에 포함 |
| 서비스 라벨 | `service=tool-runtime` |
| Loki 조회 | 0.08초 |
| Docker logs grep | 0.09초 |
| Grafana dashboard | `logs.json` 로드 |
| 단위 테스트 | 1건 통과 |
| 전체 검사 | `make check` 통과 |

## 해석

- Promtail이 Compose 프로젝트 컨테이너 로그를 Loki로 전송
- 라벨 `service`·`container`·`stream`으로 조회
- JSON 로그 원문·trace_id 보존
- 지연은 Docker logs와 유사하나 중앙 보존·교차 조회가 차이

## 한계

- 서비스 5종 동시 조회·카디널리티 미측정
- 24시간 보존 경계·디스크 사용량 미측정
- 인증·TLS 0건
- Loki 장애 폴백·알림 0건
- Grafana 로그 패널 실제 렌더링 스모크 0건
- Promtail 시작 이전 로그 0건

### 운영 검증

- Promtail Docker target 로그에 Compose 컨테이너 추가 확인
- tool-runtime `tool_execution_completed` 로그 1건 조회
- JSON `trace_id`·`run_id`·`invocation_id` 보존
- Grafana Loki datasource·logs dashboard provisioning
- Loki 장애 시 서비스 stdout 로그는 유지

### 운영 한계

- Promtail positions 손실 시 중복 수집 가능
- Docker socket 권한은 호스트 Docker와 동등
- Loki 24h 보존 이후 조회 불가
- 5개 서비스 동시 조회 p95 미측정

### 조회 기준

- 기본 60분·limit 100
- `service` 라벨 + trace_id 본문 필터
- 오류는 `OUTCOME_UNKNOWN`·`ERROR` 필터
- Grafana Explore와 CLI 동일 LogQL
- 24시간 이전은 실행별 파일

### 스모크

- `make loki-smoke` `ok=true`, ready 200, labels 4종, streams 1
- `make log-query` tool-runtime 1건
- 로그 원문 trace_id 보존
- Grafana dashboard 로드

### 검증 항목

| 항목 | 결과 |
| --- | --- |
| `/ready` | 200 |
| 라벨 | 4종 |
| 로그 | 1건 |
| trace_id | 보존 |
| Promtail target | 1건 이상 |
| Grafana | datasource·dashboard |

### 보존 판단

- Loki 24시간, 장기 분석은 실행별 파일
- 로그 형식 동일
- 데이터 삭제 복구 불가

### 결과 요약

- 컨테이너 로그를 `service` 라벨로 조회
- trace_id·run_id 보존
- 조회 지연 0.08초, Docker grep 0.09초
- 중앙 보존·교차 조회가 이점
- 장애 영향은 로그 조회 한정

### 결론

Loki·Promtail 조합은 로컬 Compose 로그를 서비스 라벨로 조회하고 trace_id로 trace와 대조하는 요구를 충족한다. 조회 지연 이득은 없으나 중앙 보존·교차 조회가 도입 근거다. 라벨 카디널리티·용량·인증은 미측정이다.

### 참고

- ADR-0047
- `infra/loki/README.md`

## 확인

- `make loki-smoke`
- `make log-query`
