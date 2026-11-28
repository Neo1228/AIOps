"""학습·평가 분리 (PROJECT.md §13.2, docs/guides/evaluation.md §4).

분리 단위 = 조건 키(시나리오 ID + 주입 메커니즘·파라미터 + 사전 조건 + 무관 변경). 같은 조건의 실행은 모두 같은 쪽 (무작위 실행 단위 분리 금지).
- 학습(train): 시나리오별 기본 조건 (Phase 0 조건 + S02 기본)
- 평가(eval): 기본 조건과 파라미터가 다른 변형
- 표에 없는 조건: 미배정(unassigned). train·eval 집계 제외, all에만 포함
"""

from __future__ import annotations

from enum import StrEnum

from aiops_evaluation.domain.ground_truth import CONFIG_CHANGE_MECHANISM, InjectionCondition, condition_key


class Split(StrEnum):
    TRAIN = "train"
    EVAL = "eval"
    UNASSIGNED = "unassigned"


class SplitSelection(StrEnum):
    TRAIN = "train"
    EVAL = "eval"
    ALL = "all"

    def includes(self, split: Split) -> bool:
        return self is SplitSelection.ALL or self.value == split.value


POOL_SIZE_PARAMETER = "/aiops/target/usage-service/db-max-pool-size"
_TARGET = "/aiops/target"


def _config_change_key(pool_size: int, decoys: list[tuple[str, float, float, str]]) -> str:
    """S10 조건 키: 상시 점유 = 풀 크기, 원인 변경(풀 크기), 무관 변경(이름·inject 기준 시각 구간·값)."""
    return condition_key(
        "S10",
        [
            InjectionCondition("db.connection-hold", {"connections": pool_size}),
            InjectionCondition(
                CONFIG_CHANGE_MECHANISM, {"name": POOL_SIZE_PARAMETER, "value": str(pool_size)}
            ),
        ],
        decoys=[
            InjectionCondition(
                CONFIG_CHANGE_MECHANISM,
                {
                    "name": f"{_TARGET}/{name}",
                    "value": value,
                    "offset_min_seconds": low,
                    "offset_max_seconds": high,
                },
            )
            for name, low, high, value in decoys
        ],
    )


# 조건 키 → 분리. 시나리오 파일: evaluation/scenarios/ (기본 파일 = 학습, 변형 파일 = 평가)
CONDITION_SPLITS: dict[str, Split] = {
    # S01-invalid-input.toml
    "S01 request.invalid-payload:ratio=0.5": Split.TRAIN,
    # S01-invalid-input-30pct.toml, S01-invalid-input-70pct.toml
    "S01 request.invalid-payload:ratio=0.3": Split.EVAL,
    "S01 request.invalid-payload:ratio=0.7": Split.EVAL,
    # S02-quota-exceeded.toml
    "S02 request.low-quota-workspace:ratio=0.5": Split.TRAIN,
    # S02-quota-exceeded-20pct.toml
    "S02 request.low-quota-workspace:ratio=0.2": Split.EVAL,
    # S03-db-connection-pool-exhaustion.toml
    "S03 db.connection-hold:connections=10": Split.TRAIN,
    # S03-db-connection-pool-exhaustion-8conn.toml
    "S03 db.connection-hold:connections=8": Split.EVAL,
    # S03-db-connection-pool-exhaustion-pool6.toml, S03-db-connection-pool-exhaustion-pool16.toml (사전 조건: 풀 크기)
    f"S03 db.connection-hold:connections=6 pre:ssm.parameter:name={POOL_SIZE_PARAMETER},value=6": Split.EVAL,
    f"S03 db.connection-hold:connections=16 pre:ssm.parameter:name={POOL_SIZE_PARAMETER},value=16": Split.EVAL,
    # S06-provider-latency.toml
    "S06 provider.latency:latency_ms=15000": Split.TRAIN,
    # S06-provider-latency-12s.toml, S06-provider-latency-20s.toml
    "S06 provider.latency:latency_ms=12000": Split.EVAL,
    "S06 provider.latency:latency_ms=20000": Split.EVAL,
    # S10-config-change.toml (원인 변경: 풀 10 → 2, 무관 변경 4개: 같은 서비스 1개, 시각 = 구간 안 시드 결정 난수)
    _config_change_key(
        2,
        [
            ("usage-service/reservation-ttl", -4.0, 1.8, "6m"),
            ("llm-gateway/llm-provider-read-timeout", -18.0, -2.0, "11s"),
            ("agent-orchestrator/tool-runtime-read-timeout", 0.2, 1.8, "6s"),
            ("chat-api/agent-orchestrator-read-timeout", 0.2, 1.8, "26s"),
        ],
    ): Split.TRAIN,
    # S10-config-change-pool3.toml (풀 10 → 3, 무관 변경 5개)
    _config_change_key(
        3,
        [
            ("usage-service/reservation-ttl", -3.0, 1.8, "4m"),
            ("agent-orchestrator/agent-run-timeout", -18.0, -2.0, "21s"),
            ("agent-orchestrator/llm-gateway-read-timeout", 0.2, 1.8, "13s"),
            ("llm-gateway/llm-provider-read-timeout", -18.0, 1.8, "9s"),
            ("agent-orchestrator/usage-service-read-timeout", 0.2, 1.8, "3s"),
        ],
    ): Split.EVAL,
}


def split_of(condition_key: str) -> Split:
    return CONDITION_SPLITS.get(condition_key, Split.UNASSIGNED)
