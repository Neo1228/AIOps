"""CLI 구성 루트: 인자 검증, 명령 흐름, 종료 코드(0 성공, 2 입력·규칙 오류, 3 DB 연결 실패).

PostgreSQL 어댑터 자리에 테스트 대역 주입. 실제 DB 경유 흐름은 `integration/test_cli_postgres.py`.
"""

import contextlib
import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from factories import FIXTURE_RUNS
from in_memory_correlation import InMemoryIncidentRepository, InMemoryJudgmentRepository
from in_memory_ingestion import InMemoryEventRepository
from in_memory_knowledge import InMemoryKnowledgeRepository
from in_memory_review import InMemoryReviewRepository

from incident_intelligence import cli
from incident_intelligence.correlation.application.classify_events import RunOrderError
from incident_intelligence.correlation.application.export_judgments import EXPORT_FIELDS
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    KnowledgeEntry,
    KnowledgeKind,
    KnowledgeStatus,
    SourceInvestigation,
)
from incident_intelligence.persistence.schema_migrator import Migration
from incident_intelligence.review.application.record_review import ReviewRejectedError
from incident_intelligence.review.domain.review import ReviewOutcome

FIXTURE_ARGS = ["ingest", "--runs-dir", str(FIXTURE_RUNS), "--run-id", "r-fixture-a", "r-fixture-b"]


@pytest.fixture
def wired(monkeypatch):
    """연결·마이그레이션·PostgreSQL 어댑터를 테스트 대역으로 교체."""
    events = InMemoryEventRepository()
    incidents = InMemoryIncidentRepository()
    judgments = InMemoryJudgmentRepository(events)
    reviews = InMemoryReviewRepository(judgments)
    connection = SimpleNamespace(transaction=contextlib.nullcontext)
    monkeypatch.setattr(cli, "connect", lambda: contextlib.nullcontext(connection))
    monkeypatch.setattr(cli, "migrate", lambda _connection: [])
    monkeypatch.setattr(cli, "PostgresEventRepository", lambda _connection: events)
    monkeypatch.setattr(cli, "PostgresIncidentRepository", lambda _connection: incidents)
    monkeypatch.setattr(cli, "PostgresExactFingerprintIncidentMatcher", lambda _connection: incidents)
    monkeypatch.setattr(cli, "PostgresJudgmentRepository", lambda _connection: judgments)
    monkeypatch.setattr(cli, "PostgresReviewRepository", lambda _connection: reviews)
    return SimpleNamespace(events=events, judgments=judgments, reviews=reviews)


def run(argv: list[str], stdin: str = "") -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(argv, stdin=io.StringIO(stdin), stdout=out)
    return code, out.getvalue()


def classified(wired) -> dict[Decision, list]:
    assert run(FIXTURE_ARGS)[0] == 0
    assert run(["classify", "--method", "a2"])[0] == 0
    by_decision: dict[Decision, list] = {decision: [] for decision in Decision}
    for judged in wired.judgments.list_judged_events(FingerprintMethod.A2):
        by_decision[judged.decision].append(judged)
    return by_decision


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["classify"],
        ["classify", "--method", "a3"],
        ["export", "--method", "a2"],
        ["ingest", "--runs-dir", "runs"],
        ["review"],
        ["review", "list", "--method", "a2", "--decision", "ATTACHED"],
        ["review", "decide", "not-a-uuid"],
        ["review", "decide", str(uuid4()), "--outcome", "maybe"],
        ["investigate", "--mode", "safe"],
        ["investigate", "--run", "r-1", "--mode", "careful"],
        ["investigate", "--run", "r-1", "--incident", str(uuid4()), "--mode", "a0"],
        ["investigations"],
        ["investigations", "show", "not-a-uuid"],
        ["investigate", "--run", "r-1", "--mode", "safe", "--knowledge", "everything"],
        ["knowledge"],
        ["knowledge", "extract"],
        ["knowledge", "review"],
        ["knowledge", "review", str(uuid4()), "--outcome", "maybe"],
        ["knowledge", "export", "--status", "ACTIVE", "--out", "x.jsonl"],
    ],
)
def test_parser_exits_2_before_connecting_when_arguments_are_invalid(argv, monkeypatch):
    monkeypatch.setattr(cli, "connect", lambda: pytest.fail("인자 오류인데 DB 연결 시도"))

    with pytest.raises(SystemExit) as exited:
        cli.main(argv)

    assert exited.value.code == 2


def test_rrf_merge_ranks_documents_in_both_lists_first():
    from types import SimpleNamespace

    from incident_intelligence.cli import _rrf_merge

    def match(key: str):
        return SimpleNamespace(incident=SimpleNamespace(incident_id=key))

    merged = _rrf_merge([match("a"), match("b")], [match("b"), match("c")], 2)
    assert [item.incident.incident_id for item in merged] == ["b", "a"]


def test_parser_collects_run_ids_when_flag_is_repeated():
    args = cli.build_parser().parse_args(["ingest", "--runs-dir", "d", "--run-id", "a", "b", "--run-id", "c"])

    assert args.run_ids == ["a", "b", "c"]


def test_investigate_parser_defaults_to_local_llm_provider_and_agent_limits():
    args = cli.build_parser().parse_args(
        [
            "investigate",
            "--run",
            "r-1",
            "r-2",
            "--mode",
            "a0",
            "--fault-profile",
            "fault-profiles/trace-drop.toml",
        ]
    )

    assert args.investigate_run_ids == ["r-1", "r-2"] and args.mode == "a0"
    assert args.llm_base_url == "http://127.0.0.1:11435/v1" and args.model == "qwen2.5:3b"
    assert args.max_rounds == 3 and args.lease_seconds == 120.0


def test_investigate_parser_defaults_to_no_knowledge():
    parser = cli.build_parser()
    default = parser.parse_args(["investigate", "--run", "r-1", "--mode", "safe"])
    chosen = parser.parse_args(
        ["investigate", "--run", "r-1", "--mode", "safe", "--knowledge", "strategies+refutations"]
    )

    assert default.knowledge == "none" and chosen.knowledge == "strategies+refutations"


def test_knowledge_review_applies_decision_file_lists_and_exports(monkeypatch, tmp_path):
    repository = InMemoryKnowledgeRepository()
    signature = IncidentSignature("CODE | message", "usage-service", "POST /v1/quota", "timeout")
    now = datetime(2026, 11, 29, tzinfo=UTC)
    source = SourceInvestigation(uuid4(), "r-1", uuid4(), now, "train", "usage-service")
    content = {"root_cause": {"service": "usage-service", "mechanism": "pool"}, "cited_evidence_kinds": []}
    item = KnowledgeEntry(
        uuid4(),
        KnowledgeKind.EPISODE,
        "k",
        1,
        KnowledgeStatus.CANDIDATE,
        signature,
        content,
        (source,),
        now,
        now,
    )
    repository.add(item)
    monkeypatch.setattr(cli, "connect", lambda: contextlib.nullcontext(SimpleNamespace()))
    monkeypatch.setattr(cli, "migrate", lambda _connection: [])
    monkeypatch.setattr(cli, "PostgresKnowledgeRepository", lambda _connection: repository)
    decisions = tmp_path / "decisions.jsonl"
    decision = {"knowledge_id": str(item.knowledge_id), "version": 1, "outcome": "APPROVED"}
    decisions.write_text(json.dumps({**decision, "reviewer": "train-reviewer", "reason": "ok"}) + "\n")

    code, out = run(["knowledge", "review", "--decisions", str(decisions)])
    listed = run(["knowledge", "list", "--status", "APPROVED"])[1]
    exported = run(["knowledge", "export", "--out", str(tmp_path / "k.jsonl")])
    missing = cli.main(["knowledge", "review", str(item.knowledge_id), "--outcome", "rejected"])

    assert code == 0 and json.loads(out) == {"applied": {"APPROVED": 1}, "refused": {}}
    assert str(item.knowledge_id) in listed and "APPROVED" in listed
    assert exported[0] == 0 and json.loads((tmp_path / "k.jsonl").read_text())["status"] == "APPROVED"
    assert missing == 2  # --reason 누락


def test_recover_parser_scopes_resume_by_label():
    parser = cli.build_parser()
    scoped = parser.parse_args(["investigations", "recover", "--resume", "--label", "p4-safe-kill"])
    unscoped = parser.parse_args(["investigations", "recover", "--resume"])

    assert scoped.resume and scoped.label == "p4-safe-kill"
    assert unscoped.label is None


def test_exit_code_is_3_when_postgres_is_unreachable(monkeypatch, capsys):
    def refuse():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(cli, "connect", refuse)

    assert cli.main(["migrate"]) == 3
    assert "PostgreSQL 연결 실패" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (RunOrderError("run order"), "run order"),
        (ReviewRejectedError("rejected"), "rejected"),
        (FileNotFoundError("missing"), "missing"),
        (ValueError("bad value"), "bad value"),
        (psycopg.errors.ForeignKeyViolation("fk"), "classify --reset 거부"),
    ],
)
def test_exit_code_is_2_when_command_fails_with_input_or_rule_error(
    error, message, wired, monkeypatch, capsys
):
    def fail(*_args):
        raise error

    monkeypatch.setattr(cli, "_dispatch", fail)

    assert cli.main(["migrate"]) == 2
    assert message in capsys.readouterr().err


def test_migrate_prints_applied_versions_when_migrations_are_pending(wired, monkeypatch):
    monkeypatch.setattr(cli, "migrate", lambda _connection: [Migration(1, "observation_event", "SELECT 1")])

    assert run(["migrate"]) == (0, "migrated V1 observation_event\n")


def test_ingest_exits_2_when_run_directory_is_missing(wired, tmp_path, capsys):
    code, _ = run(["ingest", "--runs-dir", str(tmp_path), "--run-id", "r-absent"])

    assert code == 2
    assert "관측 디렉터리 부재" in capsys.readouterr().err


def test_ingest_reports_duplicates_when_run_is_ingested_twice(wired):
    _, first = run(FIXTURE_ARGS)
    _, second = run(FIXTURE_ARGS)

    assert [line.split(":")[0] for line in first.splitlines()] == ["r-fixture-a", "r-fixture-b"]
    assert all("duplicates=0" in line for line in first.splitlines())
    assert all(" inserted=0 " in line for line in second.splitlines())


def test_classify_and_export_write_one_record_per_event_with_decision_counts(wired, tmp_path):
    run(FIXTURE_ARGS)
    out = tmp_path / "nested" / "a2.jsonl"

    classify_code, classify_output = run(["classify", "--method", "a2"])
    export_code, export_output = run(["export", "--method", "a2", "--out", str(out)])

    assert classify_code == export_code == 0
    assert classify_output == "a2: runs=2 incidents=6 NEW=4 REPEAT=2 ATTACHED=4 IGNORED=1\n"
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 11
    assert all(tuple(record) == EXPORT_FIELDS for record in records)
    assert export_output.startswith(
        "a2: events=11 NEW=4 REPEAT=2 ATTACHED=4 IGNORED=1 distinct_fingerprints="
    )


def test_review_decide_records_outcome_when_options_are_given(wired):
    repeat = classified(wired)[Decision.REPEAT][0]

    code, output = run(
        ["review", "decide", str(repeat.judgment_id), "--outcome", "confirmed", "--reason", "same cause"]
    )

    assert code == 0
    review = wired.reviews.find_by_judgment(repeat.judgment_id)
    assert review is not None and review.outcome is ReviewOutcome.CONFIRMED and review.reason == "same cause"
    assert f"repeat_of  {repeat.repeat_of}" in output
    assert f"review {review.review_id}: CONFIRMED duration_s=" in output


def test_review_decide_prompts_for_missing_outcome_and_reason(wired):
    new = classified(wired)[Decision.NEW][0]

    code, output = run(
        ["review", "decide", str(new.judgment_id), "--reviewer", "oncall"], "rejected\nedge only\n"
    )

    assert code == 0
    assert "outcome (confirmed/rejected): reason: " in output
    review = wired.reviews.find_by_judgment(new.judgment_id)
    assert review is not None
    assert (review.outcome, review.reason, review.reviewer) == (ReviewOutcome.REJECTED, "edge only", "oncall")


def test_review_decide_exits_2_without_recording_when_input_ends(wired):
    new = classified(wired)[Decision.NEW][0]

    code, _ = run(["review", "decide", str(new.judgment_id)], "confirmed\n")

    assert code == 2
    assert wired.reviews.find_by_judgment(new.judgment_id) is None


@pytest.mark.parametrize("decision", [Decision.ATTACHED, Decision.IGNORED])
def test_review_decide_exits_2_when_judgment_is_not_reviewable(decision, wired):
    judged = classified(wired)[decision][0]

    code, _ = run(["review", "decide", str(judged.judgment_id), "--outcome", "confirmed", "--reason", "x"])

    assert code == 2


def test_review_decide_exits_2_when_judgment_is_already_reviewed(wired):
    new = classified(wired)[Decision.NEW][0]
    argv = ["review", "decide", str(new.judgment_id), "--outcome", "confirmed", "--reason", "x"]

    assert run(argv)[0] == 0
    assert run(argv)[0] == 2
    assert len(wired.reviews.reviews) == 1


def test_review_list_hides_reviewed_judgments_when_pending_only(wired):
    new = classified(wired)[Decision.NEW][0]
    run(["review", "decide", str(new.judgment_id), "--outcome", "confirmed", "--reason", "x"])

    _, listed = run(["review", "list", "--method", "a2"])
    _, pending = run(["review", "list", "--method", "a2", "--pending"])
    _, repeats = run(["review", "list", "--method", "a2", "--decision", "REPEAT"])

    assert listed.splitlines()[-1] == "total=6 reviewed=1"
    assert str(new.judgment_id) in listed and str(new.judgment_id) not in pending
    assert len(pending.splitlines()) == 1 + 5
    assert repeats.splitlines()[-1] == "total=2 reviewed=0"
