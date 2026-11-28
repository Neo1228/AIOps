---
description: target Java 서비스의 패키지 구조, 이름, 추상화, 상태 머신, 명령·조회, HTTP·이벤트·오류 규칙 요약 (design-conventions §2.2~§5)
globs: ["target-system/**/*.java", "target-system/**/*.gradle.kts"]
---

# Java 서비스 구조 규칙

원문: `docs/guides/design-conventions.md` §2.2~§8. 용어·상태·오류 이름의 최종 근거: `docs/architecture/target-system.md` §4~§5, `docs/guides/naming-reference.md`. 아래는 요약이며 원문과 다르면 원문 우선.

## 패키지 (§2.2)

| 위치 | 내용 |
|---|---|
| `aiops.<service>` | `chat`, `orchestrator`, `llmgateway`, `usage`, `toolruntime` |
| `<feature>/api` | REST 컨트롤러, 요청·응답 DTO, 메시지 리스너 |
| `<feature>/application` | 유스케이스, 트랜잭션 경계, 호출 순서, 사가(saga) |
| `<feature>/domain` | 엔티티, 값 객체, 상태 enum, 도메인 예외, 포트 인터페이스. 순수 Java |
| `<feature>/infrastructure` | JDBC 저장소, HTTP 클라이언트, SQS, SSM 어댑터 |
| `config` | 서비스 설정: 빈 구성, 설정 속성, 관측 설정 |
| `web` | 오류 코드, 오류 응답 매핑(`*ProblemExceptionHandler`) |
| `observation` | 관측 장식(decorator): GenAI·메시지 span |
| `fault` | 장애 주입 기능(usage-service) |
| `libs/shared-web`·`shared-ssm`·`shared-telemetry` | 기술 요소만(오류 형식, 표준 헤더, 요청 컨텍스트, SSM, trace 전파). 도메인 타입 금지 |
| `libs/shared-kernel` | 범용 값 객체·도메인 예외만(`IdempotencyKey`). 서비스 업무 엔티티·상태 enum 금지 |

- 의존 방향: `api → application → domain ← infrastructure`
- `domain`의 Spring·JDBC·AWS SDK·Jackson·서블릿 import 금지
- 컨트롤러의 도메인 엔티티 직접 응답 금지, DTO 변환
- 다른 기능의 `infrastructure` 참조 금지, 패키지 순환 금지
- `common`·`util`·`helper`·`misc`·`support` 패키지 금지
- 4계층 의존 방향 검사는 기능 패키지만 대상. `config`·`web`·`observation`·`fault`는 계층 밖

## 명사 (§3)

- 식별자·수량·단위는 값 객체(`record` + compact constructor 검증)
- 시간은 `Instant`·`Duration`, `long millis` 금지
- boolean 매개변수 대신 enum, 불변식 있는 컬렉션은 일급 컬렉션
- 금지 이름(§3.2): `Manager`, `Helper`, `Util(s)`, `Processor`, `Data`, `Info`, `Item`, `Object`, `Common`, `Base`, `Impl`, `Wrapper`, `I` 접두사
- 인터페이스 조건(§3.3): 프로세스 경계 밖 의존, 현재 구현 2개 이상, 실험 비교 전략 중 하나 이상. 그 밖에는 구체 클래스
- 인터페이스는 역할 이름, 구현은 구현 방식 + 역할 이름
- 계층별 이름 형태(§3.4): domain 개념 이름, api 요청·응답 DTO, infrastructure 행 매핑, 이벤트 과거형
- 추상화 수준 혼합 금지(§3.5): 한 클래스가 두 수준의 개념 겸임 금지

## 상태 (§4)

- 상태 있는 엔티티: `status` 필드 하나 + `<Entity>Status` enum. boolean 상태 플래그 금지
- 상태 이름 형태, 종료 상태, 실패 이유 필드, 결과 미확정 상태 처리는 §4 원문과 naming-reference 기준
- 전이 표는 enum 한 곳, 표 밖 전이는 도메인 예외
- 전이는 도메인 메서드만(일어나는 일을 나타내는 동사). `setStatus()` 금지
- 저장: `text` + `CHECK` 제약, 조건부 `UPDATE ... WHERE status = :from`, 상태 이력 테이블
- 테스트: 전이 표 전체 매개변수화 검증

## 동작 (§5)

- 명령은 동사 + 목적어. 조회는 `find*`(부재 가능), `get*`(없으면 예외), `list*`·`search*`(페이지), `exists*`·`count*`·`can*`
- application 클래스는 `<Aggregate>Service`, 보상 흐름은 `<Process>Saga`
- HTTP 경로·생성 응답·멱등 키·필드 표기 규칙은 §5.2, 계약(`contracts/http/`) 선행
- 이벤트 이름·공통 필드·멱등 소비는 §5.3, 스키마(`contracts/events/`) 선행
- 오류 응답 형식과 분류는 `libs/shared-web` 한 곳 정의, 세부 형식은 §5.4·naming-reference 기준. 오류 메시지는 원인 추측 대신 증상

## 통신·관측·테스트 (§6~§8)

- 모든 HTTP 클라이언트에 connect/read timeout 명시, 값은 SSM `/aiops/target/<service>/<kebab-key>`
- 하위 timeout 합 < 상위 timeout, 멱등 호출만 재시도, 모델 호출 재시도 금지(Phase 0)
- DB 트랜잭션 안 원격 호출 금지, 하위 서비스별 커넥션 풀 분리
- 지표·span·로그 이름은 §7과 naming-reference 기준. 고카디널리티 태그와 정답 누설 태그 금지
- 테스트 클래스 `<대상>Tests`, 메서드는 행동 서술 camelCase. domain은 JUnit만, 구조는 ArchUnit(`libs/arch-rules`)
