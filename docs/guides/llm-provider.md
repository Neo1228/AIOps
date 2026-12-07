# LLM 제공자 설정

`llm-provider`는 OpenAI Chat Completions 호환 API 앞단 프록시다. 모델 별칭을 제공자별 실제 모델로 바꾸고, 장애 주입(지연·오류·응답 유실)을 그대로 유지한다.

## 단일 제공자 (기본)

- `LLM_PROVIDERS`를 비우면 `LLM_PROVIDER_UPSTREAM_BASE_URL`·`LLM_PROVIDER_MODEL_MAP`으로 Ollama 하나 사용.
- 기존 환경 호환.

## 다중 제공자

```dotenv
LLM_PROVIDERS=ollama,openai
LLM_PROVIDER_DEFAULT=openai
LLM_PROVIDER_OLLAMA_BASE_URL=http://host.docker.internal:11435/v1
LLM_PROVIDER_OLLAMA_MODEL_MAP=aiops-chat-small=qwen2.5:1.5b,aiops-chat-large=qwen2.5:3b
LLM_PROVIDER_OPENAI_BASE_URL=https://api.openai.com/v1
LLM_PROVIDER_OPENAI_API_KEY=sk-...
LLM_PROVIDER_OPENAI_MODEL_MAP=aiops-chat-small=gpt-4o-mini,aiops-chat-large=gpt-4o
```

| 규칙 | 내용 |
| --- | --- |
| 별칭 해석 | 기본 제공자 → 나머지 제공자 선언 순서. 같은 별칭이 여러 제공자에 있으면 기본 제공자 우선 |
| 인증 | `LLM_PROVIDER_<NAME>_API_KEY`가 있으면 `Authorization: Bearer` 헤더 |
| 시간 상한 | `LLM_PROVIDER_<NAME>_TIMEOUT_SECONDS`. llm-gateway read timeout보다 작게 |
| 모델 목록 | `/v1/models`는 제공자 전체 별칭 합집합 |
| 상태 | `/health/upstream`은 제공자마다 모델 존재 확인. 다중이면 `provider:model`로 표시 |

## OpenAI 이관 절차

1. `.env`에 `LLM_PROVIDERS=openai`, `LLM_PROVIDER_DEFAULT=openai`, 키·모델 맵 설정
2. `make up` 후 `/v1/models`, `/health/upstream` 확인
3. `make llm-up` 없이 동작. 장애 주입 API는 동일
4. 실험 전 `make exp-preflight`

키는 `.env`에만 두고 커밋하지 않는다. `.env.example`에는 빈 값만 둔다.

## 실험 모드

- 장애 시험은 폴백을 끈다: `LLM_PROVIDER_FALLBACKS=` (빈 값). 폴백이 켜져 있으면 외부 제공자 장애가 로컬 응답으로 가려져 장애 관측 오염.
- `make exp-preflight`는 폴백이 켜져 있으면 `WARN fallback active` 출력.
- 폴백 지연·오류율 측정은 별도 시험으로 분리.

## 상한 정합

- OpenAI 응답 10초 초과 시 llm-gateway 제공자 상한(`/aiops/target/llm-gateway/llm-provider-read-timeout`)과 agent-orchestrator의 llm-gateway 상한 동시 상향. 둘은 5초 주기 SSM 재조회(ADR-0020).
- 제공자별 실패 시 자동 대체(failover) 미지원. 별칭마다 제공자를 고정하고, 장애 주입·실험 조건 유지 목적.
