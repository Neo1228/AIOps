"""분석 측 장애 주입 설정 (P4-03, PROJECT.md §15). 대상 시스템 장애 주입과 별개: 분석 실행(도구·LLM·프로세스)에만 적용.

TOML 형식 (`intelligence/fault-profiles/*.toml`):

```toml
name = "tool-timeout"          # 필수, 결과 기록용 이름
seed = 7                       # 주입 결정 난수 시드

[tools."*"]                    # 모든 도구 (도구 이름 키가 우선)
timeout_rate = 0.3             # 호출마다 timeout 주입 확률
error_rate = 0.0               # 호출마다 오류 주입 확률

[trace]
drop_rate = 1.0                # trace별 근거 누락(조회 결과 부재) 확률

[llm]
corrupt_rate = 0.5             # LLM 응답마다 출력 손상 확률
corrupt_mode = "truncate"      # truncate | prose | schema | unknown-evidence
unavailable = false            # true: 모든 LLM 호출 실패 (제공자 불가)

[process]
kill_after_step = 3            # 배치(investigate 1회)의 첫 Investigation, 첫 시도의 N번째 단계 기록 직후 강제 종료
                               # (lease 복구 시험). 나머지 Investigation은 종료 없이 같은 설정으로 실행
```

결정성: 주입 여부 = sha256(`seed:키:대상:순번`) 기반 난수 → 같은 Incident·같은 호출 순서면 safe·a0 방식에서 같은 주입.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType
from typing import Any

ALL_TOOLS = "*"
TOP_LEVEL_KEYS = frozenset({"name", "seed", "tools", "trace", "llm", "process"})
TOOL_KEYS = frozenset({"timeout_rate", "error_rate"})
TRACE_KEYS = frozenset({"drop_rate"})
LLM_KEYS = frozenset({"corrupt_rate", "corrupt_mode", "unavailable"})
PROCESS_KEYS = frozenset({"kill_after_step"})


class CorruptMode(StrEnum):
    TRUNCATE = "truncate"  # JSON 중간 절단
    PROSE = "prose"  # JSON 없는 설명문
    SCHEMA = "schema"  # 유효 JSON, 스키마 위반 (필수 필드 누락)
    UNKNOWN_EVIDENCE = "unknown-evidence"  # 스키마 통과, 존재하지 않는 근거 ID 인용


def _rate(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        raise ValueError(f"{name}: 0~1 사이 숫자 필요 ({value!r})")
    return float(value)


def _keys(section: Mapping[str, Any], allowed: frozenset[str], name: str) -> None:
    unknown = set(section) - allowed
    if unknown:
        raise ValueError(f"{name}: 알 수 없는 키 {sorted(unknown)}")


@dataclass(frozen=True)
class ToolFault:
    timeout_rate: float = 0.0
    error_rate: float = 0.0

    def __post_init__(self) -> None:
        _rate(self.timeout_rate, "timeout_rate")
        _rate(self.error_rate, "error_rate")
        if self.timeout_rate + self.error_rate > 1:
            raise ValueError("timeout_rate + error_rate ≤ 1")


@dataclass(frozen=True)
class FaultProfile:
    name: str
    seed: int = 0
    tools: Mapping[str, ToolFault] = field(default_factory=dict)
    trace_drop_rate: float = 0.0
    llm_corrupt_rate: float = 0.0
    llm_corrupt_mode: CorruptMode = CorruptMode.TRUNCATE
    llm_unavailable: bool = False
    kill_after_step: int | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name 필수")
        object.__setattr__(self, "tools", MappingProxyType(dict(self.tools)))
        _rate(self.trace_drop_rate, "trace.drop_rate")
        _rate(self.llm_corrupt_rate, "llm.corrupt_rate")
        if self.kill_after_step is not None and self.kill_after_step < 1:
            raise ValueError("kill_after_step은 1 이상")

    def without_process_kill(self) -> "FaultProfile":
        """프로세스 강제 종료만 뺀 설정 (배치의 둘째 이후 Investigation용: 종료는 배치당 1회)."""
        return replace(self, kill_after_step=None)

    def tool_fault(self, tool: str) -> ToolFault:
        return self.tools.get(tool) or self.tools.get(ALL_TOOLS) or ToolFault()

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "FaultProfile":
        _keys(data, TOP_LEVEL_KEYS, "profile")
        tools = data.get("tools", {})
        for tool, section in tools.items():
            _keys(section, TOOL_KEYS, f"tools.{tool}")
        trace = data.get("trace", {})
        llm = data.get("llm", {})
        process = data.get("process", {})
        _keys(trace, TRACE_KEYS, "trace")
        _keys(llm, LLM_KEYS, "llm")
        _keys(process, PROCESS_KEYS, "process")
        seed = data.get("seed", 0)
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError(f"seed: 정수 필요 ({seed!r})")
        unavailable = llm.get("unavailable", False)
        if not isinstance(unavailable, bool):
            raise ValueError("llm.unavailable: true|false")
        kill = process.get("kill_after_step")
        if kill is not None and (isinstance(kill, bool) or not isinstance(kill, int)):
            raise ValueError(f"process.kill_after_step: 정수 필요 ({kill!r})")
        return cls(
            name=str(data.get("name", "")),
            seed=seed,
            tools={
                tool: ToolFault(
                    _rate(section.get("timeout_rate", 0.0), f"tools.{tool}.timeout_rate"),
                    _rate(section.get("error_rate", 0.0), f"tools.{tool}.error_rate"),
                )
                for tool, section in tools.items()
            },
            trace_drop_rate=_rate(trace.get("drop_rate", 0.0), "trace.drop_rate"),
            llm_corrupt_rate=_rate(llm.get("corrupt_rate", 0.0), "llm.corrupt_rate"),
            llm_corrupt_mode=CorruptMode(llm.get("corrupt_mode", CorruptMode.TRUNCATE.value)),
            llm_unavailable=unavailable,
            kill_after_step=kill,
        )

    def to_mapping(self) -> dict[str, Any]:
        """from_mapping 역변환 (Investigation 저장·복구 재실행용)."""
        data: dict[str, Any] = {"name": self.name, "seed": self.seed}
        if self.tools:
            data["tools"] = {
                tool: {"timeout_rate": fault.timeout_rate, "error_rate": fault.error_rate}
                for tool, fault in self.tools.items()
            }
        data["trace"] = {"drop_rate": self.trace_drop_rate}
        data["llm"] = {
            "corrupt_rate": self.llm_corrupt_rate,
            "corrupt_mode": self.llm_corrupt_mode.value,
            "unavailable": self.llm_unavailable,
        }
        if self.kill_after_step is not None:
            data["process"] = {"kill_after_step": self.kill_after_step}
        return data


def draw(seed: int, *parts: object) -> float:
    """결정적 난수 [0, 1): 같은 (seed, parts) → 같은 값."""
    text = ":".join([str(seed), *(str(part) for part in parts)])
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64
