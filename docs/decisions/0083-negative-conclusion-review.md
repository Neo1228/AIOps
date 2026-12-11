---
id: ADR-0083
title: 부정·보류 결론 재검토 - 근거 등급 분류, 실측 결과, 목표 정렬 점검
status: accepted
tech: []
date: 2026-12-12
phase: Phase 16
supersedes:
---

## 문제

- "불가", "불필요", "현재 수요 없음", "자격 증명 없음", "미도입" 결론이 ADR·STATUS·tech-adoption에 누적. 일부는 측정 없이 구조·가정만으로 기록
- 근거 등급 구분 없이 후속 결정의 전제로 반복 인용되면, 틀린 전제가 확정 사실처럼 전파
- 최근 작업이 장애 실험·백업·자원 조정에 쏠려 PROJECT.md 해결 과제 A~E와 평가 지표 대비 구현 격차의 가시화 부재

## 기존 방식

- 결론별 근거(측정·구조·가정) 미표기. 반증 조건 미기록
- 기술 게이트 표(`docs/guides/tech-adoption.md`)는 ADR-0016 시점(2026-12-01) 상태 유지: Redis·Tempo·Loki 도입(ADR-0045~0053) 이후에도 일부 행이 "게이트·미도입" 표기

## 측정 근거

원시 데이터: `docs/evidence/2026-12-12/negative-review/`. 재현 명령과 조건은 EXP-0109. 아래 판정 기호: **확정**(재측정에서 결론 유지), **번복**(결론 또는 인용 수치가 틀림), **재측정 필요**(측정은 했으나 결론을 바꾸기엔 부족), **미측정**(이번에도 측정 불가·미실시).

### 결론 목록

근거 등급: 측정(M), 구조(S: 코드·문서·설계 논증), 가정(A).

| # | 출처 | 기존 결론 | 등급 | 반증 조건 | EXP-0109 판정 |
| --- | --- | --- | --- | --- | --- |
| 1 | ADR-0075 | 독립 매체 사본·별도 키 보관·복구는 외장 디스크 등 대상 없이 불가 | A | APFS 디스크 이미지 2개(암호문 매체, 암호화 키 매체)와 restic으로 사본·복원 절차 실행 | **번복(절차)**: 두 번째 age 수신자 재암호화, restic 사본, 키 매체 분리 연결, 복원 table 950·행 3,471 일치. 물리 독립성은 미측정(같은 물리 디스크) |
| 2 | ADR-0075 | 호스트 백업(Time Machine 등)에 의존, 미측정 | A | `tmutil destinationinfo` | **번복(전제)**: 백업 대상 0개 구성. 호스트 사본 0건이므로 현재 백업 디렉터리가 호스트 디스크 단일 복사본 |
| 3 | ADR-0075 | age 키 단일 호스트 보관, 분실 시 복구 불가 | S | 두 번째 수신자 키로 복호화 | **확정(위험)·개선 경로 실증**: 두 번째 키로 복호화 성공, 두 번째 키로 기존 암호문 복호화 실패(음성 대조) |
| 4 | ADR-0044·0079 | Bedrock KB는 자격 증명이 없어 실호출·측정 보류 | A | 환경 변수·`~/.aws` 점검, 대체 후보를 같은 평가 집합에서 측정 | **부분 번복**: 자격 증명 0건 확인(`bedrock-agent-runtime` 엔드포인트는 403 응답, 도달 가능). Retrieve 에뮬레이터 부재(Floci 목록, Moto `bedrock-agent-runtime` 서비스 문서 404(미구현), `bedrock-agent`도 KB 연관 API 다수 미구현). 관리형 KB 자체는 **미측정**. 같은 질문(순위 품질)은 pgvector·Qdrant·OpenSearch로 측정 완료 |
| 5 | ADR-0079 | Floci 기본 저장 모드 `memory`, 재시작 시 상태 소실 추정 | S | 재시작·SIGKILL 시험 | **확정·번복(영향)**: memory 모드 재시작 뒤 SSM 4→10 복귀·큐 20→0건. hybrid는 쓰기 직후 SIGKILL 3/3 소실, persistent·wal은 3/3 보존. 현재 Compose 환경 변수에 `FLOCI_STORAGE_MODE` 미설정(`docker exec aiops-floci-1 env`) |
| 6 | ADR-0079 | 큐 교체(PG outbox·Redis Streams)는 현재 수요(0.117 msg/s)에서 불필요 | M | 수요 증가 또는 독립 소비자 2개 이상 | **확정**: 144,000건 측정 결과 유지, 재측정 0건 |
| 7 | ADR-0017·0018·0019, tech-adoption | Elasticsearch BM25 문서 질의 Recall@10 0.817(전문 이하) | M(수치 오인용) | `experiments/tools/es_measure.py`가 `size: 50` 결과 전체로 `recall_at_k` 계산 | **번복(수치)**: 0.817은 Recall@50. 같은 BM25로 재측정한 Recall@10은 0.722(Recall@50 0.817 일치). 결론(교체 근거 없음)은 강화 |
| 8 | ADR-0017 | pgvector는 문서 질의 Recall@10 +0.006으로 교체 근거 0건 | M | 다른 임베딩 모델, 동점 처리 고정 | **확정, 단 동점 민감**: OpenAI 임베딩 0.827 vs 전문 0.830. 동점 순서만 바꿔도 0.760↔0.827 |
| 9 | ADR-0019 | 짧은 질의 RRF(전문+pgvector) @10 +0.065 | M(임베딩 1종·신뢰구간 없음) | 임베딩 모델 교체 | **재측정 필요**: OpenAI 임베딩 + 같은 RRF는 +0.008(0.769 vs 0.761). 전문+BM25+벡터 3-way 0.835(+0.074) 단일 실행, 신뢰구간 미산출 |
| 10 | ADR-0016·tech-adoption | Milvus는 수십만 문서 규모 한계 전까지 불필요 | A | pgvector HNSW 규모 시험 | 부분 측정: EXP-0109 벡터 규모 절 참조(768차원 난수 벡터, 구조 있는 실제 임베딩과 다름 가능). Milvus 자체는 **미측정** |
| 11 | ADR-0016 | Neo4j는 Recursive CTE로 표현 못하는 질의 요구가 없어 불필요 | S | 규모·깊이별 CTE 지연 | **확정**: 노드 300,000·간선 900,000·깊이 6에서 CTE p95 2.28 ms, 메모리 BFS p95 0.30 ms, 결과 일치 100%. 현재 온톨로지는 57 개체. Neo4j 자체는 **미측정** |
| 12 | ADR-0016 | Toxiproxy·Chaos Mesh는 네트워크 수준 장애 요구 시 도입, 미시도 | S | 같은 장애를 하위 수단으로 재현 | **재측정 필요(대안 실증)**: `docker pause`·`tc netem` 사이드카·네트워크 분리로 지연·정지·단절 재현 가능. Toxiproxy 고유 가치는 대역폭 제한·연결 리셋·바이트 한도. usage-service↔PostgreSQL 실경로 적용은 R6에 따라 미실시 |
| 13 | ADR-0016 | k6는 자체 생성기 한계 전까지 불필요(알림 2,000건/s 유지) | M(다른 경로) | 채팅 경로 형태의 HTTP 생성 한계 | **확정(경계 실측)**: 단일 프로세스 httpx 열린 루프는 300 RPS까지 발사 지연 p95 0.7 ms, 600 RPS부터 열화(p95 10.8 ms), 1,000 RPS에서 p95 4,095 ms. 채팅 경로 수요 1~3 RPS |
| 14 | ADR-0016 | Temporal은 강제 종료 후 재개(lease)가 성공해 불필요, 장기 타이머 미측정 | M+S | 승인 대기 타이머 요구 | **미측정**: 이번 시험 0건. 승인 대기 정책(EXP-0031)의 타이머는 코드 상수 기반 |
| 15 | ADR-0016·0027 | LangGraph·Multi-Agent는 운영 판단 LLM 0건이라 불필요 | S | 분기·재개 코드 복잡도 | **미측정** |
| 16 | ADR-0016 | Langfuse·DeepEval은 자체 JSONL 평가기로 충분 | S | 수동 비교 시간 증가 | **미측정** |
| 17 | ADR-0016 | Testcontainers는 Compose 간섭 0건이라 불필요 | S | CI 도입 또는 통합 시험 간섭 | **미측정**(CI 없음 확인: `.github/workflows` 부재) |
| 18 | tech-adoption 표 | Redis·Trace 저장소 행이 "게이트·미도입·L0"로 표기 | M(표 정합) | ADR-0045·0046·0051 accepted | **번복(표 정합)**: Redis·Tempo는 채택 완료. 표 행 갱신 |
| 19 | docs/guides/evaluation.md | RCA Top-1·MRR 미측정 | S | 후보 순위 출력 형식 | **재측정 필요**(실행 항목 P17-04) |

## 요구사항

- 근거 없는 "불가"·"불필요"를 "미측정"으로 정정하고, 측정 가능한 것은 일회용 환경에서 측정
- 번복된 수치(ES Recall@10)와 표 정합 갱신
- 지금 채택할 기술 0건. 채택이 필요한 후속 항목은 별도 ADR(`proposed`, `## 단계 검토` 포함)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 이 ADR의 기술 채택 0건. 검색 L1(PostgreSQL FTS)+L3(pgvector, ADR-0019), 관계 탐색 L0(BFS)·L1(CTE), 장애 주입 L0·L1, 부하 L0, 백업 호스트 bind mount |
| 하위·대체: 검색 | OpenSearch BM25(L2)는 같은 코퍼스에서 FTS 미만(Recall@10 0.722 대 0.830). Qdrant는 pgvector와 동급(0.820 대 0.827). 상향 근거 0건 |
| 하위·대체: 관계 탐색 | CTE(L1)가 300,000 노드·깊이 6에서 p95 2.28 ms. Neo4j(L2) 상향 근거 0건 |
| 하위·대체: 장애 주입 | `docker pause`·`tc netem` 사이드카가 Toxiproxy(L2)의 지연·정지·단절을 대체. 대역폭 제한·연결 리셋은 Toxiproxy만 측정. 상향 조건: 해당 형태의 장애를 시험 항목으로 확정 |
| 하위·대체: 부하 | 자체 생성기(L0)가 600 RPS까지 유지. k6(L1) 상향 근거 0건 |
| 하위·대체: 백업 | 호스트 bind mount(현재) 위에 두 번째 수신자와 별도 키 매체(디스크 이미지)로 절차 실증. 물리 독립 매체(외장·NAS)와 객체 저장소는 매체 부재로 미측정. 상향 조건: 독립 매체 확보 |

## 기술 후보

| 후보 | 비고 |
| --- | --- |
| 기존 구조 개선 | Floci `persistent` 저장 모드, 백업 다중 수신자(`age -r` 2개), ES 수치 정정, 검색 동점 처리 고정과 신뢰구간 |
| OpenSearch·Qdrant·pgvector | 측정 완료, 도입 근거 0건 |
| Toxiproxy | 보류, 대안 실증 완료 |
| 새 게이트 기술 | 해당 없음, 도입 0건 |

## 선정 이유

- 근거 등급이 낮은 결론(가정·구조)을 먼저 실측 대상으로 선정. 일회용 컨테이너(메모리 한도 768m 이하)로 영속 서비스 추가 0건
- 번복된 결론 2건(ES 수치, Floci 영향)과 전제 1건(Time Machine)은 후속 결정에 직접 영향
- 새 기술 채택 0건. 결론이 유지된 항목도 반증 조건과 경계값을 함께 기록

## 도입 결과

- 변경 0건(운영 구성·서비스 코드). 문서 변경: ADR-0083, EXP-0109, `docs/guides/tech-adoption.md` 표 행 10개 갱신(Tempo·Loki·pgvector 채택 표기, BM25·Hybrid·Milvus·CTE·Neo4j·장애 주입·k6 측정 반영, ES 수치 정정), ROADMAP에 Phase 17 항목 추가
- 측정 도구 8개 추가(`experiments/tools/negative_review_*`), 일회용 컨테이너 전부 제거

## 트레이드오프

- 합성·일회용 환경 측정이라 운영 스택 값과 상이 가능: 검색은 EXP-0023과 같은 코퍼스, 그래프·벡터 규모는 합성 데이터, 네트워크 장애는 일회용 PostgreSQL
- 실행 1회 측정이 다수(신뢰구간 미산출). 결론을 바꿀 가능성이 있는 항목은 "재측정 필요"로 표기

## 남은 한계

- 물리 독립 매체·객체 저장소 사본, Bedrock KB 실호출, Milvus·Neo4j·Temporal·LangGraph·Langfuse·DeepEval·Testcontainers 자체는 미측정
- Floci 저장 모드 변경과 네트워크 장애 주입 메커니즘은 Compose·서비스 변경이 필요해 이 ADR 범위 밖(ROADMAP Phase 17)
- 검색 비교는 임베딩 모델 1종(OpenAI `text-embedding-3-small`), 코퍼스 680건, 정답 정의 EXP-0023과 동일

## 재현 조건

```bash
bash experiments/tools/negative_review_floci_restart.sh docs/evidence/2026-12-12/negative-review
bash experiments/tools/negative_review_floci_tight_kill.sh docs/evidence/2026-12-12/negative-review "hybrid persistent wal"
bash experiments/tools/negative_review_second_medium.sh docs/evidence/2026-12-12/negative-review
```

검색·그래프·부하·네트워크·벡터 규모 명령과 일회용 컨테이너 기동 명령은 EXP-0109 `## 재현 명령`.
