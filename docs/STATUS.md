# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 방향 전환(ADR-0015) → 7 감지·분류 자동화 |
| 진행 중 작업 | Phase 7 작업 분해 |
| 다음 작업 | Phase 7: 수동 절차 기준선(사람 명령 수·소요 시간) |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | 운영 | 원시 실험 데이터(`experiments/runs/`) 공유 위치: git 제외 유지 vs 압축 보관 | git 제외 유지, 보고서에 run_id와 재현 명령 기재 |

## 결정 기록 (최근)

| 날짜 | 결정 | 근거 |
| --- | --- | --- |
| 2026-11-29 | 방향 전환: 장애 실험 연구 → AX 관점 운영 자동화(사람 개입 최소화), 장애 주입은 테스트베드 | ADR-0015, 사용자 결정 |
| 2026-11-29 | Phase 2 판정 방식 a7-v2 채택 (a4는 반복 묶음 혼합으로 보조) | EXP-0008 갱신 절 |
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

- 2026-11-29 — 방향 전환(ADR-0015): 목표 = 감지→분류→분석→검증→조치→학습 자동화, 1차 지표 = 사람 개입 횟수·자동 처리율·MTTD·MTTR. LLM 작업 축소, 규칙 기반 자동화 우선
- 2026-11-29 — Phase 6 완료(EXP-0012): 조사 전략 재사용으로 학습한 원인 도구 호출 4.0 → 1.7, 학습하지 않은 원인 전이 0건. 지식 승인은 자동 대역(사람 검토 0건)
- 2026-11-29 — Phase 5 완료(EXP-0011): PostgreSQL 큐 E2 유실 0·그룹당 분석 1회, E1 500/s부터 유실. Kafka·Redis 상향 조건 미충족
- 2026-11-29 — Phase 4 완료: Ollama 문맥 창 절단(2,048) 해소로 safe 정확도 0 → 0.50(확정 정밀도 1.00). 프로젝트 Ollama 전용 포트 11435(다른 프로젝트 세션 충돌). Phase 5 착수
- 2026-11-29 — Phase 4(EXP-0010): 근거 누락 시 잘못된 확정 A0 1.00 → safe 0.00, 공개 4/4, 복구 1/1. safe 과잉 보류(장애 없음 정답 0건) → P4-06. 분석 LLM은 호스트 Ollama 직접
