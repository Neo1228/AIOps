# AGENTS.md — AI 에이전트 운영 규칙

AIOps 저장소: 장애 대응 업무(감지 → 분류 → 원인 분석 → 검증 → 조치 → 학습)를 AI 네이티브로 재설계해 사람 개입을 최소화하는 운영 자동화 프로젝트 (AX 관점, ADR-0015). 1차 지표는 장애당 사람 개입 횟수·자동 처리율·MTTD·원인 확정 시간·MTTR·잘못된 자동 조치 비율·사람 호출 정밀도(`docs/ROADMAP.md` §방향). 장애 주입은 검증용 테스트베드. 단순한 자동화의 한계를 측정한 뒤 근거 있는 기술만 도입, 산출물은 측정 결과와 결정 기록.

| 용어 | 범위 |
| --- | --- |
| **AIOps** | 프로젝트 전체 (이 저장소) |
| **대상 시스템 (target system)** | 자동화 검증용 테스트베드: 분산 AI 채팅·에이전트 서비스 (`target-system/`) |
| **Incident Intelligence** | 운영 자동화 시스템 (`intelligence/`, 패키지 `incident_intelligence`) |
| 원본 기획서 | `docs/PROJECT.md`(수정 금지). 기획서와 방향이 다를 때는 ADR-0015 기준 |

## 0. 세션 시작 순서

| 순서 | 문서 | 확인 내용 |
| --- | --- | --- |
| 1 | `docs/STATUS.md` | 현재 Phase, 진행 중 작업, 열린 질문, 직전 인계 메모 |
| 2 | `docs/ROADMAP.md` | 현재 Phase 작업과 완료 조건 |
| 3 | `docs/architecture/target-system.md` | 장애 대상 시스템(target) 구성, 흐름, 상태 모델 |
| 4 | `docs/guides/design-conventions.md`, `docs/guides/naming-reference.md` | 구조·명사·상태·동작 규칙, 업계 표준 용어(이름의 최종 근거) |
| 5 | `docs/PROJECT.md` | 원본 기획서. 작업과 관련된 절만 |

세션 종료 전 `docs/STATUS.md` 갱신 필수 (`/handoff`).

## 1. 문서 우선순위

| 우선 | 문서 | 역할 |
| --- | --- | --- |
| 1 | `docs/decisions/` (accepted ADR) | 확정된 기술·구조 결정 |
| 2 | `docs/architecture/`, `docs/guides/` | 결정의 구체 설계와 작업 규칙 |
| 3 | `docs/PROJECT.md` | 프로젝트 목표, 원칙, 시나리오, 로드맵의 원본 |

상위 문서와 충돌하는 하위 문서는 상위 문서 기준으로 해석하고, 충돌 자체를 STATUS의 열린 질문으로 기록.

## 2. 절대 규칙

위반 시 작업 결과 전체 원복. 판단이 애매하면 진행 중단 후 사용자 확인.

| # | 규칙 | 기계적 검사 |
| --- | --- | --- |
| R1 | **현재 Phase 범위만 작업.** 이후 Phase 기능의 선행 구현 금지. 장애 대상 시스템(target)은 실험에 필요한 수준까지만 구현 | 리뷰 |
| R2 | **게이트 기술은 채택(accepted) ADR 없이 도입 금지.** 목록: `tools/guardrails/guardrails.py`의 `GATED_TECH`. AWS 서비스는 `ALLOWED_AWS_SERVICES`(현재 SQS, SSM)만 허용. 인프라 서비스는 `infra/inventory.toml` 등재와 이미지 해시 일치 필수 | `make lint-guardrails` |
| R3 | **수치 날조 금지.** 문서·커밋·답변의 측정값에는 원시 결과 경로와 재현 명령 필수. 미측정 값은 "가정"·"목표"로 표시. 같은 조건의 전후 비교 없는 "개선" 표현 금지 | 실험 보고서 형식 검사 |
| R4 | **정답 데이터 격리.** `evaluation/`(시나리오 정의·주입 조건·정답)을 `intelligence/` 코드에서 읽기·import·경로 참조 금지. `target-system/`, `contracts/`의 코드·로그·헤더·지표 라벨에 시나리오 ID(S01~S14)와 원인 라벨 금지. 장애 주입 스위치는 **메커니즘** 이름 사용(`provider.latency`, `db.connection-hold`) | `make lint-guardrails` |
| R5 | **규칙·알고리즘으로 풀리는 판단은 일반 코드로 처리.** 정규화, 중복 제거, 권한 검증, 근거 ID 검증, 그래프 탐색에 LLM 호출 금지 (PROJECT.md §11.1) | 리뷰 |
| R6 | **장애 주입은 로컬 격리 환경에서만.** 모든 주입에 해제 구현 방식(reset)과 자동 만료(TTL) 필수. 실험 실패 시에도 주입 상태 정리 | 테스트 |
| R7 | **`docs/PROJECT.md` 수정 금지.** 변경은 사용자 승인 후 `make approve-spec`으로 체크섬 갱신 | `make lint-guardrails`, hook |
| R8 | **검증 약화 금지.** 실패 테스트 삭제, assert 완화, 완료 조건 변경, guardrail 우회(`--no-verify` 포함) 금지. 실패 시 원인 보고 | 리뷰, hook |
| R9 | **실패와 누락 은폐 금지.** 미실행 검사, 재현 실패, 부분 결과를 그대로 보고 (PROJECT.md §15 원칙을 개발 과정에도 동일 적용) | 리뷰 |
| R10 | **파괴적 명령은 사용자 승인 필수.** `git push --force`, `git reset --hard`, `docker system/volume prune`, 실험 결과 삭제, 저장소 밖 파일 수정 | hook(로컬 하네스, 저장소 미포함) |
| R11 | **GitHub 작업은 `Neo1228` 계정만 사용.** 커밋 작성자 `Neo1228 <162654709+Neo1228@users.noreply.github.com>`. 다른 계정 전환·토큰 사용 금지 | hook, `tools/git-identity.sh` |
| R12 | **문서는 결정과 근거만 기록.** 대화 경위 기록 금지. 한국어 문서는 korean-noun-style(명사 종결 개조식) 준수 | `make lint-docs` |
| R13 | **단계적 기술 도입.** 고도화 기술은 하위·대체 기술의 합리적 시나리오 검토 → 한계 측정 → 한 단계씩 상향. 기준: `docs/guides/tech-adoption.md` 기술 단계표. ADR에 `## 단계 검토`(현재 단계, 하위·대체 기술과 검토한 대안, 상향 조건) 필수 | `make lint-guardrails`(ADR 절), 리뷰 |

### 사용자 확인이 필요한 경우

- 게이트 기술 도입 제안 (ADR 초안을 `proposed`로 먼저 작성)
- Phase 범위 초과, 완료 조건 변경
- 기획서 해석에 따라 실험 설계가 달라지는 경우
- 기존 실험 결과·데이터의 삭제나 덮어쓰기

그 밖의 구현 선택(라이브러리 버전, 내부 구조)은 보수적·표준적 선택으로 진행하고 근거를 커밋 메시지나 STATUS에 기록.

## 3. 작업 루프

| 단계 | 내용 |
| --- | --- |
| 선택 | STATUS의 "다음 작업" 또는 ROADMAP 현재 Phase의 미완료 작업. 같은 목표·같은 영역의 작업은 한 묶음으로 진행 |
| 이슈 | Phase 또는 큰 기능 단위 1개(작업 ID 목록을 체크박스로). 작업 ID마다 이슈 생성 금지. 결정은 ADR, 저장소 결함·기록 가치가 있는 발견은 묶음 이슈의 항목 또는 기존 이슈 댓글로 기록 (단독 이슈는 후속 작업이 별도로 남는 경우만) |
| 확인 | 완료 조건 재확인. 열린 질문에 막히면 STATUS 기록 후 사용자 확인 |
| 계약 | 서비스 간 API·이벤트 변경은 `contracts/` 먼저 수정 (`/contract`) |
| 구현 | 목표 단위로 완결. 같은 목표의 계약·코드·테스트·문서는 함께 변경 |
| 검증 | `make check`. 장애 재현 작업은 실제 재현 후 산출물 경로 기록 |
| 리뷰 | `/review`로 `rules-reviewer` 실행, 지적 사항 반영 |
| 기록 | ROADMAP 체크박스, STATUS, 필요 시 ADR(`docs/decisions/`)과 실험 보고서(`docs/experiments/`) 갱신 |
| 커밋 | `type(scope): 명사구 [작업 ID…]` 형식. 커밋 하나 = 리뷰 가능한 논리 변경 하나(작업 ID 여러 개 허용). 오탈자·한 줄 수정 같은 단독 커밋 금지, 관련 커밋에 포함 |
| 크기 | PR 하나 = 사용자에게 설명 가능한 결과 하나(기능, 실험 결과, 개편 묶음). 문서만 바꾸는 후속 PR, STATUS·ROADMAP 동기화 전용 PR 금지: 해당 작업 PR에 포함. 상한은 리뷰 가능성 기준(대략 PR 2,000줄, 생성·잠금·테스트 고정 데이터 제외) |
| 브랜치·PR | `main` 직접 커밋 금지. `<type>/<요약>` 브랜치 → 로컬 `make check` 통과 후 병합. PR 본문은 변경 규모에 비례: 배경, 변경 표, 검증 표 필수. Mermaid·결정과 대안·오류 처리는 해당 내용이 있을 때만. 묶음 이슈는 마지막 PR에서 `Closes`, 중간 PR은 `Refs` |
| 문서 | 새 문서보다 기존 문서 절 추가 우선. 실험 보고서는 질문 하나에 1개(같은 질문의 추가 실행은 갱신 절), ADR은 기술·저장·계약 결정만 |

완료 기준: 완료 조건 충족 + `make check` 통과 + 기록 갱신. 하나라도 빠지면 미완료.

## 4. 저장소 지도

```text
AGENTS.md                   에이전트 규칙 (저장소 기준)
docs/
  PROJECT.md                원본 기획서 (읽기 전용, R7)
  ROADMAP.md, STATUS.md     Phase 작업과 현재 상태
  architecture/             장애 대상 시스템 설계, 전체 아키텍처 그림(aiops-overview.drawio·png)
  decisions/                ADR (PROJECT.md §18 항목)
  experiments/              실험 보고서 (원시 데이터 링크 필수)
  guides/                   설계 규칙, 명명 기준, 품질 게이트, 기술 도입, 실험 가이드
contracts/                  서비스 HTTP API(OpenAPI)와 이벤트(JSON Schema) 계약
target-system/              target: Gradle 멀티 프로젝트 (services/, libs/) + external/
  libs/                     shared-kernel, shared-web, shared-ssm, shared-telemetry, contract-test, arch-rules (design-conventions §2.1)
infra/                      Docker Compose, Floci(AWS 에뮬레이터) init, DB init
experiments/                실험 실행기, 부하 생성기, 실행 산출물(runs/, git 제외)
evaluation/                 [분석 Agent 접근 금지] 시나리오 정의, 주입 조건, 정답 (R4)
intelligence/               운영 자동화 시스템 Incident Intelligence (감지·분류·분석·조치)
tools/                      guardrails, git-identity, korean-noun-style 검사기
```

## 5. 명령

| 명령 | 용도 |
| --- | --- |
| `make check` | 커밋 전 전체 검사 (lint + test) |
| `make lint` / `make test` | 린트 전체 / 테스트 전체 |
| `make lint-docs` | 한국어 문서 문체 검사 |
| `make fmt` | Java·Python 포맷 적용 |
| `make up` / `make down` | 로컬 실험 환경 시작·종료 |
| `make llm-up` / `make llm-down` / `make llm-status` | 호스트 Ollama 기동·종료·상태 확인 (LLM 호출이 필요한 실험 시에만) |
| `make test-integration` | DB 통합 테스트 (선행 `make up`, `make check` 제외) |
| `make exp-load` / `make exp-run` / `make exp-summary` | 부하 단독 실행 / 실험 1회 / 실행 결과 요약 (`docs/guides/experiments.md`) |
| `make eval JUDGMENTS=… SPLIT=eval [OUT=…]` | 평가기 실행: 판정 JSONL과 정답 비교 (`docs/guides/evaluation.md`) |
| `make intel ARGS="…"` | Incident Intelligence 분석 CLI 실행 |
| `make hooks` | 로컬 git 훅 경로(`.githooks`, 저장소 미포함) 설정 |
| `make git-identity` | 저장소 git 신원(Neo1228)과 훅 설정. clone 후 1회 |
| `make approve-spec` | **사용자 전용.** PROJECT.md 변경 승인 |

전체 목록: `make help`. 게이트 상세: `docs/guides/quality-gates.md`.

## 6. 하네스 구성

- 에이전트·도구 하네스(`.omp/`, `.claude/`, `CLAUDE.md`)와 git 훅(`.githooks/`)은 로컬 전용(`.gitignore`). 저장소 기준 규칙은 이 문서(AGENTS.md)
- 저장소에서 강제하는 검사: `make check`(guardrails·lint·test), `make git-identity`(커밋 작성자)
- 로컬 하네스 구성 예: 항상 주입 규칙, 파일별 규칙, 전용 서브에이전트, 명령(`/next`·`/handoff`·`/review`), 도구 호출 전 차단 훅, pre-commit(`make pre-commit`)·pre-push 훅

## 7. 금지 운전 패턴

| 패턴 | 위반 규칙 | 대신 할 일 |
| --- | --- | --- |
| "나중에 필요할 것 같아서" Kafka·Redis·벡터 DB·Temporal 선설치 | R2, R13 | 기술 단계표의 하위 단계부터 한계 측정 |
| 시나리오 구현 중 target 기능 확장 (결제, 플러그인 마켓 등) | R1 | 실험에 필요한 경로만 구현 |
| 결과 표 빈칸에 그럴듯한 숫자 기입 | R3 | "미측정" 표기 |
| 디버깅 편의로 로그에 `scenario=S03` 기록 | R4 | 메커니즘 이름과 무작위 run_id 사용 |
| 실패 테스트를 테스트 쪽 수정으로 통과 | R8 | 구현과 테스트 중 무엇이 틀렸는지 먼저 증명 |
| 근거 없는 자체 명명 | design-conventions §1 | `naming-reference.md`의 업계 용어 사용, 없으면 출처 조사 후 추가 |
| 서로 무관한 목표를 섞은 PR | 작업 루프 | 목표 하나에 PR 하나 |
| 작업 ID·한 줄 수정마다 이슈·PR·문서 분할 (과잉 국소화) | 작업 루프 | Phase·기능 묶음 이슈 1개, 결과 단위 PR, 기존 문서 절 추가 |
| 실행 산출물 없는 문서·계획만 증가 | R1 | 작업마다 실행·측정 가능한 결과 확보 |
