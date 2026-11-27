---
id: ADR-0003
title: LLM 백엔드 — 호스트 Ollama 로컬 모델과 llm-provider 프록시
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- target 에이전트 실행에 실제 LLM 응답(툴 호출 포함) 필요
- 장애 실험의 같은 조건 반복 가능성 필요
- 외부 제공자 장애(지연·오류·응답 유실) 주입 지점 필요

## 기존 방식

해당 없음 — 첫 구성.

## 측정 근거

EXP-0001 (`docs/experiments/0001-llm-provider-baseline.md`, run_id `r-20261127-fec3`, 조합별 10회 순차 요청). 원시 데이터: `experiments/runs/r-20261127-fec3/`. 재현 명령: EXP-0001 `## 재현 명령`. 툴 호출 성공률은 미측정 (측정 스크립트 확장 전).

## 요구사항

- 비용 0, API 키 불필요
- OpenAI Chat Completions 호환 API와 툴 호출 지원
- 같은 입력의 출력 편차 최소화 (temperature 0, 고정 seed)
- 실제 모델 호출 앞뒤의 장애 주입 지점

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | LLM L0: 로컬 Ollama (기술 단계표 LLM) |
| 하위·대체 기술과 검토한 대안 | 결정적 내장 응답 서버: 장애 주입 단위 테스트에는 충분하지만, 실제 지연 분포·툴 호출 판단이 없어 에이전트 루프 장애(무한 루프, `max_steps` 초과 → `INCOMPLETE`) 재현 불가로 기각. 컨테이너 Ollama·llama.cpp: CI 재현에는 유리하지만 macOS Docker GPU 미사용으로 반복 실험 시간 증가(가정) |
| 상향 조건 | 호스팅 API(L1): 소형 모델의 툴 호출 성공률·출력 일치율이 실험 유효 기준 미달 (수치 기준은 툴 호출 성공률 측정 후 확정), 또는 Incident Intelligence 분석 품질 비교 필요. 다중 제공자 라우팅(L2): 제공자 장애 대응·비용 분산 요구 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 결정적 내장 응답 서버 | 완전한 결정성, 빠른 응답 | 실제 모델 동작(지연 분포, 툴 호출 판단) 부재 | 미해당 |
| 호스팅 API (OpenAI, Anthropic 등) | 높은 품질 | 비용, API 키, 출력 편차, 외부 장애의 실험 혼입 | 미해당 |
| Ollama, 호스트 실행 (선택) | Apple Silicon GPU 사용, OpenAI 호환 API, 툴 호출 지원 | 호스트 설치 필요, 컨테이너 밖이라 약한 격리 | run_id `r-20261127-fec3`: p50 303.8~651.0 ms, p95 332.5~763.3 ms (조합 4개, 10회) |
| Ollama·llama.cpp, 컨테이너 실행 | 완전 격리, CI 재현 | macOS Docker GPU 미사용, 느린 추론 | 미측정 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 호스트 Ollama | 비용 0으로 실제 모델 동작 사용. run_id `r-20261127-fec3`에서 두 모델 p95 1초 미만 (llm-gateway read timeout 초기값 10초 대비 여유) |
| `llm-provider` 프록시 | target 서비스의 외부 제공자 API 호출 구조 유지. 프록시 담당: 모델 매핑(`model_aliases`), 결정성 기본값(temperature 0, seed) 주입, 장애 주입 |
| 초기 모델 별칭 | `aiops-chat-small` → `qwen2.5:1.5b`, `aiops-chat-large` → `qwen2.5:3b` (툴 호출 지원 소형 모델. 초기값, 측정 후 조정) |
| Python LLM SDK 미사용 | `httpx` 호출. `llm-sdk`는 게이트 기술 유지 |

## 도입 결과

- EXP-0001(`docs/experiments/0001-llm-provider-baseline.md`, run_id `r-20261127-fec3`): p95 `aiops-chat-small` 333~473 ms, `aiops-chat-large` 526~763 ms, 10회 반복 출력 일치율 1.0
- EXP-0001 2차 측정(run_id `r-20261127-f7a7`): 툴 호출 성공률 small 0.67, large 0.67 (고정 프롬프트 3종, 기준 0.9 미달). 실패는 모델 인자 생성 오류(괄호 누락, 자릿수 누락), 같은 오답 재현
- 판단: 장애 실험에는 현재 모델 유지, 에이전트 정답 품질을 지표로 쓰는 실험 전 상위 단계(큰 모델·호스팅 API) 재검토
- 호스트 메모리 사용량, 동시 요청 지연은 미측정

## 트레이드오프

- 실험 환경에 호스트 Ollama 필요. CI는 업스트림을 테스트 대역으로 교체한 단위 테스트만 실행
- temperature 0·seed 지정에도 하드웨어·버전별 출력 차이 가능. 실험 결과에 Ollama 버전과 모델 digest 기록

## 남은 한계

- 소형 모델의 낮은 툴 호출 판단 품질로 인한 에이전트 루프 불안정 가능. 장애가 아닌 모델 품질 문제로 구분 기록
- 호스팅 API 고유 장애(rate limit 429, 부분 스트리밍 중단)는 장애 주입으로만 재현

## 재현 조건

`brew install ollama`, `ollama serve`, `ollama pull qwen2.5:1.5b`, `ollama pull qwen2.5:3b` 이후 `make up`. 상세 절차: `infra/README.md`.
