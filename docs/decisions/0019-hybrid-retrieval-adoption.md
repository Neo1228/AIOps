---
id: ADR-0019
title: Incident 검색 하이브리드 도입 — pgvector 임베딩 + RRF (짧은 질의 개선 측정)
status: accepted
tech: [pgvector]
date: 2026-12-02
phase: P16
supersedes:
---

## 문제

검색 소비 CLI(`search`)가 생겼고, 실제 검색은 짧은 자유 텍스트 질의. 문서 대 문서(EXP-0023~0026)에서는 RRF 이득이 +0.021로 작았지만, 짧은 질의에서는 상이 가능. 짧은 질의에서 임베딩·RRF가 FTS보다 유의미하게 나은지 측정하고, 이득 확인 시 pgvector 도입.

## 기존 방식

- PostgreSQL 전문 검색 Top-k (a4 문서). 짧은 질의 Recall@10 미측정.
- pgvector·임베딩은 측정 도구에만 있고 운영 경로 미연결.

## 측정 근거

질의 = 각 Incident 문서의 첫 줄 200자(짧은 검색어 모사), 666 질의, k=10.

| 방식 | Recall@1 | Recall@10 |
| --- | --- | --- |
| 전문 검색 | 0.485 | 0.761 |
| 임베딩(pgvector) | 0.477 | 0.764 |
| RRF(전문+임베딩) | 0.425 | **0.826** |

- RRF는 전문 대비 @10 +0.065(43건). 문서 대 문서(+0.021)보다 이득이 더 큰 편.
- @1은 RRF가 낮은 수준(0.485 → 0.425). 상위 10 회수 목적에 맞춰 사용.
- 후보 있는 질의 기준·상한은 EXP-0023과 동일(627/666, 상한 0.941).
- CLI 지연(680건): 전문 0.30~0.34초, 하이브리드 0.32~0.43초(질의 임베딩 포함).
- 원시: EXP-0028, `experiments/runs/retrieval-recall/*_short.json`.

## 요구사항

- 짧은 질의에서 FTS 대비 개선이 측정될 때만 임베딩 인프라 도입(R13).
- 임베딩 모델·DB 장애 시 전문 검색으로 자동 대체.
- 저장 이미지·마이그레이션·임베딩 채우기 절차 문서화.

## 단계 검토

| 단계 | 후보 (현재·하위·대체) | 검토 시나리오 | 판단 |
| --- | --- | --- | --- |
| 하위 | PostgreSQL 전문 검색만 | 짧은 질의 666건 | @10 0.761 |
| 현재(채택) | 전문 + pgvector 임베딩 + RRF | 같은 질의 | @10 0.826, 지연 0.32~0.43초 |
| 대체 후보 | Elasticsearch BM25·한국어 분석기 | 문서 질의 비교(EXP-0024) | @10 0.817, 전문 이하 → 미채택 |
| 대체 후보 | 임베딩 파인튜닝·교차부호화 | 대칭·비대칭 과제 | 미측정, 다음 단계 |

## 기술 후보

| 후보 | 게이트 | 채택 조건 |
| --- | --- | --- |
| pgvector | `pgvector` | 짧은 질의 RRF 개선 +0.065 확인 → 채택 |
| nomic-embed-text(768) | 미해당(로컬 모델) | 임베딩 인덱싱·질의 지연 허용 |
| Elasticsearch | `elasticsearch` | 코호트·분석기 비교에서 RRF 초과 |
| 임베딩 파인튜닝 | 미해당 | 라벨 확대·학습 분리 후 RRF 초과 |

## 선정 이유

- 짧은 질의에서 +0.065 개선은 문서 대 문서(+0.021)보다 크고, CLI 지연 증가가 0.1초 이내.
- 기존 PostgreSQL에 확장만 추가하는 방식(pgvector)이라 새 저장소·운영 서비스 불필요.
- 실패 시 전문 검색으로 대체하는 경로를 코드에 넣어 모델·DB 장애가 검색 중단 차단.

## 도입 결과

- `infra/compose.yaml` intelligence-db 이미지: `postgres:17` → `pgvector/pgvector:pg17`.
- 마이그레이션 V0014: `vector` 확장, `incident_document.embedding vector(768)`, HNSW 코사인 인덱스.
- CLI: `embed-documents`(임베딩 채우기), `search --matcher hybrid`(전문+임베딩 RRF, 실패 시 전문 대체). 기본은 `fulltext`.
- 전제: 임베딩은 Ollama `nomic-embed-text`, `AIOPS_EMBEDDING_URL`(기본 11435). a4 문서가 적재된 스키마를 `search_path`로 지정(확장은 public, 타입·연산자는 `public.` 한정).

## 트레이드오프

- 임베딩 색인·질의에 Ollama 의존. 장애 시 전문 검색으로 성능 저하(0.826 → 0.761).
- pgvector 이미지로 DB 이미지 교체. 기존 데이터 호환(같은 PG17)이나, 이미지 교체 전 V0014 실패.
- HNSW 인덱스 메모리 증가. 현재 680건은 미미하나 문서 수 증가 시 모니터링 필요.

## 남은 한계

- RRF@10 0.826으로 목표 95% 미달. 첫 발생 39건은 불가능(상한 0.941).
- 짧은 질의 정의(문서 첫 줄 200자)는 실제 검색어 분포의 근사. 사용 로그 0건.
- 임베딩 모델 1종·768차원. 파인튜닝·교차부호화는 미측정.
- Elasticsearch 비교는 문서 질의 기준. 짧은 질의에서 ES 비교는 미측정.

## 도입 후 측정 (2026-12-02, EXP-0030)

- 10,000 Incident(실제 문서 복제)에서 전문 검색 p50 2,135 ms·p95 4,032 ms, HNSW p50 5.1 ms·p95 15.0 ms, 인덱스 39.1MB·생성 2.2초.
- 독립 난수 10,000건에서 HNSW Recall@10 1.000(ef_search=40), 지연 p50 16.4 ms.
- 복제 코퍼스의 Recall 0.219는 중복 ID 아티팩트로 근사 품질 지표와 별개.
- 결론: ef_search=40 유지, 10만 건 이상에서 재측정.
- 10k CLI 실측: fulltext 0.67~1.04초(중앙 0.77), vector 0.31~0.65초(중앙 0.46), hybrid 0.72~2.80초(중앙 1.06). **hybrid = 전문 top-50 비용 포함**.
- 권장: 대화형 대규모 검색 = `--matcher vector`(짧은 질의 품질 0.764), 정확도 우선 = hybrid(0.826), 소규모 = 기본 fulltext. 기본값은 호환성 위해 fulltext 유지.

## 재현 조건

- EXP-0023·0028 재현 명령. 코퍼스 `retrieval_eval2`, 결과 `experiments/runs/retrieval-recall/`(git 제외).
- 임베딩: `make llm-up`, `ollama pull nomic-embed-text`, `intelligence embed-documents`.
- 하이브리드 검색: `search --text ... --k 10 --matcher hybrid`.
