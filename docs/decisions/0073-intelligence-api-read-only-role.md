---
id: ADR-0073
title: intelligence-api 전용 SELECT 역할 - 세션 읽기 전용 옵션에서 권한 경계로 상향
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- ADR-0069의 `intelligence-api` 읽기 전용 보장은 연결 옵션 `default_transaction_read_only=on` 하나. 접속 계정은 `intelligence`(슈퍼유저, 소유자, `BYPASS RLS`)
- 세션 옵션은 같은 연결에서 `SET default_transaction_read_only=off` 또는 `SET TRANSACTION READ WRITE`로 해제 가능. API 코드 결함(SQL 주입 등)이 있으면 쓰기·DDL·`COPY ... PROGRAM` 가능한 계정으로 분석 DB 전체에 도달
- 채팅 에이전트 도구(`tool-runtime`) → `intelligence-api` 경로가 외부 입력에 노출되므로 "쓰기 불가"는 DB 권한으로 보장해야 하는 성질

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 세션 옵션 `default_transaction_read_only=on` (ADR-0069) | 연결 계정이 스스로 해제 가능. 권한 경계 아님 |
| 슈퍼유저 `intelligence` 접속 | 모든 권한 보유. 옵션이 유일한 방어선 |

## 측정 근거

| 항목 | 결과 | 원시 경로 |
| --- | --- | --- |
| 변경 전 접속 계정 | `intelligence`: Superuser, Create role, Create DB, Replication, Bypass RLS. 세션 옵션 켠 연결에서 해제 후 INSERT 성공 | `before-bypass.txt` |
| 스키마 | 49개(`public`, 실험 `p7_*`·`p8_*`·`p9_*`·`retrieval_eval2` 등), 모두 소유자 `intelligence`. 실험·통합 테스트가 런타임에 `CREATE SCHEMA` | `docs/evidence/2026-12-09/read-only-role/` |
| 역할 적용 후 쓰기 시험 | 세션 옵션 해제 연결에서 INSERT·UPDATE·DELETE·TRUNCATE·DDL·TEMP·`SET ROLE`·`COPY PROGRAM` 전부 권한 오류 | `negative-tests.txt` |
| 이후 생성 스키마 | 역할 생성 뒤 소유자가 만든 스키마·테이블을 추가 GRANT 없이 SELECT 가능 | `future-schema-test.txt` |
| KPI 일치 | API 응답 9개 지표 전환 전후 동일, `make kpi` 동일 | `api-kpi-before.json`, `api-kpi-after.json`, `kpi-cli.txt` |

## 요구사항

- 조회 계정이 DB 권한으로 쓰기·DDL·역할 변경 불가 (세션 옵션 해제 후에도)
- 기존·이후 생성 스키마(실험 임시 스키마 포함) 모두 SELECT 가능, 스키마 생성자의 추가 절차 0건
- 적용 SQL은 멱등, 데이터 손실 0건, 기존 마이그레이션 불변
- `default_transaction_read_only=on`은 심층 방어로 유지
- 새 게이트 기술 0건, 새 컴포넌트 0개

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 1단계: 연결 세션 옵션만으로 읽기 전용 (ADR-0069) |
| 하위 대안: 세션 옵션 유지 | 기각: 소유자 계정은 옵션을 켠 연결에서 `SET default_transaction_read_only = off` 후 INSERT 성공(`before-bypass.txt`, ROLLBACK으로 무변경) |
| 선택: 전용 SELECT 역할 + `ALTER DEFAULT PRIVILEGES` | PostgreSQL 기본 기능. 컴포넌트·언어 추가 0. 기존 스키마는 일괄 GRANT, 이후 스키마는 소유자 기본 권한으로 자동 부여 |
| 동급 대체: 스키마 생성 시점마다 명시적 `GRANT ... ON ALL TABLES` | 기각: 실험 실행기·통합 테스트·마이그레이션 각각에 호출 추가 필요, 누락 시 조회 실패. 기본 권한은 호출 0건 |
| 동급 대체: 행 수준 보안(RLS) | 기각: 요구는 행 가시성이 아니라 쓰기 금지. 테이블마다 정책 필요, 슈퍼유저·소유자는 우회(`BYPASS RLS`)라 계정 분리가 어차피 선행 |
| 상위 대체: PostgREST 등 자동 REST 계층 | 기각: 이미 읽기 전용 API 존재(ADR-0069), 컴포넌트 1개 추가 + 같은 역할 필요 |
| 상위 대체: DB 프록시(PgBouncer·pgcat 쿼리 필터) | 기각: 프록시도 백엔드 계정 필요, 쿼리 문자열 필터는 우회 여지. 권한 경계가 더 단순하고 강한 방식 |
| 상향 조건 | 소유자 외 역할(예: `postgres` 슈퍼유저 도구)이 스키마를 만드는 경로 발생 시 해당 역할에 `ALTER DEFAULT PRIVILEGES FOR ROLE` 추가. 조회 계정이 둘 이상 필요하거나 행 단위 가시성 요구 발생 시 RLS 재검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| **전용 역할 `intelligence_reader` + 기본 권한** | 권한 경계, 호출 0건, 멱등 SQL | 소유자 외 역할이 만든 객체는 미포함, 비밀번호 환경 변수 관리 | 옵션 해제 연결에서 쓰기 전부 거절, 이후 스키마 SELECT 가능 |
| 세션 옵션만 | 변경 0건 | 해제 가능 | 미적용 |
| 스키마 생성 시 명시 GRANT | 소유자 외 역할도 처리 가능 | 호출 누락 위험 | 미적용 |
| RLS | 행 단위 제어 | 목적 불일치, 정책 수 증가 | 미적용 |
| PostgREST·DB 프록시 | 접근 계층 분리 | 컴포넌트 추가 | 미적용 |

## 선정 이유

쓰기 금지의 근거를 쿼리·세션이 아니라 계정 권한에 두는 방식이 가장 작은 변경. PostgreSQL 기본 기능(`CREATE ROLE`, `GRANT`, `ALTER DEFAULT PRIVILEGES`)만 사용하고 새 컴포넌트·의존성이 없다. 스키마가 런타임에 생기는 구조(실험 임시 스키마)에는 소유자 기본 권한이 호출 지점 변경 없이 맞는다. 세션 옵션은 제거하지 않고 이중 방어로 유지해, 권한 설정이 누락돼도 쓰기 거절 사유가 하나 더 남는다.

## 도입 결과

| 항목 | 내용 |
| --- | --- |
| 역할 | `intelligence_reader`: LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOREPLICATION, NOBYPASSRLS, 역할 설정 `default_transaction_read_only=on` |
| 권한 | 데이터베이스 `CONNECT`, 모든 비시스템 스키마 `USAGE`, 모든 테이블 `SELECT`. PUBLIC의 데이터베이스 권한(`TEMPORARY` 포함)과 `public` 스키마 `CREATE` 회수 |
| 이후 객체 | `ALTER DEFAULT PRIVILEGES FOR ROLE intelligence`: 새 스키마 `USAGE`, 새 테이블 `SELECT` |
| 적용 | 신규 볼륨: `infra/intelligence-db/provision-reader.sh`가 `/docker-entrypoint-initdb.d`로 자동 실행. 기존 볼륨: 같은 스크립트를 `docker exec`로 실행(멱등, 2회 실행 확인) |
| 접속 | `intelligence-api`는 `postgresql://intelligence_reader:${INTELLIGENCE_READER_PASSWORD:-intelligence_reader}@…`. 비밀번호 기본값은 로컬 실험 전용(다른 DB 자격 증명과 같은 방식) |
| 시험 | 통합 시험이 세션 옵션을 해제한 reader 연결로 권한 거절을 단정, 역할 속성 단정, 역할 생성 후 만든 스키마 가독성 단정 |

## 트레이드오프

- 소유자 `intelligence`가 만든 객체만 자동 부여. 다른 역할(예: 컨테이너의 `postgres` 슈퍼유저)이 만든 테이블은 별도 GRANT 필요
- `intelligence-db` 컨테이너를 재생성하지 않으면 `docker-entrypoint-initdb.d` 마운트 미반영(기존 볼륨은 수동 적용 경로 사용). 신규 볼륨 경로는 이 작업에서 미시험
- 역할 비밀번호가 Compose 기본값(로컬 전용 고정값)이므로 외부 노출 환경에서는 `INTELLIGENCE_READER_PASSWORD` 지정 필수

## 남은 한계

- 신규 볼륨에서 `docker-entrypoint-initdb.d` 자동 적용은 미시험(볼륨 삭제는 승인 필요 동작). 스크립트 자체는 `docker exec`로 기존 DB에 2회 적용해 멱등성만 확인
- `intelligence-db` 컨테이너 재생성 전까지 `/intelligence-db` 마운트 부재. 현 컨테이너에는 `docker cp`로 스크립트 복사
- 같은 DB의 다른 소비자(CLI·실험 실행기)는 계속 소유자 계정 사용. 쓰기 경로 분리 대상 아님
- `pg_stat_activity`·시스템 카탈로그 읽기는 PostgreSQL 기본 PUBLIC 권한으로 가능(다른 세션 쿼리 텍스트는 본인 외 마스킹)

## 재현 조건

```bash
bash docs/evidence/2026-12-09/read-only-role/reproduce.sh
```
