"""시험 사전 점검 (Phase 15): 스택·모델·데이터베이스 준비 상태를 시험 전에 확인.

장기 시험을 띄우기 전에 실패 지점을 빨리 드러낸다 (EXP-0017: 호스트 절전, EXP-0019: 콜드스타트, 시험 중 DB 단절).
종료 코드 0 = 전부 정상, 1 = 하나 이상 실패. 실패 항목은 조치 힌트를 함께 출력한다.

사용: uv run --project intelligence python experiments/tools/preflight.py [--prometheus-url URL]
제공자 점검은 llm-provider /health/upstream 기준(로컬·외부 다중 제공자 공통).
"""

import argparse
import json
import socket
import sys
import urllib.request
from collections.abc import Callable

HEALTH = [
    ("chat-api", "http://localhost:8080/actuator/health/readiness"),
    ("agent-orchestrator", "http://localhost:8081/actuator/health/readiness"),
    ("usage-service", "http://localhost:8083/actuator/health/readiness"),
    ("llm-gateway", "http://localhost:8082/actuator/health/readiness"),
    ("tool-runtime", "http://localhost:8084/actuator/health/readiness"),
    ("llm-provider", "http://localhost:8090/health"),
]
SOCKETS = [("postgres", "localhost", 5432), ("intelligence-db", "localhost", 5433)]
UPSTREAM = "http://localhost:8090/health/upstream"
MODELS = "http://localhost:8090/v1/models"
MODEL_PREFIX = "aiops-chat-"


def _get(url: str, timeout: float = 3.0) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 (로컬 확인)
        return response.read().decode("utf-8", "replace")


def check_http(url: str) -> tuple[bool, str]:
    try:
        body = _get(url)
    except OSError as error:
        return False, type(error).__name__
    if "UP" in body or '"status":"ok"' in body.replace(" ", ""):
        return True, "UP"
    return True, body.strip()[:60]


def check_prometheus(url: str) -> tuple[bool, str]:
    try:
        _get(url + "/-/ready")
        body = json.loads(_get(url + "/api/v1/query?query=up"))
    except OSError as error:
        return False, type(error).__name__
    except json.JSONDecodeError:
        return False, "응답 아님"
    targets = [result["value"][1] for result in body.get("data", {}).get("result", [])]
    return (True, f"up {len(targets)}개") if targets else (False, "up 시리즈 0건")


def check_upstream() -> tuple[bool, str]:
    """설정된 제공자 전체(로컬·외부)의 모델 존재 확인. 단일 Ollama 전용 검사 대체."""
    try:
        body = json.loads(_get(UPSTREAM))
    except OSError as error:
        return False, type(error).__name__
    except json.JSONDecodeError:
        return False, "응답 아님"
    status = body.get("status")
    fallbacks = body.get("fallbacks") or []
    if fallbacks:
        print(
            f"WARN fallback active: default={body.get('default_provider')} fallbacks={','.join(fallbacks)}"
            " — 장애 시험은 LLM_PROVIDER_FALLBACKS=로 비활성 권장",
            file=sys.stderr,
        )
    if status == "UP":
        return True, "UP"
    return False, str(body.get("detail") or body.get("missing_models") or status)


def check_models() -> tuple[bool, str]:
    try:
        body = json.loads(_get(MODELS))
    except OSError as error:
        return False, type(error).__name__
    except json.JSONDecodeError:
        return False, "응답 아님"
    names = [m.get("id", "") for m in body.get("data", [])]
    wanted = [name for name in names if name.startswith(MODEL_PREFIX)]
    return (True, f"{MODEL_PREFIX}* {len(wanted)}개") if wanted else (False, f"{MODEL_PREFIX}* 없음")


def check_port(host: str, port: int) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=2.0):
            return True, "open"
    except OSError as error:
        return False, type(error).__name__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--prometheus-url", default="http://127.0.0.1:19090")
    args = parser.parse_args(argv)
    checks: list[tuple[str, Callable[[], tuple[bool, str]]]] = [
        *((name, (lambda url=url: check_http(url))) for name, url in HEALTH),
        *((name, (lambda host=host, port=port: check_port(host, port))) for name, host, port in SOCKETS),
        ("prometheus", lambda: check_prometheus(args.prometheus_url)),
        ("llm-provider upstream", check_upstream),
        ("llm-provider models", check_models),
    ]
    failed = 0
    for name, check in checks:
        ok, detail = check()
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
        failed += 0 if ok else 1
    if sys.platform == "darwin":
        print(
            "안내: 장기 시험은 caffeinate -dimsu로 감싸 절전을 막는다 (EXP-0017 시험 1: 절전으로 78분 지연)"
        )
    if failed:
        print(
            f"사전 점검 실패 {failed}건. `make up`과 LLM_PROVIDERS·키 설정을 확인한다.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
