# Loki

로그 집계 저장소. 근거: ADR-0047.

## 역할

- Alloy가 Docker Compose 컨테이너 stdout 로그를 수집
- Loki가 라벨 기반으로 저장, Grafana·LogQL로 조회
- 실행별 파일 로그·trace 파일은 기존 경로 유지

## 실행

```bash
docker compose -f infra/compose.yaml up -d loki alloy
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3100/ready
```

## 포트

| 포트 | 용도 |
| --- | --- |
| 3100 | Loki HTTP API·Grafana |
| 12345 | Alloy UI·HTTP (127.0.0.1) |

## 수집

Alloy는 Docker socket을 읽기 전용으로 마운트해 Compose 프로젝트 `aiops` 컨테이너 로그를 읽는다. 설정은 `infra/alloy/config.alloy`.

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
| Alloy positions | `alloy-data` |

장기 보관은 실행별 파일 로그·실험 산출물이 담당한다.

## Grafana

- datasource: `uid: loki`, `LOKI_URL=http://loki:3100`
- dashboard: `infra/grafana/dashboards/logs.json`
- 서비스 변수 `$service`, 로그 패널 1개

## 트러블슈팅

| 증상 | 확인 |
| --- | --- |
| `/ready` 503 | `docker compose logs loki` |
| 로그 0건 | Alloy 로그의 Docker target, 시간 범위 |
| 라벨 0건 | Compose 프로젝트 라벨·`refresh_interval` |
| 중복 로그 | `alloy-data` 볼륨·재시작 |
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
- Alloy 시작 이전 로그 0건
- 5개 서비스 동시 조회 p95 미측정

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | `up -d loki alloy`, `/ready` 200 확인 |
| 로그 0건 | Alloy target, Compose 라벨, 시간 범위 확인 |
| 재시작 중복 | `alloy-data` 볼륨 확인 |
| 디스크 증가 | `docker system df -v`, `loki-data` 크기 |
| 보존 초과 | 24h 이후 자동 삭제, 실행별 파일 로그 사용 |
| 중지 | `docker compose stop alloy loki` |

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
docker logs --tail 20 aiops-alloy-1
docker logs --tail 20 aiops-loki-1
```

## 실패 영향

- Alloy 중지: 신규 로그 수집 중단, 서비스 stdout은 유지
- Loki 중지: 로그 조회 불가, Alloy 재시도·버퍼 의존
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
| Alloy | Docker target 0건 아님 |

## 실패 시 우선 확인

1. `docker compose ps loki alloy`
2. `curl http://127.0.0.1:3100/ready`
3. `docker logs aiops-alloy-1 | grep 'added Docker target'`
4. `docker logs aiops-loki-1 | grep level=error`
5. `make loki-smoke`

Alloy target 0건이면 Docker socket 마운트·Compose 라벨을 확인한다.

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

## 로그 알림

| 항목 | 값 |
| --- | --- |
| ruler | local storage, `/loki/rules` |
| tenant | `fake` |
| 규칙 | `infra/loki/rules/fake/aiops.yaml` |
| 평가 | 15초 |
| Alertmanager | `http://alertmanager:9093` |
| 스모크 | `make loki-alert-smoke` |
| 규칙 API | `/loki/api/v1/rules` |

규칙:

| 알림 | LogQL |
| --- | --- |
| `ChatApiOutcomeUnknown` | `{service="chat-api"} \|= "assistant_message_outcome_unknown"` |
| `ToolRuntimeExecutionFailed` | `{service="tool-runtime"} \|= "tool_execution_failed"` |

로그 알림은 기존 Alertmanager·sink를 공유한다. synthetic push 후 11.073·24.229초에 수신.

## 로그 알림 운영

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | `up -d loki`, `/ready` 200 |
| 규칙 확인 | `curl :3100/loki/api/v1/rules` |
| 알림 확인 | `curl :18085/alerts` |
| 규칙 변경 | `rules/fake/aiops.yaml` 수정 후 재시작 |
| 오탐 | 패턴·임계 조정 |
| 전달 실패 | Alertmanager·sink 확인 |

## 규칙 형식

```yaml
groups:
  - name: aiops-logs
    interval: 30s
    rules:
      - alert: ChatApiOutcomeUnknown
        expr: count_over_time({service="chat-api"} |= "assistant_message_outcome_unknown" [1m]) > 0
        for: 0m
        labels:
          severity: warning
          service: chat-api
          source: loki
```

## 테스트

```bash
make loki-alert-smoke
# {"ok": true, "delivery_seconds": 11.073}
```

synthetic 로그는 `job=loki-alert-smoke-...` 라벨로 실제 로그와 구분한다.

## 로그 알림 제약

- 로그 본문에 민감 정보 포함 가능
- 규칙 수·tenant 증가 시 ruler 자원 증가
- 24h 보존 이후 규칙 평가 불가
- Alertmanager 중복·억제 정책 공유
- synthetic push는 실제 로그와 `job` 라벨로 구분

## 결과

- 규칙 2개 로드
- synthetic push 204
- 11.073·24.229초 전달
- `source=loki` 수신
- 기존 지표 알림 공존

## 재현성 메모

- Docker Desktop macOS arm64
- Loki 3.4.2
- Alertmanager 0.28.1
- Compose project `aiops`

## 참고 문서

- ADR-0052
- EXP-0081

## 검증 표

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| push | 204 |
| 전달 | 11.073·24.229초·24.229초 |
| sink | 수신 |
| source | `loki` |

## 결론

로그 패턴 알림을 기존 Alertmanager로 연결. synthetic 11.073·24.229초. 오탐·HA 미측정.

## 한계 상세

- 오탐·미탐 0건
- 규칙 100개 이상 0건
- ruler HA 0건
- 마스킹 0건

## 상태

- 2026-12-08 도입
- ADR-0052

## 알림 라벨

| 라벨 | 값 |
| --- | --- |
| `alertname` | 규칙 이름 |
| `service` | 로그 서비스 |
| `severity` | warning |
| `source` | loki |
| `job` | 스트림 job |

## 알림 본문

- `summary`: 짧은 설명
- `description`: 최근 1분 건수·패턴
- 로그 원문 전체 미포함
- 상세 로그는 Loki 조회

## 테스트 시나리오

1. Loki·Alertmanager·sink 기동
2. synthetic 로그 push
3. ruler 15초 평가
4. Alertmanager 그룹 대기
5. sink `source=loki` 수신

성공 기준: 30초 내 수신, `alertname=ChatApiOutcomeUnknown`.

## 운영 한계

- tenant 1개
- 규칙 2개
- 15초 평가
- 24h 보존
- HA 0건

## 결론 상세

- 로그 패턴 알림
- Alertmanager 재사용
- 11.073·24.229초
- 오탐 후속

## 참고 링크

- ADR-0052
- EXP-0081

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| push | 204 |
| 전달 | 11.073·24.229초·24.229초 |
| source | loki |

## 알림 규칙 파일

```text
infra/loki/rules/fake/aiops.yaml
```

tenant `fake` 디렉터리에 규칙 파일을 둔다. 변경 후 Loki 재시작.

## 알림 확인

```bash
curl -s http://127.0.0.1:3100/loki/api/v1/rules
curl -s 'http://127.0.0.1:18085/alerts?limit=10'
```

## 결과 요약

- 규칙 2
- 전달 11.073·24.229초
- source loki
- 기존 알림 공존

## 최종 상태

- accepted

## 끝

- 검증 완료
- 완료
