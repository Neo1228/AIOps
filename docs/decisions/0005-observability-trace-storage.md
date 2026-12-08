---
id: ADR-0005
title: 관측 trace 저장소 — OpenTelemetry Collector file exporter(jsonl)와 jq 조회, Jaeger 상향 보류
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- P0-11 완료 조건 "span 연결 확인": 메시지 1건의 chat-api → agent-orchestrator → usage-service·llm-gateway → llm-provider 호출 트리와 SQS PRODUCER·CONSUMER 링크가 한 trace로 복원 필요 (target-system.md §8)
- 장애 분석 근거: S06(제공자 지연)과 S07(응답 폐기 → 결과 미확인)에서 어느 span이 지연·결과 미확인을 만들었는지 trace 단위로 판정 필요
- 실행별 산출물 보관: trace export를 `experiments/runs/<run_id>/`에 남겨 분석 Agent 입력으로 사용 (docs/guides/experiments.md 데이터 위치 규칙)
- 화면 조회 요구: 현재 미발생. 필요성은 측정 전 가정

## 기존 방식

해당 없음 — trace 저장 구성 미도입. 서비스별 health·prometheus 엔드포인트와 JSON 한 줄 로그 파일만 존재. 서비스 간 `traceparent` 전파와 SQS 메시지 속성 전파는 P0-11 범위로 미구현 (ADR-0010 남은 한계).

## 측정 근거

해당 없음 — 구현 전 (P0-11). 이 ADR의 범위: 저장 방식 선정. 상향 판정은 P0-11 완료 후 측정으로 수행.

측정 계획: S06·S07 각 3회 run, 같은 조건. run마다 메시지 1건의 trace에서 (a) 부모-자식 링크가 빠진 span 수, (b) trace 1건 재구성 소요 시간, (c) 수작업 대조 횟수를 기록. 원시 데이터는 `experiments/runs/<run_id>/`에 두고 `## 도입 결과`에 run_id를 병기.

## 요구사항

- HTTP·SQS 경계 span의 부모 연결: 정상 경로에서 부모 링크 누락 0건
- 실행별 trace 파일을 무작위 run_id 디렉터리에 저장. 시나리오 ID의 파일명·span 속성 사용 금지 (AGENTS.md R4)
- trace 1건의 span 트리를 명령 한 줄(jq)로 출력
- 게이트 기술 미사용. Jaeger·Tempo는 게이트 목록(`GATED_TECH`) 대상, 채택 ADR 없는 의존성 추가 금지 (AGENTS.md R2)
- exporter 드롭 건수를 지표로 노출해 S13(trace 일부 유실)과 실제 증상을 구분

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | Trace 저장 L0: OpenTelemetry Collector file exporter (`docs/guides/tech-adoption.md` Trace 저장 표). 채택 단계 L0 |
| 하위·대체 기술과 검토한 대안 | 하위 단계, 로그 상관만(로그의 `trace_id` 필드, span 저장 없음): S06에서 지연이 llm-gateway read timeout(504)인지 llm-provider 주입 지연인지 구분하려면 span 시작·종료 시각이 필요하나, 로그 한 줄로는 구간 시간 복원 불가 → 기각. 채택 L0: Collector file exporter(jsonl) + `debug` exporter, 조회는 jq. S07에서 `OUTCOME_UNKNOWN`을 만든 span과 응답 폐기 구간을 jq 한 줄로 대조 가능. 동급 대체, Tempo(L2): Grafana·Loki 연계 인프라 추가, 게이트 기술 → 미도입. 상향 후보, Jaeger all-in-one(L1): span 트리 화면을 제공하나 게이트 기술이고 화면 조회 요구 미발생 → L0로 span 연결이 확인되지 않을 때만 상향 |
| 상향 조건 | L0 → L1(Jaeger): P0-11 완료 후 S06·S07 측정 run 6회 중 하나 이상에서 (a) 부모 링크가 빠진 span 1건 이상(HTTP·SQS 경계 포함), 또는 (b) trace 1건 재구성에 jq 외 수작업 대조 1회 이상, 또는 (c) trace 1건 재구성 10분 이상. 상향 시 `tech: [jaeger]`를 추가하는 새 ADR로만 도입. L1 → L2(Tempo): 지표·로그와 trace의 연계 질의 요구가 측정으로 확인될 때 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| OTel Collector file exporter(jsonl) + jq (선택, L0) | 게이트 기술 미해당. 실행별 파일로 `experiments/runs/` 규칙과 일치, 분석 Agent 입력으로 바로 사용 | 화면 조회 미제공. 부모 링크 판정을 jq 스크립트가 담당 | 미측정 (P0-11) |
| `debug` exporter (콘솔) 병행 | 구현 중 span 누락을 파일 export 전에 확인 | 운영 데이터 아님, 로그 용량 증가 | 미측정 (P0-11) |
| Jaeger all-in-one (상향 후보) | span 트리 화면, 검색 | 게이트 기술(`jaeger`), 컨테이너 추가 | 미측정 |
| Tempo (상향 후보) | Grafana 연계 | 게이트 기술, Grafana·저장소 추가 | 미해당 |
| 로그 상관만 (하위 단계) | 구현 비용 0 | span 구간 시간 복원 불가 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| file exporter 우선 | 실행별 산출물 규칙과 맞고, 게이트 기술 없이 span 연결을 검증 가능. 단계 검토의 하위 단계 기준을 충족하는 가장 낮은 단계 |
| `debug` exporter 병행 | 파일 export 전에 콘솔에서 span 누락 확인 |
| jq 조회 | 조회 도구 추가 없이 `parent_span_id` 링크로 트리 재구성. 질의 명령은 실험 보고서에 재현 명령으로 기록 |
| Jaeger 보류 | 측정 없이 상향 금지 (tech-adoption.md 상향 근거 규칙). 화면 조회 요구 미발생 |

## 도입 결과

해당 없음 — 구현 전 (P0-11). 구현 후 측정 결과와 run_id를 이 절에 기록.

## 트레이드오프

- 조회가 화면이 아닌 파일과 jq이므로 분석 절차의 수작업 비중 증가
- file exporter 버퍼 드롭 시 span 유실 가능. 드롭 지표를 노출해 S13 근거와 혼동 방지
- 실행 수 증가 시 디렉터리 스캔 비용 증가. 인덱스 미구축

## 남은 한계

- 부모 링크 판정 규칙(예: `process model-usage-events` 소비 span의 링크 속성)은 P0-11 구현 후 확정
- Jaeger·Tempo 화면 조회 미검증
- 측정 표본 6회는 같은 조건의 비교용이며 일반화 불가

## 재현 조건

- Collector 설정: `infra/otel/collector.yaml` (file exporter → `infra/otel/output/traces.jsonl`, `debug` exporter, 자체 지표 :8888)
- trace 트리 조회: `python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl --latest-root "POST /v1/conversations/{conversation_id}/messages" --follow-links --strict` (표준 라이브러리, jq 대체)
- 계측 방식: ADR-0011. 상향 판정용 S06·S07 측정 run은 미실시

## 결정 승인

소유자 결정 (2026-11-27): stage 1(Collector file exporter, jq) 채택. Jaeger 상향은 측정 뒤 새 ADR로만 진행

## 개정 (2026-11-27): 2단계 상향 판정

- 판정: 2단계(Jaeger) 미도입 유지
- 근거: 1단계(file exporter + `trace_check.py`·`aiops_experiments.analysis.traces`)로 서비스 경유 순서, SQS 발행→소비 연결, 단계별 원인 span 집계 확인 (EXP-0004·0006)
- 재검토 조건: Phase 1 이후 trace 조회 빈도 증가로 스크립트 조회 비용이 분석 시간의 병목이 되는 경우

## 개정 (2026-11-28): 실행별 trace 보관 구현

- 요구사항 "실행별 trace 파일을 run_id 디렉터리에 저장"의 미구현 확인: Collector 설정 주석의 실행기 복사 주장과 달리 복사 코드 0건, 전역 파일은 회전 상한 약 1 GB(약 170회분) 초과 시 과거 실행 삭제
- 구현: 실행 종료 시 실행 구간 span만 `experiments/runs/<run_id>/traces.jsonl.gz`로 추출, 기존 실행 보충 도구, Collector 설정 주석 정정 → [ADR-0014](0014-run-artifact-retention.md)
- 2단계(Jaeger) 판정 유지: 실행별 파일 적재 0.06 s(ADR-0014 도입 결과)

## 개정 (2026-12-08): Tempo 조회 보강

- 판정: 파일 exporter(L0) 유지 + Tempo(L2) 조회 경로 추가 (ADR-0045)
- 근거: trace 1건 조회 Tempo 0.18초 vs 파일 1.18초(124MB), OTLP 수신·`/ready` 확인
- 유지: 실행별 `traces.jsonl.gz` 산출물은 파일 exporter 의존
- 재검토: 실제 서비스 trace p95·보존 기간이 요구를 넘으면 파일 exporter 단일화 또는 Tempo 저장소 확장
