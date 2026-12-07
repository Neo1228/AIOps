# EXP-0036: OpenAI 기본·로컬 폴백 실동작과 동시성

- 날짜: 2026-12-07
- 관련: ADR-0022, 이슈 #191·#193
- 도구: `experiments/tools/provider_benchmark.py`

## 질문

- OpenAI 제공자 실패 시 로컬 Ollama로 실제 폴백하고, 제공자 식별이 응답에 드러나는가
- 동시 2·4·8 요청에서 OpenAI 경로의 지연·처리율·형식 준수가 유지되는가

## 조건

| 항목 | 값 |
| --- | --- |
| 모델 | `aiops-chat-small` → OpenAI `gpt-4o-mini`, 폴백 로컬 `qwen2.5:1.5b` |
| 폴백 | `LLM_PROVIDER_FALLBACKS=ollama` |
| 폴백 유도 | OpenAI base URL을 `http://127.0.0.1:9/v1`로 임시 변경 후 재기동 |
| 동시성 | 2·4·8, 프롬프트 8개 × 3회 = 24건 |
| 온도 | 0, max_tokens 128 |

## 결과

### 폴백

| 요청 | 지연 | `X-Provider` |
| --- | --- | --- |
| 기본 1 | 0.908초 | openai |
| 기본 2 | 0.861초 | openai |
| 기본 3 | 0.943초 | openai |
| 폴백 1(콜드) | 1.384초 | ollama |
| 폴백 2 | 0.060초 | ollama |
| 폴백 3 | 0.040초 | ollama |

- OpenAI 연결 실패 → 로컬 응답 성공. 첫 폴백은 연결 실패 대기 + 로컬 콜드스타트로 1.38초, 이후 0.04~0.06초.
- 원복 후 `/health/upstream`은 `default_provider=openai`, `fallbacks=["ollama"]`, 상태 UP.

### 동시성

| 동시성 | 요청 | 오류 | 형식 통과 | 완료 시간 | RPS | p50 | p95 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | 24 | 0 | 24/24 | 10.37초 | 2.31 | 846.3ms | 1,153.5ms |
| 4 | 24 | 0 | 24/24 | 5.95초 | 4.03 | 814.7ms | 1,389.2ms |
| 8 | 24 | 0 | 24/24 | 3.48초 | 6.90 | 800.1ms | 1,248.0ms |

- 동시성 증가에도 p50 0.80~0.85초 유지, p95 1.15~1.39초. 오류 0.
- 8 동시성에서 RPS 6.9. OpenAI 응답 시간이 병목이며 형식 준수는 유지.

## 해석

- 폴백은 실제로 동작하며 `X-Provider`·접근 로그 `provider`로 어느 제공자가 응답했는지 식별 가능.
- 폴백 첫 요청은 실패 감지·로컬 콜드스타트로 1.3초대. 워밍된 로컬이 OpenAI보다 우세.
- 동시 8까지 오류 없이 처리. 대규모 처리량 목표는 별도 부하 시험 필요.

## 한계와 위협 요인

- 폴백 강제는 OpenAI 주소 변경으로 생성. 실제 OpenAI 5xx·과금 한도 장애와 차이 가능.
- 폴백 3회, 동시성 각 24건. 표본 작은 편.
- 이전 4·8 동시성 시도는 Colima VM 중단으로 무효. 이번 재측정은 같은 조건에서 오류 0.
- 로컬 모델 워밍 상태·호스트 자원에 따라 폴백 지연 변동.

## 원시 데이터

- `experiments/runs/provider-openai-c2.json`
- `experiments/runs/provider-openai-c4b.json`
- `experiments/runs/provider-openai-c8b.json`
- `experiments/runs/provider-fallback-live/{primary,fallback}-response.json`, `*-headers.txt`
- 이전 무효: `experiments/runs/provider-openai-c4.json`, `c8.json`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
python3 experiments/tools/provider_benchmark.py --model aiops-chat-small --runs 3 \
  --concurrency 8 --out experiments/runs/provider-openai-c8b.json
# 폴백: LLM_PROVIDER_OPENAI_BASE_URL=http://127.0.0.1:9/v1 로 재기동 후
curl -s -D - -X POST http://127.0.0.1:8090/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"aiops-chat-small","messages":[{"role":"user","content":"Say OK"}],"max_tokens":4}'
```
