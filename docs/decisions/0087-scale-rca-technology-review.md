---
id: ADR-0087
title: 공개 RCA 벤치마크 결과에 따른 대표 원인 선정 개선 제안과 도입 후보 기술(Neo4j·LangGraph·Langfuse·DeepEval·Toxiproxy·MCP·LLM 재순위) 보류
status: proposed
tech: [neo4j, langgraph, langfuse, deepeval, toxiproxy, mcp, llm-sdk]
date: 2026-12-12
phase: Phase 17
supersedes:
---

## 문제

- EXP-0114: RCAEval 735건(레이블된 근본 원인 서비스)에서 현재 대표 원인 선정 로직의 Top-1 0.050(무작위 0.046), Coverage 0.10. 지표 전용 사례의 후보 생성 불가, 자원 포화 감지 불가
- 사용자 제안 기술 중 RCA에 관련된 것(Neo4j·그래프 탐색, LangGraph·멀티 에이전트, Langfuse·DeepEval, Toxiproxy, MCP)과 LLM 재순위의 도입 근거 판단 필요
- R2: 위 기술은 `GATED_TECH`. 이 ADR은 `proposed`이며 Compose·서비스 코드·의존성 변경 0건 (실험 도구만 일회용 컨테이너·PEP 723 방식으로 사용)

## 기존 방식

| 항목 | 현황 | 근거 |
| --- | --- | --- |
| 대표 원인 선정 | 감지 신호(지연·오류율·풀 포화·timeout) → trace 근거 후보 → 서명 순위(포화 → 오류 → 지연) | `monitoring/domain/fault_correlation.py`, ADR-0070·0078 |
| 의존 위상 | 온톨로지 TOML 개체 57개, 의존 탐색 메모리 BFS·재귀 CTE | ADR-0078, EXP-0109 |
| LLM 사용 | 정규화·순위·검증은 일반 코드(R5), LLM은 Investigation 보조 | AGENTS.md R5 |

## 측정 근거

원시 데이터: `docs/evidence/2026-12-12/scale-rca/`, 보관소 `~/.local/state/aiops/evidence-archive/scale-rca/`. 보고서: EXP-0114.

| 항목 | 측정 |
| --- | --- |
| 현재 로직 (735건) | Top-1 0.050, Top-3 0.060, MRR 0.055, Coverage 0.10 (무작위 Top-1 0.046) |
| 지표 이탈 점수 기준선 | Top-1 0.207, Top-3 0.778, 사례당 CPU 약 102 ms, p95 435 ms |
| 자원 감지 + 지표 폴백(제안, 임계는 train 선택) | train Top-1 0.434, eval Top-1 0.253, Coverage 0.84, 일반화 격차 큼 |
| 그래프 전파 규칙 (trace 120건) | Top-1 쌍 차이 +0.008(−0.025~+0.050), 이득 0 |
| Neo4j vs 메모리 BFS | 실제 TT 26노드 p50 5.9 ms vs 0.0017 ms, 합성 4,928노드 339 ms vs 2.2 ms, 컨테이너 535 MiB |
| LLM 재순위 (eval 99건, 119호출) | Top-1 +0.081(−0.010~+0.172), 1위 반복 일치 20/20, 사례당 약 $0.00008(가정 가격) |

## 요구사항

| 요구 | 기준 | 근거 |
| --- | --- | --- |
| 근거 있는 도입 | 정확도·비용·안정성 종합 증거 | R3, R13 |
| 단계적 도입 | 하위 기술부터 한계 측정 | `docs/guides/tech-adoption.md` |
| 컨테이너 증가 억제 | 정당화 없는 신규 서비스 금지 | ADR-0081 |

## 단계 검토

| 단계 | 기술 | 검토 결과 | 상향 조건 |
| --- | --- | --- | --- |
| L0 **현재** | 메모리 BFS·규칙 기반 순위(일반 코드) | 유지·개선 우선. 정확도 개선은 코드 수정(폴백·자원 신호)으로 가능, 기술 도입 불필요 | — |
| L1 하위 | PostgreSQL 재귀 CTE | 이미 보유. EXP-0109 합성 30만 노드 p95 2.3 ms. 그래프 이득 자체가 0(EXP-0114) | 노드 100,000 이상 또는 변경 이력 질의 요구 + CTE p95 100 ms 초과 |
| L2 상위 | Neo4j | **보류**. 정확도 이득 0, 지연 불리(5.9 ms vs 0.0017 ms), 컨테이너 +1 | L1 한계 도달 + 그래프 규칙의 정확도 이득이 독립 입증 |
| 하위: 순차 코드 | 동기 파이프라인(현재) | 유지. 지연 p99 5.0 s, 단일 단계(trace 적재)가 96%, 실패 재개 필요 0건 | 사례당 LLM·도구 호출 약 10단계 이상 또는 지연 수십 초 |
| 상위: LangGraph·멀티 에이전트 | 상태 그래프 오케스트레이션 | **보류**(구축·측정 안 함, 분포 근거만) | 위 조건 + 체크포인트 재개 필요 사례 관측 |
| 하위: 자체 JSONL·평가기 | 결정적 채점 | 유지. 735건 채점 1.8 s | 다단계 에이전트 호출 수천 건, 서술형 LLM 판정 채점 |
| 상위: Langfuse·DeepEval | LLM 추적·판정 평가 | **보류**(구축 안 함) | 위 조건 |
| 상위: Toxiproxy | 통제 네트워크 주입 | 이 데이터로 측정 불가, 보류 | delay·loss 가설 능동 검증이 필요하고 수동 Top-1이 0.2 이하 유지 |
| 상위: MCP 사례 조사 도구 | 외부 에이전트 도구 면 | 신규 도입 0건(기존 카탈로그 서버 보유) | 외부 에이전트가 사례 조사에 직접 접속 필요 |
| 상위: LLM 재순위 | `gpt-4o-mini` 1호출/사례 | **보류**. 이득 구간이 0 포함, 호출 119회 규모의 시험 | 더 큰 표본(수백 건)에서 쌍 차이 하한이 0 초과 + 후보 재현율 확인 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 코드 개선(감지 폴백·자원 신호·상위 k 반환) | 컨테이너 0, 정확도 직접 향상 | eval 일반화 격차, 지연 증가(trace 적재) | Top-1 0.050 → 0.351 (전체, eval 0.253) |
| Neo4j | 임의 깊이 질의 표현력 | 컨테이너 +1, 작은 그래프에서 지연 불리 | 이득 0 |
| LangGraph·Langfuse·DeepEval·Toxiproxy | 대규모·다단계에서 구조적 이점 | 현 규모에서 이점 0 | 구축 안 함, 분포 근거만 |
| LLM 재순위 | 사례당 약 $0.00008(가정), 구현 단순 | 이득 불확실, 지연 +1.3 s, 외부 의존 | Top-1 +0.081(구간 0 포함) |

## 선정 이유

1. 격차의 큰 부분은 로직 구조(지표 전용 사례 후보 부재, 자원 신호 부재)라 기술 도입이 아니라 코드 개선으로 먼저 축소 가능. 가장 비용 효율 높은 단일 요소는 지표 이탈 점수(CPU 약 26 ms 추가로 Top-3 0.78)
2. 그래프 탐색의 정확도 이득이 측정되지 않았고 지연이 불리해 Neo4j는 근거 부재
3. 오케스트레이션·관측 도구는 현 데이터의 단계 수·호출 수에 구조적 필요 0
4. LLM 재순위는 소규모 시험에서 이득이 구간 안에 0을 포함해 채택 근거가 아님
5. 따라서 **모든 후보 기술 보류**, 손익분기 조건 기록. 정확도 개선은 별도 구현 작업으로(이 ADR 범위 밖)

## 도입 결과

- 서비스 코드 변경: `fault_correlation.ranked_signatures` 1개 추가(`choose_primary`가 이를 사용, 동작 동일, 테스트 2건 추가). 기술 도입 변경 0건
- 산출물: `experiments/tools/scale_rca_{download,convert,run,report,graph,graph_neo4j,llm}.py`, 평가기 `--rca-rankings`(`rca_ranking.py`·`rca_files.py`·`evaluate_rca.py`, 테스트 8건), 정답 TSV `evaluation/external/rcaeval/labels.tsv`
- 측정 객체 정리: `nrv-scalerca-neo4j` 컨테이너·이미지 제거, 임시 DB 0건

## 트레이드오프

- 보류의 비용: 근거가 쌓이면 그때 구축 비용 발생. 대신 이득 없는 컨테이너·의존성 회피
- 코드 개선 우선의 비용: 자원 신호는 eval에서 일반화 격차(0.434 → 0.253) 위험, 결함별 임계 재검토 필요

## 남은 한계

- 도메인 수준 오프라인 재생(실제 파이프라인 전체 아님), 호스트 load 27~48 환경 지연, 단일 실행·표본 120건(trace)·99건(LLM)
- LangGraph·Langfuse·DeepEval·Toxiproxy·MCP는 구축·측정 미실시(분포 근거만). 다른 데이터셋(OpenRCA 등)·BARO 재현 미실시
- LLM 가격은 가정(공시 가격표 재확인 실패)

### 재검토 조건 (트리거)

| 트리거 | 기준 | 현재 값 | 다음 단계 |
| --- | --- | --- | --- |
| 그래프 규모 | 의존 노드 100,000 이상 또는 재귀 CTE p95 100 ms 초과 | trace 복원 26노드, CTE 합성 30만 노드 p95 2.3 ms | Neo4j 동일 하네스 재측정 |
| 에이전트 단계 수 | 사례당 호출 약 10단계 이상, 지연 수십 초, 재개 필요 사례 | LLM 1호출, 지연 p99 5.0 s | LangGraph 소규모 구축·측정 |
| 평가 규모 | 다단계 에이전트 호출 수천 건 추적 필요 | LLM 호출 119건 | Langfuse·DeepEval 비교 |
| LLM 재순위 | 수백 건에서 쌍 차이 하한 > 0 | 99건, 하한 −0.010 | accepted 후보로 상향 |

## 재현 조건

- 코드 버전: 커밋 전 작업 트리
- 환경: macOS arm64, `neo4j:5.26-community`(일회용, 1 GiB), 호스트 load average 27~48

```bash
# EXP-0114 재현 명령 절 참조
uv run --project intelligence python experiments/tools/scale_rca_graph.py --out /tmp/rca/graph.jsonl --dump-edges /tmp/rca/edges.json
```
