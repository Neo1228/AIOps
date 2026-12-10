---
id: ADR-0077
title: 실험 스키마 복원 - 시험 종료 내보내기에서 재적재하고 미확인 손실 범위 기록
status: accepted
tech: []
date: 2026-12-10
phase: Phase 16
supersedes:
---

## 문제

- 2026-12-10 15:33:47 KST Colima VM의 Docker 상태 전체(컨테이너·이미지·볼륨)가 일괄 종료·삭제(`docs/evidence/2026-12-10/docker-wipe/`). 분석 DB(`aiops-intelligence-db-1`)의 실험 스키마와 같은 Docker 디스크의 백업 볼륨도 동시 소실
- 소실 전 KPI(EXP-0094): 실험 스키마 46개 합계 Incident 569건, 자동 처리 17건, 호출 20건, 사람 개입 17건, MTTD 31.245 s, MTTR 101.317 s (`docs/evidence/2026-12-09/incident-bridge/make-kpi-all.json`)
- 호스트에 시험 산출물(`experiments/runs/`, git 제외) 잔존. 이 중 DB로 재적재 가능한 형태와 적재 경로는 미확인
- 스키마를 임의 값으로 채우면 KPI가 측정이 아닌 날조가 됨(AGENTS.md R3, R9). 내보내기 복원 범위와 실제 손실 미확인을 증거로 구분 필요

## 기존 방식

| 항목 | 내용 |
| --- | --- |
| 시험 종료 시 저장 | `remediation_trial.py`가 `monitor export`·`remediation export` JSON을 `<이름>-logs/{export,remediation}.json`에 저장 (조건: 시험이 끝까지 실행된 경우) |
| 가져오기 | 0건. 내보내기는 평가기 입력이며 DB로 되돌리는 명령 0건 |
| 스키마 생성 | 시험 도구가 `CREATE SCHEMA` 후 `schema_migrator.migrate` 실행, 소유자 `intelligence` |
| 백업 | Docker 볼륨 `postgres-backup-data` (같은 Docker 디스크). 호스트 디렉터리 백업은 이번 소실 뒤 별도 작업(ADR-0075) |

## 측정 근거

### 산출물 목록 (`docs/evidence/2026-12-10/schema-restore/restore-report.json`)

| 범주 | 스키마 수 | Incident | 근거 |
| --- | --- | --- | --- |
| 내보내기 쌍(`export.json`+`remediation.json`) 존재, 복원 완료 | 36 (소실 전 목록 32 + 소실 뒤 추가 시험 `p8_p29`~`p8_p32` 4) | 507 (소실 전 목록 기준 468) | `restore-report.json` 36건 모두 `restored`, 재실행 36건 `skipped_exists` (`restore-rerun-report.json`) |
| 내보내기 부재 (시험 결과 JSON 부재 또는 시험이 환경 오류로 중단) | 14 | 미상 | 아래 내보내기 부재 표. 소실 전 스키마별 분포 미상 |
| 소실 전 목록 밖, 산출물 전무 | 2 (소실 전 비 `public` 스키마 48개 중 Incident·조치 표 보유 46개를 뺀 수. 이름 미상) | 미상 | `docs/decisions/0069-incident-query-bridge.md` 현황 표. `experiments/runs/p7`·`p8` 디렉터리 부재 |

복원하지 않은 스키마 `p8_p19`·`p8_p19b`는 소실 전에 이미 제거됨(EXP-0032: 두 프로세스 동시 실행으로 무효). 내보내기는 `experiments/runs/p19*`에 있으나 소실 전 KPI 대상이 아니므로 복원 제외.

### 내보내기 부재 (이 경로로 복원 불가, 원시 증거: 호스트 `experiments/runs/<이름>/`)

| 스키마 | 호스트에 남은 산출물 | 사유 |
| --- | --- | --- |
| `p8_p11` | `p11-logs/`의 `pages.jsonl`(2줄)·`approvals.log`·`watch.log`·`work.log`·`fault-{1,2}.log` | 결과 JSON·내보내기 부재. 호출 2건의 상태만 잔존, `detected_at`·그룹·알림 행 0건 |
| `p8_p13c`, `p8_p13d` | `watch.log` 1개 | 내보내기 부재 |
| `p8_p22`, `p8_p26`, `p8_p26b`, `p8_p26e`, `p8_p26g`, `p8_p27`, `p8_p28l2`, `p8_p28l5` | 감시자·Worker·부하 로그, `fault-1.log`(일부) | 내보내기 부재. 일부는 장애 실행기가 `setup failed: ConnectError`·`ReadTimeout`로 중단(`p27`, `p28l2`, `p11` fault-2) 또는 종료 코드 130(`p26e`) |
| `p8_trial1`, `p8_trial2`, `p8_trial3` | 0건 (`experiments/runs/p8/` 디렉터리 부재) | EXP-0014가 가리키는 `experiments/runs/p8/trial1.json`·`trial1-logs/` 호스트 부재 |
| 이름 미상 2개 (`p7_s03_1` 포함 가능성, 미입증) | 0건 (`experiments/runs/p7/` 부재) | EXP-0013이 가리키는 `experiments/runs/p7/s03-1-logs/export.json` 부재 |

로그에서 Incident 행의 재생성이 불가능한 이유: 알림은 `monitor watch`가 Prometheus 시계열을 질의해 만든 값(Prometheus 데이터도 같은 소실로 삭제). 관측 디렉터리(`experiments/runs/r-*`)는 trace·로그 원본이라 감지 시각·그룹 키·Incident ID의 결정적 재현 불가. Incident ID(UUID)는 생성 시 무작위.

### 복원 충실도

| 표 | 상태 | 비고 |
| --- | --- | --- |
| `alert_incident`, `remediation`, `remediation_transition`, TRIAGE `automation_decision` | 내보내기 열 전부 복원 (ID·시각 포함) | 복원 스키마에서 `monitor export`·`remediation export` 질의를 다시 실행해 열 단위 비교. 36개 스키마 전부 일치 |
| `alert` | `alert_key`·`group_key`·`occurred_at`·`first_sent_at`·`received_at` | `fingerprint`는 빈 문자열(내보내기에 없음) |
| 외래 키 부모 | `observation_run`·`event`·`alert_analysis`는 표지 행 (`restore-export` 접두어, `message`에 원본 미보존 명시) | 값은 내보내기에서만 유도. 본문·메시지·trace ID 0건 |
| `alert_judgment`, DETECT 결정, `event_evidence`, `alert_group_job`, 분석 통계 | 복원 안 함 | 내보내기에 `judged_at`·알림별 지문 등이 부재해 NOT NULL 열을 채울 값 0건. API의 `root_cause`는 TRIAGE 결정 `detail`에 있는 경우만 노출 |
| `runbook_fingerprint` | `p8_p10`, `p8_p10b`, `p8_p11c`, `p8_p9` 4개는 NULL | 해당 내보내기가 V0013 이전 형식 (`columns_absent_in_export`) |

### KPI 재계산 (원시: `docs/evidence/2026-12-10/schema-restore/`)

| 범위 | incidents | auto_verified | paged | human_interventions | rollbacks | auto rate | MTTD (s) | MTTR (s) | 원시 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 소실 전 46개 스키마 | 569 | 17 | 20 | 17 | 5 | 0.0299 | 31.245 | 101.317 | `docs/evidence/2026-12-09/incident-bridge/make-kpi-all.json` |
| 복원 36개 (신규 시험 4 포함) | 507 | 19 | 15 | 15 | 5 | 0.0375 | 27.984 | 107.987 | `make-kpi-all.json`, `api-kpi-all.json` |
| 복원분 중 소실 전 목록 32개 | 468 | 15 | 15 | 14 | 5 | 0.0321 | 28.514 | 110.698 | `make-kpi-old-schemas-only.json` |
| 차이 (소실 전 - 32개 복원분) | 101 | 2 | 5 | 3 | 0 | - | - | - | 산술 |
| 합계 비율 (32개 복원분 / 소실 전) | 82.2% | 88.2% | 75.0% | 82.4% | 100% | - | - | - | 산술 |
| `p8_p25` 단독 | 9 (소실 전 9) | 2 (2) | 0 (0) | 0 (0) | 0 (0) | 0.2222 (0.2222) | 20.977 (20.977) | 137.571 (137.571) | `make-kpi-p8_p25.json`, `api-kpi-p8_p25.json`, 소실 전 `make-kpi-p8_p25.json` |

- `p8_p25`는 소실 전 스키마별 수치가 문서화된 유일한 스키마이고 9개 지표가 모두 일치. 나머지 31개 스키마는 소실 전 스키마별 수치가 없어 개별 일치 검증 불가(합계의 차이만 비교 가능)
- MTTD·MTTR 평균은 스키마별 표본 수 부재로 손실분 평균 미산출(미측정)
- 스키마별 복원 KPI: `make-kpi-per-schema.json`

### 읽기 전용 역할과 API (신규 볼륨 첫 기동 경로)

| 확인 | 결과 | 원시 |
| --- | --- | --- |
| `/docker-entrypoint-initdb.d/10-provision-reader.sh` 실행 | 컨테이너 로그에 실행 기록, `CREATE ROLE`·`ALTER ROLE`×2·`REVOKE`·`GRANT`·`ALTER DEFAULT PRIVILEGES`×2 | `reader-provisioning.txt` |
| 역할 속성 | `intelligence_reader` LOGIN, 슈퍼유저·DB 생성·역할 생성·복제·RLS 우회 모두 거짓, `default_transaction_read_only=on` | 같은 파일 |
| 기본 권한 | 소유자 `intelligence`의 스키마 USAGE·표 SELECT가 `intelligence_reader`에 자동 부여 | 같은 파일 |
| 복원 전 `/v1/scopes` | `{"scopes":[]}` | `api-before-restore.txt` |
| 복원 뒤 `/v1/scopes` | 37개(`public` + 36), 복원한 스키마를 별도 GRANT 없이 조회 | `api-scopes.json` |
| 복원 뒤 `/v1/kpi?all_experiments=true&days=3650` | 507건, `make kpi`와 9개 지표 일치 | `api-kpi-all.json` |

## 요구사항

- 내보내기에서 값을 읽어 넣는 행만 복원. 값 생성·추정 0건. 부족한 열은 표지 행·빈 값으로 두고 문서에 명시
- 프로젝트 마이그레이션 경로(`schema_migrator.migrate`)로 스키마를 만들고 소유자는 `intelligence`
- 기존 스키마 덮어쓰기 0건 (재실행은 건너뜀), 실패 시 이 실행이 만든 스키마만 제거
- 내보내기 자체의 정합성 점검(그룹 최초 onset 일치, 키 중복·끊긴 참조 없음) 통과 시에만 적재
- 복원 뒤 같은 질의를 다시 실행해 원본과 열 단위로 비교, 불일치는 비0 종료
- 시험 산출물(`experiments/runs/`) 수정·삭제 0건

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 시험 종료 시 저장한 측정용 JSON 내보내기(`monitor export`·`remediation export`)를 평가 입력으로만 사용. DB 복원 경로 0건 |
| 하위 대안 1: 복원 없이 소실 선언 | 기각: 내보내기 36쌍이 호스트에 있고 KPI·Incident API·에이전트 도구가 실험 스키마를 입력으로 씀. 복원 비용 최소(스크립트 1개) |
| 하위 대안 2: 내보내기 JSON을 DB 밖에서 직접 질의 | 보류: KPI 산식(`automation_kpi`)·API가 SQL 어댑터에 묶여 있어 같은 코드 경로 검증 불가. 재구현 시 산식 이중화 |
| 동급 대체: 시험 재실행으로 스키마 재생성 | 기각: 장애 주입·LLM 호출이 필요하고(호스트 Ollama 사용), 결과 값이 달라져 같은 Incident ID·시각이 아님. 같은 조건 비교(R3) 불가 |
| 동급 대체: 관측 디렉터리·로그에서 알림·Incident 재생성 | 기각: 알림이 소실된 Prometheus 질의 결과에서 생성되며 Incident ID가 무작위. 결정적 재현 불가(위 내보내기 부재 절) |
| 상위: 시험 종료 시 `pg_dump -n <스키마> -Fc`를 호스트에 저장 | 보류(후속 제안, 이 ADR 범위 밖): 완전 충실도(이벤트·판정·근거 포함)이지만 시험 도구(`remediation_trial.py`, `detection_trial.py`) 수정이 필요. 아래 남은 한계와 후속 제안 |
| 선택 | 내보내기 JSON → 같은 스키마 이름 재적재 도구(`experiments/tools/schema_restore.py`) + 통합 시험 |
| 상향 조건 | 복원 불충분(판정·근거 질의가 필요한 분석)이 확인되면 스키마 `pg_dump` 보관으로 상향. 새 시험부터 적용 |

## 기술 후보

| 후보 | 비고 |
| --- | --- |
| 내보내기 JSON 재적재 도구 | 채택 |
| 복원 없음, 외부 질의, 시험 재실행, 로그 재생성 | 위 표에서 기각·보류 |
| 스키마 `pg_dump` 보관 | 상향 후보. PostgreSQL 문서: `pg_dump -n`은 지정 스키마의 논리 덤프, `-Fc` 사용자 지정 형식은 `pg_restore`로 선택 복원 가능 |
| 읽기 역할 자동 노출 | 기존 채택(ADR-0073). `ALTER DEFAULT PRIVILEGES FOR ROLE intelligence`가 이후 생성 객체에 권한 부여. 이번 검증에서 복원 스키마 36개가 별도 GRANT 없이 조회 |

## 선정 이유

- KPI 산식이 읽는 표(`alert_incident`, `alert`, `remediation`, `remediation_transition`, TRIAGE `automation_decision`)의 모든 열이 내보내기에 존재. 이 5개 표를 원본 열 그대로 적재하면 같은 산식과 같은 API가 복원 전 값을 재계산
- 복원 전 수치가 문서화된 `p8_p25`에서 9개 지표 전부 일치(위 표). 복원 정합성의 직접 증거는 이 스키마 1개이며, 나머지는 같은 도구·같은 검증 질의를 통과한 것
- 외래 키 부모(`event`, `alert_analysis`, `observation_run`)는 구조상 필수여서 표지 행으로 두고 값 생성 0건. `alert_judgment`는 NOT NULL 열(`judged_at`)의 값이 내보내기에 부재해 제외
- 참고: PostgreSQL ALTER DEFAULT PRIVILEGES <https://www.postgresql.org/docs/current/sql-alterdefaultprivileges.html>, pg_dump <https://www.postgresql.org/docs/current/app-pgdump.html>, 공식 `postgres` 이미지 초기화 스크립트(`/docker-entrypoint-initdb.d`는 빈 데이터 디렉터리에서만 실행) <https://hub.docker.com/_/postgres>

## 도입 결과

| 변경 | 내용 |
| --- | --- |
| `experiments/tools/schema_restore.py` | 시험 결과 JSON(`schema`·`exports`)을 발견해 스키마별로 마이그레이션·적재·검증. `--dry-run`·`--schema`·`--exclude`·`--out` |
| `intelligence/tests/integration/test_schema_restore.py` | 3건: 열 단위 재현과 KPI 값, 표지 행·시퀀스 연속, 정합성 점검 실패 보고 |
| 실행 | 36개 스키마 복원, 오류 0건, 재실행 36건 건너뜀 (`restore-report.json`, `restore-rerun-report.json`) |
| 문서 | `docs/guides/automation-kpi.md`에 복구 기록 절 추가, EXP-0103 |

검증: `intelligence` `ruff check`·`ruff format --check` 통과, `pytest` 541건 통과(통합 제외 60건 deselect), 통합 `test_schema_restore.py` 3건 통과 (`lint-test.txt`).

## 트레이드오프

- 복원 스키마의 `event.message` 등은 표지 문구. 이벤트 본문·판정 질의(`incident_detail`의 `root_cause`, trace 링크)가 필요한 분석은 복원 스키마로 불가
- `alert.fingerprint` 빈 문자열은 NOT NULL 제약을 위한 값. 지문 기반 질의 결과가 원본과 다름
- 복원 스키마는 시험 종료 시점 상태. 시험 종료 뒤 DB가 변경됐다면 반영 안 됨 (`p8_p25` 외에는 일치 검증 불가)

## 남은 한계

- 소실 전 569건과 과거 목록 32개 복원분 468건의 산술 차이는 Incident 101건(17.8%), 자동 2건·호출 5건·사람 개입 3건. 실제 손실 건수와 스키마별 분포는 미확인
- 소실 전 스키마별 수치가 없는 31개 스키마는 개별 일치 미검증. 복원된 468건과 소실 전 레코드의 동일성도 미확인. 합계 차이의 일부가 시험 종료 후 복원분의 DB 변경에서 발생했을 가능성이 있어 14개 스키마에 전부 귀속 불가
- 내보내기가 없는 14개 스키마는 이 도구로 복원 불가. 로그만으로 원본 Incident ID·시각의 결정적 재현이 불가능하므로 다른 보존 자료 확인 필요
- 후속 제안(미구현, 소유자 확인 필요): (1) `experiments/tools/remediation_trial.py`·`detection_trial.py`가 시험 종료와 오류 종료(`finally`) 모두에서 `pg_dump -n <스키마> -Fc`를 `<이름>-logs/schema.dump`로 저장. (2) 같은 디렉터리의 `export.json`·`remediation.json`은 유지하되 시험 시작 직후에도 1회 저장(중단 시험 보존). (3) 호스트 백업(ADR-0075) 대상에 `experiments/runs/**/schema.dump` 포함 검토
- 읽기 전용 역할 신규 볼륨 경로는 이번 1회 검증(`reader-provisioning.txt`). 반복 검증과 자동 시험 0건

## 재현 조건

```bash
# 복원 (선행: make up, intelligence-db localhost:5433). p19·p19b는 소실 전 제거분이라 제외
report_dir=$(mktemp -d)
uv run --project intelligence python experiments/tools/schema_restore.py \
    --exclude p8_p19 --exclude p8_p19b --out "$report_dir/restore-report.json"
# KPI
make kpi DAYS=3650 ALL=1
make kpi DAYS=3650 SCHEMA=p8_p25
curl -s -H 'Authorization: Bearer local-intelligence-token' 'http://127.0.0.1:8093/v1/kpi?all_experiments=true&days=3650'
curl -s -H 'Authorization: Bearer local-intelligence-token' http://127.0.0.1:8093/v1/scopes
# 읽기 역할
docker exec aiops-intelligence-db-1 psql -U intelligence -d intelligence -Atc "select rolname, rolconfig from pg_roles where rolname='intelligence_reader'"
# 시험
cd intelligence && uv run pytest -q -m integration tests/integration/test_schema_restore.py
```

## 개정 (2026-12-10): trial schema dump

- `remediation_trial.py` finally 경로에 `pg_dump -Fc -n <schema>` 저장 추가
- helper 검증: `p8_p25` 83,999 bytes, pg_restore TOC 195 entries
- 실제 전체 trial finally 실행은 미검증; 이후 run으로 확인 필요
