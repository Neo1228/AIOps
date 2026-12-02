"""Ollama 임베딩 클라이언트 (ADR-0017): 검색용 문서·질의 임베딩. 표준 라이브러리 urllib, 새 패키지 0건.

환경 변수: `AIOPS_EMBEDDING_URL`(기본 `http://localhost:11435`), `AIOPS_EMBEDDING_MODEL`(기본 `nomic-embed-text`).
"""

import json
import os
import urllib.request

DEFAULT_URL = "http://localhost:11435"
DEFAULT_MODEL = "nomic-embed-text"
DIMENSION = 768


class OllamaEmbedding:
    def __init__(self, url: str | None = None, model: str | None = None, timeout: float = 30.0) -> None:
        self._url = (url or os.environ.get("AIOPS_EMBEDDING_URL", DEFAULT_URL)).rstrip("/")
        self._model = model or os.environ.get("AIOPS_EMBEDDING_MODEL", DEFAULT_MODEL)
        self._timeout = timeout

    def embed(self, text: str) -> list[float]:
        body = json.dumps({"model": self._model, "prompt": text}).encode("utf-8")
        request = urllib.request.Request(
            self._url + "/api/embeddings",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310 (로컬)
            document = json.loads(response.read().decode("utf-8"))
        vector = document.get("embedding")
        if not isinstance(vector, list) or len(vector) != DIMENSION:
            raise ValueError(f"임베딩 응답 오류: dimension={None if vector is None else len(vector)}")
        return [float(value) for value in vector]
