---
id: ADR-0078
title: 운영 도메인 온톨로지: 암묵 지식의 단일 출처화 (TOML + 파이썬 순회)
status: accepted
tech: []
date: 2026-12-11
phase: Phase 16
supersedes:
---

## 문제

- Incident Intelligence의 판단 규칙이 쓰는 도메인 지식(서비스·호출 관계·신호 계열·근거 강도·runbook의 서비스↔신호↔파라미터 연결)이 코드 상수, 문서 표, compose, runbook TOML에 흩어져 있고 서로의 정합을 확인하는 수단이 0건
- 한 곳이 바뀌어도 다른 곳의 연동 여부 확인 불가. 수동 동기 사례: `fault_correlation.SATURATION_SIGNALS`는 `detection.SignalFamily.SATURATION`과 주석으로만 연결
- 실제로 문서와 코드의 불일치가 존재(아래 인벤토리 표 비고): 파라미터 반영 시점

### 암묵 온톨로지 인벤토리

| 개념 | 위치 | 현재 형태 |
| --- | --- | --- |
| 감지 신호 5종·계열 4종·임계 | `monitoring/domain/detection.py` | `Signal`·`SignalFamily` 열거형, `FAMILIES`·`THRESHOLDS` 표 |
| 증거 신호 4종 | `evidence/domain/metric.py` | `SignalKind` 열거형, 신호 우선순위 `SIGNAL_RANK` |
| 포화 신호 집합 | `monitoring/domain/fault_correlation.py` | `SATURATION_SIGNALS` 상수(계열 정의의 사본) |
| 근거 강도(포화 2, 오류·timeout 1, 지연 0, 후보 없음 −1) | 같은 파일 `evidence_class` | 상수와 분기 (USE 방법 순서) |
| 원인 후보 키 `서비스 연산 오류유형` | 같은 파일 `parse_root_cause` | 문자열 규칙 |
| 변경 ↔ 증상 일치 등급(원인 서비스·trace 경로·없음) | `change_tracking/domain/ranking.py` | `EvidenceMatch`, 경로 입력은 trace |
| runbook: 서비스·신호·조치 파라미터·변경 경로 | `remediation/domain/runbook.py`, `intelligence/runbooks/*.toml` | 문자열 필드, 구조 불변식만 검증 |
| 서비스 호출 관계·포트·DB | `infra/compose.yaml`(`*_BASE_URL`, 포트, `SPRING_DATASOURCE_URL`), `docs/architecture/target-system.md` §1 | 설정·문서 (분석 코드는 서비스 이름을 모름) |
| 설정 파라미터·큐 | `infra/aws/init/ready.d/01-aiops-target-resources.sh`, target-system.md §9 | 배열·표 |

### 정합 불일치 관측 (이 작업의 부수 발견, 같은 변경에서 문서 정정)

| 관측 | 문서 | 코드 |
| --- | --- | --- |
| timeout 파라미터 반영 시점 | `infra/README.md`·target-system.md §9: 파라미터 전부 "기동 시 1회" | `agent-orchestrator`의 `usage-service-read-timeout`·`llm-gateway-read-timeout`·`tool-runtime-read-timeout`(`ParameterStoreTimeouts.supplier`, 5 s 주기)와 `llm-gateway`의 `llm-provider-read-timeout`(`ProviderReadTimeoutSettings.refresh`, 5 s 주기)은 실행 중 반영. ADR-0020과 일치. 기동 시 1회는 `agent-orchestrator-read-timeout`(chat-api)·`agent-run-timeout`·`reservation-ttl` 3개 |
| 호출 그래프 | 흐름도는 비순환으로 읽힘 | `tool-runtime` → `chat-api`(`CHAT_API_BASE_URL`) → … → `tool-runtime` 순환 존재 |

## 기존 방식

| 항목 | 내용 |
| --- | --- |
| 지식 표현 | 열거형·상수·문서 표·설정 파일. 서로 연결 선언 0건 |
| 정합 확인 | 수단 0건. 불일치는 사람이 발견 |
| runbook 검증 | `Runbook.__post_init__`·`Catalog.__post_init__`: 비어 있지 않음, 되돌림 파라미터 ⊂ 조치 파라미터, `verify_signals` ⊂ `signals`, 엔드포인트 정의. 서비스 이름·신호 이름·파라미터 이름이 실재하는지, 그 파라미터가 해당 서비스·신호와 관련 있는지 검증 0건 |
| 의존 탐색 | 분석 코드의 정적 서비스 의존 그래프 0건. 경로는 trace 근거로만 입력, `lead_replay.py`는 경로 정보가 없어 진입 서비스 하나로 가정 |

## 측정 근거

원시 데이터와 재현 명령은 EXP-0104 (`docs/evidence/2026-12-11/ontology/`).

| 측정 | 결과 | 원시 |
| --- | --- | --- |
| 온톨로지 규모 | 클래스 22, 관계 10(+역방향 10), 속성 7, 개체 57, 데이터 파일 3개 16,635 B | `consistency.txt`, `microbench.txt` |
| 적재·검증 시간 | 중앙값 0.286~0.291 ms (3회 측정 각 200회), p95 0.317~0.340 ms | `microbench.txt` |
| 질의 비용 | 최단 호출 경로 4.6~4.9 µs, 상위 서비스 폐포 2.3~2.4 µs (중앙값) | `microbench.txt` |
| `evidence_class` 호출 | 온톨로지 도출 300~306 ns, 기존 사본 258~276 ns (+약 30~45 ns) | `microbench.txt` |
| 저장소 실제 데이터 정합 | 위반 0건 (compose 포트·호출·DB, 문서 포트 표, 큐 2, SSM 파라미터 8, 감지 신호 5, 증거 신호 4, runbook 5) | `consistency.txt` |
| runbook 변이 시험 | 결함 변이 24건 중 기존 적재 검증 5건(우연히 다른 불변식에 걸림), 온톨로지 18건 추가 검출, 양쪽 모두 놓침 1건. 무해 변이 12건 오탐 0 | `runbook-mutations.txt` |
| 재생 비회귀 | `lead_replay.py` 63개 장애 실행, 전후 지표 27개 전부 동일, 계획이 달라진 장애 0건 | `compare.txt` |
| 경로 절제(통합 안 함) | 경로 전체(진입 포함): 전후 동일. 진입 서비스 제외: 사람 개입 4 → 6, 자동 처리율 0.746 → 0.730, 계획이 달라진 장애 1건 | `compare-path.txt`, `compare-path-exclude-entry.txt` |

## 요구사항

- 메커니즘 수준 개념만 보유: 시나리오 ID·정답 라벨·장애 주입 스위치 이름 미포함 (R4). 정답 영역 참조 0건
- 규칙·순회 알고리즘으로 처리, LLM 호출 0건 (R5)
- 새 의존성·게이트 기술 0개 (R2, R13)
- 기존 판단 결과 불변: 같은 입력의 재생 결과 동일
- 저장소 실제 데이터와의 정합을 자동 검사 (compose·초기화 스크립트·문서·코드 열거형·runbook)
- 데이터 변경이 분석 이미지에 포함 (이미지는 `src`만 복사)

## 단계 검토

기준 단계표: `docs/guides/tech-adoption.md` 관계 탐색(L0 애플리케이션 BFS → L1 Recursive CTE → L2 Neo4j). 온톨로지 표현·추론은 단계표에 없어 같은 원리(하위부터 한계 측정)로 단계를 둠.

| 단계 | 기술 | 이 시나리오에서 충분 여부 | 판정과 상향 조건 |
| --- | --- | --- | --- |
| L0 하위 1: 현행 유지 (상수·문서·설정 분산) | 코드 상수 + 문서 표 | 불충분: 정합 확인 수단 0건, 반영 시점 불일치 1건 실제 존재 (위 표). runbook 정의 변이 24건 중 19건 미검출(5건만 우연히 검출) | 기각 |
| **L0 현재 선택**: 스키마·개체를 TOML로 선언, 파이썬 값 객체 + 불변식 검증 + BFS 순회 | 표준 라이브러리 `tomllib`, 자체 모델 약 440줄 | 충분: 개체 57개, 적재·검증 0.29 ms, 최단 경로 4.6~4.9 µs. 필요한 추론은 클래스 계층(`is_a`), 역관계, 이행 폐포뿐. 재생 비회귀 | **채택** |
| L0 동급 대체: 기존 `tomllib` 대신 YAML | PyYAML 의존 추가 | 의존 추가 대비 이득 0. 저장소 데이터(runbook, 장애 프로파일)가 이미 TOML | 기각 |
| L1 대체: RDF + SKOS/RDFS 그래프 | `rdflib` (트리플 저장, SPARQL 질의) | 표현력은 충분하나 필요 질의가 BFS 3종이라 이득 0. 신규 의존성 1개와 트리플 변환·IRI 관리 비용. SKOS는 시소러스 어휘용(`broader`·`narrower`)이라 domain·range가 있는 도메인 관계 표현에 부적합 | 보류. 상향 조건: 외부 온톨로지(예: OpenTelemetry·표준 어휘) 교환이나 SPARQL 질의 요구 발생 |
| L1 대체: Recursive CTE | PostgreSQL | 개체를 DB에 적재해야 분석 프로세스 단독 실행·단위 시험 불가. 57개 정적 그래프에 DB 왕복 불필요 | 보류. 상향 조건: 의존·변경 이력의 다단계 질의가 DB 안에서 필요(Phase 3 단계표 조건), 그래프 크기가 메모리 적재 비용 허용 초과(측정 시) |
| L2 상위 1: OWL 2 RL 추론 | `owlrl`(rdflib 위 전방 연쇄로 폐포 생성) | 불필요: 이행 폐포·역관계는 BFS로 구현·검증 완료. 추론 결과의 설명·감사 비용 추가 | 기각. 상향 조건: BFS로 표현 못 하는 규칙(예: 속성 연쇄, 제약 충돌 추론) 3개 이상 필요 |
| L2 상위 2: OWL 2 DL 추론기 | Owlready2 + HermiT/Pellet | 불필요: 추론기가 Java 실행 환경을 요구(공식 문서). 분석 이미지에 JVM 추가 | 기각 |
| L2 상위 3: 그래프 DB | Neo4j (게이트 기술 `neo4j`, accepted ADR 필요) | 불필요: 서버 프로세스·인벤토리 등재·ADR 필요, 개체 57개 | 기각. 상향 조건: 개체 수·질의 깊이가 BFS 적재 비용(측정 지표: 적재 중앙값, 경로 질의 p95) 초과 |
| 대체(보완): 런타임 관측 토폴로지 | OTel `servicegraph` connector, Tempo 서비스 그래프 | 런타임 호출을 관측으로 갱신하나 정적 의미(자원·파라미터·완화책)는 표현 못 함. 정적 선언과 실측의 정합은 정합 검사로 대체 | 보완 후보. 상향 조건: 정적 토폴로지의 노후화(compose 변경을 정합 검사가 못 잡는 경우)가 실제 관측될 때 |

## 기술 후보

| 후보 | 출처 | 비고 |
| --- | --- | --- |
| TOML + 파이썬 값 객체·BFS | Python 3.12 `tomllib`; 어휘는 W3C RDFS·OWL 2 (class, subClassOf, domain, range, inverseOf, functional, individual) | 채택 |
| rdflib + SKOS/RDFS | <https://rdflib.readthedocs.io/>, SKOS <https://www.w3.org/TR/skos-reference/>, RDFS <https://www.w3.org/TR/rdf-schema/> | 보류 |
| OWL 2 RL 추론 | `owlrl` <https://github.com/RDFLib/OWL-RL>: "simple forward chaining rules"로 폐포 확장 (<https://owl-rl.readthedocs.io/en/latest/owlrl.html>) | 기각 |
| OWL 2 DL 추론기 | Owlready2 <https://owlready2.readthedocs.io/en/latest/reasoning.html>: HermiT·Pellet은 Java 구현, JVM 필요 | 기각 |
| 그래프 DB | Neo4j (게이트 기술, `tools/guardrails/guardrails.py` `GATED_TECH`) | 기각 |
| 런타임 토폴로지 | <https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/connector/servicegraphconnector/README.md> | 보완 후보 |
| 근거 강도 원리 | USE 방법 <https://www.brendangregg.com/usemethod.html> (자원별 사용률·포화·오류) | 신호 계열 등급의 근거 (기존 규칙 유지) |
| OWL 2 어휘 근거 | <https://www.w3.org/TR/owl-primer>, 역관계 <https://www.w3.org/TR/owl2-syntax> | 용어 대응 |

## 선정 이유

- 필요한 질의는 서브클래스 판정, 정방향·역방향 관계 조회, 이행 폐포, 최단 경로. 전부 개체 57개 위의 BFS로 5 µs 이내(측정 4.6~4.9 µs) 응답. 추론기·트리플 저장소·DB가 줄이는 비용 0
- 가치는 순회가 아니라 선언의 단일 출처화와 정합 검사에 있음: 반영 시점 불일치 1건을 데이터에 코드 기준으로 기록, 변이 시험에서 결함 24건 중 18건을 추가 검출
- 의존성 추가 0개: `tomllib`·`importlib.resources` 표준 라이브러리. 데이터는 패키지 안(`ontology/data`)이라 `uv build` 휠에 포함 확인(`ontology/data/*.toml` 3개)
- 어휘를 OWL·RDFS에 맞춰 두어 상향(rdflib) 때 개체·관계 이름 변환이 기계적

## 도입 결과

### 구성

| 경로 | 내용 |
| --- | --- |
| `intelligence/src/incident_intelligence/ontology/data/{schema,observability,topology}.toml` | 클래스 22, 관계 10, 속성 7, 개체 57 |
| `ontology/domain/model.py` | 값 객체, 불변식 검증(`InvalidOntology`가 위반 전체 보고), `is_a`·`related`(역방향 이름)·`closure`·`shortest_path` |
| `ontology/domain/{standard,topology,evidence_ranking,runbook_consistency,structure,repository_facts}.py` | 표준 온톨로지 적재, 서비스 의존 질의, 근거 강도 도출, runbook 정합, 구조 규칙, 저장소 사실 값 객체 |
| `ontology/application/check_consistency.py`, `adapters/{toml_ontology,repository_files}.py`, `__main__.py` | 저장소 정합 검사와 CLI `python -m incident_intelligence.ontology` |
| 단위 시험 `intelligence/tests/test_ontology_*.py` | 114건 |

### 통합 2곳

| # | 위치 | 변경 | 효과 |
| --- | --- | --- | --- |
| 1 | `monitoring/domain/fault_correlation.py` | `SATURATION_SIGNALS`·`LATENCY_ERROR_TYPE` 상수 삭제, `evidence_class`가 `EVIDENCE_RANKING`(온톨로지 신호 계열 `evidence_class` 속성·오류 유형)으로 판정 | 수동 동기 사본 2개 제거. 신호 5종 × 오류 유형 9종 + 후보 없음 경우 전부 기존 값과 동일(시험 45건 + 5건). 재생 지표 27개 전후 동일, 계획이 달라진 장애 0건. 호출 +약 30~45 ns |
| 2 | `remediation/adapters/runbook_catalog.py`, `monitor_cli.py` | `runbook_claims`·`ontology_findings` 추가. `monitor_cli`는 기동 시 위반을 stderr 경고로 출력만 함(선택·실행 규칙 불변) | runbook 정의 변이 24건 중 18건을 추가 검출, 무해 변이 12건 오탐 0. 현재 저장소 runbook 5개 위반 0 |

### 통합하지 않은 탐색

- 경로 기반 후보 확장: `lead_replay.py`의 "진입 서비스 하나" 경로 가정을 온톨로지 최단 호출 경로로 교체한 절제 재생. 진입 서비스를 포함하면 구성원 서비스 집합이 모든 경로에서 진입 서비스를 공유해 결과 동일(전후). 진입 서비스를 제외하면 사람 개입 4 → 6으로 악화. 계획이 달라진 장애 1건에서 대표가 갈라져 기존 L3 VERIFIED 계획 1건이 L1 PAGED 계획 2건으로 바뀜. 통합 안 함, 근거는 EXP-0104

## 트레이드오프

| 항목 | 내용 |
| --- | --- |
| 이득 | 선언 단일 출처, 정합 자동 검사, runbook 정의 오류 정적 검출, 의존성 0 |
| 비용 | 온톨로지 값은 사람이 작성하는 사본. 정합 검사가 compose·초기화 스크립트·문서 포트 표·코드 열거형·runbook만 대조하며 그 밖의 값(`takes_effect`, 고장 양상 ↔ 신호 연결)은 작성 시점 코드·문서 해석에 의존 |
| 호출 비용 | `evidence_class` 호출 +약 30~45 ns(300~306 ns 대 258~276 ns). 재생 기준 무시 가능, 실시간 경로 영향 미측정 |
| 임포트 | `fault_correlation` 임포트 시 표준 온톨로지 적재(누적 약 16.4 ms, 1회 측정) |
| 결합 | `monitoring/domain`이 `ontology/domain`을 임포트(도메인 간 단방향, 순환 없음). 표준 온톨로지 파일 읽기는 도메인(`standard.py`, 정적 상수 성격), 임의 경로 읽기는 어댑터 |

## 남은 한계

- 개선 주장 없음: 재생은 전후 동일(비회귀)만 입증. 자동 처리율·MTTR 등 1차 지표 변화는 0
- runbook 검사는 기동 시 경고만(`monitor_cli`). 위반 시 기동 거부(strict)는 미적용. 판단: 사용자 승인 후 결정
- 호출 그래프·포트 정합은 `infra/compose.yaml`의 `*_BASE_URL` 환경 변수 형식에 의존. 형식이 바뀌면 검사가 위반으로 알림(빈 결과)
- 온톨로지 범위는 요청 경로 서비스 7개와 의존 대상. `mcp-catalog`, `intelligence-api`, 관측 스택 컨테이너 미포함
- 정합 검사는 단위 시험(`make test`에 포함)과 CLI로만 실행. 별도 `make` 대상 미추가
- 변이 시험의 놓친 1건(`raise-provider-timeout-chain`의 서비스를 `llm-gateway`로 변경)은 게이트웨이도 그 파라미터의 자원을 쓰므로 규칙상 정합. 결함인지 의미 판단 필요
- 문서(`infra/README.md`, target-system.md §9)의 반영 시점 불일치(4개 timeout은 5s 주기 재조회)는 코드 기준으로 정정. 온톨로지는 코드 기준 값을 보유
- 변경 순위(`change_tracking/domain/ranking.py`)·Investigation 검증(`validation.py`)에는 미통합. 두 곳은 trace 근거 기반이라 온톨로지 경로로 대체하면 동작이 달라지는 위험 존재, 재생 도구의 측정 범위 밖
- 용어 대응(OWL 어휘 ↔ 코드 이름)은 이 ADR 표에만 기록. `docs/guides/naming-reference.md` §12에도 반영

## 재현 조건

```bash
# 저장소 루트. DB·Docker·Ollama 불필요, experiments/runs/p*/ (git 제외 원시 데이터) 필요
bash docs/evidence/2026-12-11/ontology/reproduce.sh
# 정합 검사만
cd intelligence && uv run --locked python -m incident_intelligence.ontology
# 시험
cd intelligence && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q
```

## 결정 승인

- 상태: `accepted`(2026-12-11, 소유자의 온톨로지 고도화 지시에 따라 전환. 신규 의존성 0개, 게이트 기술 미해당)
- 승인 대상: 온톨로지 데이터 위치(`ontology/data`)와 `monitor_cli` 경고 방식, 통합 2곳
