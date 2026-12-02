# EXP-0027: 검색 소비 기능(CLI) 도입과 응답 시간

- 날짜: 2026-12-02
- Phase / 작업: 검색 후속 (ADR-0018)
- 관련 ADR: ADR-0017·0018. 새 의존성 0건

## 질문

- 검색을 실제로 사용하는 소비 기능을 최소 비용 제공 가능 여부
- 680건 코퍼스에서 CLI 응답 시간이 운영 사용에 충분한가

## 조건

| 항목 | 값 |
| --- | --- |
| 코퍼스 | 실행 111회, Incident 680건(문서 680), a4 분류 |
| 전제 | `incident`·`incident_document`가 있는 스키마(a4 분류 적재)를 `INTELLIGENCE_DATABASE_URL` search_path로 지정. 기본 public에는 0건 |
| 명령 | `python -m incident_intelligence search --text "<문서 텍스트>" --k 10 [--run-id <제외>]` |
| 출력 | JSONL: incident_id, run_id, fingerprint, resolved_at, score |
| 측정 | 같은 질의 5회, `/usr/bin/time -p` 실측(프로세스 기동 포함) |
| 환경 | 호스트 macOS arm64, intelligence-db(localhost:5433) |

## 결과

| 회차 | 실제 시간 |
| --- | --- |
| 1 | 0.52 s |
| 2 | 0.37 s |
| 3 | 0.35 s |
| 4 | 0.31 s |
| 5 | 0.29 s |

- 중앙값 0.35 s, 범위 0.29~0.52 s. 680건 코퍼스에서 쿼리 자체는 밀리초 수준, 대부분 프로세스 기동.
- 출력 예: `{"incident_id": "...", "run_id": "r-...", "fingerprint": "...", "resolved_at": "...", "score": 0.31}`.

## 해석

- **소비 기능 확보**: a4 문서 코퍼스의 과거 Incident Top-k 검색과 근거 점수 확인 가능. 같은 실행 제외(`--run-id`)로 누출 방지.
- **인프라 판정 변화 없음**: 검색은 기존 PostgreSQL 전문 검색으로 충분한 속도(0.35 s). pgvector·Elasticsearch 도입 근거 0건 유지.
- **대상 한정**: 라이브 장애는 모니터링 `alert_incident`에 있고 이 CLI 검색 대상에서 제외. a4 분류로 문서가 적재된 실행 코퍼스만 대상 한정. "운영 Incident 검색" 해석 금지.
- 이 CLI가 생겼으므로 다음에는 실제 검색 사용 과업에서 RRF·임베딩 이득 측정 가능(현재 미측정).

## 한계와 위협 요인

- 측정은 단일 사용자·로컬, 680건 코퍼스. 문서 수가 커지면 지연 증가(선형 스캔).
- 사용 로그·사용자 피드백 0건. 실제 검색 필요성·질의 분포 미측정.
- RRF·벡터 검색은 CLI 미연결(측정 도구에만 존재).

## 원시 데이터

- 측정은 이 보고서의 실측 시간. 코퍼스·인덱스는 `retrieval_eval2` 스키마(git 제외).
- 명령 재현은 아래.

## 재현 명령

```bash
export INTELLIGENCE_DATABASE_URL="postgresql://intelligence:intelligence@localhost:5433/intelligence?options=-c%20search_path%3Dretrieval_eval2"
for i in 1 2 3 4 5; do
  /usr/bin/time -p uv run --project intelligence python -m incident_intelligence search \
    --text "usage-service POST /v1/quota-reservations timeout hikari pool" --k 10 > /dev/null
done
```
