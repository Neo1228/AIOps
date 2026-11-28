# 품질 게이트

커밋 전·PR 병합 전 로컬에서 실행하는 검사 목록과 확장·예외 절차. 실행 정의는 루트 `Makefile` 한곳, 도구 버전은 `Makefile` 상단 변수에만 고정.

## 1. 게이트 목록

| 검사 | Make 대상 | 도구·버전 | 대상 | 설정 | 실행 시점 |
| --- | --- | --- | --- | --- | --- |
| 저장소 규칙(R2 R4 R7) | `lint-guardrails` | `tools/guardrails/guardrails.py` | 의존성 파일, compose, Dockerfile, 코드, `docs/PROJECT.md` 체크섬 | `GATED_TECH` 등 검사기 내부 목록 | pre-commit, make check |
| 커밋 작성자 | `pre-commit` 첫 단계 | `tools/git-identity.sh check` | 현재 git 작성자 설정 | `tools/git-identity.sh` | pre-commit(스크립트가 있을 때만) |
| 한국어 문체 | `lint-docs` | korean-noun-style 검사기(내장 사본) | `AGENTS.md`, `README.md`, `docs/`·`.omp/`·`contracts/`·`infra/`·`experiments/`·`evaluation/`·`intelligence/`·`target-system/`·`tools/` 아래 `*.md`. `docs/PROJECT.md` 제외 | `tools/korean-noun-style/allow.txt` | pre-commit(스테이징 파일), make check |
| 셸 스크립트 | `lint-shell` | shellcheck(로컬 설치본, 없으면 shellcheck-py 0.11.0.1) | `*.sh`, `.githooks/*` | 기본 규칙 | pre-commit(스테이징 파일), make check |
| Markdown 구조 | `lint-md` | markdownlint-cli2 0.24.2 | 저장소 전체 `*.md` | `.markdownlint-cli2.yaml` | make check |
| YAML | `lint-yaml` | yamllint 1.38.0 | 저장소 전체 `*.yaml`, `*.yml` | `.yamllint.yaml` | make check |
| HTTP 계약 | `lint-openapi` | @redocly/cli 2.84.0 | `contracts/http/*.openapi.yaml` | `redocly.yaml` | make check |
| Java 형식 | `lint-java` | Spotless(palantir-java-format), Gradle 설정 | `target-system/` Gradle 프로젝트 | `target-system/build.gradle.kts` | make check |
| Python 린트·형식 | `lint-py` | ruff: 프로젝트는 각 `uv.lock`, 프로젝트 밖 파일은 0.17.6 | `pyproject.toml` 프로젝트 전체(자동 탐색) + 프로젝트 밖 `*.py` | 각 `pyproject.toml`의 `[tool.ruff]`, 루트 `ruff.toml` | make check |
| Dockerfile | `lint-docker` | hadolint v2.15.1(로컬 설치본, 없으면 Docker 이미지) | 저장소 전체 `Dockerfile` | `.hadolint.yaml` | make check |
| 규칙 검사기 테스트 | `test-guardrails` | Python unittest | `tools/guardrails/` | — | make check |
| Java 테스트 | `test-java` | Gradle `test`(ArchUnit, 계약 일치 `ContractConformanceTests` 포함) | `target-system/` | `target-system/libs/arch-rules` | make check |
| DB 통합 테스트 | `test-integration` | Gradle `integrationTest`(별도 소스 세트), pytest `-m integration` | `target-system/services/{usage-service,agent-orchestrator,chat-api}/src/integrationTest/`, `integration` 마커를 선언한 `pyproject.toml` 프로젝트(현재 `intelligence/tests/integration/`) | Compose `postgres` 서비스별 DB(localhost:5432)·`intelligence-db`(localhost:5433, 대상과 별도 컨테이너). DB 미기동 시 건너뛰기 대신 실패(ADR-0004, ADR-0013). intelligence는 테스트마다 임시 스키마 | DB 저장소·스키마 변경 시 수동. `make check`·CI 제외 |
| Python 테스트 | `test-py` | pytest(각 `uv.lock`) | `tests/`가 있는 `pyproject.toml` 프로젝트(자동 탐색) | 각 `pyproject.toml` | make check |
| 편집기 공통 형식 | — | EditorConfig | 저장소 전체 | `.editorconfig` | 편집 시점 |

## 2. 실행 방법

| 명령 | 범위 | 용도 |
| --- | --- | --- |
| `make pre-commit` | 작성자 확인, 규칙 검사, 스테이징된 `*.md` 문체, 스테이징된 셸 스크립트 | `.githooks/pre-commit`에서 호출. 수 초 이내 |
| `make check` | `lint` + `test` 전체 | 작업 완료 조건, PR 병합 전 필수 (결과를 PR에 기록) |
| `make test-integration` | usage-service·agent-orchestrator·chat-api·intelligence DB 통합 테스트 | 선행 `make up`(intelligence 단독: `make intel-db`). 저장소 SQL·마이그레이션·동시 예약·사가 저장·과거 Incident 검색 검증 |
| `make -k lint` | 모든 정적 검사, 실패해도 계속 | 실패 목록 한 번에 확인 |
| `make lint-docs FILES="a.md b.md"` | 지정 파일만 | 문서 수정 중 확인. `lint-shell`, `lint-md`도 같은 변수 지원 |
| `make lint-docs STAGED=1` | 스테이징 파일만 | pre-commit과 같은 범위 |
| `make fmt` | Spotless, ruff format 자동 수정 | `lint-java`, `lint-py` 형식 오류 해소 |

- 파일 목록: git 작업 트리면 추적 파일 + `.gitignore` 밖 미추적 파일, 아니면 빌드·캐시 디렉터리를 뺀 `find` 결과
- 대상 0개인 게이트: 개수 0 출력 후 통과(예: 계약 작성 전 `lint-openapi`)
- pre-commit 검사 대상은 작업 트리 내용. 스테이징 뒤 다시 고친 파일은 작업 트리 기준 판정

## 3. 확장 절차

### 새 프로젝트

| 종류 | 작업 | 게이트 반영 |
| --- | --- | --- |
| Python 프로젝트 | `pyproject.toml` + `uv.lock` 생성, dev 의존성에 `ruff`·`pytest`, 테스트는 `tests/`. DB 통합 테스트는 `[tool.pytest.ini_options] markers`에 `integration` 선언 | `lint-py`, `test-py`, `test-integration` 자동 탐색. Makefile 수정 불필요 |
| Java 서비스 | `target-system/settings.gradle.kts`에 `include` 추가 | Gradle 멀티 프로젝트로 `lint-java`, `test-java` 자동 포함 |
| Dockerfile, 워크플로, YAML, Markdown, 셸 스크립트 | 파일 추가 | 해당 게이트 자동 포함 |
| HTTP 계약 | `contracts/http/<service>.openapi.yaml` 추가 | `lint-openapi` 자동 포함 |
| 한국어 문서 디렉터리 | 1절 대상 밖 최상위 디렉터리면 `Makefile`의 `DOC_RE`에 추가 | `lint-docs` |

### 새 게이트

1. 도구 버전을 `Makefile` 상단 버전 블록에 고정(`latest` 금지)
2. 설정 파일은 저장소 루트에 두고, 기본 규칙에서 바꾼 항목마다 사유 주석
3. `lint-<이름>` 대상 추가: `## 설명` 주석, 첫 줄에 `==> lint-<이름>: <도구> <버전> — <대상>` 출력, 대상 선택은 `$(call files,…)` 또는 `$(call pick,…)` 재사용
4. `lint` 선행 대상 목록에 추가. 빠르고 오프라인 실행 가능한 검사만 `pre-commit`에 추가
5. 이 문서 1절 표 갱신, `make check` 통과 확인

## 4. 오탐 처리

| 게이트 | 예외 위치 | 범위 |
| --- | --- | --- |
| `lint-docs` | `tools/korean-noun-style/allow.txt`(낱말 + 사유 주석) | 저장소 전체 |
| `lint-docs` | 문서 안 `<!-- style-check: off -->` ~ `<!-- style-check: on -->` | 나쁜 예를 일부러 적은 구간 |
| `lint-md` | `.markdownlint-cli2.yaml`의 `config`, 또는 문서 안 `<!-- markdownlint-disable-next-line MD0xx -->` | 규칙 단위 / 한 줄 |
| `lint-yaml` | `.yamllint.yaml`, 또는 줄 끝 `# yamllint disable-line rule:<규칙>` | 규칙 단위 / 한 줄 |
| `lint-openapi` | `redocly.yaml`의 `rules` | 규칙 단위 |
| `lint-docker` | `.hadolint.yaml`의 `ignored`, 또는 명령 위 `# hadolint ignore=DL3xxx` | 규칙 단위 / 한 명령 |
| `lint-shell` | 명령 위 `# shellcheck disable=SC2xxx` + 사유 주석 | 한 명령 |
| `lint-py` | 해당 줄 `# noqa: <코드>`, 또는 `pyproject.toml`·`ruff.toml`의 `ignore` | 한 줄 / 규칙 단위 |
| `lint-guardrails` | 검사기 내부 목록. 게이트 기술은 채택 ADR 필요(AGENTS.md R2) | — |

- 예외마다 사유 주석 필수. 사유 없는 예외, 게이트 대상에서 파일을 조용히 제외하는 변경 금지(AGENTS.md R8)
- 넓은 범위보다 좁은 범위 우선: 한 줄 예외 → 파일 예외 → 규칙 비활성화 순서
- 규칙 비활성화와 대상 제외는 이 문서 5절에 사유 기록
- 실패 원인이 다른 사람 담당 파일이면 수정 대신 담당자에게 보고(AGENTS.md R9)

## 5. 현재 조정 내역

| 게이트 | 조정 | 사유 |
| --- | --- | --- |
| `lint-docs`, `lint-md` | `docs/PROJECT.md` 제외 | 원본 기획서, 수정 금지(AGENTS.md R7). 장 제목마다 H1 사용 |
| `lint-md` | MD013(줄 길이) 비활성화 | 한국어 문장·표 한 줄이 길어지는 구조 |
| `lint-md` | MD060(표 칸 정렬) 비활성화 | 한글 글자 폭 차이로 파이프 위치 정렬 유지 불가 |
| `lint-md` | MD033은 `br`·`details`·`summary`만 허용 | 표 안 줄바꿈, 긴 근거 접기 |
| `lint-md` | MD041(첫 줄 H1) 비활성화 | 에이전트 명령·규칙 파일(front matter + 본문), `CLAUDE.md`(`@AGENTS.md` 포함 지시) |
| `lint-md` | MD024는 형제 제목끼리만 | ADR·보고서 템플릿의 반복 절 |
| `lint-yaml` | 줄 길이 160자, 초과는 경고 | 긴 URL·명령·설명 문자열 |
| `lint-yaml` | `document-start` 비활성화, `truthy` 키 검사 제외 | compose·OpenAPI 관례(`---` 생략) |
| `lint-openapi` | `security-defined`, `info-license` 비활성화 | 로컬 격리 실험 환경 전용 내부 API, 인증·라이선스 미도입 |
| `lint-openapi` | `no-server-example.com` 비활성화 | 모든 포트 127.0.0.1 바인딩, 서버 주소 localhost |
| `lint-openapi` | `paths-kebab-case` 오류, JSON 필드 snake_case 규칙 추가 | design-conventions §5.2 기계 검사 |
| `lint-py` | 루트 `ruff.toml`의 E501(줄 길이) 비활성화 | 줄 길이는 ruff format 담당. 줄바꿈 불가한 긴 정규식·메시지 문자열 |
| `lint-py` | `tools/korean-noun-style/check.py` 제외 | 원본 스킬 사본, 동기화 대상 |

## CI

- GitHub Actions 미사용 (저장소에서 워크플로 제거). PR마다 로컬 `make check` 결과를 PR 본문 검증 표에 기록
- 재도입 시 `make check`를 그대로 호출하는 워크플로 하나로 구성
