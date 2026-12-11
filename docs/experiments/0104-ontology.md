# EXP-0104: 운영 도메인 온톨로지 도입의 비회귀 재생, 저장소 정합 검사, runbook 변이 시험

- 날짜: 2026-12-11
- Phase / 작업: Phase 16 역량 보강 (온톨로지)
- 코드 버전: `a9e23dc` + 미커밋 변경 (ADR-0078 구현분). 기준선 소스는 `a9e23dc`의 `intelligence/src` (`git archive`)
- 관련 ADR: ADR-0078 (제안), ADR-0070·EXP-0095 (재생 도구)

## 질문

- 근거 등급(`evidence_class`)을 온톨로지 도출로 바꿔도 기록된 실험의 재생 결과가 달라지지 않는가
- 온톨로지가 저장소 실제 데이터(compose·초기화 스크립트·문서 포트 표·감지 신호 코드·runbook)와 어긋나는 지점은 몇 건인가
- runbook 정의의 서비스·신호·파라미터 오류를 기존 적재 검증과 온톨로지 정합 검사가 각각 몇 건 잡는가, 무해한 변경의 오탐은 몇 건인가
- 정적 호출 경로로 재생의 경로 가정(진입 서비스 하나)을 대체하면 결과가 달라지는가 (통합 전 탐색)

## 조건

| 항목 | 값 |
| --- | --- |
| 입력 | `experiments/runs/p*/` 기록 39개 trial (git 제외). 재생 도구 `experiments/tools/lead_replay.py` 기본 인자(`--exclude-trial` 미사용: 무효 시험 p19·p19b 포함, EXP-0095 보고와 같은 조건) |
| 재생 범위 | 장애 63건(채점 대상), 계획이 있는 장애 52건. 증거 수집·조치 실행은 재생 안 함(EXP-0095 한계 그대로) |
| 기준선 | 온톨로지 도입 전 소스 `a9e23dc` (`before-source-commit.txt`), 같은 입력 |
| 비교 팔 | `after` = 온톨로지 도출 근거 등급. `ontology-path` = 경로 가정을 온톨로지 최단 호출 경로로 교체. `ontology-path-exclude-entry` = 같은 경로에서 진입 서비스 제외 |
| 정합 대상 | `infra/compose.yaml`, `infra/aws/init/ready.d/01-aiops-target-resources.sh`, `docs/architecture/target-system.md` 포트 표, `monitoring.domain.detection`, `evidence.domain.metric`, `intelligence/runbooks/*.toml` |
| 변이 원본 | `intelligence/runbooks/testbed.toml` runbook 3개 |
| 장애 주입·LLM 호출·Docker 조작 | 0건 |

## 결과

### 비회귀 재생 (`compare.txt`, `replay-before.json`, `replay-after.json`)

| 범위 | 장애 | 계획 있는 장애 | 대표 원인 정확도 | 사람 개입 | 자동 처리 | 허위 자동 해결 | 오조치 | 첫 발생 L3 계획 | 확인까지 평균(s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 전체 전 | 63 | 52 | 1.0 | 4 | 47 (0.746) | 0 | 0 | 37 | 123.2 |
| 전체 후 | 63 | 52 | 1.0 | 4 | 47 (0.746) | 0 | 0 | 37 | 123.2 |
| 개발 전·후 | 40 | 32 | 1.0 | 1 | 30 (0.75) | 0 | 0 | 17 | 114.0 |
| 보류 전·후 | 23 | 20 | 1.0 | 3 | 17 (0.7391) | 0 | 0 | 20 | 139.5 |

- 비교 지표 27개(전체 범위)와 개발·보류·미열람 보류 범위 전부 전후 동일, 계획이 달라진 장애 0건. 두 JSON은 표지(`label`)·소스 경로 외 전 필드 일치
- 재생 충실도(기록된 분류 결정과 일치): 기록 대표 61, 재생 대표 62, 일치 59 (전후 동일)
- 개선 주장 없음: 목적은 동작 불변 확인

### 근거 등급 동등성 (단위 시험)

- 감지 신호 5종 × 오류 유형 9종(`latency`, `timeout`, `saturation`, `http_500`, `http_408`, `http_503`, `other`, `Latency`, 빈 값) 45조합과 후보 없음·불완전 후보 입력이 온톨로지 도입 전 `evidence_class` 사본과 전부 동일 (`test_ontology_evidence_ranking.py` 52건)

### 저장소 정합 (`consistency.txt`)

| 대조 | 결과 |
| --- | --- |
| 서비스 7개 포트(온톨로지 ↔ compose ↔ 문서 표) | 위반 0 |
| 서비스 간 호출 7건(compose `*_BASE_URL` ↔ `depends_on`, 양방향) | 위반 0 |
| 서비스 DB 3개, 큐 2개, SSM 파라미터 8개 | 위반 0 |
| 감지 신호 5종·계열, 증거 신호 4종 | 위반 0 |
| runbook 5개(`testbed.toml` 3, `testbed-approval.toml` 2) | 위반 0 |
| 구조 규칙(시간 한도 ↔ 의존, 파라미터 경로 ↔ 서비스, 고장 양상 ↔ 신호, 진입 도달성) | 위반 0 |

- 검출력 확인: 포트·호출·DB·큐·파라미터·신호 불일치를 일부러 만든 입력이 각각 지적되는지 단위 시험 9건(검출 입력 7건 포함)과 CLI 시험 2건(`test_ontology_repository_consistency.py`, `test_ontology_cli.py`)
- 정합 검사를 만드는 과정에서 처음부터 위반이 0이었던 점은 온톨로지 작성 때 같은 파일을 읽었기 때문(순환 요소). 독립 검증은 변이 시험과 단위 시험이 담당

### 코드와 문서의 불일치 (정합 검사 대상 밖, 코드 읽기로 확인)

| 항목 | 문서 | 코드 |
| --- | --- | --- |
| 실행 중 반영 timeout 파라미터 | `infra/README.md`·target-system.md §9: 전부 기동 시 1회 | 4개가 5 s 주기 반영: `agent-orchestrator`의 `usage-service`·`llm-gateway`·`tool-runtime` 호출 timeout 3개(`ParameterStoreTimeouts.supplier`), `llm-gateway`의 제공자 timeout 1개(`ProviderReadTimeoutSettings.refresh`) |
| 호출 순환 | 비순환 흐름도 | `tool-runtime` → `chat-api` → `agent-orchestrator` → `tool-runtime` |

온톨로지의 `takes_effect` 값은 코드 기준(runtime 5, restart 3). 문서는 수정하지 않음.

### runbook 변이 시험 (`runbook-mutations.txt`)

| 구분 | 건수 | 기존 적재 검증이 거부 | 온톨로지 검사가 추가 검출 | 양쪽 모두 놓침 |
| --- | --- | --- | --- | --- |
| 결함 변이 | 24 | 5 | 18 | 1 |
| 무해 변이(설명·자율도·확인 시간·값 변경) | 12 | 오탐 0 | 오탐 0 | - |

- 변이 유형 8종: 서비스 미존재, 다른 실제 서비스, 신호 미존재, 신호 불일치, 파라미터 오타(되돌림·조건 포함 일관), 파라미터 오타(조치만), 다른 서비스 파라미터, 재기동 필요 파라미터. 대상 runbook 3개에 적용 가능한 조합만
- 기존 검증이 거부한 5건은 변이가 다른 불변식(되돌림 파라미터 ⊂ 조치 파라미터, `verify_signals` ⊂ `signals`)에 우연히 걸린 경우. 기존 검증의 이름 실재·서비스 관련성 확인은 0건
- 양쪽 모두 놓친 1건: `raise-provider-timeout-chain`의 서비스를 `llm-gateway`로 바꾼 변이. 게이트웨이도 그 파라미터가 정하는 자원을 쓰므로 규칙상 정합. 결함으로 볼지는 의미 판단
- 변이 시험은 같은 작성자가 온톨로지 규칙과 변이를 함께 설계. 규칙이 잡도록 만든 결함 유형이므로 실제 운영 결함 검출률로 해석 불가

### 경로 가정 절제 (통합 안 함, `compare-path.txt`, `compare-path-exclude-entry.txt`)

| 범위 | 지표 | 기준선 | 경로 전체 | 진입 제외 |
| --- | --- | --- | --- | --- |
| 전체 | 사람 개입 | 4 | 4 | 6 |
| 전체 | 자동 처리 | 47 (0.746) | 47 (0.746) | 46 (0.7302) |
| 전체 | 첫 발생 L3 계획 | 37 | 37 | 36 |
| 전체 | 확인까지 평균(s) | 123.2 | 123.2 | 124.8 |
| 개발 | 사람 개입 | 1 | 1 | 3 |
| 보류 | 사람 개입 | 3 | 3 | 3 |
| 전체 | 계획이 달라진 장애 | - | 0 | 1 |

- 경로 전체: 모든 경로가 진입 서비스를 포함해 구성원 서비스 집합의 교집합이 기준선과 같으므로 결과 동일(구조적 결과)
- 진입 제외: 계획이 달라진 장애 1건(p18c `r-20261202-2569`)에서 기존 L3 VERIFIED 계획 1건이 대표가 갈라진 L1 PAGED 계획 2건으로 바뀌어 사람 개입 4 → 6, 재생 충실도 재생 대표 62 → 63. 악화로 통합 제외
- 경로 입력이 기록에 없어 재생의 실제 trace 경로 검증은 불가. 이 결과는 "정적 호출 경로로 진입 서비스를 제외하면 이 데이터에서 악화"까지만 의미

### 비용 (`microbench.txt`, `importtime.txt`)

| 항목 | 값 (3회 측정) |
| --- | --- |
| 온톨로지 규모 | 클래스 22, 관계 10, 속성 7, 개체 57, 16,635 B |
| 적재·검증(중앙값, 각 200회) | 0.286~0.291 ms (p95 0.317~0.340 ms) |
| 최단 호출 경로·상위 서비스 폐포(중앙값) | 4.6~4.9 µs · 2.3~2.4 µs |
| `evidence_class` 호출(각 200,000회) | 온톨로지 300~306 ns, 기존 사본 258~276 ns |
| `fault_correlation` 임포트 중 표준 온톨로지 적재 누적 | 약 16.4 ms (1회, 이전 1회 측정 11.4 ms: 변동 큼) |

### 시험

- `cd intelligence && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q` (실행 시점 작업 트리): 린트 통과, 712 passed, 77 deselected(통합 시험). 신규 온톨로지 시험 114건 포함
- `python3 tools/guardrails/guardrails.py`: OK (12개 검사)

## 남은 한계

- 재생은 기록 데이터 기반 비회귀. 실제 장애 주입·실시간 감시 경로(`monitor_cli` 경고 출력 포함)는 이 실험에서 미실행
- `lead_replay.py`는 근거 등급 경로만 실행. runbook 정합 경고는 재생에 영향 0이며 `monitor_cli` 기동 경로 실행은 미검증(단위 시험은 `ontology_findings` 함수 수준)
- 온톨로지 값의 상당수(고장 양상 ↔ 신호 연결, `takes_effect`)는 사람이 코드·문서를 읽어 작성. 정합 검사가 보장하는 범위는 compose·초기화 스크립트·문서 포트 표·감지 신호 코드·runbook과의 대조에 한정
- 정합 검사의 compose 읽기는 정규식(`*_BASE_URL`, `SPRING_DATASOURCE_URL`, 포트 매핑 형식)에 의존
- 변이 시험은 작성자 자체 설계(자기 검증). 규칙 밖 결함 유형의 검출률은 미측정
- 호출 비용은 단일 호스트 마이크로 측정, 임포트 시간은 1회 측정
- 변경 순위(`change_tracking`)·Investigation 검증의 온톨로지 통합 효과는 미측정(미통합)

## 원시 데이터

`docs/evidence/2026-12-11/ontology/`

| 파일 | 내용 |
| --- | --- |
| `before-source-commit.txt` | 기준선 소스 커밋 |
| `replay-before.json`, `replay-after.json`, `compare.txt` | 비회귀 재생 전후와 지표별 비교 (replay-*.json 로컬 보관, ADR-0082) |
| `replay-path.json`, `replay-path-exclude-entry.json`, `compare-path.txt`, `compare-path-exclude-entry.txt` | 경로 가정 절제 (`path_replay.py`, replay-*.json 로컬 보관, ADR-0082) |
| `consistency.txt` | 정합 검사 출력 |
| `runbook-mutations.txt`, `runbook_mutations.py` | 변이 시험 결과와 스크립트 |
| `microbench.txt`, `microbench.py`, `importtime.txt` | 비용 측정 |
| `*.stdout.txt` | 재생 표준 출력 |

## 재현 명령

```bash
# 저장소 루트. 선행: experiments/runs/p*/ (git 제외), uv. DB·Docker·Ollama 불필요
bash docs/evidence/2026-12-11/ontology/reproduce.sh
# 정합 검사
cd intelligence && uv run --locked python -m incident_intelligence.ontology
# 시험
cd intelligence && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q
python3 tools/guardrails/guardrails.py
```
