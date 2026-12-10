# EXP-0103: 실험 스키마 소실 뒤 내보내기 기반 복원과 KPI 재계산

- 날짜: 2026-12-10
- Phase / 작업: Phase 16 인프라 안정성 (분석 DB 복구)
- 코드 버전: `2b6d2d1` + 미커밋 변경 (ADR-0077 구현분)
- 관련 ADR: ADR-0077, ADR-0073(읽기 전용 역할), ADR-0060(KPI)

## 질문

- 2026-12-10 15:33:47 KST Docker 상태 일괄 삭제로 분석 DB의 실험 스키마(소실 전 46개 합계 Incident 569건) 소실. 호스트 산출물로 충실하게 복원되는 스키마는 무엇인가
- 복원 뒤 KPI(`make kpi DAYS=3650 ALL=1`, intelligence-api)는 소실 전 값(569/17/20/17/31.245 s/101.317 s)과 얼마나 다른가
- 신규 볼륨 첫 기동에서 `intelligence_reader`가 `/docker-entrypoint-initdb.d/10-provision-reader.sh`로 만들어지고, 복원 스키마가 별도 조치 없이 API에 보이는가

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | colima Docker, 스택 `make up`으로 재기동(UPDONE-0), `aiops-intelligence-db-1` healthy, 신규 볼륨 |
| 입력 | 호스트 `experiments/runs/*/*.json`의 `schema`·`exports` 필드가 가리키는 `export.json`+`remediation.json` 쌍 |
| 복원 도구 | `experiments/tools/schema_restore.py` (마이그레이션 `schema_migrator.migrate`, 소유자 `intelligence`, 원본 열 INSERT, 복원 뒤 내보내기 질의로 열 단위 비교) |
| 제외 | `p8_p19`, `p8_p19b` (EXP-0032에서 무효 판정, 소실 전 DB에서 제거됨) |
| 장애 주입·LLM 호출 | 0건 (호스트 Ollama 미기동) |
| 소실 전 기준 | `docs/evidence/2026-12-09/incident-bridge/make-kpi-all.json`, `make-kpi-p8_p25.json`, `docs/experiments/0094-incident-query-bridge.md` |

## 결과

### 복원 범위

| 범주 | 스키마 | Incident | 판정 근거 |
| --- | --- | --- | --- |
| 완전 복원 (KPI 산식 5개 표) | 36 (소실 전 목록 32 + `p8_p29`~`p8_p32` 4) | 507 (32개 기준 468) | 복원 후 내보내기 질의 재실행이 원본 JSON과 일치(36/36), 재실행은 36건 `skipped_exists` |
| 부분 복원 | 36개 전부 | - | 알림 5개 열·TRIAGE 결정·조치·전이는 복원, `alert_judgment`·DETECT 결정·이벤트 본문·근거는 복원 불가 (ADR-0077 충실도 표) |
| 내보내기 기반 복원 불가 | 14 (`p8_p11`, `p8_p13c`, `p8_p13d`, `p8_p22`, `p8_p26`, `p8_p26b`, `p8_p26e`, `p8_p26g`, `p8_p27`, `p8_p28l2`, `p8_p28l5`, `p8_trial1`, `p8_trial2`, `p8_trial3`) | 미상 | 내보내기 파일 부재 (아래 표). 소실 전 스키마별 Incident 수 미확인 |
| 소실 전 목록 밖 | 2 (이름 미상) | 미상 | `experiments/runs/p7`·`p8` 디렉터리 부재 |

복원 불가 14개 스키마의 호스트 잔여물:

| 스키마 | 잔여 | 비고 |
| --- | --- | --- |
| `p8_p11` | `p11-logs/`: `pages.jsonl` 2줄, 로그 | 호출 2건의 `remediation_id`·`incident_id`·상태만. `detected_at`·알림 0건 |
| `p8_p13c`, `p8_p13d` | `watch.log` | |
| `p8_p22`, `p8_p26`, `p8_p26b`, `p8_p26e`, `p8_p26g`, `p8_p27`, `p8_p28l2`, `p8_p28l5` | 감시자·Worker·부하 로그 | `p27`·`p28l2`는 장애 실행기가 `ConnectError`로 중단, `p26e`는 종료 코드 130 |
| `p8_trial1`~`p8_trial3` | 0건 | EXP-0014의 `experiments/runs/p8/` 부재 |

### KPI (소실 전 대비)

| 범위 | incidents | auto_verified | paged | human_interventions | rollbacks | auto rate | MTTD (s) | MTTR (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 소실 전 46개 | 569 | 17 | 20 | 17 | 5 | 0.0299 | 31.245 | 101.317 |
| 복원 36개 | 507 | 19 | 15 | 15 | 5 | 0.0375 | 27.984 | 107.987 |
| 복원분 중 소실 전 목록 32개 | 468 | 15 | 15 | 14 | 5 | 0.0321 | 28.514 | 110.698 |
| 합계 차이 (소실 전 - 32개 복원분) | 101 | 2 | 5 | 3 | 0 | - | - | - |
| 합계 비율 (32개 / 소실 전) | 82.2% | 88.2% | 75.0% | 82.4% | 100% | - | - | - |
| `p8_p25` 소실 전 | 9 | 2 | 0 | 0 | 0 | 0.2222 | 20.977 | 137.571 |
| `p8_p25` 복원 | 9 | 2 | 0 | 0 | 0 | 0.2222 | 20.977 | 137.571 |

- `make kpi`와 intelligence-api(`/v1/kpi`)의 복원 전체·`p8_p25` 값이 9개 지표 모두 일치 (`make-kpi-all.json` 대 `api-kpi-all.json`, `make-kpi-p8_p25.json` 대 `api-kpi-p8_p25.json`)
- `human_calls`는 소실 전·복원 모두 0. 정의상 `automation_decision`의 TRIAGE `PAGE`만 집계하며, 복원된 TRIAGE 결정에 `PAGE` 0건(내보내기 결정 분포: `CORRELATE` 515, `REMEDIATE` 64)
- 소실 전에 스키마별 수치가 문서화된 것은 `p8_p25` 하나. 나머지 31개 스키마의 개별 일치는 미검증

### 읽기 전용 역할 (신규 볼륨)

| 확인 | 결과 |
| --- | --- |
| `10-provision-reader.sh` 실행 | 컨테이너 로그에 실행 기록과 `CREATE ROLE`·`ALTER ROLE`·`REVOKE`·`GRANT`·`ALTER DEFAULT PRIVILEGES` |
| 역할 | `intelligence_reader` LOGIN, 비슈퍼유저, `default_transaction_read_only=on` |
| 기본 권한 | `intelligence`가 만든 스키마·표에 SELECT 자동 부여 |
| `/v1/scopes` 복원 전 → 후 | 0개 → 37개(`public` + 36), 별도 GRANT 0건 |
| `/v1/incidents?schema=p8_p25&days=3650` | 9건 (`items`) |

## 해석

- 36개 스키마의 KPI 입력 내보내기 열은 원본 JSON과 일치. 소실 전 DB와 직접 비교 가능한 `p8_p25`의 9개 지표 일치; 나머지 31개 과거 스키마는 개별 일치 미검증
- 소실 전 합계 569건과 복원된 과거 목록 32개 스키마 합계 468건의 산술 차이는 101건(17.8%). 복원된 468건이 모두 소실 전의 동일 레코드였는지 미확인. 시험 종료 후 DB 변경 가능성이 있어 차이 전부를 14개 스키마의 실제 손실로 귀속 불가
- 복원 36개의 자동 처리 비율(0.0375)과 소실 전(0.0299)의 차이에는 소실 전 표본이 아닌 신규 시험 4개(`p8_p29`~`p8_p32`)의 포함이 기여(32개만 0.0321). 차이의 원인별 값은 미측정
- 교훈: 실험 DB 상태는 원시 실행 로그만으로 재현 불가. 시험 종료 시 스키마를 호스트에 내보내 보관 필요

## 한계와 위협 요인

- 복원분은 시험 종료 시점 상태. 종료 뒤 변경(승인 등)이 소실 전 DB에 있었다면 복원분에 미반영. `p8_p25` 외 일치 검증 0건
- 판정·근거·이벤트 본문 복원 불가. 판정 기반 질의(`root_cause` 등)는 복원 스키마에서 빈 값
- 이름 미상 스키마 2개와 손실 스키마별 Incident 분포는 소실 전 기록에 부재해 확인 불가
- 복원 도구 검증 시험은 합성 내보내기 형식의 통합 시험 3건과 실제 36쌍 복원 1회. 시험 데이터는 시험 코드 내 값으로 제한

## 원시 데이터

- 복원 보고: `docs/evidence/2026-12-10/schema-restore/restore-report.json`(36건 `restored`), `restore-rerun-report.json`(36건 `skipped_exists`), `restore-stdout.txt`
- KPI: `make-kpi-all.json`, `make-kpi-old-schemas-only.json`, `make-kpi-per-schema.json`, `make-kpi-p8_p25.json`, `api-kpi-all.json`, `api-kpi-p8_p25.json`, `api-scopes.json`, `api-incidents-p8_p25.json`, `api-before-restore.txt` (모두 같은 디렉터리)
- 읽기 역할: `reader-provisioning.txt`
- 시험: `lint-test.txt`
- 소실 전 기준: `docs/evidence/2026-12-09/incident-bridge/make-kpi-all.json`, `api-kpi-all.json`, `make-kpi-p8_p25.json`
- 입력 내보내기: `experiments/runs/<이름>/<이름>-logs/{export,remediation}.json` (git 제외, 수정·삭제 0건)
- 소실 증거: `docs/evidence/2026-12-10/docker-wipe/`

## 재현 명령

```bash
restore_out="$(mktemp -d "${TMPDIR:-/tmp}/schema-restore.XXXXXX")/restore-report.json"
uv run --project intelligence python experiments/tools/schema_restore.py --dry-run \
    --exclude p8_p19 --exclude p8_p19b   # 발견·정합성 점검만
uv run --project intelligence python experiments/tools/schema_restore.py \
    --exclude p8_p19 --exclude p8_p19b --out "$restore_out"
make kpi DAYS=3650 ALL=1
make kpi DAYS=3650 SCHEMA=p8_p25
make kpi DAYS=3650 SCHEMAS="<소실 전 목록 32개, make-kpi-old-schemas-only.json의 schemas>"
curl -s -H 'Authorization: Bearer local-intelligence-token' 'http://127.0.0.1:8093/v1/kpi?all_experiments=true&days=3650'
curl -s -H 'Authorization: Bearer local-intelligence-token' http://127.0.0.1:8093/v1/scopes
cd intelligence && uv run pytest -q -m integration tests/integration/test_schema_restore.py
```

## 추가 보존 조치 (2026-12-10)

- `experiments/tools/remediation_trial.py` 종료 경로에서 시험 스키마를 `pg_dump -Fc`로 `<trial>-logs/schema.dump`에 저장하도록 보완
- 검증: `p8_p25` dump 83,999 bytes, archive TOC 195 entries (`pg_restore -l`)
- 전체 실험기 run에서 자동 dump 생성은 미실행; 다음 `remediation_trial.py` 실행 시 확인 필요

재현 명령:

```bash
PYTHONPATH=experiments/tools uv run --project intelligence python -c 'from pathlib import Path; from remediation_trial import dump_schema; dump_schema("p8_p25", Path("/tmp/p8_p25.dump"))'
cat /tmp/p8_p25.dump | docker exec -i aiops-intelligence-db-1 sh -c 'cat >/tmp/p8_p25.dump && pg_restore -l /tmp/p8_p25.dump'
```

## 실제 trial 종료 경로 검증 (2026-12-11)

- `remediation_trial.py --name p40` 실주입 1회(선언 없는 runbook): `r-20261210-a4f5`, L3 VERIFIED, 사람 개입 0, 오조치 0
- 종료 시 `p40-logs/schema.dump` 자동 생성 87,748 bytes, `pg_restore -l` 목차 205 항목
- 원시: `docs/evidence/2026-12-11/final-runs/p40.json`, `p40-schema.dump`
- 한계: 정상 종료 경로만 실측, 실제 DB 복원 적재·조기 실패 경로의 실주입은 미실시(시험 대역으로만 검증)
