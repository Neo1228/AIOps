"""분석 측 장애 주입기 (P4-03): 설정(FaultProfile)에 따라 도구·LLM·프로세스에 장애 주입, 주입 기록 보관.

주입 지점 (대상 시스템 장애와 분리, 분석 실행 안에서만 동작 → 해제 = 프로세스 종료, 상태 잔존 없음):
- 도구: 호출마다 timeout·오류 (Tool Executor 시도 단위, 재시도도 각각 추첨)
- trace 근거 누락: trace별 조회 결과에서 trace·span 근거 제거 (데이터 부재와 같은 결과)
- LLM: 응답 손상(절단·설명문·스키마 위반·없는 근거 ID), 제공자 불가
- 프로세스: 첫 시도의 N번째 단계 기록 직후 강제 종료 (`os._exit`, lease 만료 복구 시험)
"""

import json
import os
from collections import Counter
from collections.abc import Callable

from incident_intelligence.investigation.domain.decision import InjectedFault
from incident_intelligence.investigation.domain.fault_profile import CorruptMode, FaultProfile, draw

KILL_EXIT_CODE = 137
FABRICATED_EVIDENCE_ID = "span-0000000000"

TOOL_TIMEOUT = "tool_timeout"
TOOL_ERROR = "tool_error"
TRACE_DROP = "trace_drop"
LLM_CORRUPT = "llm_corrupt"
LLM_UNAVAILABLE = "llm_unavailable"
PROCESS_KILL = "process_kill"

PENDING_EFFECT = "pending"
LOOKUP_FAILED = "lookup_failed"
RECOVERED = "recovered"
EVIDENCE_DROPPED = "evidence_dropped"
OUTPUT_CORRUPTED = "output_corrupted"
CALL_FAILED = "call_failed"
PROCESS_KILLED = "process_killed"
EVIDENCE_LOSS_EFFECTS = frozenset({LOOKUP_FAILED, EVIDENCE_DROPPED})


class FaultInjector:
    """Investigation 1회 시도의 주입기. key = 결정성 키(Incident ID), attempt = 시도 번호(저장소 lease 획득 값, 기본값
    없음: 복구 재실행이 1로 잘못 시작해 다시 종료되는 경로 차단)."""

    def __init__(
        self,
        profile: FaultProfile | None,
        key: str,
        attempt: int,
        exit_process: Callable[[int], object] = os._exit,
    ) -> None:
        self._profile = profile
        self._key = key
        self._attempt = attempt
        self._exit = exit_process
        self._tool_calls: Counter[str] = Counter()
        self._llm_calls = 0
        self._injected: list[InjectedFault] = []

    @property
    def profile(self) -> FaultProfile | None:
        return self._profile

    @property
    def injected(self) -> tuple[InjectedFault, ...]:
        return tuple(self._injected)

    def tool_fault(self, tool: str) -> str | None:
        """도구 호출 1회(시도)의 주입 종류: tool_timeout | tool_error | None."""
        self._tool_calls[tool] += 1
        if self._profile is None:
            return None
        fault = self._profile.tool_fault(tool)
        value = draw(self._profile.seed, self._key, "tool", tool, self._tool_calls[tool])
        if value < fault.timeout_rate:
            kind = TOOL_TIMEOUT
        elif value < fault.timeout_rate + fault.error_rate:
            kind = TOOL_ERROR
        else:
            return None
        self._injected.append(InjectedFault(kind, tool, PENDING_EFFECT))
        return kind

    def settle_tool(self, tool: str, failed: bool) -> None:
        """도구 호출(재시도 포함) 종료 후 그 호출의 주입 효과 확정: 최종 실패 = lookup_failed, 성공 = recovered."""
        effect = LOOKUP_FAILED if failed else RECOVERED
        self._injected = [
            InjectedFault(f.kind, f.target, effect) if f.target == tool and f.effect == PENDING_EFFECT else f
            for f in self._injected
        ]

    def drops_trace(self, trace_id: str) -> bool:
        if self._profile is None or self._profile.trace_drop_rate <= 0:
            return False
        dropped = draw(self._profile.seed, self._key, "trace", trace_id) < self._profile.trace_drop_rate
        fault = InjectedFault(TRACE_DROP, trace_id, EVIDENCE_DROPPED)
        if dropped and fault not in self._injected:
            self._injected.append(fault)
        return dropped

    def llm_unavailable(self) -> bool:
        """LLM 호출 1회 직전 확인. 호출 번호 증가."""
        self._llm_calls += 1
        if self._profile is None or not self._profile.llm_unavailable:
            return False
        self._injected.append(InjectedFault(LLM_UNAVAILABLE, f"call-{self._llm_calls}", CALL_FAILED))
        return True

    def corrupt(self, content: str) -> str:
        """LLM 응답 손상 (확률 추첨, 호출 번호 기준)."""
        profile = self._profile
        if profile is None or profile.llm_corrupt_rate <= 0:
            return content
        if draw(profile.seed, self._key, "llm", self._llm_calls) >= profile.llm_corrupt_rate:
            return content
        target = f"call-{self._llm_calls}:{profile.llm_corrupt_mode}"
        self._injected.append(InjectedFault(LLM_CORRUPT, target, OUTPUT_CORRUPTED))
        return corrupt_content(content, profile.llm_corrupt_mode)

    def after_step(self, seq: int) -> None:
        """단계 기록(저장) 직후 호출. 첫 시도에서만 종료 (복구 재실행의 반복 종료 방지)."""
        profile = self._profile
        if profile is None or profile.kill_after_step is None or self._attempt != 1:
            return
        if seq >= profile.kill_after_step:
            self._injected.append(InjectedFault(PROCESS_KILL, f"step-{seq}", PROCESS_KILLED))
            self._exit(KILL_EXIT_CODE)


def corrupt_content(content: str, mode: CorruptMode) -> str:
    match mode:
        case CorruptMode.TRUNCATE:
            return content[: max(1, len(content) // 2)]
        case CorruptMode.PROSE:
            return "The root cause is probably a downstream dependency; more investigation is needed."
        case CorruptMode.SCHEMA:
            return json.dumps({"answer": content[:200]})
        case CorruptMode.UNKNOWN_EVIDENCE:
            return _fabricate_evidence(content)
    raise AssertionError(mode)


def _fabricate_evidence(content: str) -> str:
    """스키마 형식은 유지하고 인용 근거 ID를 없는 ID로 교체 (파싱 불가 응답은 원문 유지 → 형식 오류로 처리)."""
    try:
        document = json.loads(content)
        for hypothesis in document["hypotheses"]:
            hypothesis["evidence_ids"] = [FABRICATED_EVIDENCE_ID]
    except (json.JSONDecodeError, KeyError, TypeError):
        return content
    return json.dumps(document)
