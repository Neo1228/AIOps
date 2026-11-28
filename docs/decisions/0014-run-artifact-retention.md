---
id: ADR-0014
title: 실행 산출물 보관 — 실행별 trace 추출(traces.jsonl.gz)과 지표 스냅숏 gzip, zstd·Jaeger 미도입
status: accepted
tech: []
date: 2026-11-28
phase: P1
supersedes:
---

## 문제

- 실행별 trace 보관 부재: ADR-0005 요구사항 "실행별 trace 파일을 run_id 디렉터리에 저장" 미구현. Collector 설정 주석의 "실행기가 `experiments/runs/<run_id>/`로 복사" 주장과 달리 복사 코드 0건
- 전역 trace 파일 회전 삭제: Collector file exporter 회전 256 MB × (1 + 백업 3) ≈ 1 GB 상한 → 실측 약 5.9 MB/실행 기준 약 170회 이후 과거 실행 trace 삭제. 분석 Agent 입력(`experiments/runs/<run_id>/`)에 trace 근거 미포함
- 분석 비용: 실행 1회 trace 집계(`make exp-summary … TRACES=`)마다 전역 파일 전체 적재
- 저장 용량: 지표 스냅숏(`metrics/*.prom`) 평문 저장이 `experiments/runs` 용량 대부분 차지

## 기존 방식

- trace: `infra/otel/output/traces.jsonl` 누적 파일 1개(회전 `traces-*.jsonl`). 분석 도구(`aiops_experiments.analysis.traces.load_spans`)가 파일 전체를 메모리 적재 후 정답 단계 시각으로 선택
- 지표: 구간 경계마다 서비스 5개 `/actuator/prometheus` 원문을 `metrics/b<n>-<서비스>.prom` 평문 기록

## 측정 근거

공유 계약(2026-11-28) 측정값과 이 ADR 작성 시 재측정값. 원시 데이터: 주 작업 사본 `experiments/runs/`, `infra/otel/output/traces.jsonl` (git 제외).

| 항목 | 값 | 측정 방법 | 출처·재현 |
| --- | --- | --- | --- |
| 실행 1회 지표 스냅숏 56파일 | 9,359,360 B. gzip -6 440,276 B(21.3배), zstd -3 111,080 B(84배) | 부모 측정, 압축 명령 행 | 공유 계약 측정 |
| 같은 항목 재측정 (`r-20261127-db00`, 56파일) | 9,309,896 B. 연결 gzip -6 434,474 B(21.4배), 파일별 gzip -6 합 450,628 B(20.7배, 이 ADR 저장 방식), 연결 zstd -3 106,988 B(87배) | 압축 명령 행, 바이트 계수 | `cd experiments/runs/r-20261127-db00/metrics && cat * \| wc -c && cat * \| gzip -6 \| wc -c && cat * \| zstd -3 -c \| wc -c && for f in *; do gzip -6 -c "$f" \| wc -c; done` |
| 스냅숏 시계열 구성 (usage-service 1파일) | 845개 중 `http_server_request_duration_seconds_bucket` 690개(82%) | 부모 측정, 시계열 이름 계수 | 공유 계약 측정 |
| `experiments/runs` 전체 | 304 MB(실행 38개), 대부분 지표 스냅숏 | 부모 측정, `du` | 공유 계약 측정, `du -sh experiments/runs` |
| Prometheus TSDB (같은 기간, 7일 보관) | 13.7 MB | 부모 측정, `du` | 공유 계약 측정 |
| `infra/otel/output/traces.jsonl` | 178 MB, span 187,800개(재측정 187,912개), 실행 30회 ≈ 5.9 MB/실행 | 부모 측정, 파일 크기·span 계수 | 공유 계약 측정 |
| 전역 trace 전체 적재 (`load_spans`, 이 ADR 이전 구현) | 2.2 s, 최대 RSS 643 MB | 부모 측정: `/usr/bin/time -l uv run --project experiments python -c "…load_spans(…)"`. uv 기동·import 포함, 전체 프로세스 RSS. 이전 구현 = 파일 전체 `read_text()` + `splitlines()` | 공유 계약 측정 |
| 같은 항목 재측정 (이전 구현, uv 경유) | 1.85 s, 최대 RSS 470,188,032 B (span 187,992개) | 부모와 같은 방식: `/usr/bin/time -l uv run --project experiments --locked python -c` + 커밋 `064ec2b`의 `analysis/traces.py` | `git show 064ec2b:experiments/src/aiops_experiments/analysis/traces.py > /tmp/old_traces.py` 후 같은 명령으로 적재 |
| 전체 적재 (이 ADR 구현 = 줄 단위 읽기, uv 경유) | 1.75 s, 최대 RSS 385,712,128 B (span 187,992개) | `/usr/bin/time -l uv run --project experiments --locked python -c "…load_spans(Path('infra/otel/output/traces.jsonl'))…"`. uv 기동·import 포함 | 같은 명령 |
| 전체 적재 (이 ADR 구현, venv Python 직접) | 1.58 s, 최대 RSS 355,450,880 B (span 187,912개) | `/usr/bin/time -l experiments/.venv/bin/python -c`. uv 기동 제외, Python 프로세스 RSS | `/usr/bin/time -l experiments/.venv/bin/python -c "from pathlib import Path; from aiops_experiments.analysis.traces import load_spans; print(len(load_spans(Path('infra/otel/output/traces.jsonl'))))"` |

- 측정값 차이 분해 (같은 날 같은 기계 재측정 기준): uv 경유 vs venv 직접 약 +0.17 s·+30 MB(uv 기동·import), 이전 구현 vs 줄 단위 읽기 약 +0.10 s·+84 MB(파일 전체 문자열·줄 목록 동시 보유). 부모 측정 2.2 s·643 MB와 재측정 이전 구현 1.85 s·470 MB의 나머지 차이(약 0.35 s·173 MB) 원인 미확인(측정 시점의 기계 부하·파일 상태 차이 가정)
- 모든 방식에서 전체 적재 RSS는 파일 크기의 2배 이상 → 실행별 파일·구간 스트리밍 선택의 근거

## 요구사항

- 실행마다 실행 구간 span을 `experiments/runs/<run_id>/`에 보관. Collector 회전 삭제와 무관한 보존
- 추출 시 전역 파일 전체 적재 금지(줄 단위 스트리밍), 실행 종료 처리 지연 10초 안팎
- OTLP JSON 줄 형식 유지 → 기존 조회 도구(`trace_check.py`, `load_spans`) 재사용
- 지표 스냅숏 용량 축소, 기존 평문 실행과 새 실행 모두 읽기
- 새 의존성·게이트 기술 0건 (AGENTS.md R2, R13)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | Trace 저장 L0(Collector file exporter, ADR-0005) 유지 + 실행별 추출 파일. 압축은 표준 라이브러리 gzip |
| 하위·대체 기술과 검토한 대안 | (1) 전역 파일만 유지(하위 단계): 약 170회 이후 회전 삭제 → 반복 실행 확대(P1-07)에서 과거 실행 근거 소실, 기각. (2) 실행마다 전역 파일 전체 복사: 실행당 178 MB 이상 증가, 기각. (3) 실행별 구간 추출 + gzip(채택): 실행당 trace 0.35~0.64 MB. (4) zstd -3: 지표 84배(gzip 21.3배의 약 4배)이나 Python 3.12~3.13 표준 라이브러리 미포함 → `zstandard` 패키지 신규 의존성, 기각(R13 표준 라이브러리 우선). (5) 지표 스냅숏 대신 Prometheus TSDB(13.7 MB): 7일 보관 후 삭제, 구간 경계 정렬 스냅숏이 분석 입력 형식 → 스냅숏 유지. (6) Jaeger(L1)·Tempo(L2) 상향: 실행별 파일 적재 0.06 s·전역 구간 스트리밍 0.30 s(아래 도입 결과)로 조회 병목 미발생, 전역 전체 적재 2.2 s/643 MB도 분석 시간 병목 아님 → 2단계 불필요 |
| 상향 조건 | Jaeger(L1): 실행별 `traces.jsonl.gz` 1개 적재 10 s 초과 또는 최대 RSS 1 GB 초과(현재 최대 파일 0.64 MB의 약 80배 이상인 50 MB 초과 파일 발생 시 측정), 또는 여러 실행에 걸친 trace 검색 요구 발생과 그 스크립트 조회 60 s 초과, 또는 ADR-0005 기존 조건(trace 1건 재구성 10분 이상). zstd: `experiments/runs` 전체 5 GB 초과(실행당 trace·지표 약 0.9 MB, 로그 제외 기준 약 5,500회) 또는 `requires-python` 3.14 이상 상향(표준 라이브러리 `compression.zstd` → 새 의존성 0건) 시 재측정 후 전환 검토. Collector 회전: 실행 1회 trace가 회전 상한(256 MB)에 근접(현재 약 5.9 MB/실행의 40배)하거나 실행 종료 추출 결과 `flush_observed: false` 비율 10% 초과 시 추출 대기·회전 설정 재검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 실행별 구간 추출 + gzip(stdlib) (선택) | 새 의존성 0건, 회전 삭제와 무관, 기존 도구 재사용 | 압축률이 zstd의 약 1/4 | 실행당 trace 346,426~644,425 B, 추출 0.25~0.30 s/실행 |
| 실행별 구간 추출 + zstd | 압축률 84~87배 | `zstandard` 신규 의존성 | 지표 106,988~111,080 B/실행 |
| 전역 파일만 유지 (기존 구조) | 구현 0건 | 회전 삭제, 매 분석 전체 적재 | 약 170회 보관, 2.2 s/643 MB |
| 전역 파일 전체 복사 | 구현 단순 | 실행당 178 MB 이상 | 미측정(파일 크기로 자명) |
| Jaeger·Tempo (도입하지 않음) | 화면·검색 | 게이트 기술, 컨테이너 추가 | 미측정(상향 조건 미충족) |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 실행 구간 [started_at − 5 s, ended_at + 30 s] 시작 span 추출 | 앞 5 s: 시작 직전 발사 요청 포함, 뒤 30 s: 부하 생성기 응답 대기 상한(30 s)과 같은 여유. 선택 기준 = span 시작 시각(양 끝 포함) |
| 실행 종료 시 추출 (실행기 수집기) | 회전 삭제 전 보존. Collector 기록 지연 흡수: 종료 시각 ≥ ended_at인 span 기록 확인까지 최대 10 s 대기 |
| 줄 단위 스트리밍 + span 시작 시각 정규식 선검사 | 구간 밖 줄 JSON 해석 생략, 모든 span이 구간 안인 줄은 원문 기록 → 메모리 최대 줄 1개(실측 최대 0.6 MB) |
| gzip -6 (지표 스냅숏 파일별, trace 파일 1개) | 표준 라이브러리, 지표 20.7배·trace 13.6배. 읽기 도구는 `.prom`·`.prom.gz`, `.jsonl`·`.jsonl.gz` 모두 허용 → 기존 실행 변환 불필요 |
| 분석 도구 입력 순서: 실행별 파일 → `TRACES=` 전역 파일 | 기존 실행(추출 전·회전 범위 밖)도 같은 명령으로 분석. 전역 파일도 실행 구간만 스트리밍 선택 |
| 같은 추출 함수의 보충 도구 | 기존 실행 30회 추가 전용 보충(아래 도입 결과), 실행기와 결과 동일 보장 |

## 도입 결과

기존 실행 보충 추출(2026-11-28, 주 작업 사본 데이터). 실행기 경로(실행 종료 시 추출, 지표 gzip 기록)는 단위 테스트 검증 한정, 실제 실험 실행 미실시.

| 항목 | 값 |
| --- | --- |
| 대상 | `r-*` 38개: 추출 30, Collector 파일 범위 밖 5(`r-20261127-1c5e`, `-4e92`, `-805d`, `-a410`, `-ee5a`), 실행 시각 없음 3(기준 측정 디렉터리) |
| 실행당 span | 최소 4,913, 중앙 6,503, 최대 9,325 (30회 합 210,035: 실행 구간 끝 여유 겹침으로 전역 187,912 초과) |
| 실행당 `traces.jsonl.gz` | 최소 346,426 B, 중앙 459,919 B, 최대 644,425 B, 30회 합 14,695,557 B |
| 압축률 | `r-20261127-9269` 8,716,631 B → 640,068 B (13.6배), `r-20261127-db00` 5,690,117 B → 430,244 B (13.2배) |
| 추출 시간 | 0.25~0.30 s/실행 (178 MB 전역 파일 1개), 도구 최대 RSS 35,422,208 B (`/usr/bin/time -l`, uv 경유) |
| 정확성 | `r-20261127-db00` 5,915 span = 전역 파일 같은 구간 직접 계수 5,915, span ID 집합 동일. `r-20261127-9269` 9,310 = 9,310 |
| 분석 적재 (같은 실행 `r-20261127-9269`) | 실행별 파일 0.06 s / RSS 48,267,264 B, 전역 파일 구간 스트리밍 0.30 s / RSS 50,708,480 B, 전역 전체 적재 1.58 s / RSS 355,450,880 B |
| 지표 스냅숏 (재측정 `r-20261127-db00`) | 9,309,896 B → 파일별 gzip 450,628 B (20.7배) 예상. 새 실행 실측 미실시 |

- 재현(보충): `uv run --project experiments --locked python experiments/tools/extract_run_traces.py --runs-dir experiments/runs --ground-truth-dir evaluation/ground-truth --traces-dir infra/otel/output` (이미 있는 파일은 `exists`로 건너뜀)
- 재현(정확성): 전역 파일을 `json` 전체 해석으로 같은 구간(`run.json` 시각 −5 s~+30 s) span 계수 후 `gzip -dc experiments/runs/<run_id>/traces.jsonl.gz` 계수와 비교
- 재현(적재): `/usr/bin/time -l experiments/.venv/bin/python -c "…load_spans(Path('experiments/runs/r-20261127-9269/traces.jsonl.gz'))…"`

## 트레이드오프

- 실행 종료 처리 최대 약 10 s 증가(Collector 기록 대기) + 추출 약 0.3 s(전역 파일 178 MB 기준, 파일 크기에 비례)
- 지표 스냅숏 직접 열람에 `gzip -dc`·`zcat` 필요
- trace 저장 중복: 전역 파일과 실행별 파일 동시 보관(전역 파일은 회전으로 상한 유지)
- 보충 추출 실행의 끝 여유 겹침: 실행 간 대기 35 s 미만 기존 실행은 다음 실행 baseline span 포함. 단계별 집계는 정답 단계 시각 기준이라 영향 미해당

## 남은 한계

- 실행 종료 시 추출의 실제 실행 검증 미실시(실험 실행 범위 밖). 첫 실행 묶음에서 `observation.RunTraceCollector`의 `flush_observed`·`spans` 확인 필요
- 회전 범위 밖 기존 실행 5회의 trace 복구 불가
- Collector 재시작·드롭으로 생긴 구간 내 공백 검출 불가(범위 판정 = 파일 첫 span·끝 span 시각 한정). 드롭 구분은 Collector 자체 지표(ADR-0005)
- 추출 시간은 전역 파일 크기에 비례(회전 상한 1 GB 기준 약 1.5 s 가정, 미측정)

## 재현 조건

- 커밋: 이 ADR 포함 커밋. 환경: macOS arm64, `uv` 0.13.0, experiments venv Python 3.13
- 추출 코드: `experiments/src/aiops_experiments/run_traces.py`(추출·대기), `runner/adapters/observation.py`(`RunTraceCollector`, 지표 gzip), `artifact_files.py`(`.gz` 읽기)
- 보충 도구: `experiments/tools/extract_run_traces.py`
- 분석: `make exp-summary RUNS="r-…" [TRACES=infra/otel/output/traces.jsonl]`
- 데이터: 주 작업 사본 `experiments/runs/r-20261127-*`(git 제외), `infra/otel/output/traces.jsonl`(178,220,399 B, 2026-11-28 기준)
