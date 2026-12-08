# EXP-0085: 인프라 증거 실제 화면 캡처

- 날짜: 2026-12-08
- Phase / 작업: 에이전트 증거 캡처
- 대상: Grafana dashboard, Tempo Explore, Playwright Chrome
- 관련: ADR-0056

## 원시 데이터

- `docs/evidence/2026-12-08/metrics.png`
- `docs/evidence/2026-12-08/trace.png`
- `docs/evidence/2026-12-08/evidence.json`
- `docs/evidence/2026-12-08/evidence.md`
- `experiments/tools/infra_evidence.py`
- `experiments/tests/test_infra_evidence.py`

## 질문

- 지표 dashboard를 실제 화면으로 캡처하는가
- Tempo trace waterfall을 실제 화면으로 캡처하는가
- time range가 고정 epoch ms로 재현되는가
- 채팅·PR에 붙일 Markdown을 생성하는가

## 재현 명령

```bash
make evidence-capture \
  TRACE_ID=cd782b1e7ebbd15a03fe3adfd306bb42 \
  FROM=1796735832049 TO=1796736732141 OUT=docs/evidence/2026-12-08
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 캡처 시간 | 14.913초 |
| 지표 PNG | 209.2KB, 1440×2126 |
| trace PNG | 137.3KB, 1440×1100 |
| time range | 1796735832049~1796736732141 |
| trace | `cd782b1e7ebbd15a03fe3adfd306bb42` |
| manifest | JSON |
| Markdown | 생성 |
| dashboard | `aiops-target-system` |
| 로그인 | admin, Skip password |
| 브라우저 | 시스템 Chrome |

## 지표 화면

![Grafana metrics](../evidence/2026-12-08/metrics.png)

- 요청률, 5xx, p95
- Hikari active·pending·timeout
- GenAI p95·token
- trace 수집

## Trace 화면

![Tempo trace](../evidence/2026-12-08/trace.png)

- `agent-orchestrator` `ParameterStoreTimeouts.refresh`
- 4 spans, 5.85ms
- SSM `GetParameter` 3건
- 실제 Tempo waterfall

## 해석

- Playwright가 Grafana 로그인·비밀번호 변경 Skip을 자동 처리
- 대시보드는 `from`·`to` epoch ms와 `kiosk`로 고정
- trace는 Tempo datasource object와 TraceQL trace ID로 Explore에 직접 진입
- PNG·JSON·Markdown을 한 번에 생성
- 에이전트가 이 경로를 호출하면 채팅에 실제 화면 첨부 가능

## 한계

- 시스템 Chrome 경로 의존
- Docker 격리 0건
- 다중 테넌트 0건
- 캡처 실패 재시도 0건
- 민감정보 마스킹 0건
- CI 0건
- 세션 재사용 0건

## 결론

지표와 trace를 실제 GUI 화면으로 캡처하는 에이전트 도구를 추가했다. 14.913초에 PNG·manifest·Markdown을 생성했다.
