---
id: ADR-0048
title: Prometheus Alertmanager - 지표 알림 라우팅·그룹화·억제
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- target 서비스 지표를 Prometheus가 수집하지만 알림 규칙·라우팅이 없어 장애 감지가 사람의 화면 확인에 의존
- 같은 원인의 지표 알림이 서비스·인스턴스마다 중복 발생
- critical과 warning이 동시에 발생할 때 중복 통지

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| Grafana 화면 수동 확인 | 상시 감시 필요, MTTD 증가 |
| Prometheus expression 직접 조회 | 규칙·이력·억제·그룹화 부재 |
| 개별 스크립트 polling | 중복 알림, 라우팅·억제 구현 비용 |

## 요구사항

- 지표 기반 알림 규칙 6종 (서비스 다운, 5xx, p95, LLM p95, DB 대기, DB timeout)
- severity별 라우팅, 같은 alertname·service 그룹화
- critical이 warning을 억제
- webhook으로 수신 측에 전달, 전달 결과 기록
- 로컬 Compose에서 재현

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Grafana unified alerting | Grafana 통합, 추가 서비스 0건 | 라우팅·억제·silence 표현이 제한적, Prometheus 규칙과 이중 관리 |
| Prometheus Alertmanager | Prometheus 규칙·그룹화·억제·silence 표준 | 서비스 1개 추가, 설정 학습 |
| 자체 watchdog | 완전 통제 | 라우팅·억제·재시도 직접 구현, 검증 부담 |
| PagerDuty·Opsgenie | 운영 기능 풍부 | 외부 SaaS 의존, 토큰·비용 |

## 선정 이유

Prometheus 규칙·Alertmanager·webhook sink는 표준 조합이며 로컬 Compose에서 재현 가능하다. Grafana unified alerting은 추가 서비스가 없지만 라우팅·억제·silence 표현이 제한적이다. 외부 SaaS는 현재 단계에서 불필요하다.

## 결정

Prometheus 규칙 + Alertmanager + webhook sink 조합 채택.

- Prometheus: `infra/prometheus/rules/target-system.yml` 6개 규칙, 15s 평가
- Alertmanager: `v0.28.1`, `group_by=[alertname,service]`, `group_wait=10s`
- sink: `infra/alert-sink`, POST `/alerts` JSONL 기록, GET `/alerts` 최근 조회
- 억제: `TargetServiceDown` critical이 같은 `service` warning 억제, DB timeout이 DB pending 경고 억제

```mermaid
flowchart LR
  P[Prometheus rules] -->|alert| A[Alertmanager 9093]
  A -->|group/route| W[alert-sink 8080]
  W --> F[(alerts.jsonl)]
  A -. inhibit .-> A
```

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 규칙 문법 | 6 rules SUCCESS | `promtool check rules` |
| 규칙 로드 | 6 | `GET /api/v1/rules` |
| Alertmanager 연결 | 1 | `GET /api/v1/alertmanagers` |
| synthetic 수신 | 2건 | sink `GET /alerts` |
| 실제 발화 | tool-runtime | `GET /api/v1/rules` |
| 억제 | warning 0건 | sink `GET /alerts` |

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | Grafana 화면 수동 확인 | 기준선, MTTD 측정 불가 |
| 하위 | L1 | Prometheus expression 수동 조회 | 규칙·억제·라우팅 부재 |
| 대체 | L2 | Grafana unified alerting | 추가 서비스 없음, 라우팅·억제 한계 |
| 채택 | L3 | Prometheus Alertmanager + webhook | 표준 라우팅·억제·그룹화 |
| 상위 | L4 | PagerDuty·Opsgenie | 외부 SaaS, 현재 단계 불필요 |

상향 조건: 다채널 통지(Slack·SMS)·on-call 일정·SLO burn rate가 필요해질 때.

## 결과

| 항목 | 결과 |
| --- | --- |
| 규칙 로드 | 6개 (`target-system`) |
| Alertmanager 연결 | `activeAlertmanagers` 1건 |
| synthetic alert | POST 200, sink 수신 |
| 그룹화 | 같은 alertname·service 그룹 1 webhook |
| 억제 | critical 존재 시 같은 service warning 수신 0건 |
| sink health | 200 |
| Alertmanager health | 200 |
| sink 기록 | JSONL 1줄 이상 |

## 도입 결과

- 6개 규칙 로드, Alertmanager 연결 1건
- synthetic 2건과 실제 `TargetServiceDown` 1건 수신
- critical이 같은 service warning을 억제
- sink JSONL 기록

## 트레이드오프

- 서비스·설정 1개 추가, Alertmanager 상태 저장 볼륨 필요
- webhook sink는 단일 프로세스, 재기동 시 메모리 알림 소실 (JSONL은 유지)
- 규칙 임계값은 초기 가정, 실제 부하 기준선으로 재조정 필요
- 인증·TLS·외부 통지 채널 0건

## 남은 한계

- 실제 장애 주입에 따른 규칙 발화·복구 시간 미측정
- 알림 피로·중복률·MTTD 개선 미측정
- sink 장애 시 재시도·dead letter 0건
- Alertmanager HA·cluster 0건
- silence·mute timing 운영 정책 0건

## 재현 조건

- 이미지: `prom/alertmanager:v0.28.1`, Python 3.13 alpine
- Compose: `infra/compose.yaml`
- 규칙: `infra/prometheus/rules/target-system.yml`
- 수신: `infra/alertmanager/alertmanager.yml`
- 검증: `make alert-smoke`, `curl 127.0.0.1:18085/alerts`

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 실제 발화 검증

- `tool-runtime` 중단 후 Prometheus `up{job="tool-runtime"}`가 0으로 전이
- `TargetServiceDown` 규칙이 2분 뒤 firing
- Alertmanager가 10초 `group_wait` 후 sink로 전달
- sink 수신 시각 `2026-12-08T08:49:43Z`, 규칙 pending 시작 `08:47:33Z`
- critical·warning 동시 주입 시 같은 service warning의 sink 도달 0건
- 수신 JSONL은 `alertname`·`service`·`severity`·`annotations` 보존

## 수신기 설계

- 별도 프레임워크 없이 Python 표준 라이브러리 HTTP 서버
- 상태는 메모리 200건 + JSONL append
- 수신 실패 시 Alertmanager 재시도에 의존
- sink 재기동 시 메모리 초기화, 파일은 유지

## 향후 교체 지점

- Slack·SMS·PagerDuty 채널 추가
- sink를 Incident Intelligence 알림 수집기로 교체
- 인증·서명 검증
- JSONL 회전·보존

## 라우팅 정책

- 모든 알림은 `alert-sink` 수신
- `severity=critical`과 `severity=warning` 모두 동일 receiver
- `group_by`는 `alertname`·`service`
- `group_wait` 10초, `group_interval` 30초, `repeat_interval` 1시간
- `send_resolved=true`로 복구 알림 전달
- 알림 이름·서비스가 같으면 한 webhook으로 묶음

## 규칙 임계값

초기 임계값은 가정이다. 정상 부하 기준선을 측정한 뒤 조정한다. 5xx 10%, p95 1초, LLM p95 10초, DB pending 5건은 운영 목표가 아니라 초기 감지선이다.

## 보안

- Alertmanager·sink는 127.0.0.1 바인딩
- webhook 인증·서명 0건
- 알림 본문의 사용자 정보·프롬프트 외부 노출 금지
- silence API 접근 제어 0건
- 외부 채널 도입 시 비밀 관리·서명 검증 필요

## 알림 이름

`TargetServiceDown`, `TargetHttp5xxHigh`, `TargetLatencyP95High`, `LlmInferenceP95High`, `DbPoolPendingHigh`, `DbPoolTimeoutIncreasing`은 업계 관행(Prometheus alert naming)에 맞춘 이름이다. `service` 라벨로 대상 서비스를 구분한다.

## 검증 결과 요약

| 검증 | 결과 |
| --- | --- |
| promtool | 6 rules SUCCESS |
| 규칙 로드 | 6 |
| AM 연결 | 1 |
| synthetic | 2건 수신 |
| real firing | tool-runtime |
| 억제 | warning 0건 |
| sink | JSONL |
| make check | 통과 |

## 후속 작업

- 실제 부하에서 규칙 임계값 조정
- 알림 중복률·MTTD 측정
- sink 재시도·dead letter
- 외부 채널·인증·TLS

## 결론

지표 알림의 라우팅·그룹화·억제를 실제 프로세스로 검증했다. 감지 시간은 규칙 `for`와 그룹 대기가 지배한다.
