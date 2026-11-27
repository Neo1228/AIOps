# EXP-0002: S01 정상 입력 오류의 정책 거절 분리

- 날짜: 2026-11-27
- Phase / 작업: P0-14 (이슈 #10)
- 코드 버전: `76b5537` (main)
- 관련 ADR: ADR-0009 (chat-api 메시지 전송), ADR-0008 (agent-orchestrator)

## 질문

- 클라이언트 입력 오류가 4xx 정책 거절로만 기록되고 시스템 장애 지표(5xx, 커넥션 timeout)를 바꾸지 않는지 여부
- 장애 분석 시스템이 S01을 "분석 불필요"로 분류할 근거가 관측 데이터에 남는지 여부

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | S01 (`evaluation/scenarios/S01-invalid-input.toml`) |
| 메커니즘 | `request.invalid-payload`, 무효 입력 비율 0.5 (빈 내용, 공백, 길이 초과, 없는 에이전트) |
| 부하 | 1 RPS, 시드 42, 관측 창 10초 |
| 단계 | 단계당 20초 (`PHASE_SECONDS=20`), 총 100초 |
| 반복 | 1회 |
| 환경 | Apple M3 Pro, Docker Desktop, Compose 전 서비스, 호스트 Ollama (`qwen2.5:1.5b`) |

## 결과

run_id `r-20261127-4e92`. 창별 응답 (단계 대응은 정답 파일 기준)

| 창 | 단계 | 201 | 400 `INVALID_MESSAGE` | 404 `AGENT_NOT_FOUND` | 5xx |
| --- | --- | --- | --- | --- | --- |
| w1~w2 | baseline | 20 | 0 | 0 | 0 |
| w3~w4 | inject | 9 | 9 | 2 | 0 |
| w5~w6 | hold | 11 | 8 | 1 | 0 |
| w7~w8 | remove | 20 | 0 | 0 | 0 |
| w9~w10 | recover | 20 | 0 | 0 | 0 |

서비스별 지표 변화 (첫 스냅샷 `b0` → 마지막 `b10`)

| 서비스 | 4xx | 5xx | Hikari timeout |
| --- | --- | --- | --- |
| chat-api | 0 → 20 | 0 → 0 | 0 → 0 |
| agent-orchestrator | 0 → 3 | 0 → 0 | 0 → 0 |
| usage-service | 0 → 0 | 0 → 0 | 0 → 0 |
| llm-gateway | 0 → 0 | 0 → 0 | 0 → 0 |
| tool-runtime | 0 → 0 | 0 → 0 | 0 → 0 |

## 해석

- 무효 입력 20건 전부 4xx 정책 거절, 시스템 장애 지표(5xx, Hikari timeout) 변화 0건
- 내용 오류(빈 내용·공백·길이 초과)는 chat-api에서 거절, 하위 호출 0건 (usage·llm-gateway·tool-runtime 4xx 0건)
- 없는 에이전트는 chat-api가 orchestrator까지 전달한 뒤 404 전달 (orchestrator 4xx 3건과 chat-api 404 3건 일치, ADR-0009 전달 범위)
- 정상 요청은 무효 입력과 섞여도 201 유지: 정책 거절의 정상 처리 영향 0건
- 관측 데이터의 `error_code` 분포(`INVALID_MESSAGE`, `AGENT_NOT_FOUND`, category `POLICY_REJECTION`)만으로 "시스템 장애 아님" 판정 근거 확보

## 한계와 위협 요인

- 1회 실행, 단계 20초. 비율·길이 조합별 반복 미실시
- 없는 에이전트 요청이 orchestrator까지 전달되는 구조: 에이전트 존재 확인을 chat-api에서 하지 않아 하위 4xx가 함께 증가. 분석 시 "하위 4xx = 하위 장애"로 오판할 위험
- 관측 환경(P0-11) 이전 실행이라 trace 근거 부재

## 원시 데이터

- `experiments/runs/r-20261127-4e92/load.jsonl` (요청 100건)
- `experiments/runs/r-20261127-4e92/metrics/` (서비스 5개 × 스냅샷 11회)
- `experiments/runs/r-20261127-4e92/logs/`
- 정답: `evaluation/ground-truth/r-20261127-4e92.json`

## 재현 명령

```bash
make up
make llm-up
make exp-run SCENARIO=evaluation/scenarios/S01-invalid-input.toml PHASE_SECONDS=20 RPS=1
make llm-down
```
