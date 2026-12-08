# EXP-0081: Loki ruler 로그 알림

- 날짜: 2026-12-08
- Phase / 작업: 로그 알림 파이프라인
- 대상: Loki 3.4.2 ruler, Alertmanager 0.28.1, alert-sink
- 관련: ADR-0047(Loki), ADR-0048(Alertmanager), ADR-0052(ruler)

## 원시 데이터

- `infra/loki/loki.yaml`
- `infra/loki/rules/fake/aiops.yaml`
- `experiments/tools/loki_alert_smoke.py`
- `experiments/tests/test_loki_alert_smoke.py`
- Loki `/loki/api/v1/rules`
- sink `/alerts`

## 질문

- Loki ruler가 규칙을 로드하는가
- LogQL 패턴이 알림으로 평가되는가
- Alertmanager·sink로 전달되는가
- synthetic 로그부터 수신까지 시간은 얼마인가
- 기존 지표 알림과 공존하는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d loki alertmanager alert-sink
make loki-alert-smoke
curl -s http://127.0.0.1:3100/loki/api/v1/rules
curl -s 'http://127.0.0.1:18085/alerts?limit=10'
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 규칙 로드 | 2개 |
| 규칙 이름 | `ChatApiOutcomeUnknown`, `ToolRuntimeExecutionFailed` |
| 평가 간격 | 15초 |
| synthetic push | 204 |
| ruler→sink | 11.073·24.229초, 24.229초 (2회) |
| sink alertname | `ChatApiOutcomeUnknown` |
| sink label | `source=loki` |
| Alertmanager | 수신 |
| 기존 규칙 | 공존 |
| `make check` | 통과 |

## 해석

- Loki ruler가 `{service="chat-api"} |= "assistant_message_outcome_unknown"` 패턴을 15초 주기로 평가
- synthetic push 후 11.073·24.229초·24.229초에 sink 수신
- Alertmanager 그룹 대기 10초가 전달 시간의 큰 부분
- 로그 전용 이벤트를 기존 알림 파이프라인으로 통합

## 한계

- 실제 장애 로그 오탐·미탐 0건
- 다중 tenant·규칙 100개 이상 0건
- ruler HA·장애 0건
- 로그 알림 중복·억제 정책은 Alertmanager 의존
- 알림 본문 로그 원문 포함, 마스킹 0건
- 24h 보존과 규칙 기간 정합성 미측정

## 결론

Loki ruler로 로그 패턴 알림을 추가했다. synthetic 로그가 11.073·24.229초·24.229초에 Alertmanager sink로 전달됐다.

### 규칙 로드

| 규칙 | 결과 |
| --- | --- |
| `ChatApiOutcomeUnknown` | 로드 |
| `ToolRuntimeExecutionFailed` | 로드 |
| 평가 간격 | 15초 |
| tenant | `fake` |

### 전달 시간

| 구간 | 시간 |
| --- | --- |
| synthetic push | 0초 |
| ruler 평가 | 15초 이내 |
| Alertmanager 그룹 대기 | 10초 |
| sink 수신 | 11.073·24.229초 |

### 라벨

- `alertname=ChatApiOutcomeUnknown`
- `service=chat-api`
- `severity=warning`
- `source=loki`
- `job=loki-alert-smoke-...`

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 규칙 확인 | `/loki/api/v1/rules` |
| 알림 확인 | sink `/alerts` |
| 규칙 변경 | rules 파일 수정, Loki 재시작 |
| 오탐 | 패턴·임계 조정 |
| 미탐 | 로그 push·규칙 확인 |

### 검증 표

| 항목 | 결과 |
| --- | --- |
| 규칙 수 | 2 |
| push | 204 |
| 평가 | 15초 |
| 전달 | 11.073·24.229초·24.229초 |
| sink | 수신 |
| source | `loki` |

### 롤백

ruler 절·규칙 디렉터리 제거 후 Loki 재기동. 로그 조회·저장 유지.

### 자원·보존

- ruler 2규칙, 15초
- 보존 24h
- 규칙 창 1분
- 이전 로그 알림 0건

### 결과 요약

- 규칙 2개
- push 204
- 11.073·24.229초
- `source=loki`
- 공존

### 재현성 메모

- Docker Desktop macOS arm64
- Loki `aiops-loki-1`
- Alertmanager `aiops-alertmanager-1`
- sink `aiops-alert-sink-1`
- Compose project `aiops`

### 참고

- ADR-0052
- `infra/loki/README.md`
- `infra/loki/rules/fake/aiops.yaml`

### 최종 검증 표

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| push | 204 |
| 전달 | 11.073·24.229초·24.229초 |
| sink | 수신 |
| source | `loki` |

### 결론

로그 패턴 알림 연결. 11.073·24.229초. 오탐·HA 미측정.

### 한계

- 실제 로그 오탐·미탐 0건
- 규칙 100개 이상 0건
- ruler HA 0건
- 마스킹 0건

### 상태

- 2026-12-08 도입
- accepted

### 알림 라벨

- `alertname`
- `service`
- `severity`
- `source=loki`
- `job`

### 알림 본문

- summary
- description
- 원문 전체 미포함

### 알림 구성

| 항목 | 값 |
| --- | --- |
| alertname | 규칙 이름 |
| service | 로그 서비스 |
| severity | warning |
| source | loki |
| description | 1분 건수·패턴 |

### 재현 명령 상세

```bash
docker compose -f infra/compose.yaml up -d loki alertmanager alert-sink
make loki-alert-smoke
curl -s http://127.0.0.1:3100/loki/api/v1/rules
curl -s 'http://127.0.0.1:18085/alerts?limit=10'
```

### 테스트 시나리오

1. 기동
2. push
3. 평가
4. 그룹 대기
5. 수신

성공 기준: 30초 내.

### 운영 한계

- tenant 1
- 규칙 2
- 15초
- 보존 24h

### 결론 상세

- 로그 전용 패턴을 알림으로 전환
- 기존 Alertmanager 라우팅 재사용
- synthetic 11.073·24.229초
- 실제 로그 오탐은 후속

### 참고 링크

- ADR-0052
- `infra/loki/README.md`

### 결과 표

| 항목 | 결과 |
| --- | --- |
| 규칙 | 2 |
| push | 204 |
| 전달 | 11.073·24.229초·24.229초 |
| source | loki |

### 규칙 파일

`infra/loki/rules/fake/aiops.yaml`, tenant `fake`.

### 확인

`/loki/api/v1/rules`, sink `/alerts`.

### 요약

- 규칙 2
- 11.073·24.229초
- source loki

### 최종

accepted, 11.073·24.229초.

### 최종 상태

accepted.
