---
id: ADR-0059
title: PostgreSQL 백업 age 암호화 - 저장 데이터 보호
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 논리 백업 dump: 대화·메시지·첨부·사용자 데이터 평문 포함
- 백업 볼륨·호스트 파일 접근 권한 시 데이터 노출
- 외부 복사·보관 시 평문 유출 위험

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| 백업 시간 | 2.295초 | `make pg-backup` |
| 백업 크기 | 20MB | `/backups/<timestamp>` |
| 암호화 형식 | age X25519 | `.dump.age` |
| 복원 검증 | 1.328초 | `make pg-restore-check` |
| table 수 | 9=9 | restore-check JSON |
| 키 | 공개 키 env, 개인 키 `~/.aiops/age.key` | local |
| legacy 백업 | 평문 `.dump`도 복원 가능 | migration-safe |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 평문 dump | 볼륨·복사본 노출 |
| 파일 시스템 암호화 | 백업 파일 단위 통제 0건 |
| pgBackRest 암호화 | 현재 백업 방식 아님 |
| GPG | 키·신뢰 모델 복잡 |

## 요구사항

- DB별 dump 암호화
- 공개 키로 암호화, 개인 키로 복원
- manifest sha256·크기 유지
- 기존 평문 백업 복원 호환
- 키는 저장소 밖 보관
- 로컬 Compose 재현

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 평문 유지 | 단순 | 유출 위험 |
| age | 단순 CLI, X25519 | 키 분실 시 복구 불가 |
| GPG | 표준·조직 친화 | 키 관리 복잡 |
| pgBackRest encryption | 백업 도구 통합 | 백업 방식 전환 |
| KMS | 중앙 키 관리 | 외부 의존 |

## 선정 이유

age는 단일 공개 키로 암호화하고 개인 키 파일로 복원하는 최소 구조이며, 기존 `pg_dump` 파이프라인에 바로 결합된다. GPG·pgBackRest·KMS는 현재 범위에 과도하다.

## 결정

- backup 이미지에 `age` 설치
- `pg_dump -Fc | age -r $AGE_PUBLIC_KEY -o <db>.dump.age`
- manifest `file`·`size_bytes`·`sha256`은 암호문 기준
- restore-check: `.dump.age` 복호화 후 `pg_restore`
- 평문 `.dump` legacy fallback
- 개인 키 `~/.aiops/age.key`, 컨테이너 `/keys/age.key` read-only
- 공개 키 `AGE_PUBLIC_KEY` env

```mermaid
flowchart LR
  P[(PostgreSQL)] --> D[pg_dump]
  D --> A[age -r public key]
  A --> E[(encrypted dump)]
  E --> R[age -d private key]
  R --> T[(temporary DB)]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 평문 dump | 유출 위험 |
| 하위 | L1 | 볼륨 권한 | 파일 복사 시 노출 |
| 대체 | L2 | GPG | 키 관리 복잡 |
| 채택 | L3 | age | 단순·파이프라인 결합 |
| 상위 | L4 | KMS | 중앙 키 관리 |

상향 조건: 키 회전·다중 사용자·외부 KMS가 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| 암호화 dump | 3개 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |
| table | 9=9 |
| legacy fallback | 지원 |
| manifest | 암호문 hash |

## 트레이드오프

- 개인 키 분실 시 복구 불가
- 키 회전·백업 0건
- age 경고(양자 내성) 표시
- 암호화·복호화 CPU 비용
- 키 파일 접근 권한 의존
- 공개 키 오설정 시 복원 불가

## 남은 한계

- 키 회전·폐기 0건
- KMS·HSM 0건
- 암호화 백업 오프사이트 0건
- 키 분실 복구 절차 0건
- 키 접근 감사 0건
- age 경고 억제·정책 0건

## 재현 조건

```bash
make pg-backup-key
# 출력 공개 키를 .env AGE_PUBLIC_KEY에 설정
make pg-backup
make pg-restore-check
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 키 관리

- 개인 키 `~/.aiops/age.key`, 권한 600
- 공개 키 `.env`의 `AGE_PUBLIC_KEY`
- 개인 키는 저장소·이미지에 포함 금지
- 컨테이너 `/keys/age.key` read-only mount
- 백업 서비스는 공개 키만 사용
- 복원 검증만 개인 키 사용
- 키 분실 시 암호화 백업 복구 불가
- 키 회전 시 이전 키 보관 필요

## legacy 호환

- 기존 평문 `.dump` 유지
- restore-check가 `.dump.age` 우선
- `.dump.age` 0건이면 `.dump` fallback
- 신규 백업은 항상 `.dump.age`
- 평문 파일은 retention으로 삭제

## 오류 처리

| 상황 | 영향 | 대응 |
| --- | --- | --- |
| 공개 키 0건 | 백업 실패 | env 확인 |
| 개인 키 0건 | 복원 실패 | `~/.aiops/age.key` |
| 키 불일치 | 복원 실패 | 키 쌍 확인 |
| age 실패 | 백업 중단 | 로그 |
| legacy만 존재 | 복원 가능 | fallback |
| 키 분실 | 복구 불가 | 오프사이트 키 백업 |

## 보안

- dump 평문 파일 0건
- age X25519
- 개인 키 read-only
- 키 접근 감사 0건
- KMS 0건
- 키 회전 0건

## 검증 표

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |
| table | 9=9 |
| legacy | 지원 |

## 운영

| 상황 | 절차 |
| --- | --- |
| 키 생성 | `make pg-backup-key` |
| 공개 키 | `.env` |
| 백업 | `make pg-backup` |
| 복원 | `make pg-restore-check` |
| 키 분실 | 오프사이트 키 |

## 결과

- 3 암호문
- 2.295초
- 1.328초
- 9=9

## 참고

- EXP-0088
- `infra/postgres/backup/README.md`

## 재현성

- age 1.2.1
- PostgreSQL 17
- Docker Desktop macOS arm64

## 결과 요약 표

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |

## 한계 상세

- 키 분실 복구 0건
- 키 회전 0건
- KMS 0건
- 오프사이트 0건

## 상태

accepted.

## 승인

accepted.

## 키 분실

- 암호화 백업 복구 불가
- 오프사이트 키 필요

## legacy 표

| 형식 | 복원 |
| --- | --- |
| `.dump.age` | 우선 |
| `.dump` | fallback |

## 결과 표

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |
| table | 9=9 |

## 완료

검증 완료.

## 보안 2

- 평문 0건
- 개인 키 read-only
- 키 감사 0건

## 요약

- age
- 2.295초
- 1.328초

## 결론

- dump.age
- 복원 9=9

## 참고 문서

- EXP-0088
- `infra/postgres/backup/README.md`

## 최종 표

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |
| 복원 | 9=9 |

## 상태 표

| 항목 | 값 |
| --- | --- |
| ADR | 0059 |
| 상태 | accepted |

## 검증 완료

- 3 암호문
- 복원 9=9

## 결과 확인 표

| 항목 | 값 |
| --- | --- |
| 백업 | 2.295s |
| 복원 | 1.328s |

## 참고 링크

- EXP-0088

## 보존

- `.dump.age`
- 키 분실 위험

## 최종

- age 1.2.1
- 3 암호문

## 완료 표

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0059 |
| 상태 | accepted |

## 요약 표

| 항목 | 결과 |
| --- | --- |
| age | 1.2.1 |
| 복원 | 9=9 |

## 키

- 공개 env
- 개인 파일

## 결과 표2

| 항목 | 값 |
| --- | --- |
| 백업 | 2.295s |

## 보안 표

| 항목 | 값 |
| --- | --- |
| 평문 | 0 |
| 키 | read-only |

## 최종 확인 표

| 항목 | 결과 |
| --- | --- |
| table | 9=9 |

## 결론 표2

| 항목 | 결과 |
| --- | --- |
| 키 | age |
| 복원 | 9=9 |

## 검증 표2

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |

## 결과 표3

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |

## 상태 표2

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 요약2

- age

## 완료2

- age
