# experiments

장애 실험 실행 도구와 실행 산출물 위치. 규칙과 실행 방법: [`docs/guides/experiments.md`](../docs/guides/experiments.md).

| 위치 | 내용 | 작업 |
| --- | --- | --- |
| `src/aiops_experiments/loadgen/` | 고정 RPS·시드·시간 부하 생성기 (열린 루프) | P0-12 |
| `src/aiops_experiments/runner/` | baseline → inject → hold → remove → recover 실행기 | P0-13 |
| `src/aiops_experiments/analysis/` | 실행 결과 요약: 단계별 성공률·오류·지연, 회복 시간, 원인 span 집계 (`make exp-summary`) | P0-16, P0-17 |
| `tools/` | 반복 실행(`run_batch.sh`), trace span 트리 확인(`trace_check.py`) | P0-11, P1-07 |
| `tests/` | pytest (`make test-py`) | — |
| `benchmarks/` | llm-provider 기준 측정 스크립트 (ADR-0003) | P0-03 |
| `tools/` | 반복 실행(`run_batch.sh`), trace 트리 조회(`trace_check.py`), 기존 실행 trace 보충 추출(`extract_run_traces.py`) | — |
| `runs/<run_id>/` | 관측 데이터(부하 결과, 로그, 지표 스냅숏 `.prom.gz`, 실행별 trace `traces.jsonl.gz`). git 제외 (ADR-0014) | — |

- uv 프로젝트(`pyproject.toml`, `uv.lock`), 패키지 `aiops_experiments`, 의존성 `httpx` 한정
- 기능(`loadgen`, `runner`)마다 `domain/`, `application/`, `adapters/` 계층 (design-conventions §2.3)
- `run_id`: 시나리오를 드러내지 않는 무작위 ID (예: `r-20261127-7f3a`)
- 정답(시나리오, 주입 시각·조건, 원인, 실행기 로그)은 `evaluation/ground-truth/<run_id>.json`에만 기록

## 명령

저장소 루트에서 실행. 선행: `make up`, LLM 응답이 필요한 실행은 `make llm-up`.

| 명령 | 용도 |
| --- | --- |
| `make exp-run SCENARIO=evaluation/scenarios/S06-provider-latency.toml` | 실험 1회 |
| `make exp-run SCENARIO=... PHASE_SECONDS=20 RPS=1` | 단계 길이·RPS 일괄 변경 (확인 실행) |
| `make exp-load RPS=1 DURATION=60 SEED=42` | 주입 없는 단독 부하 (구간 `w1` 1개) |
| `make exp-summary RUNS="r-… r-…"` | 실행 결과 요약 (`docs/guides/experiments.md`) |
| `uv run --project experiments --locked python -m aiops_experiments.runner --help` | 실행기 전체 옵션 |
