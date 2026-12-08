from __future__ import annotations

import importlib.util
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "tool_call_probe.py"
spec = importlib.util.spec_from_file_location("tool_call_probe", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_tools_ok_requires_all_expected_tools() -> None:
    assert module.tools_ok(["current_time"], ["current_time", "calculator"]) is False
    assert module.tools_ok(["current_time", "calculator"], ["current_time", "calculator"]) is True
    assert module.tools_ok([], []) is True


def test_tools_ok_rejects_forbidden_tools() -> None:
    assert module.tools_ok(["calculator"], [], ["calculator"]) is False
    assert module.tools_ok([], [], ["calculator"]) is True


def test_cases_declare_expected_calls_for_every_tool() -> None:
    for case in module.CASES:
        assert set(case["expected_calls"]) == set(case["expected_tools"]), case["id"]
        assert all(count >= 1 for count in case["expected_calls"].values()), case["id"]
