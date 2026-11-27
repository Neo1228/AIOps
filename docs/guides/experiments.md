# 실험과 평가 데이터 가이드

## 용어

| 용어 | 뜻 | 예 |
| --- | --- | --- |
| 시나리오 | 재현 대상 장애 유형 (S01~S14, PROJECT.md §4.3). 정의 위치 `evaluation/scenarios/` | S03 |
| 주입 메커니즘 | 장애 발생 실제 구현 방식. 시나리오 하나에 메커니즘 여러 개 가능 | `llm-provider latency_ms=3000`, `db.connection-hold=on` |
| 실행(run) | 시나리오 1회 실행. `run_id`는 시나리오가 드러나지 않는 무작위 ID | `r-20261127-7f3a` |

## 데이터 위치와 접근 규칙

| 위치 | 내용 | 분석 Agent 접근 | git |
| --- | --- | --- | --- |
| `experiments/runs/<run_id>/` | 관측 데이터: 부하 결과, 로그, 메트릭, trace export | 가능 (Agent 입력) | 무시 (용량) |
| `evaluation/scenarios/` | 시나리오 정의, 주입 조건, 기대 근본 원인 | **금지** | 커밋 |
| `evaluation/ground-truth/<run_id>.json` | 실행별 정답: 시나리오, 주입 시각, 파라미터, 근본 원인 | **금지** | 무시 |
| `docs/experiments/` | 사람용 실험 보고서 | 미해당 | 커밋 |

## 정답 누출 경로 (AGENTS.md R4)

분석 Agent의 정답 열람 시 평가 결과 무효. 차단 대상:

| # | 경로 | 누출 예 | 차단 |
| --- | --- | --- | --- |
| 1 | 코드 참조 | `intelligence/`의 `evaluation/` 읽기·import | `make lint-guardrails` |
| 2 | 텔레메트리 라벨 | 장애 대상 시스템 로그·span 속성·메트릭 라벨·HTTP 헤더의 시나리오 ID·원인 이름 | 시나리오 ID는 `target-system/` 대상 guardrails 검사. 원인 이름("pool exhaustion" 같은 문자열의 의도적 로그 기록)은 리뷰. 라이브러리 기본 오류 메시지(예: Hikari `Connection is not available, request timed out`)는 실제 운영 환경에도 보이는 근거라 허용 |
| 3 | run_id·파일명 | `runs/S03-1/`처럼 이름에 시나리오 포함 | 무작위 ID |
| 4 | 시각 정보 | 실행 산출물의 주입 시작·종료 시각 | 정답 파일 한정 기록 |
| 5 | 실행기 로그 | 실행기 자체 로그(`inject latency...`)의 관측 데이터 폴더 혼입 | 실행기 로그는 `evaluation/ground-truth/` 쪽 기록 |

## 실행 단계 (P0-13 실행기 기준)

```text
baseline (정상 부하) → inject (주입) → hold (장애 유지) → remove (해제) → recover (회복 확인)
```

- 단계별 길이: 시나리오 정의에 기재
- 모든 주입에 TTL 필수. 실행기 비정상 종료 시에도 주입 자동 해제
- 실행기의 `finally` 해제 호출 + 해제 성공 확인

```mermaid
stateDiagram-v2
    [*] --> baseline: 정상 부하
    baseline --> inject: 주입 시작 (TTL 지정)
    inject --> hold: 주입 확인
    hold --> remove: 유지 시간 경과
    remove --> recover: 해제 확인
    recover --> [*]
    inject --> remove: 주입 실패
    hold --> remove: 실행기 오류
```

## 수치 보고 규칙 (AGENTS.md R3)

- 측정값마다 `run_id`(또는 원시 데이터 경로)와 재현 명령 병기
- 반복 실행 결과는 평균 단독 금지. 실행 횟수, 최소·최대(또는 p50·p95) 병기
- 합성 데이터 결과와 실제 주입 실험 결과 구분 (PROJECT.md §13.1)
- 장애 분석 품질 실험과 시스템 처리 성능 실험 분리 보고 (PROJECT.md §2.2)
