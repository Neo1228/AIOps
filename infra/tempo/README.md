# Tempo

Trace 조회 저장소. 근거: ADR-0045.

## 역할

- OpenTelemetry Collector가 `file/traces`와 `otlp/tempo`에 동시 전송
- Tempo는 trace_id 조회·Grafana TraceQL 검색 제공
- 실행별 `traces.jsonl.gz` 산출물은 기존 file exporter 유지

## 실행

```bash
docker compose -f infra/compose.yaml up -d tempo otel-collector
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3200/ready
```

## 포트

| 포트 | 용도 |
| --- | --- |
| 3200 | Tempo HTTP API·Grafana |
| 4317 | 내부 OTLP gRPC (Collector → Tempo) |
| 4318 | 내부 OTLP HTTP |
| 9095 | 내부 gRPC |

호스트에는 3200만 바인딩한다. OTLP는 Compose 네트워크 내부에서만 사용한다.

## 저장

| 항목 | 값 |
| --- | --- |
| backend | local |
| block 경로 | `/var/tempo/blocks` |
| WAL 경로 | `/var/tempo/wal` |
| block retention | 24h |
| Compose volume | `tempo-data` |

24시간이 지난 trace는 Tempo에서 삭제된다. 장기 보관은 실행별 `traces.jsonl.gz`가 담당한다.

## 조회

| 방법 | 명령 |
| --- | --- |
| trace_id | `make trace-query TRACE_ID=<id>` |
| 서비스 검색 | `make trace-search SERVICE=chat-api` |
| 시간 조건 | `make trace-search SERVICE=chat-api START=... END=...` |
| API | `GET http://127.0.0.1:3200/api/traces/<id>` (Accept: application/json) |
| 검색 API | `GET /api/search?tags=service.name%3Dchat-api&limit=20` |
| Grafana | <http://127.0.0.1:13000> → AIOps / Tempo traces |
| 수신·조회 스모크 | `make tempo-smoke` |

## Collector 설정

`infra/otel/collector.yaml`의 `otlp/tempo` exporter가 `tempo:4317`로 전송한다.

```yaml
exporters:
  otlp/tempo:
    endpoint: tempo:4317
    tls:
      insecure: true
```

`file/traces` exporter와 동시에 사용한다. 한쪽 실패가 다른 쪽 export를 막지 않는다.

## Grafana

- datasource: `infra/grafana/provisioning/datasources/tempo.yaml` (`uid: tempo`)
- dashboard: `infra/grafana/dashboards/tempo.json`
- TraceQL 검색 패널 1개, 기본 1시간 범위

## 트러블슈팅

| 증상 | 확인 |
| --- | --- |
| `/ready` 503 | `docker compose logs tempo` |
| trace 조회 404 | Collector→Tempo export 성공 여부, trace 보존 24h |
| Grafana 데이터 0건 | datasource URL·`uid` 일치, 시간 범위 |
| Collector 오류 | `docker compose logs otel-collector`의 `otlp/tempo` 오류 |

## 수신·조회 스모크

`make tempo-smoke`는 OTLP HTTP로 합성 trace 1건을 보내고 Tempo에서 다시 조회한다.

```bash
make tempo-smoke
# {"ok": true, "trace_id": "...", "spans": 1}
```

Tempo 수신 직후 404 대비 0.5초 간격·최대 5초 재시도

## 한계

- 24시간 보존, 장기 조회는 실행별 파일 의존
- 인증·TLS 0건 (로컬 127.0.0.1)
- trace 검색 조건은 서비스·기간 중심
- 실제 서비스 trace 동시 조회 p95 미측정
- Tempo 장애 자동 폴백 0건

## 보존·용량

- block retention 24시간. 초과 block은 compactor가 삭제
- WAL·block는 `tempo-data` 볼륨에 저장, 컨테이너 재기동에도 유지
- 장기 보관이 필요한 실행은 `experiments/runs/<run_id>/traces.jsonl.gz` 사용
- Tempo 디스크 사용량은 `docker system df -v` 또는 볼륨 크기로 확인
- 회전·압축 파라미터는 기본값, 부하 측정 후 조정 필요

## 관측

| 신호 | 확인 |
| --- | --- |
| Tempo 준비 | `GET /ready` 200 |
| 수신 실패 | Collector `otlp/tempo` 오류 로그 |
| 저장 실패 | Tempo `level=error` 로그 |
| 조회 실패 | `/api/traces/<id>` 404·5xx |
| Grafana | datasource health, 시간 범위 |

Tempo 자체 지표는 `/metrics`에서 노출된다. Prometheus scrape는 아직 구성하지 않았다.

## 보안

- 127.0.0.1 바인딩, 인증 0건
- 외부 노출 시 reverse proxy·인증·TLS 필요
- trace의 프롬프트·응답 본문 포함 가능성 → 접근 범위 제한 필요

## 비용·확장

- 단일 Tempo 프로세스·local backend
- 다중 인스턴스·오브젝트 스토리지·장기 보존은 범위 밖
- trace량 증가 시 block 크기·compactor·ingester 튜닝 필요

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | `make up` 후 `curl /ready` 200 확인 |
| trace 0건 | Collector `otlp/tempo` 로그, Tempo `/ready`, 24h 보존 확인 |
| Grafana 빈 화면 | datasource health, 시간 범위, TraceQL `{}` 확인 |
| 볼륨 증가 | `docker system df -v`로 `tempo-data` 크기 확인 |
| 재기동 | Compose가 같은 볼륨 재사용, block replay 로그 확인 |
| 중지 | `docker compose stop tempo`, 실행별 trace 파일은 유지 |

## 검증 명령

```bash
make tempo-smoke
make trace-search SERVICE=tempo-smoke LIMIT=5
docker compose logs --tail 50 tempo
```

## 설정 값

| 값 | 현재 |
| --- | --- |
| `stream_over_http_enabled` | true |
| HTTP listen | 3200 |
| gRPC listen | 9095 |
| OTLP gRPC | 4317 |
| OTLP HTTP | 4318 |
| local block | `/var/tempo/blocks` |
| WAL | `/var/tempo/wal` |
| retention | 24h |

## 장애 시 확인 순서

1. `docker compose ps tempo` healthy
2. `curl http://127.0.0.1:3200/ready` 200
3. Collector `otlp/tempo` 오류 로그
4. `make tempo-smoke`
5. Grafana datasource health

Tempo 장애는 Collector file exporter를 막지 않는다. 실험 분석은 실행별 trace 파일로 계속 가능하다.

## 용량 산정 기준

- trace 1건의 크기는 span 수·속성 수에 비례
- 파일 exporter 실측 약 5.9MB/실행, Tempo block은 압축·block 단위로 저장
- 24시간 보존이므로 디스크 상한은 일일 trace량과 block 크기에 의존
- 부하 시험 전 디스크 여유와 Compose volume 크기 확인 필요
- 장기 보관이 필요한 실행은 실행별 `traces.jsonl.gz`가 유일한 근거

## 조회 예시

```bash
# trace_id
make trace-query TRACE_ID=70f6d35552df7f392ed34d4975b2b096

# 서비스
make trace-search SERVICE=tempo-smoke LIMIT=5

# 기간
make trace-search SERVICE=chat-api START=1767000000 END=1767086400 LIMIT=20

# 원본 JSON
curl -s -H 'Accept: application/json' \
  http://127.0.0.1:3200/api/traces/<trace_id>
```

`tempo_trace.py`는 `batches`·`scopeSpans`에서 span 수·서비스를 요약한다. `--raw`는 Tempo 원본 JSON을 출력한다.

- `--raw`는 span 속성·링크 전체를 포함
- 요약은 서비스명·span 수만 포함
- trace_id는 32자 hex 또는 Tempo 응답 ID
- Tempo 404는 보존 만료·수신 실패·오탈자 구분 필요
- Grafana TraceQL `{}`는 시간 범위 전체 trace
- TraceQL 조건 검색은 후속
- API는 인증 없음, 127.0.0.1 한정
- Tempo block retention은 compactor 주기 의존
- WAL replay 로그는 재기동 정상 지표
- `tempo-data` 볼륨 삭제는 trace 이력 삭제
- Grafana Tempo datasource는 `uid: tempo` 고정
- dashboard는 `infra/grafana/dashboards/tempo.json`
- TraceQL 검색 패널은 최근 1시간 기본
- datasource URL은 Compose 내부 `http://tempo:3200`
- 호스트 조회는 `127.0.0.1:3200`
- Tempo 이미지 해시는 inventory 고정
- Collector exporter 이름은 `otlp/tempo`
- 파일 exporter 이름은 `file/traces`
- 두 exporter는 같은 pipeline
- Tempo 포트 3200만 호스트 노출
- OTLP 4317·4318은 내부 전용
- HEALTH `/ready` 사용
