# EXP-0074: Tempo trace 저장·조회

- 날짜: 2026-12-08
- Phase / 작업: Tempo 도입
- 대상: `infra/tempo`, Collector `otlp/tempo`, `tempo_trace.py`

## 질문

- Tempo가 OTLP trace를 수신하는가
- trace_id로 조회 API가 동작하는가
- 같은 trace를 파일 exporter보다 빠르게 조회하는가
- 기존 파일 exporter·실행별 trace 산출물이 유지되는가

## 원시 데이터

- `docker compose` Tempo 컨테이너 로그
- `experiments/tools/tempo_trace.py`
- `experiments/tests/test_tempo_trace.py`
- 측정: Tempo 0.18초, 파일 1.18초 (124MB)
- ADR: `docs/decisions/0045-tempo-trace-storage.md`

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d tempo otel-collector
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3200/ready
# 합성 trace를 Collector OTLP HTTP로 전송 후
uv run --project experiments python experiments/tools/tempo_trace.py <trace_id>
uv run --project experiments python experiments/tools/trace_check.py infra/otel/output/traces.jsonl --trace-id <trace_id>
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Tempo 기동 | healthy |
| `/ready` | 200 |
| OTLP 수신 | 200 |
| Tempo 조회 | 0.18초 |
| 파일 조회 | 1.18초 (124MB) |
| span 요약 | 1 span, service `tempo-smoke` |
| Grafana datasource | Tempo provisioning |
| 단위 테스트 | 통과 |
| 전체 검사 | `make check` 통과 |

## 해석

- trace_id 조회가 파일 스캔에서 HTTP API로 이동
- 파일 exporter는 실행별 산출물용으로 유지
- Tempo 보존 24시간, 장기 조회는 실행별 파일 의존
- Collector가 같은 trace를 두 저장소에 전송

## 한계

- 실제 서비스 trace 5종·동시 조회 p95 미측정
- Tempo 보존·압축·블록 튜닝 0건
- Tempo 장애 폴백 0건
- trace 검색 조건(서비스·기간) CLI 0건
- Grafana trace 패널 0건

## 추가 확인: 검색·화면

| 항목 | 결과 |
| --- | --- |
| trace_id 조회 | 0.18초, span 1 |
| 서비스 검색 | `/api/search` 200 |
| Grafana datasource | `uid: tempo` |
| Grafana dashboard | TraceQL 패널 1개 |
| 단위 테스트 | 3건 |
| 스모크 | `make tempo-smoke` `ok=true`, span 1 |
| Tempo `/ready` | 200 |
| OTLP 수신 | 200 |

### 추가 한계

- 검색 결과 정확도·페이지네이션 미측정
- Grafana 패널 실제 렌더링 스모크 0건
- Tempo 24시간 이후 조회 0건
- 검색 API 조건은 서비스·기간 중심

### 운영 스모크

- `make tempo-smoke` 결과 `{"ok": true, "trace_id": "...", "spans": 1}`
- `make trace-search SERVICE=tempo-smoke LIMIT=5`로 검색 API 확인
- Tempo 재기동 후에도 `tempo-data` 볼륨 block replay
- 24시간 보존 경계 시험 0건

### 용량·보존

- Tempo block·WAL은 `tempo-data` 볼륨
- 24시간 이후 trace는 Tempo에서 삭제
- 장기 보관은 실행별 `traces.jsonl.gz` 의존
- 디스크 사용량·block 압축률 미측정
