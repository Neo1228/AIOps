"""명령줄 진입점과 구성(composition root). 모든 명령은 시작 시 미적용 마이그레이션 적용.

python -m incident_intelligence ingest --runs-dir experiments/runs --run-id <run_id> [...]
python -m incident_intelligence classify --method <a1|a2|a2-location> [--reset]
python -m incident_intelligence export --method <method> --out <path.jsonl>
python -m incident_intelligence review list --method <method> [--decision NEW|REPEAT] [--pending]
python -m incident_intelligence review decide <judgment_id> [--outcome confirmed|rejected --reason TEXT]
"""

import argparse
import collections
import getpass
import json
import sys
from pathlib import Path
from typing import TextIO
from uuid import UUID

import psycopg

from incident_intelligence.correlation.adapters.postgres_incident_repository import PostgresIncidentRepository
from incident_intelligence.correlation.adapters.postgres_judgment_repository import PostgresJudgmentRepository
from incident_intelligence.correlation.application.classify_events import ClassifyEvents, RunOrderError
from incident_intelligence.correlation.application.export_judgments import export_judgments
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.ingestion.adapters.run_directory import RunDirectoryReader
from incident_intelligence.ingestion.application.ingest_run import IngestRun
from incident_intelligence.persistence.database import connect
from incident_intelligence.persistence.schema_migrator import migrate
from incident_intelligence.retrieval.adapters.postgres_exact_fingerprint_incident_matcher import (
    PostgresExactFingerprintIncidentMatcher,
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
    parser = argparse.ArgumentParser(
        prog="incident_intelligence", description="Incident Intelligence Phase 1"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("migrate", help="미적용 스키마 마이그레이션 적용")

    ingest = commands.add_parser("ingest", help="관측 디렉터리의 오류 Event 수집 (멱등)")
    ingest.add_argument("--runs-dir", type=Path, required=True)
    ingest.add_argument("--run-id", dest="run_ids", action="extend", nargs="+", required=True)

    classify = commands.add_parser("classify", help="미판정 run의 반복 판정 (run 시작 시각 순)")
    classify.add_argument("--method", choices=METHODS, required=True)
    classify.add_argument(
        "--reset", action="store_true", help="해당 방식의 판정·Incident 삭제 후 전체 재판정"
    )

    export = commands.add_parser("export", help="판정 JSONL 내보내기 (Phase 1 공유 계약)")
    export.add_argument("--method", choices=METHODS, required=True)
    export.add_argument("--out", type=Path, required=True)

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


def _dispatch(args: argparse.Namespace, connection: psycopg.Connection, stdin: TextIO, out: TextIO) -> int:
    match args.command:
        case "migrate":
            return 0
        case "ingest":
            return _ingest(args, connection, out)
        case "classify":
            return _classify(args, connection, out)
        case "export":
            return _export(args, connection, out)
        case "review":
            return _review(args, connection, stdin, out)
    raise AssertionError(args.command)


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


def _classify(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    method = FingerprintMethod(args.method)
    use_case = ClassifyEvents(
        events=PostgresEventRepository(connection),
        incidents=PostgresIncidentRepository(connection),
        matcher=PostgresExactFingerprintIncidentMatcher(connection),
        judgments=PostgresJudgmentRepository(connection),
        transaction=connection.transaction,
    )
    if args.reset:
        use_case.reset(method)
    report = use_case.execute(method)
    counts = " ".join(f"{decision.value}={count}" for decision, count in report.decisions.items())
    print(f"{method}: runs={len(report.runs)} incidents={report.incidents} {counts}", file=out)
    return 0


def _export(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    method = FingerprintMethod(args.method)
    records = export_judgments(PostgresJudgmentRepository(connection), method)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    decisions = collections.Counter(record["decision"] for record in records)
    counts = " ".join(f"{decision.value}={decisions.get(decision.value, 0)}" for decision in Decision)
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
