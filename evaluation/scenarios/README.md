# scenarios

시나리오 정의 파일 위치. 형식은 P0-13(실험 실행기)에서 확정.

| 항목 | 내용 |
| --- | --- |
| 파일 이름 | `<시나리오 ID>-<kebab-case 설명>.toml` (예: `S06-provider-latency.toml`) |
| 필수 필드 후보 | 시나리오 ID, 주입 메커니즘(`docs/architecture/target-system.md` §7), 파라미터, 단계별 시간, 부하 조건, 기대 근본 원인 위치 |
| 형식 | TOML (Python 표준 라이브러리 `tomllib`로 읽기 가능) |

시나리오 목록과 target 대응: [`docs/architecture/target-system.md`](../../docs/architecture/target-system.md) §6.
