# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 0 — 최소 장애 실험 환경 구축 |
| 진행 중 작업 | 갭 수정 묶음 1(공용 코드·테스트 안정화, `fix/gap-shared`), P0-12·P0-13 실험 도구(`feat/p0-12-13-experiments`) |
| 다음 작업 | 갭 수정 묶음 2(정합성·계약 결정 구현) → P0-11 관측 환경 구현(ADR-0005 1단계) |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | P0-15 | `db.connection-hold` 메커니즘: 커넥션 점유 스위치 / pool 축소 / `pg_sleep` | P0-15 착수 시 비교 |
| 2 | 운영 | 원시 실험 데이터(`experiments/runs/`) 공유 위치: git 제외 유지 vs 압축 보관 | git 제외 유지, 보고서에 run_id와 재현 명령 기재 |

## 결정 기록 (최근)

| 날짜 | 결정 | 근거 |
| --- | --- | --- |
| 2026-11-27 | trace 저장소 1단계 Collector file exporter, Jaeger는 상향 조건 충족 시 | ADR-0005 |
| 2026-11-27 | ADR-0007~0010 accepted (구현·병합 완료 결정) | 각 ADR 결정 승인 절 |
| 2026-11-27 | 명명 정리: `aiops.target.*` 패키지, `aiops.target.` 설정 접두사, SSM `/aiops/target/`, 모델 별칭 `aiops-chat-*`, `CANCELLED` 유지 | `docs/guides/naming-reference.md` 결정 적용 기록 |
| 2026-11-27 | `response_model`은 llm-provider `X-Upstream-Model` 헤더로 실제 모델 기록, 메시지 `OUTCOME_UNKNOWN` 추가, `finish_reason=length`는 `INCOMPLETE` | 갭 수정 묶음 2에서 구현 |

## 인계 메모 (최신순)

- 2026-11-27 — 명명 정리 병합(PR #66 구조·식별자, #67 타입·문서, #68 시드 별칭 V3). 볼륨 삭제 없이 재기동, Floci 재생성으로 `/aiops/target/` SSM 7개 생성. `make test-integration` 통과, E2E 계산 질문 `1261` 확인. 옛 `/aip/` SSM 파라미터는 Floci 상태에 잔존(서비스 미사용)
- 2026-11-27 — 문서·ADR 정비 병합(PR #69): ADR-0005 accepted, ADR-0007~0010 accepted, 상태도·흐름도 보강, Mermaid 11개 파싱 통과, guardrails 단계 검토 행 수 검사
- 2026-11-27 — Ollama 상태 파일 공용 위치(`~/.local/state/aiops`) 이동(PR #65). 워크트리 간 `make llm-up`/`make llm-down` 교차 동작 확인
- 2026-11-27 — P0-08·P0-09 완료 기록 반영(PR #64). `INCOMPLETE` 확정량은 ADR-0008에 따라 실제 사용량 합계
- 2026-11-27 — P0-10 완료(PR #39~#43). SQS 소비 `event_id` 멱등, 청구 사용량 = max(확정 값, 이벤트 합계), 스키마 위반·미확인 예약 → DLQ
