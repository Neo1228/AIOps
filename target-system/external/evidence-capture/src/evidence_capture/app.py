"""Grafana dashboard·Tempo trace를 실제 PNG로 캡처하는 내부 API (ADR-0063)."""

from __future__ import annotations

import json
import os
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
GRAFANA_USER = os.getenv("GRAFANA_USER", "admin")
GRAFANA_PASSWORD = os.getenv("GRAFANA_PASSWORD", "admin")
TOKEN = os.getenv("EVIDENCE_CAPTURE_TOKEN", "")
MAX_RANGE_MS = 24 * 60 * 60 * 1000
_CAPTURE_LOCK = threading.Lock()

if TYPE_CHECKING:
    from playwright.sync_api import Page

app = FastAPI(title="evidence-capture", version="0.1.0")


class CaptureRequest(BaseModel):
    """에이전트 캡처 요청. 시각은 ISO-8601 오프셋 포함."""

    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    from_time: str = Field(alias="from")
    to_time: str = Field(alias="to")
    interval: str = Field(default="1m", pattern=r"^[0-9]+(ms|s|m|h)$")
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
    capture_id = f"{start.astimezone(UTC).strftime('%Y%m%dT%H%M%S')}-{request.trace_id[:8]}-{from_ms}"
    out = ROOT / capture_id
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            login(page)
            metrics = capture_dashboard(page, out, to_ms, from_ms, request.interval, request.dashboard_uid)
            trace = capture_trace(page, out, request.trace_id, from_ms, to_ms)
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
        "from_ms": from_ms,
        "to_ms": to_ms,
        "interval": request.interval,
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


def dashboard_url(from_ms: int, to_ms: int, interval: str, dashboard_uid: str) -> str:
    return (
        f"{GRAFANA.rstrip('/')}/d/{quote(dashboard_uid)}"
        f"?orgId=1&from={from_ms}&to={to_ms}&kiosk&refresh=&interval={quote(interval)}"
    )


def trace_url(trace_id: str, from_ms: int, to_ms: int) -> str:
    left = {
        "datasource": {"type": "tempo", "uid": "tempo"},
        "queries": [{"refId": "A", "query": trace_id, "queryType": "traceql"}],
        "range": {"from": str(from_ms), "to": str(to_ms)},
    }
    return f"{GRAFANA.rstrip('/')}/explore?orgId=1&left=" + quote(json.dumps(left, separators=(",", ":")))


def capture_dashboard(
    page: Page, out: Path, to_ms: int, from_ms: int, interval: str, dashboard_uid: str
) -> dict[str, object]:
    url = dashboard_url(from_ms, to_ms, interval, dashboard_uid)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(out / "metrics.png"), full_page=True)
    return {"path": str(out / "metrics.png"), "dashboard_uid": dashboard_uid, "url": url}


def capture_trace(page: Page, out: Path, trace_id: str, from_ms: int, to_ms: int) -> dict[str, object]:
    url = trace_url(trace_id, from_ms, to_ms)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(out / "trace.png"), full_page=True)
    return {"path": str(out / "trace.png"), "url": url}


def parse_instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def require_token(authorization: str | None) -> None:
    if not TOKEN:
        return
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(status_code=401, detail="invalid capture token")
