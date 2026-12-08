---
id: ADR-0055
title: PostgreSQL 논리 백업과 복원 검증
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- target PostgreSQL 데이터: 컨테이너 볼륨만, 손상·삭제 복구 수단 0건
- 장애 실험 반복 시 DB 상태 복원 기준점 필요
- 백업 파일만으로 복원 가능성 보장 0건

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 백업 시간 | 3.212초 | `make pg-backup` |
| 백업 크기 | 20MB (chat 6.3·orchestrator 9.5·usage 4.0) | `/backups/<timestamp>` |
| 복원 검증 | 1.760초 | `make pg-restore-check` |
| table 수 | source 9 = restored 9 | restore-check JSON |
| 보관 | 2개 (keep 7) | backup volume |
| manifest | sha256·size·시각 | `manifest.json` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 볼륨만 유지 | 손상·삭제 복구 0건 |
| 수동 pg_dump | 주기·검증·보관 정책 0건 |
| 스냅샷 | 호스트 의존, 복원 절차 별도 |
| 백업만 하고 복원 미검증 | 복원 가능성 미확인 |

## 요구사항

- 실행 중 PostgreSQL 논리 백업
- DB별 dump와 manifest
- 7개 보관·자동 삭제
- 최신 백업의 임시 DB 복원 검증
- 기존 DB 스키마·확장과 호환
- 로컬 Compose 재현

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| pg_dump 논리 | 단순, DB 재시작 0건, 선택 복원 | RPO 6시간, 전체 복원 느림 |
| pgBackRest | PITR, 압축·증분 | 설정·WAL 보관 복잡 |
| WAL-G | PITR, 오브젝트 스토리지 | 외부 저장소 의존 |
| 관리형 스냅샷 | 운영 부담 하 | 외부 클라우드 의존 |

## 선정 이유

현재 실험 DB는 작고 RPO 6시간이면 충분하다. pg_dump는 PostgreSQL 재시작·WAL 보관 없이 적용 가능하며, 복원 검증을 동일 절차로 자동화하기 쉽다. PITR 요구가 생기면 pgBackRest로 상향한다.

## 결정

- `postgres-backup` 서비스, `postgres:17-alpine`
- 6시간 주기 `pg_dump -Fc`, DB별 dump
- 최근 7개 보관
- manifest JSON: database·file·start·finish·size·sha256
- `restore-check.sh`: 최신 dump를 임시 DB에 복원, table 수 비교
- `make pg-backup`, `make pg-restore-check`

```mermaid
flowchart LR
  P[(PostgreSQL)] -->|pg_dump -Fc| B[postgres-backup]
  B --> V[(postgres-backup-data)]
  V -->|restore| T[(temporary DB)]
  T --> C[table count compare]
  C --> J[restore-check JSON]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 볼륨만 유지 | 복구 0건 |
| 하위 | L1 | 수동 pg_dump | 주기·검증 0건 |
| 대체 | L2 | pgBackRest PITR | RPO 분 단위, 설정 복잡 |
| 채택 | L3 | pg_dump + 복원 검증 | RPO 6h, 단순 |
| 상위 | L4 | WAL-G·오브젝트 스토리지 | 외부 저장소 의존 |

상향 조건: RPO 분 단위, 오프사이트 보관, 대용량 증분 백업이 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 백업 | 3.212초, 20MB |
| 복원 검증 | 1.760초 |
| table 수 | 9=9 |
| 보관 | 7 |
| manifest | 생성 |
| 서비스 | 기동 |

## 트레이드오프

- RPO 최대 6시간
- 백업 중 I/O·CPU 사용
- 로컬 볼륨 보관, 오프사이트 0건
- 암호화 0건
- 전체 복원 시간은 데이터 증가에 비례
- intelligence DB는 별도 컨테이너로 제외

## 남은 한계

- PITR·WAL 아카이브 0건
- 오프사이트·오브젝트 스토리지 0건
- 백업 암호화·접근 제어 0건
- 대용량·동시 부하 영향 미측정
- 복원 검증은 table 수만, 행 수·제약조건 전수 비교 0건
- intelligence DB 백업 0건
- 백업 실패 알림 0건

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d postgres-backup
make pg-backup
make pg-restore-check
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 백업 범위

- chat: 대화·메시지·요약·첨부
- orchestrator: Agent Run·사가 상태
- usage: 쿼터·사용량 이벤트
- intelligence DB: 별도 컨테이너, 제외
- Floci SQS·SSM: 별도, 제외

## 보관·삭제

- `BACKUP_KEEP=7`
- timestamp 역순 정렬
- 8번째부터 삭제
- 삭제 전 복원 검증 강제 0건
- 수동 삭제 금지

## 복원 등급

| 등급 | 절차 |
| --- | --- |
| L0 | dump 존재 확인 |
| L1 | manifest sha256 확인 |
| L2 | 임시 DB 복원, table 수 비교 |
| L3 | 행 수·제약·애플리케이션 smoke |
| L4 | 실제 DB 교체, 승인 |

현재 L2. 실제 DB 교체는 수동·승인.

## 모니터링

- 서비스 로그 `backup=<path>`
- manifest `finished_at`
- 복원 검증 JSON
- 실패 시 종료 코드 1
- 6시간 주기

## 검증 표

| 항목 | 결과 |
| --- | --- |
| 백업 | 3.212초 |
| 크기 | 20MB |
| 복원 | 1.760초 |
| table | 9=9 |
| keep | 7 |
| manifest | 생성 |

## 결과

- 3 DB dump
- sha256
- 복원 9=9

## 참고

- `infra/postgres/backup/README.md`
- `docs/experiments/0084-postgres-backup-restore.md`

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 정기 | 6시간 |
| 수동 | `make pg-backup` |
| 검증 | `make pg-restore-check` |
| 보관 | 7개 |
| 복원 | 임시 DB 검증 |

## 보안

- dump에 사용자·대화 데이터 포함
- 볼륨 접근 제한
- 암호화 0건
- 외부 전송 0건
- 복원 DB 접근 제한

## 제약

- RPO 6h
- 오프사이트 0건
- intelligence 제외
- 알림 0건

## 결과 요약

- 20MB, 3.212초
- 복원 1.760초
- 9=9

## 재현성

- PostgreSQL 17
- Docker Desktop macOS arm64
- Compose project aiops

## 승인

accepted.

## 명령 표

| 명령 | 용도 |
| --- | --- |
| `make pg-backup` | 1회 백업 |
| `make pg-restore-check` | 최신 복원 |
| `make pg-restore-check DB=usage` | DB 지정 |

## 실패 대응

| 증상 | 확인 |
| --- | --- |
| dump 0 | DB 연결 |
| manifest 0건 | 중단 |
| 복원 실패 | pg_restore |

## 복원 검증 상세

- 최신 timestamp
- chat 기본
- 임시 DB
- pg_restore
- table 비교

## manifest 예

DB별 항목 1개, size·sha256 포함.

## 최종

- backup 3.212s
- restore 1.760s
- 9=9

## 운영 한계

- 알림 0건
- 오프사이트 0건
- 암호화 0건
- PITR 0건

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 백업 | 3.212초 |
| 복원 | 1.760초 |
| 크기 | 20MB |

## 참고 문서

- EXP-0084
- `infra/postgres/README.md`

## 상태

- 2026-12-08 도입
- accepted

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0055 |
| 상태 | accepted |

## 완료

검증 완료.

## 결과 요약 표

| 항목 | 값 |
| --- | --- |
| 백업 | 3.212s |
| 복원 | 1.760s |
| table | 9=9 |

## 보관 확인

- timestamp 디렉터리
- manifest.json
- DB별 dump
- 7개 초과 삭제

## 결론

- 3 DB 백업
- 복원 검증
- 9=9

## 최종 확인

`make pg-restore-check` `ok=true`.

## 상태 2

accepted.

## 완료 표

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |
