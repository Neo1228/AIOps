# experiments

장애 실험 실행 도구와 실행 산출물 위치. 규칙: [`docs/guides/experiments.md`](../docs/guides/experiments.md).

| 위치 | 내용 | 작업 |
| --- | --- | --- |
| `loadgen/` | 고정 RPS·시드·시간 부하 생성기 | P0-12 |
| `runner/` | baseline → inject → hold → remove → recover 실행기 | P0-13 |
| `runs/<run_id>/` | 관측 데이터(부하 결과, 로그, 지표, trace). git 제외 | — |

- `run_id`: 시나리오를 드러내지 않는 무작위 ID (예: `r-20261127-7f3a`)
- 정답(주입 조건, 원인)은 `evaluation/ground-truth/`에만 기록
