"""Grafana dashboard·Tempo trace를 실제 PNG로 캡처하는 내부 API (ADR-0063)."""
# ruff: noqa: E501 — 생성 HTML 템플릿 줄 길이

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated
from urllib.parse import quote

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

ROOT = Path(os.getenv("EVIDENCE_DIR", "/evidence"))
GRAFANA = os.getenv("GRAFANA_URL", "http://grafana:3000")
GRAFANA_PUBLIC = os.getenv("GRAFANA_PUBLIC_URL", "http://127.0.0.1:13000")
GRAFANA_USER = os.getenv("GRAFANA_USER", "admin")
GRAFANA_PASSWORD = os.getenv("GRAFANA_PASSWORD", "admin")
TOKEN = os.getenv("EVIDENCE_CAPTURE_TOKEN", "")
MAX_RANGE_MS = 24 * 60 * 60 * 1000
DASHBOARDS = {
    "aiops-target-system": {
        2: ("요청률", "서비스별 HTTP 요청률입니다."),
        3: ("오류율 (5xx 비율)", "HTTP 5xx 응답 비율입니다."),
        4: ("p95 지연", "HTTP 요청 지연 p95입니다."),
        6: ("DB 사용 중", "HikariCP 활성 커넥션 수입니다."),
        7: ("DB 대기", "커넥션 획득 대기 요청 수입니다."),
        8: ("DB 획득 timeout", "커넥션 획득 timeout 횟수입니다."),
        10: ("모델 호출 p95", "LLM 호출 지연 p95입니다."),
        11: ("모델 호출 수", "error.type별 모델 호출 수입니다."),
        12: ("토큰", "모델 토큰 처리율입니다."),
        13: ("Agent Run p95", "Agent Run 지연 p95입니다."),
        14: ("Agent Run 수", "error.type별 Agent Run 수입니다."),
        15: ("툴 실행 p95", "툴 실행 지연 p95입니다."),
        17: ("SQS 발행", "model-usage-events 발행량입니다."),
        18: ("SQS 소비·중복", "usage-service 소비와 중복입니다."),
        19: ("SQS 처리 실패", "error.type별 처리 실패입니다."),
        24: ("SQS 대기 메시지", "model-usage-events 큐 상태별 메시지 수입니다."),
        25: ("SQS DLQ 메시지", "model-usage-events-dlq 큐 상태별 메시지 수입니다."),
        26: ("컨테이너 메모리", "컨테이너별 working set 메모리입니다."),
        27: ("컨테이너 CPU", "컨테이너별 CPU 사용률입니다."),
        28: ("메모리 한도 대비", "컨테이너 메모리 한도 대비 사용 비율입니다."),
        29: ("컨테이너 네트워크", "컨테이너별 수신·송신 처리량입니다."),
    },
    "aiops-postgres": {
        1: ("PostgreSQL Connections", "PostgreSQL 연결 상태입니다."),
        2: ("Database size", "데이터베이스 크기입니다."),
        3: ("Tuple activity", "tuple 활동량입니다."),
        4: ("Cache hit ratio", "버퍼 캐시 적중률입니다."),
    },
    "aiops-logs": {
        1: ("Service logs", "Loki 서비스 로그입니다."),
    },
    "aiops-spanmetrics": {
        1: ("Span calls/sec by service", "서비스별 span 호출률입니다."),
        2: ("Span p95 latency (ms)", "span 지연 p95입니다."),
        3: ("Top span names", "상위 span 이름입니다."),
        4: ("Non-OK spans/sec", "비정상 span 비율입니다."),
        5: ("Span count", "span 수입니다."),
    },
    "aiops-traces": {
        1: ("Trace search", "Tempo trace 검색 결과입니다."),
    },
}
_CAPTURE_LOCK = threading.Lock()

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

app = FastAPI(title="evidence-capture", version="0.1.0")


class CaptureRequest(BaseModel):
    """에이전트 캡처 요청. 시각은 ISO-8601 오프셋 포함."""

    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    from_time: str = Field(alias="from")
    to_time: str = Field(alias="to")
    interval: str = Field(default="1m", pattern=r"^[0-9]+(ms|s|m|h)$")
    panel_id: int = Field(default=4, ge=1, le=30)
    dashboard_uid: str = Field(default="aiops-target-system", pattern=r"^[a-z0-9-]+$")

    @field_validator("from_time", "to_time")
    @classmethod
    def aware_iso(cls, value: str) -> str:
        parsed = parse_instant(value)
        if parsed.tzinfo is None:
            raise ValueError("time must include an offset")
        return value


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/captures", status_code=201)
def capture(
    request: CaptureRequest, authorization: Annotated[str | None, Header()] = None
) -> dict[str, object]:
    require_token(authorization)
    start = parse_instant(request.from_time)
    end = parse_instant(request.to_time)
    if end <= start:
        raise HTTPException(status_code=422, detail="to must be after from")
    if int((end - start).total_seconds() * 1000) > MAX_RANGE_MS:
        raise HTTPException(status_code=422, detail="range must be 24h or less")
    if not _CAPTURE_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="capture busy")
    try:
        return run_capture(request, start, end)
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001 — 외부 브라우저 오류를 API 오류로 반환
        raise HTTPException(
            status_code=502, detail=f"capture failed: {type(error).__name__}: {error}"
        ) from error
    finally:
        _CAPTURE_LOCK.release()


def run_capture(request: CaptureRequest, start: datetime, end: datetime) -> dict[str, object]:
    from_ms = int(start.timestamp() * 1000)
    to_ms = int(end.timestamp() * 1000)
    capture_id = (
        f"{start.astimezone(UTC).strftime('%Y%m%dT%H%M%S')}-{request.trace_id[:8]}-{from_ms}"
        f"-{request.dashboard_uid}-{request.panel_id}"
    )
    out = ROOT / capture_id
    out.mkdir(parents=True, exist_ok=True)
    dashboard_panels = DASHBOARDS.get(request.dashboard_uid)
    if dashboard_panels is None or request.panel_id not in dashboard_panels:
        raise HTTPException(status_code=422, detail="unknown dashboard_uid or panel_id")
    panel_title, panel_description = dashboard_panels[request.panel_id]
    started = time.monotonic()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            login(page)
            metrics = capture_panel(
                page, out, to_ms, from_ms, request.interval, request.dashboard_uid, request.panel_id
            )
            observation = panel_observation(page)
            trace, trace_observation = capture_trace(page, out, request.trace_id, from_ms, to_ms)
        finally:
            browser.close()
    manifest = {
        "ok": True,
        "generated_at": datetime.now(UTC).isoformat(),
        "capture_id": capture_id,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "from_ms": from_ms,
        "to_ms": to_ms,
        "interval": request.interval,
        "trace_id": request.trace_id,
        "trace_observation": trace_observation,
        "dashboard_uid": request.dashboard_uid,
        "dashboard_url": public_panel_url(
            request.dashboard_uid, request.panel_id, from_ms, to_ms, request.interval
        ),
        "trace_explore_url": public_trace_url(request.trace_id, from_ms, to_ms),
        "panel_id": request.panel_id,
        "panel_title": panel_title,
        "panel_description": panel_description,
        "panel_observation": observation,
        "metrics": metrics,
        "trace": trace,
    }
    (out / "evidence.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "captured": True,
        "capture_id": capture_id,
        "generated_at": manifest["generated_at"],
        "trace_id": request.trace_id,
        "trace_observation": trace_observation,
        "from_ms": from_ms,
        "to_ms": to_ms,
        "interval": request.interval,
        "dashboard_uid": request.dashboard_uid,
        "dashboard_url": manifest["dashboard_url"],
        "trace_explore_url": manifest["trace_explore_url"],
        "panel_id": request.panel_id,
        "panel_title": panel_title,
        "panel_description": panel_description,
        "panel_observation": observation,
        "metrics_url": f"/v1/evidence/{capture_id}/metrics.png",
        "trace_url": f"/v1/evidence/{capture_id}/trace.png",
    }


def login(page: Page) -> None:
    page.goto(GRAFANA.rstrip("/") + "/login", wait_until="networkidle")
    page.fill('input[name="user"]', GRAFANA_USER)
    page.fill('input[name="password"]', GRAFANA_PASSWORD)
    page.press('input[name="password"]', "Enter")
    page.wait_for_timeout(1500)
    skip = page.get_by_role("button", name="Skip")
    if skip.count() > 0:
        skip.first.click()
        page.wait_for_timeout(800)


def panel_url(from_ms: int, to_ms: int, interval: str, dashboard_uid: str, panel_id: int) -> str:
    return (
        f"{GRAFANA.rstrip('/')}/d-solo/{quote(dashboard_uid)}"
        f"?orgId=1&panelId={panel_id}&from={from_ms}&to={to_ms}"
        f"&width=1100&height=650&kiosk&refresh=&interval={quote(interval)}"
    )


def public_panel_url(dashboard_uid: str, panel_id: int, from_ms: int, to_ms: int, interval: str) -> str:
    return (
        f"{GRAFANA_PUBLIC.rstrip('/')}/d-solo/{quote(dashboard_uid)}"
        f"?orgId=1&panelId={panel_id}&from={from_ms}&to={to_ms}&kiosk&interval={quote(interval)}"
    )


def public_trace_url(trace_id: str, from_ms: int, to_ms: int) -> str:
    left = {
        "datasource": {"type": "tempo", "uid": "tempo"},
        "queries": [{"refId": "A", "query": trace_id, "queryType": "traceId"}],
        "range": {"from": str(from_ms), "to": str(to_ms)},
    }
    return f"{GRAFANA_PUBLIC.rstrip('/')}/explore?orgId=1&left=" + quote(
        json.dumps(left, separators=(",", ":"))
    )


def trace_url(trace_id: str, from_ms: int, to_ms: int) -> str:
    left = {
        "datasource": {"type": "tempo", "uid": "tempo"},
        "queries": [{"refId": "A", "query": trace_id, "queryType": "traceId"}],
        "range": {"from": str(from_ms), "to": str(to_ms)},
    }
    return f"{GRAFANA.rstrip('/')}/explore?orgId=1&left=" + quote(json.dumps(left, separators=(",", ":")))


def capture_panel(
    page: Page,
    out: Path,
    to_ms: int,
    from_ms: int,
    interval: str,
    dashboard_uid: str,
    panel_id: int,
) -> dict[str, object]:
    url = panel_url(from_ms, to_ms, interval, dashboard_uid, panel_id)
    page.set_viewport_size({"width": 1100, "height": 700})
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(1800)
    page.screenshot(path=str(out / "metrics.png"), full_page=False)
    return {
        "path": str(out / "metrics.png"),
        "panel_id": panel_id,
        "dashboard_uid": dashboard_uid,
        "url": url,
    }


def panel_observation(page: Page) -> str:
    text = " ".join(page.locator("body").inner_text().split())
    if not any(char.isdigit() for char in text):
        return ""
    for prefix in ("Powered by ", "Series color "):
        text = text.replace(prefix, "")
    return text[:600]


def capture_trace(
    page: Page, out: Path, trace_id: str, from_ms: int, to_ms: int
) -> tuple[dict[str, object], str]:
    """Grafana Explore의 Tempo trace panel을 확장해 실제 waterfall을 캡처한다."""
    url = trace_url(trace_id, from_ms, to_ms)
    page.set_viewport_size({"width": 1600, "height": TRACE_VIEWPORT_HEIGHT})
    page.goto(url, wait_until="networkidle")
    panel = page.locator('section[data-testid="data-testid Panel header Trace"]').last
    panel.wait_for(state="visible", timeout=15_000)
    page.wait_for_timeout(1200)
    show_all = page.get_by_role("button", name="Show all spans")
    if show_all.count() > 0:
        show_all.first.click()
        page.wait_for_timeout(500)
    page.screenshot(path=str(out / "trace.png"), clip=trace_clip(panel))
    text = " ".join(panel.inner_text().split())
    return (
        {"path": str(out / "trace.png"), "trace_id": trace_id, "panel": "Trace", "url": url},
        trace_observation(text),
    )


TRACE_MAX_HEIGHT = 1400
TRACE_VIEWPORT_HEIGHT = 2400  # span 목록이 가상 스크롤이라 뷰포트가 낮으면 하단 행이 렌더되지 않음


def trace_clip(panel: Locator) -> dict[str, float]:
    """Trace panel 높이 상한 고정. 뷰포트가 패널 하단까지 커야 clip이 유효하다."""
    box = panel.bounding_box()
    if box is None:
        raise HTTPException(status_code=502, detail="trace panel has no bounding box")
    return {
        "x": box["x"],
        "y": box["y"],
        "width": box["width"],
        "height": min(box["height"], TRACE_MAX_HEIGHT),
    }


def trace_observation(text: str) -> str:
    spans = re.search(r"Spans\s+(\d+)", text)
    services = re.search(r"Services\s+(\d+)", text)
    duration = re.search(r"Duration\s+([0-9.]+\s*(?:ms|s|µs))", text)
    if not spans or not services or not duration:
        return ""
    return f"{spans.group(1)} spans, {services.group(1)} services, {duration.group(1)}"


def parse_instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def require_token(authorization: str | None) -> None:
    if not TOKEN:
        return
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(status_code=401, detail="invalid capture token")
