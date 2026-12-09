# EXP-0092: 에이전트 단계 한도 도달 시 최종 응답 생성

- 날짜: 2026-12-09
- 작업: ADR-0068
- 환경: 로컬 Docker Compose `aiops`, chat-api 8080 → agent-orchestrator → llm-gateway(OpenAI), 호스트 Ollama OFF
- 변경 대상: `agent-orchestrator`·`chat-api` 재빌드 후 재기동 (V20 적용)

## 질문

- 한도 도달 Run이 모인 툴 결과로 사용자 응답을 만드는가
- 쿼터 capture에 최종 호출 토큰이 포함되는가
- 툴 결과가 없는 한도 도달은 이전 동작을 유지하는가
- 개정 프롬프트(V20)가 이전 실패 요청의 스텝 소진을 줄이는가

## 조건

| 항목 | 값 |
| --- | --- |
| 프롬프트 | `현재 PostgreSQL 연결 수와 HTTP p95 지표를 infra_metrics preset으로 조회하고, 증거 사진과 Grafana trace 링크까지 포함해 설명해줘.` |
| 에이전트 | `assistant-basic` (`00000000-0000-4000-8000-000000000101`), `assistant-step-limited` (`...0103`, 프롬프트 `12 곱하기 7은 얼마인가요? calculator 도구를 사용해 주세요.`) |
| 워크스페이스 | `00000000-0000-4000-8000-000000000001` |
| 호출 경로 | `POST /v1/conversations`, `POST /v1/conversations/{id}/messages` (대화마다 새로 생성) |
| 한도 조작 | `basic-max6`·`basic-max3` 구성은 로컬 orchestrator DB `agent_definition.max_steps`를 임시 UPDATE 후 측정, 종료 후 10 복원 확인 |
| 반복 | 구성마다 N=5 |

## 결과

### 변경 전 (orchestrator DB 기존 Run)

| Run | 스텝 | 결과 | 사용자 응답 |
| --- | --- | --- | --- |
| `d40c10d2-8532-4ed8-a46d-497df6132b80` | MODEL_CALL, `infra_metrics`×2, MODEL_CALL, `latest_evidence`×2 | INCOMPLETE `MAX_STEPS_EXCEEDED` | 0건 (오류 문구) |
| `d655c475-da8c-4009-9e1d-61294cbaa4f8` | MODEL_CALL, `infra_metrics`×5 | INCOMPLETE `MAX_STEPS_EXCEEDED` | 0건 (오류 문구) |

원시: `docs/evidence/2026-12-09/step-limit/baseline-before-change.json`

### 변경 후

| 구성 | N | HTTP 201 | Run 상태 | 스텝 | 사용자 응답 | 안내 문구 | 지연 중앙값 | 입력·출력 토큰 평균 | 원시 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `assistant-basic` 한도 10 | 5 | 5 | COMPLETED 5 | 5 (M,T,T,T,M) | 5/5 | 0 | 6.277초 | 4183 / 335.6 | `basic-max10.json` |
| `assistant-basic` 한도 6 | 5 | 4 | COMPLETED 4, 1건 Run FAILED(`UPSTREAM_TIMEOUT`) | 5 (4건) | 4/5 | 0 | 9.491초 (504 포함 5건 기준) | 4180 / 338 (4건) | `basic-max6.json` |
| `assistant-basic` 한도 3 (강제 도달) | 5 | 5 | INCOMPLETE `MAX_STEPS_EXCEEDED` 5 | 4 (M,T,T,M) | 5/5, 메시지 COMPLETED | 5/5 | 4.107초 | 2875 / 209.4 | `basic-max3.json` |
| `assistant-step-limited` 한도 1 | 5 | 5 | INCOMPLETE `MAX_STEPS_EXCEEDED` 5 | 1 (M) | 0/5, 메시지 FAILED `AGENT_RUN_INCOMPLETE` | 0 | 1.848초 | 155 / 17 | `step-limited-max1.json` |

- M = MODEL_CALL, T = TOOL_CALL. `basic-max3` 4번째 스텝이 한도 초과 최종 MODEL_CALL (입력 1054, 출력 140 토큰, Run `b33a5533-6ad2-42dd-bd11-cf83467b0ebf`)
- `basic-max3` 응답 예: PostgreSQL 연결 수·HTTP p95 값 서술 후 `증거 사진과 Grafana trace 링크는 포함되지 않았습니다.` + 본문 끝 `※ 단계 한도로 일부 항목은 조회하지 못했습니다. 남은 항목은 다시 요청해 주세요.`
- 쿼터: 해당 Run 예약 4000 토큰 중 `used_tokens` 3078 = 1821+63+1054+140 (CAPTURED), 다른 Run `67b1eb14-...` 3087 (원시 `quota-capture-max3.txt`)
- `step-limited-max1`: 첫 MODEL_CALL이 툴 호출만 요청, 툴 결과 없음 → 추가 호출 0건, 이전 오류 유지
- `basic-max6` 2번째 요청 504: Run `0ca11523-7c2e-46b8-97da-109cc8176915`, 스텝 0건, orchestrator 로그에 `server.service.name=usage-service failure=TIMED_OUT` (쿼터 예약 단계). 단계 한도와 무관한 일시 장애로 보이나 원인 미조사

## 해석

- 한도에 도달해도 툴 결과가 있으면 응답 5/5 확보, 변경 전 베이스라인 0/2
- 최종 호출 토큰이 capture에 포함 (보상 규칙 유지)
- 툴 결과가 없으면 추가 호출 없이 이전 동작
- 개정 프롬프트(독립 호출 묶음) 구성에서는 한도 6에서도 5스텝 완료 (베이스라인 6스텝 소진과 대비). 한도 10 상향과 프롬프트 개정의 개별 기여는 미측정 (분리 실험 미실시)
- 베이스라인 Run과 변경 후 구성은 프롬프트·한도가 다르므로 같은 조건 비교가 아님

## 한계

- 최종 호출 실패·빈 응답 경로의 실제 스택 측정 미실시 (단위 테스트 `AgentRunSagaTests`로만 검증)
- 최종 호출 단독 지연은 미측정 (Run 전체 지연만 기록)
- 응답 정확도·사실 일치 자동 평가 미실시
- 모델 출력 비결정: N=5, 입력 토큰은 구성 내 동일

## 원시 데이터

- `docs/evidence/2026-12-09/step-limit/baseline-before-change.json`
- `docs/evidence/2026-12-09/step-limit/basic-max10.json`
- `docs/evidence/2026-12-09/step-limit/basic-max6.json`
- `docs/evidence/2026-12-09/step-limit/basic-max3.json`
- `docs/evidence/2026-12-09/step-limit/step-limited-max1.json`
- `docs/evidence/2026-12-09/step-limit/quota-capture-max3.txt`
- 수집기: `docs/evidence/2026-12-09/step-limit/probe.py`

## 재현 명령

```bash
D=docs/evidence/2026-12-09/step-limit; B=00000000-0000-4000-8000-000000000101
O="docker exec aiops-postgres-1 psql -U orchestrator -d orchestrator -At -c"
python3 $D/probe.py --agent-id $B --label basic-max10 --runs 5 --out /tmp/step-limit
$O "UPDATE agent_definition SET max_steps=3 WHERE agent_id='$B'"   # 강제 도달 구성
python3 $D/probe.py --agent-id $B --label basic-max3 --runs 5 --out /tmp/step-limit
$O "UPDATE agent_definition SET max_steps=10 WHERE agent_id='$B'"  # 복원
python3 $D/probe.py --agent-id 00000000-0000-4000-8000-000000000103 --label step-limited-max1 --runs 5 --out /tmp/step-limit \
  --prompt '12 곱하기 7은 얼마인가요? calculator 도구를 사용해 주세요.'
docker exec aiops-postgres-1 psql -U usage -d usage -At -c "select run_id,status,reserved_tokens,used_tokens from quota_reservation where run_id='<run_id>'"
cd target-system && ./gradlew :services:agent-orchestrator:test :services:chat-api:test --console=plain -q
```

## 추가 조사: 쿼터 예약 timeout 1건

- Run `0ca11523-7c2e-46b8-97da-109cc8176915`: 생성 04:46:49, 예약 레코드 생성 04:46:53.057, 호출 측 read timeout 2초 초과
- 같은 시간대 usage-service 재빌드·재시작이 겹침(가설). 당시 로그는 재시작으로 소실, 원인 미확정
- 이후 반복 측정 재발 0건
