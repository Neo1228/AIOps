"""Planner에 주입하는 운영 경험 (P6-03, PROJECT.md §8.2·§8.4). 지식 저장·추출·승인은 `knowledge` 기능.

| 방식 (`--knowledge`) | 주입 종류 | 원인 서비스 포함 | 비교군 (§8.4) |
| --- | --- | --- | --- |
| none | 없음 (Phase 4 safe와 같은 프롬프트·계획) | — | Baseline |
| episodes | Episodic: 과거 Incident 서명·원인·근거 종류 요약 | 포함 (정답 재생 가능) | E1 |
| strategies | Procedural: 유효 조사 순서(도구 순서)·적용 조건 | 미포함 | E2 |
| strategies+refutations | Procedural + 기각 가설·반박 근거 종류 | 기각 서비스만 (부정 정보) | E3 |

- strategies에 episodes 미포함 근거: 전략 재사용 효과와 과거 정답 재생 효과 분리 (§8.4 "정답을 그대로 불러오는 것은
  조사 전략의 개선과 구분")
- 지식은 근거 아님: 인용 근거는 이번 실행의 도구 결과만 (Evidence Validator 규칙 그대로)
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any

EPISODE = "EPISODE"
STRATEGY = "STRATEGY"
REFUTATION = "REFUTATION"


class KnowledgeMode(StrEnum):
    NONE = "none"
    EPISODES = "episodes"
    STRATEGIES = "strategies"
    STRATEGIES_REFUTATIONS = "strategies+refutations"

    @property
    def kinds(self) -> frozenset[str]:
        return _KINDS[self]


_KINDS: Mapping[KnowledgeMode, frozenset[str]] = MappingProxyType(
    {
        KnowledgeMode.NONE: frozenset(),
        KnowledgeMode.EPISODES: frozenset({EPISODE}),
        KnowledgeMode.STRATEGIES: frozenset({STRATEGY}),
        KnowledgeMode.STRATEGIES_REFUTATIONS: frozenset({STRATEGY, REFUTATION}),
    }
)


@dataclass(frozen=True)
class KnowledgeHint:
    """승인된 지식 1건의 주입 형태.

    - prompt: Planner 입력 (지식 ID 제외: 근거 ID와 혼동 방지)
    - services: 이 지식이 이름을 담은 서비스 (episode = 과거 원인, refutation = 기각 서비스, strategy = 없음).
      내보내기 기록 → 평가기의 정답 재생 구분 입력
    - tool_order: strategy만, 첫 조사 계획의 도구 순서
    """

    knowledge_id: str
    kind: str
    version: int
    prompt: Mapping[str, Any]
    services: tuple[str, ...] = ()
    tool_order: tuple[str, ...] = ()
    similarity: float = 0.0

    def __post_init__(self) -> None:
        if self.kind not in (EPISODE, STRATEGY, REFUTATION):
            raise ValueError(f"알 수 없는 지식 종류: {self.kind}")
        if self.version < 1:
            raise ValueError("version ≥ 1")
        if self.kind == STRATEGY and self.services:
            raise ValueError("strategy는 서비스 이름 미포함 (정답 재생과 전략 재사용 구분)")
        if self.kind != STRATEGY and self.tool_order:
            raise ValueError("tool_order는 strategy만")

    def to_record(self) -> dict[str, Any]:
        """Investigation 결정·내보내기 기록 (`knowledge_items`)."""
        return {
            "knowledge_id": self.knowledge_id,
            "kind": self.kind,
            "version": self.version,
            "services": list(self.services),
        }
