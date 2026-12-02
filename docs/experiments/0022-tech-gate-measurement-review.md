# EXP-0022: 기술 게이트 재평가 — 측정된 미충족과 미측정 구분

- 날짜: 2026-12-01
- Phase / 작업: Phase 15 후속 인프라 재평가 (ADR-0016)
- 코드 버전: `main` (2026-12-01)
- 관련 ADR: ADR-0005·0011·0013·0016. 새 기술·의존성 0건

## 질문

- 초기 계획의 게이트 기술 상향 조건이 실제로 측정됐는가
- "요구 없음"과 "측정하지 않음"을 구분했는가 (측정 설계의 순환성 점검)
- 지금 도입·교체할 근거가 있는 기술이 있는가

## 조건

| 항목 | 값 |
| --- | --- |
| trace 데이터 | `infra/otel/output`: `traces.jsonl` 99.7MB + 회전 3개(각 255.8~256.0MB), 합계 890MB |
| 조회 도구 | `experiments/tools/trace_check.py` (표준 라이브러리, 파일 스캔) |
| 질의 | (a) 최신 메시지 trace 트리 재구성, (b) `http.response.status_code=504` 전체 파일 검색, (c) 부모 링크 누락 검사(`--strict`) |
| 기존 측정 인용 | 큐·사가·분류는 EXP-0011·0010·0008 원시 데이터와 재현 명령 |
| 환경 | 호스트 macOS arm64, 로컬 파일 |

## 결과

### Trace 저장소 (Jaeger L1 / Tempo L2 상향 조건)

| 측정 | 값 | 판정 |
| --- | --- | --- |
| trace 1건 재구성 (355MB 2개 파일) | 5.5초, span 59개, `parent_missing=0` | 조건 (b)·(c) 미충족 |
| 부모 링크 누락 검사 (`--strict`) | 누락 0건, 종료 코드 0 | 조건 (a) 미충족 |
| 전체 890MB 속성 검색 (`http.response.status_code=504`) | 23.0초, 결과 214,122줄 | 10분 기준 미충족. 데이터 증가 시 선형 증가 |
| 단일 회전 파일 검색 | 3.6초 | — |

### 큐·사가·검색·도구

| 후보 | 측정 (기존 보고서) | 값 | 판정 |
| --- | --- | --- | --- |
| Kafka·Redis | 알림 폭증 50~2,000건/s, E2 유실·중복 | 유실 0, 그룹당 분석 1회, Worker 강제 종료 후 재개 | 측정 범위 내 미충족 |
| Temporal | 에이전트 강제 종료 후 재개 | lease 만료 → `recover --resume` 완료, 미완료 0 | 측정 범위 내 미충족 |
| Elasticsearch·pgvector·Milvus | 분류 Recall(a7-v2) | 신규 14회 0.987, 전체 67회 0.899 | **검색 Recall@10 아님 — 미측정** |
| Testcontainers | 통합 시험 준비·간섭 | Compose로 2건 1초 미만, 간섭 0건, CI 미사용 | 요구 미발생 |
| k6 | 폭증 수신 2,000건/s (자체 발진기) | 유실 0 | 측정 범위 내 미충족 |

### 검색 Recall@10 (미측정 확인)

- 현재 구현은 `find_most_similar`(Top-1)만 있고 Top-10 조회 부재. PROJECT.md §검색 지표 Recall@10 ≥ 95%는 **측정 0건**.
- Phase 2의 Precision·Recall은 "원인 후보 분류" 지표이며 과거 Incident 검색 성능과 별개. ADR-0016 초안이 두 지표 혼동.

### 자기 비판 — 측정 설계의 순환성

| 문제 | 내용 | 영향 |
| --- | --- | --- |
| 지표 혼동 | 분류 Recall 0.987을 검색 Recall로 인용 | pgvector 판정 근거가 틀림 → 미측정으로 정정 |
| 기능 부재를 요구 부재로 해석 | Incident Top-10 검색이 구현돼 있지 않아 Recall@10 측정 불가 | "요구 없음"이 아니라 "측정 불가·미측정" |
| trace UX 미검증 | 파일 조회만 측정. 다중 사용자 동시 조회·보존 정책·부분 검색 미시험 | Jaeger/Tempo 판정은 현재 도구 기준으로만 유효 |
| 네트워크 장애 미시도 | 내장 주입은 프로세스·설정 수준. 패킷 손실·DNS 지연 미시도 | Toxiproxy 조건 "재현 불가 장애" 미검증 |
| 스트레스 범위 | 큐는 2,000건/s, 채팅 부하는 1 RPS. 시스템 전체 처리량 상한은 미측정 | Kafka·k6 판정은 수신 경로 한정 |

## 해석

- **측정된 미충족**: trace 저장소(누락 0·재구성 5.5초·검색 23초), 큐(2,000/s 유실 0), 사가 재개(성공), 부하 생성기(2,000/s). 이 범위에서는 도입 근거 0건.
- **미측정(보류)**: 검색 Recall@10, trace 다중 사용자·보존 요구, 네트워크 수준 장애 주입, 채팅 경로 처리량 상한. 근거 부족이지 "필요 없음"과 별개.
- **도입 판단**: 측정된 미충족 항목은 유지, 미측정 항목은 다음 측정 전 도입 보류. 검색은 먼저 Top-10 조회와 평가셋을 만들어 Recall@10을 측정한 뒤 pgvector·Elasticsearch 여부를 결정.

## 한계와 위협 요인

- trace 검색 23초는 로컬 파일·단일 프로세스 기준. 캐시·병렬 조회를 미고려.
- 큐·사가 측정은 테스트베드 규모(단일 호스트, 알림 수천 건)에 한정.
- 분류 Recall 0.899(전체 67회)는 원인 후보 분류 지표로, 검색 성능 대체 근거와 별개.
- Recall@10 평가셋(질의-정답 Incident 쌍)은 미구축.

## 원시 데이터

- trace 측정: 셸 출력과 시간(`/usr/bin/time -p`)은 이 보고서 값으로 기록, 입력 파일 경로는 `infra/otel/output/` (git 제외)
- 기존 지표: `docs/experiments/0011-phase5-event-processing.md`, `0010-phase4-agent-safeguards.md`, `0008-phase2-root-cause.md`의 원시 데이터 경로와 재현 명령
- 통합 시험: `make up` 후 `make test-integration`

## 재현 명령

```bash
# trace 재구성·부모 링크
python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl \
  infra/otel/output/traces-2026-12-01T11-43-14.004-size.jsonl \
  --latest-root "POST /v1/conversations/{conversation_id}/messages"
python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl \
  infra/otel/output/traces-2026-12-01T11-43-14.004-size.jsonl --strict

# 전체 trace 속성 검색 (890MB)
/usr/bin/time -p python3 experiments/tools/trace_check.py infra/otel/output/traces*.jsonl \
  --attr http.response.status_code=504 | wc -l

# 검색 Recall@10 측정은 미구현 (Top-1 matcher만 존재)
rg -n "find_most_similar" intelligence/src/incident_intelligence/retrieval
```
