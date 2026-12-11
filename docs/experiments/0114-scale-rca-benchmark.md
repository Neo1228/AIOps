# EXP-0114: 공개 RCA 벤치마크(RCAEval) 735건 규모 평가 - 현재 대표 원인 선정 로직의 정확도·비용·안정성과 도입 후보 기술 검토

- 날짜: 2026-12-12 (측정 실행은 호스트 시각 기준 2026-12-11)
- Phase / 작업: Phase 17 / 규모 시험(RCA)
- 코드 버전: 커밋 전 작업 트리 (`experiments/tools/scale_rca_*`, `evaluation/.../rca_*`, `fault_correlation.ranked_signatures` 추가)
- 관련 ADR: ADR-0087(proposed, 도입 후보 단계 검토), ADR-0070, ADR-0078

## 질문

- 실제 공개 장애 데이터(레이블된 근본 원인 서비스)에서 현재 Incident Intelligence의 대표 원인 선정 로직의 Top-1·Top-3·MRR·Coverage는 단순 기준선 대비 어떤가
- 정확도 이득은 비용(CPU·메모리·지연·LLM)과 안정성(반복·입력 결손)에서 정당한가
- 지금 못 하는 것(격차)은 무엇이고, 어떤 수정이 숫자로 정당화되는가
- 사용자가 제안한 기술(Neo4j·그래프 탐색, LangGraph·멀티 에이전트, Langfuse·DeepEval, Toxiproxy, MCP) 중 이 데이터에서 구조적으로 필요한 것이 있는가

## 데이터셋 선정과 매니페스트

| 후보 | 판단 |
| --- | --- |
| **RCAEval** (RE1·RE2·RE3, Online Boutique·Sock Shop·Train Ticket, 735건, 결함 11종, 사례별 근본 원인 서비스 레이블) | **선정**. 크기 적합(Parquet 사본 약 3.4 GB 중 1.50 GB 선택 다운로드), 라이선스 허용, 지표·로그·trace 포함, 공개 기준선 표 존재 |
| OpenRCA, Alibaba·Azure 공개 트레이스 | 미검토. 이 실행에서 범위·용량·라이선스 미확인 (선정 근거는 RCAEval의 즉시 사용 가능성) |

| 항목 | 값 |
| --- | --- |
| 출처 | Hugging Face `phamquiluan/RCAEval`(Parquet 사본, 카드 라이선스 `mit`), 원본 Zenodo [10.5281/zenodo.14590730](https://doi.org/10.5281/zenodo.14590730)(레코드 라이선스 `cc-by-4.0`, 9개 zip 합계 5.2 GB). 논문: Pham et al., WWW'25 Companion, [arXiv:2412.17015](https://arxiv.org/abs/2412.17015) |
| 다운로드일 | 2026-12-11 |
| 선택 범위 | 전 735건 `metrics.parquet`·`inject_time.txt`, RE3 90건 logs·RE3 traces 60건(OB·TT), RE2 trace는 서비스·결함 조합별 반복 1회차 60건(OB·TT). RE2 logs는 미다운로드, RE3 logs는 받았으나 분석 경로 미사용. Sock Shop은 데이터셋에 trace 0건 |
| 크기 | 다운로드 1,498,362,747 B(1680 파일, 실패 0), 변환 작업 디렉터리 719 MB. 위치 `~/.local/state/aiops/datasets/rcaeval/`, `rcaeval-work/` (저장소 밖) |
| 해시 | `manifest.json`(파일별 sha256) sha256 `e7fb5753af827def016bd6689a6e9a542e0cef287e02f640cbfaa377428faa5c`, `cases.parquet` `ec0008c90d0c97076bc98370ac824c3c5a49be95d00bd6d6044ea8061861d271`, 파일 해시 이어붙임 합본 `5e6ad528aeb237fb08cd712f6fe3a3bd8c97e7d9550b383d7c1f5d2ececff2a0` |
| 사례 구성 | RE1 375(지표만), RE2 270(지표·로그·trace, trace 분석 대상은 60건), RE3 90(코드 수준 결함 f1~f5). 총 735건, **trace 보유·분석 120건**, 나머지 615건은 지표 전용 |
| 인용 정책 | 데이터 파일은 저장소 밖 보관. 저장소 반입은 사례 id↔정답 TSV(`evaluation/external/rcaeval/labels.tsv`, 736줄)와 요약만 |

## 조건

| 항목 | 값 |
| --- | --- |
| 입력 변환 | `scale_rca_convert.py`: 지표 `metrics.csv.gz`(원본 열 그대로), trace `traces.jsonl.gz`(OTLP JSON, 경보 −150 s ~ +300 s), `meta.json`(경보 시각 = 데이터셋 표준 입력인 이상 감지 시각). 사례 id = `rc-` + 원본 디렉터리 이름 해시. 작업 디렉터리 안 원인 서비스·결함 이름 0건 |
| 정답 격리 | 정답은 `evaluation/external/rcaeval/labels.tsv`에만. 분석 도구(`scale_rca_run.py`)의 정답 읽기 0건. 채점은 평가기 `--rca-rankings`·`--rca-labels` (R4). `target-system/`·`contracts/` 변경 0건 |
| 분리 (PROJECT.md §13.1) | 같은 결함의 반복(같은 시스템·서비스·결함의 1~5회차)이 양쪽에 걸리지 않도록 **결함 종류 단위** 분리. RE1·RE2: train = cpu·mem·delay, eval = disk·loss·socket. RE3: train = f1·f2, eval = f3·f4·f5. train 399건, eval 336건. 규칙 기반이라 train = 규칙·임계 조정 열람 범위, eval = 조정 뒤 채점 |
| 경보 시각 사용 | `windowed`(기본): 데이터셋 표준 창 `[경보 − 600 s, +600 s]`, 경보 30 s 전부터의 이상만 채택. 현재 로직은 감시자(`Detector`)가 표본을 5 s 간격으로 봄 |
| 평가 방식 | 사례당 서비스 순위(최대 10개). Top-1·Top-3·Avg@5(RCAEval 정의)·MRR(목록 밖 = 0)·Coverage(보류하지 않은 사례 비율, 보류 = 오답으로 계산)·선택 정확도. Wilson 95% 구간, 방식 간 차이는 사례 쌍 부트스트랩(2,000회, 시드 고정) |
| 환경 | macOS arm64 호스트, 단일 프로세스 파이썬, **호스트 load average 27~48 (다른 에이전트 공유)**. 지연·CPU 절대값은 신뢰 부족 |
| LLM | OpenAI `gpt-4o-mini`, 온도 0. 총 **119회 호출**(99 사례 + 반복 20), 실패 0 |
| 반복 | 정확도 실행 1회(결정적), 결정성 확인 3회(20사례), 임계 배수 스윕 7값, 결손 5종 × 120건 |

방식 정의 (`scale_rca_run.py`, 로직 호출 코드는 실제 모듈):

| 방식 | 내용 |
| --- | --- |
| `random` | 후보 서비스 무작위 순열 (시드 고정) |
| `metric_anomaly` | 서비스별 모든 지표의 로버스트 이탈 점수(경보 전 중앙값·IQR 기준 경보 뒤 최대 편차) 최대 순 (BARO 유형 기준선) |
| `span_error`·`span_slowdown` | 경보 뒤 오류 span 수 / 경보 전 대비 평균 span 지속 시간 증가 배수가 큰 서비스 순 (trace 없음 = 보류) |
| `current` | **현재 코드**: `Detector`(지연·오류율 표본) → `window_finding`(이상 trace의 원인 후보) → `members_of` → `ranked_signatures`(= 대표 선정 `choose_primary`가 쓰는 순위 전체). DB·큐 없는 도메인 수준 재생 |
| `current_metric_fallback` | `current` + trace 근거가 없는 감지 알림의 서비스를 후보로 채움 (제안, 운영 코드 미변경) |
| `current_resource` | `current_metric_fallback` + 자원(cpu·mem·diskio·socket) 포화 감지 후보 추가 (제안 시제품). **IQR 배수 임계는 train 분리에서만 선택** (아래 스윕) |
| `current+metric_anomaly`, `current_resource+metric_anomaly` | 앞 방식 순위 뒤에 `metric_anomaly`를 이어 붙인 결합. **사후 설계**(전체 결과를 본 뒤 정의, train·eval 모두 보고, 탐색적) |

## 결과

### 1. 전체 735건 (Coverage = 보류하지 않은 비율, 구간 = Wilson 95%)

원시: `docs/evidence/2026-12-12/scale-rca/report-all.json.gz`(방식·분리·시스템·결함별 전체, MRR 포함), `report-train.json.gz`, `report-eval.json.gz`.

| 방식 | Coverage | Top-1 (95% 구간) | Top-3 | Avg@5 | MRR |
| --- | --- | --- | --- | --- | --- |
| random | 1.00 | 0.046 (0.03~0.06) | 0.133 | 0.141 | 0.140 |
| span_error | 0.05 | 0.000 | 0.003 | 0.002 | 0.001 |
| span_slowdown | 0.16 | 0.091 (0.07~0.11) | 0.116 | 0.112 | 0.105 |
| metric_anomaly | 1.00 | 0.207 (0.18~0.24) | **0.778** | 0.660 | 0.493 |
| **current (현재 로직)** | **0.10** | 0.050 (0.04~0.07) | 0.060 | 0.058 | 0.055 |
| current_metric_fallback | 0.63 | 0.189 (0.16~0.22) | 0.331 | 0.305 | 0.263 |
| current_resource | 0.90 | 0.351 (0.32~0.39) | 0.649 | 0.595 | 0.507 |
| current + metric_anomaly | 1.00 | 0.238 (0.21~0.27) | 0.777 | 0.666 | 0.510 |
| current_resource + metric_anomaly | 1.00 | **0.380** (0.35~0.42) | 0.759 | **0.697** | **0.590** |

- 현재 로직 Top-1 0.050은 무작위 0.046과 구분 불가(쌍 차이 +0.004, 구간 −0.018~+0.026). **Coverage 0.10**: 735건 중 약 90%에서 원인 후보 자체를 만들지 못하고 보류
- 보류의 구조적 원인: 지표 전용 615건에는 trace 근거가 없어 `window_finding`이 후보를 못 만듦(Coverage 0.00), 감지 신호가 지연·오류율 2종뿐이라 자원 결함(cpu·mem·disk·socket)을 감지 못 함
- eval 분리에서 현재 로직의 Top-3(0.062)는 `metric_anomaly`(0.720)보다 쌍 차이 −0.658(구간 −0.708~−0.604) 하회

### 2. 분리별 (train 399, eval 336)

| 방식 | train Top-1 | train Top-3 | train MRR | eval Top-1 | eval Top-3 | eval MRR | eval Coverage |
| --- | --- | --- | --- | --- | --- | --- | --- |
| random | 0.035 | 0.128 | 0.130 | 0.059 | 0.140 | 0.153 | 1.00 |
| metric_anomaly | 0.205 | 0.827 | 0.507 | 0.208 | 0.720 | 0.477 | 1.00 |
| current | 0.050 | 0.058 | 0.054 | 0.051 | 0.062 | 0.057 | 0.10 |
| current_resource (배수 20) | 0.434 | 0.704 | 0.574 | 0.253 | 0.583 | 0.428 | 0.84 |
| current_resource + metric_anomaly | 0.451 | 0.794 | 0.639 | 0.295 | 0.717 | 0.530 | 1.00 |

- 임계 배수 스윕(train 선택, 원시 `resource-multiplier-sweep.json`): train MRR 배수 3 → 0.342, 5 → 0.431, 8 → 0.513, 12 → 0.543, **20 → 0.574**, 30 → 0.566, 50 → 0.514. train 최적 = 20(내부 최댓값), eval은 선택에서 제외
- train → eval 격차: Top-1 0.434 → 0.253. 학습 결함(cpu·mem·delay)과 평가 결함(disk·loss·socket)의 분포가 달라(분리 설계 의도) 자원 포화 임계의 disk·loss 적합도 저하. eval에서 `metric_anomaly` 대비 `current_resource` Top-1 차이 +0.045(구간 −0.015~+0.101)로 **통계적으로 구분 불가**, Top-3는 −0.137(구간 −0.196~−0.074)로 오히려 하회. 결합 `current_resource+metric_anomaly`는 eval Top-1 +0.086(+0.030~+0.137), Top-3 −0.003(구간 0 포함)

### 3. 시스템별·결함별 (전체 735건, Top-1 / Top-3, 사례 수: RE1 각 125, RE2 각 90, RE3 각 30)

| 방식 | RE1-OB | RE1-SS | RE1-TT | RE2-OB | RE2-SS | RE2-TT | RE3-OB | RE3-SS | RE3-TT |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| random | .03/.11 | .06/.17 | .01/.02 | .09/.28 | .07/.20 | .02/.04 | .13/.20 | .07/.23 | .00/.00 |
| metric_anomaly | .16/.86 | .34/.92 | .11/.38 | .31/.92 | .10/.91 | .33/.67 | .03/.97 | .07/.70 | .17/.87 |
| current | .00/.00 | .00/.00 | .00/.00 | .06/.10 | .00/.00 | .11/.12 | .00/.00 | .00/.00 | **.73/.80** |
| current_resource | .51/.52 | .65/.74 | .30/.54 | .16/.79 | .08/.83 | .49/.68 | .10/.53 | .20/.70 | .03/.30 |
| current_resource + metric_anomaly | .59/.79 | .74/.94 | .30/.54 | .16/.86 | .08/.90 | .49/.69 | .10/.80 | .20/.70 | .03/.30 |
| span_slowdown | — | — | — | .20/.28 | — | .26/.29 | .10/.13 | — | **.77/1.00** |

| 방식 | cpu | mem | disk | delay | loss | socket | f1 | f2 | f3 | f4 | f5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 사례 수 | 120 | 120 | 120 | 120 | 120 | 45 | 26 | 13 | 26 | 19 | 6 |
| random | .05/.17 | .01/.07 | .06/.13 | .03/.12 | .07/.14 | .04/.20 | .04/.15 | .15/.31 | .08/.08 | .05/.16 | .00/.00 |
| metric_anomaly | .14/.82 | .30/.90 | .36/.78 | .21/.74 | .14/.62 | .13/.76 | .12/.96 | .08/.77 | .04/.73 | .11/.89 | .17/.83 |
| current | .00/.00 | .04/.06 | .02/.02 | .03/.03 | .01/.03 | .07/.07 | .23/.23 | .38/.46 | .23/.27 | .26/.26 | .00/.00 |
| current_resource | .58/.87 | .71/.95 | .43/.71 | .12/.40 | .11/.33 | .29/.89 | .12/.42 | .00/.31 | .15/.69 | .00/.53 | .50/.50 |

- 결함별 사례 수는 RE1·RE2 합산이며 표 값은 `report-all.json.gz`의 `by_fault` 그대로. RE3 결함 f2 13건·f5 6건처럼 **셀당 표본이 작아** 구간 폭이 큼 (예: n=6의 0.50은 0.19~0.81)
- **현재 로직이 작동하는 곳은 RE3-TT(코드 수준 결함, trace 있음) 한 곳**: Top-1 0.73, Coverage 0.93. 같은 사례에서 trace 기반 단순 규칙 `span_slowdown`이 Top-1 0.77, Top-3 1.00으로 같거나 상회(30건, 구간 폭 큼). 지연·오류 trace에서 원인 후보를 고르는 로직은 trace에 응답 지연이 드러나는 코드 결함에는 적합
- delay·loss(네트워크 결함)는 모든 방식에서 최저 수준(Top-1 0.03~0.21). 지표만으로는 지연·패킷 손실의 원천 서비스를 구분하기 어려움을 시사 (원인 확정은 미검증)

### 4. trace 보유 120건 vs 지표 전용 615건

원시: `report-trace-cases.json.gz`, `report-notrace-cases.json.gz`.

| 방식 | trace 120건 Top-1 | Top-3 | Coverage | 지표 전용 615건 Top-1 | Top-3 | Coverage |
| --- | --- | --- | --- | --- | --- | --- |
| random | 0.058 | 0.100 | 1.00 | 0.044 | 0.140 | 1.00 |
| metric_anomaly | 0.158 | 0.808 | 1.00 | 0.216 | 0.772 | 1.00 |
| span_slowdown | **0.558** | 0.708 | 0.99 | — | — | 0.00 |
| current | 0.308 | 0.367 | 0.62 | 0.000 | 0.000 | 0.00 |
| current_resource | 0.183 | 0.567 | 1.00 | 0.384 | 0.665 | 0.88 |
| current_resource + metric_anomaly | 0.183 | 0.650 | 1.00 | 0.418 | 0.780 | 1.00 |

- trace가 있을 때 현재 로직(0.308)은 `metric_anomaly`(0.158)보다 높으나, 단순 지속 시간 증가 규칙 `span_slowdown`(0.558)이 상회
- **trace가 있어도 Coverage 0.62**: 경보 시점 감지(지연·오류율)가 지표에서 발화하지 않거나, 이상 trace가 감지 서비스를 거치지 않는 경우(원인 분해는 미실시)
- Train Ticket trace의 `statusCode`는 전부 결측(Online Boutique는 gRPC 코드)이라 오류 span 규칙(`span_error`)은 TT에서 근거가 없고 전체 Top-1 0.000 (이 데이터셋 한계)

### 5. 공개 기준선과의 비교 (인용, 같은 조건 아님)

RCAEval 논문 Table 6 (RE2-TT 90건, 서비스 수준, 6 결함 평균): BARO AC@1 0.67·AC@3 0.82·Avg@5 0.80, TraceRCA 0.66·0.79·0.77, PDiagnose 0.48·0.70·0.67, CausalRCA 0.22·0.47·0.43, MicroRank 0.16·0.37·0.31 (arXiv:2412.17015 Table 6, 인용).

| RE2-TT 90건 (이 실험) | Top-1 | Top-3 | Avg@5 | Coverage |
| --- | --- | --- | --- | --- |
| random | 0.022 | 0.044 | 0.044 | 1.00 |
| metric_anomaly (단순 로버스트 이탈) | 0.333 | 0.667 | 0.642 | 1.00 |
| current (현재 로직) | 0.111 | 0.122 | 0.124 | 0.27 |
| current_resource | 0.489 | 0.678 | 0.636 | 0.99 |

- 공개 BARO(Avg@5 0.80)보다 이 저장소의 단순 기준선(0.642)이 하회. 전처리·창·사례 선택이 달라 직접 비교 불가이고 이 실험은 BARO 재현 미실시 (미검증)
- 현재 로직 RE2-TT Avg@5 0.124는 공개 MicroRank 0.31·CausalRCA 0.43보다도 낮고 무작위(0.044) 위

### 6. 비용·지연·안정성

원시: `cost-summary-all.json`(735건), `cost-summary-trace-cases.json`(120건), `perturb-*.json`, `report-all.json.gz`의 `latency_ms`. **호스트 load average 27~48 공유, 단일 실행이라 지연·CPU는 상대 비교용**. 반복 3회 지연 변동계수 중앙값 0.32~0.45(동일 사례, 20건).

| 방식 | CPU 평균 ms/사례 | 지연 p50 / p95 / p99 ms (735건) | 지연 p50 / p95 / p99 ms (trace 120건) | LLM 호출·토큰 | 보류율 | 오류율 |
| --- | --- | --- | --- | --- | --- | --- |
| random | 75.5 | 58.6 / 325 / 484 | 156 / 432 / 580 | 0 | 0 | 0 |
| metric_anomaly | 102 | 81.6 / 435 / 672 | 186 / 523 / 672 | 0 | 0 | 0 |
| span_slowdown | 280 | 71.6 / 2,362 / 4,627 | 1,408 / 4,883 / 6,582 | 0 | 0.84 | 0 |
| current | 307 | 100.7 / 2,348 / 4,966 | 1,422 / 5,116 / 6,663 | 0 | 0.90 | 0 |
| current_resource (배수 20) | 362 | 198.5 / 3,911 / 8,382 | 2,281 / 9,322 / 11,761 | 0 | 0.10 | 0 |
| current_resource + metric_anomaly | 464 | 309.7 / 4,076 / 8,914 | 2,514 / 9,734 / 12,127 | 0 | 0 | 0 |

- 최대 RSS: trace 처리 방식 약 348 MiB, 자원 감지 포함 317 MiB (사례 단위 프로세스 최대값, `peak_rss_mib_max`)
- **지연의 약 96%는 trace 파일 파싱·인덱싱**(trace 120건 중앙값 적재 1,420 ms vs 분석 55 ms, 중앙 span 57,631개). 입력 크기 대비 기울기: `current` 약 12.5 ms/1,000 span, 자원 감지 포함 약 23 ms/1,000 span (OLS, 120건)
- 입력 크기 확대: 지표 961행(RE1-TT)~4,201행(RE1-OB)과 span 최대 수십만 개에서 선형 증가, 사례 735건 전체 오류 0건(예외 0건), 최대 지연 12.8 s(자원 감지 포함, trace 사례)
- 결정성: 20사례 × 3회 반복에서 `random`·`metric_anomaly`·`current`·`current_resource` 순위 60/60 동일 (분산 0, 시드 고정 포함)
- 결손 시험 (trace 120건, 원시 `perturb-*.json`, `current_resource`는 기본 배수 8로 실행해 아래 기준선도 배수 8):

| 결손 | metric_anomaly Top-1/Top-3 | span_slowdown Top-1/Cov | current Top-1/Top-3/Cov | current_resource(8) Top-1/Top-3 |
| --- | --- | --- | --- | --- |
| 기준(결손 0) | 0.158 / 0.808 | 0.558 / 0.99 | 0.308 / 0.367 / 0.62 | 0.117 / 0.517 |
| trace 50% 삭제 | 0.158 / 0.808 | 0.542 / 0.99 | 0.242 / 0.283 / 0.55 | 0.117 / 0.517 |
| trace 90% 삭제 | 0.158 / 0.808 | 0.500 / 0.99 | 0.108 / 0.142 / 0.37 | 0.117 / 0.508 |
| span 30% 무작위 삭제 | 0.158 / 0.808 | 0.567 / 0.99 | 0.283 / 0.325 / 0.60 | 0.125 / 0.508 |
| 지표 20% 결측(NaN) | 0.142 / 0.800 | 0.558 / 0.99 | 0.300 / 0.367 / 0.61 | 0.133 / 0.533 |
| 지표 열 30% 삭제 | 0.250 / 0.808 | 0.558 / 0.99 | 0.208 / 0.258 / 0.52 | 0.158 / 0.458 |

- 어떤 결손에도 예외·크래시 0건(전 실행 오류 필드 0). 현재 로직은 trace 삭제 비율에 따라 Top-1이 0.308 → 0.242(50%) → 0.108(90%)로 단조 하락, 지표 열 30% 삭제에도 0.208. `metric_anomaly`의 열 삭제 Top-1 상승(0.158 → 0.250)은 단일 무작위 시드의 우연 가능성이 커 해석 금지(반복 1회)

### 7. LLM 보조 단계 시험 (호출 상한 119회)

후보 = `metric_anomaly` 상위 8 서비스, 서비스마다 가장 이탈한 지표 3개의 z 점수와 경보 대비 이탈 시작 시각(관측만, 정답·결함 이름 없음)을 요약해 `gpt-4o-mini`에 재순위 요청. eval 분리에서 시스템별 11건씩 층화 표본 99건. 결정 규칙 대조군 `onset_order`(이탈이 이른 순). 원시 `llm-report.json`(요약), 전체 `llm-all.jsonl.gz`(보관소).

| 방식 | n | Top-1 (95% 구간) | Top-3 | MRR | 지연 p50 / p95 ms | 비용 |
| --- | --- | --- | --- | --- | --- | --- |
| metric_top8 (후보 순서 그대로) | 99 | 0.212 (0.14~0.30) | 0.727 | 0.477 | 302 / 1,366 | 0 |
| onset_order (결정 규칙) | 99 | 0.242 (0.17~0.34) | 0.667 | 0.471 | 302 / 1,366 | 0 |
| llm_rerank | 99 | 0.293 (0.21~0.39) | 0.768 | 0.544 | 1,640 / 3,089 | 호출 99, 입력 36,868 + 출력 4,031 토큰 |

- 쌍 차이: `llm_rerank` − `metric_top8` Top-1 +0.081(구간 −0.010~+0.172), Top-3 +0.040(−0.030~+0.111). **구간이 0을 포함해 개선이라 단정 불가**. 결정 규칙 대비 차이도 구분 불가
- 반복 안정성(같은 입력 20사례 재호출, 온도 0): 1위 20/20 동일, 전체 순서 17/20 동일. 호출 실패 0건
- 비용(가정): `gpt-4o-mini` 입력 $0.15·출력 $0.60 / 100만 토큰으로 계산(공시 가격표를 이 실행에서 재확인하지 못했고 해당 모델이 현재 `Deprecated`로 표기됨, **가정**). 99호출 합계 약 $0.0079(사례당 약 $0.00008), 119호출 총 약 $0.0095. 100만 사례로 단순 환산하면 가정 약 $80, 지연 p95 3.1 s 추가
- 해석: 정확도 이득 +0.08(불확실)에 비용 거의 0·지연 +1.3 s. 이 이득은 후보 선정(`metric_anomaly` Top-8)과 요약 품질에 종속되고, 후보 밖 정답(Top-8 재현율은 미집계)은 LLM의 구제 불가

### 8. 도입 후보 기술 검토 (dossier)

#### 8.1 Neo4j / 그래프 탐색

| 항목 | 내용 |
| --- | --- |
| 구조적으로 필요한 가장 강한 시나리오 | Train Ticket 다중 홉 전파: 호출자는 피호출자 이상의 증상이라는 규칙으로 후보 상위에서 증상 서비스를 뒤로 보냄. 다만 trace에서 복원한 TT 그래프는 **노드 26(trace에 등장한 서비스만), 간선 55**, OB는 노드 7·간선 9 |
| 정확도 (trace 120건, 후보 상위 8, 원시 `graph-report.json`) | `anomaly_top` Top-1 0.158/Top-3 0.808, `graph_direct` 0.158/0.767, `graph_transitive` 0.167/0.792. 쌍 차이 Top-1 +0.008(−0.025~+0.050), Top-3 −0.017(−0.092~+0.050). **정확도 이득 0** |
| 질의 지연 (하위 호출 전체, 같은 결과 집합, 불일치 0, 원시 `neo4j.json`) | 실제 TT 26노드: 파이썬 BFS p50 0.0017 ms vs Neo4j 5.9 ms(p95 30.7 ms). 합성 4,928노드·10,500간선(평균 간선 2.1): BFS 2.2 ms vs Neo4j 339 ms(p95 1,654 ms). 적재 0.3~3.7 s(합성 4,928노드 2.0 s) |
| 운영 비용 | 컨테이너 1개(이미지 999 MB, 시험 후 메모리 535 MiB / 한도 1 GiB, 힙 384 m). EXP-0109에서 BFS·재귀 CTE 30만 노드 p95 각 0.3·2.3 ms(합성, 동일 하네스 계열) |
| 확장성 | 합성에서도 Neo4j `*1..` 가변 길이 경로(경로 열거)가 BFS보다 약 150배 느림(4,928노드). 최단 경로·APOC 등 최적화 질의는 미시험 |
| 이행·트리거 | 단계 L0(메모리 BFS) → L1(재귀 CTE, PostgreSQL 이미 보유) → L2(Neo4j). 상향 트리거(제안): 노드 100,000 이상 또는 의존 간선이 시간에 따라 변경 이력 질의를 요구하고 재귀 CTE p95가 100 ms 초과 (현재 TT trace 복원 26노드·55간선) |
| 결론 | **보류(미도입)**. 정확도 이득 0, 지연 실제 규모에서 3자릿수 이상·합성 5천 노드에서 2자릿수 불리, 컨테이너 +1. 손익분기: 그래프 규모가 현재의 3~4자릿수 위로 커지고 그래프 규칙의 정확도 이득이 따로 입증될 때 |

#### 8.2 LangGraph / 멀티 에이전트

| 항목 | 내용 |
| --- | --- |
| 구조적 필요 시나리오 | 증거 수집 병렬화와 체크포인트·재개: 사례당 단계(지표 적재 → trace 적재 → 감지 → 원인 후보)가 길고 중간 상태가 비쌀 때 |
| 이 데이터의 측정 | 사례당 지연 p99 5.0 s(`current`, 735건), trace 120건 p99 6.7 s, 최대 12.8 s(`current_resource`). 지연의 96%가 단일 단계(trace 적재). 지표와 trace 적재를 병렬화해도 이론 이득 약 1.0배(trace 적재가 지배, 미구현이라 **구현 실측 없음**). 실패·재시도 필요 사례 0건 |
| 비용·안정성 | 분석 단계가 결정적 코드(LLM 0호출)라 에이전트 오케스트레이션이 절감 대상 비용 0. LLM 단계는 1호출/사례(1.6 s)로 상태 저장 불필요 |
| 결론 | **보류**. 손익분기: 사례당 LLM·도구 호출이 약 10단계 이상이거나 사례당 지연이 수십 초를 넘어 중간 재개가 필요해질 때. 이 실험에서는 구축·측정 미실시 (미구축 사유: 시간 제약, 결론의 근거는 위 지연 분포) |

#### 8.3 Langfuse / DeepEval (평가·관측 도구)

| 항목 | 내용 |
| --- | --- |
| 구조적 필요 시나리오 | 수백 사례 회귀 평가, LLM 호출 단위 추적·비용 집계 |
| 이 데이터의 측정 | 735사례 × 9방식 회귀 평가는 기존 평가기(`--rca-rankings`) 1.8 s·결정적 점수. LLM 호출은 119회, 토큰·지연·오류를 자체 JSONL로 집계해 비용 산출 완료. 채점은 정답 서비스 일치(결정적)라 DeepEval의 LLM 판정 지표 불필요 |
| 결론 | **보류**. 손익분기: 다단계 에이전트 호출 수천 건 이상의 추적·프롬프트 버전 비교 필요, 또는 서술형 출력의 LLM 판정 채점이 필요해질 때. 구축 미실시 |

#### 8.4 Toxiproxy / 카오스 (가설 검증용 통제 주입)

| 항목 | 내용 |
| --- | --- |
| 구조적 필요 시나리오 | 지표만으로 원인 서비스를 못 가르는 결함의 가설 확인: delay·loss 사례 합계 240건(32.7%)에서 모든 방식 Top-1 0.01~0.21 |
| 이 데이터의 측정 | RCAEval은 고정된 과거 텔레메트리라 통제 주입 재현이 불가(검증 불가). 네트워크 결함 재현 수단 자체는 EXP-0109에서 별도 측정 |
| 결론 | **이 데이터에서는 측정 불가, 보류**. 손익분기: 자체 target에서 delay·loss 가설을 능동 검증하는 단계(Investigation의 통제 주입)가 필요하고 수동 지표 분석 Top-1이 0.2 이하로 유지될 때 |

#### 8.5 MCP 도구

| 항목 | 내용 |
| --- | --- |
| 구조적 필요 시나리오 | 외부 에이전트(Claude Code 등)가 사례를 조사하는 표준 도구 면 |
| 이 데이터의 측정 | RCAEval 자체가 도구 모음과 MCP 서버를 제공(README, 인용). 이 저장소는 이미 MCP 카탈로그·툴 서버 보유(ADR-0039). 이번 실험에서 MCP 경로 호출 0건 |
| 결론 | **신규 도입 없음, 미측정**. 손익분기: 외부 에이전트 클라이언트가 사례 조사에 직접 붙어야 할 때 |

### 9. 비용 대비 정확도 종합 (735건 전체 기준, LLM 행은 eval 99건)

| 방식 | MRR | Top-1 | 사례당 CPU ms | p95 지연 ms | 컨테이너·외부 의존 | Top-1 +0.01당 부가 CPU ms(random 대비) |
| --- | --- | --- | --- | --- | --- | --- |
| random | 0.140 | 0.046 | 75.5 | 325 | 0 | — |
| metric_anomaly | 0.493 | 0.207 | 102 | 435 | 0 | 약 1.7 (+16.1 pp에 26.5 ms) |
| current (현재) | 0.055 | 0.050 | 307 | 2,348 | 0 | 이득 0에 231 ms |
| current_resource | 0.507 | 0.351 | 362 | 3,911 | 0 | 약 9.4 (+30.5 pp에 286 ms) |
| current_resource + metric_anomaly | 0.590 | 0.380 | 464 | 4,076 | 0 | 약 11.6 (+33.4 pp에 388 ms) |
| metric_top8 + LLM 재순위 | 0.544 (eval 99) | 0.293 | 약 +0 CPU, +1.3 s 지연 | 3,089 | 외부 API, 사례당 약 $0.00008(가정) | 불확실(구간이 0 포함) |

- 복잡도의 값어치: **`metric_anomaly` 하나가 비용 대비 가장 효율적**(CPU 약 26 ms 추가로 Top-3 0.78). `current`의 trace 경로는 trace가 있는 사례에서만 이득(Top-1 0.308, `span_slowdown` 0.558)이 있고 CPU 비용이 3배 이상이라 trace 없는 사례에는 낭비
- 자원 감지 추가는 Top-1을 0.207 → 0.351로 올리지만(+14 pp) 지연 p95가 9배, 그리고 train → eval 일반화 격차가 큼(0.434 → 0.253). **정당화하려면 eval 결함 유형 임계 재검토와 trace 적재 비용 절감이 선행**
- 모든 방식의 정확도는 Top-1이 PROJECT.md §14 목표(RCA Top-1 80% 이상)에 크게 미달 (최고 0.380, 이 데이터셋 조건)

## 해석

| 질문 | 답 |
| --- | --- |
| 현재 로직은 실데이터에서 유효한가 | **아니오(RE3-TT 코드 결함 한정 예외)**. 735건 Top-1 0.050 ≈ 무작위 0.046, Coverage 0.10. 격차의 최대 원인은 지표 전용 사례(615건)에서 후보를 만들지 못하는 구조와 자원 결함 감지 신호 부재 |
| 단순 기준선 대비 | 지표 이탈 점수 하나(`metric_anomaly`)가 Top-3 0.778로 현재 로직(0.060)을 크게 앞섬. 신뢰구간 겹침 0 |
| 안정성 | 크래시·예외 0건, 결정적, 결손에 단조 하락(trace 삭제 시 Top-1 0.308 → 0.108). 지연은 trace 적재가 지배 |
| 작은 안전 수정 | 이번 실험에서 운영 코드는 **`ranked_signatures` 추출 1건만**(`choose_primary`의 순위 계산을 순위 전체로 노출, 동작 동일, 테스트 2건 추가, 기존 `intelligence` 714건 통과). 나머지 개선(자원 포화 신호, 지표 폴백)은 숫자가 있으나 eval 일반화 격차·미검증 위험으로 구현하지 않고 ADR에 제안 |
| 기술 도입 | 5개 후보 모두 현 데이터에서 정확도·비용·안정성 증거 부족 → 보류, 손익분기 조건 기록 (§8) |

### 현재 못 하는 것 (격차 목록)

| # | 격차 | 근거 | 제안 수정 (미구현) |
| --- | --- | --- | --- |
| 1 | 지표 전용 장애에서 원인 후보 부재 (Coverage 0.00) | §4 지표 전용 615건 `current` Top-1 0.000 | 감지된 이상 서비스를 후보로 채우는 폴백. 효과: Coverage 0.10 → 0.63, Top-1 0.050 → 0.189 (현재 `current_metric_fallback`) |
| 2 | 자원 포화(cpu·mem·disk·socket) 감지 신호 부재 | `current_resource`가 Top-1 0.351, 결함별 cpu 0.58·mem 0.71 | 자원 신호 4종 감지와 USE 순위 편입. 임계는 train 선택(배수 20), eval 일반화 격차 존재 |
| 3 | 후보 대신 보류만 반환(순위 목록 없음) | Top-3가 0.78인데 Top-1은 0.2 | 확정이 약해도 상위 k 후보 목록 반환(사람에게 제시), 선택 정확도와 분리 보고 |
| 4 | 이상 trace 근거가 있어도 Coverage 0.62 | §4 | 감지 지연 → 지속 시간 증가 기반 후보 폴백(`span_slowdown` Top-1 0.558) |
| 5 | trace 적재 비용이 지연의 96% | §6 | 파일 전체 파싱 대신 시간 창 인덱스·스트리밍, 사례당 100 ms 이하 목표(가정) |
| 6 | 네트워크 결함(delay·loss) 변별 | Top-1 0.01~0.21 | 호출 구간 지연 분해(trace 구간별 시간)·능동 검증, 현재 데이터로는 한계 확인만 |
| 7 | 오류 span 의존 (TT trace 상태 코드 전부 결측) | `span_error` 0.000 | 오류 신호가 없는 시스템에서 지속 시간 기반 규칙 사용 |
| 8 | PROJECT.md §14 Top-1 80% | 최고 0.380 | 목표 재설정 또는 시스템별·결함별 목표 분리 |

## 한계와 위협 요인

- 이 실험의 성격: 공개 데이터의 **오프라인 도메인 수준 재생**. 실제 Incident Intelligence의 DB·큐·감시자 주기·알림 판정(`analyze_group`)을 거치지 않았고, 현재 로직 호출은 `Detector`·`window_finding`·`members_of`·`ranked_signatures` 4개 함수로 한정. 실제 파이프라인의 보류·상관 규칙과 차이 가능
- 경보 시각을 데이터셋 표준 이상 감지 시각으로 넣은 뒤 30 s 이전 이상 제외: 실제 감시자의 자체 감지 시각·오탐과 다름. `--mode detector`(오탐 포함)는 미실행
- RE1은 지표 1초 간격 4,201행이지만 감시자 평가를 5 s 간격으로 간주, 감지 신호는 지연·오류율 열만 사용(열 이름 규칙, `latency-90` 우선). Sock Shop·RE1의 지표 열 의미는 데이터셋 문서 기준 추정
- RE2 trace는 서비스·결함 조합별 1회차 60건만 다운로드. trace 사례 n=120(OB 60, TT 60)에 비해 지표 전용이 압도적이라 "trace 있을 때" 결론은 표본 부족(RE3-TT n=30은 구간 ±0.15 이상)
- 분리: 결함 종류 단위라 train과 eval의 결함 분포가 다르고(데이터셋 구조상 결함 4~5종), 임계 일반화 실패와 데이터 분포 차이를 분리 불가. 결합 방식은 전체 결과를 본 뒤 정의한 탐색적 설계
- 지연·CPU는 호스트 load 27~48 환경 단일 실행, 반복 변동계수 0.32~0.45. 방식 간 순위만 신뢰, 절대 ms는 신뢰 부족
- 결손 시험은 시드 1개, 사례 120건. `metric_anomaly` 열 삭제 시 Top-1 상승 등 비단조 변화는 해석 제외
- LLM 시험은 99사례·eval 분리·층화 표본, 후보 상위 8에 한정. 가격은 가정(미확인). 다른 모델·프롬프트·후보 수 미시험
- Neo4j: 가변 길이 경로 질의만 시험(최단 경로·APOC 미시험), 호스트 load로 절대 지연 부풀려짐, 합성 그래프는 TT 차수 분포를 가정
- 미실시: LangGraph·Langfuse·DeepEval·Toxiproxy·MCP 구축과 측정(§8.2~8.5는 측정 분포 기반 판단, 구현 실측 아님), OpenRCA 등 다른 데이터셋, BARO·TraceRCA 공개 구현 재현, 로그(RE2·RE3 logs) 활용 분석, `--mode detector`, 실제 AWS·운영 스택 연계

## 원시 데이터

- 보관소(저장소 밖, `~/.local/state/aiops/evidence-archive/scale-rca/`, `SHA256SUMS` 동봉, 1.0 MB): `main.jsonl.gz`(735사례 × 7방식 원시 순위·비용), `final-c.jsonl.gz`(결합 방식 포함 최종 입력), `sweep-*.jsonl.gz`·`sweep-all`(임계 배수 스윕), `perturb-*.jsonl.gz`(결손), `graph.jsonl.gz`, `llm-all.jsonl.gz`, `repeat-{1,2,3}.jsonl.gz`

| 보관소 파일 | sha256 앞 16자 |
| --- | --- |
| `main.jsonl.gz` | `1e26c3f129576cda` |
| `final-c.jsonl.gz` | `6a9cbfbf62e26ce6` |
| `sweep-all.jsonl.gz` | `bdb78b403f98188d` |
| `graph.jsonl.gz` | `be5a9f653edf9afa` |
| `llm-all.jsonl.gz` | `e23fb184218ce56c` |
| `perturb-drop_traces=0.9.jsonl.gz` | `8f9a24d2a10c3bd8` |

- 저장소: `docs/evidence/2026-12-12/scale-rca/` (약 128 KB: 보고서 `report-*.json.gz`, `cost-summary-*.json`, `perturb-*.json`, `graph-report.json`, `llm-report.json`, `neo4j.json`, `edges.json`, `resource-multiplier-sweep.json`), 정답 TSV `evaluation/external/rcaeval/labels.tsv`
- 데이터셋: `~/.local/state/aiops/datasets/rcaeval/manifest.json`

## 재현 명령

```bash
# 1. 다운로드 (저장소 밖 ~/.local/state/aiops/datasets/rcaeval, 약 1.5 GB)
curl -sL -o ~/.local/state/aiops/datasets/rcaeval/cases.parquet \
  https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/main/cases.parquet
uv run --no-project --with pyarrow --with pandas python experiments/tools/scale_rca_download.py
# 2. 변환 (관측 → rcaeval-work, 정답 → evaluation/external/rcaeval/labels.tsv)
uv run --no-project --with pyarrow --with pandas python experiments/tools/scale_rca_convert.py
# 3. 실행 (735사례 × 7방식)과 임계 배수 스윕
uv run --project intelligence python experiments/tools/scale_rca_run.py --out /tmp/rca/main.jsonl
uv run --project intelligence python experiments/tools/scale_rca_run.py --methods current_resource --resource-multiplier 20 --out /tmp/rca/sweep-20.jsonl
# 4. 결합·채점·분리
uv run --project evaluation python experiments/tools/scale_rca_report.py --in /tmp/rca/main.jsonl --combine current,metric_anomaly --out /tmp/rca/final-c.jsonl --summary-out cost.json
uv run --project evaluation python -m aiops_evaluation --rca-rankings /tmp/rca/final-c.jsonl \
  --rca-labels evaluation/external/rcaeval/labels.tsv --split eval --rca-reference random@windowed
# 5. 결손·그래프·LLM
uv run --project intelligence python experiments/tools/scale_rca_run.py --case-list <trace 사례 id> --perturb drop_traces=0.5 --out <jsonl>
uv run --project intelligence python experiments/tools/scale_rca_graph.py --out /tmp/rca/graph.jsonl --dump-edges /tmp/rca/edges.json
docker run -d --rm --name nrv-scalerca-neo4j -m 1g -e NEO4J_AUTH=none -p 17687:7687 neo4j:5.26-community
uv run --no-project --with neo4j python experiments/tools/scale_rca_graph_neo4j.py --edges /tmp/rca/edges.json --out neo4j.json
uv run --project intelligence python experiments/tools/scale_rca_llm.py --cases-file <id 목록> --max-calls 99 --out <jsonl>
# 6. 검증
cd evaluation && uv run --locked pytest -q && cd ../intelligence && uv run --locked pytest -q
```
