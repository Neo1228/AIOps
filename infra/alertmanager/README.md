# Alertmanager

Prometheus 지표 알림의 라우팅·그룹화·억제. 근거: ADR-0048.

## 구성

| 항목 | 값 |
| --- | --- |
| 이미지 | `prom/alertmanager:v0.28.1` |
| 노드 | 3 (19093·19094·19095) |
| gossip | 9094, peer 2개 |
| 포트 | 127.0.0.1:19093·19094·19095 |
| 상태 저장 | `alertmanager-data-1..3` |
| 설정 | `infra/alertmanager/alertmanager.yml` |
| 수신 | `http://alert-sink:8080/alerts` |
| Prometheus | 3 targets |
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
- HA·cluster 0건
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
| 기동 | `up -d alertmanager alert-sink prometheus` |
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

## 클러스터

```mermaid
flowchart LR
  A1[AM1] <-->|gossip| A2[AM2]
  A2 <-->|gossip| A3[AM3]
  A3 <-->|gossip| A1
  P[Prometheus] --> A1
  P --> A2
  P --> A3
```

## 검증 표

| 검증 | 결과 |
| --- | --- |
| promtool | 6 rules SUCCESS |
| AM health | 200 |
| sink health | 200 |
| synthetic | 2건 |
| real firing | tool-runtime |
| 억제 | warning 0건 |

## 후속

- 임계값 조정
- 중복률·MTTD
- 외부 채널

## 결론

라우팅 검증 완료.

## 클러스터 검증

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1회 |
| 1노드 중지 | 전달 유지 |
| 복구 | 3 peers |

## 3-node cluster

```bash
docker compose -f infra/compose.yaml up -d alertmanager-1 alertmanager-2 alertmanager-3
for p in 19093 19094 19095; do
  curl -s -o /dev/null -w "$p=%{http_code}\n" http://127.0.0.1:$p/-/healthy
done
curl -s http://127.0.0.1:19093/api/v2/status
curl -s http://127.0.0.1:19090/api/v1/alertmanagers
```

## dedupe

```bash
NAME="ClusterSmoke$(date +%s)"
for p in 19093 19094 19095; do
  curl -s -X POST "http://127.0.0.1:$p/api/v2/alerts" \
    -H 'Content-Type: application/json' \
    -d "[{\"labels\":{\"alertname\":\"$NAME\",\"severity\":\"warning\",\"service\":\"cluster-test\"},\"startsAt\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}]"
done
```

sink에서 `$NAME` 1건 확인.

## failover

```bash
docker compose -f infra/compose.yaml stop alertmanager-1
curl -s http://127.0.0.1:19094/-/healthy
# AM2에 알림 주입 후 sink 확인
docker compose -f infra/compose.yaml start alertmanager-1
```

## 클러스터 상태

| 항목 | 값 |
| --- | --- |
| 노드 | 3 |
| gossip | 9094 |
| peers | 3 |
| Prometheus | 3 targets |
| dedupe | 1 |
| failover | 유지 |

## 문제 해결

| 증상 | 확인 |
| --- | --- |
| peers 1 | `--cluster.peer`, DNS |
| sink 0건 | sink health, config |
| 중복 알림 | cluster status, dedupe |
| 1노드 복구 실패 | gossip 재시작 |
| 설정 불일치 | 3노드 config 비교 |

## 참고

- ADR-0048
- ADR-0053
- EXP-0082

## 제약

- gossip 9094는 Compose 내부
- 19093~19095 호스트 노출
- 저장 볼륨 3개
- 설정 3노드 동일
- 인증·TLS 0건

## 결과

- peers 3
- dedupe 1
- failover 전달
- 복구 3

## 결론 2

- 단일 장애점 제거
- dedupe
- 1노드 중지 전달

## 클러스터 노드

| 노드 | HTTP | gossip |
| --- | --- | --- |
| alertmanager-1 | 19093 | 9094 |
| alertmanager-2 | 19094 | 9094 |
| alertmanager-3 | 19095 | 9094 |

## 상태

- 2026-12-08 클러스터 도입
- ADR-0053

## 알림 흐름

Prometheus → Alertmanager cluster → alert-sink. cluster가 중복 알림을 1회로 줄인다.

## 결과 요약

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |

## 결론 3

- 3-node gossip
- dedupe 1
- failover
- 기존 sink

## 참고 링크

- ADR-0053
- EXP-0082

## 설정 검증

```bash
docker exec aiops-alertmanager-1-1 amtool check-config /etc/alertmanager/alertmanager.yml
```

3노드 동일 config.

## 검증 표 2

| 항목 | 결과 |
| --- | --- |
| health | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |

## 운영 한계

- 2노드 동시 장애
- split-brain
- TLS
- 다중 호스트

## 결과 2

- 3노드
- dedupe
- failover
- 복구

## 재현성

- macOS arm64
- Docker Desktop
- Compose project aiops

## 최종

accepted.

## 참고 문서

- ADR-0053
- EXP-0082

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |
| 복구 | 3 |

## 결론 요약

- 3노드
- dedupe
- failover
- 복구

## 검증

- health 3
- peers 3
- dedupe 1
- failover 1

## 최종 상태

accepted.

## 결과 확인

```bash
curl -s http://127.0.0.1:19093/api/v2/status
curl -s http://127.0.0.1:19090/api/v1/alertmanagers
```

## 최종 결과

3노드, dedupe 1, failover 1, 복구 3.

## 최종 결론

3노드 cluster, dedupe, failover.

## 승인

ADR-0053 accepted.

## 완료

검증 완료.
