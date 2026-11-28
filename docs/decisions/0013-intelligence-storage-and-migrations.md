---
id: ADR-0013
title: Incident Intelligence 저장소 — PostgreSQL intelligence DB, 버전별 SQL 파일 + psycopg 마이그레이션 실행기
status: accepted
tech: []
date: 2026-11-27
phase: P1
supersedes:
---

## 문제

- Phase 1 분석 시스템(`intelligence/`, P1-01)의 Event·Incident·판정·검토 저장 위치와 스키마 변경 방식 미결정
- 요구 저장 대상: 오류 Event(멱등 수집), 지문 방식별 Incident와 상태 이력, 판정(NEW·REPEAT·ATTACHED·IGNORED), 담당자 검토 기록
- 과거 Incident 검색은 PROJECT.md §6.2 A3(PostgreSQL 검색) 단계. 저장소와 검색 기술의 분리 결정 필요
- target 서비스(Java)는 Flyway 사용(ADR-0004). Python 분석 시스템에는 같은 도구 미적용

## 기존 방식

- target 서비스별 DB(`chat`, `orchestrator`, `usage`)와 Flyway `V<n>__` 파일 (ADR-0004, ADR-0008, ADR-0009)
- 분석 시스템 저장소 0개. Phase 0 지문 계산은 일회성 집계 (EXP-0006 `## 재현 명령`)
- Compose PostgreSQL 17 1개(`infra/compose.yaml`), DB·사용자는 `infra/postgres/init/01-databases.sql`

## 측정 근거

- 결정 전 측정 0건 (저장소 부재). 결정 후 확인 결과는 `## 도입 결과`
- 데이터 규모(Phase 0 관측 run 11개): 오류 Event 3,683건 (`ingest` 출력, 재현 명령 `## 재현 조건`). 단일 PostgreSQL 처리 범위 판단, 처리량 한계는 측정 대상 외

## 요구사항

- 같은 원본 줄의 재수집 무시 (`event`의 run_id + source unique)
- 상태 컬럼은 `text` + `CHECK`, 전이는 조건부 `UPDATE` + 이력 테이블 (design-conventions §4)
- 스키마 변경 이력의 버전 기록, 적용 후 파일 변경 감지
- 통합 테스트의 실데이터 비접촉 (테스트별 격리)
- 게이트 기술 미사용, LLM 미사용 (AGENTS.md R2, R5)

## 단계 검토

| 단계 | 후보 (현재·하위·대체) | 검토 시나리오 | 판단 |
| --- | --- | --- | --- |
| L0 하위 | 파일 저장(JSONL)·SQLite | 과거 Incident 정확 일치 검색과 판정 저장은 가능. 단, A3(PostgreSQL 검색) 기준선과 저장소 불일치, 담당자 검토 동시 기록·조건부 상태 전이 재구현 필요 | 기각 |
| L1 현재 | PostgreSQL `intelligence` DB + 버전별 SQL 파일 + psycopg 3 실행기(`schema_migrator.py` 86줄) | 스키마 3개 파일, 테이블 6개. 파일 순서 적용·체크섬 검증·이력 테이블로 Flyway 핵심 기능 충족 | 채택 |
| L2 대체 | Alembic (SQLAlchemy 의존) | ORM·모델 자동 비교(autogenerate) 미사용 구조라 이점 0건. SQLAlchemy 의존 추가 | 기각 |
| L2 대체 | Flyway CLI·컨테이너 | target과 도구 통일. 단, Python 프로젝트에 JVM·별도 이미지 실행 의존, 통합 테스트 임시 스키마 적용 절차 복잡 | 기각 |

- 상향 조건(Alembic): 마이그레이션 파일 20개 초과, 데이터 변환(backfill) 마이그레이션 필요, 분기 버전(branch) 병합 필요 중 1건 이상
- 상향 조건(검색 저장소): Phase 1 기준선 보고서(P1-08)의 Recall@k·False Merge Rate 한계 확인 시 tech-adoption.md 검색 L1(PostgreSQL FTS)부터 검토

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| SQL 파일 + psycopg 실행기 (선택) | 실행 SQL 그대로 노출, 의존성 1개(psycopg), 임시 스키마 적용 단순 | 롤백(down) 미지원, 실행기 자체 유지 | `## 도입 결과` |
| Alembic | 업계 표준, down 마이그레이션 | SQLAlchemy 의존, ORM 미사용 구조에서 이점 부재 | 미해당 |
| Flyway CLI | target과 도구 통일 | JVM·컨테이너 의존 | 미해당 |
| SQLite·JSONL | 설치 0건 | A3 기준선과 저장소 불일치 | 미해당 |
| 미도입(메모리 처리) | 코드 최소 | 판정·검토 기록의 실행 간 보존 불가, P1-05 미충족 | 미해당 |

## 선정 이유

- 하위 단계(파일·SQLite)는 A3 PostgreSQL 기준선과 다른 저장소 → Phase 2 비교 실험의 조건 불일치
- Alembic·Flyway의 추가 기능(autogenerate, down, 다중 DB)은 Phase 1 요구사항 밖
- 실행기 규칙을 Flyway 형식(`V<번호>__<설명>.sql`, 체크섬 검증)과 맞춰 target 저장소 규칙과 같은 사용법 유지

## 도입 결과

| 항목 | 결과 | 확인 명령 |
| --- | --- | --- |
| 마이그레이션 적용 | V1·V2·V3 적용, 재실행 시 적용 0건 | `make intel ARGS=migrate` |
| 체크섬 변경 감지 | 적용 이력 체크섬 변조 시 `MigrationError` | `cd intelligence && uv run pytest -m integration` |
| 통합 테스트 | 10건 통과, DB 미연결 시 10건 오류·종료 코드 1(건너뛰기 0건) | 같은 명령, `INTELLIGENCE_DATABASE_URL`을 닫힌 포트로 지정 |
| 멱등 수집 | 같은 run 재수집 시 inserted 0, duplicates 전부 | `make intel ARGS="ingest --runs-dir experiments/runs --run-id <run_id>"` 2회 |

- 정확도·시간·비용 변화: 해당 없음 — 저장 방식 결정, 전후 비교 대상 기존 구현 0건. 판정 정확도는 평가기(P1-06)와 기준선 보고서(P1-08) 범위

## 트레이드오프

- 실행기 자체 유지 부담(`schema_migrator.py` 86줄, 단위 테스트 5건·통합 테스트 3건)
- down 마이그레이션 부재: 되돌림은 새 버전 파일로 처리
- 분석 시스템 전용 DB 추가: Compose PostgreSQL 볼륨 재생성 시 init SQL로 생성, 기존 볼륨은 수동 생성 1회 필요

## 남은 한계

- 동시 실행 직렬화는 이력 테이블 잠금 한정. 여러 프로세스의 동시 `classify`는 미지원 (Phase 1 단일 프로세스 가정)
- 지문 검색은 hash 색인 정확 일치 한정. 유사 검색(A4 이후)은 별도 ADR
- run 경계 = 장애 종료 근사 (Phase 1 공유 계약). 같은 run 안의 재발과 run 사이 지속 장애 구분 불가

## 재현 조건

```bash
# 기존 Compose 볼륨: intelligence DB 1회 생성 (신규 볼륨은 init SQL이 생성)
docker compose -f infra/compose.yaml exec -T postgres psql -U postgres \
  -c "CREATE USER intelligence WITH PASSWORD 'intelligence'" \
  -c "CREATE DATABASE intelligence OWNER intelligence" \
  -c "REVOKE ALL ON DATABASE intelligence FROM PUBLIC"
make intel ARGS=migrate
cd intelligence && uv run --locked pytest -q -m integration
```

- 환경: PostgreSQL 17(Compose `postgres`), Python 3.13, psycopg 3.3.9 (`intelligence/uv.lock`)
- 배치 변경(P3-00, 기술 변경 0건): 같은 이미지의 별도 컨테이너 `intelligence-db`(localhost:5433)로 이전. 위 DB 생성 절차 불필요(이미지 초기화 변수로 생성), 현재 재현: `make intel-db && make intel ARGS=migrate`. 전환 절차: `infra/README.md` 분석 DB 절
