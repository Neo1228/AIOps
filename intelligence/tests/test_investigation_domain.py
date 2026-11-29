"""Investigation 도메인 규칙: 상태 머신·lease, JSON Schema 검증, Planner 출력 파싱, 근거 검증, 장애 주입 설정, LLM 어댑터."""

import io
import json
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from incident_intelligence.investigation.adapters.fault_profile_file import read_fault_profile
from incident_intelligence.investigation.adapters.openai_compatible_chat_model import (
    OpenAiCompatibleChatModel,
)
from incident_intelligence.investigation.application.fault_injection import (
    FABRICATED_EVIDENCE_ID,
    FaultInjector,
    corrupt_content,
)
from incident_intelligence.investigation.application.ports import LanguageModelUnavailableError
from incident_intelligence.investigation.domain.fault_profile import CorruptMode, FaultProfile, draw
from incident_intelligence.investigation.domain.finding import Finding, FindingKind, evidence_id
from incident_intelligence.investigation.domain.investigation import (
    InvalidTransitionError,
    Investigation,
    InvestigationMode,
    InvestigationStatus,
)
from incident_intelligence.investigation.domain.json_schema import UnsupportedSchemaError, schema_errors
from incident_intelligence.investigation.domain.plan import (
    Hypothesis,
    parse_lenient,
    parse_strict,
    planner_output_schema,
)
from incident_intelligence.investigation.domain.validation import (
    CONFLICT,
    INSUFFICIENT,
    NO_SUPPORT,
    UNKNOWN_EVIDENCE,
    WEAK_ONLY,
    validate,
)

T0 = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
TTL = timedelta(seconds=30)
PROFILES = Path(__file__).resolve().parents[1] / "fault-profiles"
SCHEMA = planner_output_schema(["trace.span_path", "logs.search"])


def pending() -> Investigation:
    return Investigation(
        investigation_id=uuid4(),
        incident_id=uuid4(),
        run_id="r-1",
        incident_started_at=T0,
        mode=InvestigationMode.SAFE,
        label="t",
        status=InvestigationStatus.PENDING,
        created_at=T0,
        updated_at=T0,
    )


def test_state_machine_transitions_and_lease_rules() -> None:
    running = pending().start("w1", T0, TTL)
    assert running.status is InvestigationStatus.RUNNING and running.attempt == 1
    assert running.renew("w1", T0 + timedelta(seconds=10), TTL).lease.expires_at == T0 + timedelta(seconds=40)
    with pytest.raises(InvalidTransitionError, match="소유자"):
        running.renew("w2", T0, TTL)
    with pytest.raises(InvalidTransitionError, match="만료"):
        running.finish("w1", InvestigationStatus.COMPLETED, {"reason": None}, T0 + TTL)
    with pytest.raises(InvalidTransitionError, match="만료 전"):
        running.release_expired(T0 + timedelta(seconds=29))
    recovered = running.release_expired(T0 + TTL)
    assert (
        recovered.status is InvestigationStatus.PENDING and recovered.lease is None and recovered.attempt == 1
    )
    again = recovered.start("w2", T0 + TTL, TTL)
    assert again.attempt == 2
    done = again.finish("w2", InvestigationStatus.DEFERRED, {"reason": "insufficient_evidence"}, T0 + TTL)
    assert done.status is InvestigationStatus.DEFERRED and done.lease is None
    with pytest.raises(InvalidTransitionError):
        done.start("w3", T0, TTL)
    with pytest.raises(InvalidTransitionError, match="종료 상태 아님"):
        again.finish("w2", InvestigationStatus.PENDING, {}, T0 + TTL)
    with pytest.raises(ValueError, match="RUNNING만 lease"):
        Investigation(**{**pending().__dict__, "status": InvestigationStatus.RUNNING, "attempt": 1})


def test_json_schema_validator_reports_paths_and_rejects_unsupported_keywords() -> None:
    document = {
        "hypotheses": [{"service": "", "mechanism": "m", "confidence": 1.5, "evidence_ids": "x"}],
        "plan": [{"tool": "shell.exec", "args": {}}],
    }
    errors = schema_errors(document, SCHEMA)
    assert "$.hypotheses[0].service: shorter than 1" in errors
    assert "$.hypotheses[0].confidence: 1.5 > maximum 1" in errors
    assert "$.hypotheses[0].evidence_ids: expected array, got str" in errors
    assert any(e.startswith("$.plan[0].tool: 'shell.exec' not one of") for e in errors)
    assert schema_errors(True, {"type": "integer"}) == ["$: expected integer, got bool"]
    with pytest.raises(UnsupportedSchemaError):
        schema_errors({}, {"oneOf": []})


def test_parse_strict_accepts_fenced_json_and_rejects_prose_or_schema_violations() -> None:
    valid = {
        "hypotheses": [{"service": "a", "mechanism": "m", "confidence": 0.5, "evidence_ids": []}],
        "plan": [],
    }

    fenced = parse_strict("```json\n" + json.dumps(valid) + "\n```", SCHEMA)
    prose = parse_strict("I think: " + json.dumps(valid), SCHEMA)
    missing = parse_strict(json.dumps({"hypotheses": []}), SCHEMA)

    assert fenced.output is not None and fenced.output.hypotheses[0].service == "a"
    assert prose.output is None and "not valid JSON" in prose.errors[0]
    assert missing.output is None and missing.errors == ("$: missing plan",)


def test_parse_lenient_extracts_hypothesis_from_broken_output() -> None:
    assert parse_lenient(
        'Answer: {"service": "usage-service", "mechanism": "pool"} done'
    ).output.hypotheses == (Hypothesis("usage-service", "pool", 0.5),)
    truncated = parse_lenient('{"hypotheses": [{"service": "llm-provider", "mechanism": "slow", "confid')
    assert truncated.output.hypotheses[0].service == "llm-provider"
    assert parse_lenient("no idea").output is None


def finding(kind: FindingKind, ref: str, service: str, anomalous: bool = True) -> Finding:
    return Finding(kind, ref, frozenset({service}), anomalous, "s")


def test_evidence_validator_rules() -> None:
    trace = finding(FindingKind.TRACE, "t1", "usage-service")
    log = finding(FindingKind.LOG, "r/logs/a.log:1", "usage-service")
    ok_span = finding(FindingKind.SPAN, "t1/s9", "llm-provider", anomalous=False)
    rival = finding(FindingKind.METRIC, "m", "llm-provider")
    findings = {f.evidence_id: f for f in (trace, log, ok_span, rival)}

    def hyp(service: str, *refs: str, confidence: float = 0.8) -> Hypothesis:
        return Hypothesis(service, "m", confidence, refs)

    completed = validate([hyp("usage-service", trace.evidence_id, log.evidence_id)], findings)
    assert completed.verdict_completed and completed.chosen.valid_ids == (trace.evidence_id, log.evidence_id)
    unknown = validate([hyp("usage-service", trace.evidence_id, "span-0000000000")], findings)
    assert not unknown.verdict_completed and unknown.checks[0].reason == UNKNOWN_EVIDENCE
    assert validate([hyp("llm-provider", ok_span.evidence_id)], findings).checks[0].reason == NO_SUPPORT
    weak = validate([hyp("usage-service", log.evidence_id)], findings)
    assert weak.checks[0].reason == WEAK_ONLY and weak.reason == INSUFFICIENT
    conflict = validate(
        [hyp("usage-service", trace.evidence_id), hyp("llm-provider", rival.evidence_id, confidence=0.7)],
        findings,
    )
    assert conflict.reason == CONFLICT and not conflict.verdict_completed
    margin = validate(
        [hyp("usage-service", trace.evidence_id), hyp("llm-provider", rival.evidence_id, confidence=0.5)],
        findings,
    )
    assert margin.verdict_completed and margin.chosen.hypothesis.service == "usage-service"


def test_evidence_ids_are_stable_and_typed() -> None:
    assert evidence_id(FindingKind.SPAN, "t/s") == evidence_id(FindingKind.SPAN, "t/s")
    assert (
        evidence_id(FindingKind.SPAN, "t/s").startswith("span-")
        and len(evidence_id(FindingKind.LOG, "x")) == 14
    )


@pytest.mark.parametrize("path", sorted(PROFILES.glob("*.toml")), ids=lambda p: p.stem)
def test_bundled_fault_profiles_parse_and_round_trip(path: Path) -> None:
    profile = read_fault_profile(path)

    assert profile.name == path.stem
    assert FaultProfile.from_mapping(profile.to_mapping()) == profile


def test_fault_profile_rejects_unknown_keys_and_bad_rates(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text('name = "x"\n[tools."*"]\ntimeout_rate = 1.5\n', encoding="utf-8")
    with pytest.raises(ValueError, match="0~1"):
        read_fault_profile(bad)
    with pytest.raises(ValueError, match="알 수 없는 키"):
        FaultProfile.from_mapping({"name": "x", "llm": {"temperature": 1}})
    with pytest.raises(ValueError, match="≤ 1"):
        FaultProfile.from_mapping({"name": "x", "tools": {"*": {"timeout_rate": 0.6, "error_rate": 0.6}}})


def test_fault_injector_rates_are_deterministic_and_settled() -> None:
    profile = FaultProfile.from_mapping({"name": "t", "seed": 1, "tools": {"*": {"timeout_rate": 0.5}}})
    first, second = FaultInjector(profile, "k"), FaultInjector(profile, "k")
    draws = [first.tool_fault("logs.search") for _ in range(50)]
    assert draws == [second.tool_fault("logs.search") for _ in range(50)]
    assert 10 < draws.count("tool_timeout") < 40
    first.settle_tool("logs.search", failed=True)
    assert {f.effect for f in first.injected} == {"lookup_failed"}
    assert 0 <= draw(1, "a") < 1 and draw(1, "a") == draw(1, "a") != draw(2, "a")


def test_kill_after_step_only_on_first_attempt() -> None:
    profile = FaultProfile.from_mapping({"name": "k", "process": {"kill_after_step": 2}})
    exits: list[int] = []
    first = FaultInjector(profile, "k", attempt=1, exit_process=exits.append)
    first.after_step(1)
    first.after_step(2)
    FaultInjector(profile, "k", attempt=2, exit_process=exits.append).after_step(5)
    assert exits == [137]


@pytest.mark.parametrize("mode", list(CorruptMode))
def test_corrupt_modes_break_strict_parse_or_evidence(mode: CorruptMode) -> None:
    original = json.dumps(
        {
            "hypotheses": [
                {"service": "a", "mechanism": "m", "confidence": 0.5, "evidence_ids": ["trace-1"]}
            ],
            "plan": [],
        }
    )
    corrupted = corrupt_content(original, mode)
    parsed = parse_strict(corrupted, SCHEMA)
    if mode is CorruptMode.UNKNOWN_EVIDENCE:
        assert parsed.output.hypotheses[0].evidence_ids == (FABRICATED_EVIDENCE_ID,)
    else:
        assert parsed.output is None


class InMemoryHttpResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_chat_model_sends_deterministic_request_and_reads_usage() -> None:
    sent = {}

    def opener(request, timeout):
        sent["body"] = json.loads(request.data)
        sent["url"] = request.full_url
        sent["timeout"] = timeout
        payload = {
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3},
        }
        return InMemoryHttpResponse(json.dumps(payload).encode())

    model = OpenAiCompatibleChatModel("http://llm:8090/v1/", "aiops-chat-small", seed=9, opener=opener)

    completion = model.complete([{"role": "user", "content": "hi"}])

    assert completion.content == "{}" and completion.tokens == 10
    assert sent["url"] == "http://llm:8090/v1/chat/completions"
    assert sent["body"]["temperature"] == 0 and sent["body"]["seed"] == 9 and sent["body"]["stream"] is False
    assert sent["body"]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.HTTPError("u", 503, "down", {}, None),
        urllib.error.URLError("refused"),
        TimeoutError("slow"),
        "not json",
        json.dumps({"choices": []}),
    ],
)
def test_chat_model_maps_failures_to_unavailable(failure) -> None:
    def opener(request, timeout):
        if isinstance(failure, BaseException):
            raise failure
        return InMemoryHttpResponse(failure.encode())

    with pytest.raises(LanguageModelUnavailableError):
        OpenAiCompatibleChatModel(opener=opener).complete([{"role": "user", "content": "x"}])


def test_kill_after_step_exits_process_with_137() -> None:
    import subprocess
    import sys

    code = (
        "from incident_intelligence.investigation.application.fault_injection import FaultInjector\n"
        "from incident_intelligence.investigation.domain.fault_profile import FaultProfile\n"
        "p = FaultProfile.from_mapping({'name': 'k', 'process': {'kill_after_step': 1}})\n"
        "FaultInjector(p, 'k').after_step(1)\n"
        "print('not killed')\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)

    assert result.returncode == 137 and "not killed" not in result.stdout
