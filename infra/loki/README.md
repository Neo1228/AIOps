# Loki

로그 집계 저장소. 근거: ADR-0047.

## 역할

- Promtail이 Docker Compose 컨테이너 stdout 로그를 수집
- Loki가 라벨 기반으로 저장, Grafana·LogQL로 조회
- 실행별 파일 로그·trace 파일은 기존 경로 유지

## 실행

```bash
docker compose -f infra/compose.yaml up -d loki promtail
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3100/ready
```

## 포트

| 포트 | 용도 |
| --- | --- |
| 3100 | Loki HTTP API·Grafana |
| 9080 | Promtail HTTP (호스트 미노출) |

## 수집

Promtail은 Docker socket을 읽기 전용으로 마운트해 Compose 프로젝트 `aiops` 컨테이너 로그를 읽는다.

| 라벨 | 값 |
| --- | --- |
| `service` | Compose 서비스명 |
| `container` | 컨테이너 이름 |
| `stream` | stdout·stderr |
| `service_name` | Docker 로그 메타데이터 |

## 조회

| 방법 | 명령 |
| --- | --- |
| 서비스 | `make log-query QUERY='{service="tool-runtime"}'` |
| trace_id | `make log-query QUERY='{service="tool-runtime"} \|= "<trace_id>"'` |
| 오류 | `make log-query QUERY='{service="chat-api"} \|= "OUTCOME_UNKNOWN"'` |
| Grafana | <http://127.0.0.1:13000> → AIOps / Loki logs |

LogQL은 라벨 선택자 + 문자열 필터를 지원한다. 복잡한 집계는 Grafana Explore 사용.

## 보존·용량

| 항목 | 값 |
| --- | --- |
| retention | 24h |
| index | TSDB |
| storage | filesystem `/loki` |
| Compose volume | `loki-data` |
| Promtail positions | `promtail-positions` |

장기 보관은 실행별 파일 로그·실험 산출물이 담당한다.

## Grafana

- datasource: `uid: loki`, `LOKI_URL=http://loki:3100`
- dashboard: `infra/grafana/dashboards/logs.json`
- 서비스 변수 `$service`, 로그 패널 1개

## 트러블슈팅

| 증상 | 확인 |
| --- | --- |
| `/ready` 503 | `docker compose logs loki` |
| 로그 0건 | Promtail 로그의 Docker target, 시간 범위 |
| 라벨 0건 | Compose 프로젝트 라벨·`refresh_interval` |
| 중복 로그 | `promtail-positions` 볼륨·재시작 |
| Grafana 빈 화면 | datasource URL·`uid` |

## 보안

- 127.0.0.1 바인딩, 인증 0건
- Docker socket 읽기 전용이지만 Docker API 접근과 동등
- 로그의 프롬프트·응답·토큰 포함 가능성 → 접근 범위 제한 필요
- 외부 노출 시 reverse proxy·인증·TLS 필요

## 한계

- 24시간 보존, 장기 보관은 파일 로그 의존
- 라벨 카디널리티 관리 0건
- Loki 스케일·오브젝트 스토리지 0건
- 인증·TLS 0건
- Loki 장애 알림·폴백 0건
- Promtail 시작 이전 로그 0건
- 5개 서비스 동시 조회 p95 미측정

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | `up -d loki promtail`, `/ready` 200 확인 |
| 로그 0건 | Promtail target, Compose 라벨, 시간 범위 확인 |
| 재시작 중복 | `promtail-positions` 볼륨 확인 |
| 디스크 증가 | `docker system df -v`, `loki-data` 크기 |
| 보존 초과 | 24h 이후 자동 삭제, 실행별 파일 로그 사용 |
| 중지 | `docker compose stop promtail loki` |

## LogQL 예시

```logql
{service="tool-runtime"}
{service="chat-api"} |= "OUTCOME_UNKNOWN"
{service="tool-runtime"} |= "invocation_id"
```

## 라벨 카디널리티

- `container`·`service`는 컨테이너 수에 비례
- 요청 ID·사용자 ID의 라벨 추가 금지
- trace_id: 라벨 대신 로그 본문 필터 사용
- 카디널리티 증가 시 Loki 성능·메모리 악화

## 검증 명령

```bash
make log-query QUERY='{service="tool-runtime"}' LIMIT=2
make log-query QUERY='{service="chat-api"} \|= "OUTCOME_UNKNOWN"'
docker logs --tail 20 aiops-promtail-1
docker logs --tail 20 aiops-loki-1
```

## 실패 영향

- Promtail 중지: 신규 로그 수집 중단, 서비스 stdout은 유지
- Loki 중지: 로그 조회 불가, Promtail 재시도·버퍼 의존
- Grafana 중지: 화면 조회 불가, Loki API는 유지
- Docker socket 접근 실패: Docker target 0건

## 보존 정책

- Loki retention 24h, compactor가 오래된 chunk 삭제
- 실행별 장기 로그는 실험 산출물 디렉터리 사용
- Loki 볼륨 삭제는 로그 이력 삭제
- 보존 기간 변경은 ADR·용량 측정 후

## 조회 기준

- 기본 60분·limit 100
- `service` 라벨로 서비스 선택
- trace_id는 본문 `|=` 필터
- 오류는 `OUTCOME_UNKNOWN`·`ERROR` 필터
- 24시간 이전은 실행별 파일 로그
- JSON 원문을 그대로 반환

## 수집·조회 스모크

`make loki-smoke`는 `/ready`, 라벨, 기본 LogQL 1건을 확인한다.

```bash
make loki-smoke
# {"ok": true, "ready": 200, "labels": ["container", "service", ...], "streams": 1}
```

Loki 기동 직후 로그 0건이면 `tool-runtime` 요청 후 재실행한다.

## 검증 항목

| 항목 | 기대 |
| --- | --- |
| `/ready` | 200 |
| 라벨 | container·service·service_name·stream |
| 로그 | `{service="tool-runtime"}` 1건 이상 |
| trace_id | 로그 본문 포함 |
| Grafana | datasource health |
| Promtail | Docker target 0건 아님 |

## 실패 시 우선 확인

1. `docker compose ps loki promtail`
2. `curl http://127.0.0.1:3100/ready`
3. `docker logs aiops-promtail-1 | grep 'added Docker target'`
4. `docker logs aiops-loki-1 | grep level=error`
5. `make loki-smoke`

Promtail target 0건이면 Docker socket 마운트·Compose 라벨을 확인한다.

## 보존·장기 분석

- Loki는 최근 24시간 장애 대응 조회용
- 실험 재현·장기 분석은 실행별 파일 로그
- Loki 데이터 삭제는 복구 불가
- 실행별 산출물과 Loki의 로그 형식은 동일 JSON
- 장기 보존이 필요하면 오브젝트 스토리지·Loki 스케일 검토

## Loki 설정 요약

- `auth_enabled: false` (로컬)
- `retention_period: 24h`, compactor 삭제
- TSDB index, filesystem chunks
- `/ready` healthcheck
- Grafana datasource `uid: loki`

설정 변경 시 Loki 재시작과 `/ready` 확인 필요.

## 참고

- ADR-0047
- EXP-0076
- Compose `infra/compose.yaml`
- Grafana `infra/grafana/dashboards/logs.json`

## 변경 이력

- 2026-12-08: 초기 도입 (ADR-0047)
