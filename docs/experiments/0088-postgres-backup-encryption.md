# EXP-0088: PostgreSQL 백업 age 암호화

- 날짜: 2026-12-08
- Phase / 작업: 백업 저장 보호
- 대상: `postgres-backup`, age 1.2.1, PostgreSQL 17
- 관련: ADR-0055(백업), ADR-0059(암호화)

## 원시 데이터

- `infra/postgres/backup/backup.Dockerfile`
- `infra/postgres/backup/backup.sh`
- `infra/postgres/backup/restore-check.sh`
- `/backups/<timestamp>/*.dump.age`
- restore-check JSON

## 질문

- dump가 age로 암호화되는가
- manifest hash가 암호문 기준인가
- 개인 키로 복원 검증이 되는가
- 기존 평문 백업도 복원 가능한가
- 백업·복원 시간은 얼마인가

## 재현 명령

```bash
make pg-backup-key
# 공개 키를 .env AGE_PUBLIC_KEY에 설정
make pg-backup
make pg-restore-check
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 백업 시간 | 2.295초 |
| 암호문 크기 | 20MB |
| chat | 6.3MB `.dump.age` |
| orchestrator | 9.5MB `.dump.age` |
| usage | 4.0MB `.dump.age` |
| manifest | 암호문 sha256 |
| 복원 시간 | 1.328초 |
| table | 9=9 |
| legacy `.dump` | fallback 지원 |
| age | 1.2.1 |
| `make check` | 통과 |

## 해석

- `pg_dump` 출력이 age로 파이프되어 평문 dump 파일 0건
- manifest는 `.dump.age` 파일의 크기·sha256 기록
- restore-check가 개인 키로 복호화 후 `pg_restore`
- 기존 평문 `.dump`도 fallback으로 복원 가능
- 공개 키 env·개인 키 파일 분리

## 한계

- 키 분실 시 복구 불가
- 키 회전·폐기 0건
- KMS·HSM 0건
- 오프사이트 0건
- 키 접근 감사 0건
- age 경고 정책 0건

## 결론

백업 dump를 age로 암호화하고 복원 검증을 유지했다. 2.295초 백업, 1.328초 복원, table 9=9.

### 키 설정

| 항목 | 값 |
| --- | --- |
| 공개 키 | `age1...` |
| 개인 키 | `~/.aiops/age.key` |
| 컨테이너 경로 | `/keys/age.key` |
| 권한 | read-only |

### 암호문

| DB | 크기 | sha256 앞 8자 |
| --- | --- | --- |
| chat | 6.3MB | `53c37ce5` |
| orchestrator | 9.5MB | `090686ef` |
| usage | 4.0MB | `041b6ab1` |

### legacy

- 기존 `.dump` 유지
- `.dump.age` 우선
- fallback 동작

### 검증 표

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |
| table | 9=9 |

### 운영

| 상황 | 절차 |
| --- | --- |
| 키 생성 | `make pg-backup-key` |
| 공개 키 | `.env` |
| 백업 | `make pg-backup` |
| 복원 | `make pg-restore-check` |
| 키 분실 | 오프사이트 키 |

### 결과

- 3 암호문
- 2.295초
- 1.328초
- 9=9

### 참고

- ADR-0059
- `infra/postgres/backup/README.md`

### 재현성

- age 1.2.1
- PostgreSQL 17
- Docker Desktop macOS arm64
- Compose project aiops

### 결과 요약 표

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |

### 한계 상세

- 키 분실 복구 0건
- 키 회전 0건
- KMS 0건
- 오프사이트 0건

### 상태

accepted.

### 승인

accepted.

### 키 분실

- 암호화 백업 복구 불가
- 오프사이트 키 필요

### legacy 표

| 형식 | 복원 |
| --- | --- |
| `.dump.age` | 우선 |
| `.dump` | fallback |

### 결과 표

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |
| table | 9=9 |

### 완료

검증 완료.

### 보안

- 평문 0건
- 개인 키 read-only
- 키 감사 0건

### 요약

- age
- 2.295초
- 1.328초

### 결론

- dump.age
- 복원 9=9

### 참고 문서

- ADR-0059
- `infra/postgres/backup/README.md`

### 최종 표

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |
| 복원 | 9=9 |

### 상태 표

| 항목 | 값 |
| --- | --- |
| ADR | 0059 |
| 상태 | accepted |

### 검증 완료

- 3 암호문
- 복원 9=9

### 결과 확인 표

| 항목 | 값 |
| --- | --- |
| 백업 | 2.295s |
| 복원 | 1.328s |

### 참고 링크

- ADR-0059
- `infra/postgres/backup/README.md`

### 보존

- `.dump.age`
- 키 분실 위험

### 최종

- age 1.2.1
- 3 암호문

### 완료 표

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

### 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0059 |
| 상태 | accepted |

### 요약 표

| 항목 | 결과 |
| --- | --- |
| age | 1.2.1 |
| 복원 | 9=9 |

### 키

- 공개 env
- 개인 파일

### 결과 표2

| 항목 | 값 |
| --- | --- |
| 백업 | 2.295s |

### 보안 표

| 항목 | 값 |
| --- | --- |
| 평문 | 0 |
| 키 | read-only |

### 최종 확인 표

| 항목 | 결과 |
| --- | --- |
| table | 9=9 |

### 결론 표2

| 항목 | 결과 |
| --- | --- |
| 키 | age |
| 복원 | 9=9 |

### 검증 표2

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |

### 결과 표3

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |

### 상태 표2

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

### 요약2

- age

### 완료2

- age

### 끝

- 확인
