# EXP-0109: 부정·보류 결론 재검토 - 일회용 환경 실측과 목표 대비 격차

- 날짜: 2026-12-12 (측정 실행은 호스트 시각 기준 2026-12-11 밤)
- Phase / 작업: Phase 16 후속 / 부정·보류 결론 점검
- 코드 버전: 커밋 전 작업 트리 (`experiments/tools/negative_review_*` 추가)
- 관련 ADR: ADR-0083, ADR-0016·0017·0018·0019·0044·0075·0079

## 질문

- 기존 "불가·불필요·미도입" 결론 중 실측으로 뒤집히는 항목이 있는가
- 근거 등급(측정·구조·가정)별로 어떤 결론이 가정에 머물렀는가
- 최근 작업이 PROJECT.md 해결 과제 A~E와 1차 지표에서 어디가 비어 있는가

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | macOS arm64 호스트, Colima VM(vz, 10 CPU, 약 13 GiB), Docker 일회용 컨테이너 전부 메모리 한도 768 MiB 이하, 측정 뒤 제거 |
| 운영 스택 | 읽기 전용 사용만(기본 백업 디렉터리 읽기, `.env` 키로 임베딩 API 호출). 장애 주입·재시작 0건 |
| 검색 코퍼스 | EXP-0023 코퍼스 680건(비어 있지 않은 질의 666, 후보 있는 질의 627), 정답 = 다른 실행·같은 `scenario_id`·질의보다 먼저 종료 (`experiments/runs/retrieval-recall/es_docs.json`) |
| 임베딩 | OpenAI `text-embedding-3-small`(1,536차원). 이전 측정 `nomic-embed-text`와 다름(호스트 Ollama 꺼짐) |
| 이미지 | `pgvector/pgvector:pg17`, `opensearchproject/opensearch:2.19.1`(힙 256m), `qdrant/qdrant:v1.14.1`, `floci/floci:2.5.0-compat`, `ghcr.io/shopify/toxiproxy:2.12.0`, `restic/restic:0.18.0`, `aiops-postgres-backup:latest`(age 1.4.0) |
| 반복 | 대부분 1회(검색·그래프·부하·네트워크·규모). Floci 동점 SIGKILL 3회씩. 신뢰구간 미산출 |

## 결과

### 1. 검색 엔진 비교 (같은 코퍼스·같은 정답 정의, 단일 실행)

원시: `docs/evidence/2026-12-12/negative-review/retrieval/summary.json`(엔진·질의 방식별 Recall@1·10·50, MRR, 지연), `first-rank-per-query.json.gz`, 로그 `retrieval.log`.

| 엔진 | 문서 질의 R@1 | R@10 | R@50 | 짧은 질의 R@1 | R@10 | R@50 | 지연 p50/p95(문서, ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| PostgreSQL FTS (현재 matcher SQL) | 0.763 | 0.830 | 0.905 | 0.485 | 0.761 | 0.842 | 69.9 / 235.9 |
| pg_trgm `similarity` | 0.652 | 0.763 | 0.889 | 0.294 | 0.575 | 0.854 | 27.1 / 60.2 |
| pgvector 정확 | 0.737 | 0.827 | 0.911 | 0.389 | 0.772 | 0.910 | 4.8 / 12.8 |
| pgvector HNSW (ef 40) | 0.737 | 0.827 | 0.911 | 0.389 | 0.772 | 0.910 | 4.3 / 11.1 |
| Qdrant 코사인 | 0.689 | 0.820 | 0.907 | 0.395 | 0.775 | 0.910 | 3.2 / 6.7 |
| OpenSearch BM25 (표준 분석기) | 0.620 | 0.722 | 0.817 | 0.467 | 0.647 | 0.865 | 4.4 / 10.2 |
| RRF(FTS+pgvector) | 0.776 | 0.844 | 0.923 | 0.425 | 0.769 | 0.910 | - |
| RRF(FTS+BM25+pgvector) | 0.718 | 0.841 | 0.931 | 0.440 | 0.835 | 0.910 | - |

| 발견 | 값 | 원시 |
| --- | --- | --- |
| Elasticsearch "0.817"은 Recall@50 | `es_measure.py`가 `size:50` 결과 전체의 `any()`로 `recall_at_k` 계산(코드 35·46·51행). 같은 BM25 재측정 R@10 0.722, R@50 0.817 | `retrieval/summary.json`, `experiments/tools/es_measure.py` |
| 벡터 동점 처리 민감도 | 최상위 거리 동점 477/666. `ORDER BY dist, id` R@10 0.760, `dist, id DESC` 0.827, 운영 matcher의 `dist, resolved_at DESC, id` 0.827 | `tie-break-probe.txt`, `retrieval-tiebreak-id-asc/summary.json`(첫 실행: pgvector 0.760) |
| 짧은 질의 RRF 이득 축소 | FTS 0.761, RRF(FTS+pgvector) 0.769(+0.008). ADR-0019는 nomic 임베딩으로 +0.065 | `retrieval/summary.json` |
| 3-way RRF | 짧은 질의 0.835(+0.074), 단일 실행 | `retrieval/summary.json` |
| 이론 상한 | 후보 있는 질의 627/666 = 0.941 | 동일 |

### 2. Floci 저장 모드 (일회용 컨테이너, 운영 `floci` 미접촉)

원시: `floci-restart.tsv`, `floci-tight-kill.tsv`. 초기화 훅은 운영과 동일 스크립트 마운트.

| 모드 | 쓰기 후(파라미터 4, 큐 20건) → 정상 재시작 | 쓰기 후 즉시 SIGKILL(3회) |
| --- | --- | --- |
| `memory`(현재 운영 기본) | 파라미터 10 복귀, 이력 1, 큐 0건. SIGKILL 뒤에도 동일 | 미해당(정상 재시작에서 이미 소실) |
| `hybrid` | 4·20건 보존 | **3/3 소실**(파라미터 10, 큐 0건), 쓰기 6초 뒤 SIGKILL은 보존 |
| `persistent` | 보존 | 3/3 보존 |
| `wal` | 보존 | 3/3 보존 |

- 운영 `aiops-floci-1` 환경에 `FLOCI_STORAGE_MODE` 미설정(`docker exec aiops-floci-1 env`), `FLOCI_STORAGE_PERSISTENT_PATH`만 설정. 데이터 볼륨 마운트 0개(compose `volumes`는 init 스크립트만)
- 영향: Floci 재시작 시 SSM 런타임 변경값(장애 주입 `config.parameter` 포함)과 큐 적체 소실. 초기 큐·파라미터는 훅이 재생성

### 3. 두 번째 매체와 별도 키 보관 (원시: `second-medium.log`, `second-medium-table-counts.tsv`)

| 단계 | 결과 |
| --- | --- |
| 매체 | APFS 디스크 이미지 2개: A(300 MB, 암호문), B(20 MB, AES-256 암호화, 키 전용). 호스트 SSD와 같은 물리 디스크(독립 아님) |
| 키 | 새 age 키쌍 생성, 개인 키는 B에만. 최신 intelligence-db·postgres 백업을 기존 키로 복호화해 새 수신자 전용으로 재암호화(0.96 s) |
| restic | 암호문 사본 4.966 MiB 저장소 init 3.7 s·backup 1.4 s·`check --read-data` 1.4 s(오류 없음)·restore 1.2 s, sha256 일치 |
| 분리·재연결 | 두 이미지 분리 후 새 마운트 지점에 재연결 1.6 s, 틀린 암호 연결 거부, 파일 sha256 일치 |
| 복원 | 매체 A + 매체 B 키만으로 일회용 PostgreSQL 복원 5.9 s: table 950·행 3,471, 기본 경로·기본 키 복원(6.1 s)과 table별 행 수 일치 |
| 음성 대조 | 매체 B 키로 기존 키 암호문 복호화 `no identity matched any of the recipients` |
| 호스트 백업 | `tmutil destinationinfo`: `No destinations configured`, 로컬 스냅샷 0개(`timemachine-state.txt`) |
| 관측된 한계 | 디스크 이미지 마운트 지점을 컨테이너에 직접 bind하면 `Not a directory`(Colima virtiofs). 호스트에서 일반 디렉터리로 복사 후 사용 |
| iCloud | `~/Library/Mobile Documents` 존재(쓰기 시험 미실시: 외부 클라우드에 사용자 데이터 업로드는 승인 사안) |

### 4. 관계 탐색 규모 (합성 무작위 방향 그래프, 노드당 간선 3, 시작 노드 100개, 원시 `graph-scale.json`)

| 노드 | 간선 | 깊이 | 도달 중앙값 | BFS p95(ms) | 재귀 CTE p95(ms) | 결과 일치 |
| --- | --- | --- | --- | --- | --- | --- |
| 57 | 171 | 6 | 52 | 0.013 | 0.83 | 예 |
| 10,000 | 30,000 | 6 | 1,009 | 0.439 | 3.36 | 예 |
| 100,000 | 300,000 | 6 | 1,085 | 0.335 | 2.11 | 예 |
| 300,000 | 900,000 | 6 | 1,090 | 0.299 | 2.28 | 예 |

- BFS 적재(300,000 노드) 388 ms. 현재 온톨로지 개체 57개(ADR-0078). Neo4j는 미측정

### 5. 네트워크 장애 재현 수단 (일회용 PostgreSQL, 클라이언트 psycopg, 원시 `network-fault.json`)

| 수단 | 클라이언트 관측 |
| --- | --- |
| 프록시 경유 무독성 | 질의 p50 0.37 ms(직접 0.43 ms) |
| Toxiproxy latency 100±20 ms | 연결 0.274 s, 질의 p50 104.4 ms |
| Toxiproxy bandwidth 8 KB/s | 200 KB 응답 1건 25.2 s |
| Toxiproxy reset_peer | 연결 단계 `OperationalError` 0.31 s |
| Toxiproxy limit_data 200 B | 연결 단계 `OperationalError` 0.009 s |
| Toxiproxy timeout(블랙홀) | 연결 `ConnectionTimeout` 3.0 s(연결 상한) |
| Toxiproxy slow_close | 질의 영향 0건(60/60) |
| `docker pause` | 기존 연결 10 s 무응답, 신규 연결 `ConnectionTimeout` 3.0 s |
| `docker network disconnect` | 신규 연결 `OperationalError` 0.14 s |
| `tc netem` 사이드카(지연 100 ms, 손실 5 %) | 적용 성공, 질의 p50 102 ms(손실 효과는 60회 표본에서 미관측) |

- 연결 중 질의 단계의 `reset_peer`·`limit_data`는 연결 성립 전 단계에서 걸려 중간 끊김 형태는 미측정

### 6. 부하 생성기 발사 한계 (최소 HTTP 서버 대상, 10초, 원시 `loadgen-ceiling.json`)

| 목표 RPS | 기록 | 오류 | 발사 지연 p50 / p95 / 최대(ms) | 응답 지연 p95(ms) |
| --- | --- | --- | --- | --- |
| 50 | 500 | 0 | 1.1 / 2.2 / 4.3 | 2.1 |
| 300 | 3,000 | 0 | 0.6 / 0.7 / 7.4 | 2.0 |
| 600 | 6,000 | 0 | 0.3 / 10.8 / 39.8 | 377.5 |
| 1,000 | 10,000 | 0 | 435 / 4,095 / 5,235 | 11,994 |
| 1,500 | 15,000 | 5,262 | 4,247 / 24,381 / 29,351 | 46,551 |
| 2,000 | 20,000 | 3,581 | 446 / 11,653 / 17,676 | 51,454 |

- 대상 서버가 단일 asyncio 프로세스(같은 호스트)라 열화 지점은 생성기·서버 공유 값. 생성기 단독 한계로 해석 불가. 이전 실행의 응답 길이 불일치 결함(`Content-Length`)을 수정한 재실행값만 기재

### 7. pgvector HNSW 규모 (768차원 난수 벡터, 메모리 768m, 원시 `vector-scale.log`)

| 벡터 수 | ef_search | 색인 생성 | 색인 크기 | 질의 p50/p95(ms) | Recall@10(정확 검색 대비) |
| --- | --- | --- | --- | --- | --- |
| 10,000 | 40 | 33.2 s | 39.1 MB | 6.4 / 28.8 | 0.98 |
| 10,000 | 100 | 33.2 s | 39.1 MB | 13.5 / 50.6 | 1.00 |

- 50,000건 이상은 5분 상한(`timeout 280`, 종료 코드 124) 안에서 미완료. 결과 미기재(미측정). 100,000건은 미시도

### 8. 그 밖의 확인

| 항목 | 결과 | 원시 |
| --- | --- | --- |
| Bedrock 자격 증명 | 환경 변수 `AWS_*` 0개, `~/.aws` 부재, `bedrock-agent-runtime.us-east-1` 엔드포인트 HTTP 403(도달 가능·미인증) | 이 절(명령은 재현 명령) |
| 로컬 에뮬레이터 | Floci 서비스 목록 Retrieve 부재(ADR-0079). Moto: `bedrock-agent-runtime` 서비스 문서 404(미구현), `bedrock-agent`는 KB 연관 API 다수 미구현 표시 | 외부 문서 조회 |
| CI | `.github/workflows` 부재 | 저장소 |
| 임베딩 경로 | `intelligence/src/.../ollama_embedding.py` 외 임베딩 어댑터 0개. Ollama 꺼짐 상태의 `search --matcher hybrid` 실제 동작은 미실행 | 코드 |

## 근거 등급과 판정 요약

판정 표는 ADR-0083 `## 측정 근거`. 번복·재측정 필요 항목:

| 구분 | 항목 |
| --- | --- |
| 번복 | (1) 독립 매체 사본·키 분리 "불가" → 절차는 실행 가능, 물리 독립성만 미해결 (2) Time Machine 의존 전제 → 대상 0개 (3) Elasticsearch Recall@10 0.817 → Recall@50 수치. R@10 0.722 (4) Floci 재시작 소실 "추정" → 실측 확정, 영향 범위 확인 (5) tech-adoption 표의 Redis·Trace 행 미갱신 |
| 재측정 필요 | 짧은 질의 RRF 이득(+0.065 → +0.008, 임베딩 모델 의존), 벡터 검색 동점 처리와 신뢰구간, Toxiproxy 고유 장애 형태의 실서비스 영향, RCA Top-1·MRR |
| 미측정 | 관리형 Bedrock KB, 물리 독립 매체·객체 저장소, Milvus, Neo4j, Temporal, LangGraph, Langfuse, DeepEval, Testcontainers, HNSW 50,000건 이상 |

## 목표 대비 격차 (PROJECT.md A~E, 1차 지표)

방향 쏠림 근거(원시: `adr-classification.txt`, 분류는 작성자 판단): ADR 0001~0080 중 대상 시스템 기능 36건(45%), 관측·인프라·백업·자원 25건(31%), 분석 시스템 12건(15%), UI·에이전트 도구 6건(8%). ADR 0041~0060은 20건 중 인프라 15건, 분석 시스템 1건. 평가 정답이 있는 시나리오는 14개 중 5개(S01·S02·S03·S06·S10, 정답 파일 183개).

| 과제·지표 | 구현·측정 | 격차 | 근거 |
| --- | --- | --- | --- |
| A 근본 원인 분석 | S03·S06 동일 증상 분리, 반복 판정, Phase 2 | S04·S05·S07·S08 0건. RCA Top-1·MRR 미측정 | `docs/guides/evaluation.md` 243행, `evaluation/scenarios` 14개 정의 파일 |
| B 변경 사항 추적 | 설정 변경(S10), runbook 정의 변경 | S09 코드 결함 배포 0건. 변경 후보 Top-k는 S10 한정 | EXP-0009·0018 |
| C 운영 경험 축적 | 지식·온톨로지(ADR-0078), 검색 Recall@10 0.83 | 목표 95% 미달(상한 0.941), 임베딩 모델 교체 시 결과 변동 | EXP-0023·0109 |
| D 장애 재현·검증 | 조치 뒤 자동 확인(L3 VERIFIED), 분석 측 주입기 | 가설→통제 실험→대안 가설 비교 기능 구현 증거 미확인(ROADMAP "선택 기능") | `docs/ROADMAP.md` 이후 Phase |
| E 대량 알림 | 알림 폭증 2,000건/s, 그룹화 | S11·S12(동시 장애) 평가 정답 0건 | EXP-0011 |
| S13 근거 유실·판단 보류 | Coverage 지표 존재 | 시나리오 0건 | `evaluation/scenarios` |
| 1차 지표(자동 처리율·MTTD·MTTR·사람 개입) | KPI CLI, 재생 569건 | 실주입 시험은 5개 시나리오 한정 | ADR-0060, EXP-0095 |

## 제안: 다음 Phase 항목과 완료 조건

`docs/ROADMAP.md` Phase 17에 등재. 기술 채택 0건(채택 시 별도 `proposed` ADR).

| ID | 항목 | 완료 조건 |
| --- | --- | --- |
| P17-01 | Floci 저장 모드 `persistent` 적용과 재시작 보존 확인 | 재시작·SIGKILL 시험에서 SSM 변경값·큐 메시지 보존 3/3, 초기화 훅 재실행에도 변경값 유지 |
| P17-02 | 백업 다중 수신자·키 보관 매체 절차 | 기본 실행에서 수신자 2개로 암호화, 키 매체만으로 복원 table·행 일치(이번 시험과 같은 방식), 물리 독립 매체 연결 시 같은 시험 재실행 결과 기록 |
| P17-03 | RCA Top-1·MRR 지표와 후보 순위 출력 | 기존 정답 183개 재생에서 시나리오별 Top-1·MRR 보고, 평가기 단위 시험 |
| P17-04 | 미구현 시나리오 확장(S04·S05·S07·S08·S09 중 2개 이상) | 주입 메커니즘 이름 기준, reset·TTL, 시나리오당 3회 이상 실행, 오분류·보류 비율 보고 |
| P17-05 | 가설 재현 검증 최소 기능(D) | S03·S06 쌍에서 가설 주입→대안 가설 비교→판정이 사람 개입 없이 실행, 기록 첨부 |
| P17-06 | 검색 재평가 | 동점 처리 고정, 부트스트랩 신뢰구간 병기, 임베딩 클라이언트의 OpenAI 경로 또는 Ollama 의존 명시, 짧은 질의 RRF 이득 재판정 |
| P17-07 | 네트워크 수준 주입 수단 결정 | `tc netem` 사이드카와 Toxiproxy를 같은 서비스 경로(usage-service↔PostgreSQL)에서 비교 후 ADR(`proposed`, 단계 검토 포함), 메커니즘 이름 `network.*` |
| P17-08 | 운영 문서 정합 | tech-adoption 표·ROADMAP 게이트 표의 채택 상태 일치(Redis·Tempo·Loki) |

## 한계와 미확인 사항

- 검색: 임베딩 모델 1종, 실행 1회, 신뢰구간 미산출. OpenSearch는 표준 분석기·BM25 기본값만(한국어 분석기·동의어 미적용)
- 규모 시험의 벡터·그래프는 합성 데이터. 50,000건 이상 HNSW 미완료
- 매체 시험은 같은 물리 디스크. Time Machine·원격·외장 독립성은 미측정. 암호 이미지 암호는 임시 파일(사람 보관 모사)
- 네트워크 시험은 일회용 PostgreSQL 대상. 질의 중 끊김·부분 응답 형태와 실서비스 영향 미측정
- Floci 시험은 `floci:2.5.0-compat` 한정. 운영 환경 변경은 이번에 미실시(운영 값 `memory` 유지)
- 부하 생성기 시험은 서버와 클라이언트가 같은 호스트의 단일 프로세스
- 자격 증명이 없어 Bedrock Retrieve 실호출·KB 품질 미측정

## 원시 데이터

- 저장 위치: `docs/evidence/2026-12-12/negative-review/` (합계 약 100 KB 이하): `retrieval/`(`summary.json`, `first-rank-per-query.json.gz`), `retrieval-tiebreak-id-asc/`(첫 실행, 동점 `id` 오름차순), `retrieval.log`, `tie-break-probe.txt`, `floci-restart.tsv`, `floci-tight-kill.tsv`, `second-medium.log`, `second-medium-table-counts.tsv`, `graph-scale.json`·`.log`, `network-fault.json`·`.log`, `loadgen-ceiling.json`·`.log`, `vector-scale.log`, `vector-scale.failed-first-run.log`, `timemachine-state.txt`, `adr-classification.txt`
- 입력(저장소 제외): `experiments/runs/retrieval-recall/es_docs.json`(680건), `evaluation/ground-truth/*.json`(183건), 임베딩 캐시 `experiments/runs/negative-review/emb-*.json`
- `vector-scale.failed-first-run.log`: `Decimal` 직렬화 오류로 첫 실행 실패 기록(도구 수정 후 재실행)

## 재현 명령

```bash
# 일회용 컨테이너 (측정 뒤 docker rm -f)
docker run -d --rm --name nrv-pg --memory 512m -e POSTGRES_PASSWORD=nrv -p 127.0.0.1:15439:5432 pgvector/pgvector:pg17
docker run -d --name nrv-os --memory 768m -e discovery.type=single-node -e DISABLE_SECURITY_PLUGIN=true \
  -e DISABLE_INSTALL_DEMO_CONFIG=true -e OPENSEARCH_JAVA_OPTS="-Xms256m -Xmx256m -XX:ReservedCodeCacheSize=64m" \
  -p 127.0.0.1:19200:9200 opensearchproject/opensearch:2.19.1
docker run -d --rm --name nrv-qd --memory 512m -p 127.0.0.1:16333:6333 qdrant/qdrant:v1.14.1
OUT=docs/evidence/2026-12-12/negative-review
uv run --project intelligence python experiments/tools/negative_review_retrieval.py --out $OUT/retrieval
uv run --project intelligence python experiments/tools/negative_review_tie_probe.py
uv run --project intelligence python experiments/tools/negative_review_graph_scale.py --out $OUT
uv run --project intelligence python experiments/tools/negative_review_network_fault.py --out $OUT
uv run --project experiments python experiments/tools/negative_review_loadgen_ceiling.py --out $OUT
bash experiments/tools/negative_review_floci_restart.sh $OUT
bash experiments/tools/negative_review_floci_tight_kill.sh $OUT "hybrid persistent wal"
bash experiments/tools/negative_review_second_medium.sh $OUT
docker run -d --name nrv-pgv --memory 768m -e POSTGRES_PASSWORD=nrv -p 127.0.0.1:15441:5432 pgvector/pgvector:pg17 \
  -c shared_buffers=128MB -c max_wal_size=1GB -c synchronous_commit=off
uv run --project intelligence python experiments/tools/negative_review_vector_scale.py --out $OUT --sizes 10000 50000
tmutil destinationinfo
docker exec aiops-floci-1 env | grep FLOCI
```

임베딩은 저장소 외 `.env`의 `LLM_PROVIDER_OPENAI_API_KEY`로 `text-embedding-3-small` 호출(680건+666건, 캐시 `experiments/runs/negative-review/`). 컨테이너 포트·이름은 도구 상수와 일치해야 함.
