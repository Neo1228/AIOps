"""EXP-0112 공용 모듈: 해시 TF-IDF 임베딩, 코퍼스 읽기, 백분위수, 컨테이너 메모리 표본.

임베딩(`embed`): 운영 정규화 `normalize_message`(A2) 뒤 소문자 알파벳 토큰의 단·이중어 → 128차원 부호 해시(crc32),
가중치 = (1 + log tf) × IDF, L2 정규화. 외부 API·모델 호출 0건, 결정적(같은 입력 → 같은 벡터).
"""

import json
import math
import re
import subprocess
import time
import zlib
from collections import Counter
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

import numpy as np
from incident_intelligence.correlation.domain.fingerprint import normalize_message

DIM = 128
DERIVED = Path.home() / ".local/state/aiops/datasets/loghub2/derived"
TOKEN = re.compile(r"[a-z]+")
SCALE_TIER = {"1m": 1, "5m": 2, "10m": 3}


def tokens(text: str) -> list[str]:
    return TOKEN.findall(normalize_message(text).lower())


def tokens_normalized(normalized: str) -> list[str]:
    return TOKEN.findall(normalized.lower())


def tokens_raw(text: str) -> list[str]:
    return TOKEN.findall(text.lower())


@lru_cache(maxsize=1_000_000)
def _slot(token: str) -> tuple[int, float]:
    h = zlib.crc32(token.encode())
    return h % DIM, 1.0 if (h >> 16) & 1 else -1.0


class Embedder:
    def __init__(self, idf: dict[str, float], default_idf: float) -> None:
        self.idf = idf
        self.default_idf = default_idf
        self._cache: dict[str, str] = {}

    def vector(self, text: str) -> np.ndarray:
        return self._vector_normalized(normalize_message(text))

    def _vector_normalized(self, normalized: str) -> np.ndarray:
        toks = tokens_normalized(normalized)
        counts = Counter(toks)
        counts.update(f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False))
        vec = np.zeros(DIM, dtype=np.float32)
        for token, tf in counts.items():
            slot, sign = _slot(token)
            weight = (1.0 + math.log(tf)) * self.idf.get(token, self.default_idf)
            vec[slot] += sign * weight
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm else vec

    def literal(self, text: str) -> str:
        normalized = normalize_message(text)
        lit = self._cache.get(normalized)
        if lit is None:
            lit = "[" + ",".join(f"{x:.5g}" for x in self._vector_normalized(normalized)) + "]"
            if len(self._cache) < 300_000:
                self._cache[normalized] = lit
        return lit


def load_embedder() -> Embedder:
    data = json.loads((DERIVED / "idf.json").read_text())
    return Embedder(data["idf"], data["default"])


def build_idf(corpus: Path, tier_max: int = 1, limit: int = 1_000_000) -> dict:
    """tier 1 표본(1M)의 문서 빈도로 IDF 산출. 단어 + 이중어."""
    df: Counter[str] = Counter()
    n = 0
    with open(corpus, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t", 5)
            if int(parts[1]) > tier_max:
                continue
            toks = tokens(parts[5].replace("\\t", "\t").replace("\\n", "\n").replace("\\\\", "\\"))
            unique = set(toks) | {f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)}
            df.update(unique)
            n += 1
            if n >= limit:
                break
    idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items() if c >= 2}
    return {"n": n, "default": math.log(1 + n) + 1.0, "idf": idf}


def corpus_rows(corpus: Path, tier_max: int) -> Iterator[tuple[str, int, int, int, int, int, str]]:
    """(원문 줄, id, tier, dataset, gid, tenant, COPY 이스케이프 내용). 줄은 개행 제거."""
    with open(corpus, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t", 5)
            tier = int(parts[1])
            if tier > tier_max:
                continue
            yield line, int(parts[0]), tier, int(parts[2]), int(parts[3]), int(parts[4]), parts[5]


def unescape(copy_text: str) -> str:
    out = []
    i = 0
    while i < len(copy_text):
        c = copy_text[i]
        if c == "\\" and i + 1 < len(copy_text):
            n = copy_text[i + 1]
            out.append({"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(n, n))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def percentile(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * q / 100) - 1))]


def summarize(latencies_ms: list[float], errors: int, wall_s: float) -> dict:
    return {
        "n": len(latencies_ms),
        "errors": errors,
        "qps": round(len(latencies_ms) / wall_s, 2) if wall_s else None,
        "p50_ms": round(percentile(latencies_ms, 50), 2),
        "p95_ms": round(percentile(latencies_ms, 95), 2),
        "p99_ms": round(percentile(latencies_ms, 99), 2),
        "max_ms": round(max(latencies_ms), 2) if latencies_ms else None,
    }


def container_memory(name: str) -> dict | None:
    """cgroup v2 메모리: current, anon, file, peak(바이트 → MiB)."""
    cmd = (
        "cat /sys/fs/cgroup/memory.current; "
        "grep -E '^(anon|file|shmem) ' /sys/fs/cgroup/memory.stat; "
        "cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo 0"
    )
    out = subprocess.run(
        ["docker", "exec", name, "sh", "-c", cmd], capture_output=True, text=True, timeout=20
    )
    if out.returncode != 0:
        return None
    lines = out.stdout.split()
    try:
        values = {lines[i]: int(lines[i + 1]) for i in range(1, len(lines) - 1, 2)}
        return {
            "current_mib": round(int(lines[0]) / 1048576, 1),
            "anon_mib": round(values.get("anon", 0) / 1048576, 1),
            "file_mib": round(values.get("file", 0) / 1048576, 1),
            "peak_mib": round(int(lines[-1]) / 1048576, 1),
        }
    except (ValueError, IndexError):
        return None


def load_average() -> str:
    return (
        subprocess.run(["uptime"], capture_output=True, text=True)
        .stdout.strip()
        .split("load averages:")[-1]
        .strip()
    )


def docker_stats(name: str) -> dict:
    out = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}|{{.CPUPerc}}", name],
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()
    return {"raw": out, "t": time.time()}
