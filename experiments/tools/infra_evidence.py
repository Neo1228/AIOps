"""인프라 증거 캡처: Grafana 대시보드와 Tempo trace 화면을 실제 PNG로 저장한다.

OMP 채팅·PR에 붙일 수 있도록 metrics·trace 스크린샷과 Markdown manifest를 만든다.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

DEFAULT_GRAFANA = "http://127.0.0.1:13000"
DEFAULT_DASHBOARD = "aiops-target-system"
DEFAULT_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grafana-url", default=os.getenv("GRAFANA_URL", DEFAULT_GRAFANA))
    parser.add_argument("--user", default=os.getenv("GRAFANA_USER", "admin"))
    parser.add_argument("--password", default=os.getenv("GRAFANA_PASSWORD", "admin"))
    parser.add_argument("--dashboard-uid", default=DEFAULT_DASHBOARD)
    parser.add_argument("--trace-id", required=True)
    parser.add_argument("--from", dest="from_ms", type=int, required=True)
    parser.add_argument("--to", dest="to_ms", type=int, required=True)
    parser.add_argument("--interval", default="", help="Grafana query interval (for example 1m, 5m)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--chrome", default=os.getenv("CHROME_PATH", DEFAULT_CHROME))
    args = parser.parse_args()
    if args.to_ms <= args.from_ms:
        parser.error("--to must be greater than --from")
    if not Path(args.chrome).exists():
        print(json.dumps({"ok": False, "error": f"chrome not found: {args.chrome}"}))
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"ok": False, "error": "playwright not installed"}))
        return 2
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=args.chrome,
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            _login(page, args)
            metrics = _capture_dashboard(page, args)
            trace = _capture_trace(page, args)
            browser.close()
    except Exception as error:  # noqa: BLE001 — CLI 오류를 JSON으로 반환
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1
    elapsed = round(time.monotonic() - started, 3)
    manifest = {
        "ok": True,
        "generated_at": datetime.now(UTC).isoformat(),
        "elapsed_seconds": elapsed,
        "grafana_url": args.grafana_url,
        "from_ms": args.from_ms,
        "to_ms": args.to_ms,
        "interval": args.interval,
        "trace_id": args.trace_id,
        "metrics": metrics,
        "trace": trace,
    }
    (args.out / "evidence.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    markdown = (
        "# Infrastructure evidence\n\n"
        f"- time range: `{args.from_ms}` ~ `{args.to_ms}`\n"
        f"- interval: `{args.interval or 'auto'}`\n"
        f"- trace: `{args.trace_id}`\n\n"
        "## Metrics\n\n"
        f"![Grafana metrics]({metrics['path']})\n\n"
        "## Trace\n\n"
        f"![Tempo trace]({trace['path']})\n"
    )
    (args.out / "evidence.md").write_text(markdown, encoding="utf-8")
    print(json.dumps({**manifest, "markdown": markdown}, ensure_ascii=False))
    return 0


def _login(page, args: argparse.Namespace) -> None:
    page.goto(args.grafana_url.rstrip("/") + "/login", wait_until="networkidle")
    page.fill('input[name="user"]', args.user)
    page.fill('input[name="password"]', args.password)
    page.press('input[name="password"]', "Enter")
    page.wait_for_timeout(1500)
    skip = page.get_by_role("button", name="Skip")
    if skip.count() > 0:
        skip.first.click()
        page.wait_for_timeout(800)


def dashboard_url(grafana_url: str, dashboard_uid: str, from_ms: int, to_ms: int, interval: str = "") -> str:
    suffix = f"&interval={quote(interval)}" if interval else ""
    return (
        f"{grafana_url.rstrip('/')}/d/{quote(dashboard_uid)}"
        f"?orgId=1&from={from_ms}&to={to_ms}&kiosk&refresh={suffix}"
    )


def trace_url(grafana_url: str, trace_id: str, from_ms: int, to_ms: int) -> str:
    left = {
        "datasource": {"type": "tempo", "uid": "tempo"},
        "queries": [{"refId": "A", "query": trace_id, "queryType": "traceql"}],
        "range": {"from": str(from_ms), "to": str(to_ms)},
    }
    return f"{grafana_url.rstrip('/')}/explore?orgId=1&left=" + quote(json.dumps(left, separators=(",", ":")))


def _capture_dashboard(page, args: argparse.Namespace) -> dict[str, object]:
    path = args.out / "metrics.png"
    url = dashboard_url(args.grafana_url, args.dashboard_uid, args.from_ms, args.to_ms, args.interval)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(path), full_page=True)
    return {"path": str(path), "dashboard_uid": args.dashboard_uid, "url": url}


def _capture_trace(page, args: argparse.Namespace) -> dict[str, object]:
    path = args.out / "trace.png"
    url = trace_url(args.grafana_url, args.trace_id, args.from_ms, args.to_ms)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(path), full_page=True)
    return {"path": str(path), "url": url}


if __name__ == "__main__":
    raise SystemExit(main())
