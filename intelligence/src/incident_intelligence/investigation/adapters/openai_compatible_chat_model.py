"""LLM 어댑터: llm-provider(OpenAI 호환 `POST /v1/chat/completions`) 직접 호출.

- 표준 라이브러리 urllib (LLM SDK 미도입: AGENTS.md R2 `llm-sdk` 게이트, 새 의존성 0건)
- 결정성: temperature 0 + seed 명시 (llm-provider 기본값 주입에 의존하지 않음)
- json_mode: `response_format = {"type": "json_object"}` 요청 (Ollama OpenAI 호환 지원, llm-provider 원문 전달).
  형식 보장 아님 → 스키마 검증은 Planner가 수행
- 토큰 = 응답 `usage.total_tokens` (부재 시 prompt + completion)
- 실패(연결·timeout·HTTP 오류·응답 형식 오류) → LanguageModelUnavailableError
"""

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from incident_intelligence.investigation.application.ports import Completion, LanguageModelUnavailableError

# 분석 시스템 LLM = 호스트 Ollama 직접 호출. 대상 시스템 llm-provider(장애 주입 대상, 상류 timeout 9 s) 경유 금지:
# 실측 p4live에서 llm-provider 경유 시 안전장치 모드 18건 중 13건 llm_unavailable(504)
DEFAULT_BASE_URL = "http://127.0.0.1:11435/v1"
DEFAULT_MODEL = "qwen2.5:3b"
DEFAULT_SEED = 42
DEFAULT_TIMEOUT_SECONDS = 120.0
# 응답 상한: 실측 p4live2에서 600은 근거 되풀이 출력 중 절단(a0 실패 다수) → 1200 + 프롬프트 "근거 반복 금지"
DEFAULT_MAX_TOKENS = 1200

Opener = Callable[..., Any]


class OpenAiCompatibleChatModel:
    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        seed: int = DEFAULT_SEED,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        json_mode: bool = True,
        opener: Opener = urllib.request.urlopen,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._seed = seed
        self._timeout = timeout_seconds
        self._max_tokens = max_tokens
        self._json_mode = json_mode
        self._open = opener

    @property
    def name(self) -> str:
        return self._model

    def complete(self, messages: Sequence[Mapping[str, str]]) -> Completion:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [dict(message) for message in messages],
            "temperature": 0,
            "seed": self._seed,
            "max_tokens": self._max_tokens,
            "stream": False,
        }
        if self._json_mode:
            body["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(
            self._url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self._open(request, timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise LanguageModelUnavailableError(f"HTTP {error.code} from {self._url}") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise LanguageModelUnavailableError(f"{type(error).__name__}: {error}") from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise LanguageModelUnavailableError("response is not JSON") from error
        try:
            content = payload["choices"][0]["message"]["content"]
            usage = payload.get("usage") or {}
        except (KeyError, IndexError, TypeError) as error:
            raise LanguageModelUnavailableError("response has no choices[0].message.content") from error
        if not isinstance(content, str):
            raise LanguageModelUnavailableError("message content is not text")
        tokens = usage.get("total_tokens")
        if not isinstance(tokens, int):
            tokens = int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
        return Completion(content, tokens)
