# AGENTS.md — AI 에이전트 운영 규칙

AIOps 저장소. 장애 재현 → 단순한 해결책의 한계 측정 → 근거 있는 기술 도입 순서로 진행하는 연구 프로젝트. 산출물은 기술 데모가 아닌 **측정과 의사결정 기록**.

| 용어 | 범위 |
| --- | --- |
| **AIOps** | 프로젝트 전체 (이 저장소) |
| **target** | 장애 대상 시스템: 분산 AI 채팅·에이전트 플랫폼 (`target-system/`) |
| **Incident Intelligence** | 장애 분석 시스템 (`intelligence/`, Phase 1부터) |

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
| R2 | **게이트 기술은 채택(accepted) ADR 없이 도입 금지.** 목록: `tools/guardrails/guardrails.py`의 `GATED_TECH`. AWS 서비스는 `ALLOWED_AWS_SERVICES`(현재 SQS, SSM)만 허용 | `make lint-guardrails` |
| R3 | **수치 날조 금지.** 문서·커밋·답변의 측정값에는 원시 결과 경로와 재현 명령 필수. 미측정 값은 "가정"·"목표"로 표시. 같은 조건의 전후 비교 없는 "개선" 표현 금지 | 실험 보고서 형식 검사 |
| R4 | **정답 데이터 격리.** `evaluation/`(시나리오 정의·주입 조건·정답)을 `intelligence/` 코드에서 읽기·import·경로 참조 금지. `target-system/`, `contracts/`의 코드·로그·헤더·지표 라벨에 시나리오 ID(S01~S14)와 원인 라벨 금지. 장애 주입 스위치는 **메커니즘** 이름 사용(`provider.latency`, `db.connection-hold`) | `make lint-guardrails` |
| R5 | **규칙·알고리즘으로 풀리는 판단은 일반 코드로 처리.** 정규화, 중복 제거, 권한 검증, 근거 ID 검증, 그래프 탐색에 LLM 호출 금지 (PROJECT.md §11.1) | 리뷰 |
| R6 | **장애 주입은 로컬 격리 환경에서만.** 모든 주입에 해제 구현 방식(reset)과 자동 만료(TTL) 필수. 실험 실패 시에도 주입 상태 정리 | 테스트 |
| R7 | **`docs/PROJECT.md` 수정 금지.** 변경은 사용자 승인 후 `make approve-spec`으로 체크섬 갱신 | `make lint-guardrails`, hook |
| R8 | **검증 약화 금지.** 실패 테스트 삭제, assert 완화, 완료 조건 변경, guardrail 우회(`--no-verify` 포함) 금지. 실패 시 원인 보고 | 리뷰, hook |
| R9 | **실패와 누락 은폐 금지.** 미실행 검사, 재현 실패, 부분 결과를 그대로 보고 (PROJECT.md §15 원칙을 개발 과정에도 동일 적용) | 리뷰 |
| R10 | **파괴적 명령은 사용자 승인 필수.** `git push --force`, `git reset --hard`, `docker system/volume prune`, 실험 결과 삭제, 저장소 밖 파일 수정 | `.omp/config.yml`, hook |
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
| 선택 | STATUS의 "다음 작업" 또는 ROADMAP 현재 Phase의 첫 미완료 작업 **하나** |
| 이슈 | 작업 ID마다 GitHub 이슈(작업 템플릿). 결정은 결정 템플릿 + ADR, 저장소 결함은 결함 템플릿. 기록 가치가 있는 발견(측정 기준 오류, 환경 결함)은 이슈로 남긴 뒤 종료 |
| 확인 | 완료 조건 재확인. 열린 질문에 막히면 STATUS 기록 후 사용자 확인 |
| 계약 | 서비스 간 API·이벤트 변경은 `contracts/` 먼저 수정 (`/contract`) |
| 구현 | 작은 단위. 커밋 하나에 작업 하나 이하 |
| 검증 | `make check`. 장애 재현 작업은 실제 재현 후 산출물 경로 기록 |
| 리뷰 | `/review`로 `rules-reviewer` 실행, 지적 사항 반영 |
| 기록 | ROADMAP 체크박스, STATUS, 필요 시 ADR(`docs/decisions/`)과 실험 보고서(`docs/experiments/`) 갱신 |
| 커밋 | `type(scope): 명사구 [작업 ID]` 형식. 예: `feat(llm-provider): 지연 장애 TTL 적용 [P0-03]` |
| 크기 | 커밋 하나에 논리 변경 하나. 커밋 400줄·PR 800줄 안팎 상한(생성 파일·잠금 파일 제외). 초과 시 계약 → 도메인 → 어댑터 → 문서 순서로 분할 |
| 브랜치·PR | `main` 직접 커밋 금지. `<type>/<작업 ID 소문자>-<요약>` 브랜치(예: `feat/p0-05-usage-service`) → PR 템플릿 작성 → 로컬 `make check` 통과·결과 기록 후 병합. PR 본문은 템플릿 전 항목 작성(배경, 변경 표, Mermaid 구조·흐름·상태 그림, 결정과 대안, 오류 처리, 검증 표, 영향 범위). 완료 PR은 `Closes #이슈`, 분할 중간 PR은 `Refs #이슈` |

완료 기준: 완료 조건 충족 + `make check` 통과 + 기록 갱신. 하나라도 빠지면 미완료.

## 4. 저장소 지도

```text
AGENTS.md, CLAUDE.md        에이전트 규칙 (CLAUDE.md는 AGENTS.md import)
.omp/                       OMP 하네스: RULES.md, rules/, agents/, commands/, hooks/, config.yml
.claude/                    Claude Code 호환: settings.json, commands → .omp/commands
docs/
  PROJECT.md                원본 기획서 (읽기 전용, R7)
  ROADMAP.md, STATUS.md     Phase 작업과 현재 상태
  architecture/             장애 대상 시스템 설계
  decisions/                ADR (PROJECT.md §18 항목)
  experiments/              실험 보고서 (원시 데이터 링크 필수)
  guides/                   설계 규칙, 명명 기준, 품질 게이트, 기술 도입, 실험 가이드
contracts/                  서비스 HTTP API(OpenAPI)와 이벤트(JSON Schema) 계약
target-system/              target: Gradle 멀티 프로젝트 (services/, libs/) + external/
  libs/                     shared-kernel, shared-web, shared-ssm, shared-telemetry, contract-test, arch-rules (design-conventions §2.1)
infra/                      Docker Compose, Floci(AWS 에뮬레이터) init, DB init
experiments/                실험 실행기, 부하 생성기, 실행 산출물(runs/, git 제외)
evaluation/                 [분석 Agent 접근 금지] 시나리오 정의, 주입 조건, 정답 (R4)
intelligence/               장애 분석 시스템 Incident Intelligence (Phase 1부터)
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
| `make hooks` | git 훅 경로(`.githooks`) 설정 |
| `make git-identity` | 저장소 git 신원(Neo1228)과 훅 설정. clone 후 1회 |
| `make approve-spec` | **사용자 전용.** PROJECT.md 변경 승인 |

전체 목록: `make help`. 게이트 상세: `docs/guides/quality-gates.md`.

## 6. 하네스 구성

| 위치 | 역할 |
| --- | --- |
| `.omp/RULES.md` | 모든 에이전트(서브에이전트 포함)에 항상 주입되는 핵심 규칙 |
| `.omp/rules/` | 파일 종류별 규칙(rulebook)과 실시간 감시 규칙(TTSR) |
| `.omp/agents/` | 프로젝트 전용 서브에이전트: `rules-reviewer`, `phase-auditor`, `contract-designer`, `domain-modeler` |
| `.omp/commands/` | `/next`, `/handoff`, `/adr`, `/phase-check`, `/review`, `/contract` |
| `.omp/hooks/pre/` | 도구 호출 전 차단: 기획서 수정, 파괴적 명령, 검사 우회, GitHub 계정 위반 |
| `.githooks/` | pre-commit(`make pre-commit`), pre-push(계정·원격 확인) |

## 7. 금지 운전 패턴

| 패턴 | 위반 규칙 | 대신 할 일 |
| --- | --- | --- |
| "나중에 필요할 것 같아서" Kafka·Redis·벡터 DB·Temporal 선설치 | R2, R13 | 기술 단계표의 하위 단계부터 한계 측정 |
| 시나리오 구현 중 target 기능 확장 (결제, 플러그인 마켓 등) | R1 | 실험에 필요한 경로만 구현 |
| 결과 표 빈칸에 그럴듯한 숫자 기입 | R3 | "미측정" 표기 |
| 디버깅 편의로 로그에 `scenario=S03` 기록 | R4 | 메커니즘 이름과 무작위 run_id 사용 |
| 실패 테스트를 테스트 쪽 수정으로 통과 | R8 | 구현과 테스트 중 무엇이 틀렸는지 먼저 증명 |
| 근거 없는 자체 명명 | design-conventions §1 | `naming-reference.md`의 업계 용어 사용, 없으면 출처 조사 후 추가 |
| 여러 작업을 섞은 거대 커밋 | 작업 루프 | 작업 ID 하나에 커밋 하나 이하 |
| 실행 산출물 없는 문서·계획만 증가 | R1 | 작업마다 실행·측정 가능한 결과 확보 |
