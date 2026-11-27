# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 1 — 기존 반복 이슈 분석 방식 재구현 |
| 진행 중 작업 | P1-01~P1-05 분석 골격·지문·검색·검토, P1-07 평가 데이터 확대 |
| 다음 작업 | P1-06 평가기 → P1-08 기준선 보고서 |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | 운영 | 원시 실험 데이터(`experiments/runs/`) 공유 위치: git 제외 유지 vs 압축 보관 | git 제외 유지, 보고서에 run_id와 재현 명령 기재 |

## 결정 기록 (최근)

| 날짜 | 결정 | 근거 |
| --- | --- | --- |
| 2026-11-27 | trace 저장소 1단계 Collector file exporter, Jaeger는 상향 조건 충족 시 | ADR-0005 |
| 2026-11-27 | ADR-0007~0010 accepted (구현·병합 완료 결정) | 각 ADR 결정 승인 절 |
| 2026-11-27 | 명명 정리: `aiops.target.*` 패키지, `aiops.target.` 설정 접두사, SSM `/aiops/target/`, 모델 별칭 `aiops-chat-*`, `CANCELLED` 유지 | `docs/guides/naming-reference.md` 결정 적용 기록 |
| 2026-11-27 | `response_model`은 llm-provider `X-Upstream-Model` 헤더로 실제 모델 기록, 메시지 `OUTCOME_UNKNOWN` 추가, `finish_reason=length`는 `INCOMPLETE` | PR #75, ADR-0006·0008·0009 개정 |
| 2026-11-27 | S03 주입 메커니즘: usage-service 내부 커넥션 점유 스위치 `db.connection-hold` (TTL 필수), 획득 timeout은 HikariCP 기본 30s 유지 | ADR-0012 (PR #78) |
| 2026-11-27 | Java 계측: OTel Java agent + GenAI·SQS 수동 span, 지표는 Micrometer 유지 | ADR-0011 (PR #79) |
| 2026-11-27 | trace 저장 2단계(Jaeger) 미도입 유지: 1단계로 P0-18 관계 확인 충족 | EXP-0006, ADR-0005 |

## 인계 메모 (최신순)

- 2026-11-27 — Phase 0 완료: P0-16(EXP-0004 S06 5회, trace 원인 300건 전부 llm-gateway·llm-provider), P0-17(EXP-0005 회복 S03 9~12s·S06 31~36s), P0-18(EXP-0006 A1 지문 618·A2 지문 1로 S03·S06 False Merge)
- 2026-11-27 — P0-11 병합(PR #79): Java agent + 수동 GenAI·SQS span, 실제 스택 trace 92 span·부모 누락 0, Prometheus 6개 up, Grafana 대시보드. P0-15 병합(PR #78): `db.connection-hold`, EXP-0003 S03 504 재현·pending 35·회복 12s. 분석 도구 `make exp-summary … TRACES=…`(PR #77, #80)
- 2026-11-27 — 갭 수정 묶음 2 병합(PR #75): 예약 만료 정리, 결과 미확인 대사(2분), 메시지 `OUTCOME_UNKNOWN`, 재응답 상태 유지, `X-Upstream-Model`, 출력 한도 `INCOMPLETE`, 툴 대기열 상한. 통합 테스트 59개 통과, E2E `1261`·예약 `CAPTURED` 확인. EXP-0001 2차: 툴 호출 성공률 0.67(모델 인자 오류, PR #74)
- 2026-11-27 — P0-12·P0-13 병합(PR #72), P0-14 완료(EXP-0002, run `r-20261127-4e92`): 무효 입력 20건 전부 4xx, 5xx·Hikari timeout 변화 0. 공용 코드 통합·#24 해결(PR #71)
- 2026-11-27 — 명명 정리 병합(PR #66 구조·식별자, #67 타입·문서, #68 시드 별칭 V3). 볼륨 삭제 없이 재기동, Floci 재생성으로 `/aiops/target/` SSM 7개 생성. `make test-integration` 통과, E2E 계산 질문 `1261` 확인. 옛 `/aip/` SSM 파라미터는 Floci 상태에 잔존(서비스 미사용)
