# alert-sink

Alertmanager webhook 수신기. 근거: ADR-0048.

## 역할

- Alertmanager `webhook_configs` 수신
- 알림 JSON을 `/data/alerts.jsonl`에 append
- 최근 알림을 HTTP로 조회
- 로컬 알림 전달 검증용 실제 프로세스

## API

| 메서드 | 경로 | 응답 |
| --- | --- | --- |
| POST | `/alerts` | 202, 수신 건수 |
| GET | `/alerts?limit=50` | 최근 알림 |
| GET | `/healthz` | 200 |

## 실행

```bash
docker compose -f infra/compose.yaml up -d alert-sink alertmanager
curl -s http://127.0.0.1:18085/healthz
curl -s 'http://127.0.0.1:18085/alerts?limit=5'
```

## 저장

- 경로: `/data/alerts.jsonl`
- 볼륨: `alert-sink-data`
- 형식: 한 줄 1알림, `received_at`·`status`·`labels`·`annotations`·`startsAt`·`endsAt`
- 메모리 최근 200건, 파일은 append

## 한계

- 인증 0건
- 재시도·dead letter 0건
- 파일 회전 0건
- 알림 중복 제거 0건
- 단일 인스턴스

## 보안·운영

- 로컬 127.0.0.1:18085 바인딩
- 인증·서명 0건
- 알림 본문의 사용자 정보·프롬프트 포함 가능성 → 외부 노출 금지
- JSONL 접근 권한 제한 필요
- 장기 보관은 별도 로그 파이프라인 사용

## 결과 해석

- webhook JSON을 손실 없이 기록
- 이후 자동 분석·알림 집계의 입력
- 인증·회전·재시도는 후속

## 데이터 형식

```json
{"received_at":"...","status":"firing","labels":{"alertname":"TargetServiceDown","service":"tool-runtime"},"annotations":{"summary":"..."},"startsAt":"...","endsAt":"...","generatorURL":"..."}
```

한 줄 1알림. `labels`·`annotations`는 Alertmanager webhook 원문을 유지한다.

## 검증 표

| 검증 | 결과 |
| --- | --- |
| health | 200 |
| POST | 202 |
| GET | JSON |
| JSONL | 1줄 이상 |
| 단위 테스트 | 3건 |

## 결론

webhook 수신·기록 검증 완료.
