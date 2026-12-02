# EXP-0024: 외부 조사 기반 검색 개선 시도 — 하이브리드 융합과 교차부호화 재정렬

- 날짜: 2026-12-02
- Phase / 작업: 검색 Recall@10 후속 (ADR-0017·0018)
- 관련 ADR: ADR-0016·0017·0018
- 평가 의존성: flashrank(측정 실행만, 저장소 의존성 추가 0건)

## 질문

- 외부 조사가 권하는 2단계(후보 → 재정렬)·하이브리드 융합이 우리 코퍼스에서 Recall@10을 올리는가
- 올리지 못하면 원인은 무엇이고 다음 방향은 무엇인가

## 외부 조사 요약

| 출처 | 내용 | 우리 적용 |
| --- | --- | --- |
| Elasticsearch Labs, Hybrid retrieval | BM25·kNN 점수 결합, 후보 수집 → 재정렬 2단계 | RRF 융합·FlashRank 재정렬 시도 |
| The Fusion Tax (arXiv 2610.30612) | 하이브리드 결합이 데이터·구성에 따라 악화 | 융합 손실 가능성 확인 대상 |
| From BM25 to Corrective RAG (arXiv 2604.01733) | BM25 단독 강한 기준선, 하이브리드 + 신경 재정렬이 우수 | BM25 계열(tsvector) 기준선 유지 |
| OpenAI Cookbook, cross-encoder reranking | 생체부호화 후보를 교차부호화로 재정렬 | FlashRank TinyBERT 적용 |
| Microsoft ISSRE'24 incident triage | 과거 Incident 임베딩 검색(Faiss) | 임베딩 검색 기준선(EXP-0023) |

## 조건

| 항목 | 값 |
| --- | --- |
| 코퍼스 | EXP-0023과 동일: 실행 111회, Incident 680건(빈 문서 14 제외 666 질의) |
| 정답 | 같은 `scenario_id`의 다른 실행 Incident, 질의 `resolved_at` 이전 |
| 기준선 | PostgreSQL 전문 검색 Top-10 (0.813) |
| 융합 | RRF(k=60), 전문·임베딩 각 상위 50 후보 |
| 재정렬 | FlashRank `ms-marco-TinyBERT-L-2-v2` (ONNX, 3.26MB), 전문 상위 50 후보를 재정렬 |
| 임베딩 | nomic-embed-text 768차원, pgvector 코사인 (EXP-0023과 동일) |

## 결과

공통 모집단 = 빈 문서 14건을 제외한 666 질의. (질의별 원시: `experiments/runs/retrieval-recall/{fts666,vector666,hybrid666,rerank_flashrank,es666}.json`)

| 방식 | Recall@1 | Recall@10 | 맞힌 질의/666 |
| --- | --- | --- | --- |
| 전문 검색 (기준선) | 0.763 | 0.830 | 553 |
| 임베딩 (pgvector) | 0.751 | 0.836 | 557 |
| RRF 융합 (전문+임베딩) | 0.749 | **0.851** | 567 |
| FlashRank 재정렬 (전문 상위 50) | 0.677 | 0.752 | 501 |
| Elasticsearch BM25 | 0.620 | 0.817 | 544 |

| 보정 (정답 후보가 있는 질의 627건) | 값 |
| --- | --- |
| 후보 존재 비율 = 이론 상한 | 0.941 (627/666) |
| 전문 @10 | 0.882 (553/627) |
| 임베딩 @10 | 0.888 (557/627) |
| RRF @10 | 0.904 (567/627) |
| FlashRank @10 | 0.799 (501/627) |
| Elasticsearch @10 | 0.868 (544/627) |

- RRF는 전문 대비 @10 +0.021(14건), @1 −0.014. 목표 95%에는 미달.
- FlashRank 재정렬은 전문보다 @10 −0.078(52건 손실, 같은 666 질의).
- Elasticsearch BM25는 전문보다 @10 −0.013(9건), @1 −0.143. 엔진 교체로 미해결.

## 해석

- **융합은 소폭 개선**: RRF가 상위 10 회수를 0.830 → 0.851로 상승. 외부 조사의 "하이브리드가 도움"과 방향은 일치하나 폭이 작고 목표 미달.
- **일반 교차부호화 재정렬은 악화**(0.830 → 0.752): 원인은 과제 형태 차이. 교차부호화 재정렬은 짧은 질의 → 문서(비대칭)에 맞춰 학습됐고, 우리 과제는 긴 Incident 문서 → 문서(대칭) 유사도. 질의 길이·어휘 분포가 달라 재정렬 점수가 순위 교란. "Fusion Tax"의 사례와 같은 결론.
- **병목 재확인**: 후보 회수는 충분(상위 50 99.3%)하고 상위 10 선정이 문제. 해법은 범용 재정렬기가 아니라 도메인 적응(대칭 과제용 학습).

## 한계와 위협 요인

- 재정렬 모델 1종(TinyBERT L-2), 문서 절단(512 토큰). 더 큰 모델·도메인 파인튜닝은 미측정.
- Elasticsearch는 기본 표준 분석기·BM25 단일 설정만 측정(한국어 분석기·동의어 미적용).
- RRF 상수 k=60 고정, 후보 50 고정. 민감도 미측정.
- 정답 = 같은 시나리오 가정, 후보 없는 39건(627/666 기준) 제외 상한 0.941.
- 측정 1회. 학습/평가 분리 없이 전체 코퍼스에서 비교(융합·재정렬 파라미터 조정 없음 → 과적합 위험 낮지만 튜닝 여지도 미탐색).

## 다음 방향

1. 도메인 적응 대칭 순위: 같은 실행 쌍을 학습 데이터로 두고 선형 융합(특징: 전문 점수·임베딩 점수·RRF·어휘 겹침·시간 근접) 학습 → 실행 단위 train/eval 분리로 평가.
2. 교차부호화를 쓰려면 Incident 쌍으로 파인튜닝, 또는 대칭 과제용 모델(문장 유사도) 사용.
3. 위 개선 후에도 95% 미달이면 Elasticsearch BM25·한국어 분석기 비교, 그다음 pgvector 인덱스(HNSW) 성능.

## 원시 데이터

- 코퍼스: intelligence DB `retrieval_eval2` (111회 실행, git 제외)
- 측정: `experiments/runs/retrieval-recall/retrieval_eval2.json`(전문·RRF), `rerank_flashrank.json`(재정렬 질의별), git 제외
- 도구: `experiments/tools/retrieval_recall.py`, `experiments/tools/rerank_measure.py`

## 재현 명령

```bash
# 기준선·RRF (코퍼스는 EXP-0023 재현 명령으로 생성)
uv run --project intelligence python experiments/tools/retrieval_recall.py \
  --schema retrieval_eval2 --matcher fulltext --k 10
uv run --project intelligence python experiments/tools/retrieval_recall.py \
  --schema "retrieval_eval2,public" --dsn postgresql://intelligence:intelligence@localhost:5435/intelligence \
  --matcher hybrid --k 10

# 교차부호화 재정렬 (저장소 의존성 추가 없이 실행)
uv run --project intelligence --with flashrank --with "psycopg[binary]" \
  python experiments/tools/rerank_measure.py
```
