# EXP-0073: Bedrock Knowledge Base 검색 어댑터

- 날짜: 2026-12-08
- Phase / 작업: Bedrock RAG 백엔드
- 대상: `BedrockKnowledgeBaseIncidentMatcher`, `search` (런타임), `search-pg` (오프라인)

## 질문

- Bedrock Retrieve 응답이 Incident 검색 결과로 복원되는가
- method·RESOLVED·run 제외·before 필터가 유지되는가
- 동일 Incident 청크 중복이 제거되는가
- 빈 문서가 Bedrock 호출 없이 빈 결과인가
- PostgreSQL 기본 경로가 그대로 동작하는가

## 원시 데이터

- `intelligence/tests/test_bedrock_knowledge_base_incident_matcher.py`
- `intelligence/src/incident_intelligence/retrieval/adapters/bedrock_knowledge_base_incident_matcher.py`
- ADR: `docs/decisions/0044-bedrock-knowledge-base-retrieval.md`

## 재현 명령

```bash
cd intelligence
uv run --locked pytest tests/test_bedrock_knowledge_base_incident_matcher.py -q
uv run --locked ruff check src tests
cd ..
make check
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 응답 매핑 | metadata → Incident, score 보존 |
| 중복 제거 | 같은 incident_id 중 최고 score 1건 |
| method 필터 | a2 결과 제외 |
| status 필터 | RESOLVED 외 제외 |
| exclude_run | 같은 run 제외 |
| before | resolved_at 경계 제외 |
| 빈 문서 | Bedrock 호출 0건 |
| 단위 테스트 | 3건 통과 |
| Ruff | 통과 |
| 전체 검사 | `make check` 통과 |
| 실제 Bedrock 호출 | 미실행 (KB·자격 증명 미구성) |

## 해석

- 기존 `IncidentTextMatcher` 계약을 유지해 CLI·평가 코드 변경 최소화
- PG 경로는 boto3 지연 import로 기존 동작 유지
- Bedrock 인덱싱은 S3 Knowledge Base 동기화에 위임
- 런타임 `search`는 Bedrock, PG는 `search-pg` 오프라인 평가

## 한계

- 실제 Bedrock 검색 Recall@10·P95 지연·비용 0건
- S3 데이터 소스·KB 생성·동기화 자동화 0건
- PG 하이브리드 대비 품질 비교 0건
- Bedrock 장애 시 자동 PG 폴백 0건
- metadata 스키마 버전·검증 0건
