# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 2 — 근본 원인 기반 반복 이슈 판별 (A) |
| 진행 중 작업 | P2-01~P2-03 trace·지표 근거와 a7 판정, P2-04 평가 데이터 재수집 |
| 다음 작업 | P2-05 Phase 2 보고서 |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | 운영 | 원시 실험 데이터(`experiments/runs/`) 공유 위치: git 제외 유지 vs 압축 보관 | git 제외 유지, 보고서에 run_id와 재현 명령 기재 |

## 결정 기록 (최근)

| 날짜 | 결정 | 근거 |
| --- | --- | --- |
| 2026-11-28 | Phase 1 완료 조건에서 담당자 검토 시간 제외 | 사용자 결정 (#96) |
| 2026-11-28 | Phase 2는 A7 규칙 기반부터, A4~A6 생략(근거 측정 예정) | ROADMAP Phase 2, EXP-0006 지문 1개 |
| 2026-11-27 | trace 저장소 1단계 Collector file exporter, Jaeger는 상향 조건 충족 시 | ADR-0005 |
| 2026-11-27 | ADR-0007~0010 accepted (구현·병합 완료 결정) | 각 ADR 결정 승인 절 |
| 2026-11-27 | 명명 정리: `aiops.target.*` 패키지, `aiops.target.` 설정 접두사, SSM `/aiops/target/`, 모델 별칭 `aiops-chat-*`, `CANCELLED` 유지 | `docs/guides/naming-reference.md` 결정 적용 기록 |
| 2026-11-27 | `response_model`은 llm-provider `X-Upstream-Model` 헤더로 실제 모델 기록, 메시지 `OUTCOME_UNKNOWN` 추가, `finish_reason=length`는 `INCOMPLETE` | PR #75, ADR-0006·0008·0009 개정 |
| 2026-11-27 | S03 주입 메커니즘: usage-service 내부 커넥션 점유 스위치 `db.connection-hold` (TTL 필수), 획득 timeout은 HikariCP 기본 30s 유지 | ADR-0012 (PR #78) |
| 2026-11-27 | Java 계측: OTel Java agent + GenAI·SQS 수동 span, 지표는 Micrometer 유지 | ADR-0011 (PR #79) |
| 2026-11-27 | trace 저장 2단계(Jaeger) 미도입 유지: 1단계로 P0-18 관계 확인 충족 | EXP-0006, ADR-0005 |

## 인계 메모 (최신순)

- 2026-11-28 — Phase 1 완료 (담당자 검토 시간은 사용자 결정으로 완료 조건 제외, #96). Phase 2 착수: A7 규칙 기반부터, A4~A6 생략 근거 측정 예정
- 2026-11-28 — 구조 감사 22건 반영 완료 (PR #100·#101·#106): 설계 문서 정합, intelligence 패키지 책임 정렬, 판정 계약 스키마, 시각·trace 파서 단일화, judgment 철자, `make eval`
- 2026-11-28 — 수치 근거 인프라 개편: 실행별 trace 추출·지표 gzip(9.36→0.44 MB/실행, ADR-0014), 게이지 기반 실행 간 대기, SSM 풀 크기 실행 중 반영·축소 실효, llm-provider JSON 로그, 스케줄러 격리. P1-09 완료(A2 eval Precision 0.629→0.769). worktree `make up` 차단
- 2026-11-28 — P1-01~P1-08 완료: A2 Precision 0.794·Recall 0.777·묶음 False Merge 0.25, eval Precision 0.629 (EXP-0007). 실행 간 잔류 영향 발견(#93, 대기 160초). 남은 항목 P1-09(#94)·P1-10(#96)
- 2026-11-27 — Phase 0 완료: P0-16(EXP-0004 S06 5회, trace 원인 300건 전부 llm-gateway·llm-provider), P0-17(EXP-0005 회복 S03 9~12s·S06 31~36s), P0-18(EXP-0006 A1 지문 618·A2 지문 1로 S03·S06 False Merge)
