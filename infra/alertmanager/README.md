# Alertmanager

Prometheus 지표·Loki ruler 로그 알림의 라우팅·그룹화·억제. 근거: ADR-0048, 단일 인스턴스 구성: ADR-0081 (3-node cluster ADR-0053 폐지).

## 구성

| 항목 | 값 |
| --- | --- |
| 이미지 | `prom/alertmanager:v0.28.1` |
| 노드 | 1 (서비스 `alertmanager`, 컨테이너 `aiops-alertmanager-1`) |
| 포트 | 127.0.0.1:19093 |
| 상태 저장 | 볼륨 `aiops_alertmanager-data-1` (3-node 시절 노드 1 볼륨 재사용) |
| 설정 | `infra/alertmanager/alertmanager.yml` |
| 수신 | `http://alert-sink:8080/alerts` |
| Prometheus·Loki ruler | `alertmanager:9093` |
| 그룹 | `alertname`, `service` |
| group_wait | 10s |
| repeat_interval | 1h |

## 규칙

Prometheus `infra/prometheus/rules/target-system.yml`:

| 알림 | 조건 | severity |
| --- | --- | --- |
| `TargetServiceDown` | `up == 0` 2분 | critical |
| `TargetHttp5xxHigh` | 5xx 비율 10% 초과 2분 | warning |
| `TargetLatencyP95High` | p95 1초 초과 5분 | warning |
| `LlmInferenceP95High` | LLM p95 10초 초과 2분 | warning |
| `DbPoolPendingHigh` | pending 5건 초과 2분 | warning |
| `DbPoolTimeoutIncreasing` | timeout 증가 5분 | critical |

## 억제

- `TargetServiceDown` critical → 같은 `service` warning 억제
- `DbPoolTimeoutIncreasing` critical → 같은 service `DbPoolPendingHigh` 억제

## sink

`alert-sink`는 Alertmanager webhook을 받아 `/data/alerts.jsonl`에 기록한다.

| 엔드포인트 | 용도 |
| --- | --- |
| `POST /alerts` | Alertmanager webhook |
| `GET /alerts?limit=50` | 최근 알림 |
| `GET /healthz` | health |

## 확인

```bash
make alert-smoke
curl -s http://127.0.0.1:19093/api/v2/status
curl -s http://127.0.0.1:19090/api/v1/rules
curl -s 'http://127.0.0.1:18085/alerts?limit=10'
```

## 한계

- 인증·TLS 0건
- HA·cluster 0건 (의도적 단일 인스턴스, ADR-0081): 재시작·중지 중 알림 전달 구간 유실 가능, Prometheus 재전송(`--rules.alert.resend-delay` 기본 1분)으로 복구
- 외부 통지 채널 0건
- sink 재시도·dead letter 0건
- 임계값 초기 가정

## 실제 발화

- `tool-runtime` 중단 후 `up{job="tool-runtime"}` 0
- 2분 뒤 `TargetServiceDown` firing
- 10초 뒤 sink 수신
- 억제 warning은 sink 0건

## 검증 기준

| 단계 | 확인 |
| --- | --- |
| 규칙 | promtool SUCCESS |
| 연결 | activeAlertmanagers 1 |
| 주입 | POST 200 |
| 수신 | sink 1건 이상 |
| 억제 | warning 0건 |

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 기동 | `docker compose -p aiops -f infra/compose.yaml up -d alertmanager alert-sink prometheus` |
| 상태 | `curl 127.0.0.1:19093/-/healthy` |
| 규칙 | `curl 127.0.0.1:19090/api/v1/rules` |
| 수신 확인 | `curl 127.0.0.1:18085/alerts` |
| 알림 중지 | Alertmanager silence API |
| 설정 변경 | `alertmanager.yml` 수정 후 재시작 |
| sink 초기화 | `alert-sink` 재시작, JSONL 유지 |

## silence

중복 알림·점검 중 알림은 Alertmanager silence로 억제한다. silence는 `alertname`·`service` matcher로 생성하고 종료 시각을 반드시 지정한다.

## 결과 해석

- 규칙·라우팅·수신·억제 모두 실제 동작
- 감지 시간은 `for` + `group_wait`
- sink는 자동 분석 입력으로 확장 가능

## 알림 이름 규칙

- `Target*`: target 서비스 공통
- `DbPool*`: 커넥션 풀
- `LlmInference*`: 모델 호출
- `service` 라벨로 대상 구분

## 정리 대상 볼륨

3-node 시절 노드 2·3 볼륨 `aiops_alertmanager-data-2`, `aiops_alertmanager-data-3`은 Compose가 더 이상 참조하지 않는다. 삭제는 사용자 승인 뒤 수동 실행한다 (ADR-0081).

## 진단

```bash
docker exec aiops-alertmanager-1 amtool check-config /etc/alertmanager/alertmanager.yml
curl -s http://127.0.0.1:19090/api/v1/alertmanagers
```
