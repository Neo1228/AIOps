---
id: ADR-0017
title: 검색 기술 교체 보류 — Recall@10 측정 결과와 순위 개선 우선
status: accepted
tech: []
date: 2026-12-02
phase: P16
supersedes:
---

## 문제

PROJECT.md 검색 지표(Recall@10 ≥ 95%)가 측정된 적이 없고, ADR-0016 초안의 분류 Recall·검색 Recall 혼동. PostgreSQL 전문 검색을 pgvector 또는 Elasticsearch로 교체 근거를 측정으로 판정.

## 기존 방식

- PostgreSQL `tsvector`(simple) + `ts_rank_cd` 양방향 기하 평균, Top-1 유사 Incident 조회 (a4 반복 판정용).
- Top-10 조회와 평가셋이 없어 Recall@10 미측정.

## 측정 근거

| 방식 | Recall@1 | Recall@10 | Recall@50 |
| --- | --- | --- | --- |
| PostgreSQL 전문 검색 | 0.747 | 0.813 | 0.887 |
| pgvector + nomic-embed-text(768) | 0.735 | 0.819 | 0.860 |
| 혼합(상위 10 합집합) | 0.747 | 0.813 | — |

- 코퍼스: 실행 111회, Incident 680건(문서 680, 빈 문서 14). 정답 = 다른 실행 중 같은 `scenario_id`.
- 후보가 있는 질의 607건 기준: 전문 0.911(@10)·0.993(@50), 임베딩 0.918(@10).
- 이론 상한 0.941: 이전 같은 시나리오 Incident가 없는 첫 발생 59건은 어떤 방식으로도 불가능.
- 원시 결과·재현: EXP-0023.

## 조사 근거

- Elasticsearch Labs, "Improving information retrieval: Hybrid retrieval" — BM25·kNN 점수 결합(RRF·가중 합)이 단일 방식보다 나은 경우가 많고, 두 단계(후보 수집 → 재정렬) 구조가 일반적. <https://www.elastic.co/search-labs/blog/improving-information-retrieval-elastic-stack-hybrid>
- "The Fusion Tax: A Diagnostic Analysis of When Hybrid Retrieval Hurts" — 하이브리드 결합이 항상 이득이 아니며 데이터·구성에 따라 악화 가능. <https://arxiv.org/html/2610.30612v1>
- "From BM25 to Corrective RAG" — BM25 단독이 강한 기준선이고, 하이브리드 + 신경 재정렬 2단계가 단일 단계보다 우수(Recall@5 0.816). <https://arxiv.org/html/2604.01733>
- OpenAI Cookbook, "Search reranking with cross-encoders" — 생체부호화 검색 후 교차부호화 재정렬이 정확도를 올리는 표준 2단계. <https://developers.openai.com/cookbook/examples/search_reranking_with_cross-encoders>
- Microsoft Research, "Large Language Models Can Provide Accurate and Interpretable Incident Triage"(ISSRE'24) — 과거 Incident 임베딩 검색(Faiss)으로 유사 사례를 회수하는 AIOps 구조. <https://www.microsoft.com/en-us/research/wp-content/uploads/2024/08/ISSRE24_LLM4triage.pdf>
- "Mining Root Cause Knowledge from Cloud Service Incident Investigations for AIOps" — 과거 조사 문서 검색·회수를 RCA 입력으로 사용. <https://arxiv.org/html/2204.11598v1>

조사와 측정의 정합: 우리 측정에서도 하이브리드 합집합은 이득 0건(융합 손실 사례), 상위 50 후보 회수는 99.3% → 2단계(후보 → 재정렬) 구조가 다음 단계. 재정렬 모델은 로컬 교차부호화(예: FlashRank/ONNX)로 LLM 호출 0건 유지.

## 요구사항

- 목표 95% 달성 전까지 검색 기술 교체 확정 금지.
- 교체는 동일 코퍼스·정답 정의에서 Recall@10 개선 측정 시에만.
- 평가셋의 정답 정의와 후보 부재 질의 처리를 결과에 함께 기록.

## 단계 검토

| 단계 | 후보 (현재·하위·대체) | 검토 시나리오 | 판단 |
| --- | --- | --- | --- |
| 현재 | PostgreSQL 전문 검색(Top-k 확장) | 2026-12-02 측정 | 유지 |
| 대체 후보 | pgvector + 임베딩 | 같은 코퍼스 Recall@10 비교 | +0.006, @50 역전 → 교체 근거 0건 |
| 대체 후보 | Elasticsearch BM25·한국어 분석기 | 순위 개선 여부 | 순위 병목 확인 후 비교 후보. 미측정 |

## 기술 후보

| 후보 | 게이트 | 남은 조건 |
| --- | --- | --- |
| pgvector | `pgvector` | 순위 개선(재정렬) 후에도 미달이고 임베딩이 상위 10에 기여할 때 |
| Elasticsearch | `elasticsearch` | 전문 검색 재정렬·분석기 개선 비교에서 유의미한 향상 |
| Milvus | `milvus` | 대규모(수십만 문서) 코퍼스에서 지연·메모리 한계 |

## 선정 이유

- 임베딩 검색이 Recall@10 사실상 동일(+4건/680), @50은 더 낮은 수준. 컨테이너·모델·인덱스 비용을 정당화할 품질 개선 0건.
- 정답이 상위 50에 99.3% 존재하므로 병목은 저장소가 아니라 상위 10 선정(순위). 재정렬·점수 개선 선행.
- 평가셋 상한 0.941 때문에 95% 목표는 현재 코퍼스·정답 정의에서 구조적으로 불가능. 평가 정의(후보 부재 질의 제외 여부, 정답 단위)를 먼저 고정해야 교체 판단 유효.

## 도입 결과

- 변경 0건. pgvector·Elasticsearch 미도입. 측정 도구와 Top-k 조회 코드만 추가(`find_similar`, 임베딩 클라이언트, recall 도구) — 평가용이며 운영 경로는 기존 전문 검색 유지.
- 임시 pgvector 컨테이너는 측정 후 제거.

## 트레이드오프

- 재정렬을 코드로 구현하면 새 의존성 0건으로 개선 가능하지만, 특징 설계·조정 비용.
- Elasticsearch는 한국어 분석기·BM25 이점이 있으나 컨테이너·메모리·운영 비용이 크고, 현재 코퍼스는 로그 기반 영문 위주라 이점 미측정.
- 평가셋을 키우면 상한이 올라가지만 실행 111회 재수집 비용.

## 남은 한계

- 정답 = 같은 `scenario_id` 가정. 같은 시나리오 내 다른 세부 조건을 모두 정답 처리.
- 첫 발생 질의(59건) 처리를 제외한 보정 지표를 함께 쓰지만, 운영에서는 첫 발생 항상 존재.
- 순위 개선(재정렬)은 아직 구현·측정 전. Elasticsearch·pgvector 비교도 재정렬 후 재측정 필요.

## 재현 조건

- EXP-0023 재현 명령: 111회 실행 적재(ingest·classify a4) → `experiments/tools/retrieval_recall.py --matcher fulltext|vector --k 10|50`.
- 코퍼스·결과는 git 제외(`retrieval_eval2` 스키마, `experiments/runs/retrieval-recall/`).
