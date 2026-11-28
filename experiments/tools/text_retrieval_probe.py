"""텍스트 검색(A4 BM25)의 원인 구분 가능성 측정 (Phase 2 A4~A6 생략 판단 근거, ROADMAP P2-05).

문서 = 실행 1회의 장애 구간(주입 시작 ~ 해제 시작 + 유예) 동안 **모든 서비스**의 WARN·ERROR 로그 메시지
(UUID·16진 ID·숫자 정규화). 하위 서비스 로그(usage-service 커넥션 대기, llm-gateway·llm-provider timeout)를 포함하므로
엣지 지문만 쓰는 것보다 유리한 조건. 실행 시작 순서대로 각 실행을 질의로 과거 실행 문서를 BM25(k1=1.2, b=0.75) 검색,
1순위 원인 일치율과 1순위 동점 후보의 원인 혼합 비율 보고. 유예 = 정답의 `load.client_timeout_seconds`(없으면 30 s).

정답은 평가 목적에만 사용 (분석 시스템 밖 평가 도구, R4).
사용: python3 experiments/tools/text_retrieval_probe.py --runs-dir experiments/runs --ground-truth-dir evaluation/ground-truth \
      [--invalidated evaluation/invalidated-runs.toml] [--causes S03,S06]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import tomllib
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HEX = re.compile(r"\b[0-9a-f]{16,}\b")
NUM = re.compile(r"\d+(\.\d+)?")
TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_./-]*|<[a-z]+>")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def normalize(message: str) -> str:
    return NUM.sub("<n>", HEX.sub("<hex>", UUID.sub("<uuid>", message)))


def window_document(run_dir: Path, start: datetime, end: datetime) -> list[str]:
    tokens: list[str] = []
    for log in sorted((run_dir / "logs").glob("*.log")):
        service = log.stem
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            brace = line.find("{")
            if brace < 0:
                continue
            try:
                record = json.loads(line[brace:])
            except json.JSONDecodeError:
                continue
            if record.get("level") not in ("WARN", "ERROR") or "@timestamp" not in record:
                continue
            if not start <= parse_time(record["@timestamp"]) < end:
                continue
            tokens.append(f"svc:{service}")
            tokens.extend(TOKEN.findall(normalize(str(record.get("message", "")))))
    return tokens


def incident_documents(
    args: argparse.Namespace, invalid: set[str]
) -> list[tuple[datetime, str, str, list[str]]]:
    """Incident 단위 문서: 시간 범위는 판정 결과(관측 데이터)만으로 결정, 원인 라벨은 평가용 정답 구간 다수결."""
    windows: dict[str, tuple[datetime, str, datetime, datetime]] = {}
    for line in args.judgments.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        incident = record.get("incident_id")
        if not incident or record["run_id"] in invalid:
            continue
        at = parse_time(record["observed_at"])
        first, run, lo, hi = windows.get(incident, (at, record["run_id"], at, at))
        windows[incident] = (min(first, at), run, min(lo, at), max(hi, at))
    labels: dict[str, tuple[str, datetime, datetime]] = {}
    for path in args.ground_truth_dir.glob("*.json"):
        truth = json.loads(path.read_text(encoding="utf-8"))
        phases = {
            e["phase"]: parse_time(e["at"])
            for e in truth.get("events", [])
            if e.get("event") == "phase_started"
        }
        if "inject" in phases and "remove" in phases:
            grace = float((truth.get("load") or {}).get("client_timeout_seconds") or 30.0)
            labels[truth["run_id"]] = (
                truth["scenario_id"],
                phases["inject"],
                phases["remove"] + timedelta(seconds=grace),
            )
    documents = []
    for incident, (first, run, lo, hi) in windows.items():
        if run not in labels:
            continue
        scenario, start, end = labels[run]
        cause = scenario if start <= first < end and scenario not in ("S01", "S02") else "OTHER"
        tokens = window_document(args.runs_dir / run, lo - timedelta(seconds=1), hi + timedelta(seconds=1))
        if tokens:
            documents.append((first, incident, cause, tokens))
    return sorted(documents)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", type=Path, required=True)
    parser.add_argument("--ground-truth-dir", type=Path, required=True)
    parser.add_argument("--invalidated", type=Path)
    parser.add_argument("--causes", default="S03,S06")
    parser.add_argument(
        "--judgments",
        type=Path,
        help="판정 export(a2 등). 지정 시 문서 단위 = Incident 시간 범위(첫~마지막 Event)의 전 서비스 로그. 정답 구간 미사용",
    )
    args = parser.parse_args()
    focus = set(args.causes.split(","))
    invalid = set()
    if args.invalidated and args.invalidated.exists():
        invalid = {r["run_id"] for r in tomllib.loads(args.invalidated.read_text()).get("runs", [])}

    runs: list[tuple[datetime, str, str, list[str]]] = []
    for path in args.ground_truth_dir.glob("*.json"):
        truth = json.loads(path.read_text(encoding="utf-8"))
        run_id = truth["run_id"]
        if run_id in invalid or truth.get("status") != "completed" or not truth.get("cleanup_verified"):
            continue
        phases = {
            e["phase"]: parse_time(e["at"])
            for e in truth.get("events", [])
            if e.get("event") == "phase_started"
        }
        if "inject" not in phases or "remove" not in phases or not (args.runs_dir / run_id / "logs").exists():
            continue
        grace = float((truth.get("load") or {}).get("client_timeout_seconds") or 30.0)
        document = window_document(
            args.runs_dir / run_id, phases["inject"], phases["remove"] + timedelta(seconds=grace)
        )
        if document:
            runs.append((parse_time(truth["started_at"]), run_id, truth["scenario_id"], document))
    runs.sort()
    if args.judgments:
        runs = incident_documents(args, invalid)

    df: Counter[str] = Counter()
    for *_, document in runs:
        df.update(set(document))
    n = len(runs)
    avg = sum(len(d) for *_, d in runs) / max(n, 1)

    def bm25(query: list[str], doc: list[str]) -> float:
        tf = Counter(doc)
        total = 0.0
        for term in set(query):
            if term in tf:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                total += idf * tf[term] * 2.2 / (tf[term] + 1.2 * (0.25 + 0.75 * len(doc) / avg))
        return total

    stats: Counter[str] = Counter()
    confusions: Counter[str] = Counter()
    for index, (_, _, cause, document) in enumerate(runs):
        past = [(bm25(document, d), c) for _, _, c, d in runs[:index] if c in focus]
        if cause not in focus or not past:
            continue
        best = max(score for score, _ in past)
        tied = {c for score, c in past if math.isclose(score, best)}
        top = max(past)[1]
        stats["queries"] += 1
        stats["top1_correct"] += top == cause
        stats["tie_mixed_causes"] += len(tied) > 1
        confusions[f"{cause}->{top}"] += 1
    print(json.dumps({"runs": n, **stats, "confusions": dict(confusions)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
