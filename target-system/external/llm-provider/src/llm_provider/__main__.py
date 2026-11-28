"""서버 실행: `python -m llm_provider`.

- 모든 로그 JSON 한 줄 (uvicorn 시작·오류 로그 포함), uvicorn 평문 접근 로그 비활성
- 환경 변수: `LLM_PROVIDER_HOST`(기본 0.0.0.0), `LLM_PROVIDER_PORT`(기본 8090),
  `LLM_PROVIDER_LOG_LEVEL`(기본 INFO)
"""

from __future__ import annotations

import os

import uvicorn

from llm_provider.structured_logging import log_config


def main() -> None:
    level = os.environ.get("LLM_PROVIDER_LOG_LEVEL", "INFO").upper()
    uvicorn.run(
        "llm_provider.app:app",
        host=os.environ.get("LLM_PROVIDER_HOST", "0.0.0.0"),
        port=int(os.environ.get("LLM_PROVIDER_PORT", "8090")),
        log_config=log_config(level),
        access_log=False,
    )


if __name__ == "__main__":
    main()
