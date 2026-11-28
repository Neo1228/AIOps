# evaluation — 분석 Agent 접근 금지 영역

시나리오 정의, 장애 주입 조건, 정답 데이터 보관 위치 (PROJECT.md §13.1, AGENTS.md R4).

| 위치 | 내용 | git |
| --- | --- | --- |
| `scenarios/` | 시나리오 정의: 주입 메커니즘, 파라미터, 단계별 시간, 기대 근본 원인 | 포함 |
| `ground-truth/<run_id>.json` | 실행별 정답: 시나리오, 주입 시각, 파라미터, 근본 원인, 실행기 로그 | 제외 |
| `src/aiops_evaluation/`, `tests/` | 평가기(uv 프로젝트 `aiops-evaluation`): 판정 JSONL과 정답 비교 지표, 변경 후보 순위 Top-1·Top-3(Phase 3), 학습·평가 분리 | 포함 |

`make eval JUDGMENTS=<판정.jsonl> SPLIT=all|train|eval [OUT=<보고.json>]`로도 실행. `--judgements`는 `--judgments`의 이전 철자 별칭(사용 중단 예정). 입력 계약: [`contracts/events/judgment-export.v1.schema.json`](../contracts/events/judgment-export.v1.schema.json). 변경 추적 평가: `make eval-changes RANKINGS=<순위.jsonl> SPLIT=…` (입력 계약 [`contracts/events/change-ranking-export.v1.schema.json`](../contracts/events/change-ranking-export.v1.schema.json)).

평가기 실행과 지표 정의: [`docs/guides/evaluation.md`](../docs/guides/evaluation.md).

```bash
uv run --project evaluation python -m aiops_evaluation \
  --judgments <판정.jsonl> --ground-truth-dir evaluation/ground-truth --split eval
```

## 접근 규칙

| 주체 | 읽기 | 쓰기 |
| --- | --- | --- |
| 실험 실행기 (`experiments/src/aiops_experiments/runner/`) | 허용 | 허용 |
| 평가기 (`src/aiops_evaluation/`) | 허용 | 결과만 |
| Incident Intelligence (`intelligence/`) | **금지** (guardrails 검사) | 금지 |
| 장애 대상 시스템 (`target-system/`) | 금지 | 금지 |
