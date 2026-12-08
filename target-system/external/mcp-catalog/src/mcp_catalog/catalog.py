"""카탈로그 데이터와 조회 함수. 외부 서비스 의존 없이 정적 데이터만 사용한다."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CatalogEntry:
    service: str
    status: str
    summary: str
    tags: tuple[str, ...]


ENTRIES = (
    CatalogEntry(
        "chat-api",
        "UP",
        "대화·메시지 API와 OpenAI 호환 엔드포인트",
        ("chat", "api", "conversation"),
    ),
    CatalogEntry(
        "agent-orchestrator",
        "UP",
        "Agent Run 사가와 툴 실행 조율",
        ("agent", "orchestrator", "run"),
    ),
    CatalogEntry(
        "tool-runtime",
        "UP",
        "툴 레지스트리·입력 검증·MCP 서버",
        ("tool", "mcp", "runtime"),
    ),
    CatalogEntry(
        "llm-gateway",
        "UP",
        "모델 별칭 라우팅과 사용량 이벤트",
        ("llm", "gateway", "model"),
    ),
    CatalogEntry(
        "usage-service",
        "DEGRADED",
        "워크스페이스 토큰 쿼터 저장소",
        ("usage", "quota", "token"),
    ),
)


def search(query: str, limit: int = 3) -> list[dict[str, object]]:
    tokens = [token for token in query.lower().split() if token]
    if not tokens:
        return []
    scored: list[tuple[int, CatalogEntry]] = []
    for entry in ENTRIES:
        haystack = " ".join((entry.service, entry.summary, *entry.tags)).lower()
        score = sum(1 for token in tokens if token in haystack)
        if score:
            scored.append((score, entry))
    scored.sort(key=lambda item: (-item[0], item[1].service))
    return [
        {
            "service": entry.service,
            "status": entry.status,
            "summary": entry.summary,
            "tags": list(entry.tags),
            "score": score,
        }
        for score, entry in scored[: max(1, min(limit, 10))]
    ]


def status(service: str) -> dict[str, object]:
    for entry in ENTRIES:
        if entry.service == service:
            return {"service": entry.service, "status": entry.status, "summary": entry.summary}
    return {"service": service, "status": "UNKNOWN", "summary": ""}
