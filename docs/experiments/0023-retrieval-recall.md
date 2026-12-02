# EXP-0023: Incident 검색 Recall@10 측정 — 순위 병목, 저장소 교체 근거 0건

- 날짜: 2026-12-02
- Phase / 작업: 기술 게이트 재평가 후속 (ADR-0016·0017)
- 코드 버전: `feat/retrieval-recall`
- 관련 ADR: ADR-0013, ADR-0016, ADR-0017. 새 의존성 0건(측정용 pgvector 컨테이너는 저장소 밖)

## 질문

- PostgreSQL 전문 검색의 Incident Recall@10은 PROJECT.md 목표(95%)를 충족하는가
- pgvector 임베딩 검색으로 교체하면 Recall@10이 오르는가
- 미달이면 원인은 저장소(검색 방식)인가, 순위(상위 k 선정)인가

## 조건

| 항목 | 값 |
| --- | --- |
| 코퍼스 | trace·로그·정답이 있는 실행 111회의 관측을 `retrieval_eval2` 스키마에 적재 후 a4 분류 |
| 규모 | Incident 680건(문서 680, 그중 빈 문서 14), 질의 = 같은 680건 |
| 정답 정의 | 질의 Incident와 **다른 실행**이면서 실행 정답 `scenario_id`가 같은 Incident. 운영의 "같은 장애 유형" 가정 |
| 미래 차단 | 질의 Incident `resolved_at` 이전에 종료된 문서만 |
| 같은 실행 제외 | 질의 run의 Incident는 후보에서 제외 |
| 전문 검색 | PostgreSQL `tsvector`(simple) + `ts_rank_cd` 양방향 기하 평균(기존 a4 matcher) |
| 임베딩 검색 | `nomic-embed-text`(768차원, Ollama) + pgvector 코사인 거리. pgvector/pgvector:pg16 임시 컨테이너(5435) |
| 도구 | `experiments/tools/retrieval_recall.py` (fulltext·vector·hybrid) |

## 결과

| 방식 | Recall@1 | Recall@10 | Recall@50 |
| --- | --- | --- | --- |
| 전문 검색(tsvector) | 0.747 | 0.813 | 0.887 |
| 임베딩(pgvector, nomic-embed-text) | 0.735 | 0.819 | 0.860 |
| 혼합(전문+임베딩 상위 10 합집합) | 0.747 | 0.813 | — |

| 보정 지표 | 값 | 산식 |
| --- | --- | --- |
| 정답 후보가 존재하는 질의 | 607 / 666 (91.4%) | 59건은 이전 같은 시나리오 Incident 0건(첫 발생) |
| 이론 상한 Recall@10 | 0.941 | 후보 없는 질의는 불가능 |
| 전문 Recall@10 (후보 있는 질의 기준) | 0.911 | 553 / 607 |
| 임베딩 Recall@10 (같은 기준) | 0.918 | 557 / 607 |
| 전문 Recall@50 (같은 기준) | 0.993 | 603 / 607 |

- 시나리오별 미검색(전문@10): S03 55, S10 32, S01 15, S02 14, S06 11.
- 질의당 평균 소요: 전문 약 50 ms, 임베딩 질의 1회 + 벡터 검색 약 20 s/680건(전체 측정 시간 기준).

## 해석

- **목표 미달**: 전문 검색 Recall@10 0.813(후보 기준 0.911)로 95% 미달. 이전 ADR 초안의 "Recall 0.987"은 분류 지표이며 검색 지표와 별개.
- **저장소 교체 근거 0건**: 임베딩 검색은 @10에서 +4건(0.813 → 0.819), @50에서는 더 낮은 수준(0.887 → 0.860). pgvector 도입으로 품질 개선 0건.
- **병목은 순위**: 후보가 있는 질의에서 정답은 상위 50에 99.3% 존재하지만 상위 10에는 91.1%만 존재. 상위 k 절단이 손실 지점.
- **평가 설계 발견**: 같은 시나리오 이전 Incident가 없는 첫 발생 59건(8.9%)은 후보가 없어 어떤 방식으로도 불가능, 상한 0.941. 목표 95%는 이 코퍼스·정답 정의에서는 구조적으로 불가능.

## 한계와 위협 요인

- 정답 = 같은 `scenario_id`. 같은 시나리오 안의 서로 다른 세부 조건(S03 점유 수, S10 무관 변경)을 모두 정답으로 보는 가정.
- 문서 = 실행 로그 기반 a4 Incident 문서. 실제 운영 문서 구성과 차이 가능.
- 첫 발생 59건은 후보 부재로 제외해야 정확한 순위 성능 비교 가능(위 보정 지표 병기).
- 임베딩 모델 1종(nomic-embed-text), 질의·문서 앞부분 3,092자 제한(전체 문서 최대 길이).
- 성능(질의 지연)은 단일 프로세스·로컬 기준. 인덱스(HNSW) 생성 없이 순차 거리 계산.

## 원시 데이터

- 코퍼스: intelligence DB `retrieval_eval2` 스키마 (111회 실행, Incident 680·문서 680), 파생 데이터·git 제외
- 측정 결과: `experiments/runs/retrieval-recall/retrieval_eval2*.json` (질의별 top 목록·정답 여부), git 제외
- 임베딩: Ollama `nomic-embed-text`, pgvector 임시 컨테이너 `pgvector-eval`(5435), 측정 후 제거

## 재현 명령

```bash
# 1) 코퍼스 적재 (111회 실행)
docker exec aiops-intelligence-db-1 psql -U intelligence -d intelligence -c 'create schema if not exists retrieval_eval2;'
export INTELLIGENCE_DATABASE_URL="postgresql://intelligence:intelligence@localhost:5433/intelligence?options=-c%20search_path%3Dretrieval_eval2"
uv run --project intelligence python -m incident_intelligence migrate
uv run --project intelligence python -m incident_intelligence ingest --runs-dir experiments/runs --run-id <실행 111개>
uv run --project intelligence python -m incident_intelligence classify --method a4

# 2) 전문 검색 측정
uv run --project intelligence python experiments/tools/retrieval_recall.py \
  --schema retrieval_eval2 --matcher fulltext --k 10

# 3) 임베딩 측정 (pgvector 컨테이너·nomic-embed-text 필요)
uv run --project intelligence python experiments/tools/retrieval_recall.py \
  --schema "retrieval_eval2,public" --dsn postgresql://intelligence:intelligence@localhost:5435/intelligence \
  --matcher vector --k 10
```
