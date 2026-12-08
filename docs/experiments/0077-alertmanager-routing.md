# EXP-0077: Alertmanager 알림 라우팅·억제

- 날짜: 2026-12-08
- Phase / 작업: 알림 파이프라인 도입
- 대상: Prometheus rules, Alertmanager 0.28.1, `alert-sink`

## 원시 데이터

- `infra/prometheus/rules/target-system.yml`
- `infra/alertmanager/alertmanager.yml`
- sink `/alerts`·`/data/alerts.jsonl`
- `experiments/tools/alertmanager_smoke.py`

## 질문

- Prometheus 규칙이 문법·로드에 성공하는가
- Alertmanager가 Prometheus 알림을 수신하는가
- webhook sink가 알림을 기록하는가
- 같은 service의 critical이 warning을 억제하는가
- 실제 서비스 중단이 규칙 발화로 이어지는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d alert-sink alertmanager prometheus
docker run --rm -v "$PWD/infra/prometheus/rules:/rules:ro" \
  --entrypoint promtool prom/prometheus:v3.16.0 check rules /rules/target-system.yml
make alert-smoke
curl -s http://127.0.0.1:19090/api/v1/rules
curl -s http://127.0.0.1:19090/api/v1/alertmanagers
curl -s 'http://127.0.0.1:18085/alerts?limit=10'
```

실제 발화:

```bash
docker compose -f infra/compose.yaml stop tool-runtime
# 2분 대기 후 규칙 상태 확인
docker compose -f infra/compose.yaml start tool-runtime
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 규칙 문법 | `SUCCESS: 6 rules found` |
| 규칙 로드 | `target-system` 6개 |
| Alertmanager 연결 | `activeAlertmanagers` 1건 |
| Alertmanager health | 200 |
| sink health | 200 |
| synthetic POST | 200 |
| synthetic 수신 | 2건 (`SmokeAlertA`, `SmokeAlertB`) |
| sink 그룹 | alertname·service 단위 |
| 실제 `TargetServiceDown` | tool-runtime, firing |
| 실제 수신 | `2026-12-08T08:49:43Z` |
| 규칙 pending 시작 | `2026-12-08T08:47:33Z` |
| 발화 후 전달 | 10초 (`group_wait`) |
| 억제 | 같은 service warning 수신 0건, AM `suppressed` |
| sink 기록 | JSONL |
| `make check` | 통과 |

## 해석

- Prometheus 2분 `for` + Alertmanager 10초 `group_wait` 조합으로 실제 중단 감지·전달 확인
- critical `TargetServiceDown`이 같은 service의 warning을 억제
- sink가 webhook JSON을 원문에 가깝게 기록, 이후 자동화 입력으로 사용 가능
- 알림 전달은 지표 scrape·규칙 평가·`for`·그룹 대기 시간의 합

## 한계

- 규칙 임계값은 초기 가정, 정상 부하 기준선으로 재조정 필요
- 알림 중복률·피로·MTTD 개선 미측정
- sink 재시도·dead letter 0건
- Alertmanager HA·cluster 0건
- resolved 전달 시간 미측정
- silence·mute timing 운영 정책 0건
- Slack·SMS 등 외부 채널 0건

### 발화 상세

- `tool-runtime` 중단 시점에 `up{job="tool-runtime"}` 0 확인
- 2분 `for` 이후 규칙 `firing`
- Alertmanager 그룹 대기 10초 후 sink 수신
- 억제 대상 warning은 Alertmanager 상태 `suppressed`, sink 0건
- sink 기록은 `/data/alerts.jsonl`

### 운영 절차

- 규칙 변경은 promtool 검사 후 Prometheus 재시작
- Alertmanager 설정 변경은 재시작 필요
- sink는 재시작해도 JSONL 유지
- silence는 종료 시각을 지정

### 라우팅 정책

- critical·warning 모두 sink 수신
- `group_by` alertname·service
- `group_wait` 10초, `repeat_interval` 1시간
- `send_resolved=true`
- 임계값은 초기 감지선, 정상 부하 후 재조정

### 보안

- 로컬 127.0.0.1 바인딩
- 인증·서명 0건
- 알림 본문 외부 노출 금지

### 결과 해석

- 규칙·라우팅·수신·억제가 모두 실제 프로세스에서 동작
- 감지 시간은 `for` 2분 + 그룹 대기 10초가 지배
- sink는 이후 자동 분석 입력으로 확장 가능
- 임계값·중복률은 후속 측정

### 알림 이름

- `Target*`, `DbPool*`, `LlmInference*` 접두사
- `service` 라벨로 대상 구분

### 데이터 형식

- 한 줄 1알림
- `received_at`·`status`·`labels`·`annotations` 유지
- `labels.alertname`·`labels.service`로 집계

### 검증 표

| 검증 | 결과 |
| --- | --- |
| promtool | 6 rules SUCCESS |
| 규칙 로드 | 6 |
| AM 연결 | 1 |
| synthetic | 2건 |
| real firing | tool-runtime |
| 억제 | warning 0건 |
| sink | JSONL |
| make check | 통과 |

### 후속 작업

- 부하 기준 임계값 조정
- 중복률·MTTD
- sink 재시도
- 외부 채널

### 결론

라우팅·수신·억제가 실제 동작했다.
