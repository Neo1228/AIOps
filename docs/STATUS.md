# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 9 완료 → 다음 Phase 결정 |
| 진행 중 작업 | — |
| 다음 작업 | Phase 9 결과의 1순위 병목(runbook 미지원 원인 → 자동 처리율 상한) 대응 Phase 범위 결정 |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | 운영 | 원시 실험 데이터(`experiments/runs/`) 공유 위치: git 제외 유지 vs 압축 보관 | git 제외 유지, 보고서에 run_id와 재현 명령 기재 |
| 2 | Phase | 다음 Phase 1순위: runbook이 덮지 않는 원인의 자동 조치 확장 vs 첫 발생 원인의 L2 승인 축소 | runbook 확장 (EXP-0015: MTTD·확인 구간이 병목, 승인 대기 1 s 미만) |

## 결정 기록 (최근)

| 날짜 | 결정 | 근거 |
| --- | --- | --- |
| 2026-11-29 | 방향 전환: 장애 실험 연구 → AX 관점 운영 자동화(사람 개입 최소화), 장애 주입은 테스트베드 | ADR-0015, 사용자 결정 |
| 2026-11-29 | Phase 2 판정 방식 a7-v2 채택 (a4는 반복 묶음 혼합 확인용 보조 비교) | EXP-0008 갱신 절 |
| 2026-11-28 | Phase 1 완료 조건에서 담당자 검토 시간 제외 | 사용자 결정 (#96) |
| 2026-11-28 | Phase 2는 A7 규칙 기반부터, A4~A6 생략(근거 측정 예정). 2026-11-29 a4 비교 추가로 변경(ROADMAP Phase 2 계획 변경) | ROADMAP Phase 2, EXP-0006 지문 1개 |
| 2026-11-27 | trace 저장소 L0 Collector file exporter, Jaeger(L1)는 상향 조건 충족 시 | ADR-0005 |
| 2026-11-27 | ADR-0007~0010 accepted 확정 (구현·병합 완료) | 각 ADR 결정 승인 절 |
| 2026-11-27 | 명명 정리: `aiops.target.*` 패키지, `aiops.target.` 설정 접두사, SSM `/aiops/target/`, 모델 별칭 `aiops-chat-*`, `CANCELLED` 유지 | `docs/guides/naming-reference.md` 결정 적용 기록 |
| 2026-11-27 | `response_model`은 llm-provider `X-Upstream-Model` 헤더로 실제 모델 기록, 메시지 `OUTCOME_UNKNOWN` 추가, `finish_reason=length`는 `INCOMPLETE` | PR #75, ADR-0006·0008·0009 개정 |
| 2026-11-27 | S03 주입 메커니즘: usage-service 내부 커넥션 점유 스위치 `db.connection-hold` (TTL 필수), 획득 timeout은 HikariCP 기본 30s 유지 | ADR-0012 (PR #78) |
| 2026-11-27 | Java 계측: OTel Java agent + GenAI·SQS 수동 span, 지표는 Micrometer 유지 | ADR-0011 (PR #79) |
| 2026-11-27 | trace 저장 Jaeger(L1) 미도입 유지: L0(Collector file)로 P0-18 관계 확인 충족 | EXP-0006, ADR-0005 |

## 인계 메모 (최신순)

- 2026-11-30 — Phase 9 완료(EXP-0015): 장애 3건 1회 실행. 사람 개입 장애당 0.67회(수동 기준 2회), 자동 처리율 0.33, MTTR 109.2·109.8 s, 오조치 0, 무장애 오탐 0, 기동 직후 과거 장애 재감지 재발 0. 자동 처리율 상한은 runbook이 덮지 않는 원인(S06)
- 2026-11-30 — Phase 8 완료(EXP-0014): 장애당 Incident 1건, S03 반복 서명 L3 자동 조치 사람 개입 0·MTTR 92 s, S06 오조치 0(사람 호출). 감시자 기동 직후 이미 끝난 과거 장애를 신규로 감지하던 결함 수정. runbook에서 `/admin/` 금지(guardrails)
- 2026-11-30 — Phase 7 완료(EXP-0013): 상시 감시로 사람 명령 0건 감지, MTTD 46.8 s, 사람 호출 3·자동 종료 7. JVM 서비스 메모리 상한 768m·힙 75%, 배치 전 VM 가용 메모리 확인
- 2026-11-29 — 방향 전환(ADR-0015): 목표 = 감지→분류→분석→검증→조치→학습 자동화, 1차 지표 = 장애당 사람 개입 횟수·자동 처리율·MTTD·원인 확정 시간·MTTR·잘못된 자동 조치 비율·사람 호출 정밀도(ROADMAP §방향). LLM 작업 축소, 규칙 기반 자동화 우선
- 2026-11-29 — Phase 6 완료(EXP-0012): 조사 전략 재사용으로 학습한 원인 도구 호출 4.0 → 1.7, 학습하지 않은 원인 전이 0건. 지식 승인은 자동 승인으로 대체(사람 검토 0건)
- 2026-11-29 — Phase 5 완료(EXP-0011): PostgreSQL 큐 E2 유실 0·그룹당 분석 1회, E1 500/s부터 유실. Kafka·Redis 상향 조건 미충족
