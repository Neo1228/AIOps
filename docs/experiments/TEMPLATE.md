# EXP-NNNN: 실험 제목

<!--
파일명: NNNN-kebab-case-title.md
"## 원시 데이터"와 "## 재현 명령" 절 필수, 빈칸 금지 (make lint-guardrails 검사)
미측정 값은 표 기재 금지. 가정 기반 계산값은 "가정" 표시 (AGENTS.md R3)
-->

- 날짜: YYYY-MM-DD
- Phase / 작업: P0-NN
- 코드 버전: `git rev-parse --short HEAD` 결과
- 관련 ADR: (해당 시)

## 질문

확인 대상과 결과에 따라 달라지는 결정.

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | |
| 주입 메커니즘과 파라미터 | |
| 부하 (RPS, 시간, 시드) | |
| 반복 횟수 | |
| 환경 (CPU, 메모리, Docker 버전) | |

## 결과

| 지표 | baseline | 장애 주입 중 | 해제 후 |
| --- | --- | --- | --- |

## 해석

질문의 답과 예상 밖 결과.

## 한계와 위협 요인

결과 신뢰 불가 조건 (반복 횟수 부족, 환경 차이, 측정 방법 문제).

## 원시 데이터

- `experiments/runs/<run_id>/...`

## 재현 명령

```bash
# 예: make up && uv run --project experiments python -m runner --scenario ... --repeat 5
```
