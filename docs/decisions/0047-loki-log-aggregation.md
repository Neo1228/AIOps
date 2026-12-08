---
id: ADR-0047
title: Loki 로그 집계 — Docker 로컬 로그에서 중앙 LogQL 조회로
status: accepted
tech: ["loki"]
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 서비스 로그가 stdout·Docker 로그에만 남아 컨테이너 재생성 시 사라짐
- 여러 컨테이너의 trace_id 로그 일괄 조회 불가로 장애 분석이 컨테이너별 `docker logs` 반복
- 로그 보존 기간·검색 조건·Grafana 연계 0건
- 실험 분석은 실행별 파일 로그에 의존하지만, 운영 중 즉시 조회할 중앙 저장소 부재

## 기존 방식

- Java·Python 서비스가 JSON 한 줄 로그를 stdout에 기록
- `docker compose logs <service>`, `docker logs <container>`로 조회
- 컨테이너 재생성 시 로그 유실
- Grafana는 Prometheus·Tempo 데이터소스만 보유

## 측정 근거

- Docker 로그 grep 1건 0.09초 (`docker logs aiops-tool-runtime-1 | grep`)
- Loki LogQL 1건 0.08초 (`loki_query.py`, tool-runtime 서비스)
- Loki `/ready` 200, Promtail Docker target 수집 확인
- 서비스 5종 동시 조회·보존 24시간 경계 미측정

## 요구사항

- Docker Compose 서비스 로그를 중앙 Loki로 수집
- Grafana에서 서비스별 로그 조회
- trace_id·run_id 포함 JSON 로그 원문 보존
- 기존 stdout 로그 형식 불변
- 24시간 보존, 로컬 127.0.0.1 바인딩
- Docker socket은 읽기 전용

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | Loki L1: 단일 바이너리 로그 저장 + Promtail Docker 수집 |
| 하위·대체 기술과 검토한 대안 | (1) Docker logs 유지: 지연 0.09초, 컨테이너 수명·교차 조회 한계 → 기각. (2) 파일 로그 + grep: 실행별 분석에는 충분하나 실시간·다중 서비스 조회 불가 → 보류. (3) Elasticsearch: 게이트 기술·인덱싱 비용, 로그량에 과잉 → 미도입. (4) Loki: 라벨 기반 저비용 저장·Grafana 연계·LogQL → 선택 |
| 상향 조건 | 로그량이 디스크 한계를 넘거나 구조화 메트릭 질의가 필요하면 Loki 스케일·오브젝트 스토리지·OpenSearch 검토. 인증이 필요하면 reverse proxy·OIDC 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| Loki + Promtail (선택) | 저비용 라벨 인덱스, Grafana, LogQL | 라벨 카디널리티·저장 운영 | 0.08초 |
| Docker logs | 의존성 0 | 수명·교차 조회 한계 | 0.09초 |
| 파일 로그 | 실행별 보존 | 실시간 중앙 조회 불가 | 미해당 |
| Elasticsearch | 전문 검색 | 게이트 기술·비용 | 미도입 |

## 선정 이유

- Loki filesystem storage·TSDB index, 24시간 retention
- Promtail `docker_sd_configs`로 Compose 프로젝트 컨테이너 로그 수집
- Docker socket 읽기 전용, Promtail positions 볼륨으로 재시작 중복 방지
- Grafana Loki datasource `uid: loki`, 로그 대시보드
- `loki_query.py`가 LogQL 결과를 CLI로 평탄화

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| Loki 기동 | `docker compose up -d loki promtail` | healthy |
| `/ready` | `curl` | 200 |
| 로그 수집 | tool-runtime 요청 후 조회 | 1건 |
| LogQL | `{service="tool-runtime"}` | trace_id 포함 JSON |
| CLI | `make log-query QUERY='{service="tool-runtime"}'` | 0.08초 |
| Docker logs | 같은 로그 grep | 0.09초 |
| Grafana | datasource `loki`, `logs.json` | 로드 |
| 단위 테스트 | `pytest tests/test_loki_query.py` | 통과 |
| 전체 검사 | `make check` | 통과 |

- 5개 서비스 동시 조회·라벨 카디널리티·24h 보존 경계 미측정

## 트레이드오프

- Loki·Promtail 컨테이너·볼륨 추가, 메모리·디스크 사용
- Docker socket 마운트는 호스트 Docker 접근과 동등 (읽기 전용 제한)
- 라벨 카디널리티 관리 필요
- 24시간 보존, 장기 보관은 실행별 파일 로그 의존
- Promtail은 로그 시작 시점 이후만 수집

## 남은 한계

- 로그량·카디널리티·보존 24h 경계 미측정
- 인증·TLS 0건
- Loki 장애 폴백·알림 0건
- TraceQL·LogQL 연계 패널 0건
- 실행별 파일 로그와 Loki 중복 저장

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `docker compose -f infra/compose.yaml up -d loki promtail`, `make log-query QUERY='{service="tool-runtime"}'`
- 설정: `infra/loki/loki.yaml`, `infra/loki/promtail.yaml`
- Grafana: `uid: loki`, `infra/grafana/dashboards/logs.json`
- 환경: Docker Compose, Loki 3.4.2, Promtail 3.4.2

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 운영 검증

- Loki `/ready` 200, Promtail Docker target 로그로 수집 확인
- tool-runtime 로그 1건 조회, `service` 라벨·`trace_id` 원문 확인
- `make log-query`는 LogQL을 그대로 받아 JSON 엔트리로 평탄화
- Grafana `logs.json`은 서비스 변수·로그 패널 1개
- 24시간 보존은 Loki compactor 설정, 장기 보관은 실행별 로그 파일

## 운영 한계

- Loki·Promtail 장애와 서비스 stdout 로그 기록 독립
- 다만 Loki 장애 중 조회는 불가
- Promtail positions 볼륨 손실 시 중복 수집 가능
- Docker socket 접근은 호스트 Docker 권한과 동등
- 로그 라벨 카디널리티 증가는 Loki 메모리·성능 저하

## 로그 조회 운영 기준

- 조회 기본 시간 범위 60분, limit 100
- 서비스 선택은 라벨 `service`, trace_id는 본문 필터
- 오류 로그는 `OUTCOME_UNKNOWN`·`ERROR` 문자열 필터
- Grafana Explore에서 동일 LogQL 사용
- CLI 결과는 JSON 엔트리 배열, timestamp는 나노초 문자열
- 24시간 이전 로그는 실행별 파일에서 조회

## 스모크 결과

- `make loki-smoke`: `/ready` 200, 라벨 4종, stream 1
- `make log-query`: JSON 엔트리 평탄화
- tool-runtime 로그의 `service` 라벨·trace_id 보존
- Grafana datasource·dashboard provisioning
- 24시간 보존·장기 파일 보관 분리

## 검증 항목

| 항목 | 기대 |
| --- | --- |
| `/ready` | 200 |
| 라벨 | 4종 |
| 로그 | 서비스 1건 이상 |
| trace_id | 본문 보존 |
| Promtail | Docker target 1건 이상 |
| Grafana | datasource·dashboard |

## 보존 판단

- Loki 24시간: 장애 대응 중 즉시 조회
- 실행별 파일: 실험 재현·장기 분석
- 로그 형식은 stdout JSON과 동일
- 장기 보존 확장은 별도 ADR

## 결과 요약

- 로그 조회가 컨테이너 단위에서 서비스 라벨 단위로 확장
- trace_id·run_id로 Tempo trace와 로그 대조 가능
- 조회 지연은 Docker logs와 유사 (0.08초 vs 0.09초), 이점은 중앙 보존·교차 조회
- Promtail·Loki 장애는 서비스 로그 기록과 독립
- 24시간 보존과 실행별 파일 보관의 역할 분리
- 라벨 카디널리티 관리 규칙 수립

## 결론

로그 중앙 조회·보존 요구를 충족한다. 지연 이득은 없으나 교차 서비스 조회가 도입 근거다. 카디널리티·용량·인증은 후속 측정 대상이다.

## 후속 검증

- 라벨 카디널리티 한계 측정
- 5개 서비스 동시 조회 p95
- 디스크 사용량·보존 경계
- 인증·TLS 적용

## 부록

- Loki 구성·조회·보존 상세는 본 문서와 `infra/loki/README.md` 참조.
