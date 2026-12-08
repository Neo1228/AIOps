---
id: ADR-0044
title: Bedrock Knowledge Base 검색 이관 — PG 검색 한계의 런타임 대안
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 과거 Incident 검색은 PostgreSQL 전문 검색(A4)과 pgvector 보조에 의존
- 문서가 늘고 질의가 자연어에 가까워질수록 PG 검색의 순위·의미 검색 한계가 드러남
- 외부 관리형 RAG(Bedrock Knowledge Base)를 같은 Incident 검색 계약으로 시험할 경로 0건
- PG 유지·Bedrock 교체 판단 근거 문서화 0건

## 기존 방식

- `PostgresFullTextIncidentMatcher`: `tsvector`·`ts_rank_cd`, 양방향 기하 평균, `simple` 구성
- `PostgresVectorIncidentMatcher`: pgvector 코사인 유사도, Ollama 임베딩
- `hybrid`: RRF(전문+벡터) 병합
- 검색 CLI `search --matcher fulltext|vector|hybrid`
- AWS 허용 목록은 SQS·SSM만 사용

## 측정 근거

- 전문 검색 Recall@10 0.830, 임베딩 0.836 (EXP-0023)
- RRF +0.021, 도메인 적응 학습 이득 0건, Elasticsearch 0.817 (EXP-0024·0025)
- 이력 20+ 코호트 RRF 0.925로 95% 미달 (EXP-0026)
- 10k 문서 전문 2.4초·HNSW 16~27ms·인덱스 39MB (EXP-0030)
- Bedrock Knowledge Base 검색 품질·지연·비용은 미측정

## 요구사항

- 기존 `IncidentTextMatcher` 계약을 유지하는 Bedrock 런타임 검색 경로
- `search`(Bedrock)와 `search-pg`(PostgreSQL 평가)로 분리, 런타임 기본은 Bedrock
- Bedrock 결과 메타데이터를 Incident로 복원
- method·RESOLVED·run 제외·before 조건 유지
- AWS 자격 증명 없이는 기존 PG 경로 동작
- PG 검색 한계와 Bedrock 미측정 항목을 문서에 명시

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 런타임 `search`를 Bedrock으로 이관. PG는 `search-pg` 오프라인 평가 경로만 유지 |
| 하위·대체 기술과 검토한 대안 | (1) PG 전문 검색 유지: 구현·운영 단순, 자연어·의미 검색 한계 → 기본값 유지. (2) pgvector 하이브리드: 이미 도입(ADR-0019), 다국어·관리형 인덱싱 한계 → 보조 유지. (3) Elasticsearch: 게이트 기술·동기화 비용 → 미도입. (4) Bedrock Knowledge Base: 관리형 RAG·의미 검색, AWS 의존·비용·인덱싱 외부화 → 런타임 경로로 이관 |
| 상향 조건 | 동일 평가셋에서 Bedrock Recall@10이 PG 하이브리드보다 유의하게 높고 P95 지연·비용이 허용 범위이면 기본 백엔드 전환 검토. S3 동기화 지연이 장애 분석 시간을 초과하면 하이브리드 유지 |

## PostgreSQL 한계

- `simple` 구성: 한국어 형태소 분석·동의어·오타 미지원. 조사·어미 변형 질의 누락
- `ts_rank_cd`: 어휘 일치 기반. 의미가 같아도 표현이 다른 Incident 검색 불가
- pgvector: 별도 임베딩 모델·차원·재색인 비용. 임베딩 모델 변경 시 전체 문서 재계산 필요
- 하이브리드: RRF 가중치·후보 수 수동 조정 필요. 코호트별 최적값 차이로 단일 설정 95% 목표 미달
- 규모: 문서 증가 시 인덱스 크기·VACUUM·재색인 시간 증가. 10k 문서 전문 검색 2.4초, 인덱스 39MB 측정
- 인덱싱: S3·관리형 커넥터 없이 로컬 DB 한정. 다중 서비스·외부 지식 소스 통합 곤란
- 운영: 관리형 평가·재정렬 서비스 위임 불가. 모든 튜닝 직접 구현 필요
- 개선 속도: 근거 문서 증가 시 검색 품질 개선이 애플리케이션 코드 변경에 종속

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| PG 전문+pgvector 유지 | 기존 측정·운영, 외부 의존 0 | 언어·의미 한계, 수동 튜닝 | EXP-0023~0030 |
| Bedrock Knowledge Base (선택) | 관리형 RAG, 의미 검색, S3 소스 | AWS 비용·자격 증명·인덱싱 지연, 벤더 종속 | EXP-0073 (단위만) |
| Elasticsearch | 대규모 검색 | 게이트 기술·동기화 | 미도입 |
| 자체 임베딩 검색 | 통제 | 모델·인덱스 운영 부담 | 기존 pgvector |

## 선정 이유

- `BedrockKnowledgeBaseIncidentMatcher`가 `IncidentTextMatcher` 계약을 구현해 CLI·평가 코드 변경 최소화
- `search`는 Bedrock 전용, `search-pg`는 오프라인 평가 경로로 분리
- Bedrock Retrieve 응답의 메타데이터(`incident_id`, `method`, `status`, `resolved_at`, `run_id`)를 Incident로 복원
- AWS SDK는 지연 import, PG 경로는 boto3 없이도 동작
- AWS 허용 목록에 `bedrock-agent-runtime` 추가는 이 ADR로 한정

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위 테스트 | `cd intelligence && uv run --locked pytest tests/test_bedrock_knowledge_base_incident_matcher.py` | 3건 통과 |
| Ruff | `uv run --locked ruff check` | 통과 |
| 전체 검사 | `make check` | 통과 |
| 실제 Bedrock 호출 | `search` | 미실행 (자격 증명·KB 미구성) |

- 검색 품질·지연·비용·인덱싱 시간 미측정
- S3 데이터 소스·KB 생성·동기화 자동화 0건

## 트레이드오프

- AWS 자격 증명·KB·S3 데이터 소스 운영 부담
- 인덱싱이 애플리케이션 밖(S3 동기화)으로 이동해 신선도 지연
- Bedrock 응답 메타데이터 계약이 깨지면 Incident 복원 실패
- 비용이 문서 수·질의 수에 비례

## 남은 한계

- 실제 Bedrock Knowledge Base 검색 품질·지연·비용 0건
- S3 동기화·KB 재색인 자동화 0건
- PG 대비 Recall@10·P95 비교 0건
- Bedrock 장애 시 자동 PG 폴백 0건
- 메타데이터 스키마 검증·문서 버전 관리 0건

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd intelligence && uv run --locked pytest tests/test_bedrock_knowledge_base_incident_matcher.py`, `make check`
- CLI: `BEDROCK_KNOWLEDGE_BASE_ID=<id> AWS_REGION=us-east-1 uv run --project intelligence python -m incident_intelligence search --text "<문서>"`
- 인덱싱: S3 데이터 소스→Knowledge Base 동기화 (외부 작업, 미구현)
- 환경: Python 3.12+, AWS Bedrock Agent Runtime 권한

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인. Bedrock 실측은 후속.
