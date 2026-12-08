---
id: ADR-0045
title: Tempo trace 저장·조회 — 파일 exporter에서 조회 API로 확장
status: accepted
tech: ["tempo"]
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- trace 저장이 OpenTelemetry Collector file exporter(jsonl)에 한정돼 trace_id 조회가 파일 스캔
- 실행별 산출물은 `experiments/runs/<run_id>/traces.jsonl.gz`로 남지만, 전역 trace 조회의 매번 파일 전체 스캔
- trace 파일 회전 상한 약 1GB, 백업 3개로 오래된 trace 삭제
- trace와 로그·지표를 연계 조회할 API·화면 0건

## 기존 방식

- Collector `file/traces` exporter → `infra/otel/output/traces.jsonl`
- 조회는 `trace_check.py`가 파일을 스캔
- 실행별 trace는 실행 종료 시 `traces.jsonl.gz`로 추출 (ADR-0014)
- Jaeger·Tempo는 게이트 기술, ADR-0005에서 미도입

## 측정 근거

- 현재 전역 trace 파일 124MB (`du -sh`)
- 파일 trace 1건 조회 1.18초 (124MB 파일, `trace_check.py --trace-id`)
- Tempo trace 1건 조회 0.18초 (합성 trace 1건, `tempo_trace.py`)
- Tempo `/ready` 200, OTLP HTTP 수신 200, 같은 trace 조회 성공
- 실제 서비스 trace 다량·동시 조회 지연은 미측정

## 요구사항

- trace_id로 직접 조회하는 API·도구
- 기존 실행별 파일 산출물 보존
- Collector에서 파일과 Tempo에 동시 전송
- Grafana Tempo 데이터소스로 화면 조회
- Tempo 장애 시 파일 exporter는 계속 동작
- 게이트 기술 도입 ADR·인벤토리 등재

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | Trace 저장 L0(file exporter) 유지 + L2 조회 보강(Tempo). 저장·조회 이중 경로 |
| 하위·대체 기술과 검토한 대안 | (1) file exporter 유지: 구현 0, trace_id 조회가 파일 스캔(1.18초/124MB) → 기각. (2) Jaeger all-in-one: span 트리 화면, 별도 UI·저장소, Grafana 연계 약함 → 보류. (3) Tempo: OTLP native, Grafana 기존 스택, trace_id 조회 API → 선택. (4) Elasticsearch: 게이트 기술·동기화 비용 → 미도입 |
| 상향 조건 | 실제 서비스 trace에서 p95 조회가 1초 초과 또는 보존 기간·검색 조건이 필요하면 Tempo 스케일·저장소 교체·Grafana 패널 확장. Tempo 장애가 실험 분석을 막으면 file exporter 단독 복귀 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| Tempo (선택) | OTLP native, Grafana 연계, trace_id API | 볼륨·운영 추가, 24h 보존 | 0.18초 |
| File exporter 유지 | 의존성 0, 실행별 파일 | 스캔 조회, 회전 삭제 | 1.18초 |
| Jaeger | 화면·검색 | 별도 UI·저장소 | 미측정 |
| Elasticsearch | 대규모 검색 | 게이트 기술·동기화 | 미도입 |

## 선정 이유

- `tempo` 단일 바이너리, local block storage, OTLP gRPC 수신
- Collector가 `file/traces`와 `otlp/tempo`에 동시 전송해 실행별 파일 보존과 조회 API를 함께 확보
- `experiments/tools/tempo_trace.py`가 HTTP API로 trace 1건을 조회
- Grafana provisioning에 Tempo 데이터소스 추가
- 인벤토리 `image_sha256`은 `sha256("grafana/tempo:2.6.1")`

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| Tempo 기동 | `docker compose up -d tempo` | healthy |
| `/ready` | `curl http://127.0.0.1:3200/ready` | 200 |
| OTLP 수신 | Collector 경유 합성 trace | 200 |
| trace 조회 | `tempo_trace.py <trace_id>` | 0.18초, span 1 |
| 파일 조회 | `trace_check.py --trace-id` | 1.18초 (124MB) |
| 단위 테스트 | `cd experiments && uv run --locked pytest tests/test_tempo_trace.py` | 통과 |
| 전체 검사 | `make check` | 통과 |

- 실제 서비스 trace 5종·동시 조회·보존 24시간 경계 미측정
- Tempo 장애 시 자동 폴백 시험 0건

## 트레이드오프

- trace를 파일과 Tempo에 이중 저장: 디스크·네트워크 사용 증가
- Tempo block retention 24시간: 장기 조회는 실행별 파일 의존
- Tempo 운영·이미지·볼륨 추가
- Grafana Tempo 데이터소스는 화면 조회용이며 대시보드 패널은 미구성

## 남은 한계

- 실제 서비스 trace 조회 p95·동시성 미측정
- Tempo 보존·압축·블록 크기 튜닝 0건
- 파일 exporter 제거·단일화 0건
- Tempo 장애 폴백·알림 0건
- trace 검색 조건(서비스·기간) CLI 0건

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `docker compose -f infra/compose.yaml up -d tempo otel-collector`, `curl http://127.0.0.1:3200/ready`, `uv run --project experiments python experiments/tools/tempo_trace.py <trace_id>`
- 합성 trace: Collector OTLP HTTP `POST /v1/traces`
- 환경: Docker Compose, Tempo 2.6.1, Grafana 13.3.2

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 추가 검증: 조회·검색·화면

| 항목 | 명령 | 결과 |
| --- | --- | --- |
| trace_id 조회 | `make trace-query TRACE_ID=<id>` | span 1, service `tempo-smoke` |
| 서비스 검색 | `make trace-search SERVICE=chat-api` | Tempo `/api/search` 200 |
| Grafana 데이터소스 | provisioning `uid: tempo` | 로드 |
| Grafana 패널 | `infra/grafana/dashboards/tempo.json` | TraceQL 검색 패널 1개 |
| 단위 테스트 | `pytest tests/test_tempo_trace.py tests/test_tempo_search.py tests/test_tempo_smoke.py` | 3건 통과 |
| 수신·조회 스모크 | `make tempo-smoke` | `ok=true`, span 1 |

- `tempo-search`: TraceQL 대신 `tags=service.name=<svc>` 사용하는 단순 검색
- Grafana 패널: `{}` TraceQL로 최근 1시간 trace 표시
- Tempo 24시간 보존 이후 조회: 실행별 파일 한정
- 실제 trace 검색 정확도·페이지네이션 미측정

## 운영 검증

- `make tempo-smoke`: OTLP 수신·trace 조회 동시 확인
- `make trace-search SERVICE=tempo-smoke`: 검색 API 확인
- Tempo 재기동 후 볼륨 block replay 로그로 저장 지속성 확인
- 24시간 보존 경계·장기 조회: 실행별 파일 기반 검증 필요

## 용량·보존 판단

- 24시간 보존: 실험 세션 조회 목적, 장기 분석 저장소 미해당
- 실행별 파일: 장기 보존·평가 재현 기준
- Tempo 볼륨은 block·WAL을 포함하며 부하 측정 전 디스크 여유 확인 필요.
