# EXP-0071: MCP 카탈로그 상태 이력·가동률·지표

- 날짜: 2026-12-08
- Phase / 작업: 상태 이력
- 대상: `service_history`, `catalog://services/<name>/history`, `/metrics`

## 질문

- 서비스별 상태 표본과 가동률을 반환하는가
- UP·DOWN 혼합 표본의 가동률이 정확한가
- 이력이 MCP 툴·리소스로 노출되는가
- `/metrics`에 요청·probe 지표가 노출되는가

## 원시 데이터

- `target-system/external/mcp-catalog/tests/test_health.py`
- `target-system/external/mcp-catalog/tests/test_app.py`
- 설정: `CATALOG_HISTORY_SIZE`

## 재현 명령

```bash
cd target-system/external/mcp-catalog
uv run --locked pytest -q
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 이력 표본 | UP·DOWN 2건 |
| 가동률 | 0.5 |
| 마지막 상태 | DOWN |
| `service_history` | samples·samples_total·uptime |
| `/history` 리소스 | JSON 본문 |
| `/metrics` | `mcp_catalog_requests_total` |
| probe 지표 | `mcp_catalog_probe_total`, `_probe_duration_seconds` |
| MCP 서버 테스트 | 27건 통과 |
| 전체 검사 | `make check` 통과 |

## 해석

- `StatusProbe`가 live probe마다 표본 추가
- 가동률은 전체 표본 중 `UP` 비율
- 이력은 프로세스 메모리 ring buffer (기본 60)
- 인증·요청 제한과 독립적으로 `/metrics` 노출

## 한계

- 재기동 시 이력 소실
- 장기 SLO·알림 0건
- 다중 인스턴스 이력 집계 0건
- 실제 서비스 대상 이력 수집 시간·메모리 미측정
- `/metrics` 접근 제어 0건

## REST 조회 확인

| 항목 | 결과 |
| --- | --- |
| `GET /v1/services` | 전체 상태 200 |
| `GET /v1/services/{service}` | 상태 200 |
| `GET /v1/services/{service}/history` | 표본·가동률 200 |
| 미등록 | 404 |
| 인증 누락 | 401 |
| 요청 제한 공유 | 두 번째 요청 429 |
| MCP 서버 테스트 | 30건 통과 |

- REST와 MCP가 같은 `StatusProbe`·`RateLimiter`를 사용
- `/health`·`/metrics`는 인증 없이 유지

### 추가 지표

- 인증 거절은 `mcp_catalog_requests_total{result="401"}`로 집계
- `/health`·`/metrics`는 토큰 설정과 무관하게 공개
- REST history limit 100 요청은 20으로 절삭
- 미등록 REST 서비스는 404
- MCP `tools/list`와 REST `/v1/services`가 같은 서비스 목록 사용
- 이력 표본 상한은 `CATALOG_HISTORY_SIZE`
- 이력은 프로세스 재기동 시 초기화
- SLO 목표 필드는 아직 0건
