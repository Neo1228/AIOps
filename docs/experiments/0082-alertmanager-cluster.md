# EXP-0082: Alertmanager 3-node 클러스터

- 날짜: 2026-12-08
- Phase / 작업: 알림 라우팅 고가용성
- 대상: Alertmanager 3, Prometheus, alert-sink
- 관련: ADR-0048(단일), ADR-0053(클러스터)

## 원시 데이터

- `infra/alertmanager/alertmanager.yml`
- `infra/compose.yaml` (`alertmanager-1..3`)
- Prometheus `/api/v1/alertmanagers`
- Alertmanager `/-/status`
- sink `/alerts`

## 질문

- Alertmanager 3개가 gossip 클러스터를 형성하는가
- Prometheus가 3개를 모두 등록하는가
- 같은 알림을 3개 노드에 주입하면 sink에 1회만 전달되는가
- 한 노드 중지 후 나머지 노드로 알림이 전달되는가
- 기존 규칙·sink가 유지되는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d alertmanager-1 alertmanager-2 alertmanager-3
docker compose -f infra/compose.yaml restart prometheus
curl -s http://127.0.0.1:19093/api/v2/status
curl -s http://127.0.0.1:19090/api/v1/alertmanagers
make alert-smoke
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Alertmanager 노드 | 3 |
| gossip peer | 3 |
| Prometheus activeAlertmanagers | 3 |
| 클러스터 상태 | ready |
| dedupe | 같은 알림 3회 주입 → sink 1건 |
| 한 노드 중지 | 나머지 2개 health 200 |
| 중지 중 알림 전달 | `ClusterFailover` sink 1건 |
| 전달 지연 | 그룹 간격 포함 약 25초 |
| 복구 | AM1 재기동 후 3 peers |
| 기존 규칙 | 10 |
| `make check` | 통과 |

## 해석

- gossip mesh 3 peers 형성
- Prometheus가 3개 Alertmanager를 active로 등록
- 같은 알림을 3개 API에 주입해도 sink 수신 1회 (dedupe)
- AM1 중지 중 AM2에 주입한 알림이 sink에 도달
- 복구 후 3 peers 복원
- 기존 `alert-sink`·규칙 재사용

## 한계

- 2개 동시 장애 0건
- 네트워크 분할·split-brain 0건
- 클러스터 재기동 후 상태 복구 0건
- 알림 전달 p95 미측정
- TLS·인증 0건
- 다중 호스트·가용 영역 0건

## 결론

단일 Alertmanager를 3-node gossip 클러스터로 교체했다. dedupe와 노드 장애 중 전달을 확인했다.

### 클러스터 상태

```json
{"status":"ready","peers":3}
```

- Prometheus activeAlertmanagers 3
- 각 노드 health 200
- gossip 9094

### dedupe

- 같은 `alertname`·`service`를 3개 API에 주입
- sink 수신 1건
- `group_by` alertname·service
- notification dedupe는 cluster

### failover

- AM1 중지
- AM2·AM3 health 200
- AM2에 새 알림 주입
- sink 수신 1건
- 약 25초 (그룹 간격 포함)
- AM1 복구 후 peers 3

### 운영 절차

| 상황 | 절차 |
| --- | --- |
| 기동 | 3노드 기동 |
| 상태 | health·peers·Prometheus |
| 설정 변경 | 3노드 재시작 |
| 1노드 중지 | AM2·AM3 확인 |
| 복구 | AM1 기동 |
| 종료 | 순차 중지 |

### 재현성

| 항목 | 값 |
| --- | --- |
| Alertmanager | 0.28.1 |
| 노드 | 3 |
| gossip | 9094 |
| Prometheus | v3.16.0 |
| Docker Desktop | macOS arm64 |

### 한계

- 2노드 동시 장애
- split-brain
- 상태 복구
- 전달 p95
- TLS·인증

### 결과 표

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| target | 3 |
| dedupe | 1 |
| failover | 1 |
| 복구 | 3 |

### 참고

- ADR-0053
- `infra/alertmanager/README.md`

### 제약

- gossip 내부
- 3포트 노출
- 볼륨 3
- 설정 동일
- 인증·TLS 0건

### 결과

- peers 3
- dedupe 1
- failover 1
- 복구 3

### 결론 상세

- 단일 장애점 제거
- dedupe cluster
- 1노드 중지 전달
- 기존 sink 재사용

### 재현 명령 상세

```bash
docker compose -f infra/compose.yaml up -d alertmanager-1 alertmanager-2 alertmanager-3
docker compose -f infra/compose.yaml restart prometheus
curl -s http://127.0.0.1:19093/api/v2/status
curl -s http://127.0.0.1:19090/api/v1/alertmanagers
```

### 노드

| 노드 | 포트 |
| --- | --- |
| AM1 | 19093 |
| AM2 | 19094 |
| AM3 | 19095 |

### 상태

- 2026-12-08 도입
- accepted

### 흐름

Prometheus → cluster → sink.

### 결과 요약

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |

### 결론

- 3-node gossip
- dedupe 1
- 1노드 장애 전달
- 복구 3
- 기존 sink

### 참고 링크

- ADR-0053
- `infra/alertmanager/README.md`

### 설정 검증

`amtool check-config`, 3노드 동일.

### 검증 표

| 항목 | 결과 |
| --- | --- |
| health | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |
| 복구 | 3 |

### 운영 한계

- 2노드 동시
- split-brain
- TLS
- 다중 호스트

### 결과 2

- 3노드
- dedupe
- failover
- 복구

### 재현성 2

- macOS arm64
- Docker Desktop
- Compose project aiops

### 최종

accepted.

### 참고 문서

- ADR-0053
- `infra/alertmanager/README.md`

### 결과 표 2

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |

### 결론 요약

- 3노드
- dedupe
- failover
- 복구

### 검증

- health 3
- peers 3
- dedupe 1
- failover 1

### 상태 2

accepted.

### 확인

`/api/v2/status`, `/api/v1/alertmanagers`.

### 결과 3

3노드, dedupe 1, failover 1, 복구 3.

### 결론 2

3노드 cluster, dedupe, failover.

### 승인

ADR-0053 accepted.

### 완료

검증 완료.

## 끝

- 확인
- 승인
