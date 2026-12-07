# EXP-0035: LLM 제공자 비교 — OpenAI와 로컬 모델

- 날짜: 2026-12-07
- 관련: ADR-0021, 이슈 #187
- 도구: `experiments/tools/provider_benchmark.py`

## 질문

- 같은 별칭 경로에서 OpenAI와 로컬 Ollama 모델의 지연·토큰·형식 준수율 차이는 얼마인가
- 작은 모델과 큰 모델에서 차이가 유지되는가

## 방법

- `llm-provider` OpenAI 호환 경로(`POST /v1/chat/completions`)에 고정 프롬프트 8개를 반복
- temperature 0, max_tokens 128, 순차 실행(동시성 1)
- 각 응답을 결정적 검사로 채점: 정확 단어, JSON 일치, 산술, 한국어 단어, 항목 수, 감정 라벨, 숫자만, 1~20 세기
- 작은 모델 5회 반복(프롬프트당), 큰 모델 3회 반복
- 원시 데이터: `experiments/runs/provider-*.json`

## 결과

| 모델 | 요청 | 형식 통과 | p50 | p95 | 총 토큰 |
| --- | --- | --- | --- | --- | --- |
| OpenAI small(`gpt-4o-mini`) | 40 | 40/40 (1.000) | 907.5 ms | 1,733.0 ms | 1,215 |
| 로컬 small(`qwen2.5:1.5b`) | 40 | 35/40 (0.875) | 107.7 ms | 763.9 ms | 2,280 |
| OpenAI large(`gpt-4o`) | 24 | 24/24 (1.000) | 674.7 ms | 789.9 ms | 729 |
| 로컬 large(`qwen2.5:3b`) | 24 | 24/24 (1.000) | 130.0 ms | 1,008.7 ms | 1,344 |

- 로컬 small의 실패 5건은 모두 `sentiment-label`: 입력 문장을 그대로 반복하고 라벨 출력 0건.
- 로컬 모델은 p50이 빠르지만 p95 변동 큼(콜드스타트·큐 영향). OpenAI는 네트워크 왕복으로 p50 큰 편, 변동 작은 편.
- 같은 응답 과제에서 로컬 모델의 토큰 사용량 우세(장황한 출력·토크나이저 차이). 비용 비교는 단가 가정이 필요해 이 보고서에서 제외.

## 해석

- 형식 준수 과제에서 OpenAI small이 로컬 small보다 우세(1.000 vs 0.875). 로컬 large는 1.000으로 보완.
- 지연은 로컬이 우세하지만 p95 꼬리와 모델 크기에 따라 역전 가능. 처리량 목표에는 p95와 동시성 조건 필요.
- 품질·지연 트레이드오프가 모델 크기와 과제에 따라 달라, 단일 모델로 고정하지 않고 별칭 라우팅 유지 근거.

## 한계와 위협 요인

- 프롬프트 8개·반복 3~5회. 과제 다양성 부족, 통계적 유의성 미검정.
- 형식 준수만 측정. 추론 품질·사실성·도구 호출 품질 미측정.
- 동시성 1. 부하 조건의 지연·오류율 미측정.
- 로컬 모델은 호스트 CPU/메모리 상태에 민감. OpenAI는 네트워크·과금 상태에 의존.
- 비용은 토큰 수만 기록. 단가·환율 가정 0건.

## 원시 데이터

- `experiments/runs/provider-openai-small.json`
- `experiments/runs/provider-local-small.json`
- `experiments/runs/provider-openai-large.json`
- `experiments/runs/provider-local-large.json`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
python3 experiments/tools/provider_benchmark.py --model aiops-chat-small --runs 5 \
  --out experiments/runs/provider-openai-small.json
python3 experiments/tools/provider_benchmark.py --model aiops-local-small --runs 5 \
  --out experiments/runs/provider-local-small.json
```
