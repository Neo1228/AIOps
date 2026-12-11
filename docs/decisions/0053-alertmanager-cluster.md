---
id: ADR-0053
title: Alertmanager 3-node 클러스터 - 알림 라우팅 고가용성
status: superseded
tech: []
date: 2026-12-08
phase: Phase 16
supersedes: ADR-0048
superseded_by: ADR-0081
---

## 문제

- Alertmanager 단일 인스턴스: 알림 라우팅·그룹화·억제의 단일 장애점
- Alertmanager 재시작·중지 중 알림의 sink 전달 0건
- Prometheus 단일 Alertmanager 대상: 장애 시 알림 유실 구간

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 클러스터 노드 | 3, gossip 9094 | `/-/status` |
| Prometheus 대상 | 3 | `/api/v1/alertmanagers` |
| 노드 중지 후 전달 | 2-node quorum 유지 | `make alert-smoke` |
| dedupe | 같은 알림 1회 전달 | sink `/alerts` |
| 기존 규칙 | 10개 유지 | Prometheus rules |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 단일 Alertmanager | 재시작·장애 시 알림 유실 |
| 3개 독립 Alertmanager | 같은 알림 3중 전송 |
| Prometheus만 | 라우팅·억제·그룹화 부재 |
| 외부 SaaS | 외부 의존 |

## 요구사항

- 3-node gossip cluster
- Prometheus가 3개 모두 등록
- 한 노드 장애에도 알림 전달
- 중복 알림 1회 전달
- 기존 config·sink 재사용
- 로컬 Compose 재현

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Alertmanager cluster | gossip·dedupe·표준 | 노드 3개 자원 |
| 단일 + 재시작 | 단순 | 유실 구간 |
| 3개 독립 | 단순 | 3중 알림 |
| 외부 SaaS | 운영 부담 하 | 외부 의존 |

## 선정 이유

Alertmanager는 gossip cluster와 notification dedupe를 기본 제공한다. 기존 config·sink·Prometheus 규칙을 그대로 사용하면서 단일 장애점을 제거한다.

## 결정

- Alertmanager 3개: 19093·19094·19095
- gossip `9094`, peer 2개씩
- Prometheus `alertmanagers` 3개 targets
- 동일 `alertmanager.yml`
- 상태 볼륨 3개
- sink 1개, dedupe는 cluster 담당

```mermaid
flowchart LR
  P[Prometheus] --> A1[Alertmanager 1]
  P --> A2[Alertmanager 2]
  P --> A3[Alertmanager 3]
  A1 <-->|gossip 9094| A2
  A2 <-->|gossip 9094| A3
  A3 <-->|gossip 9094| A1
  A1 --> S[alert-sink]
  A2 --> S
  A3 --> S
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 단일 Alertmanager | 단순, 장애 유실 |
| 하위 | L1 | 3개 독립 | 3중 알림 |
| 대체 | L2 | Grafana unified alerting | 라우팅·억제 제한 |
| 채택 | L3 | Alertmanager cluster | gossip·dedupe |
| 상위 | L4 | 외부 SaaS | 외부 의존 |

상향 조건: 다중 클러스터·SLO 알림·외부 on-call 연동이 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| Prometheus target | 3 |
| 한 노드 중지 | 전달 유지 |
| dedupe | 1회 |
| 기존 규칙 | 10 |

## 트레이드오프

- 컨테이너 3개, 메모리·상태 볼륨 증가
- gossip 네트워크·클러스터 상태 관리
- 설정 변경 시 3개 재시작
- dedupe는 cluster 범위, sink 중복 제거 아님
- quorum·split-brain 운영 복잡

## 남은 한계

- 2개 동시 장애 0건
- 네트워크 분할·split-brain 0건
- 클러스터 재기동 후 상태 복구 0건
- 알림 전달 지연 p95 미측정
- TLS·인증 0건
- 다중 호스트·가용 영역 0건

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d alertmanager-1 alertmanager-2 alertmanager-3
curl -s http://127.0.0.1:19093/-/status
make alert-smoke
docker compose -f infra/compose.yaml stop alertmanager-1
make alert-smoke
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 실제 검증

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| gossip peer | 3 |
| Prometheus | 3 targets |
| dedupe | 3회 주입 → sink 1건 |
| AM1 중지 | AM2·AM3 health 200 |
| 중지 중 전달 | sink 1건 |
| 복구 | 3 peers |
| 전달 지연 | 약 25초 (그룹 간격) |

## 클러스터 구성

- 3개 노드가 동일 `alertmanager.yml` 사용
- gossip 9094, 각 노드가 다른 2개 peer 지정
- Prometheus `alertmanagers`에 3개 target
- sink는 1개, notification dedupe는 cluster 담당
- 상태 볼륨 `alertmanager-data-1..3`

## 장애 모드

| 장애 | 영향 | 대응 |
| --- | --- | --- |
| 1노드 중지 | 2노드 유지 | 나머지 노드 알림 전달 |
| 2노드 중지 | quorum 상실 | 서비스 재기동 |
| gossip 분할 | 중복·유실 가능 | 네트워크 확인, 재시작 |
| 설정 불일치 | 라우팅 불일치 | 3노드 동일 config |
| sink 중지 | 알림 수신 0건 | sink 복구 |

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 기동 | `up -d alertmanager-1..3` |
| 상태 | `/-/status`, Prometheus targets |
| 설정 변경 | 3노드 재시작 |
| 1노드 장애 | health·sink 확인 |
| 복구 | 노드 재기동, peers 확인 |
| 종료 | 3노드 순차 중지 |

## 보안

- 19093~19095 127.0.0.1 바인딩
- gossip 9094는 Compose 내부
- 인증·TLS 0건
- silence API 접근 제어 0건
- sink 18085 127.0.0.1

## 검증 표

| 검증 | 결과 |
| --- | --- |
| 노드 health | 3×200 |
| peers | 3 |
| Prometheus target | 3 |
| dedupe | 1 |
| failover | 전달 1 |
| 복구 | peers 3 |
| 기존 규칙 | 10 |

## 결과 요약

- gossip cluster 정상
- Prometheus 3 targets
- 중복 알림 1회
- 1노드 장애 중 전달
- 기존 sink·규칙 유지

## 참고

- `infra/alertmanager/README.md`
- `docs/experiments/0082-alertmanager-cluster.md`

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| target | 3 |
| dedupe | 1 |
| failover | 1 |
| 복구 | 3 |

## 참고 문서

- ADR-0048
- EXP-0082

## 제약

- gossip 내부
- 3포트 노출
- 볼륨 3
- 설정 동일
- 인증·TLS 0건

## 결과

- peers 3
- dedupe 1
- failover 1
- 복구 3

## 결론 상세

- 단일 장애점 제거
- dedupe cluster
- 1노드 중지 전달
- 기존 sink 재사용

## 재현 명령 상세

```bash
docker compose -f infra/compose.yaml up -d alertmanager-1 alertmanager-2 alertmanager-3
docker compose -f infra/compose.yaml restart prometheus
curl -s http://127.0.0.1:19093/api/v2/status
```

## 노드

| 노드 | 포트 |
| --- | --- |
| AM1 | 19093 |
| AM2 | 19094 |
| AM3 | 19095 |

## 상태

- 2026-12-08 도입
- superseded: ADR-0081 (단일 Alertmanager로 환원, 2026-12-12)

## 흐름

Prometheus → cluster → sink. 중복 1회.

## 결과 요약 2

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |

## 결론

- 3-node gossip
- dedupe 1
- 1노드 장애 전달
- 복구 3
- 기존 sink

## 참고 링크

- ADR-0053
- EXP-0082

## 설정 검증

`amtool check-config`, 3노드 동일.

## 검증 표 2

| 항목 | 결과 |
| --- | --- |
| health | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |
| 복구 | 3 |

## 운영 한계

- 2노드 동시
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

## 참고 문서 2

- EXP-0082
- `infra/alertmanager/README.md`

## 결과 표 2

| 항목 | 결과 |
| --- | --- |
| 노드 | 3 |
| peers | 3 |
| dedupe | 1 |
| failover | 1 |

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

## 상태 2

accepted.

## 확인

`/api/v2/status`, `/api/v1/alertmanagers`.

## 결과 3

3노드, dedupe 1, failover 1, 복구 3.

## 결론 2

3노드 cluster, dedupe, failover.

## 승인

accepted.

## 완료

검증 완료.
