"""명령줄 진입점과 구성(composition root). 모든 명령은 시작 시 미적용 마이그레이션 적용.

python -m incident_intelligence ingest --runs-dir experiments/runs --run-id <run_id> [...]
python -m incident_intelligence collect-evidence --runs-dir experiments/runs --run-id <run_id> [...]
python -m incident_intelligence classify --method <a1|a2|a2-location|a4|a7> [--reset] [--text-min-score X]
python -m incident_intelligence export --method <method> --out <path.jsonl>
python -m incident_intelligence review list --method <method> [--decision NEW|REPEAT] [--pending]
python -m incident_intelligence review decide <judgment_id> [--outcome confirmed|rejected --reason TEXT]
python -m incident_intelligence collect-changes [--runs-dir experiments/runs --run-id <run_id>] [--ssm-endpoint-url URL]
python -m incident_intelligence rank-changes --method <b0|b1> [--window-seconds 300] --out <path.jsonl>
python -m incident_intelligence investigate (--incident <id> ... | --run <run_id> ...) --mode <safe|safe-nocand|a0>
    [--fault-profile <toml>] [--knowledge none|episodes|strategies|strategies+refutations] [--label L] [--out <path.jsonl>]
python -m incident_intelligence investigations recover [--resume [--label L]]
python -m incident_intelligence investigations export [--label L] --out <path.jsonl>
python -m incident_intelligence investigations show <investigation_id>
python -m incident_intelligence knowledge extract --label <investigation label>
python -m incident_intelligence knowledge list [--status CANDIDATE|APPROVED|REJECTED] [--kind EPISODE|STRATEGY|REFUTATION]
python -m incident_intelligence knowledge export [--status S] [--kind K] --out <path.jsonl>
python -m incident_intelligence knowledge review (<knowledge_id> --outcome approved|rejected --reason TEXT | --decisions <jsonl>)
python -m incident_intelligence alerts work --owner <id> [--lease-seconds 5] [--max-attempts 3] [--poll-interval 0.05]
    [--kill-on-analysis N] [--write-failure-rate R] [--idle-exit-seconds S]
python -m incident_intelligence alerts reprocess-dlq
python -m incident_intelligence alerts status
python -m incident_intelligence monitor (watch|work|export) [...]  (`monitor_cli.py`)
python -m incident_intelligence remediation (list|approve|reject|export) [...]  (`remediation_cli.py`)
"""

import argparse
import collections
import collections.abc
import getpass
import json
import os
import signal
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TextIO
from uuid import UUID

import psycopg

from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.fault_injection import (
    WorkerFaultInjector,
    WorkerFaultProfile,
)
from incident_intelligence.alert_processing.application.work_queue import (
    DEFAULT_MAX_ATTEMPTS,
    AlertWorker,
    WorkOutcome,
)
from incident_intelligence.alert_processing.domain.analysis import GroupAnalysis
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
from incident_intelligence.investigation.adapters.fault_profile_file import read_fault_profile
from incident_intelligence.investigation.adapters.openai_compatible_chat_model import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_SEED,
    OpenAiCompatibleChatModel,
)
from incident_intelligence.investigation.adapters.postgres_investigation_repository import (
    PostgresInvestigationRepository,
)
from incident_intelligence.investigation.application.build_context import BuildContext
from incident_intelligence.investigation.application.export_investigations import (
    export_investigations,
)
from incident_intelligence.investigation.application.planner import Planner
from incident_intelligence.investigation.application.run_investigation import (
    DEFAULT_LEASE_SECONDS,
    DEFAULT_MAX_ROUNDS,
    AgentSettings,
    RecoverInvestigations,
    RunInvestigation,
)
from incident_intelligence.investigation.application.tools import (
    DEFAULT_TIMEOUT_SECONDS,
    ChangeCandidatesTool,
    LogSearchTool,
    MetricSignalsTool,
    ToolExecutor,
    TraceSpanPathTool,
)
from incident_intelligence.investigation.domain.investigation import Investigation, InvestigationMode
from incident_intelligence.investigation.domain.knowledge_hint import KnowledgeMode
from incident_intelligence.investigation.domain.plan import planner_output_schema
from incident_intelligence.knowledge.adapters.postgres_knowledge_repository import PostgresKnowledgeRepository
from incident_intelligence.knowledge.application.export_knowledge import export_knowledge
from incident_intelligence.knowledge.application.extract_knowledge import ExtractKnowledge
from incident_intelligence.knowledge.application.retrieve_knowledge import RetrieveKnowledge
from incident_intelligence.knowledge.application.review_knowledge import (
    OUTCOMES,
    ReviewDecision,
    ReviewKnowledge,
)
from incident_intelligence.knowledge.domain.knowledge import KnowledgeKind, KnowledgeStatus
from incident_intelligence.monitor_cli import add_monitor_parser, run_monitor
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.automation_kpi import compute
from incident_intelligence.persistence.database import connect
from incident_intelligence.persistence.schema_migrator import migrate
from incident_intelligence.remediation_cli import add_remediation_parser, run_remediation_command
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
    parser = argparse.ArgumentParser(
        prog="incident_intelligence",
        description="Incident Intelligence: 장애 대응 운영 자동화 (감지·분류·분석·조치)",
    )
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

    search = commands.add_parser(
        "search",
        help="Bedrock Knowledge Base 과거 Incident 검색. BEDROCK_KNOWLEDGE_BASE_ID 필요",
    )
    _add_search_arguments(search)
    search_pg = commands.add_parser(
        "search-pg",
        help="PostgreSQL 오프라인 평가용 Incident 검색 (전문·벡터·하이브리드)",
    )
    _add_search_arguments(search_pg)
    search_pg.add_argument(
        "--matcher",
        choices=("fulltext", "vector", "hybrid"),
        default="fulltext",
        help="vector = 임베딩 단독, hybrid = 전문+임베딩 RRF (hybrid는 전문 검색 비용 포함)",
    )
    embedding = commands.add_parser("embed-documents", help="Incident 문서 임베딩 채우기 (pgvector, Ollama)")
    embedding.add_argument("--method", choices=METHODS, default=FingerprintMethod.A4.value)
    embedding.add_argument("--limit", type=int, help="최대 처리 건수")

    export = commands.add_parser("export", help="판정 JSONL 내보내기 (평가기 공유 계약)")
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

    rank = commands.add_parser(
        "rank-changes", help="근거 기반 판정(a7) Incident별 후보 변경 순위 JSONL 내보내기"
    )
    rank.add_argument("--method", choices=[m.value for m in ChangeRankingMethod], required=True)
    rank.add_argument(
        "--window-seconds",
        type=float,
        default=DEFAULT_WINDOW_SECONDS,
        help=f"후보 구간 [Incident 시작 − W, Incident 시작] 길이 (기본 {DEFAULT_WINDOW_SECONDS:g})",
    )
    rank.add_argument("--out", type=Path, required=True)

    investigate = commands.add_parser(
        "investigate",
        help="근거 기반 판정(a7) Incident별 Investigation 생성·실행 (Context → 도구 → Planner(LLM) → 근거 검증 → 결정)",
    )
    target = investigate.add_mutually_exclusive_group(required=True)
    target.add_argument("--incident", dest="incident_ids", type=UUID, action="extend", nargs="+")
    target.add_argument(
        "--run",
        dest="investigate_run_ids",
        action="extend",
        nargs="+",
        help="실행의 근거 기반 판정(a7) Incident 전부",
    )
    investigate.add_argument(
        "--per-run", type=int, help="--run: 실행마다 시작 시각이 이른 Incident N건만 (LLM 시간 예산 제한)"
    )
    investigate.add_argument("--mode", choices=[m.value for m in InvestigationMode], required=True)
    investigate.add_argument(
        "--fault-profile", type=Path, help="분석 측 장애 주입 설정 TOML (intelligence/fault-profiles/)"
    )
    investigate.add_argument(
        "--knowledge",
        choices=[m.value for m in KnowledgeMode],
        default=KnowledgeMode.NONE.value,
        help="Planner 운영 경험 주입 (승인된 지식만): none(기본) | episodes(과거 원인) | strategies(조사 순서, 원인 미포함)"
        " | strategies+refutations(+ 기각 가설)",
    )
    investigate.add_argument(
        "--label", help="Investigation 묶음 이름 (기본: <mode>-<profile>[-<knowledge>]-<UTC 시각>)"
    )
    investigate.add_argument(
        "--out", type=Path, help="실행 뒤 같은 label 내보내기 JSONL (investigation-export.v1)"
    )
    _add_agent_arguments(investigate)

    investigations = commands.add_parser("investigations", help="Investigation 복구·내보내기·조회")
    investigation_commands = investigations.add_subparsers(dest="investigations_command", required=True)
    recover = investigation_commands.add_parser(
        "recover", help="lease 만료 RUNNING → PENDING (강제 종료 작업 복구). --resume: PENDING 재실행"
    )
    recover.add_argument("--resume", action="store_true")
    recover.add_argument("--label", help="--resume 대상 PENDING을 이 label로 한정 (기본: 전체)")
    _add_agent_arguments(recover)
    exporting = investigation_commands.add_parser(
        "export", help="Investigation JSONL (investigation-export.v1)"
    )
    exporting.add_argument("--label")
    exporting.add_argument("--out", type=Path, required=True)
    show = investigation_commands.add_parser("show", help="Investigation 1건의 상태 이력과 단계 기록")
    show.add_argument("investigation_id", type=UUID)

    knowledge = commands.add_parser("knowledge", help="운영 지식: 추출, 조회, 내보내기, 승인·기각")
    knowledge_commands = knowledge.add_subparsers(dest="knowledge_command", required=True)
    extract = knowledge_commands.add_parser(
        "extract", help="label 묶음 Investigation 기록 → 지식 후보(CANDIDATE) 저장 (재실행 멱등)"
    )
    extract.add_argument("--label", required=True)
    for name, help_text in (("list", "지식 목록"), ("export", "지식 JSONL (knowledge-export.v1)")):
        sub = knowledge_commands.add_parser(name, help=help_text)
        sub.add_argument("--status", choices=[s.value for s in KnowledgeStatus])
        sub.add_argument("--kind", choices=[k.value for k in KnowledgeKind])
        if name == "export":
            sub.add_argument("--out", type=Path, required=True)
    review_knowledge = knowledge_commands.add_parser(
        "review", help="승인·기각: 1건(담당자) 또는 결정 파일(knowledge-review.v1) 일괄 적용"
    )
    review_target = review_knowledge.add_mutually_exclusive_group(required=True)
    review_target.add_argument("knowledge_id", type=UUID, nargs="?")
    review_target.add_argument("--decisions", type=Path, help="결정 JSONL (knowledge-review.v1)")
    review_knowledge.add_argument("--outcome", choices=sorted(OUTCOMES))
    review_knowledge.add_argument("--reason")
    review_knowledge.add_argument("--reviewer", default=getpass.getuser())

    alerts = commands.add_parser("alerts", help="알림 그룹 작업 큐(PostgreSQL): Worker, DLQ 재처리, 상태")
    alert_commands = alerts.add_subparsers(dest="alerts_command", required=True)
    work = alert_commands.add_parser(
        "work", help="그룹 작업 Worker. SIGTERM·SIGINT 시 현재 작업 완료 후 종료, 종료 시 통계 JSON 1줄"
    )
    work.add_argument("--owner", required=True, help="lease 소유자 ID")
    work.add_argument("--lease-seconds", type=float, default=5.0)
    work.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS)
    work.add_argument("--retry-base-ms", type=float, default=200.0)
    work.add_argument("--poll-interval", type=float, default=0.05, help="획득 작업 없을 때 대기 초")
    work.add_argument("--idle-exit-seconds", type=float, help="이 시간 동안 획득 작업 없으면 종료")
    work.add_argument("--kill-on-analysis", type=int, help="장애 주입: N번째 분석 커밋 직전 강제 종료(137)")
    work.add_argument("--write-failure-rate", type=float, default=0.0, help="장애 주입: DB 저장 실패 비율")
    work.add_argument("--fault-seed", type=int, default=0)
    alert_commands.add_parser("reprocess-dlq", help="미재처리 DLQ 그룹 작업 → PENDING (시도 수 초기화)")
    alert_commands.add_parser("status", help="그룹 작업 상태별 수, 적체, 미재처리 DLQ 수")
    kpi = commands.add_parser("automation-kpi", help="자동화 KPI: 사람 개입·자동 처리·MTTD·MTTR")
    kpi.add_argument("--days", type=int, default=30, help="최근 N일 (기본 30)")
    kpi.add_argument(
        "--schema",
        action="append",
        default=[],
        help="실험 스키마 (예: p8_p25). 반복 지정. 미지정 시 search_path 기본(public)",
    )
    kpi.add_argument(
        "--all-experiments",
        action="store_true",
        help="p7_·p8_·p9_ 실험 스키마 전체 집계",
    )
    add_monitor_parser(commands)
    add_remediation_parser(commands)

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
        case "search":
            return _search(args, connection, out)
        case "search-pg":
            return _search_pg(args, connection, out)
        case "embed-documents":
            return _embed_documents(args, connection, out)
        case "review":
            return _review(args, connection, stdin, out)
        case "collect-changes":
            return _collect_changes(args, connection, out)
        case "rank-changes":
            return _rank_changes(args, connection, out)
        case "investigate":
            return _investigate(args, connection, out)
        case "investigations":
            return _investigations(args, connection, out)
        case "alerts":
            return _alerts(args, connection, out)
        case "knowledge":
            return _knowledge(args, connection, out)
        case "automation-kpi":
            return _automation_kpi(args, connection, out)
        case "monitor":
            return run_monitor(args, connection, out)
        case "remediation":
            return run_remediation_command(args, connection, out)
    raise AssertionError(args.command)


def _automation_kpi(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    schemas = list(args.schema)
    if args.all_experiments:
        rows = connection.execute(
            """
            SELECT t.table_schema
            FROM information_schema.tables t
            WHERE t.table_schema ~ '^p[789]_'
              AND t.table_name IN ('alert_incident', 'remediation')
            GROUP BY t.table_schema
            HAVING count(*) = 2
            ORDER BY t.table_schema
            """
        ).fetchall()
        schemas.extend(str(row[0]) for row in rows)
    schemas = list(dict.fromkeys(schemas))
    since = datetime.now(UTC) - timedelta(days=max(1, args.days))
    repository = PostgresMonitoringRepository(connection)
    rows = []
    if schemas:
        for schema in schemas:
            connection.execute(
                psycopg.sql.SQL("SET search_path TO {}").format(psycopg.sql.Identifier(schema))
            )
            rows.extend(repository.automation_kpi(since))
    else:
        schemas = ["public"]
        rows.extend(repository.automation_kpi(since))
    kpi = compute(rows)
    payload = kpi.to_dict()
    payload["schemas"] = schemas
    print(json.dumps(payload, ensure_ascii=False), file=out)
    return 0


def _embed_documents(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding

    embedding = OllamaEmbedding()
    query = (
        "SELECT incident_id, document FROM incident_document WHERE embedding IS NULL AND length(document) > 0"
    )
    parameters: tuple[object, ...] = ()
    if args.limit is not None:
        query += " LIMIT %s"
        parameters = (args.limit,)
    try:
        rows = connection.execute(query, parameters).fetchall()
    except psycopg.errors.UndefinedColumn:
        print(
            "error: embedding 컬럼이 없습니다. 마이그레이션 V0014(pgvector 이미지)를 적용하세요.",
            file=sys.stderr,
        )
        return 2
    count = 0
    for incident_id, document in rows:
        try:
            vector = embedding.embed(document)
        except (OSError, ValueError) as error:
            print(f"error: 임베딩 실패 ({error}). make llm-up·모델 nomic-embed-text 확인", file=sys.stderr)
            return 3
        connection.execute(
            "UPDATE incident_document SET embedding = %s::public.vector WHERE incident_id = %s",
            (vector, incident_id),
        )
        count += 1
    print(f"embedded {count}", file=out)
    return 0


def _rrf_merge(fulltext: list, vector: list, k: int) -> list:
    """Reciprocal Rank Fusion(k=60): 두 순위 목록을 합쳐 상위 k."""
    scores: dict[object, float] = {}
    by_id: dict[object, object] = {}
    for ranked in (fulltext, vector):
        for rank, match in enumerate(ranked, start=1):
            key = match.incident.incident_id
            scores[key] = scores.get(key, 0.0) + 1.0 / (60 + rank)
            by_id.setdefault(key, match)
    return [by_id[key] for key in sorted(scores, key=scores.__getitem__, reverse=True)[:k]]


def _add_search_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--text", required=True, help="검색할 Incident 문서 텍스트")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--run-id", help="이 실행의 Incident 제외 (같은 실행 누출 방지)")
    parser.add_argument("--method", choices=METHODS, default=FingerprintMethod.A4.value)


def _search_pg(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    matcher = PostgresFullTextIncidentMatcher(connection)
    try:
        if args.matcher == "vector":
            from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding
            from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (
                PostgresVectorIncidentMatcher,
            )

            matches = PostgresVectorIncidentMatcher(connection, OllamaEmbedding().embed).find_similar(
                FingerprintMethod(args.method), args.text, limit=args.k, exclude_run=args.run_id
            )
        elif args.matcher == "hybrid":
            from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding
            from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (
                PostgresVectorIncidentMatcher,
            )

            fulltext = matcher.find_similar(
                FingerprintMethod(args.method), args.text, limit=args.k * 5, exclude_run=args.run_id
            )
            vector_hits = PostgresVectorIncidentMatcher(connection, OllamaEmbedding().embed).find_similar(
                FingerprintMethod(args.method), args.text, limit=args.k * 5, exclude_run=args.run_id
            )
            matches = _rrf_merge(fulltext, vector_hits, args.k)
        else:
            matches = matcher.find_similar(
                FingerprintMethod(args.method), args.text, limit=args.k, exclude_run=args.run_id
            )
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn, psycopg.errors.UndefinedObject):
        if args.matcher in ("hybrid", "vector"):
            print("warning: 임베딩 컬럼/스키마 부재 — 전문 검색으로 대체", file=sys.stderr)
            try:
                matches = matcher.find_similar(
                    FingerprintMethod(args.method), args.text, limit=args.k, exclude_run=args.run_id
                )
            except psycopg.errors.UndefinedTable:
                matches = None
        else:
            matches = None
    except (OSError, ValueError) as error:
        print(f"warning: 임베딩 검색 실패 ({error}) — 전문 검색으로 대체", file=sys.stderr)
        try:
            matches = matcher.find_similar(
                FingerprintMethod(args.method), args.text, limit=args.k, exclude_run=args.run_id
            )
        except psycopg.errors.UndefinedTable:
            matches = None
    if matches is None:
        print(
            "error: a4 문서 코퍼스가 없습니다. INTELLIGENCE_DATABASE_URL의 search_path를 "
            "a4 분류(incident_document 적재)를 실행한 스키마로 지정하세요. "
            "예: postgresql://...?options=-c%20search_path%3D<스키마>",
            file=sys.stderr,
        )
        return 2
    _print_matches(matches, out)
    return 0


def _search(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    from incident_intelligence.retrieval.adapters.bedrock_knowledge_base_incident_matcher import (
        BedrockKnowledgeBaseIncidentMatcher,
    )

    knowledge_base_id = os.getenv("BEDROCK_KNOWLEDGE_BASE_ID", "").strip()
    if not knowledge_base_id:
        print("error: BEDROCK_KNOWLEDGE_BASE_ID가 필요합니다.", file=sys.stderr)
        return 2
    try:
        matcher = BedrockKnowledgeBaseIncidentMatcher(knowledge_base_id, os.getenv("AWS_REGION", "us-east-1"))
        matches = matcher.find_similar(
            FingerprintMethod(args.method), args.text, limit=args.k, exclude_run=args.run_id
        )
    except Exception as error:  # noqa: BLE001 — CLI 경계에서 자격 증명·네트워크 오류 보고
        print(f"error: Bedrock Knowledge Base 검색 실패 ({error})", file=sys.stderr)
        return 2
    _print_matches(matches, out)
    return 0


def _print_matches(matches: list, out: TextIO) -> None:
    for match in matches:
        print(
            json.dumps(
                {
                    "incident_id": str(match.incident.incident_id),
                    "run_id": match.incident.run_id,
                    "fingerprint": match.incident.fingerprint,
                    "resolved_at": match.incident.resolved_at.isoformat()
                    if match.incident.resolved_at
                    else None,
                    "score": round(match.score, 6),
                },
                ensure_ascii=False,
            ),
            file=out,
        )


def _alerts(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    repository = PostgresAlertRepository(connection)
    now = datetime.now(UTC)
    if args.alerts_command == "reprocess-dlq":
        keys = repository.reprocess_dead_letters(now)
        print(f"reprocessed {len(keys)} dead-letter group job(s)", file=out)
        for key in keys:
            print(key, file=out)
        return 0
    if args.alerts_command == "status":
        rows = connection.execute("SELECT status, count(*) FROM alert_group_job GROUP BY status").fetchall()
        dead = connection.execute(
            "SELECT count(*) FROM alert_dead_letter WHERE reprocessed_at IS NULL"
        ).fetchone()
        status = {row[0]: row[1] for row in rows}
        print(
            json.dumps(
                {"jobs": status, "backlog": repository.backlog(), "dead_letters": dead[0] if dead else 0}
            ),
            file=out,
        )
        return 0
    return _work(args, connection, repository, out)


def _work(
    args: argparse.Namespace, connection: psycopg.Connection, repository: PostgresAlertRepository, out: TextIO
) -> int:
    def announce_kill(analysis: GroupAnalysis) -> None:
        print(f"killed {analysis.group_key} attempt={analysis.attempt}", file=out, flush=True)

    profile = WorkerFaultProfile(args.kill_on_analysis, args.write_failure_rate, args.fault_seed)
    injector = WorkerFaultInjector(profile, repository.fail_write, announce_kill)
    worker = AlertWorker(
        repository,
        AnalyzeGroup(repository, PostgresEvidenceRepository(connection), before_commit=injector),
        args.owner,
        lease=timedelta(seconds=args.lease_seconds),
        max_attempts=args.max_attempts,
        retry_base=timedelta(milliseconds=args.retry_base_ms),
    )
    stopping: list[int] = []
    previous = {
        signum: signal.signal(signum, lambda received, _frame: stopping.append(received))
        for signum in (signal.SIGTERM, signal.SIGINT)
    }
    idle_since = time.monotonic()

    def stop() -> bool:
        if stopping:
            return True
        if worker.stats.outcomes[WorkOutcome.IDLE.value] == 0 or args.idle_exit_seconds is None:
            return False
        return time.monotonic() - idle_since >= args.idle_exit_seconds

    print(f"ready {args.owner}", file=out, flush=True)
    try:
        while not stop():
            if worker.run_once() is WorkOutcome.IDLE:
                time.sleep(args.poll_interval)
            else:
                idle_since = time.monotonic()
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    stats = worker.stats
    summary = {
        "owner": args.owner,
        "outcomes": dict(stats.outcomes),
        "recovered": stats.recovered,
        "write_failures": injector.write_failures,
        "claim_ms": stats.claim_ms,
        "analysis_ms": stats.analysis_ms,
    }
    print(json.dumps(summary), file=out, flush=True)
    return 0


# 저장소 루트 기준 실행 산출물 (작업 디렉터리와 무관; 실측: intelligence/ 에서 실행 시 상대 경로로 trace 전부 부재)
DEFAULT_RUNS_DIR = Path(__file__).resolve().parents[3] / "experiments" / "runs"


def _add_agent_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--runs-dir", type=Path, default=DEFAULT_RUNS_DIR, help=f"trace·지표 원본 (기본 {DEFAULT_RUNS_DIR})"
    )
    parser.add_argument(
        "--llm-base-url", default=DEFAULT_BASE_URL, help=f"OpenAI 호환 API (기본 {DEFAULT_BASE_URL})"
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"모델 별칭 (기본 {DEFAULT_MODEL})")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--max-rounds", type=int, default=DEFAULT_MAX_ROUNDS, help="Planner 라운드 상한")
    parser.add_argument("--lease-seconds", type=float, default=DEFAULT_LEASE_SECONDS)
    parser.add_argument("--tool-timeout-seconds", type=float, default=DEFAULT_TIMEOUT_SECONDS)


def _investigation_runner(
    args: argparse.Namespace, connection: psycopg.Connection
) -> tuple[RunInvestigation, BuildContext, PostgresInvestigationRepository]:
    changes = PostgresChangeRepository(connection)
    contexts = BuildContext(
        PostgresJudgmentRepository(connection), PostgresEvidenceRepository(connection), changes
    )
    executor = ToolExecutor(
        [
            LogSearchTool(PostgresEventRepository(connection)),
            TraceSpanPathTool(OtlpTraceFileReader(args.runs_dir)),
            MetricSignalsTool(PrometheusSnapshotDirectory(args.runs_dir)),
            ChangeCandidatesTool(changes, DEFAULT_WINDOW_SECONDS),
        ],
        timeout_seconds=args.tool_timeout_seconds,
    )
    model = OpenAiCompatibleChatModel(args.llm_base_url, args.model, args.seed)
    planner = Planner(model, executor.describe(), planner_output_schema(executor.allowed))
    repository = PostgresInvestigationRepository(connection)
    settings = AgentSettings(max_rounds=args.max_rounds, lease_seconds=args.lease_seconds)
    knowledge = RetrieveKnowledge(PostgresKnowledgeRepository(connection))
    runner = RunInvestigation(repository, contexts, executor, planner, settings, knowledge=knowledge)
    return runner, contexts, repository


def _print_investigation(investigation: Investigation | None, out: TextIO) -> None:
    if investigation is None:
        return
    decision = investigation.decision or {}
    cause = decision.get("root_cause") or {}
    print(
        f"{investigation.investigation_id}  {investigation.status.value:<9}  {investigation.run_id}  "
        f"incident={investigation.incident_id}  cause={cause.get('service', '-')}  "
        f"reason={decision.get('reason') or '-'}  lookup_failures={len(decision.get('lookup_failures', []))}  "
        f"tokens={decision.get('llm_tokens', 0)}",
        file=out,
        flush=True,
    )


def _write_export(repository: PostgresInvestigationRepository, label: str | None, path: Path) -> int:
    records = export_investigations(repository, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return len(records)


def _investigate(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    runner, contexts, repository = _investigation_runner(args, connection)
    mode = InvestigationMode(args.mode)
    profile = read_fault_profile(args.fault_profile) if args.fault_profile else None
    knowledge = KnowledgeMode(args.knowledge)
    suffix = "" if knowledge is KnowledgeMode.NONE else f"-{knowledge}"
    label = args.label or (
        f"{mode}-{profile.name if profile else 'none'}{suffix}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    )
    if args.incident_ids:
        incident_ids = list(dict.fromkeys(args.incident_ids))
    else:
        if args.per_run is not None and args.per_run < 1:
            raise ValueError("--per-run은 1 이상")
        incident_ids = [
            ref.incident_id
            for run_id in dict.fromkeys(args.investigate_run_ids)
            for ref in contexts.incidents(run_id)[: args.per_run]
        ]
    if not incident_ids:
        raise ValueError("조사 대상 a7 Incident 없음 (선행: classify --method a7)")
    print(
        f"label={label} mode={mode} fault_profile={profile.name if profile else '-'} knowledge={knowledge} "
        f"incidents={len(incident_ids)}",
        file=out,
        flush=True,
    )
    # 강제 종료 설정은 첫 Investigation만
    created = runner.create_batch(incident_ids, mode, label, profile, knowledge)
    for investigation in created:
        _print_investigation(runner.execute(investigation.investigation_id), out)
    if args.out:
        count = _write_export(repository, label, args.out)
        print(f"exported {count} → {args.out}", file=out)
    return 0


def _investigations(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    repository = PostgresInvestigationRepository(connection)
    match args.investigations_command:
        case "recover":
            released = RecoverInvestigations(repository).execute()
            print(f"recovered (lease expired → PENDING): {len(released)}", file=out, flush=True)
            for investigation_id in released:
                print(f"  {investigation_id}", file=out)
            if args.resume:
                runner, _, _ = _investigation_runner(args, connection)
                for investigation in repository.list_pending(args.label):
                    _print_investigation(runner.execute(investigation.investigation_id), out)
            return 0
        case "export":
            count = _write_export(repository, args.label, args.out)
            print(f"exported {count} → {args.out}", file=out)
            return 0
        case "show":
            investigation = repository.get(args.investigation_id)
            if investigation is None:
                raise ValueError(f"Investigation 없음: {args.investigation_id}")
            _print_investigation(investigation, out)
            for transition in repository.list_transitions(args.investigation_id):
                print(
                    f"  {transition.occurred_at:%H:%M:%S}  {transition.from_status or '-'} → "
                    f"{transition.to_status}  {transition.reason}",
                    file=out,
                )
            for step in repository.list_steps(args.investigation_id):
                print(
                    f"  #{step.attempt}.{step.seq:<3} {step.kind.value:<8} {step.tool or '':<18} "
                    f"{step.outcome.value:<9} {json.dumps(dict(step.input), ensure_ascii=False)[:80]}  "
                    f"{step.error or ''}",
                    file=out,
                )
            return 0
    raise AssertionError(args.investigations_command)


def _knowledge(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    repository = PostgresKnowledgeRepository(connection)
    match args.knowledge_command:
        case "extract":
            changes = PostgresChangeRepository(connection)
            contexts = BuildContext(
                PostgresJudgmentRepository(connection), PostgresEvidenceRepository(connection), changes
            )
            investigations = PostgresInvestigationRepository(connection)
            result = ExtractKnowledge(investigations, contexts, repository).execute(args.label)
            print(json.dumps({"label": args.label, **result.to_dict()}, ensure_ascii=False), file=out)
            return 0
        case "list":
            status = KnowledgeStatus(args.status) if args.status else None
            for item in repository.list_items(status, KnowledgeKind(args.kind) if args.kind else None):
                print(
                    f"{item.knowledge_id}  {item.kind.value:<10} v{item.version}  {item.status.value:<9}  "
                    f"sources={len(item.sources)}  {item.key}",
                    file=out,
                )
            return 0
        case "export":
            status = KnowledgeStatus(args.status) if args.status else None
            records = export_knowledge(repository, status, KnowledgeKind(args.kind) if args.kind else None)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("w", encoding="utf-8") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"exported {len(records)} → {args.out}", file=out)
            return 0
        case "review":
            review = ReviewKnowledge(repository)
            if args.decisions:
                lines = args.decisions.read_text(encoding="utf-8").splitlines()
                decisions = [ReviewDecision.from_dict(json.loads(line)) for line in lines if line.strip()]
                print(json.dumps(review.apply(decisions).to_dict(), ensure_ascii=False), file=out)
                return 0
            if not args.outcome or not args.reason:
                raise ValueError("knowledge review <knowledge_id>: --outcome·--reason 필수")
            item = review.execute(args.knowledge_id, OUTCOMES[args.outcome], args.reviewer, args.reason)
            print(f"{item.knowledge_id}  {item.kind.value} v{item.version}  → {item.status.value}", file=out)
            return 0
    raise AssertionError(args.knowledge_command)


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
