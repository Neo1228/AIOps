# experiments

장애 실험 실행 도구와 실행 산출물 위치. 규칙과 실행 방법: [`docs/guides/experiments.md`](../docs/guides/experiments.md).

| 위치 | 내용 | 작업 |
| --- | --- | --- |
| `src/aiops_experiments/loadgen/` | 고정 RPS·시드·시간 부하 생성기 (열린 루프) | P0-12 |
| `src/aiops_experiments/runner/` | baseline → inject → hold → remove → recover 실행기 | P0-13 |
| `src/aiops_experiments/analysis/` | 실행 결과 요약: 단계별 성공률·오류·지연, 회복 시간, 원인 span 집계 (`make exp-summary`). 정답 파일을 읽는 평가 도구 | P0-16, P0-17 |
| `tools/` | 반복 실행(`run_batch.sh`), trace span 트리 확인(`trace_check.py`: `analysis/traces.py` 파서 위의 얇은 CLI), 기존 실행 trace 보충 추출(`extract_run_traces.py`, ADR-0014), 알림 폭증 재생·E1/E2 처리 측정(`alert_burst.py`: intelligence 패키지 사용, 정답 미사용, EXP-0011) | P0-11, P1-07, P5-01 |
| `tests/` | pytest (`make test-py`) | — |
| `benchmarks/` | llm-provider 기준 측정 스크립트 (ADR-0003) | P0-03 |
| `runs/<run_id>/` | 관측 데이터(부하 결과, 로그, 지표 스냅숏 `.prom.gz`, 실행별 trace `traces.jsonl.gz`, `run_batch.sh` 실행의 자원 표본 `resources.jsonl`). git 제외 (ADR-0014) | — |

- uv 프로젝트(`pyproject.toml`, `uv.lock`), 패키지 `aiops_experiments`, 의존성 `httpx` 한정
- 기능(`loadgen`, `runner`)마다 `domain/`, `application/`, `adapters/` 계층 (design-conventions §2.3)
- `run_id`: 시나리오를 드러내지 않는 무작위 ID (예: `r-20261127-7f3a`)
- 정답(시나리오, 주입 시각·조건, 원인, 실행기 로그)은 `evaluation/ground-truth/<run_id>.json`에만 기록

## analysis 위치 결정 (R4 예외)

- `analysis/`는 정답 파일(`evaluation/ground-truth/`, `evaluation/invalidated-runs.toml`)을 읽는 평가 도구. `experiments/`에 두는 예외로 유지: 실행기와 같은 산출물 형식(`load.jsonl`, `traces.jsonl.gz`, `run_traces`·`artifact_files`)을 공유하고, 실험 직후 확인용(`make exp-summary`)
- 예외 범위: 정답 읽기는 `analysis/`와 `tools/`로 한정. `intelligence/`는 사용·참조 금지 (AGENTS.md R4, `make lint-guardrails`). 채점·판정 지표는 `evaluation/`이 담당
- 입력 경로: `--ground-truth-dir`(기본 `evaluation/ground-truth`), `--invalidated-runs`(기본 정답 디렉터리 상위의 `invalidated-runs.toml`). 무효 실행은 출력에 `INVALIDATED(사유)`로 표시하고 회복 통계(`recovery`)에서 제외, `excluded_invalidated`에 목록
- 정의: 백분위수 = nearest-rank(평가기와 동일), p50 = 중앙값. 시각 해석 = `timestamps.py`(공통 규칙, 시간대 없는 값 = UTC)

## 명령

저장소 루트에서 실행. 선행: `make up`, LLM 응답이 필요한 실행은 `make llm-up`.

| 명령 | 용도 |
| --- | --- |
| `make exp-run SCENARIO=evaluation/scenarios/S06-provider-latency.toml` | 실험 1회 |
| `make exp-run SCENARIO=... PHASE_SECONDS=20 RPS=1` | 단계 길이·RPS 일괄 변경 (확인 실행) |
| `make exp-load RPS=1 DURATION=60 SEED=42` | 주입 없는 단독 부하 (구간 `w1` 1개) |
| `make exp-summary RUNS="r-… r-…"` | 실행 결과 요약 (`docs/guides/experiments.md`) |
| `uv run --project experiments --locked python -m aiops_experiments.runner --help` | 실행기 전체 옵션 |
