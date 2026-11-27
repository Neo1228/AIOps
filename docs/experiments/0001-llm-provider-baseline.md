# EXP-0001: llm-provider 기준 지연과 출력 일치율

- 날짜: 2026-11-27
- Phase / 작업: P0-03
- 코드 버전: `b20f39f` + `experiments/benchmarks/llm_provider_baseline.py`
- 관련 ADR: ADR-0003

## 질문

- 호스트 Ollama 소형 모델의 응답 지연이 장애 실험 반복에 충분한 수준인지 여부
- temperature 0 + 고정 seed 조건의 출력 재현 여부 (일반 응답, 툴 호출 응답)

## 조건

| 항목 | 값 |
| --- | --- |
| 경로 | 측정 스크립트 → llm-provider(호스트 프로세스, 127.0.0.1:8090) → Ollama 0.40.18 (127.0.0.1:11434) |
| 모델 | `aiops-chat-small` = `qwen2.5:1.5b`(digest `65ec06548149`), `aiops-chat-large` = `qwen2.5:3b`(digest `357c53fb659c`) |
| 요청 | `plain`: 한 문장 답변 요청, `tool`: `calculator` 툴 정의 포함 산술 요청 |
| 반복 | 조합별 10회, 워밍업 1회 제외, 순차 실행 |
| 결정성 설정 | llm-provider 기본값 temperature 0, seed 42 |
| 환경 | Apple M3 Pro, 메모리 18 GiB, macOS |

## 결과

run_id `r-20261127-fec3`

| 모델 | 요청 | p50 (ms) | p95 (ms) | 출력 일치율 |
| --- | --- | --- | --- | --- |
| aiops-chat-small | plain | 303.8 | 332.5 | 1.0 |
| aiops-chat-small | tool | 403.1 | 472.7 | 1.0 |
| aiops-chat-large | plain | 464.5 | 525.8 | 1.0 |
| aiops-chat-large | tool | 651.0 | 763.3 | 1.0 |

장애 주입 확인 (같은 날 수동 실행): `latency_ms=2000, ttl_seconds=5` 주입 중 응답 2.58초, TTL 경과 후 주입 해제 확인, 응답 0.16초.

## 판정 기준

| 항목 | 기준 | 근거 |
| --- | --- | --- |
| 지연 | p95 < llm-gateway read timeout(10초)의 1/5 = 2,000 ms | 장애 주입 지연(수 초)과 정상 지연의 분리 여유 |
| 출력 재현 | 같은 입력 10회 출력 일치율 1.0 | 실험 반복성 |
| 툴 호출 | 고정 프롬프트 3종 전체 성공률 0.9 이상이면 에이전트 정답 품질 실험에 사용 가능 | 정답 품질은 장애 실험(S03·S06)의 측정 대상 제외. 0.9 미만이면 품질 실험 전 상위 단계(큰 모델·호스팅 API) 검토 |

## 해석

- 두 모델 모두 p95 1초 미만, 지연 기준(2,000 ms) 충족
- 출력 일치율 1.0: 같은 입력의 응답 내용과 툴 호출(함수 이름, 인자) 재현 확인
- 툴 호출 `id`는 요청마다 Ollama가 새로 발급. 출력 비교에서 제외 (첫 실행 `r-20261127-1d28`은 `id` 포함 비교로 일치율 0.1, 측정 기준 오류)
- S06 지연 주입(수 초 단위)이 정상 지연(수백 ms)과 명확히 구분되는 조건 확보

## 2차 측정: 툴 호출 성공률 (모델 별칭 변경 후)

run_id `r-20261127-f7a7`, Compose llm-provider(:8090) 경유, 조합별 10회. 성공 = `calculator` 호출 + 인자 계산값 = 기대값

| 모델 | 요청 | p50 (ms) | p95 (ms) | 출력 일치율 | 툴 호출 성공률 |
| --- | --- | --- | --- | --- | --- |
| aiops-chat-small | plain | 236.9 | 258.4 | 1.0 | 미해당 |
| aiops-chat-small | tool (`1234 * 5678`) | 307.6 | 348.3 | 1.0 | 1.0 |
| aiops-chat-small | tool-sum (`(100 + 250) / 5`) | 327.4 | 388.0 | 1.0 | 0.0 |
| aiops-chat-small | tool-implicit (`17 times 23`) | 257.1 | 275.8 | 1.0 | 1.0 |
| aiops-chat-large | plain | 377.9 | 500.4 | 1.0 | 미해당 |
| aiops-chat-large | tool | 493.9 | 573.7 | 1.0 | 0.0 |
| aiops-chat-large | tool-sum | 542.0 | 551.3 | 1.0 | 1.0 |
| aiops-chat-large | tool-implicit | 520.9 | 543.9 | 1.0 | 1.0 |

- 실패 원인은 시스템이 아닌 모델 인자 생성 오류: small은 괄호 누락(`100 + 250 / 5`), large는 자릿수 누락(`1234 * 678`)
- 출력 일치율 1.0이라 같은 오답이 매번 재현. 전체 성공률 small 0.67, large 0.67 (기준 0.9 미달)
- 결론: 장애 실험(상태 코드·지연·지표 관측)에는 현재 모델 유지. 에이전트 정답 품질을 지표로 쓰는 실험 전에는 상위 단계 검토 필요 (ADR-0003 남은 한계)

## 한계와 위협 요인

- 반복 10회, 단일 클라이언트 순차 요청. 동시 요청 시 지연 분포 미측정
- 짧은 프롬프트 2종 한정. 긴 대화·다단계 툴 루프 미측정
- llm-provider를 컨테이너가 아닌 호스트 프로세스로 실행. Compose 경로(`host.docker.internal`)의 추가 지연 미측정
- 하드웨어·Ollama 버전 변경 시 출력 재현 미보장
- 호스트 메모리 사용량 미측정

## 원시 데이터

- `experiments/runs/r-20261127-fec3/llm-provider-baseline.jsonl` (요청별 지연, usage, 출력)
- `experiments/runs/r-20261127-fec3/summary.json`
- 2차 측정: `experiments/runs/r-20261127-f7a7/llm-provider-baseline.jsonl`, `summary.json`
- 측정 기준 오류 실행: `experiments/runs/r-20261127-1d28/`

## 재현 명령

모든 명령은 저장소 루트에서 실행.

```bash
make llm-up                                   # 호스트 Ollama 기동 (ADR-0003)
ollama pull qwen2.5:1.5b && ollama pull qwen2.5:3b
LLM_PROVIDER_UPSTREAM_BASE_URL=http://127.0.0.1:11434/v1 \
  uv run --locked --project target-system/external/llm-provider \
  uvicorn llm_provider.app:app --port 8090 &  # llm-provider 기동
python3 experiments/benchmarks/llm_provider_baseline.py --repeat 10
# 2차 측정(Compose llm-provider 사용 시): make up 후 위 llm-provider 기동 단계 생략
kill %1                                       # llm-provider 종료
make llm-down                                 # 호스트 Ollama 종료
```
