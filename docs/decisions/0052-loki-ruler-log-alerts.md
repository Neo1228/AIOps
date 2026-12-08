---
id: ADR-0052
title: Loki ruler 로그 알림 - LogQL에서 Alertmanager로
status: accepted
tech: ["loki"]
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 알림: Prometheus 지표 규칙만, 로그 전용 실패 패턴 감지 0건
- `assistant_message_outcome_unknown`·`tool_execution_failed` 이벤트의 지표 직접 노출 0건
- 장애 대응 담당자의 Loki 수동 조회 의존

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 규칙 로드 | 2개 (`ChatApiOutcomeUnknown`, `ToolRuntimeExecutionFailed`) | `GET :3100/loki/api/v1/rules` |
| Loki push | 204 | synthetic log |
| ruler 평가 | 15초 | Loki 로그 |
| 알림 전달 | 11.073·24.229초 | `make loki-alert-smoke` |
| Alertmanager 수신 | `source=loki` label | `GET :18085/alerts` |
| 규칙 상태 | `firing` | sink |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| Loki 수동 조회 | 상시 감시 필요 |
| Grafana log panel 육안 확인 | 알림·이력 부재 |
| 메트릭 규칙 | 로그 전용 패턴 미감지 |
| 외부 로그 SaaS | 외부 의존 |

## 요구사항

- LogQL로 로그 패턴 알림
- 기존 Alertmanager·sink로 전달
- severity·service 라벨
- 규칙 API 조회
- 합성 로그로 재현

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Loki ruler | 이미 Loki, Alertmanager 연계 | ruler 설정·tenant |
| Grafana unified alerting | 화면 통합 | LogQL 조건·라우팅 제한 |
| Prometheus 규칙 | 기존 | 로그 내용 접근 불가 |
| 외부 로그 SaaS | 기능 | 외부 의존 |

## 선정 이유

Loki ruler는 이미 운영 중인 Loki·Alertmanager·sink를 그대로 사용한다. 추가 서비스 0건으로 로그 패턴을 알림으로 연결

## 결정

- Loki `ruler` local storage, `/loki/rules`
- tenant `fake` 규칙 `infra/loki/rules/fake/aiops.yaml`
- evaluation interval 15초
- Alertmanager `http://alertmanager:9093`
- 규칙 2종: `ChatApiOutcomeUnknown`, `ToolRuntimeExecutionFailed`
- `make loki-alert-smoke`로 push→ruler→Alertmanager→sink 검증

```mermaid
flowchart LR
  A[Alloy] --> L[Loki]
  S[Synthetic push] --> L
  L --> R[Loki ruler 15s]
  R -->|alert| M[Alertmanager]
  M -->|webhook| K[alert-sink]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | Loki 수동 조회 | 상시 감시 필요 |
| 하위 | L1 | Grafana panel | 알림 0건 |
| 대체 | L2 | Grafana unified alerting | LogQL 라우팅 제한 |
| 채택 | L3 | Loki ruler + Alertmanager | 추가 서비스 0건 |
| 상위 | L4 | 외부 로그 SaaS | 외부 의존 |

상향 조건: 다중 tenant·대규모 규칙·SLO 알림이 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| 평가 | 15초 |
| 전달 | 11.073·24.229초·24.229초 |
| sink | `source=loki` |
| Alertmanager | 수신 |
| 스모크 | `ok=true` |

## 트레이드오프

- Loki ruler가 Loki 프로세스 자원 사용
- 로그 알림은 로그량·카디널리티에 민감
- synthetic push 테스트가 실제 사용자 로그와 분리
- tenant `fake` 단일
- 로그 본문에 민감 정보 포함 가능

## 남은 한계

- 실제 장애 로그에서 오탐·미탐 미측정
- 다중 tenant·규칙 100개 이상 미측정
- ruler 자체 장애·HA 0건
- 알림 중복·억제 정책은 공통 Alertmanager 의존
- 로그 보존 24h와 규칙 평가 기간 정합성 미측정
- 알림 본문에 로그 원문 포함, 마스킹 0건

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d loki alertmanager alert-sink
make loki-alert-smoke
curl -s http://127.0.0.1:3100/loki/api/v1/rules
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 규칙 설계

- `count_over_time`로 1분 창 이벤트 수를 계산
- `> 0`이면 즉시 `for: 0m` 발화
- `service`·`source=loki` 라벨로 출처 구분
- severity는 warning, 이후 조정
- 규칙 파일은 tenant `fake` 디렉터리
- Alertmanager route는 공통 `alert-sink`

## 오류 처리

| 상황 | 영향 | 대응 |
| --- | --- | --- |
| Loki ruler 중지 | 로그 알림 평가 중단 | Loki 재기동 |
| Alertmanager 중지 | 알림 전달 중단 | 기존 규칙과 동일 |
| rules 파일 오류 | 규칙 로드 실패 | `/loki/api/v1/rules`, Loki 로그 |
| 로그 유입 중단 | 알림 미발화 | Alloy·push 확인 |
| 규칙 오탐 | 불필요 알림 | 임계·패턴 조정 |
| sink 중지 | 수신 0건 | Alertmanager 재시도 의존 |

## 운영 기준

- 규칙 2개, 15초 평가
- synthetic push 204
- sink 30초 내 수신
- 기존 지표 규칙과 동시 동작
- 알림 라벨 `source=loki`
- 로그 원문 마스킹은 후속

## 보안

- Loki API 127.0.0.1:3100, 인증 0건
- Alertmanager·sink 127.0.0.1
- 로그 알림 annotations에 원문 일부 포함 가능
- 규칙 파일은 읽기 전용 마운트
- tenant 격리는 `fake` 단일

## 검증 표

| 항목 | 결과 |
| --- | --- |
| 규칙 수 | 2 |
| push | 204 |
| 평가 | 15초 |
| 전달 | 11.073·24.229초·24.229초 |
| sink | 수신 |
| source label | `loki` |
| make check | 통과 |

## 롤백

로그 알림이 오탐·자원 문제를 만들면 `ruler` 절과 규칙 디렉터리를 제거하고 Loki를 재기동한다. 기존 로그 조회·Loki 저장에는 영향이 없다.

## 자원·보존

- ruler는 Loki 프로세스 내부에서 평가
- 규칙 수 2개, 15초 간격
- 로그 보존 24h와 규칙 창 1분
- 24h 이전 로그는 알림 평가 대상 아님
- 규칙 파일은 읽기 전용

## 결과

- 규칙 2개 로드
- synthetic push 204
- 11.073·24.229초 전달
- `source=loki` 수신
- 기존 지표 알림 공존

## 재현성 메모

- Docker Desktop macOS arm64
- Loki `aiops-loki-1`
- Alertmanager `aiops-alertmanager-1`
- sink `aiops-alert-sink-1`
- Compose project `aiops`

## 참고

- `infra/loki/README.md`
- `docs/experiments/0081-loki-ruler-log-alerts.md`
- `infra/loki/rules/fake/aiops.yaml`

## 최종 검증 표

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| push | 204 |
| 전달 | 11.073·24.229초·24.229초 |
| sink | 수신 |
| source | `loki` |

## 결론

로그 패턴 알림을 기존 Alertmanager로 연결. 11.073·24.229초. 오탐·HA 미측정.

## 남은 과제

- 실제 로그 오탐·미탐
- 규칙 100개 이상
- ruler HA
- 마스킹
- 다중 tenant

## 상태

- 2026-12-08 도입
- accepted

## 알림 라벨

| 라벨 | 값 |
| --- | --- |
| `alertname` | 규칙 이름 |
| `service` | 로그 서비스 |
| `severity` | warning |
| `source` | loki |
| `job` | 스트림 job |

## 알림 본문

- summary: 짧은 설명
- description: 최근 1분 건수·패턴
- 로그 원문 전체 미포함

## 재현 명령 상세

```bash
docker compose -f infra/compose.yaml up -d loki alertmanager alert-sink
make loki-alert-smoke
curl -s http://127.0.0.1:3100/loki/api/v1/rules
```

## 테스트 시나리오

1. 기동
2. push
3. 평가
4. 그룹 대기
5. 수신

성공 기준: 30초 내.

## 운영 한계

- tenant 1
- 규칙 2
- 15초
- 보존 24h

## 결론 상세

- 로그 전용 패턴을 알림으로 전환
- 기존 Alertmanager 라우팅 재사용
- synthetic 11.073·24.229초
- 실제 로그 오탐은 후속

## 참고 링크

- `infra/loki/README.md`
- EXP-0081

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| push | 204 |
| 전달 | 11.073·24.229초·24.229초 |
| source | loki |

## 규칙 파일

`infra/loki/rules/fake/aiops.yaml`, tenant `fake`.

## 확인

`/loki/api/v1/rules`, sink `/alerts`.

## 결과 요약

- 규칙 2
- 11.073·24.229초
- source loki
- 공존

## 최종 상태

accepted.
