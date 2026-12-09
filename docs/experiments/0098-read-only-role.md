# EXP-0098: intelligence-api 전용 SELECT 역할 권한 경계

- 날짜: 2026-12-09
- 작업: ADR-0073
- 환경: 로컬 Docker Compose `aiops`, `aiops-intelligence-db-1`(pgvector pg17, 운영 DB `intelligence`), `aiops-intelligence-api-1` 재빌드·재기동(다른 서비스 무변경), 호스트 Ollama OFF
- 원시 경로: `docs/evidence/2026-12-09/read-only-role/`

## 질문

- 세션 옵션만으로는 쓰기가 막히지 않는 구조인가
- 전용 역할이 세션 옵션을 해제한 연결에서도 INSERT·UPDATE·DELETE·DDL을 거절하는가
- 역할 생성 뒤 만들어진 스키마(실험 임시 스키마)를 추가 절차 없이 읽는가
- 전환 뒤 API가 같은 KPI를 반환하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 데이터 | 기존 데이터 무변경. 스키마 49개(`public` Incident 0건, 실험 스키마 합계 Incident 569건) |
| 적용 | `provision-reader.sql` 2회 실행(멱등). 데이터 손실 0건 |
| 반복 | 시험마다 1회 |

## 결과

### 변경 전: 세션 옵션 해제 가능

`before-bypass.txt`: 소유자 `intelligence`(슈퍼유저)가 `default_transaction_read_only=on` 연결에서 INSERT 시 `cannot execute INSERT in a read-only transaction`, 같은 연결에서 `SET default_transaction_read_only = off` 후 INSERT 성공(트랜잭션 내 1행, ROLLBACK 후 0행).

### 역할 적용 (`provision-apply.txt`)

1회차 `CREATE ROLE` 포함 9개 명령 성공, 2회차 `CREATE ROLE` 없이 8개 명령 성공(멱등).

### 권한 경계 (`negative-tests.txt`)

| 시험 | 일반 연결(세션 옵션 on) | 세션 옵션 해제 연결(권한 계층만) |
| --- | --- | --- |
| 역할 속성 | 슈퍼유저·CREATEDB·CREATEROLE·REPLICATION·BYPASSRLS 전부 f, 로그인 t | 미해당 |
| SELECT | 성공 | 성공 |
| INSERT | `cannot execute INSERT in a read-only transaction` | `permission denied for table observation_run` |
| UPDATE·DELETE·TRUNCATE | read-only 오류 | `permission denied for table alert_incident` |
| `CREATE TABLE public.*` | read-only 오류 | `permission denied for schema public` |
| `CREATE SCHEMA` | read-only 오류 | `permission denied for database intelligence` |
| `DROP TABLE`·`ALTER TABLE` | read-only 오류 | `must be owner of table alert_incident` |
| `CREATE TEMP TABLE` | read-only 오류 | `permission denied to create temporary tables in database "intelligence"` |
| `SET ROLE intelligence` | `permission denied to set role "intelligence"` | 미해당 |
| `COPY ... TO PROGRAM`·`pg_read_file` | `permission denied` | 미해당 |
| `SET default_transaction_read_only=off; INSERT` | `permission denied for table observation_run` | 미해당 |
| `GRANT` 자기 부여 | 미해당 | `WARNING: no privileges were granted`(권한 없음, 이후 SELECT만 가능 확인) |

시험 종료 시 소유자 계정으로 `public.alert_incident` 건수 0 유지(변경 0건).

### 이후 생성 스키마 (`future-schema-test.txt`)

소유자가 역할 생성 뒤 `p0_rolecheck` 스키마·테이블 `t` 생성 → reader가 추가 GRANT 없이 `SELECT count(*)` = 2. reader INSERT는 거절. 기존 스키마에 테이블 `t2`를 나중에 추가해도 SELECT 가능. 시험 뒤 `DROP SCHEMA p0_rolecheck CASCADE`, 잔존 0.

### API 전환 (`api-env.txt`, `api-kpi-*.json`, `kpi-cli.txt`)

| 항목 | 전환 전 | 전환 후 | `make kpi DAYS=3650 ALL=1` |
| --- | --- | --- | --- |
| incidents | 569 | 569 | 569 |
| auto_verified | 17 | 17 | 17 |
| paged·human_interventions·human_calls·rollbacks | 20·17·0·5 | 20·17·0·5 | 20·17·0·5 |
| MTTD·MTTR | 31.245 s·101.317 s | 31.245 s·101.317 s | 31.245 s·101.317 s |

전환 전후 응답 JSON은 조회 시각 의존 필드 `since`만 다름. `/v1/scopes` 200, `/v1/incidents` 200, 컨테이너 로그 `error`·`denied` 0건. API 접속 URL 사용자 `intelligence_reader`.

### 통합·단위 시험 (`pytest-ruff.txt`)

- `ruff check`·`ruff format --check` 통과
- 단위 `pytest`: 518 passed, 57 deselected
- 통합 `pytest -m integration`: 56 passed, 1 failed(`test_search_cli_prints_top_k_for_text`, 표준 오류 `BEDROCK_KNOWLEDGE_BASE_ID가 필요합니다.` 환경 변수 미설정, 본 변경과 무관한 환경 의존)
- `test_postgres_incident_reader.py` 10 passed(권한 경계 3건 신규)

## 해석

- 세션 옵션만으로는 소유자 계정에서 쓰기가 막히지 않음을 확인(변경 전 절). 역할 분리로 옵션 해제 후에도 쓰기·DDL·임시 테이블·역할 전환이 권한 오류로 거절
- `ALTER DEFAULT PRIVILEGES FOR ROLE intelligence`로 런타임 생성 스키마 가독성 확보. 호출 지점 변경 0건
- API 응답의 전환 전후 동일(9개 KPI, 569건)

## 한계

- 신규 볼륨 자동 적용(`docker-entrypoint-initdb.d`)은 미시험. 볼륨 삭제가 필요하며 승인 대상
- 소유자 외 역할이 만든 객체는 기본 권한 대상 아님(시험 안 함)
- 지연·처리량 영향 미측정
- 통합 시험의 환경 의존 실패 1건은 본 변경 범위 밖이라 미수정

## 원시 데이터

`before-bypass.txt`, `provision-apply.txt`, `negative-tests.txt`, `future-schema-test.txt`, `api-env.txt`(비밀번호 마스킹), `api-kpi-before.json`, `api-kpi-after.json`, `kpi-cli.txt`, `pytest-ruff.txt`

## 재현 명령

```bash
bash docs/evidence/2026-12-09/read-only-role/reproduce.sh
cd intelligence && uv run ruff check . && uv run pytest -q && uv run pytest -m integration -q
docker compose -p aiops -f infra/compose.yaml config -q
```
