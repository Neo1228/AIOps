---
id: ADR-0007
title: tool-runtime 실행 방식 — 입력 스키마 부분 집합 검증, 프로세스 안 BM25 검색, 스레드 풀 timeout
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- tool-runtime의 실제 동작 툴 3종(`calculator`, `knowledge_search`, `current_time`)과 허용 목록, 입력 스키마 검증, 실행 timeout 필요 (P0-07)
- 모델 생성 입력의 신뢰 불가: 산술식의 임의 코드 실행 경로(ScriptEngine·eval) 차단 필요
- 툴 실행 timeout 장애(target-system.md §7 후보)의 관측 근거로 TIMED_OUT 상태와 `504 TOOL_EXECUTION_TIMEOUT`의 일관 기록 필요
- 계약의 `Idempotency-Key` 필수 헤더와 `409`·`422` 응답 대응 필요. Phase 0 tool-runtime은 저장소 미보유(target-system.md §3)

## 기존 방식

해당 없음 — tool-runtime 첫 구현. P0-04까지 health·prometheus 엔드포인트만 존재.

## 측정 근거

해당 없음 — 구성 결정. 툴 실행 지연·timeout 비율은 툴 timeout 장애 시나리오의 ROADMAP 등재 시 측정. 검증 근거는 `## 도입 결과`.

## 요구사항

- 허용 목록 밖 툴: `404 TOOL_NOT_FOUND`, 실행 전 거절
- 입력 검증: 툴마다 JSON Schema 노출(`GET /v1/tools`), 불일치 시 `422 INVALID_TOOL_INPUT`과 위반 위치 표시
- 툴별 실행 timeout: 설정값(SSM 키 이름과 동일한 `aiops.target.tool-runtime.*`), 초과 시 실행 중단과 `504 TOOL_EXECUTION_TIMEOUT`
- 검색 결과의 결정성: 같은 질의·같은 문서 묶음 → 같은 순위 (실험 반복 비교 조건)
- 추가 인프라·게이트 기술 부재

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 검색: 기술 단계표 검색 L2(BM25 엔진)보다 하위인 프로세스 안 BM25 계산. 단계표는 Incident Intelligence 대상, target 툴 내부 검색은 같은 단계 기준 적용. 입력 검증·timeout은 단계표 밖 구현 선택 |
| 하위·대체 기술과 검토한 대안 | 검색 L0 문자열 포함 검사: 문서 6종·절 19개 규모는 충분하나 순위 부재 → `top_k` 결과 순서 불안정으로 기각. L1 PostgreSQL FTS: tool-runtime의 DB 미보유 원칙 위반, 문서 묶음 이미지 포함 구조와 충돌 → 기각. L2 BM25 엔진(Elasticsearch 등): 게이트 기술, 문서 수십 건 규모에 과잉 → 미도입. 입력 검증 범용 라이브러리(networknt json-schema-validator 등): 툴 3종의 평면 스키마(문자열·정수, 길이·범위)만 필요, 의존성 추가 대비 이득 부족 → 미도입. timeout 가상 스레드: 서비스 공통 규칙(플랫폼 스레드, 스레드 풀 고갈 재현 조건) 충돌 → 미도입 |
| 상향 조건 | 검색: 문서 수가 1,000절 초과 또는 `knowledge_search` 실행 지연 p95가 툴 timeout(2s)의 절반 초과 측정 시 L1·L2 검토. 입력 검증: 배열·중첩 객체·`oneOf` 입력 스키마의 툴 추가 시 범용 검증 라이브러리 검토. 멱등 기록: tool-runtime 다중 인스턴스 운영 또는 부수 효과 있는 툴 추가 시 공유 저장소 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 산술식: 재귀 하강 구문 분석기 직접 구현 (선택) | 허용 문법 외 입력 전부 거절, 코드 실행 경로 부재, 오류 위치 보고 | 문법 확장 시 코드 수정 | `## 도입 결과` |
| 산술식: JSR 223 ScriptEngine·eval | 구현량 최소 | 임의 코드 실행 위험, JDK 21 기본 JavaScript 엔진 부재 | 미해당 |
| 검색: 프로세스 안 BM25 (선택) | 의존성 부재, 결정적 순위, 서비스 기동 시 색인 1회 | 형태소·동의어 미지원, 영어 문서 전제 | `## 도입 결과` |
| 검색: 문자열 포함 검사 | 구현 최소 | 순위 부재 | 미해당 |
| 검색: Elasticsearch·OpenSearch | 형태소 분석, 대규모 문서 | 게이트 기술, 컨테이너 추가 | 미해당 |
| 입력 검증: JSON Schema 부분 집합 직접 구현 (선택) | 노출 스키마와 검증 규칙의 단일 정의(`InputSchema`), 의존성 부재 | 지원 키워드 한정 | `## 도입 결과` |
| 입력 검증: 범용 JSON Schema 라이브러리 | 전체 키워드 지원 | 의존성 추가, 오류 메시지 형식 별도 변환 | 미해당 |
| timeout: 고정 크기 스레드 풀 + `Future.get(timeout)` (선택) | 표준 라이브러리만 사용, 인터럽트로 실행 중단, 풀 대기 시간 포함 측정 | 인터럽트 무시 툴의 스레드 점유 지속 | `## 도입 결과` |
| 멱등 기록: 프로세스 메모리, 항목 수·TTL 상한 (선택) | 저장소 미보유 원칙 유지 | 재기동 시 유실, 인스턴스 간 미공유 | `## 도입 결과` |
| 멱등 처리 미구현 (헤더만 필수) | 구현 최소 | 계약의 `409`·`422` 응답 미이행 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 산술식 직접 구현 | `+ - * / %`, 괄호, 단항 부호, 소수만 허용. `BigDecimal` `DECIMAL128`(유효 숫자 34자리) 계산으로 이진 부동소수 오차 회피. 길이 256자·중첩 32단계 상한으로 입력 크기 제한. 0으로 나누기는 입력 의미 오류(`422`) |
| BM25 절 단위 색인 | 문서 `##` 절 단위 검색 → 발췌 위치 정확도 확보. k1 1.2, b 0.75(일반 기본값). 토큰화: 소문자, 문자·숫자 외 구분자, 영어 불용어, Harman S-stemmer 복수형 정규화. 동점은 문서 식별자·절 순서 오름차순 |
| 번들 문서 영어 작성 | 공백 토큰화의 한국어 조사 미분리 문제 회피, 로컬 모델(qwen2.5) 질의 언어와 일치. 문서 내용은 target 운영 정책만, 시나리오 ID·원인 라벨 부재(R4) |
| 입력 스키마 부분 집합 | `type`(string·integer), `required`, `minLength`·`maxLength`(code point 기준), `minimum`·`maximum`, `default`, `additionalProperties: false`. JSON Schema 정수 판정(소수부 0인 수 허용) 준수 |
| 오류 분류 | 미등록 툴 `404`, 스키마 불일치·입력 의미 오류 `422`(정책 거절), 툴 내부 예외 `502`, timeout `504`(시스템 장애). 입력 원인 오류의 시스템 장애 분류 방지 |
| timeout | 툴별 설정(`aiops.target.tool-runtime.tool-timeouts`, 기본 1s, `knowledge_search` 2s, 초기값). agent-orchestrator → tool-runtime read timeout 5s 미만 유지. 초과 시 `cancel(true)` 인터럽트, TIMED_OUT 기록, 멱등 키 해제(같은 키 재시도 허용) |
| 멱등 기록 | 같은 키·같은 본문 → 저장된 COMPLETED 결과, 다른 본문 → `422`, 처리 중 → `409`. 완료 결과만 보관, 실패·timeout·입력 오류는 키 해제. 상한 10,000건·TTL 10분(초기값) |

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 검증 결과 (2026-11-27, macOS arm64, JDK 21):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위·slice·구조·계약 테스트 | `cd target-system && ./gradlew :services:tool-runtime:test` | 17개 클래스 121건 통과 (`ArithmeticExpressionTests` 40건, `ToolExecutionServiceTests` 11건, `ToolExecutionControllerTests` 11건 포함) |
| 번들 문서 검색 순위 | `BundledKnowledgeSearchTests` | 운영 질의 6건 모두 의도한 절이 1위 (예: `workspace quota exceeded 429` → `quota-policy` "Quota exceeded") |
| timeout 동작 | `ToolExecutionServiceTests` | 10s 지연 툴, timeout 200ms → TIMED_OUT, 실행 스레드 인터럽트 확인, 풀 대기 시간의 timeout 포함 확인 |
| 실제 기동 | `./gradlew :services:tool-runtime:bootRun --args='--server.port=18084'` 후 curl | 툴 3종 `201 COMPLETED`, 미등록 툴 `404`, 스키마 위반·0으로 나누기·미지원 시간대 `422`, 같은 키 재요청 같은 응답, 같은 키 다른 본문 `422` |
| 실제 timeout | `--aiops.target.tool-runtime.tool-timeouts[knowledge_search]=1ms --aiops.target.tool-runtime.execution-threads=1` 기동 후 같은 요청 5회 | `504 TOOL_EXECUTION_TIMEOUT` 2회, `201` 3회 (1ms 경계라 결과 비결정적, 경로 확인 목적) |

- 툴 실행 지연 분포는 미측정

## 트레이드오프

- 검색 품질 한계: 형태소·동의어·철자 변형 미지원, 영어 문서 전제
- 입력 검증 키워드 한정: 새 툴의 스키마 표현력의 부분 집합 제약
- 멱등 기록의 프로세스 메모리 의존: 재기동·다중 인스턴스에서 멱등 보장 소실

## 남은 한계

- 인터럽트를 무시하는 툴은 timeout 응답 후에도 실행 스레드 점유 지속 → 스레드 풀 포화 시 후속 요청 연쇄 timeout
- 실행 스레드 풀 대기열 무제한: 장시간 포화 시 대기 작업 누적
- `execute_tool {tool_name}` span과 `gen_ai.execute_tool.duration` 지표 미구현 (P0-11 관측 환경 범위)
- 설정값의 SSM 연동 미구현 (application.yml 값 사용)

## 재현 조건

- 커밋: 병합 `5a16de0` (ADR 최초 커밋 `eb33dc9`)
- 명령: `cd target-system && ./gradlew :services:tool-runtime:test`, 실제 기동은 `./gradlew :services:tool-runtime:bootRun --args='--server.port=18084'`
- 데이터셋: `target-system/services/tool-runtime/src/main/resources/knowledge/*.md` (문서 6종)
- 환경: JDK 21, 외부 서비스 의존 부재

## 결정 승인

소유자 승인 (2026-11-27): 구현과 병합이 완료된 결정으로 승인, 이후 변경은 새 ADR

## 개정 (2026-12-08): Redis 공유 멱등 기록

- 판정: `InMemoryIdempotencyStore` → `RedisIdempotencyStore` (ADR-0046)
- 근거: 두 store가 같은 키를 공유, 실 API 2회 같은 invocation_id, Redis 키 저장 확인
- 유지: 키 TTL 10분, 같은 키·다른 요청 422, 실패·timeout 키 해제
- 재검토: Redis 장애·지연이 툴 timeout을 잠식하면 PostgreSQL·서킷브레이커 검토
