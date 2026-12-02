# EXP-0028: 짧은 질의 검색 — 하이브리드(RRF) 이득과 pgvector 도입

- 날짜: 2026-12-02
- Phase / 작업: 검색 후속 (ADR-0019)
- 관련 ADR: ADR-0017·0018·0019
- 도입: pgvector 이미지, V0014, `embed-documents`, `search --matcher hybrid`

## 질문

- 짧은 자유 텍스트 질의(검색 CLI 사용 형태)에서 임베딩·RRF가 전문 검색보다 나은가
- 이득이 있으면 지연 비용은 얼마이고, pgvector 도입이 정당한가

## 조건

| 항목 | 값 |
| --- | --- |
| 코퍼스 | 실행 111회, Incident 680건(문서 680). a4 분류 |
| 질의 | 각 문서의 첫 줄 200자(짧은 검색어 모사), 666 질의(빈 문서 제외) |
| 정답 | 같은 `scenario_id`의 다른 실행 Incident, 질의 이전 종료 |
| 방식 | 전문(tsvector), 임베딩(nomic-embed-text 768 + pgvector 코사인), RRF(k=60, 각 상위 50) |
| 지연 | CLI `search --k 10`, 5회, 프로세스 기동 포함 |
| 환경 | macOS arm64, intelligence-db(pgvector/pgvector:pg17), Ollama 11435 |

## 결과

| 방식 | Recall@1 | Recall@10 | 맞힌 질의/666 |
| --- | --- | --- | --- |
| 전문 검색 | 0.485 | 0.761 | 507 |
| 임베딩 | 0.477 | 0.764 | 509 |
| RRF | 0.425 | **0.826** | 550 |

| CLI 지연 | 범위 | 중앙값 |
| --- | --- | --- |
| 전문 | 0.30~0.34 s | 0.33 s |
| 하이브리드 | 0.32~0.43 s | 0.33 s |

- RRF는 전문 대비 @10 +0.065(43건), @1 −0.060. 상위 10 회수 목적에 적합.
- 문서 대 문서(EXP-0024: +0.021)보다 짧은 질의에서 이득이 더 큰 편.
- 상한 0.941(후보 있는 질의 627/666)은 동일. RRF 0.826은 후보 기준 0.877.

## 해석

- 짧은 질의에서 어휘 불일치가 커져 전문 검색이 약해지고, 임베딩이 후보 보완. RRF가 두 신호를 합쳐 최고.
- 질의 임베딩 1회 추가 비용이 지연 영향 미미(0.1초 이내). 680건 규모.
- RRF@1 하락은 운영 검색이 "상위 10 후보 제시"이므로 허용. Top-1 자동 판정 미사용.

## 결정

- pgvector + 임베딩 + RRF를 검색 CLI 옵션(`--matcher hybrid`)으로 도입. 기본은 전문 검색, 실패 시 자동 대체.
- ADR-0019 accepted, 게이트 기술 `pgvector` 등록.

## 한계와 위협 요인

- 목표 95% 미달(RRF 0.826, 상한 0.941). 첫 발생 39건 불가능.
- 질의 = 문서 첫 줄 200자 근사. 실제 검색어 분포·사용 로그 0건.
- 임베딩 모델 1종, HNSW 인덱스 성능은 680건 규모. 수만 건 확장 시 재측정 필요.
- Elasticsearch는 짧은 질의에서 미측정(문서 질의 기준 0.817).

## 원시 데이터

- `experiments/runs/retrieval-recall/{fulltext_short,vector_short,hybrid_short}.json` (질의별 top·정답 여부), git 제외
- 코퍼스: intelligence DB `retrieval_eval2`(V14 적용, embedding 666건)
- 지연: CLI 5회 실측(이 보고서 값)

## 재현 명령

```bash
make llm-up && OLLAMA_HOST=http://localhost:11435 ollama pull nomic-embed-text
export INTELLIGENCE_DATABASE_URL="postgresql://intelligence:intelligence@localhost:5433/intelligence?options=-c%20search_path%3Dretrieval_eval2"
uv run --project intelligence python -m incident_intelligence embed-documents
for m in fulltext hybrid; do
  uv run --project intelligence python experiments/tools/retrieval_recall.py \
    --schema retrieval_eval2 --matcher $m --k 10 --skip-empty --query-mode first-line \
    --out experiments/runs/retrieval-recall/${m}_short.json
done
uv run --project intelligence python -m incident_intelligence search --text "usage-service quota timeout" --k 10 --matcher hybrid
```
