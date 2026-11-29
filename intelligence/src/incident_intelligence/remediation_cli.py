"""`remediation` 명령 구성 (Phase 8 승인 게이트). `cli.py` 구성 루트의 하위 명령.

python -m incident_intelligence remediation list [--state AWAITING_APPROVAL]
python -m incident_intelligence remediation approve <remediation_id> [--actor NAME] [--note TEXT]
python -m incident_intelligence remediation reject <remediation_id> [--actor NAME] [--note TEXT]
python -m incident_intelligence remediation export --out <path.json>

approve·reject = 사람 개입 1건 (전이 actor = 승인자). 실행은 `monitor work --runbooks` Worker가 다음 주기에 진행.
"""

import argparse
import getpass
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO
from uuid import UUID

import psycopg

from incident_intelligence.remediation.adapters.postgres_remediation_repository import (
    PostgresRemediationRepository,
)
from incident_intelligence.remediation.application.decide_approval import ApprovalError, decide_approval
from incident_intelligence.remediation.domain.remediation import State


def add_remediation_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    remediation = commands.add_parser("remediation", help="조치 자동화 승인 게이트 (Phase 8)")
    sub = remediation.add_subparsers(dest="remediation_command", required=True)
    listing = sub.add_parser("list", help="조치 목록 (상태·등급·runbook)")
    listing.add_argument("--state", choices=[state.value for state in State])
    for name, help_text in (("approve", "승인 → 조치 실행"), ("reject", "거절 → 사람 처리")):
        decide = sub.add_parser(name, help=help_text)
        decide.add_argument("remediation_id", type=UUID)
        decide.add_argument("--actor", default=getpass.getuser(), help="승인자 (감사 기록)")
        decide.add_argument("--note", default="")
    export = sub.add_parser("export", help="조치·상태 전이 JSON (P8-03 측정 입력)")
    export.add_argument("--out", type=Path, required=True)


def run_remediation_command(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    repository = PostgresRemediationRepository(connection)
    match args.remediation_command:
        case "list":
            for item in repository.listing(args.state):
                record = {
                    "remediation_id": str(item.remediation_id),
                    "state": item.state.value,
                    "reason": item.reason.value,
                    "level": f"L{int(item.level)}",
                    "runbook": item.runbook,
                    "signature": item.signature,
                    "approval_deadline": item.approval_deadline.isoformat()
                    if item.approval_deadline
                    else None,
                }
                print(json.dumps(record, ensure_ascii=False), file=out)
            return 0
        case "approve" | "reject":
            try:
                transition = decide_approval(
                    repository,
                    args.remediation_id,
                    args.remediation_command == "approve",
                    args.actor,
                    datetime.now(UTC),
                    args.note,
                )
            except ApprovalError as error:
                print(f"error: {error}", file=out)
                return 2
            print(f"{args.remediation_id} {transition.from_state} → {transition.to_state}", file=out)
            return 0
        case "export":
            document = repository.export()
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {args.out} {json.dumps({k: len(v) for k, v in document.items()})}", file=out)
            return 0
    raise AssertionError(args.remediation_command)
