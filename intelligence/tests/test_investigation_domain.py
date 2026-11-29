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
    CANDIDATE_CONFLICT,
    CONFLICT,
    DOWNSTREAM,
    INSUFFICIENT,
    NO_SUPPORT,
    UNKNOWN_EVIDENCE,
    UNKNOWN_SERVICE,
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


def test_parse_lenient_covers_common_llm_output_shapes() -> None:
    """R1: 코드 울타리·잘린 배열의 완결 항목·감싼 객체·가설 항목의 `services` 복수형.
    가설 없는 `{}`·근거 되풀이(echo) = 사용 불가 (근거 항목의 services는 가설 아님)."""
    fenced = parse_lenient(
        '```json\n{"hypotheses": [{"service": "a", "mechanism": "m", "confidence": 0.7}]}\n```'
    )
    assert fenced.output.hypotheses == (Hypothesis("a", "m", 0.7),)
    cut = parse_lenient(
        '{"hypotheses": [{"service": "a", "mechanism": "m", "confidence": 0.9, "evidence_ids": ["span-1"]},'
        ' {"service": "b", "mechanism": "n", "confidence": 0.4}, {"service": "c", "mech'
    )
    assert [h.service for h in cut.output.hypotheses] == ["a", "b"]
    assert cut.output.hypotheses[0].evidence_ids == ("span-1",)
    nested = parse_lenient('{"root_cause": {"service": "a", "mechanism": "m"}}')
    assert nested.output.hypotheses[0].service == "a"
    plural = parse_lenient('{"hypotheses": [{"services": ["a"], "mechanism": "m", "confidence": 0.6}]}')
    assert plural.output.hypotheses == (Hypothesis("a", "m", 0.6),)
    for echo in (
        '{"evidence": [{"evidence_id": "e1", "services": ["a"], "summary": "x',
        '{"evidence": [{"evidence_id": "e1", "kind": "log", "services": ["a"], "summary": "x"}, {"evidence_id": "e2',
        '{"evidence": [{"kind": "metric", "services": ["a"], "anomalous": true}]}',
    ):
        assert parse_lenient(echo).output is None, echo
    regex = parse_lenient('{"x": [ "service": "a", "confidence": 0.3 ')
    assert regex.output.hypotheses == (Hypothesis("a", "unspecified", 0.3),)
    empty = parse_lenient("{}")
    assert empty.output is None and empty.errors == ("no hypothesis found",)
    assert parse_lenient('{"lookups": [{"tool": "logs.search"}]}').output is None


def finding(kind: FindingKind, ref: str, service: str, anomalous: bool = True) -> Finding:
    return Finding(kind, ref, frozenset({service}), anomalous, "s")


def test_evidence_validator_rules() -> None:
    trace = finding(FindingKind.TRACE, "t1", "usage-service")
    log = finding(FindingKind.LOG, "r/logs/a.log:1", "usage-service")
    ok_span = finding(FindingKind.SPAN, "t2/s9", "llm-provider", anomalous=False)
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


def test_validator_rejects_unknown_service_names() -> None:
    """R5: Context·근거에 없는 서비스 이름(지어낸 이름) = 미검증, 근거가 맞아도."""
    metric = finding(FindingKind.METRIC, "m", "usage-service")
    findings = {metric.evidence_id: metric}
    invented = validate([Hypothesis("user-service", "m", 0.9, (metric.evidence_id,))], findings)
    assert invented.checks[0].reason == UNKNOWN_SERVICE and invented.reason == INSUFFICIENT
    # Context에만 나온 서비스는 알려진 서비스 (근거 없으면 지지 부재로 불통과)
    context_only = validate(
        [Hypothesis("billing", "m", 0.9, (metric.evidence_id,))], findings, context_services=["billing"]
    )
    assert context_only.checks[0].reason == NO_SUPPORT


def test_validator_rejects_victim_when_trace_attributes_deeper_service() -> None:
    """R3: 가설 서비스가 trace 경로(span)에 있고 그 trace 원인 귀속이 다른 서비스 → downstream_attributed."""
    attribution = finding(FindingKind.TRACE, "t1", "origin")
    caller_span = finding(FindingKind.SPAN, "t1/s1", "caller")
    origin_span = finding(FindingKind.SPAN, "t1/s2", "origin")
    elsewhere = finding(FindingKind.SPAN, "t9/s1", "bystander")
    findings = {f.evidence_id: f for f in (attribution, caller_span, origin_span, elsewhere)}

    victim = validate([Hypothesis("caller", "m", 0.95, (caller_span.evidence_id,))], findings)
    assert victim.checks[0].reason == DOWNSTREAM
    assert victim.checks[0].attribution_ids == (attribution.evidence_id,)
    assert victim.reason == INSUFFICIENT
    origin = validate([Hypothesis("origin", "m", 0.6, (origin_span.evidence_id,))], findings)
    assert origin.verdict_completed
    # 그 trace 경로 밖 서비스는 원인 위치 검사 대상 아님
    assert validate([Hypothesis("bystander", "m", 0.6, (elsewhere.evidence_id,))], findings).verdict_completed
    # 자기 귀속 trace가 따로 있으면 피해자로 단정하지 않음 (다중 원인)
    own = finding(FindingKind.TRACE, "t2", "caller")
    both = {**findings, own.evidence_id: own}
    assert validate([Hypothesis("caller", "m", 0.9, (own.evidence_id,))], both).verdict_completed


def test_validator_treats_caller_symptom_metrics_as_weak() -> None:
    """R3: 클라이언트 timeout 계열 지표(호출 측 증상)는 STRONG 아님 → 그것만으로 확정 금지."""
    timeout = Finding(FindingKind.METRIC, "m#CLIENT_TIMEOUT", frozenset({"caller"}), True, "s", symptom=True)
    findings = {timeout.evidence_id: timeout}
    result = validate([Hypothesis("caller", "m", 0.95, (timeout.evidence_id,))], findings)
    assert not timeout.strong and result.checks[0].reason == WEAK_ONLY and not result.verdict_completed
    assert Finding.from_dict(timeout.to_dict()) == timeout
    assert Finding.from_dict({k: v for k, v in timeout.to_dict().items() if k != "symptom"}).symptom is False


def test_validator_uses_rule_based_candidate_to_resolve_or_defer() -> None:
    """R4·R5: 후보 성립(STRONG ≥ 1, 원인 위치 통과) 시 후보 서비스 가설로 상충 해소, 1순위가 후보와 다르면 보류."""
    cand = finding(FindingKind.METRIC, "pool", "cand")
    other = finding(FindingKind.SPAN, "t5/s1", "other")
    cand_log = finding(FindingKind.LOG, "r/logs/c.log:1", "cand")
    findings = {f.evidence_id: f for f in (cand, other, cand_log)}

    def hyp(service: str, ref: str, confidence: float) -> Hypothesis:
        return Hypothesis(service, "m", confidence, (ref,))

    disagree = validate([hyp("other", other.evidence_id, 0.9)], findings, candidate="cand")
    assert disagree.reason == CANDIDATE_CONFLICT and not disagree.verdict_completed
    assert disagree.candidate.strong_ids == (cand.evidence_id,) and disagree.candidate.backed
    close = validate(
        [hyp("other", other.evidence_id, 0.9), hyp("cand", cand.evidence_id, 0.75)],
        findings,
        candidate="cand",
    )
    assert close.verdict_completed and close.chosen.hypothesis.service == "cand"
    far = validate(
        [hyp("other", other.evidence_id, 0.9), hyp("cand", cand.evidence_id, 0.5)], findings, candidate="cand"
    )
    assert far.reason == CANDIDATE_CONFLICT
    agree = validate(
        [hyp("cand", cand.evidence_id, 0.8), hyp("other", other.evidence_id, 0.8)], findings, candidate="cand"
    )
    assert agree.verdict_completed and agree.chosen.hypothesis.service == "cand"  # 상충 대신 후보로 해소
    # 후보 근거가 WEAK(로그)뿐 → 후보 불성립, 기존 규칙(상충·1순위)
    weak_only = {f.evidence_id: f for f in (other, cand_log)}
    plain = validate([hyp("other", other.evidence_id, 0.9)], weak_only, candidate="cand")
    assert plain.verdict_completed and not plain.candidate.backed


def test_validator_ignores_candidate_that_is_itself_a_victim() -> None:
    attribution = finding(FindingKind.TRACE, "t1", "origin")
    cand_span = finding(FindingKind.SPAN, "t1/s1", "cand")
    origin_span = finding(FindingKind.SPAN, "t1/s2", "origin")
    findings = {f.evidence_id: f for f in (attribution, cand_span, origin_span)}
    result = validate(
        [Hypothesis("origin", "m", 0.8, (attribution.evidence_id,))], findings, candidate="cand"
    )
    assert result.verdict_completed and result.candidate.attribution_ids == (attribution.evidence_id,)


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
    first, second = FaultInjector(profile, "k", 1), FaultInjector(profile, "k", 1)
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


def test_fault_injector_requires_explicit_attempt_and_profile_can_drop_kill() -> None:
    profile = FaultProfile.from_mapping(
        {"name": "k", "seed": 4, "tools": {"*": {"error_rate": 0.5}}, "process": {"kill_after_step": 2}}
    )
    with pytest.raises(TypeError):
        FaultInjector(profile, "k")  # type: ignore[call-arg]  # 기본 시도 번호 없음
    rest = profile.without_process_kill()
    assert rest.kill_after_step is None and "process" not in rest.to_mapping()
    assert rest.tools == profile.tools and rest.seed == profile.seed and rest.name == profile.name
    exits: list[int] = []
    FaultInjector(rest, "k", 1, exits.append).after_step(9)
    assert exits == []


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
        "FaultInjector(p, 'k', 1).after_step(1)\n"
        "print('not killed')\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)

    assert result.returncode == 137 and "not killed" not in result.stdout
