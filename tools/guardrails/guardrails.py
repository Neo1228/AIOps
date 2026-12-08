#!/usr/bin/env python3
"""저장소 규칙 검사기.

검사 목록 (규칙 ID):

- R7     원본 기획서(docs/PROJECT.md) 무단 변경
- R2     채택(accepted) ADR 없는 게이트 기술이 의존성·인프라 정의에 등장
- AWS    허용 목록(ALLOWED_AWS_SERVICES) 밖의 AWS 서비스 사용
         (SDK 아티팩트, aws/awslocal CLI, boto3 클라이언트)
- R4     intelligence/ 코드가 정답 영역(evaluation/, ground-truth) 참조
- R4     target-system/, contracts/ 에 시나리오 ID·라벨 누출
- NAMING 금지 타입 이름 (design-conventions §3.2): Manager·Helper·Util(s)·Processor·
         Data·Info·Item·Object·Common·Impl·Wrapper 접미사, Base·Abstract·Common 접두사,
         Java `I` 접두사 인터페이스. Python 금지 패키지 이름(support·common·util(s)·helper(s)·misc)
- ADR    ADR 형식 (front matter, 필수 절)
- R3     실험 보고서의 원시 데이터·재현 명령 절
- STRUCTURE `third_party` 같은 외부 코드 보관 디렉터리 금지 (출처는 NOTICE·소스 헤더)
- ALLOW  파일 단위 허용 표식 형식 (앞 20줄 안, 사유 필수, ALLOW_FILE_RULES만)
         `// guardrails: allow-file NAMING — <사유>` 또는 `# guardrails: allow-file NAMING — <사유>`

외부 의존성 없이 Python 표준 라이브러리만 사용한다.

    python3 tools/guardrails/guardrails.py                 # 검사
    python3 tools/guardrails/guardrails.py --approve-spec  # (사용자 전용) PROJECT.md 변경 승인

문자열 패턴 기반 검사라 완전하지 않다. 리뷰를 대체하지 않고, 흔한 실수를 일찍 잡는 용도다.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shlex
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# R2: 게이트 기술. 키는 ADR front matter의 `tech:` 목록에 쓰는 이름이다.
# 항목 추가는 자유. 삭제·완화는 사용자 승인 필요 (AGENTS.md R8).
# ---------------------------------------------------------------------------
GATED_TECH: dict[str, list[str]] = {
    "kafka": [r"kafka", r"redpanda"],
    "redis": [r"\bredis\b", r"lettuce", r"jedis", r"redisson", r"valkey"],
    "elasticsearch": [r"elasticsearch", r"opensearch"],
    "pgvector": [r"pgvector"],
    "milvus": [r"milvus"],
    "neo4j": [r"neo4j"],
    "langgraph": [r"langgraph"],
    "langchain": [r"langchain"],
    "multi-agent": [r"\bautogen\b", r"crewai", r"openai-agents", r"agent-framework"],
    "mcp": [r"\bmcp\b", r"modelcontextprotocol", r"fastmcp"],
    "llm-sdk": [r"\bopenai\b", r"\banthropic\b", r"litellm", r"google-genai", r"spring-ai"],
    "langfuse": [r"langfuse"],
    "deepeval": [r"deepeval"],
    "tempo": [r"grafana/tempo", r"\btempo\b"],
    "loki": [r"grafana/loki", r"\bloki\b", r"loki4j"],
    "jaeger": [r"jaeger"],
    "testcontainers": [r"testcontainers"],
    "toxiproxy": [r"toxiproxy"],
    "k6": [r"grafana/k6", r"\bk6\b"],
    "kubernetes": [
        r"kubernetes",
        r"\bkubectl\b",
        r"\bhelm\b",
        r"\bk3s\b",
        r"\bapiVersion:\s*(apps/|batch/|networking\.k8s|v1\b)",
    ],
    "chaos-mesh": [r"chaos-?mesh"],
    "temporal": [r"temporalio", r"io\.temporal"],
    "debezium": [r"debezium"],
    "kafka-connect": [r"kafka-connect", r"schema-registry"],
    "terraform": [r"terraform"],
    "argocd": [r"argo-?cd"],
    "aws-emulator": [r"floci", r"localstack", r"ministack", r"moto[_ -]?server", r"motoserver"],
    "aws-sdk": [
        r"software\.amazon\.awssdk",
        r"\bboto3\b",
        r"\bbotocore\b",
        r"aioboto3",
        r"spring-cloud-aws",
        r"awspring",
        r"@aws-sdk/",
    ],
}

MANIFEST_NAME_PATTERNS = [
    r"build\.gradle(\.kts)?",
    r"settings\.gradle(\.kts)?",
    r"libs\.versions\.toml",
    r"pom\.xml",
    r"pyproject\.toml",
    r"requirements.*\.txt",
    r"package\.json",
    r"Dockerfile.*",
    r"(docker-)?compose.*\.ya?ml",
    r"Chart\.yaml",
    r"kustomization\.ya?ml",
    r".*\.tf",
]

EXCLUDED_DIRS = {
    ".git",
    ".gradle",
    "build",
    "out",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".idea",
    ".claude",
}
EXCLUDED_PATHS = {"experiments/runs", "evaluation/ground-truth", "tools/guardrails"}

CODE_SUFFIXES = {
    ".java",
    ".kt",
    ".kts",
    ".py",
    ".toml",
    ".yml",
    ".yaml",
    ".json",
    ".properties",
    ".sql",
    ".xml",
    ".sh",
    ".cfg",
    ".ini",
    ".env",
}

ADR_STATUSES = {"proposed", "accepted", "rejected", "superseded"}
ADR_REQUIRED_SECTIONS = [
    "문제",
    "기존 방식",
    "측정 근거",
    "요구사항",
    "단계 검토",  # 하위·대체 기술 검토와 상향 조건(AGENTS.md R13)
    "기술 후보",
    "선정 이유",
    "도입 결과",
    "트레이드오프",
    "남은 한계",
    "재현 조건",
]
EXPERIMENT_REQUIRED_SECTIONS = ["원시 데이터", "재현 명령"]
PLACEHOLDER_CONTENT = {"", "-", "tbd", "todo", "...", "…"}
LADDER_SECTION = "단계 검토"
LADDER_MIN_ROWS = 2  # 현재 단계 행 + 하위·대체 기술 행 (design: 고도화 기술은 하위 대안 필수, AGENTS.md R13)
LADDER_ALTERNATIVE_KEY = re.compile(r"하위|대체")

SPEC_PATH = Path("docs/PROJECT.md")
SPEC_CHECKSUM_PATH = Path("tools/guardrails/spec.sha256")

GROUND_TRUTH_PATTERNS = [
    r"ground[-_ ]?truth",
    r"\bevaluation[/\\]",
    r"^\s*(from|import)\s+evaluation\b",
]
# 장애 주입 관리 API(`/admin/faults…`) = 실험 실행기 전용 채널. 분석 시스템이 호출하면 주입 스위치를 직접 끄는 정답 채널
FAULT_CHANNEL_PATTERNS = [r"/admin/"]
SCENARIO_LEAK_PATTERNS = [r"\bS(0[1-9]|1[0-4])\b", r"(?i)scenario"]
GROUND_TRUTH_SCAN_DIRS = ["intelligence"]
SCENARIO_LEAK_SCAN_DIRS = ["target-system", "contracts"]

# ---------------------------------------------------------------------------
# AWS: 허용된 AWS 서비스. SQS·SSM(ADR-0002) + Bedrock Agent Runtime(ADR-0044).
# 이 집합의 변경은 ADR로만 한다 (AGENTS.md R8).
# ---------------------------------------------------------------------------
ALLOWED_AWS_SERVICES: frozenset[str] = frozenset({"sqs", "ssm", "bedrock-agent-runtime"})

# software.amazon.awssdk 중 특정 AWS 서비스가 아닌 공통·전송 계층 아티팩트.
AWS_SDK_INFRA_ARTIFACTS: frozenset[str] = frozenset(
    {
        "bom",
        "auth",
        "regions",
        "aws-core",
        "sdk-core",
        "http-client-spi",
        "apache-client",
        "apache5-client",
        "url-connection-client",
        "netty-nio-client",
        "aws-crt-client",
        "sts",
        "utils",
        "profiles",
        "protocol-core",
        "aws-json-protocol",
        "aws-query-protocol",
        "json-utils",
        "endpoints-spi",
        "identity-spi",
        "metrics-spi",
        "http-auth-spi",
        "http-auth",
        "http-auth-aws",
        "retries",
        "retries-spi",
        "checksums",
        "checksums-spi",
        "third-party-jackson-core",
    }
)
# io.awspring.cloud:spring-cloud-aws-<suffix> 중 서비스가 아닌 아티팩트와, 서비스 아티팩트의 AWS 서비스 이름.
AWSPRING_INFRA_ARTIFACTS: frozenset[str] = frozenset(
    {
        "",
        "dependencies",
        "core",
        "autoconfigure",
        "starter",
        "test",
    }
)
AWSPRING_SERVICE_ALIASES: dict[str, str] = {"parameter-store": "ssm", "sqs": "sqs"}

# aws CLI 전역 옵션 중 값을 받는 것. 나머지 `--x` 는 값 없는 플래그로 본다.
AWS_CLI_VALUE_OPTIONS: frozenset[str] = frozenset(
    {
        "--endpoint-url",
        "--region",
        "--profile",
        "--output",
        "--query",
        "--ca-bundle",
        "--cli-read-timeout",
        "--cli-connect-timeout",
        "--color",
        "--cli-binary-format",
    }
)
# 서비스가 아닌 aws CLI 명령.
AWS_CLI_NON_SERVICE_COMMANDS: frozenset[str] = frozenset({"configure", "help"})
# 셸 명령 앞에 올 수 있는 키워드·래퍼.
SHELL_COMMAND_PREFIXES: frozenset[str] = frozenset(
    {
        "then",
        "do",
        "else",
        "elif",
        "if",
        "while",
        "until",
        "!",
        "exec",
        "command",
        "time",
        "sudo",
        "xargs",
        "env",
        "nohup",
    }
)

# ---------------------------------------------------------------------------
# NAMING: 금지 타입 이름 (docs/guides/design-conventions.md §3.2). 대소문자를 구분한다.
# `UserData`는 걸리고 `Metadata`는 걸리지 않는다. 목록은 ArchUnit
# (target-system/libs/arch-rules ArchitectureRules.FORBIDDEN_SUFFIX·FORBIDDEN_PREFIX)과 같다.
# ---------------------------------------------------------------------------
FORBIDDEN_NAME_SUFFIX = re.compile(
    r"(Manager|Helper|Util|Utils|Processor|Data|Info|Item|Object|Common|Impl|Wrapper)$"
)
FORBIDDEN_NAME_PREFIX = re.compile(r"^(Base|Abstract|Common)(?=[A-Z0-9])")
JAVA_INTERFACE_I_PREFIX = re.compile(r"^I[A-Z][a-z]")
JAVA_TYPE_DECLARATION = re.compile(
    r"(?:^|[\s;{}])(?:(@interface)|(class|interface|record|enum))\s+([A-Za-z_$][\w$]*)"
)
PYTHON_CLASS_DECLARATION = re.compile(r"^\s*class\s+([A-Za-z_]\w*)")
# 책임이 드러나지 않는 Python 패키지(디렉터리) 이름. Java는 ArchUnit NO_CATCH_ALL_PACKAGES가 같은 목록 검사
FORBIDDEN_PYTHON_PACKAGES: frozenset[str] = frozenset(
    {"common", "commons", "util", "utils", "helper", "helpers", "misc", "support"}
)
# 외부 코드 보관 디렉터리. 출처·라이선스는 NOTICE와 소스 헤더에 기록한다.
FORBIDDEN_DIRECTORY_NAMES: frozenset[str] = frozenset({"third_party"})
NAMING_EXCLUDED_PATHS = ("tools/",)


@dataclass(frozen=True)
class Violation:
    rule: str
    path: str
    message: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.path}: {self.message}"


# ---------------------------------------------------------------------------
# 파일 탐색
# ---------------------------------------------------------------------------
def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def iter_files(root: Path, base: Path | None = None):
    base = base or root
    if not base.exists():
        return
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in EXCLUDED_DIRS for part in rel_parts):
            continue
        rel = "/".join(rel_parts)
        if any(rel == ex or rel.startswith(ex + "/") for ex in EXCLUDED_PATHS):
            continue
        yield path


def read_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > 1_000_000:
            return None
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def strip_comment(line: str) -> str:
    stripped = line.lstrip()
    if stripped.startswith(("#", "//", "<!--", "*", "/*")):
        return ""
    return line


def is_code_file(path: Path) -> bool:
    return path.suffix in CODE_SUFFIXES or path.name.startswith("Dockerfile")


# ---------------------------------------------------------------------------
# ADR 파싱
# ---------------------------------------------------------------------------
def parse_front_matter(text: str) -> dict[str, str] | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    meta: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return meta
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = re.sub(r"\s+#.*$", "", value).strip()
        meta[key.strip()] = value
    return None


def parse_list(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    return [item.strip().strip("'\"") for item in value.split(",") if item.strip()]


def markdown_sections(text: str) -> dict[str, str]:
    """`## 제목` 단위로 본문을 나눈다. HTML 주석은 지운다."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    sections: dict[str, str] = {}
    current: str | None = None
    buffer: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current, buffer = match.group(1), []
        elif current is not None:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections


def is_placeholder(content: str) -> bool:
    return content.strip().lower() in PLACEHOLDER_CONTENT


def load_adrs(root: Path) -> tuple[list[tuple[Path, dict[str, str], str]], list[Violation]]:
    adrs, violations = [], []
    decisions = root / "docs/decisions"
    if not decisions.exists():
        return adrs, violations
    for path in sorted(decisions.glob("*.md")):
        if path.name in {"TEMPLATE.md", "README.md"}:
            continue
        rel = _rel(root, path)
        text = read_text(path) or ""
        meta = parse_front_matter(text)
        if meta is None:
            violations.append(Violation("ADR", rel, "front matter(---)가 없다. TEMPLATE.md를 따른다."))
            continue
        adrs.append((path, meta, text))
    return adrs, violations


def check_adrs(root: Path) -> list[Violation]:
    adrs, violations = load_adrs(root)
    seen_ids: dict[str, str] = {}
    for path, meta, text in adrs:
        rel = _rel(root, path)
        adr_id = meta.get("id", "")
        status = meta.get("status", "")
        if not re.fullmatch(r"ADR-\d{4}", adr_id):
            violations.append(Violation("ADR", rel, f"id 형식이 ADR-NNNN이 아니다: {adr_id!r}"))
        elif not path.name.startswith(adr_id.removeprefix("ADR-") + "-"):
            violations.append(Violation("ADR", rel, f"파일명 번호가 id({adr_id})와 다르다."))
        if adr_id in seen_ids:
            violations.append(Violation("ADR", rel, f"id 중복: {seen_ids[adr_id]}"))
        seen_ids[adr_id] = rel
        if status not in ADR_STATUSES:
            violations.append(Violation("ADR", rel, f"status는 {sorted(ADR_STATUSES)} 중 하나: {status!r}"))
        for tech in parse_list(meta.get("tech", "")):
            if tech not in GATED_TECH:
                violations.append(Violation("ADR", rel, f"알 수 없는 tech 키: {tech!r} (GATED_TECH 참고)"))
        if status in {"accepted", "rejected"}:
            sections = markdown_sections(text)
            violations.extend(check_ladder(rel, sections))
            for name in ADR_REQUIRED_SECTIONS:
                if name not in sections:
                    violations.append(Violation("ADR", rel, f"'## {name}' 절이 없다 (PROJECT.md §18)."))
                elif is_placeholder(sections[name]):
                    violations.append(
                        Violation(
                            "ADR", rel, f"'## {name}' 절이 비어 있다. 해당 없으면 '해당 없음 — 이유'로 쓴다."
                        )
                    )
    return violations


def ladder_rows(content: str) -> list[list[str]]:
    """`## 단계 검토` 절의 마크다운 표 데이터 행을 셀 목록으로 돌려준다. 헤더와 구분선은 제외."""
    rows: list[list[str]] = []
    header_seen = False
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if not header_seen:
            header_seen = True
            continue
        rows.append(cells)
    return rows


def ladder_header(content: str) -> list[str]:
    """`## 단계 검토` 표의 헤더 셀 목록. 표가 없으면 빈 목록."""
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            return [cell.strip() for cell in stripped.strip("|").split("|")]
    return []


def check_ladder(rel: str, sections: dict[str, str]) -> list[Violation]:
    """accepted·rejected ADR의 단계 검토 표에 현재 단계 행과 하위·대체 행이 있는지 검사한다 (G-34)."""
    content = sections.get(LADDER_SECTION)
    if content is None or is_placeholder(content):
        return []  # 절 부재와 빈 절은 호출 측이 이미 보고한다
    rows = ladder_rows(content)
    if len(rows) < LADDER_MIN_ROWS:
        return [
            Violation(
                "ADR",
                rel,
                f"'## {LADDER_SECTION}' 표 데이터 행이 {len(rows)}개다. 현재 단계 행과 하위·대체 기술 행, 2행 이상 필요.",
            )
        ]
    headers = ladder_header(content)
    has_alternative = any(LADDER_ALTERNATIVE_KEY.search(cell) for cell in headers) or any(
        LADDER_ALTERNATIVE_KEY.search(row[0]) for row in rows if row
    )
    if not has_alternative:
        return [
            Violation(
                "ADR",
                rel,
                f"'## {LADDER_SECTION}' 표에 '하위' 또는 '대체'를 다루는 열이나 행이 없다. 하위·대체 기술 검토 결과를 적는다.",
            )
        ]
    return []


def accepted_tech(root: Path) -> set[str]:
    adrs, _ = load_adrs(root)
    accepted: set[str] = set()
    for _, meta, _ in adrs:
        if meta.get("status") == "accepted":
            accepted.update(parse_list(meta.get("tech", "")))
    return accepted


# ---------------------------------------------------------------------------
# 개별 검사
# ---------------------------------------------------------------------------
def is_manifest(root: Path, path: Path) -> bool:
    if _rel(root, path).startswith("infra/") and is_code_file(path):
        return True
    return any(re.fullmatch(p, path.name) for p in MANIFEST_NAME_PATTERNS)


def check_gated_tech(root: Path) -> list[Violation]:
    """R2: 채택된 ADR 없이 게이트 기술이 의존성·인프라 정의에 들어갔는지 검사한다."""
    allowed = accepted_tech(root)
    compiled = {
        tech: [re.compile(p, re.IGNORECASE) for p in patterns]
        for tech, patterns in GATED_TECH.items()
        if tech not in allowed
    }
    violations = []
    for path in iter_files(root):
        if not is_manifest(root, path):
            continue
        text = read_text(path)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            code = strip_comment(line)
            if not code:
                continue
            for tech, patterns in compiled.items():
                if any(p.search(code) for p in patterns):
                    violations.append(
                        Violation(
                            "R2",
                            f"{_rel(root, path)}:{lineno}",
                            f"게이트 기술 '{tech}'에 채택(accepted) ADR이 없다. docs/guides/tech-adoption.md 참고.",
                        )
                    )
    return violations


def check_ground_truth_isolation(root: Path) -> list[Violation]:
    """R4: 분석 플랫폼 코드가 정답 영역을 참조하지 않는지 검사한다."""
    patterns = [re.compile(p, re.IGNORECASE | re.MULTILINE) for p in GROUND_TRUTH_PATTERNS]
    violations = []
    for path in _iter_dirs(root, GROUND_TRUTH_SCAN_DIRS):
        if not is_code_file(path):
            continue
        text = read_text(path) or ""
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in patterns):
                violations.append(
                    Violation(
                        "R4",
                        f"{_rel(root, path)}:{lineno}",
                        "분석 플랫폼 코드가 정답 영역(evaluation/, ground-truth)을 참조한다.",
                    )
                )
    return violations


def check_fault_channel_isolation(root: Path) -> list[Violation]:
    """R4: 분석 시스템 코드·runbook이 장애 주입 관리 API(`/admin/`)를 참조하지 않는지 검사한다 (실험 실행기만 사용)."""
    patterns = [re.compile(p) for p in FAULT_CHANNEL_PATTERNS]
    violations = []
    for path in _iter_dirs(root, GROUND_TRUTH_SCAN_DIRS):
        if not is_code_file(path):
            continue
        text = read_text(path) or ""
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in patterns):
                violations.append(
                    Violation(
                        "R4",
                        f"{_rel(root, path)}:{lineno}",
                        "분석 플랫폼이 장애 주입 관리 API(/admin/)를 참조한다. 조치는 대상 시스템 운영 수단만 사용한다.",
                    )
                )
    return violations


def check_scenario_leak(root: Path) -> list[Violation]:
    """R4: 장애 대상 시스템에 시나리오 ID·라벨이 들어가 텔레메트리로 새지 않는지 검사한다."""
    patterns = [re.compile(p) for p in SCENARIO_LEAK_PATTERNS]
    violations = []
    for path in _iter_dirs(root, SCENARIO_LEAK_SCAN_DIRS):
        if not is_code_file(path):
            continue
        text = read_text(path) or ""
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in patterns):
                violations.append(
                    Violation(
                        "R4",
                        f"{_rel(root, path)}:{lineno}",
                        "장애 대상 시스템에 시나리오 ID/라벨이 있다. 주입 스위치는 메커니즘 이름으로 짓는다.",
                    )
                )
    return violations


def _iter_dirs(root: Path, dirs: list[str]):
    for directory in dirs:
        yield from iter_files(root, root / directory)


# ---------------------------------------------------------------------------
# AWS: 허용된 AWS 서비스
# ---------------------------------------------------------------------------
_ARTIFACT = r"([A-Za-z0-9_.-]+)"
AWS_SDK_ARTIFACT_PATTERNS = [
    re.compile(r"software\.amazon\.awssdk:" + _ARTIFACT),
    re.compile(
        r"group\s*[=:]\s*[\"']software\.amazon\.awssdk[\"']\s*,\s*name\s*[=:]\s*[\"']" + _ARTIFACT + r"[\"']"
    ),
    re.compile(
        r"<groupId>\s*software\.amazon\.awssdk\s*</groupId>\s*<artifactId>\s*"
        + _ARTIFACT
        + r"\s*</artifactId>"
    ),
]
AWSPRING_ARTIFACT_PATTERNS = [
    re.compile(r"io\.awspring\.cloud:spring-cloud-aws(?:-starter)?(?:-([A-Za-z0-9-]+))?"),
    re.compile(
        r"group\s*[=:]\s*[\"']io\.awspring\.cloud[\"']\s*,\s*name\s*[=:]\s*[\"']spring-cloud-aws(?:-starter)?(?:-([A-Za-z0-9-]+))?[\"']"
    ),
    re.compile(
        r"<groupId>\s*io\.awspring\.cloud\s*</groupId>\s*<artifactId>\s*spring-cloud-aws(?:-starter)?(?:-([A-Za-z0-9-]+))?\s*</artifactId>"
    ),
]
AWS_JS_CLIENT_PATTERN = re.compile(r"@aws-sdk/client-([a-z0-9-]+)")
BOTO_CLIENT_PATTERN = re.compile(
    r"\b\w*(?:boto3|session)\w*(?:\(\))?\.(?:client|resource)\(\s*(?:service_name\s*=\s*)?[\"']([A-Za-z0-9-]+)[\"']",
    re.IGNORECASE,
)
_SHELL_SEGMENT_SPLIT = re.compile(r"&&|\|\||\$\(|[;|&()`]")
_SHELL_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=.*")
_AWS_SERVICE_TOKEN = re.compile(r"[a-z0-9][a-z0-9-]*")


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _without_comment_lines(text: str) -> str:
    """주석 줄을 빈 줄로 바꾼다. 줄 번호는 유지한다."""
    return "\n".join(strip_comment(line) for line in text.splitlines())


def aws_manifest_services(text: str) -> list[tuple[int, str, str]]:
    """매니페스트에서 허용되지 않은 AWS 의존성을 (줄, 좌표, 서비스)로 돌려준다."""
    code = _without_comment_lines(text)
    found: list[tuple[int, str, str]] = []
    for pattern in AWS_SDK_ARTIFACT_PATTERNS:
        for match in pattern.finditer(code):
            artifact = match.group(1)
            if artifact not in ALLOWED_AWS_SERVICES and artifact not in AWS_SDK_INFRA_ARTIFACTS:
                found.append((_line_of(code, match.start()), f"software.amazon.awssdk:{artifact}", artifact))
    for pattern in AWSPRING_ARTIFACT_PATTERNS:
        for match in pattern.finditer(code):
            suffix = match.group(1) or ""
            if suffix in AWSPRING_INFRA_ARTIFACTS:
                continue
            service = AWSPRING_SERVICE_ALIASES.get(suffix, suffix)
            if service not in ALLOWED_AWS_SERVICES:
                found.append((_line_of(code, match.start()), match.group(0), service))
    for match in AWS_JS_CLIENT_PATTERN.finditer(code):
        service = match.group(1)
        if service not in ALLOWED_AWS_SERVICES:
            found.append((_line_of(code, match.start()), match.group(0), service))
    return sorted(found)


def _strip_shell_comment(line: str) -> str:
    """따옴표 밖의 `#` 주석을 지운다. `#`은 줄 처음이나 공백 뒤일 때만 주석이다."""
    quote: str | None = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _shell_logical_lines(text: str):
    """`\\` 줄 잇기를 합쳐 (시작 줄 번호, 논리 줄)을 낸다."""
    buffer: list[str] = []
    start = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not buffer:
            start = lineno
        line = _strip_shell_comment(raw)
        if line.rstrip().endswith("\\"):
            buffer.append(line.rstrip()[:-1])
            continue
        buffer.append(line)
        yield start, " ".join(buffer)
        buffer = []
    if buffer:
        yield start, " ".join(buffer)


def aws_cli_services(line: str) -> list[str]:
    """셸 한 줄에서 `aws [전역 옵션] <서비스>`, `awslocal <서비스>`의 서비스 이름을 뽑는다."""
    services = []
    for segment in _SHELL_SEGMENT_SPLIT.split(line):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        while tokens and (
            tokens[0] in SHELL_COMMAND_PREFIXES or tokens[0] == "{" or _SHELL_ASSIGNMENT.fullmatch(tokens[0])
        ):
            tokens.pop(0)
        if not tokens or tokens[0].rsplit("/", 1)[-1] not in {"aws", "awslocal"}:
            continue
        index = 1
        while index < len(tokens) and tokens[index].startswith("-"):
            option = tokens[index]
            index += 2 if ("=" not in option and option in AWS_CLI_VALUE_OPTIONS) else 1
        if index >= len(tokens):
            continue
        service = tokens[index]
        if not _AWS_SERVICE_TOKEN.fullmatch(service) or service in AWS_CLI_NON_SERVICE_COMMANDS:
            continue
        services.append(service)
    return services


def is_shell_script(root: Path, path: Path, text: str) -> bool:
    if path.suffix in {".sh", ".bash"}:
        return True
    if not _rel(root, path).startswith("infra/"):
        return False
    first = text.split("\n", 1)[0]
    return first.startswith("#!") and re.search(r"\b(ba|z|da)?sh\b", first) is not None


def check_aws_services(root: Path) -> list[Violation]:
    """AWS: ALLOWED_AWS_SERVICES 밖의 AWS 서비스를 쓰지 않는지 검사한다 (ADR-0002)."""
    allowed = ", ".join(sorted(ALLOWED_AWS_SERVICES))
    violations = []

    def report(path: Path, lineno: int, what: str) -> None:
        violations.append(
            Violation(
                "AWS",
                f"{_rel(root, path)}:{lineno}",
                f"허용되지 않은 AWS 서비스: {what}. 허용 목록은 {allowed} (변경은 ADR로).",
            )
        )

    for path in iter_files(root):
        rel = _rel(root, path)
        manifest = is_manifest(root, path)
        is_python = path.suffix == ".py" and not rel.startswith("tools/")
        maybe_shell = path.suffix in {".sh", ".bash"} or rel.startswith("infra/")
        if not (manifest or is_python or maybe_shell):
            continue
        text = read_text(path)
        if text is None:
            continue
        if manifest:
            for lineno, coordinate, service in aws_manifest_services(text):
                report(path, lineno, f"{coordinate} ({service})")
        if maybe_shell and is_shell_script(root, path, text):
            for lineno, line in _shell_logical_lines(text):
                for service in aws_cli_services(line):
                    if service not in ALLOWED_AWS_SERVICES:
                        report(path, lineno, f"aws CLI '{service}'")
        if is_python:
            for lineno, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                for match in BOTO_CLIENT_PATTERN.finditer(line):
                    service = match.group(1).lower()
                    if service not in ALLOWED_AWS_SERVICES:
                        report(path, lineno, f"boto3 client '{service}'")
    return violations


# ---------------------------------------------------------------------------
# NAMING: 금지 타입 이름
# ---------------------------------------------------------------------------
_JAVA_STRING = re.compile(r'"(?:\\.|[^"\\])*"')


def forbidden_name_reasons(name: str, kind: str, language: str) -> list[str]:
    reasons = []
    suffix = FORBIDDEN_NAME_SUFFIX.search(name)
    if suffix:
        reasons.append(f"'{suffix.group(1)}' 접미사")
    prefix = FORBIDDEN_NAME_PREFIX.match(name)
    if prefix:
        reasons.append(f"'{prefix.group(1)}' 접두사")
    if language == "java" and kind == "interface" and JAVA_INTERFACE_I_PREFIX.match(name):
        reasons.append("'I' 접두사 인터페이스")
    return reasons


def java_type_declarations(text: str):
    """(줄, 종류, 이름)을 낸다. 주석과 문자열 리터럴은 무시한다."""
    in_block_comment = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw
        if in_block_comment:
            if "*/" not in line:
                continue
            line = line.split("*/", 1)[1]
            in_block_comment = False
        line = _JAVA_STRING.sub('""', line)
        line = re.sub(r"/\*.*?\*/", " ", line)
        if "/*" in line:
            line, in_block_comment = line.split("/*", 1)[0], True
        line = line.split("//", 1)[0]
        for match in JAVA_TYPE_DECLARATION.finditer(line):
            kind = "annotation" if match.group(1) else match.group(2)
            yield lineno, kind, match.group(3)


def forbidden_python_packages(rel: str) -> list[str]:
    """Python 파일 상대 경로의 상위 디렉터리 중 금지 패키지 이름인 디렉터리 경로 목록."""
    parts = rel.split("/")[:-1]
    return [
        "/".join(parts[: index + 1]) for index, part in enumerate(parts) if part in FORBIDDEN_PYTHON_PACKAGES
    ]


def check_forbidden_directories(root: Path) -> list[Violation]:
    """STRUCTURE: 외부 코드 보관 디렉터리를 만들지 않는다. 출처는 NOTICE·소스 헤더에 기록한다."""
    violations = []
    for name in sorted(FORBIDDEN_DIRECTORY_NAMES):
        candidate = root / name
        if candidate.is_dir():
            violations.append(
                Violation(
                    "STRUCTURE",
                    name,
                    f"금지 디렉터리 '{name}'. 외부 코드 출처는 NOTICE와 소스 헤더에 기록한다.",
                )
            )
    for path in iter_files(root):
        parts = path.relative_to(root).parts
        if any(part in FORBIDDEN_DIRECTORY_NAMES for part in parts):
            violations.append(
                Violation(
                    "STRUCTURE", _rel(root, path), "금지 디렉터리 경로. 외부 코드 출처는 NOTICE에 기록한다."
                )
            )
            break
    return violations


def check_naming(root: Path) -> list[Violation]:
    """NAMING: 책임이 드러나지 않는 타입·Python 패키지 이름을 쓰지 않는지 검사한다 (design-conventions §2.2, §3.2)."""
    violations = []
    reported_packages: set[str] = set()
    for path in iter_files(root):
        if path.suffix not in {".java", ".py"}:
            continue
        rel = _rel(root, path)
        if rel.startswith(NAMING_EXCLUDED_PATHS):
            continue
        if path.suffix == ".py":
            for package in forbidden_python_packages(rel):
                if package in reported_packages:
                    continue
                reported_packages.add(package)
                violations.append(
                    Violation(
                        "NAMING",
                        package,
                        f"금지 패키지 이름 '{package.rsplit('/', 1)[-1]}'. 역할 이름을 쓴다 (예: persistence, config).",
                    )
                )
        text = read_text(path)
        if text is None:
            continue
        if path.suffix == ".java":
            declarations = java_type_declarations(text)
            language = "java"
        else:
            declarations = (
                (lineno, "class", match.group(1))
                for lineno, line in enumerate(text.splitlines(), 1)
                if (match := PYTHON_CLASS_DECLARATION.match(line))
            )
            language = "python"
        for lineno, kind, name in declarations:
            reasons = forbidden_name_reasons(name, kind, language)
            if reasons:
                violations.append(
                    Violation(
                        "NAMING",
                        f"{rel}:{lineno}",
                        f"금지 이름 {kind} {name} ({', '.join(reasons)}). 책임이 드러나는 이름을 쓴다 (design-conventions §3.2).",
                    )
                )
    return violations


# ---------------------------------------------------------------------------
# ALLOW: 파일 단위 허용 표식
#   // guardrails: allow-file NAMING — <사유>     (Java 등)
#   # guardrails: allow-file NAMING — <사유>      (Python, 셸 등)
# 파일 앞 ALLOW_MARKER_MAX_LINES 줄 안에만 둘 수 있고, 사유는 필수다.
# 허용할 수 있는 규칙은 ALLOW_FILE_RULES 뿐이다. R2·AWS는 ADR로, R4·R7·ADR·R3는 고쳐서 푼다.
# ---------------------------------------------------------------------------
ALLOW_FILE_RULES: frozenset[str] = frozenset({"NAMING"})
ALLOW_MARKER_MAX_LINES = 20
ALLOW_MARKER = re.compile(r"^\s*(?://|#)\s*guardrails:\s*allow-file\b(?P<body>.*)$")
ALLOW_MARKER_BODY = re.compile(
    r"^\s+(?P<rules>[A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*)\s*(?:(?:—|–|--|-|:)\s*(?P<reason>.*))?$"
)
ALLOW_MARKER_FORMAT = "`guardrails: allow-file <RULE>[,<RULE>] — <사유>`"


def _head_lines(path: Path, limit: int) -> list[str]:
    try:
        with path.open(encoding="utf-8") as handle:
            return [line.rstrip("\n") for _, line in zip(range(limit), handle, strict=False)]
    except (UnicodeDecodeError, OSError):
        return []


def parse_allow_markers(lines: list[str]) -> tuple[set[str], list[tuple[int, str]]]:
    """앞 줄들에서 허용 규칙 집합과 (줄, 문제) 목록을 돌려준다. 문제가 있는 표식은 아무것도 허용하지 않는다."""
    allowed: set[str] = set()
    problems: list[tuple[int, str]] = []
    for lineno, line in enumerate(lines[:ALLOW_MARKER_MAX_LINES], 1):
        marker = ALLOW_MARKER.match(line)
        if not marker:
            continue
        body = ALLOW_MARKER_BODY.match(marker.group("body"))
        if not body:
            problems.append((lineno, f"허용 표식 형식이 틀렸다. {ALLOW_MARKER_FORMAT}"))
            continue
        rules = [rule.strip() for rule in body.group("rules").split(",")]
        unknown = [rule for rule in rules if rule not in ALLOW_FILE_RULES]
        reason = (body.group("reason") or "").strip()
        if unknown:
            problems.append(
                (
                    lineno,
                    f"파일 단위로 허용할 수 없는 규칙: {', '.join(unknown)} (허용 가능: {', '.join(sorted(ALLOW_FILE_RULES))})",
                )
            )
        if not reason:
            problems.append((lineno, f"허용 표식에 사유가 없다. {ALLOW_MARKER_FORMAT}"))
        if unknown or not reason:
            continue
        allowed.update(rules)
    return allowed, problems


def check_allow_markers(root: Path) -> list[Violation]:
    """ALLOW: 파일 단위 허용 표식이 형식·사유·규칙 제한을 지키는지 검사한다."""
    violations = []
    for path in iter_files(root):
        if not (is_code_file(path) or path.suffix in {".ts", ".js", ".mjs"}):
            continue
        _, problems = parse_allow_markers(_head_lines(path, ALLOW_MARKER_MAX_LINES))
        for lineno, message in problems:
            violations.append(Violation("ALLOW", f"{_rel(root, path)}:{lineno}", message))
    return violations


def _violation_file(path: str) -> str:
    file_part, _, lineno = path.rpartition(":")
    return file_part if file_part and lineno.isdigit() else path


def apply_file_allowances(root: Path, violations: list[Violation]) -> list[Violation]:
    """올바른 허용 표식이 있는 파일의 해당 규칙 위반을 걸러낸다."""
    cache: dict[str, set[str]] = {}
    kept = []
    for violation in violations:
        if violation.rule in ALLOW_FILE_RULES:
            rel = _violation_file(violation.path)
            if rel not in cache:
                cache[rel] = parse_allow_markers(_head_lines(root / rel, ALLOW_MARKER_MAX_LINES))[0]
            if violation.rule in cache[rel]:
                continue
        kept.append(violation)
    return kept


def spec_digest(root: Path) -> str | None:
    path = root / SPEC_PATH
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_spec_integrity(root: Path) -> list[Violation]:
    """R7: 원본 기획서가 승인 없이 바뀌지 않았는지 검사한다."""
    digest = spec_digest(root)
    if digest is None:
        return [Violation("R7", SPEC_PATH.as_posix(), "원본 기획서가 없다.")]
    checksum_file = root / SPEC_CHECKSUM_PATH
    if not checksum_file.exists():
        return [
            Violation(
                "R7",
                SPEC_CHECKSUM_PATH.as_posix(),
                "체크섬 파일이 없다. 사용자가 `make approve-spec`을 실행해야 한다.",
            )
        ]
    if checksum_file.read_text(encoding="utf-8").strip() != digest:
        return [
            Violation(
                "R7",
                SPEC_PATH.as_posix(),
                "원본 기획서가 승인 없이 바뀌었다. 되돌리거나 사용자 승인 후 `make approve-spec`.",
            )
        ]
    return []


def check_experiment_reports(root: Path) -> list[Violation]:
    """R3: 실험 보고서에 원시 데이터와 재현 명령이 있는지 검사한다."""
    violations = []
    directory = root / "docs/experiments"
    if not directory.exists():
        return violations
    for path in sorted(directory.glob("*.md")):
        if path.name in {"TEMPLATE.md", "README.md"}:
            continue
        sections = markdown_sections(read_text(path) or "")
        for name in EXPERIMENT_REQUIRED_SECTIONS:
            if name not in sections or is_placeholder(sections[name]):
                violations.append(Violation("R3", _rel(root, path), f"'## {name}' 절이 없거나 비어 있다."))
    return violations


INFRA_COMPOSE_PATH = "infra/compose.yaml"
INFRA_INVENTORY_PATH = "infra/inventory.toml"
INFRA_REQUIRED_KEYS = ("kind", "purpose", "decision", "remove_when")


def parse_compose_services(text: str) -> dict[str, dict[str, str]]:
    """compose services의 이름과 image/build 여부만 읽는다."""
    services: dict[str, dict[str, str]] = {}
    current = None
    in_services = False
    for line in text.splitlines():
        if line.strip() == "services:":
            in_services = True
            continue
        if in_services and line and not line.startswith(" "):
            in_services = False
        if not in_services:
            continue
        name = re.match(r"^  ([a-z0-9-]+):\s*$", line)
        if name:
            current = name.group(1)
            services[current] = {}
            continue
        if current is None:
            continue
        image = re.match(r"^    image:\s*(\S+)", line)
        if image:
            services[current]["image"] = image.group(1)
        if re.match(r"^    build:", line):
            services[current]["build"] = "true"
    return services


def adr_is_accepted(root: Path, decision: str) -> bool:
    if not re.fullmatch(r"ADR-\d{4}", decision):
        return False
    matches = sorted((root / "docs/decisions").glob(f"{decision[4:]}-*.md"))
    if not matches:
        return False
    head = "\n".join((read_text(matches[0]) or "").splitlines()[:20])
    return re.search(r"^status:\s*accepted\s*$", head, re.MULTILINE) is not None


def check_infra_admission(root: Path) -> list[Violation]:
    """인프라 서비스는 인벤토리 등재 + 근거(ADR) 없이 추가·교체할 수 없다 (R2, R13)."""
    compose_path = root / INFRA_COMPOSE_PATH
    inventory_path = root / INFRA_INVENTORY_PATH
    if not compose_path.exists():
        return []
    if not inventory_path.exists():
        return [
            Violation(
                "R2", INFRA_INVENTORY_PATH, "인프라 인벤토리가 없다. infra/inventory.toml 등재 후 변경한다."
            )
        ]
    try:
        inventory = tomllib.loads(read_text(inventory_path) or "")
    except tomllib.TOMLDecodeError as error:
        return [Violation("R2", INFRA_INVENTORY_PATH, f"TOML 파싱 실패: {error}")]
    services = inventory.get("services", {})
    composed = parse_compose_services(read_text(compose_path) or "")
    violations: list[Violation] = []
    for name, definition in sorted(composed.items()):
        entry = services.get(name)
        if entry is None:
            violations.append(
                Violation(
                    "R2",
                    INFRA_COMPOSE_PATH,
                    f"서비스 '{name}'가 인벤토리에 없다. 목적·근거·제거 조건과 ADR을 먼저 기록한다.",
                )
            )
            continue
        missing = [key for key in INFRA_REQUIRED_KEYS if not str(entry.get(key, "")).strip()]
        if missing:
            violations.append(
                Violation("R2", INFRA_INVENTORY_PATH, f"[services.{name}] 필수 키 누락: {', '.join(missing)}")
            )
            continue
        if entry["kind"] not in {"external", "code"}:
            violations.append(
                Violation("R2", INFRA_INVENTORY_PATH, f"[services.{name}] kind는 external 또는 code다.")
            )
        if "image" in definition:
            if entry["kind"] != "external":
                violations.append(
                    Violation(
                        "R2", INFRA_INVENTORY_PATH, f"[services.{name}] 이미지 서비스는 kind = external이다."
                    )
                )
            expected = hashlib.sha256(definition["image"].encode()).hexdigest()
            if entry.get("image_sha256") != expected:
                violations.append(
                    Violation(
                        "R2",
                        INFRA_INVENTORY_PATH,
                        f"[services.{name}] 이미지가 인벤토리와 다르다. 교체 근거와 ADR을 기록하고 image_sha256을 갱신한다.",
                    )
                )
            if not adr_is_accepted(root, str(entry["decision"])):
                violations.append(
                    Violation(
                        "R2",
                        INFRA_INVENTORY_PATH,
                        f"[services.{name}] decision '{entry['decision']}'이 accepted ADR이 아니다.",
                    )
                )
        elif "build" in definition:
            if entry["kind"] != "code":
                violations.append(
                    Violation("R2", INFRA_INVENTORY_PATH, f"[services.{name}] 빌드 서비스는 kind = code다.")
                )
        else:
            violations.append(
                Violation("R2", INFRA_COMPOSE_PATH, f"[services.{name}] image 또는 build 정의가 없다.")
            )
    for name in sorted(set(services) - set(composed)):
        violations.append(
            Violation(
                "R2",
                INFRA_INVENTORY_PATH,
                f"[services.{name}]가 compose에 없다. 제거했으면 인벤토리에서도 제거한다.",
            )
        )
    return violations


CHECKS = [
    check_spec_integrity,
    check_gated_tech,
    check_infra_admission,
    check_aws_services,
    check_ground_truth_isolation,
    check_fault_channel_isolation,
    check_scenario_leak,
    check_naming,
    check_forbidden_directories,
    check_adrs,
    check_experiment_reports,
    check_allow_markers,
]


def run_all(root: Path) -> list[Violation]:
    violations: list[Violation] = []
    for check in CHECKS:
        violations.extend(check(root))
    return apply_file_allowances(root, violations)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--approve-spec", action="store_true", help="(사용자 전용) PROJECT.md 현재 내용을 승인한다"
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.approve_spec:
        digest = spec_digest(root)
        if digest is None:
            print(f"{SPEC_PATH} 가 없다.", file=sys.stderr)
            return 1
        checksum_file = root / SPEC_CHECKSUM_PATH
        checksum_file.parent.mkdir(parents=True, exist_ok=True)
        checksum_file.write_text(digest + "\n", encoding="utf-8")
        print(f"승인됨: {SPEC_PATH} sha256={digest[:12]}…")
        return 0

    violations = run_all(root)
    if violations:
        print(f"guardrails: 위반 {len(violations)}건", file=sys.stderr)
        for violation in violations:
            print(f"  {violation}", file=sys.stderr)
        print("규칙: AGENTS.md §1. 검사를 우회하지 말고 원인을 고친다 (R8).", file=sys.stderr)
        return 1
    print(f"guardrails: OK ({len(CHECKS)}개 검사)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
