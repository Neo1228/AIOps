"""명령줄 진입점과 구성(composition root). 모든 명령은 시작 시 미적용 마이그레이션 적용.

python -m incident_intelligence ingest --runs-dir experiments/runs --run-id <run_id> [...]
python -m incident_intelligence collect-evidence --runs-dir experiments/runs --run-id <run_id> [...]
python -m incident_intelligence classify --method <a1|a2|a2-location|a4|a7> [--reset] [--text-min-score X]
python -m incident_intelligence export --method <method> --out <path.jsonl>
python -m incident_intelligence review list --method <method> [--decision NEW|REPEAT] [--pending]
python -m incident_intelligence review decide <judgment_id> [--outcome confirmed|rejected --reason TEXT]
python -m incident_intelligence collect-changes [--runs-dir experiments/runs --run-id <run_id>] [--ssm-endpoint-url URL]
python -m incident_intelligence rank-changes --method <b0|b1> [--window-seconds 300] --out <path.jsonl>
"""

import argparse
import collections
import collections.abc
import getpass
import json
import sys
from pathlib import Path
from typing import TextIO
from uuid import UUID

import psycopg

from incident_intelligence.change_tracking.adapters.postgres_change_repository import PostgresChangeRepository
from incident_intelligence.change_tracking.adapters.run_change_log import RunChangeLogReader
from incident_intelligence.change_tracking.adapters.ssm_parameter_history import (
    DEFAULT_PATH,
    SsmParameterHistoryReader,
)
from incident_intelligence.change_tracking.application.collect_changes import CollectChanges
from incident_intelligence.change_tracking.application.rank_changes import (
    DEFAULT_WINDOW_SECONDS,
    RankChanges,
    export_record,
)
from incident_intelligence.change_tracking.domain.ranking import ChangeRankingMethod
from incident_intelligence.correlation.adapters.postgres_incident_repository import PostgresIncidentRepository
from incident_intelligence.correlation.adapters.postgres_judgment_repository import PostgresJudgmentRepository
from incident_intelligence.correlation.application.classify_events import (
    DEFAULT_TEXT_MIN_SCORE,
    ClassifyEvents,
    RunOrderError,
)
from incident_intelligence.correlation.application.export_judgments import export_judgments
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.evidence.adapters.otlp_trace_file import OtlpTraceFileReader
from incident_intelligence.evidence.adapters.postgres_evidence_repository import PostgresEvidenceRepository
from incident_intelligence.evidence.adapters.prometheus_snapshot_directory import PrometheusSnapshotDirectory
from incident_intelligence.evidence.application.collect_evidence import CollectEvidence
from incident_intelligence.evidence.domain.evidence import EvidenceKind
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.ingestion.adapters.run_directory import RunDirectoryReader
from incident_intelligence.ingestion.application.ingest_run import IngestRun
from incident_intelligence.persistence.database import connect
from incident_intelligence.persistence.schema_migrator import migrate
from incident_intelligence.retrieval.adapters.postgres_exact_fingerprint_incident_matcher import (
    PostgresExactFingerprintIncidentMatcher,
)
from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (
    PostgresFullTextIncidentMatcher,
)
from incident_intelligence.review.adapters.postgres_review_repository import PostgresReviewRepository
from incident_intelligence.review.application.record_review import (
    REVIEWABLE_DECISIONS,
    RecordReview,
    ReviewContext,
    ReviewRejectedError,
)
from incident_intelligence.review.domain.review import ReviewOutcome

METHODS = [method.value for method in FingerprintMethod]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="incident_intelligence", description="Incident Intelligence")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("migrate", help="미적용 스키마 마이그레이션 적용")

    ingest = commands.add_parser("ingest", help="관측 디렉터리의 오류 Event 수집 (멱등)")
    ingest.add_argument("--runs-dir", type=Path, required=True)
    ingest.add_argument("--run-id", dest="run_ids", action="extend", nargs="+", required=True)

    collect = commands.add_parser(
        "collect-evidence", help="수집한 오류 Event의 원인 후보·근거 수집 (trace·지표 스냅샷, 실행별 교체)"
    )
    collect.add_argument("--runs-dir", type=Path, required=True)
    collect.add_argument("--run-id", dest="run_ids", action="extend", nargs="+", required=True)

    classify = commands.add_parser("classify", help="미판정 run의 반복 판정 (run 시작 시각 순)")
    classify.add_argument("--method", choices=METHODS, required=True)
    classify.add_argument(
        "--reset", action="store_true", help="해당 방식의 판정·Incident 삭제 후 전체 재판정"
    )
    classify.add_argument(
        "--text-min-score",
        type=float,
        default=DEFAULT_TEXT_MIN_SCORE,
        help=f"a4 REPEAT 최소 전문 검색 점수 (기본 {DEFAULT_TEXT_MIN_SCORE}, 임계값 실험용)",
    )

    export = commands.add_parser("export", help="판정 JSONL 내보내기 (Phase 1 공유 계약)")
    export.add_argument("--method", choices=METHODS, required=True)
    export.add_argument("--out", type=Path, required=True)

    changes = commands.add_parser(
        "collect-changes",
        help="변경 기록 수집: 실행별 changes.jsonl, SSM 파라미터 이력 (같은 변경 1건 저장, 멱등)",
    )
    changes.add_argument("--runs-dir", type=Path)
    changes.add_argument("--run-id", dest="run_ids", action="extend", nargs="+", default=[])
    changes.add_argument(
        "--ssm-endpoint-url", help="SSM 이력 수집 주소 (예: http://127.0.0.1:4566, 로컬 Floci)"
    )
    changes.add_argument("--ssm-path", default=DEFAULT_PATH, help=f"SSM 이력 수집 경로 (기본 {DEFAULT_PATH})")

    rank = commands.add_parser("rank-changes", help="a7 Incident별 후보 변경 순위 JSONL 내보내기")
    rank.add_argument("--method", choices=[m.value for m in ChangeRankingMethod], required=True)
    rank.add_argument(
        "--window-seconds",
        type=float,
        default=DEFAULT_WINDOW_SECONDS,
        help=f"후보 구간 [Incident 시작 − W, Incident 시작] 길이 (기본 {DEFAULT_WINDOW_SECONDS:g})",
    )
    rank.add_argument("--out", type=Path, required=True)

    review = commands.add_parser("review", help="담당자 검토")
    review_commands = review.add_subparsers(dest="review_command", required=True)
    listing = review_commands.add_parser("list", help="NEW·REPEAT 판정 목록과 검토 결과")
    listing.add_argument("--method", choices=METHODS, required=True)
    listing.add_argument("--decision", choices=[d.value for d in REVIEWABLE_DECISIONS])
    listing.add_argument("--pending", action="store_true", help="미검토 판정만")
    decide = review_commands.add_parser("decide", help="판정 1건 확정·기각. 미지정 값은 대화형 입력")
    decide.add_argument("judgment_id", type=UUID)
    decide.add_argument("--outcome", choices=["confirmed", "rejected"])
    decide.add_argument("--reason")
    decide.add_argument("--reviewer", default=getpass.getuser())
    return parser


def main(argv: list[str] | None = None, stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    args = build_parser().parse_args(argv)
    out = stdout or sys.stdout
    try:
        with connect() as connection:
            for applied in migrate(connection):
                print(f"migrated V{applied.version} {applied.description}", file=out)
            return _dispatch(args, connection, stdin or sys.stdin, out)
    except (RunOrderError, ReviewRejectedError, FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except psycopg.errors.ForeignKeyViolation:
        print("error: 검토 기록이 있는 판정은 삭제 불가 (classify --reset 거부)", file=sys.stderr)
        return 2
    except psycopg.OperationalError as error:
        print(f"error: PostgreSQL 연결 실패 ({error})", file=sys.stderr)
        return 3
    except ConnectionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 3


def _dispatch(args: argparse.Namespace, connection: psycopg.Connection, stdin: TextIO, out: TextIO) -> int:
    match args.command:
        case "migrate":
            return 0
        case "ingest":
            return _ingest(args, connection, out)
        case "collect-evidence":
            return _collect_evidence(args, connection, out)
        case "classify":
            return _classify(args, connection, out)
        case "export":
            return _export(args, connection, out)
        case "review":
            return _review(args, connection, stdin, out)
        case "collect-changes":
            return _collect_changes(args, connection, out)
        case "rank-changes":
            return _rank_changes(args, connection, out)
    raise AssertionError(args.command)


def _collect_changes(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    if args.run_ids and args.runs_dir is None:
        raise ValueError("--run-id에는 --runs-dir 필요")
    if not args.run_ids and not args.ssm_endpoint_url:
        raise ValueError("--run-id 또는 --ssm-endpoint-url 중 하나 이상 필요")
    use_case = CollectChanges(PostgresChangeRepository(connection), connection.transaction)
    if args.run_ids:
        reader = RunChangeLogReader(args.runs_dir)
        for run_id in args.run_ids:
            changes = reader.read_changes(run_id)
            if changes is None:
                print(f"{run_id}: changes=absent", file=out)
                continue
            report = use_case.execute(changes)
            print(
                f"{run_id}: changes={report.read} inserted={report.inserted} duplicates={report.duplicates}",
                file=out,
            )
    if args.ssm_endpoint_url:
        report = use_case.execute(
            SsmParameterHistoryReader(args.ssm_endpoint_url, args.ssm_path).read_changes()
        )
        print(
            f"ssm-history {args.ssm_path}: versions={report.read} inserted={report.inserted} "
            f"duplicates={report.duplicates}",
            file=out,
        )
    return 0


def _rank_changes(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    method = ChangeRankingMethod(args.method)
    use_case = RankChanges(
        PostgresJudgmentRepository(connection),
        PostgresEvidenceRepository(connection),
        PostgresChangeRepository(connection),
    )
    rankings = use_case.execute(method, args.window_seconds)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as handle:
        for ranking in rankings:
            handle.write(json.dumps(export_record(ranking), ensure_ascii=False) + "\n")
    with_candidates = sum(1 for ranking in rankings if ranking.candidates)
    print(
        f"{method}: incidents={len(rankings)} with_candidates={with_candidates} "
        f"window_seconds={args.window_seconds:g} → {args.out}",
        file=out,
    )
    return 0


def _ingest(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    reader = RunDirectoryReader(args.runs_dir)
    use_case = IngestRun(PostgresEventRepository(connection))
    for run_id in args.run_ids:
        report = use_case.execute(reader.read(run_id))
        print(
            f"{report.run_id}: log_lines={report.log_lines} unparsed_log_lines={report.unparsed_log_lines} "
            f"load_records={report.load_records} error_events={report.error_events} "
            f"inserted={report.inserted} duplicates={report.duplicates}",
            file=out,
        )
    return 0


def _collect_evidence(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    use_case = CollectEvidence(
        events=PostgresEventRepository(connection),
        traces=OtlpTraceFileReader(args.runs_dir),
        metrics=PrometheusSnapshotDirectory(args.runs_dir),
        evidence=PostgresEvidenceRepository(connection),
        transaction=connection.transaction,
    )
    for run_id in args.run_ids:
        report = use_case.execute(run_id)
        kinds = " ".join(f"{kind.value}={report.kinds.get(kind, 0)}" for kind in EvidenceKind)
        reasons = ",".join(f"{reason}:{count}" for reason, count in sorted(report.absence_reasons.items()))
        traces = report.traces if report.traces is not None else "-"
        print(
            f"{run_id}: events={report.events} traces={traces} {kinds} time_matched={report.time_matched} "
            f"absence={reasons or '-'}",
            file=out,
        )
    return 0


def _counts(method: FingerprintMethod, counts: collections.abc.Mapping[Decision, int]) -> str:
    """판단 보류(DEFERRED)는 근거 사용 방식만 표시 (Phase 1 방식 출력 유지)."""
    shown = [d for d in Decision if d is not Decision.DEFERRED or method.uses_evidence]
    return " ".join(f"{decision.value}={counts.get(decision, 0)}" for decision in shown)


def _classify(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    method = FingerprintMethod(args.method)
    use_case = ClassifyEvents(
        events=PostgresEventRepository(connection),
        incidents=PostgresIncidentRepository(connection),
        matcher=PostgresExactFingerprintIncidentMatcher(connection),
        judgments=PostgresJudgmentRepository(connection),
        transaction=connection.transaction,
        evidence=PostgresEvidenceRepository(connection),
        text_matcher=PostgresFullTextIncidentMatcher(connection),
        text_min_score=args.text_min_score,
    )
    if args.reset:
        use_case.reset(method)
    report = use_case.execute(method)
    print(
        f"{method}: runs={len(report.runs)} incidents={report.incidents} {_counts(method, report.decisions)}",
        file=out,
    )
    return 0


def _export(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    method = FingerprintMethod(args.method)
    records = export_judgments(PostgresJudgmentRepository(connection), method)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    decisions = collections.Counter(Decision(record["decision"]) for record in records)
    counts = _counts(method, decisions)
    fingerprints = len({record["fingerprint"] for record in records})
    print(
        f"{method}: events={len(records)} {counts} distinct_fingerprints={fingerprints} → {args.out}",
        file=out,
    )
    return 0


def _review(args: argparse.Namespace, connection: psycopg.Connection, stdin: TextIO, out: TextIO) -> int:
    use_case = RecordReview(PostgresJudgmentRepository(connection), PostgresReviewRepository(connection))
    if args.review_command == "list":
        decisions = frozenset({Decision(args.decision)}) if args.decision else REVIEWABLE_DECISIONS
        listings = use_case.list_judgments(FingerprintMethod(args.method), decisions)
        for listing in listings:
            if args.pending and listing.review is not None:
                continue
            judged = listing.judged
            outcome = listing.review.outcome.value if listing.review else "PENDING"
            print(
                f"{judged.judgment_id}  {judged.decision.value:<6}  {outcome:<9}  {judged.run_id}  "
                f"{judged.service}  {judged.error_code or '-'}  {judged.fingerprint[:80]}",
                file=out,
            )
        reviewed = [listing.review for listing in listings if listing.review is not None]
        print(f"total={len(listings)} reviewed={len(reviewed)}", file=out)
        return 0
    context = use_case.begin(args.judgment_id)
    _print_context(context, out)
    outcome = args.outcome or _prompt("outcome (confirmed/rejected): ", stdin, out)
    reason = args.reason or _prompt("reason: ", stdin, out)
    review = use_case.complete(context, ReviewOutcome(outcome.strip().upper()), reason, args.reviewer)
    print(
        f"review {review.review_id}: {review.outcome.value} duration_s={review.duration.total_seconds():.3f}",
        file=out,
    )
    return 0


def _print_context(context: ReviewContext, out: TextIO) -> None:
    judged = context.judged
    print(f"judgment   {judged.judgment_id} ({judged.method.value} {judged.decision.value})", file=out)
    print(f"event      {judged.run_id} {judged.source} {judged.observed_at.isoformat()}", file=out)
    print(f"service    {judged.service}  error_code={judged.error_code or '-'}", file=out)
    print(f"message    {judged.message}", file=out)
    print(f"fingerprint {judged.fingerprint}", file=out)
    if context.past is not None:
        past = context.past
        print(f"repeat_of  {judged.repeat_of} ({past.run_id} {past.source})", file=out)
        print(f"past       {past.message}", file=out)


def _prompt(label: str, stdin: TextIO, out: TextIO) -> str:
    print(label, end="", file=out, flush=True)
    answer = stdin.readline()
    if not answer:
        raise ReviewRejectedError("입력 종료: 검토 미기록")
    return answer.strip()
