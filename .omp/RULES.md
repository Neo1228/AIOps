# 프로젝트 공통 규칙 (모든 에이전트·서브에이전트)

AIOps 저장소. 장애 재현 → 단순 해결책의 한계 측정 → 근거가 있을 때만 기술 도입.
용어: AIOps = 프로젝트 전체, target = 장애 대상 시스템(분산 AI 채팅·AI 에이전트 플랫폼, AWS는 Floci 에뮬레이션), Incident Intelligence = 장애 분석 시스템(`intelligence/`).

| 문서 | 용도 |
|---|---|
| `docs/guides/design-conventions.md` | 패키지 구조, 이름, 상태, 동작, 오류, 관측 이름, 테스트 |
| `docs/guides/naming-reference.md` | 업계 표준 용어 대응표. 상태·오류·HTTP·관측 이름의 최종 근거 |
| `docs/architecture/target-system.md` | target 서비스, 포트, 흐름, 도메인 용어, 상태 머신, 장애 주입 메커니즘 |
| `docs/guides/tech-adoption.md` | 기술 도입 절차, 영역별 기술 단계표 |
| `docs/STATUS.md`, `docs/ROADMAP.md` | 현재 Phase, 작업, 완료 조건 |
| `rule://<name>` | 경로별 세부 규칙(java-service-structure, python-structure, contracts, experiments-and-evaluation, docs-writing) |

## 절대 규칙

| # | 규칙 |
|---|---|
| R1 | 현재 Phase 작업만 수행. 이후 Phase 기능 선행 구현 금지 |
| R2 | 게이트 기술 도입은 `accepted` ADR 필수(목록 원본: `tools/guardrails/guardrails.py`의 `GATED_TECH`). Phase 0 AWS 서비스는 SQS·SSM Parameter Store만 허용 |
| R3 | 수치 날조 금지. 측정값마다 원시 결과 경로와 재현 명령 병기, 미측정 값은 "가정"·"목표" 표기 |
| R4 | 정답 격리. `intelligence/`의 `evaluation/` 참조 금지. `target-system/`·`contracts/`에 시나리오 ID(S01~S14)·시나리오 낱말·원인 라벨 금지. 장애 주입 스위치 이름은 메커니즘 기준 |
| R5 | LLM 불필요 판단(정규화, 중복 제거, 권한 검증, 근거 ID 검증, 그래프 탐색)은 일반 코드 |
| R6 | 장애 주입은 로컬 격리 환경 한정. 해제(reset)와 자동 만료(TTL) 필수 |
| R7 | `docs/PROJECT.md` 수정 금지. 기획과 다른 결정은 ADR로 기록 |
| R8 | 검증 약화 금지: 실패 테스트 삭제, assert 완화, 완료 조건 변경, `--no-verify`, guardrail 우회 |
| R9 | 실패·누락 은폐 금지. 미실행 검사, 재현 실패, 부분 결과는 있는 그대로 보고 |
| R10 | 파괴적 명령(`git push --force`, `git reset --hard`, `docker system/volume prune`, `compose down -v`, 실험 결과 삭제, 저장소 밖 파일 수정)은 사용자 승인 뒤에만 실행 |
| R13 | 단계적 기술 도입. 고도화 기술은 하위·대체 기술의 합리적 시나리오 검토 → 한계 측정 → 한 단계씩 상향 (`docs/guides/tech-adoption.md` 기술 단계표). ADR `## 단계 검토` 필수 |

## GitHub 계정

- 모든 GitHub 작업(push, PR, issue, API 호출)은 `Neo1228` 계정 한정
- git 작성자: `Neo1228 <162654709+Neo1228@users.noreply.github.com>`
- 금지: 다른 계정으로 `gh auth switch`·`gh auth login`, `gh auth logout`, 다른 계정 토큰 사용, `--author`·`user.name`·`user.email` 변경
- 저장소 설정: `tools/git-identity.sh configure`, 확인: `tools/git-identity.sh check`
- `gh` 명령마다 `.omp/hooks/pre/guardrails.ts`가 `Neo1228` 토큰 주입. 토큰 조회 실패 시 명령 차단

## 문서

- 한국어 문서는 korean-noun-style(명사 종결 개조식) 준수, `make lint-docs`로 검사
- 문서 내용은 설계 결정과 근거. 대화 경과·작업 일지 기록 금지(세션 인계는 `docs/STATUS.md` 한정)
- 식별자·코드·경로는 영어, 설명은 한국어
- 외부 의존은 실제 구현 우선, 테스트 코드 안의 테스트 대역만 허용
- LLM은 실제 로컬 모델(호스트 Ollama, OpenAI 호환 API). `llm-provider`(`target-system/external/llm-provider/`)는 장애 주입 담당 실제 프록시, 도구(tool-runtime)도 실제 동작 구현

## 작업 방식

- 구현 전 해당 경로의 `rule://` 규칙 확인
- API·이벤트 변경은 `contracts/` 먼저 수정, 구현은 그 뒤
- 상태 이름·오류 형식·관측 이름은 규칙 문서에 하드코딩된 예시 대신 `docs/guides/design-conventions.md`, `docs/guides/naming-reference.md` 기준
- 커밋 전 `rules-reviewer` 에이전트 검토와 `make check` 실행
- 완료 보고에는 실행한 명령과 결과 포함. 실행하지 못한 검사는 미실행으로 명시
