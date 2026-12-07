---
id: ADR-0020
title: 하위 호출 상한 런타임 갱신과 다단계 runbook 조치
status: accepted
tech: []
date: 2026-12-07
phase: P17
supersedes:
---

## 문제

- S06 제공자 지연 15초는 게이트웨이 read timeout 10초, 오케스트레이터 하위 호출 상한 12초를 넘어 엣지 504로 종료. 단일 파라미터 상향은 사슬의 다음 상한에 막힘(EXP-0033).
- 두 서비스의 상한을 함께 올리려면 runbook이 한 번에 두 SSM 파라미터 적용·롤백 필요. 기존 runbook은 단일 단계만 지원.
- 두 서비스의 상한은 시작 시 1회만 조회해, 실행 중 조치 반영 0건.
- 지연 주입이 지속되는 동안 LATENCY_P95는 임계 이상이므로, 모든 신호를 확인하면 조치 성공에도 검증 실패.

## 기존 방식

- runbook `action`·`rollback` 각 1단계, 확인 = 장애 감지 신호 전부
- `ParameterStoreTimeouts`(agent-orchestrator), `SsmTimeouts`(llm-gateway) 시작 시 1회 조회
- 제공자 지연 원인은 runbook 없음 → L1 호출

## 측정 근거

| 항목 | 값 | 출처·재현 |
| --- | --- | --- |
| S06 주입 지연 | 15,000ms | `evaluation/scenarios/S06-provider-latency.toml` |
| 단일 상향(11초) 실패 | 확인 실패·롤백, PAGE | EXP-0033, `experiments/runs/p22c/` |
| 16·17초 상향 | 요청 지연 15.4~16.2초, 일부 504 잔존 | `experiments/runs/p24/`, `r-20261207-55db/load.jsonl` |
| 17·18초 상향 | 조치 후 201 회복, VERIFIED, PAGE 0, MTTR 219.5초 | EXP-0034, `experiments/runs/p25/` |
| 런타임 반영 | SSM 변경 후 5초 내 로그: `provider read timeout changed: PT10S -> PT16S`, `downstream read timeout changed: ... PT12S -> PT17S` | `docker logs aiops-llm-gateway-1`, `aiops-agent-orchestrator-1` |

## 요구사항

- 하위 호출 상한 2개를 한 runbook에서 원자 적용, 실패·확인 실패 시 역순 롤백
- 상한 변경이 재시작 없이 5초 내 반영, 조회 실패 시 마지막 값 유지
- 확인 신호를 runbook별로 한정 가능 (지연 신호 제외)
- 새 의존성·새 인프라 0건

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 단일 단계 runbook + 시작 시 1회 상한 조회 |
| 하위·대체 기술과 검토한 대안 | (1) 제공자 지연을 L1 호출로 유지: 자동 처리율 0, EXP-0033에서 조치 불가 확인. (2) 단일 파라미터 상향: 사슬 다음 상한(12초)에 막힘, EXP-0033. (3) 서비스 재시작으로 상한 반영: 재시작 중 요청 실패, 조치 시간 증가. (4) 상한 런타임 갱신 + 다단계 runbook(채택): 재시작 없이 두 상한 원자 적용. (5) 확인 신호 전체 유지: 지연 잔존으로 항상 실패. (6) 확인 신호 한정(채택): 오류 신호만 확인 |
| 상향 조건 | 상한 변경 빈도가 분당 1회를 넘거나 서비스가 3개 이상 사슬이면 중앙 설정 배포(구성 서버) 검토. 확인 신호 한정이 실제 장애를 놓치는 사례가 2건 이상이면 신호 집합 재검토 |

## 기술 후보

| 후보 | 판단 |
| --- | --- |
| Spring `@Scheduled` 폴링 | 채택. 기존 스케줄러 사용, 새 인프라 0건 |
| 구성 서버·Feature Flag 서비스 | 보류. 서비스 2개·파라미터 2개에 과대 |
| 재시작 자동화 | 기각. 가용성 비용 |
| 다단계 runbook(순차 실행) | 채택. 실패 시 부분 적용 → 역순 롤백으로 복구 |

## 선정 이유

- 두 상한은 같은 호출 사슬에서 함께 변경 필요. 단계별 적용은 중간 상태 오류 지속.
- 폴링은 기존 SSM·스케줄러로 충분하고, 변경 반영 지연 5초는 조치 확인 180초 안에 포함.
- 확인 신호 한정은 "오류 0"이라는 조치 목표 직접 측정 대상. 지연은 주입 종료까지 잔존.

## 도입 결과

- S06 15초: PAGE 0, 사람 개입 0, MTTR 219.5초, VERIFIED, 오조치 0. 일부 504가 회복 구간에 남았으나 확인 시점 오류 신호는 정상 (EXP-0034).
- 런타임 반영: 게이트웨이·오케스트레이터 각 5초 폴링, 변경 로그 확인.
- 롤백: p22c·p24에서 확인 실패 시 두 파라미터 원복 확인.

## 트레이드오프

- 상한 확대는 느린 제공자 응답 대기. 요청 점유 시간 10초→17초 증가.
- 5초 폴링이 SSM 조회를 서비스당 분당 12회 발생.
- 확인 신호 한정은 지연 악화를 성공으로 판정 가능. runbook별 신호 집합 관리 필요.

## 남은 한계

- p25에서 장애당 Incident 2건(`multiple_incidents`). 해제 후 잔여 신호가 별도 Incident·조치로 연결.
- 회복 구간에 산발적 504(17.1초 > 17초) 잔존. 상한 여유 1초 미만.
- 단일 시험 1회. 지연 분포·부하 증가에서 재측정 필요.
- SSM 조회 실패 시 마지막 값 유지가 잘못된 값 고정 가능. 변경 이력·경보 부재.

## 재현 조건

```bash
make up && make llm-up && make exp-preflight
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p25 \
  --scenario evaluation/scenarios/S06-provider-latency.toml \
  --runbooks intelligence/runbooks/testbed.toml \
  --hold-seconds 300 --quiet-seconds 90 --gap-seconds 60 \
  --reset-parameter /aiops/target/llm-gateway/llm-provider-read-timeout \
  --reset-parameter /aiops/target/agent-orchestrator/llm-gateway-read-timeout \
  --traces-dir infra/otel/output --out experiments/runs/p25/p25.json
```

원시 데이터: `experiments/runs/p25/`, `experiments/runs/p25-logs/`, SSM 로그 `docker logs aiops-llm-gateway-1`·`aiops-agent-orchestrator-1`.
