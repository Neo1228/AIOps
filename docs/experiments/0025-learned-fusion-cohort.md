# EXP-0025: 도메인 적응 순위 학습과 평가 코호트 의존성

- 날짜: 2026-12-02
- Phase / 작업: 검색 순위 후속 (ADR-0018)
- 관련 ADR: ADR-0017·0018
- 측정 의존성: flashrank(측정 실행만), pgvector 임시 컨테이너(측정 후 제거)

## 질문

- 도메인 특징(전문·임베딩 순위·점수·어휘 겹침·RRF)을 학습한 순위가 RRF보다 나은가
- Recall@10 지표가 평가 코호트(과거 이력 밀도)에 따라 어떻게 달라지는가
- Elasticsearch BM25가 전문 검색을 대체할 근거가 있는가

## 조건

| 항목 | 값 |
| --- | --- |
| 코퍼스 | 실행 111회, Incident 680건(빈 문서 14 제외 666 질의) |
| 후보 | 전문 상위 50 ∪ 임베딩 상위 50 (기준: 질의 `resolved_at` 이전, 같은 실행 제외) |
| 특징 | `fts_rank`, `vec_rank`, `fts_score`, `vec_score`, 어휘 Jaccard, RRF 점수 |
| 학습 | 로지스틱 회귀(표준화, 400회, L2 1e-3), 실행 단위 해시 분할 train 70% / eval 30% |
| 비교 | 전문 순위, RRF, 학습 순위 / Elasticsearch 8.15 BM25(단일 노드, 표준 분석기) |
| 정답 | 같은 `scenario_id`의 다른 실행 Incident, 후보 없는 질의는 상한 계산에서 분리 |

## 결과

| 코호트 | 방식 | 질의 | Recall@10 | 후보 있는 질의 | Recall@10(후보 기준) |
| --- | --- | --- | --- | --- | --- |
| train | 전문 | 467 | 0.801 | 413 | 0.906 |
| train | RRF | 467 | 0.824 | 413 | 0.932 |
| train | 학습 | 467 | 0.809 | 413 | 0.915 |
| eval | 전문 | 192 | 0.932 | 190 | 0.942 |
| eval | RRF | 192 | **0.953** | 190 | **0.963** |
| eval | 학습 | 192 | **0.953** | 190 | **0.963** |
| 전체 | 전문 | 666 | 0.830 | 627 | 0.882 |
| 전체 | RRF | 666 | 0.851 | 627 | 0.904 |
| 전체 | Elasticsearch BM25 | 666 | 0.817 | 627 | 0.868 |

- 학습 가중치: RRF +1.62, fts_rank −1.58, fts_score −1.36, overlap −0.98, vec_score −0.49, vec_rank −0.14. 사실상 RRF와 전문 순위의 재조합.
- 학습 순위는 RRF와 eval에서 동일(0.953), train에서는 낮음(0.809 vs 0.824) → 특징 추가 이득 0건.

## 해석

- **도메인 적응 이득 0건**: 학습 순위는 RRF 대비 미달. 라벨 680건으로는 RRF 이상의 신호 학습 0건.
- **코호트 의존성**: 같은 방식(RRF)이 eval 0.953, train 0.824, 전체 0.851. eval 실행군은 과거 같은 시나리오 이력이 많고 train은 첫 발생 비중이 높아 차이 발생. Recall@10은 "운영 중 이력이 얼마나 쌓였는가"에 따라 달라지므로 단일 수치로 목표 달성을 판정하면 왜곡.
- **Elasticsearch 교체 근거 0건**: BM25(표준 분석기)는 전문 검색보다 @10 0.817 vs 0.830, @1 0.620 vs 0.763. 엔진이 아니라 순위·도메인 문제.
- **인프라 도입 판정**: 세 가지 엔진(PostgreSQL 전문·pgvector·Elasticsearch)과 학습 순위 모두 전체 95% 미달. 인프라 교체가 해법이 아니며, 현재 시스템의 검색 사용처(Top-1 반복 판정)에는 RRF·벡터 불필요.

## 한계와 위협 요인

- 정답 = 같은 시나리오 가정. 해시 분할이라 시간 코호트가 아니며, 후보 존재율 차이가 지표를 지배.
- 학습 특징 6개, 표본 467 질의. 교차검증·정규화 민감도 미측정.
- Elasticsearch는 표준 분석기 1종. 한국어 분석기·동의어는 미측정(로그가 영문 위주).
- RRF k=60·후보 50 고정, 민감도 미측정.
- 임베딩은 nomic-embed-text 1종, 문서 절단 512 토큰.

## 다음 방향

1. 검색 소비 기능(운영 CLI/API `search`)을 먼저 만들고 실제 사용 과업에서 RRF 이득을 측정 — 소비처 없는 인프라 도입 금지.
2. 평가를 코호트로 분리(첫 발생·이력 밀도 구간)해 목표를 조건부로 정의.
3. 코호트별 95% 미달이 지속되면 Elasticsearch 한국어 분석기·도메인 파인튜닝 재검토.

## 원시 데이터

- `experiments/runs/retrieval-recall/`: `fts666.json`, `vector666.json`, `hybrid666.json`(RRF), `rerank_flashrank.json`, `es666.json`, `fusion_records.json` (질의별 후보·특징·정답 여부), git 제외
- 도구: `experiments/tools/retrieval_recall.py`, `rerank_measure.py`, `es_measure.py`, `learned_fusion_measure.py`, `learned_fusion_train.py`

## 재현 명령

```bash
# 후보·특징 생성 (pgvector 컨테이너 5435, Ollama nomic-embed-text)
uv run --project intelligence python experiments/tools/learned_fusion_measure.py
# 학습·평가 (실행 단위 분할)
uv run --project intelligence python experiments/tools/learned_fusion_train.py
# Elasticsearch 측정
python3 experiments/tools/es_measure.py
```
